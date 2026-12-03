import ipaddress
import logging

import requests
from django.utils.text import slugify

from .models import City

logger = logging.getLogger(__name__)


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
    session["_region_geo_checked"] = True
    ip = _client_ip(request)
    if not ip:
        return
    try:
        response = requests.get(f"https://ipapi.co/{ip}/json/", timeout=(0.6, 1.4), headers={"User-Agent": "TrudVsem/1.0"})
        if response.status_code != 200:
            return
        data = response.json()
        if data.get("country_code") != "RU":
            return
        city_name = (data.get("city") or "").strip()
        if not city_name:
            return
        city = City.objects.filter(is_active=True, slug=slugify(city_name)).first()
        if city is None:
            city = City.objects.filter(is_active=True, name__iexact=city_name).first()
        if city:
            session["active_city_slug"] = city.slug
            session["_region_auto_detected"] = True
    except (requests.RequestException, ValueError, TypeError):
        logger.info("IP geolocation unavailable; user can choose city manually", exc_info=True)


class AutoRegionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        detect_region(request)
        return self.get_response(request)
