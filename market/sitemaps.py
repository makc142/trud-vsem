from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from django.contrib.auth import get_user_model
from .models import City, Category, Listing, CandidateProfile

User=get_user_model()


class StaticSitemap(Sitemap):
    changefreq='daily'
    priority=0.8

    def items(self):
        return ['home','catalog','candidate_directory']

    def location(self,item):
        return reverse(item)


class CitySitemap(Sitemap):
    changefreq='daily'
    priority=0.7

    def items(self):
        return City.objects.filter(is_active=True).order_by('slug')

    def location(self,item):
        return reverse('city',kwargs={'slug':item.slug})


class CategorySitemap(Sitemap):
    changefreq='weekly'
    priority=0.6

    def items(self):
        return Category.objects.filter(is_active=True).exclude(name='Партнёрские программы').exclude(parent__name='Партнёрские программы').exclude(parent__parent__name='Партнёрские программы').order_by('slug')

    def location(self,item):
        return reverse('category_path',kwargs={'category_path':item.url_path})


class ListingSitemap(Sitemap):
    changefreq='daily'
    priority=0.7

    def items(self):
        return Listing.objects.filter(status='published').exclude(kind='partner').select_related('city').order_by('-updated_at','pk')

    def lastmod(self,item):
        return item.updated_at

    def location(self,item):
        return reverse('listing_detail',kwargs={'pk':item.pk})


class CandidateSitemap(Sitemap):
    changefreq='weekly'
    priority=0.5

    def items(self):
        return CandidateProfile.objects.filter(public=True,user__is_active=True).select_related('user').order_by('-updated_at','pk')

    def location(self,item):
        return reverse('candidate_profile',kwargs={'user_id':item.user_id})

    def lastmod(self,item):
        return item.updated_at


class EmployerSitemap(Sitemap):
    changefreq='weekly'
    priority=0.5

    def items(self):
        user_ids=Listing.objects.filter(status='published').exclude(kind='partner').values_list('author_id',flat=True).distinct()
        return User.objects.filter(is_active=True,id__in=user_ids).order_by('pk')

    def location(self,item):
        return reverse('employer_profile',kwargs={'user_id':item.pk})
