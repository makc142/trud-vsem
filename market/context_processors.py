from django.db.models import Q
from .models import City, ApplicationMessage, Favorite, Notification


def site_region(request):
    cities = City.objects.filter(is_active=True).order_by('name')
    selected_slug = request.session.get('active_city_slug', '')
    selected_city = cities.filter(slug=selected_slug).first() if selected_slug else None
    unread_message_count = 0
    favorite_count = 0
    unread_notification_count = 0
    if request.user.is_authenticated:
        favorite_count = Favorite.objects.filter(user=request.user,listing__status='published').count()
        unread_notification_count = Notification.objects.filter(user=request.user,is_read=False).count()
        unread_message_count = ApplicationMessage.objects.filter(
            Q(application__applicant=request.user) | Q(application__listing__author=request.user),
            read_at__isnull=True,
        ).exclude(sender=request.user).count()
    return {
        'site_cities': cities,
        'active_city': selected_city,
        'unread_message_count': unread_message_count,
        'favorite_count': favorite_count,
        'unread_notification_count': unread_notification_count,
        'region_auto_detected': bool(request.session.get('_region_auto_detected') and not request.session.get('_region_selected_manually')),
        'region_manually_selected': bool(request.session.get('_region_selected_manually')),
    }
