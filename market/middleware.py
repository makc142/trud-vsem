import ipaddress
import logging
import re
import time
from urllib.parse import urlparse

from django.conf import settings

import requests
from django.utils.text import slugify

from .models import City, SiteVisit

logger = logging.getLogger(__name__)

_CITY_ALIASES = {
    'moscow': 'Москва', 'moscow city': 'Москва',
    'saint petersburg': 'Санкт-Петербург', 'st petersburg': 'Санкт-Петербург',
    'perm': 'Пермь', 'kazan': 'Казань', 'yekaterinburg': 'Екатеринбург',
    'ekaterinburg': 'Екатеринбург', 'novosibirsk': 'Новосибирск',
    'nizhny novgorod': 'Нижний Новгород', 'rostov-on-don': 'Ростов-на-Дону',
    'ufa': 'Уфа', 'samara': 'Самара', 'krasnodar': 'Краснодар',
    'chelyabinsk': 'Челябинск', 'krasnoyarsk': 'Красноярск',
    'volgograd': 'Волгоград', 'omsk': 'Омск', 'voronezh': 'Воронеж',
    'tyumen': 'Тюмень', 'izhevsk': 'Ижевск', 'barnaul': 'Барнаул',
    'irkutsk': 'Иркутск', 'khabarovsk': 'Хабаровск', 'vladivostok': 'Владивосток',
    'makhachkala': 'Махачкала', 'tomsk': 'Томск', 'orenburg': 'Оренбург',
    'kaliningrad': 'Калининград', 'sochi': 'Сочи', 'tolyatti': 'Тольятти',
    'naberezhnye chelny': 'Набережные Челны', 'saratov': 'Саратов',
    'penza': 'Пенза', 'tula': 'Тула', 'kursk': 'Курск', 'stavropol': 'Ставрополь',
    'yakutsk': 'Якутск', 'chita': 'Чита',
}


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    candidate = forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if address.is_private or address.is_loopback or address.is_reserved or address.is_link_local:
        return None
    return str(address)


def detect_region(request):
    """Set a session city from coarse IP geolocation; never override a manual choice."""
    session = request.session
    if session.get("_region_selected_manually") or session.get("_region_geo_checked"):
        return
    if request.method != "GET":
        return
    ip = _client_ip(request)
    if not ip:
        return
    endpoint = getattr(settings, "IP_GEOLOCATION_URL", "").strip()
    if not endpoint:
        # Never send visitor IP addresses to a third-party geolocation service by default.
        return
    attempted_at = session.get("_region_geo_attempted_at") or 0
    if time.time() - attempted_at < 1800:
        return
    session["_region_geo_attempted_at"] = time.time()
    try:
        response = requests.get(endpoint.replace('{ip}', ip), timeout=(0.6, 1.4), headers={"User-Agent": "TrudVsem/1.0"})
        if response.status_code != 200:
            return
        data = response.json()
        if data.get("country_code") != "RU":
            return
        city_name = (data.get("city") or "").strip()
        if not city_name:
            return
        normalized_name = _CITY_ALIASES.get(city_name.casefold(), city_name)
        city = City.objects.filter(is_active=True, name__iexact=normalized_name).first()
        if city is None:
            city = City.objects.filter(is_active=True, slug=slugify(normalized_name, allow_unicode=True)).first()
        if city:
            session["active_city_slug"] = city.slug
            session["_region_auto_detected"] = True
            session["_region_geo_checked"] = True
            session.pop("_region_geo_attempted_at", None)
    except (requests.RequestException, ValueError, TypeError):
        logger.info("IP geolocation unavailable; city detection will retry later", exc_info=True)


class AutoRegionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        detect_region(request)
        return self.get_response(request)



class SiteAnalyticsMiddleware:
    """Optional first-party analytics. Stores page paths and coarse sources only."""

    PUBLIC_PREFIXES = (
        '/catalog/', '/city/', '/category/', '/listing/',
        '/employer/', '/candidates/', '/candidate/', '/pricing/',
    )
    BOT_MARKERS = ('bot', 'crawler', 'spider', 'facebookexternalhit', 'vkshare', 'preview')

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _campaign_tag(value, max_length):
        value = (value or '').strip()
        if not value or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value):
            return ''
        return value[:max_length].lower()

    def __call__(self, request):
        response = self.get_response(request)
        if not getattr(settings, 'ANALYTICS_ENABLED', False):
            return response
        try:
            self._record(request, response)
        except Exception:
            logger.exception('First-party analytics event could not be stored')
        return response

    def _record(self, request, response):
        if request.method != 'GET' or response.status_code >= 400:
            return
        path = request.path
        if path != '/' and not path.startswith(self.PUBLIC_PREFIXES):
            return
        user_agent = request.META.get('HTTP_USER_AGENT', '').lower()
        if any(marker in user_agent for marker in self.BOT_MARKERS):
            return

        referrer_host = ''
        try:
            referrer_host = (urlparse(request.META.get('HTTP_REFERER', '')).hostname or '')[:255]
        except ValueError:
            pass

        utm_source = self._campaign_tag(request.GET.get('utm_source'), 80)
        source = f'utm:{utm_source}' if utm_source else (referrer_host or 'direct')
        campaign = self._campaign_tag(request.GET.get('utm_campaign'), 80)
        city_slug = request.session.get('active_city_slug')
        city = City.objects.filter(slug=city_slug).only('id').first() if city_slug else None

        SiteVisit.objects.create(
            path=path[:500],
            source=source[:100],
            campaign=campaign,
            referrer_host=referrer_host,
            city=city,
            has_search_query=bool(request.GET.get('q', '').strip()),
        )
