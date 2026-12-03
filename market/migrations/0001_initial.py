# Generated for the trud-vsem project from market/models.py.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='City',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, unique=True)),
                ('region', models.CharField(blank=True, max_length=120)),
                ('slug', models.SlugField(unique=True)),
                ('is_active', models.BooleanField(default=True)),
                ('is_million_plus', models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name='Category',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=120)),
                ('slug', models.SlugField(max_length=140, unique=True)),
                ('listing_kinds', models.JSONField(blank=True, default=list, help_text='job, gig, service, partner')),
                ('hashtag', models.CharField(blank=True, help_text='Без #; например сантехник', max_length=80)),
                ('sort_order', models.PositiveIntegerField(default=100)),
                ('is_active', models.BooleanField(default=True)),
                ('parent', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='children', to='market.category')),
            ],
            options={
                'verbose_name': 'Рубрика каталога',
                'verbose_name_plural': 'Рубрики каталога',
                'ordering': ('sort_order', 'name'),
            },
        ),
        migrations.CreateModel(
            name='PricingPlan',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.SlugField(unique=True)),
                ('title', models.CharField(max_length=120)),
                ('price', models.PositiveIntegerField()),
                ('description', models.CharField(blank=True, max_length=240)),
                ('cities_included', models.PositiveIntegerField(default=1, help_text='0 означает все города')),
                ('priority_days', models.PositiveIntegerField(default=0)),
                ('queue_days', models.PositiveIntegerField(default=3, help_text='Ориентировочный срок обычной очереди')),
                ('is_active', models.BooleanField(default=True)),
                ('sort_order', models.PositiveIntegerField(default=100)),
            ],
            options={
                'verbose_name': 'Тариф размещения',
                'verbose_name_plural': 'Тарифы размещения',
                'ordering': ('sort_order', 'price'),
            },
        ),
        migrations.CreateModel(
            name='BannerAd',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=160)),
                ('advertiser', models.CharField(blank=True, max_length=160)),
                ('placement', models.CharField(choices=[('home_top', 'Главная — верх'), ('home_middle', 'Главная — середина'), ('catalog', 'Каталог'), ('city', 'Страница города'), ('category', 'Страница рубрики'), ('listing', 'Карточка объявления')], max_length=30)),
                ('image', models.URLField(blank=True)),
                ('html_code', models.TextField(blank=True, help_text='Код рекламной сети/баннера. Вставлять только доверенный код администратора.')),
                ('target_url', models.URLField(blank=True)),
                ('starts_at', models.DateTimeField(blank=True, null=True)),
                ('ends_at', models.DateTimeField(blank=True, null=True)),
                ('is_active', models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name='PartnerProgram',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=160)),
                ('category', models.CharField(default='Курьерская доставка', max_length=100)),
                ('description', models.TextField(blank=True)),
                ('logo_url', models.URLField(blank=True)),
                ('is_active', models.BooleanField(default=True)),
            ],
        ),
        migrations.CreateModel(
            name='SocialChannel',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('platform', models.CharField(choices=[('vk', 'ВКонтакте'), ('telegram', 'Telegram'), ('max', 'MAX'), ('ok', 'Одноклассники'), ('zen', 'Дзен')], max_length=20)),
                ('name', models.CharField(max_length=160)),
                ('public_url', models.URLField(blank=True)),
                ('external_id', models.CharField(blank=True, max_length=160)),
                ('credential_env_key', models.CharField(blank=True, help_text='Имя переменной окружения с секретом, не сам токен', max_length=120)),
                ('is_active', models.BooleanField(default=False)),
                ('notes', models.TextField(blank=True)),
                ('city', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='channels', to='market.city')),
            ],
        ),
        migrations.CreateModel(
            name='ReferralLink',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('url', models.URLField()),
                ('label', models.CharField(blank=True, max_length=160)),
                ('verified', models.BooleanField(default=False)),
                ('is_active', models.BooleanField(default=True)),
                ('city', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='referral_links', to='market.city')),
                ('partner', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='links', to='market.partnerprogram')),
            ],
        ),
        migrations.CreateModel(
            name='Listing',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('kind', models.CharField(choices=[('job', 'Работа'), ('gig', 'Подработка / шабашка'), ('service', 'Услуги'), ('partner', 'Партнёрская регистрация')], max_length=20)),
                ('title', models.CharField(max_length=180)),
                ('description', models.TextField()),
                ('category', models.CharField(blank=True, default='Другое', max_length=100)),
                ('distribution_scope', models.CharField(choices=[('one', 'Один город'), ('selected', 'Выбранные города'), ('all', 'Все активные города')], default='one', max_length=20)),
                ('hashtag_override', models.CharField(blank=True, max_length=180)),
                ('salary_from', models.PositiveIntegerField(blank=True, null=True)),
                ('salary_to', models.PositiveIntegerField(blank=True, null=True)),
                ('price_text', models.CharField(blank=True, default='Договорная', max_length=100)),
                ('schedule', models.CharField(blank=True, max_length=100)),
                ('contact_text', models.CharField(blank=True, max_length=180)),
                ('contact_name', models.CharField(blank=True, max_length=120)),
                ('contact_phone', models.CharField(blank=True, max_length=40)),
                ('location_details', models.CharField(blank=True, help_text='Район, улица или ориентир; точный адрес публикуйте только по своему желанию', max_length=180)),
                ('budget', models.CharField(blank=True, help_text='Например: 5 000 ₽ или договорная', max_length=100)),
                ('deadline', models.CharField(blank=True, help_text='Когда нужно выполнить работу', max_length=120)),
                ('publish_contacts', models.BooleanField(default=False, help_text='Разрешаю публиковать указанные контакты в соцсетях')),
                ('privacy_consent', models.BooleanField(default=False, help_text='Согласие на обработку данных')),
                ('anonymous', models.BooleanField(default=False)),
                ('status', models.CharField(choices=[('draft', 'Черновик'), ('moderation', 'На модерации'), ('published', 'Опубликовано'), ('closed', 'Закрыто'), ('rejected', 'Отклонено')], default='moderation', max_length=20)),
                ('publish_to_site', models.BooleanField(default=True)),
                ('publish_now', models.BooleanField(default=False)),
                ('publish_at', models.DateTimeField(blank=True, null=True)),
                ('platforms', models.JSONField(blank=True, default=list)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('author', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='listings', to=settings.AUTH_USER_MODEL)),
                ('category_ref', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='listings', to='market.category')),
                ('city', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='listings', to='market.city')),
                ('partner_program', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='market.partnerprogram')),
                ('pricing_plan', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='market.pricingplan')),
                ('referral_link', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='market.referrallink')),
                ('target_cities', models.ManyToManyField(blank=True, related_name='targeted_listings', to='market.city')),
            ],
        ),
        migrations.CreateModel(
            name='Comment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('body', models.TextField(max_length=2000)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('author', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
                ('listing', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='comments', to='market.listing')),
            ],
        ),
        migrations.CreateModel(
            name='Publication',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(choices=[('queued', 'В очереди'), ('sent', 'Опубликовано'), ('failed', 'Ошибка'), ('skipped', 'Пропущено')], default='queued', max_length=20)),
                ('external_post_id', models.CharField(blank=True, max_length=180)),
                ('error', models.TextField(blank=True)),
                ('post_text', models.TextField(blank=True)),
                ('scheduled_for', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('published_at', models.DateTimeField(blank=True, null=True)),
                ('channel', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='market.socialchannel')),
                ('listing', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='publications', to='market.listing')),
            ],
        ),
        migrations.CreateModel(
            name='Payment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('amount', models.PositiveIntegerField()),
                ('status', models.CharField(default='pending', max_length=30)),
                ('provider_id', models.CharField(blank=True, max_length=180)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('listing', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='market.listing')),
                ('plan', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='market.pricingplan')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='ReferralClick',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('source', models.CharField(blank=True, max_length=100)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('city', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='market.city')),
                ('referral_link', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='market.referrallink')),
            ],
        ),
    ]
