from .models import City


def site_region(request):
    cities = City.objects.filter(is_active=True).order_by('name')
    selected_slug = request.session.get('active_city_slug', '')
    selected_city = cities.filter(slug=selected_slug).first() if selected_slug else None
    return {
        'site_cities': cities,
        'active_city': selected_city,
        'region_auto_detected': bool(request.session.get('_region_auto_detected') and not request.session.get('_region_selected_manually')),
    }
