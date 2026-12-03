import os
from .models import City, Publication, SocialChannel


def make_hashtag(value):
    value = (value or '').strip().lower().replace('ё', 'е')
    value = ''.join(ch if ch.isalnum() or ch == '_' else '_' for ch in value)
    while '__' in value:
        value = value.replace('__', '_')
    return '#' + value.strip('_') if value.strip('_') else ''


def cities_for_listing(listing):
    if listing.distribution_scope == 'all':
        return City.objects.filter(is_active=True)
    if listing.distribution_scope == 'selected':
        return listing.target_cities.filter(is_active=True)
    if listing.distribution_scope == 'regions':
        return City.objects.filter(is_active=True, region__in=(listing.target_regions or []))
    return City.objects.filter(pk=listing.city_id, is_active=True)


def build_post_text(listing, city, channel=None):
    """Build a city-specific post. Contacts are exposed only with explicit consent."""
    category_tag = listing.hashtag_override or (listing.category_ref.hashtag if listing.category_ref_id else listing.category)
    tags = [make_hashtag(category_tag), make_hashtag(city.name), make_hashtag(city.region)]
    referral = None
    if listing.kind == 'partner' and listing.partner_program_id:
        referral = listing.partner_program.links.filter(city=city, is_active=True).first()
        referral = referral or listing.partner_program.links.filter(city__isnull=True, is_active=True).first() or listing.referral_link
    elif listing.kind == 'partner' and listing.referral_link_id:
        referral = listing.referral_link

    site_url = os.getenv('SITE_URL', '').rstrip('/')
    source = f'social_{channel.platform}' if channel else 'social'
    listing_url = f'{site_url}/listing/{listing.pk}/' if site_url else ''
    referral_url = ''
    if referral:
        referral_url = f'{site_url}/go/{referral.pk}/?city={city.pk}&source={source}' if site_url else referral.url

    heading = {
        'job': 'ВАКАНСИЯ', 'gig': 'РАЗОВОЕ ЗАДАНИЕ',
        'service': 'УСЛУГА / МАСТЕР', 'partner': 'НАБОР В ПАРТНЁРСКУЮ ПРОГРАММУ'
    }.get(listing.kind, 'ОБЪЯВЛЕНИЕ')
    parts = [f'📍 {city.name}: {heading}', listing.title, '', listing.description]
    if listing.location_details:
        parts += ['', f'Район / адрес: {listing.location_details}']
    if listing.budget:
        parts.append(f'Бюджет: {listing.budget}')
    elif listing.salary_from:
        salary = f'от {listing.salary_from:,} ₽'.replace(',', ' ')
        if listing.salary_to:
            salary += f' до {listing.salary_to:,} ₽'.replace(',', ' ')
        parts.append(f'Оплата: {salary}')
    elif listing.price_text:
        parts.append(f'Оплата: {listing.price_text}')
    if listing.deadline:
        parts.append(f'Срок: {listing.deadline}')
    if listing.schedule:
        parts.append(f'График: {listing.schedule}')
    if listing.publish_contacts:
        if listing.contact_name:
            parts.append(f'Контакт: {listing.contact_name}')
        if listing.contact_phone:
            parts.append(f'Телефон: {listing.contact_phone}')
        if listing.contact_text:
            parts.append(f'Связь: {listing.contact_text}')
    elif listing_url:
        parts.append('Контакты и отклик — на странице объявления')
    if referral_url:
        parts.append(f'Подключиться: {referral_url}')
    if listing_url:
        parts.append(f'Подробнее / откликнуться: {listing_url}')
    if city.region:
        parts.append(f'Регион: {city.region}')
    parts += ['', ' '.join(dict.fromkeys(t for t in tags if t))]
    return '\n'.join(parts)


def queue_social_publications(listing):
    """Create one queue item per eligible city-channel; actual API sender is a separate worker."""
    if not listing.publish_now and not listing.publish_at:
        return 0
    cities = cities_for_listing(listing)
    platforms = listing.platforms or []
    queued = 0
    for city in cities:
        channels = SocialChannel.objects.filter(city=city, is_active=True)
        if platforms:
            channels = channels.filter(platform__in=platforms)
        for channel in channels:
            _, created = Publication.objects.get_or_create(
                listing=listing, channel=channel,
                defaults={'status': 'queued', 'post_text': build_post_text(listing, city, channel), 'scheduled_for': listing.publish_at},
            )
            queued += int(created)
    return queued
