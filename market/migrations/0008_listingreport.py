# Add moderated reports for published listings.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('market', '0007_notification'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ListingReport',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('reason', models.CharField(choices=[('scam', 'Мошенничество или подозрительное предложение'), ('spam', 'Спам или реклама'), ('false_info', 'Недостоверная информация'), ('abuse', 'Оскорбления или дискриминация'), ('prohibited', 'Запрещённое содержание'), ('other', 'Другая причина')], max_length=20)),
                ('details', models.TextField(blank=True, max_length=1000)),
                ('status', models.CharField(choices=[('new', 'Новая жалоба'), ('reviewing', 'На проверке'), ('resolved', 'Нарушение подтверждено'), ('dismissed', 'Нарушение не подтверждено')], default='new', max_length=20)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('listing', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reports', to='market.listing')),
                ('reporter', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='listing_reports', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Жалоба на объявление',
                'verbose_name_plural': 'Жалобы на объявления',
                'ordering': ('-created_at',),
                'constraints': [models.UniqueConstraint(fields=('listing', 'reporter'), name='unique_listing_reporter')],
                'indexes': [models.Index(fields=['status', 'created_at'], name='report_status_time')],
            },
        ),
    ]
