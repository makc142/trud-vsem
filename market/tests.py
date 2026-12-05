import json
import os
from django.test import TestCase, Client, RequestFactory, override_settings
from django.contrib.admin.sites import AdminSite
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.auth.models import User
from django.urls import reverse
from django.core.management import call_command
from market.models import City, Category, SocialChannel, Listing, Publication, PartnerProgram, ReferralLink, Comment, Application, CandidateProfile, ApplicationMessage, Review, Payment, PricingPlan, Favorite, Notification, ListingReport, SiteVisit, UserConsent
from market.distribution import make_hashtag, build_post_text, queue_social_publications, cities_for_listing
from market.management.commands.publish_social_queue import send_publication
from market.payment_gateway import PaymentGatewayNotConfigured
from market.admin import ListingAdmin
from unittest.mock import patch


class BreadcrumbStructuredDataTests(TestCase):
    def test_city_page_has_valid_breadcrumb_json_ld(self):
        city = City.objects.create(name='Пермь', region='Пермский край', slug='perm-breadcrumb')
        response = self.client.get(reverse('city', kwargs={'slug': city.slug}))
        self.assertEqual(response.status_code, 200)
        scripts = response.content.decode().split('<script type="application/ld+json">')
        raw = next(part.split('</script>', 1)[0] for part in scripts[1:] if 'BreadcrumbList' in part)
        schema = json.loads(raw)
        self.assertEqual(schema['@type'], 'BreadcrumbList')
        self.assertEqual(schema['itemListElement'][-1]['name'], 'Пермь')
        self.assertEqual(schema['itemListElement'][-1]['position'], 2)

    def test_category_page_has_valid_breadcrumb_json_ld(self):
        category = Category.objects.create(name='Репетиторы', slug='tutors-breadcrumb')
        response = self.client.get(reverse('category_path', kwargs={'category_path': category.url_path}))
        self.assertEqual(response.status_code, 200)
        scripts = response.content.decode().split('<script type="application/ld+json">')
        raw = next(part.split('</script>', 1)[0] for part in scripts[1:] if 'BreadcrumbList' in part)
        schema = json.loads(raw)
        self.assertEqual(schema['@type'], 'BreadcrumbList')
        self.assertEqual(schema['itemListElement'][-1]['name'], 'Репетиторы')


class CategoryHierarchySeoTests(TestCase):
    def test_category_path_uses_parent_relative_slugs(self):
        root = Category.objects.create(name='Ремонт', slug='repair-seo')
        group = Category.objects.create(name='Сантехника', slug='repair-seo-plumbing-seo', parent=root)
        leaf = Category.objects.create(name='Установка смесителя', slug='repair-seo-plumbing-seo-mixer-seo', parent=group)
        path = 'repair-seo/plumbing-seo/mixer-seo'
        response = self.client.get(reverse('category_path', kwargs={'category_path': path}))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Установка смесителя')
        self.assertContains(response, 'Все специалисты в данной категории')
        legacy = self.client.get(reverse('category', kwargs={'slug': leaf.slug}))
        self.assertEqual(legacy.status_code, 302)
        self.assertEqual(legacy.url, reverse('category_path', kwargs={'category_path': path}))

    def test_catalog_page_exposes_all_sections_and_deep_links(self):
        root = Category.objects.create(name='Работа', slug='work-seo')
        group = Category.objects.create(name='Логистика', slug='work-seo-logistics', parent=root)
        leaf = Category.objects.create(name='Водитель погрузчика', slug='work-seo-logistics-forklift', parent=group)
        response = self.client.get(reverse('catalog'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'tv-all-control')
        self.assertContains(response, 'category-accordion')
        self.assertContains(response, 'Водитель погрузчика')
        self.assertContains(response, reverse('category_path', kwargs={'category_path': leaf.url_path}))

class JobPostingStructuredDataTests(TestCase):
    def test_public_job_page_includes_safe_jobposting_json_ld(self):
        city = City.objects.create(name='Пермь', region='Пермский край', slug='perm-seo')
        author = User.objects.create_user(username='employer_seo', password='StrongPass123!')
        listing = Listing.objects.create(
            author=author, kind='job', title='Инженер </script><script>alert(1)</script>',
            description='Работа в Перми', city=city, status='published',
        )
        response = self.client.get(reverse('listing_detail', args=[listing.pk]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        scripts = html.split('<script type="application/ld+json">')[1:]
        schemas = [json.loads(part.split('</script>', 1)[0]) for part in scripts]
        schema = next(item for item in schemas if item.get('@type') == 'JobPosting')
        json_text = next(part.split('</script>', 1)[0] for part in scripts if '"@type": "JobPosting"' in part)
        self.assertEqual(schema['jobLocation']['address']['addressLocality'], 'Пермь')
        self.assertIn('\\u003c/script\\u003e', json_text)

    def test_service_page_does_not_claim_to_be_a_job_posting(self):
        city = City.objects.create(name='Пермь', region='Пермский край', slug='perm-service')
        author = User.objects.create_user(username='service_author', password='StrongPass123!')
        listing = Listing.objects.create(
            author=author, kind='service', title='Сантехник', description='Услуги',
            city=city, status='published',
        )
        response = self.client.get(reverse('listing_detail', args=[listing.pk]))
        self.assertNotContains(response, 'JobPosting')


class PlatformSmokeTests(TestCase):
    def setUp(self):
        self.city = City.objects.create(name='Пермь', region='Пермский край', slug='perm')
        self.root = Category.objects.create(name='Мастера по ремонту', slug='masters', listing_kinds=['service'])
        self.group = Category.objects.create(name='Сантехники', slug='plumbers', parent=self.root, listing_kinds=['service'])
        self.leaf = Category.objects.create(name='Устранение протечек', slug='leaks', parent=self.group, listing_kinds=['service'], hashtag='устранение_протечек')
        self.user = User.objects.create_user(username='tester', password='StrongPass123!')
        self.listing = Listing.objects.create(author=self.user, kind='service', title='Устранить протечку', description='Течёт труба', city=self.city, category='Устранение протечек', category_ref=self.leaf, status='published', publish_now=True)

    def test_region_distribution_is_included_in_each_selected_city_listing_feed(self):
        second_city = City.objects.create(name='Березники', region='Пермский край', slug='berezniki')
        regional_listing = Listing.objects.create(
            author=self.user, kind='job', title='Работа по всему краю',
            description='Проверка регионального показа', city=self.city,
            distribution_scope='regions', target_regions=['Пермский край'],
            status='published',
        )
        regional_listing.target_cities.set(
            City.objects.filter(is_active=True, region__in=regional_listing.target_regions)
        )
        from market.views import _city_listings
        queryset = _city_listings(Listing.objects.filter(pk=regional_listing.pk), second_city)
        self.assertTrue(queryset.filter(pk=regional_listing.pk).exists())

    def test_create_listing_expands_selected_regions_to_city_targets(self):
        second_city = City.objects.create(name='Березники', region='Пермский край', slug='berezniki')
        self.client.force_login(self.user)
        response = self.client.post(reverse('create_listing'), {
            'kind': 'job',
            'title': 'Требуется водитель',
            'description': 'Работа по Пермскому краю',
            'city': self.city.pk,
            'distribution_scope': 'regions',
            'target_regions': ['Пермский край'],
            'category_ref': 'Водитель',
            'privacy_consent': 'on',
        })
        self.assertRedirects(response, reverse('dashboard'))
        created = Listing.objects.get(title='Требуется водитель')
        self.assertEqual(created.status, 'moderation')
        self.assertEqual(set(created.target_cities.values_list('pk', flat=True)), {self.city.pk, second_city.pk})

    def test_homepage_hides_city_directory_and_partner_promotion(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Партнёрские программы')
        self.assertNotContains(response, 'Продвижение')

    def test_homepage_has_clear_publish_flow_all_social_channels_and_ad_slots(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        for icon_class in ('social-vk', 'social-ok', 'social-max', 'social-tg', 'social-zen'):
            self.assertContains(response, icon_class)
        self.assertContains(response, 'Что вы хотите предложить?')
        self.assertNotContains(response, 'Ваш баннер здесь')
        self.assertNotContains(response, 'Определяем ваш город автоматически')
        self.assertNotContains(response, 'АКТУАЛЬНЫЕ ПРЕДЛОЖЕНИЯ')
        self.assertContains(response, 'СВЕЖИЕ ПРЕДЛОЖЕНИЯ')

    def test_admin_metrics_are_staff_only_and_show_platform_counts(self):
        response = self.client.get('/admin/metrics/')
        self.assertEqual(response.status_code, 302)
        staff = User.objects.create_user(username='metrics_admin', password='StrongPass123!', is_staff=True)
        self.client.force_login(staff)
        response = self.client.get('/admin/metrics/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Объявления')
        self.assertContains(response, 'Отклики')
        self.assertContains(response, 'Публикации в сообществах')
        self.assertEqual(response.context['listings_total'], 1)
        self.assertEqual(response.context['listings_published'], 1)

    def test_seed_categories_adds_expanded_service_roots(self):
        call_command('seed_categories')
        self.assertTrue(Category.objects.filter(name='Автоуслуги', parent__isnull=True).exists())
        self.assertTrue(Category.objects.filter(name='Репетиторы и обучение', parent__isnull=True).exists())
        self.assertTrue(Category.objects.filter(name='Работа на производстве и в торговле', parent__isnull=True).exists())

    def test_category_seed_command_completes(self):
        call_command('seed_categories')
        self.assertTrue(Category.objects.filter(parent__isnull=True, is_active=True).exists())

    def test_health_endpoint(self):
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')

    def test_login_returns_user_to_posting_page(self):
        response=self.client.post(reverse('login')+'?next=/create/', {'username':'tester','password':'StrongPass123!','next':'/create/'})
        self.assertRedirects(response,'/create/')

    def test_login_rejects_external_next_redirect(self):
        response=self.client.post(reverse('login'), {'username':'tester','password':'StrongPass123!','next':'//evil.example'})
        self.assertRedirects(response,reverse('dashboard'))

    def test_homepage_renders_with_cyrillic_city_slug(self):
        City.objects.create(name='Абакан', region='Республика Хакасия', slug='абакан')
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'citypill')

    def test_cyrillic_city_route_resolves_and_renders(self):
        city = City.objects.create(name='Абакан', region='Республика Хакасия', slug='абакан')
        response = self.client.get(reverse('city', args=[city.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Абакан')
        self.assertEqual(self.client.session.get('active_city_slug'), city.slug)

    def test_catalog_and_key_public_pages_render(self):
        for path in ['/catalog/', '/legal/terms/', '/legal/privacy/']:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)

    def test_listing_detail_renders(self):
        response = self.client.get(reverse('listing_detail', args=[self.listing.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Устранить протечку')

    def test_registration_and_login_flow(self):
        response = self.client.post('/register/', {
            'username': 'newuser',
            'email': 'newuser@example.com',
            'first_name': 'New',
            'last_name': 'User',
            'password': 'StrongPass123!',
            'accept_terms': 'on',
            'accept_privacy': 'on',
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(User.objects.filter(username='newuser').exists())
        consent = UserConsent.objects.get(user__username='newuser')
        self.assertEqual(consent.terms_version, 'draft-1')
        self.assertEqual(consent.privacy_policy_version, 'draft-1')
        self.client.logout()
        response = self.client.post('/login/', {
            'username': 'newuser',
            'password': 'StrongPass123!',
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue('_auth_user_id' in self.client.session)


    def test_registration_rejects_duplicate_email_case_insensitively(self):
        User.objects.create_user(username='existing_email', email='taken@example.com', password='StrongPass123!')
        response = self.client.post('/register/', {
            'username': 'another_user',
            'email': 'TAKEN@example.com',
            'first_name': 'Another',
            'last_name': 'User',
            'password': 'StrongPass123!',
            'accept_terms': 'on',
            'accept_privacy': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='another_user').exists())
        self.assertContains(response, 'уже зарегистрирован')

    def test_registration_rejects_common_password(self):
        response = self.client.post('/register/', {
            'username': 'weak_password_user',
            'email': 'weak@example.com',
            'first_name': 'Weak',
            'last_name': 'User',
            'password': 'password123',
            'accept_terms': 'on',
            'accept_privacy': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='weak_password_user').exists())

    def test_listing_submission_enters_moderation(self):
        self.client.force_login(self.user)
        response = self.client.post('/create/', {
            'kind': 'service',
            'title': 'Нужен сантехник',
            'description': 'Устранить протечку под раковиной',
            'city': str(self.city.pk),
            'category_ref': str(self.leaf.pk),
            'distribution_scope': 'one',
            'privacy_consent': 'on',
        })
        self.assertRedirects(response, reverse('dashboard'))
        created = Listing.objects.get(title='Нужен сантехник')
        self.assertEqual(created.status, 'moderation')
        self.assertEqual(created.category, self.leaf.name)

    def test_listing_submission_can_target_multiple_regions(self):
        self.client.force_login(self.user)
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan-regional-target')
        moscow = City.objects.create(name='Москва', region='Москва', slug='moscow-regional-target')
        response = self.client.post('/create/', {
            'kind': 'service', 'title': 'Услуги по регионам',
            'description': 'Работаем в нескольких регионах',
            'city': str(self.city.pk), 'category_ref': str(self.leaf.pk),
            'distribution_scope': 'regions',
            'target_regions': [self.city.region, kazan.region],
            'privacy_consent': 'on',
        })
        self.assertRedirects(response, reverse('dashboard'))
        created = Listing.objects.get(title='Услуги по регионам')
        self.assertEqual(created.distribution_scope, 'regions')
        self.assertEqual(created.target_regions, [self.city.region, kazan.region])
        self.assertEqual(set(cities_for_listing(created).values_list('name', flat=True)), {'Пермь', 'Казань'})
        self.assertNotIn('Москва', cities_for_listing(created).values_list('name', flat=True))

    def test_listing_submission_requires_region_selection_for_region_scope(self):
        self.client.force_login(self.user)
        response = self.client.post('/create/', {
            'kind': 'service', 'title': 'Публикация без региона', 'description': 'Описание',
            'city': str(self.city.pk), 'category_ref': str(self.leaf.pk),
            'distribution_scope': 'regions', 'privacy_consent': 'on',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Listing.objects.filter(title='Публикация без региона').exists())

    def test_listing_accepts_free_text_profession_without_catalog_match(self):
        self.client.force_login(self.user)
        response=self.client.post('/create/', {'kind':'service','title':'Нужен помощник по участку','description':'Уборка и вывоз веток','city':str(self.city.pk),'category_ref':'Уборщик территории','distribution_scope':'one','privacy_consent':'on'})
        self.assertRedirects(response, reverse('dashboard'))
        created=Listing.objects.get(title='Нужен помощник по участку')
        self.assertEqual(created.category,'Уборщик территории')
        self.assertIsNone(created.category_ref)

    def test_browser_city_detection_sets_active_city(self):
        response=self.client.post(reverse('detect_city'), {'city_name':'Пермь'})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['ok'])
        self.assertEqual(self.client.session.get('active_city_slug'),self.city.slug)

    def test_browser_city_detection_does_not_accept_unknown_city(self):
        response=self.client.post(reverse('detect_city'), {'city_name':'Несуществующий город'})
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json()['ok'])
        self.assertNotIn('active_city_slug',self.client.session)

    def test_homepage_prioritizes_creating_an_ad(self):
        response=self.client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Разместить объявление')
        self.assertContains(response,'Что вы хотите предложить?')

    def test_catalog_search_and_filters(self):
        response = self.client.get('/catalog/?q=протечку&city=perm&kind=service&category=leaks')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Устранить протечку')

    def test_category_page_includes_nested_category_listings(self):
        response = self.client.get(reverse('category', args=[self.root.slug]), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Устранить протечку')

    def test_authenticated_user_can_comment_on_listing(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('add_comment', args=[self.listing.pk]), {'body': 'Актуально?'})
        self.assertRedirects(response, reverse('listing_detail', args=[self.listing.pk]))
        self.assertTrue(Comment.objects.filter(listing=self.listing, author=self.user, body='Актуально?').exists())

    def test_referral_redirect_records_click(self):
        partner = PartnerProgram.objects.create(name='Партнёр доставки')
        link = ReferralLink.objects.create(partner=partner, city=self.city, url='https://example.com/join')
        response = self.client.get(reverse('go_referral', args=[link.pk]) + f'?city={self.city.pk}&source=smoke_test')
        self.assertRedirects(response, 'https://example.com/join', fetch_redirect_response=False)
        from market.models import ReferralClick
        self.assertTrue(ReferralClick.objects.filter(referral_link=link, city=self.city, source='smoke_test').exists())

    def test_owner_can_submit_draft_for_moderation_only_with_post(self):
        self.listing.status = 'draft'
        self.listing.save(update_fields=['status'])
        self.client.force_login(self.user)
        response = self.client.get(reverse('publish_listing', args=[self.listing.pk]))
        self.assertEqual(response.status_code, 405)
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, 'draft')
        response = self.client.post(reverse('publish_listing', args=[self.listing.pk]))
        self.assertRedirects(response, reverse('dashboard'))
        self.listing.refresh_from_db()
        self.assertEqual(self.listing.status, 'moderation')

    def test_user_cannot_submit_another_users_listing(self):
        other = User.objects.create_user(username='other', password='StrongPass123!')
        self.client.force_login(other)
        response = self.client.post(reverse('publish_listing', args=[self.listing.pk]))
        self.assertEqual(response.status_code, 404)

    def test_register_and_login_pages_render(self):
        self.assertEqual(self.client.get('/register/').status_code, 200)
        self.assertEqual(self.client.get('/login/').status_code, 200)

    def test_hashtag_normalization(self):
        self.assertEqual(make_hashtag('Сантехник'), '#сантехник')
        self.assertEqual(make_hashtag('Пермский край'), '#пермский_край')

    def test_full_category_path(self):
        self.assertEqual(self.leaf.full_path, 'Мастера по ремонту → Сантехники → Устранение протечек')

    def test_post_contains_leaf_and_geo_tags(self):
        text = build_post_text(self.listing, self.city)
        self.assertIn('#устранение_протечек', text)
        self.assertIn('#пермь', text)
        self.assertIn('#пермский_край', text)

    def test_queue_social_publications_expands_selected_regions(self):
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan-queue')
        moscow = City.objects.create(name='Москва', region='Москва', slug='moscow-queue')
        vk_perm = SocialChannel.objects.create(city=self.city, platform='vk', name='Пермь VK', external_id='12345', credential_env_key='TEST_VK_TOKEN', is_active=True)
        vk_kazan = SocialChannel.objects.create(city=kazan, platform='vk', name='Казань VK', external_id='12346', credential_env_key='TEST_VK_TOKEN', is_active=True)
        SocialChannel.objects.create(city=moscow, platform='vk', name='Москва VK', external_id='12347', credential_env_key='TEST_VK_TOKEN', is_active=True)
        listing = Listing.objects.create(
            author=self.user, kind='service', title='Региональная услуга',
            description='Описание', city=self.city, status='published',
            distribution_scope='regions', target_regions=[self.city.region, kazan.region],
            publish_now=True,
        )
        self.assertEqual(queue_social_publications(listing), 2)
        self.assertSetEqual(
            set(Publication.objects.filter(listing=listing).values_list('channel_id', flat=True)),
            {vk_perm.pk, vk_kazan.pk},
        )

    def test_queue_is_created_once_for_active_channel(self):
        channel = SocialChannel.objects.create(city=self.city, platform='telegram', name='Пермь', is_active=True)
        self.listing.platforms = ['telegram']
        self.listing.save(update_fields=['platforms'])
        self.assertEqual(queue_social_publications(self.listing), 1)
        self.assertEqual(queue_social_publications(self.listing), 0)
        self.assertEqual(Publication.objects.filter(listing=self.listing, channel=channel).count(), 1)

    def test_region_selection_persists_and_filters_catalog(self):
        perm = self.city
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan')
        other = Listing.objects.create(author=self.user, kind='job', title='Работа в Казани', description='Вакансия в Казани', city=kazan, status='published', distribution_scope='one')
        response = self.client.post(reverse('select_region'), {'city': perm.slug, 'next': '/catalog/'})
        self.assertRedirects(response, '/catalog/')
        self.assertEqual(self.client.session.get('active_city_slug'), 'perm')
        response = self.client.get('/catalog/')
        self.assertContains(response, 'Устранить протечку')
        self.assertNotContains(response, 'Работа в Казани')
        response = self.client.post(reverse('select_region'), {'city': kazan.slug, 'next': '/catalog/'})
        self.assertRedirects(response, '/catalog/')
        response = self.client.get('/catalog/')
        self.assertContains(response, 'Работа в Казани')
        self.assertNotContains(response, 'Устранить протечку')

    def test_all_city_and_selected_city_distribution_is_visible_in_selected_region(self):
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan')
        global_listing = Listing.objects.create(author=self.user, kind='gig', title='Вся Россия', description='Везде', city=self.city, status='published', distribution_scope='all')
        selected_listing = Listing.objects.create(author=self.user, kind='gig', title='Пермь и Казань', description='Два города', city=self.city, status='published', distribution_scope='selected')
        selected_listing.target_cities.add(kazan)
        self.client.post(reverse('select_region'), {'city': kazan.slug, 'next': '/catalog/'})
        response = self.client.get('/catalog/')
        self.assertContains(response, 'Вся Россия')
        self.assertContains(response, 'Пермь и Казань')

    def test_catalog_paginates_and_keeps_search_filters(self):
        for index in range(22):
            Listing.objects.create(author=self.user, kind='job', title=f'Вакансия {index}', description='Проверка каталога', city=self.city, status='published')
        response = self.client.get('/catalog/?city=perm&kind=job&q=Вакансия&page=2')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertEqual(response.context['page_obj'].paginator.count, 22)
        self.assertIn('city=perm', response.context['query_string'])
        self.assertIn('kind=job', response.context['query_string'])

    @patch('market.management.commands.publish_social_queue._post_json')
    def test_telegram_publication_uses_channel_token_and_records_message(self, post_json):
        channel = SocialChannel.objects.create(city=self.city, platform='telegram', name='Пермь', external_id='@perm_jobs', credential_env_key='TEST_TELEGRAM_TOKEN', is_active=True)
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {'TEST_TELEGRAM_TOKEN': 'test-token'}):
            post_json.return_value = {'ok': True, 'result': {'message_id': 123}}
            self.assertEqual(send_publication(publication), '123')
        post_json.assert_called_once()
        self.assertIn('sendMessage', post_json.call_args.args[0])

    @patch('market.management.commands.publish_social_queue._post_json')
    def test_ok_publication_signs_request_and_posts_to_group(self, post_json):
        channel = SocialChannel.objects.create(
            city=self.city, platform='ok', name='Пермь OK', external_id='123456789',
            credential_env_key='TEST_OK_TOKEN', is_active=True,
        )
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {
            'TEST_OK_TOKEN': 'test-ok-token',
            'OK_APPLICATION_KEY': 'public-key',
            'OK_APPLICATION_SECRET': 'application-secret',
        }):
            post_json.return_value = {'id': 'ok-topic-123'}
            self.assertEqual(send_publication(publication), 'ok-topic-123')
        post_json.assert_called_once()
        self.assertEqual(post_json.call_args.args[0], 'https://api.ok.ru/fb.do')
        params = post_json.call_args.args[1]
        self.assertEqual(params['method'], 'mediatopic.post')
        self.assertEqual(params['gid'], '123456789')
        self.assertEqual(params['type'], 'GROUP_THEME')
        self.assertIn('Тестовая публикация', params['attachment'])
        self.assertEqual(len(params['sig']), 32)

    def test_ok_publication_requires_application_credentials(self):
        channel = SocialChannel.objects.create(
            city=self.city, platform='ok', name='Пермь OK', external_id='123456789',
            credential_env_key='TEST_OK_TOKEN', is_active=True,
        )
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {'TEST_OK_TOKEN': 'test-ok-token'}, clear=True):
            with self.assertRaisesRegex(ValueError, 'OK_APPLICATION_KEY'):
                send_publication(publication)

    @patch('market.management.commands.publish_social_queue._post_json_body')
    def test_max_publication_uses_official_bot_api_and_records_message(self, post_json):
        channel = SocialChannel.objects.create(
            city=self.city, platform='max', name='Пермь MAX', external_id='987654321',
            credential_env_key='TEST_MAX_TOKEN', is_active=True,
        )
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {'TEST_MAX_TOKEN': 'test-max-token'}):
            post_json.return_value = {'message': {'body': {'mid': 'max-message-123'}}}
            self.assertEqual(send_publication(publication), 'max-message-123')
        post_json.assert_called_once()
        self.assertIn('platform-api2.max.ru/messages?chat_id=987654321', post_json.call_args.args[0])
        self.assertEqual(post_json.call_args.args[2]['Authorization'], 'test-max-token')

    def test_max_publication_rejects_non_numeric_channel_id(self):
        channel = SocialChannel.objects.create(
            city=self.city, platform='max', name='Пермь MAX', external_id='@invalid',
            credential_env_key='TEST_MAX_TOKEN', is_active=True,
        )
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {'TEST_MAX_TOKEN': 'test-max-token'}):
            with self.assertRaisesRegex(ValueError, 'числовой ID'):
                send_publication(publication)

    def test_social_publication_waits_when_token_is_not_configured(self):
        channel = SocialChannel.objects.create(city=self.city, platform='telegram', name='Пермь', external_id='@perm_jobs', credential_env_key='MISSING_TEST_TOKEN', is_active=True)
        publication = Publication.objects.create(listing=self.listing, channel=channel, post_text='Тестовая публикация')
        with patch.dict('os.environ', {}, clear=True):
            self.assertIsNone(send_publication(publication))

    def test_catalog_all_cities_option_overrides_saved_region(self):
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan')
        Listing.objects.create(author=self.user, kind='job', title='Казанская вакансия', description='Работа', city=kazan, status='published')
        self.client.post(reverse('select_region'), {'city': self.city.slug, 'next': '/catalog/'})
        response = self.client.get('/catalog/?city=')
        self.assertContains(response, 'Казанская вакансия')
        self.assertContains(response, 'Устранить протечку')

    def test_region_switch_from_city_page_opens_new_city(self):
        kazan = City.objects.create(name='Казань', region='Республика Татарстан', slug='kazan')
        response = self.client.post(reverse('select_region'), {'city': kazan.slug, 'next': reverse('city', args=[self.city.slug])})
        self.assertRedirects(response, reverse('city', args=[kazan.slug]))
        self.assertEqual(self.client.session.get('active_city_slug'), kazan.slug)

    def test_select_all_russia_from_city_page_opens_catalog(self):
        response = self.client.post(reverse('select_region'), {'city': '', 'next': reverse('city', args=[self.city.slug])})
        self.assertRedirects(response, reverse('catalog'))
        self.assertNotIn('active_city_slug', self.client.session)

    def test_logout_requires_post(self):
        client = Client()
        client.force_login(self.user)
        response = client.get('/logout/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue('_auth_user_id' in client.session)
        response = client.post('/logout/')
        self.assertEqual(response.status_code, 302)
        self.assertFalse('_auth_user_id' in client.session)

    def test_header_has_searchable_city_picker(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Выберите город')
        self.assertContains(response, 'regionDialog')
        self.assertContains(response, 'regionSearch')
        self.assertContains(response, 'Начните вводить название города')
        self.assertContains(response, 'Пермь')

    def test_city_page_paginates_listings(self):
        for index in range(21):
            Listing.objects.create(author=self.user, kind='job', title=f'Пермская вакансия {index}', description='Работа в Перми', city=self.city, status='published')
        response = self.client.get(reverse('city', args=[self.city.slug]) + '?page=2')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertEqual(response.context['page_obj'].paginator.count, 22)
        self.assertContains(response, 'Страница 2 из 2')

    def test_category_page_paginates_listings(self):
        for index in range(21):
            Listing.objects.create(author=self.user, kind='service', title=f'Услуга {index}', description='Проверка', city=self.city, category_ref=self.leaf, status='published')
        response = self.client.get(reverse('category', args=[self.root.slug]) + '?page=2', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['page_obj'].number, 2)
        self.assertEqual(response.context['page_obj'].paginator.count, 22)
        self.assertContains(response, 'Страница 2 из 2')

    def test_public_employer_profile_shows_only_public_active_listings(self):
        private_listing = Listing.objects.create(author=self.user, kind='job', title='Скрытое объявление', description='Не показывать', city=self.city, status='published', anonymous=True)
        response = self.client.get(reverse('employer_profile', args=[self.user.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Устранить протечку')
        self.assertNotContains(response, 'Скрытое объявление')
        self.assertContains(response, 'активных объявлений')
        self.assertEqual(response.context['listing_count'], 1)

    def test_job_applications_are_saved_once_and_visible_in_dashboard(self):
        job = Listing.objects.create(author=self.user, kind='job', title='Работа в офисе', description='Полная занятость', city=self.city, status='published')
        candidate = User.objects.create_user(username='candidate', password='StrongPass123!')
        self.client.force_login(candidate)
        response = self.client.post(reverse('apply_to_listing', args=[job.pk]), {'message':'Есть опыт работы'})
        self.assertRedirects(response, reverse('listing_detail', args=[job.pk]))
        self.assertEqual(Application.objects.filter(listing=job, applicant=candidate).count(), 1)
        self.client.post(reverse('apply_to_listing', args=[job.pk]), {'message':'Повторный отклик'})
        self.assertEqual(Application.objects.filter(listing=job, applicant=candidate).count(), 1)
        self.client.get(reverse('dashboard'))
        self.assertEqual(Application.objects.get(listing=job, applicant=candidate).message, 'Есть опыт работы')

    def test_listing_owner_cannot_apply_to_own_job(self):
        job = Listing.objects.create(author=self.user, kind='job', title='Моя вакансия', description='Описание', city=self.city, status='published')
        self.client.force_login(self.user)
        self.client.post(reverse('apply_to_listing', args=[job.pk]), {'message':'Сам откликаюсь'})
        self.assertFalse(Application.objects.filter(listing=job, applicant=self.user).exists())

    def test_catalog_supports_salary_schedule_district_and_sort_filters(self):
        Listing.objects.create(author=self.user, kind='job', title='Вакансия с оплатой', description='Тест', city=self.city, salary_from=80000, salary_to=100000, schedule='Сменный график', location_details='Индустриальный район', distribution_scope='all', status='published')
        response=self.client.get('/catalog/?city=&salary_min=70000&salary_max=110000&schedule=сменный&district=Индустриальный&sort=salary_high')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Вакансия с оплатой')
        self.assertEqual(response.context['sort'],'salary_high')

    def test_listing_owner_can_update_application_status(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Вакансия',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='applicant',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        self.client.force_login(self.user)
        response=self.client.post(reverse('update_application_status',args=[application.pk]),{'status':'accepted'})
        self.assertRedirects(response,reverse('dashboard'))
        application.refresh_from_db()
        self.assertEqual(application.status,'accepted')

    def test_other_user_cannot_update_application_status(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Вакансия',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='applicant',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        stranger=User.objects.create_user(username='stranger',password='StrongPass123!')
        self.client.force_login(stranger)
        response=self.client.post(reverse('update_application_status',args=[application.pk]),{'status':'accepted'})
        self.assertEqual(response.status_code,404)
        application.refresh_from_db()
        self.assertEqual(application.status,'new')

    def test_candidate_profile_is_private_by_default_and_can_be_published(self):
        candidate=User.objects.create_user(username='candidate',password='StrongPass123!',email='candidate@example.test')
        profile=CandidateProfile.objects.create(user=candidate,profession='Водитель',city=self.city,about='Опытный водитель')
        response=self.client.get(reverse('candidate_profile',args=[candidate.pk]))
        self.assertEqual(response.status_code,404)
        profile.public=True; profile.save()
        response=self.client.get(reverse('candidate_profile',args=[candidate.pk]))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Водитель')
        self.assertNotContains(response,candidate.email)

    def test_candidate_profile_edit_requires_login_and_saves(self):
        candidate=User.objects.create_user(username='candidate',password='StrongPass123!')
        response=self.client.get(reverse('edit_candidate_profile'))
        self.assertEqual(response.status_code,302)
        self.client.force_login(candidate)
        response=self.client.post(reverse('edit_candidate_profile'),{'profession':'Сварщик','city':self.city.pk,'experience':'5 лет','about':'Опыт','salary_min':'70000','salary_max':'100000','public':'on'})
        self.assertRedirects(response,reverse('dashboard'))
        profile=CandidateProfile.objects.get(user=candidate)
        self.assertTrue(profile.public)
        self.assertEqual(profile.profession,'Сварщик')

    def test_candidate_directory_shows_only_public_profiles_in_selected_city(self):
        other=City.objects.create(name='Кунгур',region='Пермский край',slug='kungur')
        visible=User.objects.create_user(username='visible',password='StrongPass123!')
        hidden=User.objects.create_user(username='hidden',password='StrongPass123!')
        elsewhere=User.objects.create_user(username='elsewhere',password='StrongPass123!')
        CandidateProfile.objects.create(user=visible,profession='Электрик',city=self.city,public=True)
        CandidateProfile.objects.create(user=hidden,profession='Сварщик',city=self.city,public=False)
        CandidateProfile.objects.create(user=elsewhere,profession='Электрик',city=other,public=True)
        session=self.client.session
        session['active_city_slug']=self.city.slug
        session.save()
        response=self.client.get(reverse('candidate_directory'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'visible')
        self.assertNotContains(response,f'/candidate/{hidden.pk}/')
        self.assertNotContains(response,f'/candidate/{elsewhere.pk}/')

    def test_candidate_directory_searches_profession(self):
        candidate=User.objects.create_user(username='candidate',password='StrongPass123!')
        CandidateProfile.objects.create(user=candidate,profession='Электрик',city=self.city,public=True)
        response=self.client.get(reverse('candidate_directory')+'?q=электрик')
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'candidate')


    @override_settings(IP_GEOLOCATION_URL='')
    def test_ip_geolocation_is_disabled_without_a_local_provider(self):
        with patch('market.middleware.requests.get') as geo:
            response = self.client.get('/', REMOTE_ADDR='8.8.8.8')
        self.assertEqual(response.status_code, 200)
        geo.assert_not_called()

    @override_settings(IP_GEOLOCATION_URL='https://geo.example.ru/{ip}')
    def test_ip_geolocation_selects_matching_russian_city(self):
        with patch('market.middleware.requests.get') as geo:
            geo.return_value.status_code=200
            geo.return_value.json.return_value={'country_code':'RU','city':'Perm'}
            response=self.client.get('/',REMOTE_ADDR='8.8.8.8')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.session.get('active_city_slug'),self.city.slug)
        self.assertTrue(self.client.session.get('_region_auto_detected'))
        geo.assert_called_once()

    @override_settings(IP_GEOLOCATION_URL='https://geo.example.ru/{ip}')
    def test_ip_geolocation_resolves_english_moscow_to_russian_city(self):
        City.objects.create(name='Москва', region='Москва', slug='москва')
        with patch('market.middleware.requests.get') as geo:
            geo.return_value.status_code = 200
            geo.return_value.json.return_value = {'country_code': 'RU', 'city': 'Moscow'}
            response = self.client.get('/', REMOTE_ADDR='8.8.8.8')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session.get('active_city_slug'), 'москва')
        self.assertTrue(self.client.session.get('_region_auto_detected'))

    def test_ip_geolocation_does_not_override_manual_city(self):
        kazan=City.objects.create(name='Казань',region='Республика Татарстан',slug='kazan')
        session=self.client.session
        session['active_city_slug']=kazan.slug
        session['_region_selected_manually']=True
        session.save()
        with patch('market.middleware.requests.get') as geo:
            self.client.get('/',REMOTE_ADDR='8.8.8.8')
        self.assertEqual(self.client.session.get('active_city_slug'),kazan.slug)
        geo.assert_not_called()

    @override_settings(IP_GEOLOCATION_URL='https://geo.example.ru/{ip}')
    def test_ip_geolocation_ignores_non_russian_visitors(self):
        with patch('market.middleware.requests.get') as geo:
            geo.return_value.status_code=200
            geo.return_value.json.return_value={'country_code':'NL','city':'Amsterdam'}
            response=self.client.get('/',REMOTE_ADDR='8.8.8.8')
        self.assertEqual(response.status_code,200)
        self.assertNotIn('active_city_slug',self.client.session)

    def test_profession_suggestions_search_categories_and_existing_listings(self):
        Listing.objects.create(author=self.user,kind='service',title='Нужен помощник',description='Работа',city=self.city,category='Уборщик территории',status='published')
        response=self.client.get(reverse('profession_suggestions')+'?q=Уборщик')
        self.assertEqual(response.status_code,200)
        self.assertIn('Уборщик территории',response.json()['results'])


    def test_application_message_is_created_from_initial_cover_letter(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Вакансия с перепиской',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='message_candidate',password='StrongPass123!')
        self.client.force_login(candidate)
        self.client.post(reverse('apply_to_listing',args=[job.pk]),{'message':'Готов обсудить условия'})
        application=Application.objects.get(listing=job,applicant=candidate)
        self.assertTrue(ApplicationMessage.objects.filter(application=application,sender=candidate,body='Готов обсудить условия').exists())

    def test_application_participants_can_message_and_messages_are_marked_read(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Вакансия для диалога',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='chat_candidate',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate,message='Первичный отклик')
        self.client.force_login(candidate)
        response=self.client.post(reverse('application_conversation',args=[application.pk]),{'body':'Когда можно приступить?'})
        self.assertRedirects(response,reverse('application_conversation',args=[application.pk]))
        sent=ApplicationMessage.objects.get(application=application,body='Когда можно приступить?')
        self.assertEqual(sent.sender,candidate)
        self.client.force_login(self.user)
        response=self.client.get(reverse('application_conversation',args=[application.pk]))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Первичный отклик')
        sent.refresh_from_db()
        self.assertIsNotNone(sent.read_at)
        self.assertEqual(response.context['application'].status,'viewed')
        response=self.client.post(reverse('application_conversation',args=[application.pk]),{'body':'Можем начать в понедельник'})
        self.assertRedirects(response,reverse('application_conversation',args=[application.pk]))
        self.assertTrue(ApplicationMessage.objects.filter(application=application,sender=self.user,body='Можем начать в понедельник').exists())

    def test_unrelated_user_cannot_open_application_conversation(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Закрытая переписка',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='private_candidate',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        stranger=User.objects.create_user(username='private_stranger',password='StrongPass123!')
        self.client.force_login(stranger)
        response=self.client.get(reverse('application_conversation',args=[application.pk]))
        self.assertEqual(response.status_code,404)

    def test_message_inbox_shows_user_conversations_and_unread_count(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Сообщения в кабинете',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='inbox_candidate',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        ApplicationMessage.objects.create(application=application,sender=candidate,body='Новое сообщение')
        self.client.force_login(self.user)
        response=self.client.get(reverse('my_messages'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Сообщения в кабинете')
        self.assertEqual(response.context['unread_message_count'],1)

    def test_message_inbox_sorts_by_latest_message_not_application_creation(self):
        from django.utils import timezone
        from datetime import timedelta
        job=Listing.objects.create(author=self.user,kind='job',title='Вакансия для сортировки',description='Описание',city=self.city,status='published')
        older_candidate=User.objects.create_user(username='older_inbox_candidate',password='StrongPass123!')
        newer_candidate=User.objects.create_user(username='newer_inbox_candidate',password='StrongPass123!')
        older_application=Application.objects.create(listing=job,applicant=older_candidate)
        newer_application=Application.objects.create(listing=job,applicant=newer_candidate)
        ApplicationMessage.objects.create(application=older_application,sender=older_candidate,body='Последнее сообщение в старом диалоге')
        ApplicationMessage.objects.create(application=newer_application,sender=newer_candidate,body='Первое сообщение в новом диалоге')
        ApplicationMessage.objects.filter(application=older_application).update(created_at=timezone.now()+timedelta(minutes=1))
        self.client.force_login(self.user)
        response=self.client.get(reverse('my_messages'))
        self.assertEqual(response.status_code,200)
        ordered=[item['application'].pk for item in response.context['conversations']]
        self.assertEqual(ordered[0],older_application.pk)
        self.assertEqual(response.context['conversations'][0]['unread_count'],1)


    def test_only_completed_application_participants_can_leave_reviews(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Работа с отзывом',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='review_candidate',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate,status='accepted')
        self.client.force_login(candidate)
        response=self.client.get(reverse('submit_review',args=[application.pk]))
        self.assertEqual(response.status_code,404)
        self.client.force_login(self.user)
        self.client.post(reverse('update_application_status',args=[application.pk]),{'status':'completed'})
        application.refresh_from_db()
        self.assertEqual(application.status,'completed')
        self.client.force_login(candidate)
        response=self.client.post(reverse('submit_review',args=[application.pk]),{'rating':'5','body':'Всё прошло отлично'})
        self.assertRedirects(response,reverse('application_conversation',args=[application.pk]))
        review=Review.objects.get(application=application,reviewer=candidate)
        self.assertEqual(review.reviewee,self.user)
        self.assertEqual(review.rating,5)
        self.assertFalse(review.is_published)

    def test_review_is_unique_per_application_and_requires_participant(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Проверка отзывов',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='review_owner',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate,status='completed')
        stranger=User.objects.create_user(username='review_stranger',password='StrongPass123!')
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse('submit_review',args=[application.pk])).status_code,404)
        self.client.force_login(candidate)
        self.client.post(reverse('submit_review',args=[application.pk]),{'rating':'4','body':'Хорошо'})
        self.client.post(reverse('submit_review',args=[application.pk]),{'rating':'3','body':'Второй отзыв'})
        self.assertEqual(Review.objects.filter(application=application,reviewer=candidate).count(),1)

    def test_public_profile_shows_only_moderated_reviews(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Публичная оценка',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='review_writer',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate,status='completed')
        Review.objects.create(application=application,reviewer=candidate,reviewee=self.user,rating=5,body='Отличный работодатель')
        response=self.client.get(reverse('employer_profile',args=[self.user.pk]))
        self.assertNotContains(response,'Отличный работодатель')
        Review.objects.filter(application=application).update(is_published=True)
        response=self.client.get(reverse('employer_profile',args=[self.user.pk]))
        self.assertContains(response,'Отличный работодатель')
        self.assertEqual(response.context['average_rating'],5.0)

    def test_application_cannot_be_completed_before_acceptance(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Проверка переходов',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='transition_candidate',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate,status='new')
        self.client.force_login(self.user)
        self.client.post(reverse('update_application_status',args=[application.pk]),{'status':'completed'})
        application.refresh_from_db()
        self.assertEqual(application.status,'new')


    def test_health_endpoint_checks_database_and_reports_storage_type(self):
        response=self.client.get(reverse('health'))
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['database'],'ok')
        self.assertIn('database_is_postgresql', response.json())
        self.assertIn('database_engine', response.json())
        self.assertNotIn('persistent_database', response.json())


    def test_public_listing_form_exposes_region_targeting_but_hides_private_settings(self):
        plan = PricingPlan.objects.create(code='priority-test', title='Приоритетное размещение', price=399, cities_included=1)
        self.client.force_login(self.user)
        response = self.client.get(reverse('create_listing'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="distribution_scope"')
        self.assertContains(response, 'name="target_cities"')
        self.assertContains(response, 'name="target_regions"')
        for private_field in ['pricing_plan', 'platforms', 'partner_program', 'referral_link']:
            self.assertNotContains(response, f'name="{private_field}"')
        response = self.client.post(reverse('create_listing'), {
            'kind': 'service', 'title': 'Обычное объявление', 'description': 'Описание услуги',
            'city': str(self.city.pk), 'category_ref': 'Нестандартная услуга',
            'distribution_scope': 'one', 'pricing_plan': str(plan.pk), 'privacy_consent': 'on',
        })
        self.assertEqual(response.status_code, 302)
        listing = Listing.objects.get(title='Обычное объявление')
        self.assertEqual(listing.status, 'moderation')
        self.assertTrue(listing.publish_now)
        self.assertEqual(listing.platforms, [])
        self.assertFalse(Payment.objects.filter(listing=listing).exists())

    def test_start_payment_uses_checkout_redirect_and_keeps_payment_private(self):
        plan=PricingPlan.objects.create(code='checkout-test',title='Тариф',price=199,cities_included=1)
        payment=Payment.objects.create(user=self.user,listing=self.listing,plan=plan,amount=199)
        self.client.force_login(self.user)
        with patch('market.views.create_checkout',return_value='https://pay.example/redirect'):
            response=self.client.get(reverse('start_payment',args=[payment.pk]))
        self.assertEqual(response.status_code,302)
        self.assertEqual(response.url,'https://pay.example/redirect')
        other=User.objects.create_user(username='payment_other',password='StrongPass123!')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('payment_status',args=[payment.pk])).status_code,404)

    def test_payment_page_explains_missing_yookassa_credentials(self):
        plan=PricingPlan.objects.create(code='not-configured',title='Тариф',price=149,cities_included=1)
        payment=Payment.objects.create(user=self.user,listing=self.listing,plan=plan,amount=149)
        self.client.force_login(self.user)
        with patch('market.views.create_checkout',side_effect=PaymentGatewayNotConfigured('Платёжный шлюз ещё не подключён.')):
            response=self.client.get(reverse('start_payment',args=[payment.pk]))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'YOOKASSA_SHOP_ID')

    def test_yookassa_webhook_verifies_payment_before_publishing_listing(self):
        plan=PricingPlan.objects.create(code='webhook-test',title='Тариф',price=299,cities_included=1)
        listing=Listing.objects.create(author=self.user,kind='service',title='Ожидает оплату',description='Описание',city=self.city,pricing_plan=plan,status='draft')
        payment=Payment.objects.create(user=self.user,listing=listing,plan=plan,amount=299,provider_id='yoo-test-123')
        payload={'event':'payment.succeeded','object':{'id':'yoo-test-123','status':'succeeded'}}
        with patch('market.views.verify_payment',return_value='succeeded'):
            response=self.client.post(reverse('yookassa_webhook'),data=json.dumps(payload),content_type='application/json')
        self.assertEqual(response.status_code,200)
        payment.refresh_from_db()
        listing.refresh_from_db()
        self.assertEqual(payment.status,'succeeded')
        self.assertEqual(listing.status,'moderation')

    def test_yookassa_webhook_rejects_unknown_payment(self):
        payload={'event':'payment.succeeded','object':{'id':'missing-payment'}}
        response=self.client.post(reverse('yookassa_webhook'),data=json.dumps(payload),content_type='application/json')
        self.assertEqual(response.status_code,404)


    def test_vk_sender_normalizes_group_id_and_records_remote_post(self):
        channel=SocialChannel.objects.create(city=self.city,platform='vk',name='VK Пермь',external_id='club12345',credential_env_key='VK_ACCESS_TOKEN',is_active=True)
        publication=Publication.objects.create(listing=self.listing,channel=channel,post_text='Тестовая публикация',status='queued')
        with patch.dict(os.environ,{'VK_ACCESS_TOKEN':'test-token'}), patch('market.management.commands.publish_social_queue._post_json',return_value={'response':{'post_id':987}}) as api:
            external_id=send_publication(publication)
        self.assertEqual(external_id,'987')
        self.assertEqual(api.call_args.args[1]['owner_id'],'-12345')

    def test_telegram_sender_rejects_text_over_platform_limit(self):
        channel=SocialChannel.objects.create(city=self.city,platform='telegram',name='Telegram Пермь',external_id='@perm_jobs',credential_env_key='TELEGRAM_BOT_TOKEN',is_active=True)
        publication=Publication.objects.create(listing=self.listing,channel=channel,post_text='x'*4097,status='queued')
        with patch.dict(os.environ,{'TELEGRAM_BOT_TOKEN':'test-token'}):
            with self.assertRaises(ValueError):
                send_publication(publication)

    def test_social_sender_waits_without_token_and_rejects_invalid_vk_group_id(self):
        channel=SocialChannel.objects.create(city=self.city,platform='vk',name='VK без ID',external_id='not-a-group',credential_env_key='VK_ACCESS_TOKEN',is_active=True)
        publication=Publication.objects.create(listing=self.listing,channel=channel,post_text='Тест',status='queued')
        with patch.dict(os.environ,{'VK_ACCESS_TOKEN':''}):
            self.assertIsNone(send_publication(publication))
        with patch.dict(os.environ,{'VK_ACCESS_TOKEN':'test-token'}):
            with self.assertRaises(ValueError):
                send_publication(publication)


    def test_admin_approval_sends_to_all_connected_city_channels(self):
        vk = SocialChannel.objects.create(city=self.city, platform='vk', name='VK Пермь', external_id='12345', credential_env_key='VK_ACCESS_TOKEN', is_active=True)
        telegram = SocialChannel.objects.create(city=self.city, platform='telegram', name='Telegram Пермь', external_id='@perm_jobs', credential_env_key='TELEGRAM_BOT_TOKEN', is_active=True)
        listing = Listing.objects.create(author=self.user, kind='service', title='Пост после модерации', description='Описание', city=self.city, category='Мастер', status='moderation', publish_now=True, platforms=[])
        request = RequestFactory().post('/admin/')
        SessionMiddleware(lambda req: None).process_request(request)
        request.session.save()
        MessageMiddleware(lambda req: None).process_request(request)
        request.user = self.user
        model_admin = ListingAdmin(Listing, AdminSite())
        with patch('market.admin.send_publication', side_effect=['vk-post-555', 'tg-message-777']):
            model_admin.approve_listings(request, Listing.objects.filter(pk=listing.pk))
        listing.refresh_from_db()
        self.assertEqual(listing.status, 'published')
        self.assertEqual(Publication.objects.filter(listing=listing, status='sent').count(), 2)
        self.assertEqual(Publication.objects.get(listing=listing, channel=vk).external_post_id, 'vk-post-555')
        self.assertEqual(Publication.objects.get(listing=listing, channel=telegram).external_post_id, 'tg-message-777')

    def test_admin_cannot_publish_paid_listing_without_successful_payment(self):
        plan=PricingPlan.objects.create(code='admin-paid-guard',title='Платный тариф',price=500,cities_included=1)
        listing=Listing.objects.create(author=self.user,kind='service',title='Неоплаченное объявление',description='Описание',city=self.city,pricing_plan=plan,status='moderation',publish_now=True)
        request=RequestFactory().post('/admin/')
        SessionMiddleware(lambda req: None).process_request(request)
        request.session.save()
        MessageMiddleware(lambda req: None).process_request(request)
        request.user=self.user
        model_admin=ListingAdmin(Listing,AdminSite())
        with patch('market.admin.send_publication') as sender:
            model_admin.approve_listings(request,Listing.objects.filter(pk=listing.pk))
        listing.refresh_from_db()
        self.assertEqual(listing.status,'draft')
        sender.assert_not_called()
        self.assertFalse(Publication.objects.filter(listing=listing).exists())


    def test_user_can_add_and_remove_listing_from_favorites(self):
        self.client.force_login(self.user)
        url=reverse('toggle_favorite',args=[self.listing.pk])
        response=self.client.post(url,{'next':reverse('listing_detail',args=[self.listing.pk])})
        self.assertRedirects(response,reverse('listing_detail',args=[self.listing.pk]))
        self.assertTrue(Favorite.objects.filter(user=self.user,listing=self.listing).exists())
        response=self.client.post(url,{'next':reverse('listing_detail',args=[self.listing.pk])})
        self.assertRedirects(response,reverse('listing_detail',args=[self.listing.pk]))
        self.assertFalse(Favorite.objects.filter(user=self.user,listing=self.listing).exists())

    def test_favorites_page_shows_only_current_users_published_listings(self):
        other=User.objects.create_user(username='favorite_other',password='StrongPass123!')
        Favorite.objects.create(user=self.user,listing=self.listing)
        other_listing=Listing.objects.create(author=other,kind='job',title='Чужое избранное',description='Описание',city=self.city,status='published')
        Favorite.objects.create(user=other,listing=other_listing)
        self.client.force_login(self.user)
        response=self.client.get(reverse('my_favorites'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,self.listing.title)
        self.assertNotContains(response,other_listing.title)

    def test_favorites_require_login_and_only_published_listings_can_be_saved(self):
        self.assertEqual(self.client.get(reverse('my_favorites')).status_code,302)
        draft=Listing.objects.create(author=self.user,kind='job',title='Черновик',description='Описание',city=self.city,status='draft')
        self.client.force_login(self.user)
        response=self.client.post(reverse('toggle_favorite',args=[draft.pk]))
        self.assertEqual(response.status_code,404)
        self.assertFalse(Favorite.objects.filter(user=self.user,listing=draft).exists())

    def test_listing_detail_knows_if_user_saved_the_listing(self):
        Favorite.objects.create(user=self.user,listing=self.listing)
        self.client.force_login(self.user)
        response=self.client.get(reverse('listing_detail',args=[self.listing.pk]))
        self.assertTrue(response.context['is_favorite'])


    def test_service_listing_accepts_private_enquiry_and_creates_chat(self):
        requester=User.objects.create_user(username='service_requester',password='StrongPass123!')
        self.client.force_login(requester)
        response=self.client.post(reverse('apply_to_listing',args=[self.listing.pk]),{'message':'Нужен ремонт сегодня'})
        self.assertRedirects(response,reverse('listing_detail',args=[self.listing.pk]))
        application=Application.objects.get(listing=self.listing,applicant=requester)
        self.assertTrue(ApplicationMessage.objects.filter(application=application,sender=requester,body='Нужен ремонт сегодня').exists())

    def test_service_listing_detail_has_private_request_action(self):
        response=self.client.get(reverse('listing_detail',args=[self.listing.pk]))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Запросить услугу')


    def test_sitemap_contains_published_listings_and_public_city_pages(self):
        response=self.client.get(reverse('sitemap'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,f'/listing/{self.listing.pk}/')
        self.assertContains(response,'/city/perm/')

    def test_robots_txt_excludes_private_areas_and_links_sitemap(self):
        response=self.client.get(reverse('robots_txt'))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Disallow: /admin/')
        self.assertContains(response,'Disallow: /dashboard/')
        self.assertContains(response,'Sitemap:')


    def test_user_can_report_another_users_published_listing_once(self):
        reporter=User.objects.create_user(username='reporter',password='StrongPass123!')
        self.client.force_login(reporter)
        response=self.client.post(reverse('report_listing',args=[self.listing.pk]),{'reason':'scam','details':'Подозрительные условия'})
        self.assertRedirects(response,reverse('listing_detail',args=[self.listing.pk]))
        report=ListingReport.objects.get(listing=self.listing,reporter=reporter)
        self.assertEqual(report.reason,'scam')
        self.assertEqual(report.status,'new')
        self.client.post(reverse('report_listing',args=[self.listing.pk]),{'reason':'spam'})
        self.assertEqual(ListingReport.objects.filter(listing=self.listing,reporter=reporter).count(),1)

    def test_user_cannot_report_own_listing_or_unpublished_listing(self):
        self.client.force_login(self.user)
        response=self.client.post(reverse('report_listing',args=[self.listing.pk]),{'reason':'spam'})
        self.assertRedirects(response,reverse('listing_detail',args=[self.listing.pk]))
        self.assertFalse(ListingReport.objects.exists())
        draft=Listing.objects.create(author=self.user,kind='job',title='Черновик для жалобы',description='Описание',city=self.city,status='draft')
        self.assertEqual(self.client.get(reverse('report_listing',args=[draft.pk])).status_code,404)

    def test_anonymous_user_must_login_to_report_listing(self):
        response=self.client.get(reverse('report_listing',args=[self.listing.pk]))
        self.assertEqual(response.status_code,302)
        self.assertIn('/login/',response.url)


    def test_application_creates_notification_for_listing_owner(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Отклик с уведомлением',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='notify_candidate',password='StrongPass123!')
        self.client.force_login(candidate)
        self.client.post(reverse('apply_to_listing',args=[job.pk]),{'message':'Готов выйти'})
        notification=Notification.objects.get(user=self.user)
        self.assertEqual(notification.title,'Новый отклик')
        self.assertIn('Отклик с уведомлением',notification.body)
        self.assertIn('/messages/',notification.url)

    def test_application_status_change_notifies_applicant(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Статус с уведомлением',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='status_notify',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        self.client.force_login(self.user)
        self.client.post(reverse('update_application_status',args=[application.pk]),{'status':'accepted'})
        notification=Notification.objects.get(user=candidate)
        self.assertEqual(notification.title,'Изменился статус отклика')
        self.assertIn('Приглашён',notification.body)

    def test_new_chat_message_notifies_other_participant(self):
        job=Listing.objects.create(author=self.user,kind='job',title='Чат с уведомлением',description='Описание',city=self.city,status='published')
        candidate=User.objects.create_user(username='chat_notify',password='StrongPass123!')
        application=Application.objects.create(listing=job,applicant=candidate)
        self.client.force_login(candidate)
        self.client.post(reverse('application_conversation',args=[application.pk]),{'body':'Здравствуйте'})
        notification=Notification.objects.get(user=self.user)
        self.assertEqual(notification.title,'Новое сообщение')

    def test_notification_open_marks_read_and_only_owner_can_open(self):
        notification=Notification.objects.create(user=self.user,title='Тест',body='Проверка',url=reverse('dashboard'))
        stranger=User.objects.create_user(username='notification_stranger',password='StrongPass123!')
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse('open_notification',args=[notification.pk])).status_code,404)
        self.client.force_login(self.user)
        response=self.client.get(reverse('open_notification',args=[notification.pk]))
        self.assertRedirects(response,reverse('dashboard'))
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)

    def test_mark_all_notifications_read_is_post_only(self):
        Notification.objects.create(user=self.user,title='Первое')
        Notification.objects.create(user=self.user,title='Второе')
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('mark_notifications_read')).status_code,405)
        response=self.client.post(reverse('mark_notifications_read'))
        self.assertRedirects(response,reverse('my_notifications'))
        self.assertFalse(Notification.objects.filter(user=self.user,is_read=False).exists())

    def test_login_is_temporarily_locked_after_five_failed_attempts(self):
        User.objects.create_user(username='lockout_tester', password='StrongPass123!')
        for _ in range(4):
            response = self.client.post(reverse('login'), {
                'username': 'lockout_tester',
                'password': 'incorrect-password',
            })
            self.assertEqual(response.status_code, 200)
        # Axes blocks the fifth failed attempt itself.
        response = self.client.post(reverse('login'), {
            'username': 'lockout_tester',
            'password': 'incorrect-password',
        })
        self.assertEqual(response.status_code, 429)
        response = self.client.post(reverse('login'), {
            'username': 'lockout_tester',
            'password': 'incorrect-password',
        })
        self.assertEqual(response.status_code, 429)

    def test_successful_login_clears_previous_failed_attempts(self):
        User.objects.create_user(username='success_tester', password='StrongPass123!')
        self.client.post(reverse('login'), {
            'username': 'success_tester',
            'password': 'incorrect-password',
        })
        response = self.client.post(reverse('login'), {
            'username': 'success_tester',
            'password': 'StrongPass123!',
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertIn('_auth_user_id', self.client.session)



class SiteAnalyticsMiddlewareTests(TestCase):
    @override_settings(ANALYTICS_ENABLED=True)
    def test_records_public_page_without_ip_or_raw_search_text(self):
        response = self.client.get(reverse('catalog'), {
            'q': 'личный телефон пользователя',
            'utm_source': 'vk',
            'utm_campaign': 'perm_jobs_2026',
        })
        self.assertEqual(response.status_code, 200)
        visit = SiteVisit.objects.get()
        self.assertEqual(visit.path, '/catalog/')
        self.assertEqual(visit.source, 'utm:vk')
        self.assertEqual(visit.campaign, 'perm_jobs_2026')
        self.assertTrue(visit.has_search_query)
        self.assertEqual(visit.referrer_host, '')
        self.assertNotIn('личный телефон', visit.path)

    @override_settings(ANALYTICS_ENABLED=True)
    def test_does_not_record_private_pages(self):
        self.client.get(reverse('login'))
        self.assertEqual(SiteVisit.objects.count(), 0)

    @override_settings(ANALYTICS_ENABLED=False)
    def test_tracking_can_be_disabled(self):
        self.client.get(reverse('home'))
        self.assertEqual(SiteVisit.objects.count(), 0)



class RegistrationConsentTests(TestCase):
    def test_registration_requires_both_legal_acceptances(self):
        response = self.client.post('/register/', {
            'username': 'no_consent',
            'email': 'no-consent@example.com',
            'password': 'StrongPass123!',
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='no_consent').exists())
        self.assertFalse(UserConsent.objects.exists())



class HealthEndpointTests(TestCase):
    def test_health_endpoint_reports_database_engine_without_claiming_persistence(self):
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['status'], 'ok')
        self.assertEqual(payload['database'], 'ok')
        self.assertIn(payload['database_engine'], ('sqlite', 'postgresql'))
        self.assertEqual(payload['database_is_postgresql'], payload['database_engine'] == 'postgresql')
        self.assertNotIn('persistent_database', payload)




class HomeVisualStructureTests(TestCase):
    def test_homepage_uses_brand_assets_and_no_placeholder_ads(self):
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="brand-name"')
        self.assertNotContains(response, 'tv-brand-mini')
        self.assertContains(response, 'tv-project-promo')
        self.assertContains(response, 'social-ok')
        self.assertContains(response, 'social-max')
        self.assertContains(response, 'social-zen')
        self.assertNotContains(response, 'Ваш баннер здесь')
        self.assertNotContains(response, 'Дзен — через RSS')
        self.assertNotContains(response, '＋ Разместить')

    def test_home_catalog_has_nested_all_specialties_links(self):
        root = Category.objects.create(name='Работа', slug='visual-work')
        group = Category.objects.create(name='Медицина', slug='visual-work-med', parent=root)
        leaf = Category.objects.create(name='Врач', slug='visual-work-med-doctor', parent=group)
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Все специалисты в данной категории')
        self.assertContains(response, reverse('category_path', kwargs={'category_path': leaf.url_path}))



class SocialQueueCronEndpointTests(TestCase):
    @override_settings(SOCIAL_CRON_SECRET='test-cron-secret')
    def test_cron_endpoint_rejects_missing_or_invalid_secret(self):
        url = reverse('run_social_queue_cron')
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(
            self.client.post(url, HTTP_X_CRON_SECRET='wrong-secret').status_code,
            403,
        )

    @override_settings(SOCIAL_CRON_SECRET='')
    def test_cron_endpoint_fails_closed_when_secret_is_not_configured(self):
        response = self.client.post(reverse('run_social_queue_cron'))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error'], 'cron_not_configured')

    @override_settings(SOCIAL_CRON_SECRET='test-cron-secret')
    @patch('django.core.management.call_command')
    def test_cron_endpoint_runs_one_queue_item_with_valid_secret(self, call_command_mock):
        response = self.client.post(
            reverse('run_social_queue_cron'),
            HTTP_X_CRON_SECRET='test-cron-secret',
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ok'])
        call_command_mock.assert_called_once()
        args, kwargs = call_command_mock.call_args
        self.assertEqual(args, ('publish_social_queue',))
        self.assertEqual(kwargs['limit'], 1)

    @override_settings(SOCIAL_CRON_SECRET='test-cron-secret')
    def test_cron_endpoint_is_post_only(self):
        self.assertEqual(self.client.get(reverse('run_social_queue_cron')).status_code, 405)
