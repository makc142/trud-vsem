from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from .models import City, Category, Listing


class StaticSitemap(Sitemap):
    changefreq='daily'
    priority=0.8

    def items(self):
        return ['home','catalog','pricing','candidate_directory']

    def location(self,item):
        return reverse(item)


class CitySitemap(Sitemap):
    changefreq='daily'
    priority=0.7

    def items(self):
        return City.objects.filter(is_active=True)

    def location(self,item):
        return reverse('city_page',kwargs={'slug':item.slug})


class CategorySitemap(Sitemap):
    changefreq='weekly'
    priority=0.6

    def items(self):
        return Category.objects.filter(is_active=True)

    def location(self,item):
        return reverse('category_page',kwargs={'slug':item.slug})


class ListingSitemap(Sitemap):
    changefreq='daily'
    priority=0.7

    def items(self):
        return Listing.objects.filter(status='published').select_related('city')

    def lastmod(self,item):
        return item.updated_at

    def location(self,item):
        return reverse('listing_detail',kwargs={'pk':item.pk})
