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
        result = _post_json(
            f'https://api.telegram.org/bot{token}/sendMessage',
            {'chat_id': channel.external_id, 'text': publication.post_text, 'disable_web_page_preview': 'false'},
        )
        if not result.get('ok'):
            raise RuntimeError(result.get('description', 'Telegram API вернул ошибку.'))
        message = result.get('result', {})
        return str(message.get('message_id', ''))

    if channel.platform == 'vk':
        owner_id = channel.external_id.strip()
        if owner_id.isdigit():
            owner_id = '-' + owner_id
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

    raise ValueError(f'Автопубликация для платформы "{channel.platform}" пока не реализована.')


class Command(BaseCommand):
    help = 'Отправляет готовые публикации в подключённые группы VK и чаты Telegram.'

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
