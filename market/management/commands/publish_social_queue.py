import hashlib
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.models import Publication


def _post_json(url, payload, timeout=15):
    body = urlencode(payload).encode('utf-8')
    request = Request(url, data=body, headers={'Content-Type': 'application/x-www-form-urlencoded'})
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def _post_json_body(url, payload, headers=None, timeout=15):
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request_headers = {'Content-Type': 'application/json'}
    request_headers.update(headers or {})
    request = Request(url, data=body, headers=request_headers)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode('utf-8'))


def send_publication(publication):
    channel = publication.channel
    if not channel.external_id:
        raise ValueError('Не указан внешний ID группы или чата в настройках канала.')
    env_key = channel.credential_env_key.strip()
    if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,119}', env_key):
        raise ValueError('Укажите корректное имя переменной окружения для токена.')
    token = os.getenv(env_key)
    if not token:
        return None

    if channel.platform == 'telegram':
        if len(publication.post_text)>4096:
            raise ValueError('Текст превышает лимит Telegram в 4096 символов. Сократите описание объявления.')
        result = _post_json(
            f'https://api.telegram.org/bot{token}/sendMessage',
            {'chat_id': channel.external_id, 'text': publication.post_text, 'disable_web_page_preview': 'false'},
        )
        if not result.get('ok'):
            raise RuntimeError(result.get('description', 'Telegram API вернул ошибку.'))
        message = result.get('result', {})
        return str(message.get('message_id', ''))

    if channel.platform == 'vk':
        raw_id = channel.external_id.strip()
        if raw_id.isdigit():
            owner_id = '-' + raw_id
        elif re.fullmatch(r'-(?:[0-9]+)', raw_id):
            owner_id = raw_id
        else:
            match = re.fullmatch(r'(?:club|public|group)([0-9]+)', raw_id, flags=re.IGNORECASE)
            if not match:
                raise ValueError('Для VK укажите числовой ID сообщества или club123/public123.')
            owner_id = '-' + match.group(1)
        if len(publication.post_text)>15000:
            raise ValueError('Текст превышает допустимую длину поста VK. Сократите описание объявления.')
        result = _post_json(
            'https://api.vk.com/method/wall.post',
            {'owner_id': owner_id, 'from_group': 1, 'message': publication.post_text, 'access_token': token, 'v': '5.199'},
        )
        if result.get('error'):
            raise RuntimeError(result['error'].get('error_msg', 'VK API вернул ошибку.'))
        post_id = result.get('response', {}).get('post_id')
        if post_id is None:
            raise RuntimeError('VK API не вернул идентификатор публикации.')
        return str(post_id)

    if channel.platform == 'ok':
        group_id = channel.external_id.strip()
        if not re.fullmatch(r'[0-9]+', group_id):
            raise ValueError('Для Одноклассников укажите числовой ID группы.')
        application_key = os.getenv('OK_APPLICATION_KEY', '').strip()
        application_secret = os.getenv('OK_APPLICATION_SECRET', '').strip()
        if not application_key or not application_secret:
            raise ValueError('Для Одноклассников задайте OK_APPLICATION_KEY и OK_APPLICATION_SECRET.')
        params = {
            'application_key': application_key,
            'method': 'mediatopic.post',
            'format': 'json',
            'gid': group_id,
            'type': 'GROUP_THEME',
            'attachment': json.dumps(
                {'media': [{'type': 'text', 'text': publication.post_text}]},
                ensure_ascii=False,
                separators=(',', ':'),
            ),
        }
        session_secret = hashlib.md5(
            f'{token}{application_secret}'.encode('utf-8')
        ).hexdigest()
        signature_source = ''.join(
            f'{key}={params[key]}' for key in sorted(params)
        ) + session_secret
        params['sig'] = hashlib.md5(signature_source.encode('utf-8')).hexdigest()
        params['access_token'] = token
        result = _post_json('https://api.ok.ru/fb.do', params)
        if isinstance(result, dict):
            if result.get('error_code'):
                raise RuntimeError(result.get('error_msg', 'Одноклассники API вернул ошибку.'))
            topic_id = result.get('id') or result.get('topic_id')
        else:
            topic_id = result
        if not topic_id or str(topic_id) == '0':
            raise RuntimeError('Одноклассники не создали публикацию. Проверьте права приложения и доступ группы.')
        return str(topic_id)

    if channel.platform == 'max':
        if len(publication.post_text) > 4000:
            raise ValueError('Текст превышает лимит MAX в 4000 символов. Сократите описание объявления.')
        chat_id = channel.external_id.strip()
        if not re.fullmatch(r'-?[0-9]+', chat_id):
            raise ValueError('Для MAX укажите числовой ID группового чата или канала.')
        result = _post_json_body(
            f'https://platform-api2.max.ru/messages?chat_id={chat_id}',
            {'text': publication.post_text},
            {'Authorization': token},
        )
        message = result.get('message') or {}
        body = message.get('body') or {}
        message_id = body.get('mid') or message.get('mid')
        if not message_id:
            raise RuntimeError('MAX API не вернул идентификатор опубликованного сообщения.')
        return str(message_id)

    raise ValueError(f'Автопубликация для платформы "{channel.platform}" пока не реализована.')


class Command(BaseCommand):
    help = 'Отправляет готовые публикации в подключённые сообщества VK, Одноклассники, Telegram и MAX.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=50)

    def handle(self, *args, **options):
        limit = max(1, min(options['limit'], 500))
        now = timezone.now()
        queue = Publication.objects.filter(status='queued', channel__is_active=True).filter(
            models_q_scheduled(now)
        ).select_related('channel', 'listing').order_by('created_at')[:limit]
        sent = failed = waiting = 0
        for publication in queue:
            try:
                external_id = send_publication(publication)
                if external_id is None:
                    waiting += 1
                    continue
                publication.status = 'sent'
                publication.external_post_id = external_id
                publication.published_at = timezone.now()
                publication.error = ''
                publication.save(update_fields=['status', 'external_post_id', 'published_at', 'error'])
                sent += 1
            except Exception as exc:
                publication.status = 'failed'
                publication.error = str(exc)[:2000]
                publication.save(update_fields=['status', 'error'])
                failed += 1
        self.stdout.write(self.style.SUCCESS(
            f'Отправлено: {sent}; ошибок: {failed}; ожидают настройки токена: {waiting}.'
        ))


def models_q_scheduled(now):
    from django.db.models import Q
    return Q(scheduled_for__isnull=True) | Q(scheduled_for__lte=now)
