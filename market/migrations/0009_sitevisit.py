# Privacy-minimal first-party pageview analytics.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('market', '0008_listingreport'),
    ]

    operations = [
        migrations.CreateModel(
            name='SiteVisit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('path', models.CharField(max_length=500)),
                ('source', models.CharField(default='direct', max_length=100)),
                ('campaign', models.CharField(blank=True, max_length=80)),
                ('referrer_host', models.CharField(blank=True, max_length=255)),
                ('has_search_query', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('city', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='site_visits', to='market.city')),
            ],
            options={
                'verbose_name': 'Просмотр страницы',
                'verbose_name_plural': 'Просмотры страниц',
                'ordering': ('-created_at',),
                'indexes': [
                    models.Index(fields=['created_at'], name='sitevisit_time_idx'),
                    models.Index(fields=['path', 'created_at'], name='sitevisit_path_time_idx'),
                    models.Index(fields=['source', 'created_at'], name='sitevisit_src_time_idx'),
                ],
            },
        ),
    ]
