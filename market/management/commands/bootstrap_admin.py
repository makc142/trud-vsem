import os
from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
class Command(BaseCommand):
    help='Creates the initial superuser from environment variables if configured.'
    def handle(self,*args,**kwargs):
        username=os.getenv('DJANGO_SUPERUSER_USERNAME')
        password=os.getenv('DJANGO_SUPERUSER_PASSWORD')
        email=os.getenv('DJANGO_SUPERUSER_EMAIL','')
        if not username or not password:
            self.stdout.write('Initial superuser env vars not set; skipping.')
            return
        User=get_user_model()
        if User.objects.filter(username=username).exists():
            self.stdout.write('Initial superuser already exists; skipping.')
            return
        User.objects.create_superuser(username=username,email=email,password=password)
        self.stdout.write(self.style.SUCCESS('Initial superuser created.'))
