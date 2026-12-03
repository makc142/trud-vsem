from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.urls import reverse
from django.core.management import call_command
from market.models import City, Category, SocialChannel, Listing, Publication
from market.distribution import make_hashtag, build_post_text, queue_social_publications


class PlatformSmokeTests(TestCase):
    def setUp(self):
        self.city = City.objects.create(name='Пермь', region='Пермский край', slug='perm')
        self.root = Category.objects.create(name='Мастера по ремонту', slug='masters', listing_kinds=['service'])
        self.group = Category.objects.create(name='Сантехники', slug='plumbers', parent=self.root, listing_kinds=['service'])
        self.leaf = Category.objects.create(name='Устранение протечек', slug='leaks', parent=self.group, listing_kinds=['service'], hashtag='устранение_протечек')
        self.user = User.objects.create_user(username='tester', password='StrongPass123!')
        self.listing = Listing.objects.create(author=self.user, kind='service', title='Устранить протечку', description='Течёт труба', city=self.city, category='Устранение протечек', category_ref=self.leaf, status='published', publish_now=True)

    def test_category_seed_command_completes(self):
        call_command('seed_categories')
        self.assertTrue(Category.objects.filter(parent__isnull=True, is_active=True).exists())

    def test_health_endpoint(self):
        response = self.client.get('/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')

    def test_homepage_renders_with_cyrillic_city_slug(self):
        City.objects.create(name='Абакан', region='Республика Хакасия', slug='абакан')
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Абакан')

    def test_cyrillic_city_route_resolves_and_renders(self):
        city = City.objects.create(name='Абакан', region='Республика Хакасия', slug='абакан')
        response = self.client.get(reverse('city', args=[city.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Абакан')

    def test_catalog_and_key_public_pages_render(self):
        for path in ['/catalog/', '/pricing/', '/legal/terms/', '/legal/privacy/']:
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
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(User.objects.filter(username='newuser').exists())
        self.client.logout()
        response = self.client.post('/login/', {
            'username': 'newuser',
            'password': 'StrongPass123!',
        })
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue('_auth_user_id' in self.client.session)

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

    def test_queue_is_created_once_for_active_channel(self):
        channel = SocialChannel.objects.create(city=self.city, platform='telegram', name='Пермь', is_active=True)
        self.listing.platforms = ['telegram']
        self.listing.save(update_fields=['platforms'])
        self.assertEqual(queue_social_publications(self.listing), 1)
        self.assertEqual(queue_social_publications(self.listing), 0)
        self.assertEqual(Publication.objects.filter(listing=self.listing, channel=channel).count(), 1)

    def test_logout_requires_post(self):
        client = Client()
        client.force_login(self.user)
        response = client.get('/logout/')
        self.assertEqual(response.status_code, 302)
        self.assertTrue('_auth_user_id' in client.session)
        response = client.post('/logout/')
        self.assertEqual(response.status_code, 302)
        self.assertFalse('_auth_user_id' in client.session)
