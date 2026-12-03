# Record versioned acceptance of the legal documents at registration.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('market', '0009_sitevisit'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='UserConsent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('terms_version', models.CharField(max_length=32)),
                ('privacy_policy_version', models.CharField(max_length=32)),
                ('accepted_at', models.DateTimeField(auto_now_add=True)),
                ('user', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name='legal_consent', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Согласие пользователя с документами',
                'verbose_name_plural': 'Согласия пользователей',
            },
        ),
    ]
