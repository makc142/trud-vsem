from django.db.models import Q
from .models import City, ApplicationMessage


def site_region(request):
    cities = City.objects.filter(is_active=True).order_by('name')
    selected_slug = request.session.get('active_city_slug', '')
    selected_city = cities.filter(slug=selected_slug).first() if selected_slug else None
    unread_message_count = 0
    if request.user.is_authenticated:
        unread_message_count = ApplicationMessage.objects.filter(
            Q(application__applicant=request.user) | Q(application__listing__author=request.user),
            read_at__isnull=True,
        ).exclude(sender=request.user).count()
    return {
        'site_cities': cities,
        'active_city': selected_city,
        'unread_message_count': unread_message_count,
        'region_auto_detected': bool(request.session.get('_region_auto_detected') and not request.session.get('_region_selected_manually')),
    }
