import os
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.models import SiteVisit


class Command(BaseCommand):
    help = 'Deletes first-party analytics events older than the configured retention period.'

    def handle(self, *args, **options):
        days = int(os.getenv('ANALYTICS_RETENTION_DAYS', '180'))
        if days < 30:
            raise ValueError('ANALYTICS_RETENTION_DAYS must be at least 30 days.')
        cutoff = timezone.now() - timedelta(days=days)
        deleted, _ = SiteVisit.objects.filter(created_at__lt=cutoff).delete()
        self.stdout.write(self.style.SUCCESS(f'Deleted {deleted} expired analytics records.'))
