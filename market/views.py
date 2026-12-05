import json
import hmac
from io import StringIO
import os
import re

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate, logout
from django.conf import settings
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import Q, Avg, Count, Max, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.db import connection, transaction
from django.http import JsonResponse, HttpResponse
from django.urls import reverse
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Listing, City, PartnerProgram, ReferralLink, Publication, Category, PricingPlan, BannerAd, ReferralClick, Application, CandidateProfile, ApplicationMessage, Review, Payment, Favorite, Notification, ListingReport, SocialChannel, SiteVisit, UserConsent
from .forms import RegisterForm, ListingForm, CommentForm, ApplicationForm, CandidateProfileForm, ApplicationMessageForm, ReviewForm, ListingReportForm
from .payment_gateway import create_checkout, verify_payment, PaymentGatewayNotConfigured, PaymentGatewayError


def _city_listings(qs, city):
    if city:
        qs = qs.filter(
            Q(distribution_scope='one', city=city)
            | Q(distribution_scope__in=['selected', 'regions'], target_cities=city)
            | Q(distribution_scope='all')
        ).distinct()
    return qs

def detect_city(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    if request.session.get('_region_selected_manually'):
        return JsonResponse({'ok': False, 'error': 'manual_selection'})
    city_name = request.POST.get('city_name', '').strip()[:100]
    city = City.objects.filter(name__iexact=city_name, is_active=True).first()
    if not city:
        return JsonResponse({'ok': False, 'error': 'city_not_found'})
    request.session['active_city_slug'] = city.slug
    request.session['_region_geo_checked'] = True
    request.session['_region_auto_detected'] = True
    request.session.pop('_region_selected_manually', None)
    return JsonResponse({'ok': True, 'city': city.name, 'slug': city.slug})

def select_region(request):
    if request.method == 'POST':
        slug = request.POST.get('city', '').strip()
        if slug:
            city = City.objects.filter(slug=slug, is_active=True).first()
            if city:
                request.session['active_city_slug'] = city.slug
                request.session['_region_selected_manually'] = True
                request.session.pop('_region_auto_detected', None)
            else:
                messages.error(request, 'Выберите город из списка.')
        else:
            request.session.pop('active_city_slug', None)
            request.session['_region_selected_manually'] = True
            request.session.pop('_region_auto_detected', None)
        target = request.POST.get('next', '')
        if not target.startswith('/') or target.startswith('//'):
            target = '/'
        if target.startswith('/city/'):
            selected = City.objects.filter(slug=request.session.get('active_city_slug', ''), is_active=True).first()
            if selected:
                target = reverse('city', kwargs={'slug': selected.slug})
            else:
                target = reverse('catalog')
        return redirect(target)
    return redirect('home')

def home(request):
    city = City.objects.filter(slug=request.session.get('active_city_slug', ''), is_active=True).first()
    listings = _city_listings(
        Listing.objects.filter(status='published', publish_to_site=True)
        .exclude(kind='partner').select_related('city', 'author'), city
    ).order_by('-created_at')[:6]
    categories = Category.objects.filter(parent__isnull=True, is_active=True).exclude(
        name='Партнёрские программы'
    ).prefetch_related('children__children')
    now = timezone.now()
    active_banners = BannerAd.objects.filter(is_active=True, placement__in=['home_top', 'home_middle']).filter(
        Q(starts_at__isnull=True) | Q(starts_at__lte=now),
        Q(ends_at__isnull=True) | Q(ends_at__gte=now),
    )
    return render(request, 'market/home.html', {
        'listings': listings,
        'categories': categories,
        'banners_top': active_banners.filter(placement='home_top'),
        'banners_middle': active_banners.filter(placement='home_middle'),
        'active_city': city,
    })


@user_passes_test(lambda user: user.is_active and user.is_staff)
def admin_metrics(request):
    from django.contrib.auth.models import User
    from django.db.models import Count
    from datetime import timedelta
    now = timezone.now()
    day_ago, week_ago, month_ago = now - timedelta(days=1), now - timedelta(days=7), now - timedelta(days=30)
    listings, applications, publications, payments = Listing.objects.all(), Application.objects.all(), Publication.objects.all(), Payment.objects.all()
    site_visits = SiteVisit.objects.all()
    visits_week = site_visits.filter(created_at__gte=week_ago)
    top_cities = City.objects.annotate(published_count=Count('listings', filter=Q(listings__status='published'))).filter(published_count__gt=0).order_by('-published_count', 'name')[:10]
    daily_listings = [{'date': (now.date() - timedelta(days=i)).strftime('%d.%m'), 'count': listings.filter(created_at__date=now.date() - timedelta(days=i)).count()} for i in range(13, -1, -1)]
    context = {
        'users_total': User.objects.count(), 'users_day': User.objects.filter(date_joined__gte=day_ago).count(),
        'users_week': User.objects.filter(date_joined__gte=week_ago).count(), 'users_month': User.objects.filter(date_joined__gte=month_ago).count(),
        'listings_total': listings.count(), 'listings_published': listings.filter(status='published').count(),
        'listings_moderation': listings.filter(status='moderation').count(), 'listings_draft': listings.filter(status='draft').count(),
        'listings_rejected': listings.filter(status='rejected').count(), 'listings_day': listings.filter(created_at__gte=day_ago).count(),
        'listings_week': listings.filter(created_at__gte=week_ago).count(), 'applications_total': applications.count(),
        'applications_new': applications.filter(status='new').count(), 'applications_week': applications.filter(created_at__gte=week_ago).count(),
        'applications_accepted': applications.filter(status__in=['accepted','completed']).count(), 'cities_total': City.objects.filter(is_active=True).count(),
        'categories_total': Category.objects.filter(is_active=True).exclude(parent__name='Партнёрские программы').count(),
        'channels_active': SocialChannel.objects.filter(is_active=True).count(), 'publications_total': publications.count(),
        'publications_sent': publications.filter(status='sent').count(), 'publications_queued': publications.filter(status='queued').count(),
        'publications_failed': publications.filter(status='failed').count(), 'payments_pending': payments.filter(status='pending').count(),
        'payments_succeeded': payments.filter(status='succeeded').count(), 'referral_clicks_week': ReferralClick.objects.filter(created_at__gte=week_ago).count(),
        'top_cities': top_cities, 'daily_listings': daily_listings,
        'analytics_enabled': settings.ANALYTICS_ENABLED,
        'visits_total': site_visits.count(),
        'visits_day': site_visits.filter(created_at__gte=day_ago).count(),
        'visits_week': visits_week.count(),
        'searches_week': visits_week.filter(has_search_query=True).count(),
        'listing_views_week': visits_week.filter(path__startswith='/listing/').count(),
        'visits_by_source': list(visits_week.values('source').annotate(total=Count('id')).order_by('-total')[:10]),
        'popular_pages': list(visits_week.values('path').annotate(total=Count('id')).order_by('-total')[:10]),
    }
    return render(request, 'market/admin_metrics.html', context)
def catalog(request):
    qs=Listing.objects.filter(status='published').exclude(kind='partner').select_related('city')
    q=request.GET.get('q',''); city_slug=request.GET.get('city') if 'city' in request.GET else request.session.get('active_city_slug',''); kind=request.GET.get('kind',''); category=request.GET.get('category','')
    city = City.objects.filter(slug=city_slug,is_active=True).first() if city_slug else None
    if city_slug and not city:
        city_slug = ''
    if q:
        term=re.escape(q)
        qs=qs.filter(Q(title__iregex=term)|Q(description__iregex=term)|Q(category__iregex=term)|Q(location_details__iregex=term))
    qs=_city_listings(qs, city)
    if kind: qs=qs.filter(kind=kind)
    if category: qs=qs.filter(category_ref__slug=category)
    salary_min=request.GET.get('salary_min','').strip()
    salary_max=request.GET.get('salary_max','').strip()
    schedule=request.GET.get('schedule','').strip()
    district=request.GET.get('district','').strip()
    sort=request.GET.get('sort','new')
    if salary_min.isdigit(): qs=qs.filter(Q(salary_to__gte=int(salary_min))|Q(salary_to__isnull=True,salary_from__gte=int(salary_min)))
    if salary_max.isdigit(): qs=qs.filter(Q(salary_from__lte=int(salary_max))|Q(salary_from__isnull=True))
    if schedule: qs=qs.filter(schedule__iregex=re.escape(schedule))
    if district: qs=qs.filter(location_details__iregex=re.escape(district))
    ordering={'old':'created_at','salary_high':'-salary_from','salary_low':'salary_from'}.get(sort,'-created_at')
    paginator = Paginator(qs.order_by(ordering,'-created_at'), 20)
    page_number = request.GET.get('page', 1)
    try:
        page_obj = paginator.page(page_number)
    except (PageNotAnInteger, EmptyPage):
        page_obj = paginator.page(1)
    query_params = request.GET.copy()
    query_params.pop('page', None)
    return render(request,'market/catalog.html',{'listings':page_obj.object_list,'page_obj':page_obj,'paginator':paginator,'query_string':query_params.urlencode(),'cities':City.objects.filter(is_active=True),'q':q,'selected_city':city_slug,'selected_kind':kind,'selected_category':category,'salary_min':salary_min,'salary_max':salary_max,'schedule':schedule,'district':district,'sort':sort,'categories':Category.objects.filter(parent__isnull=True,is_active=True).prefetch_related('children__children'),'leaf_categories':Category.objects.filter(is_active=True,children__isnull=True).exclude(parent__parent__name='Партнёрские программы').order_by('name'),'banners':BannerAd.objects.filter(is_active=True,placement='catalog'),'active_city':city})
def _breadcrumb_json(request, items):
    """Build safe Schema.org breadcrumb data for indexable public pages."""
    data = {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': [
            {
                '@type': 'ListItem',
                'position': position,
                'name': name,
                'item': request.build_absolute_uri(path),
            }
            for position, (name, path) in enumerate(items, start=1)
        ],
    }
    return json.dumps(data, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')

def city_page(request,slug):
    city=get_object_or_404(City,slug=slug,is_active=True)
    request.session['active_city_slug'] = city.slug
    listings=_city_listings(Listing.objects.filter(status='published').exclude(kind='partner').select_related('city','author'),city).order_by('-created_at')
    paginator=Paginator(listings,20)
    try: page_obj=paginator.page(request.GET.get('page',1))
    except (PageNotAnInteger,EmptyPage): page_obj=paginator.page(1)
    query_params=request.GET.copy(); query_params.pop('page',None)
    banners=BannerAd.objects.filter(is_active=True,placement='city')
    return render(request,'market/city.html',{'city':city,'listings':page_obj.object_list,'page_obj':page_obj,'query_string':query_params.urlencode(),'banners':banners,'active_city':city,'breadcrumb_schema':_breadcrumb_json(request,[('Главная',reverse('home')),(city.name,reverse('city',kwargs={'slug':city.slug}))])})
def _render_category_page(request, category):
    ids = [category.id]
    frontier = [category.id]
    while frontier:
        children = list(Category.objects.filter(parent_id__in=frontier, is_active=True).values_list('id', flat=True))
        ids.extend(children)
        frontier = children
    listings = Listing.objects.filter(status='published', category_ref_id__in=ids).exclude(kind='partner').select_related('city', 'author')
    city = City.objects.filter(slug=request.session.get('active_city_slug', ''), is_active=True).first()
    listings = _city_listings(listings, city).order_by('-created_at')
    paginator = Paginator(listings, 20)
    try:
        page_obj = paginator.page(request.GET.get('page', 1))
    except (PageNotAnInteger, EmptyPage):
        page_obj = paginator.page(1)
    query_params = request.GET.copy()
    query_params.pop('page', None)
    descendants = Category.objects.filter(parent=category, is_active=True).prefetch_related('children')
    ancestors = []
    node = category
    while node is not None:
        ancestors.append(node)
        node = node.parent
    ancestors.reverse()
    breadcrumb_items = [('Главная', reverse('home'))]
    for node in ancestors:
        breadcrumb_items.append((node.name, reverse('category_path', kwargs={'category_path': node.url_path})))
    return render(request, 'market/category.html', {
        'category': category, 'descendants': descendants, 'listings': page_obj.object_list,
        'page_obj': page_obj, 'query_string': query_params.urlencode(),
        'banners': BannerAd.objects.filter(is_active=True, placement='category'),
        'active_city': city, 'breadcrumbs': ancestors,
        'breadcrumb_schema': _breadcrumb_json(request, breadcrumb_items),
    })

def category_path_page(request, category_path):
    parts = [part for part in category_path.strip('/').split('/') if part]
    if not parts:
        return redirect('catalog')
    parent = None
    category = None
    for segment in parts:
        candidates = Category.objects.filter(parent=parent, is_active=True).select_related('parent')
        category = next((item for item in candidates if item.url_segment == segment), None)
        if category is None:
            from django.http import Http404
            raise Http404
        parent = category
    if category.url_path != '/'.join(parts):
        return redirect('category_path', category_path=category.url_path)
    return _render_category_page(request, category)

def category_page(request, slug):
    category = get_object_or_404(Category, slug=slug, is_active=True)
    target = reverse('category_path', kwargs={'category_path': category.url_path})
    if request.GET:
        target += '?' + request.GET.urlencode()
    return redirect(target)

def listing_detail(request,pk):
    listing = get_object_or_404(Listing.objects.exclude(kind='partner'), pk=pk, status='published')
    banners=BannerAd.objects.filter(is_active=True,placement='listing')
    referral=listing.referral_link
    if listing.partner_program_id:
        referral=listing.partner_program.links.filter(city=listing.city,is_active=True).first() or listing.partner_program.links.filter(city__isnull=True,is_active=True).first() or referral
    application_form=ApplicationForm()
    my_application=listing.applications.filter(applicant=request.user).first() if request.user.is_authenticated else None
    already_applied=bool(my_application)
    is_favorite=request.user.is_authenticated and Favorite.objects.filter(user=request.user,listing=listing).exists()
    job_schema = None
    if listing.kind == 'job' and not listing.anonymous:
        job_schema = {
            '@context': 'https://schema.org',
            '@type': 'JobPosting',
            'title': listing.title,
            'description': listing.description,
            'datePosted': listing.created_at.isoformat(),
            'hiringOrganization': {
                '@type': 'Organization',
                'name': listing.display_author,
            },
            'jobLocation': {
                '@type': 'Place',
                'address': {
                    '@type': 'PostalAddress',
                    'addressLocality': listing.city.name,
                    'addressRegion': listing.city.region,
                    'addressCountry': 'RU',
                },
            },
            'url': request.build_absolute_uri(reverse('listing_detail', args=[listing.pk])),
        }
        # Escape HTML-significant characters so user text cannot terminate the JSON-LD script.
        job_schema = json.dumps(job_schema, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    breadcrumb_schema = _breadcrumb_json(request, [
        ('Главная', reverse('home')),
        (listing.city.name, reverse('city', kwargs={'slug': listing.city.slug})),
        (listing.title, reverse('listing_detail', args=[listing.pk])),
    ])
    return render(request,'market/detail.html',{'breadcrumb_schema':breadcrumb_schema,'listing':listing,'form':CommentForm(),'application_form':application_form,'already_applied':already_applied,'my_application':my_application,'is_favorite':is_favorite,'banners':banners,'referral':referral,'job_schema':job_schema})
@login_required
def apply_to_listing(request,pk):
    listing=get_object_or_404(Listing,pk=pk,status='published',kind__in=['job','gig','service'])
    if request.method!='POST':
        return redirect('listing_detail',pk=pk)
    if listing.author_id==request.user.id:
        messages.error(request,'Нельзя откликнуться на собственное объявление.')
        return redirect('listing_detail',pk=pk)
    form=ApplicationForm(request.POST)
    if form.is_valid():
        application,created=Application.objects.get_or_create(
            listing=listing,applicant=request.user,
            defaults={'message':form.cleaned_data.get('message','')}
        )
        if created:
            if application.message:
                ApplicationMessage.objects.create(application=application,sender=request.user,body=application.message)
            Notification.objects.create(user=listing.author,title='Новый запрос на объявление' if listing.kind=='service' else 'Новый отклик',body=f'Поступил отклик на «{listing.title}».',url=reverse('application_conversation',args=[application.pk]))
            messages.success(request,'Запрос отправлен владельцу объявления.' if listing.kind=='service' else 'Отклик отправлен работодателю.')
        else:
            messages.info(request,'Вы уже откликались на эту вакансию.')
    else:
        messages.error(request,'Проверьте текст отклика и попробуйте ещё раз.')
    return redirect('listing_detail',pk=pk)

@login_required
def update_application_status(request, application_id):
    application=get_object_or_404(Application,pk=application_id,listing__author=request.user)
    if request.method!='POST':
        return redirect('dashboard')
    new_status=request.POST.get('status','')
    transitions={
        'new':{'viewed','accepted','rejected'},
        'viewed':{'accepted','rejected'},
        'accepted':{'completed','rejected'},
        'rejected':set(),
        'completed':set(),
    }
    if new_status not in transitions.get(application.status,set()):
        messages.error(request,'Такой переход статуса недоступен. Завершить сотрудничество можно после приглашения кандидата.')
    else:
        application.status=new_status
        application.save(update_fields=['status','updated_at'])
        Notification.objects.create(user=application.applicant,title='Изменился статус отклика',body=f'Статус по объявлению «{application.listing.title}»: {application.get_status_display()}.',url=reverse('application_conversation',args=[application.pk]))
        messages.success(request,'Статус отклика обновлён.')
    return redirect('dashboard')

def employer_profile(request,user_id):
    employer=get_object_or_404(User,pk=user_id,is_active=True)
    listings=Listing.objects.filter(author=employer,status='published',anonymous=False).exclude(kind='partner').select_related('city','category_ref').order_by('-created_at')
    paginator=Paginator(listings,20)
    try:
        page_obj=paginator.page(request.GET.get('page',1))
    except (PageNotAnInteger,EmptyPage):
        page_obj=paginator.page(1)
    reviews=Review.objects.filter(reviewee=employer,is_published=True).select_related('reviewer','application__listing')
    rating=reviews.aggregate(value=Avg('rating'))['value']
    return render(request,'market/employer.html',{
        'employer':employer,
        'reviews':reviews[:10],
        'average_rating':rating,
        'review_count':reviews.count(),
        'listings':page_obj.object_list,
        'page_obj':page_obj,
        'listing_count':listings.count(),
        'city_count':listings.values('city_id').distinct().count(),
    })
@login_required
def create_listing(request):
    active_city = City.objects.filter(slug=request.session.get('active_city_slug', ''), is_active=True).first()
    form = ListingForm(request.POST or None, initial={
        'city': active_city.pk if active_city else None,
        'kind': request.GET.get('kind', ''),
        'category_ref': request.GET.get('profession', ''),
    })
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.author = request.user
        obj.category = obj.category_ref.name if obj.category_ref_id else form.cleaned_data.get('profession_text', 'Другое')
        # Distribution is deliberately automatic: the owner configures channels in the private admin.
        obj.platforms = []
        obj.distribution_scope = form.cleaned_data.get('distribution_scope', 'one')
        obj.target_regions = form.cleaned_data.get('target_regions', []) if obj.distribution_scope == 'regions' else []
        obj.publish_to_site = True
        obj.publish_now = True
        obj.status = 'moderation'
        obj.save()
        form.save_m2m()
        if obj.distribution_scope == 'regions':
            obj.target_cities.set(City.objects.filter(is_active=True, region__in=obj.target_regions))
        messages.success(request, 'Объявление отправлено на проверку. После одобрения оно появится на сайте и будет отправлено в подключённые сообщества выбранных городов или регионов.')
        return redirect('dashboard')
    return render(request, 'market/form.html', {
        'form': form,
        'active_city': active_city,
        'profession_suggestions': Category.objects.filter(is_active=True, children__isnull=True).exclude(parent__name='Партнёрские программы').order_by('name'),
    })
@login_required
def dashboard(request):
    listings=Listing.objects.filter(author=request.user).order_by('-created_at')
    received=Application.objects.filter(listing__author=request.user).select_related('listing','applicant')
    sent=Application.objects.filter(applicant=request.user).select_related('listing','listing__city','listing__author')
    profile,_=CandidateProfile.objects.get_or_create(user=request.user)
    public_candidate_ids=set(CandidateProfile.objects.filter(public=True,user__is_active=True).values_list('user_id',flat=True))
    return render(request,'market/dashboard.html',{'listings':listings,'received_applications':received,'sent_applications':sent,'candidate_profile':profile,'public_candidate_ids':public_candidate_ids})
def profession_suggestions(request):
    query=(request.GET.get('q') or '').strip()
    if len(query)<2:
        return JsonResponse({'results':[]})
    term=re.escape(query)
    category_names=Category.objects.filter(is_active=True,children__isnull=True,name__iregex=term).exclude(parent__parent__name='Партнёрские программы').order_by('name').values_list('name',flat=True)[:12]
    listing_names=Listing.objects.filter(status='published',category__iregex=term).order_by('category').values_list('category',flat=True).distinct()[:12]
    results=[]
    seen=set()
    for name in list(category_names)+list(listing_names):
        value=(name or '').strip()
        key=value.casefold()
        if value and key not in seen:
            seen.add(key)
            results.append(value)
        if len(results)>=12:
            break
    return JsonResponse({'results':results})


@login_required
def submit_review(request, application_id):
    application=get_object_or_404(
        Application.objects.select_related('listing','listing__author','applicant').filter(
            Q(listing__author=request.user) | Q(applicant=request.user)
        ),
        pk=application_id,
        status='completed',
    )
    if application.applicant_id==request.user.id:
        reviewee=application.listing.author
    else:
        reviewee=application.applicant
    existing=Review.objects.filter(application=application,reviewer=request.user).first()
    if existing:
        messages.info(request,'Вы уже оставили отзыв по этому сотрудничеству.')
        return redirect('application_conversation',application_id=application.pk)
    form=ReviewForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        Review.objects.create(
            application=application,
            reviewer=request.user,
            reviewee=reviewee,
            rating=form.cleaned_data['rating'],
            body=form.cleaned_data['body'].strip(),
        )
        messages.success(request,'Отзыв отправлен на проверку. После модерации он появится в профиле.')
        return redirect('application_conversation',application_id=application.pk)
    return render(request,'market/review_form.html',{'form':form,'application':application,'reviewee':reviewee})


@login_required
def report_listing(request, pk):
    listing=get_object_or_404(Listing,pk=pk,status='published')
    if listing.author_id==request.user.id:
        messages.error(request,'Нельзя пожаловаться на собственное объявление.')
        return redirect('listing_detail',pk=listing.pk)
    existing=ListingReport.objects.filter(listing=listing,reporter=request.user).first()
    if existing:
        messages.info(request,'Вы уже отправили жалобу на это объявление. Модератор проверит её.')
        return redirect('listing_detail',pk=listing.pk)
    form=ListingReportForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        recent_count=ListingReport.objects.filter(reporter=request.user,created_at__gte=timezone.now()-timezone.timedelta(hours=24)).count()
        if recent_count>=10:
            messages.error(request,'Достигнут дневной лимит жалоб. Если ситуация срочная, обратитесь в поддержку.')
            return render(request,'market/report_form.html',{'form':form,'listing':listing},status=429)
        ListingReport.objects.create(
            listing=listing,
            reporter=request.user,
            reason=form.cleaned_data['reason'],
            details=form.cleaned_data['details'].strip(),
        )
        messages.success(request,'Жалоба отправлена модераторам. Спасибо, что помогаете поддерживать порядок.')
        return redirect('listing_detail',pk=listing.pk)
    return render(request,'market/report_form.html',{'form':form,'listing':listing})


@login_required
def my_notifications(request):
    notifications=Notification.objects.filter(user=request.user)
    page_obj=Paginator(notifications,30).get_page(request.GET.get('page',1))
    return render(request,'market/notifications.html',{'notifications':page_obj.object_list,'page_obj':page_obj})


@login_required
def open_notification(request, notification_id):
    notification=get_object_or_404(Notification,pk=notification_id,user=request.user)
    if not notification.is_read:
        notification.is_read=True
        notification.save(update_fields=['is_read'])
    if notification.url and url_has_allowed_host_and_scheme(notification.url,allowed_hosts={request.get_host()},require_https=request.is_secure()):
        return redirect(notification.url)
    return redirect('my_notifications')


@login_required
@require_POST
def mark_notifications_read(request):
    Notification.objects.filter(user=request.user,is_read=False).update(is_read=True)
    return redirect('my_notifications')


@login_required
def my_favorites(request):
    favorites=Favorite.objects.filter(user=request.user,listing__status='published').select_related('listing','listing__city','listing__author')
    page_obj=Paginator(favorites,20).get_page(request.GET.get('page',1))
    return render(request,'market/favorites.html',{'favorites':page_obj.object_list,'page_obj':page_obj})


@login_required
@require_POST
def toggle_favorite(request, listing_id):
    listing=get_object_or_404(Listing,pk=listing_id,status='published')
    favorite,created=Favorite.objects.get_or_create(user=request.user,listing=listing)
    if created:
        messages.success(request,'Объявление добавлено в избранное.')
    else:
        favorite.delete()
        messages.info(request,'Объявление удалено из избранного.')
    next_url=request.POST.get('next','')
    if next_url and url_has_allowed_host_and_scheme(next_url,allowed_hosts={request.get_host()},require_https=request.is_secure()):
        return redirect(next_url)
    return redirect('listing_detail',pk=listing.pk)


@login_required
def my_messages(request):
    latest_message = ApplicationMessage.objects.filter(
        application_id=OuterRef('pk')
    ).order_by('-created_at', '-pk')
    applications=Application.objects.filter(
        Q(listing__author=request.user) | Q(applicant=request.user)
    ).select_related('listing','listing__city','listing__author','applicant').annotate(
        last_message_at=Max('messages__created_at'),
        last_message_id=Subquery(latest_message.values('pk')[:1]),
        unread_count=Count(
            'messages',
            filter=Q(messages__read_at__isnull=True) & ~Q(messages__sender=request.user),
            distinct=True,
        ),
    ).order_by(Coalesce('last_message_at','updated_at').desc(), '-pk')
    paginator=Paginator(applications,20)
    page_obj=paginator.get_page(request.GET.get('page',1))
    latest_ids=[item.last_message_id for item in page_obj.object_list if item.last_message_id]
    latest_messages={
        item.pk:item for item in ApplicationMessage.objects.filter(pk__in=latest_ids).select_related('sender')
    }
    conversations=[]
    for application in page_obj.object_list:
        other_user=application.listing.author if application.applicant_id==request.user.id else application.applicant
        conversations.append({
            'application':application,
            'last_message':latest_messages.get(application.last_message_id),
            'unread_count':application.unread_count,
            'other_user':other_user,
        })
    return render(request,'market/messages.html',{'conversations':conversations,'page_obj':page_obj})


@login_required
def application_conversation(request, application_id):
    application=get_object_or_404(
        Application.objects.select_related('listing','listing__author','applicant').filter(
            Q(listing__author=request.user) | Q(applicant=request.user)
        ),
        pk=application_id,
    )
    if request.method=='POST':
        form=ApplicationMessageForm(request.POST)
        if form.is_valid():
            ApplicationMessage.objects.create(
                application=application,
                sender=request.user,
                body=form.cleaned_data['body'].strip(),
            )
            application.save(update_fields=['updated_at'])
            recipient=application.applicant if request.user.pk==application.listing.author_id else application.listing.author
            Notification.objects.create(user=recipient,title='Новое сообщение',body=f'Новое сообщение по объявлению «{application.listing.title}».',url=reverse('application_conversation',args=[application.pk]))
            return redirect('application_conversation',application_id=application.pk)
        messages.error(request,'Введите сообщение длиной не более 3000 символов.')
    else:
        form=ApplicationMessageForm()
    application.messages.filter(read_at__isnull=True).exclude(sender=request.user).update(read_at=timezone.now())
    if request.user.pk==application.listing.author_id and application.status=='new':
        application.status='viewed'
        application.save(update_fields=['status','updated_at'])
    thread_messages=application.messages.select_related('sender').all()
    initial_message=application.message if application.message and not application.messages.filter(sender=application.applicant,body=application.message).exists() else ''
    my_review=application.reviews.filter(reviewer=request.user).first()
    other_user=application.listing.author if application.applicant_id==request.user.id else application.applicant
    return render(request,'market/conversation.html',{
        'application':application,
        'thread_messages':thread_messages,
        'initial_message':initial_message,
        'other_user':other_user,
        'my_review':my_review,
        'form':form,
    })


def candidate_directory(request):
    qs=CandidateProfile.objects.filter(public=True,user__is_active=True).select_related('user','city')
    city_slug=request.GET.get('city') if 'city' in request.GET else request.session.get('active_city_slug','')
    city=City.objects.filter(slug=city_slug,is_active=True).first() if city_slug else None
    if city_slug and not city: city_slug=''
    if city: qs=qs.filter(city=city)
    q=request.GET.get('q','').strip()
    if q:
        term=re.escape(q)
        qs=qs.filter(Q(profession__iregex=term)|Q(experience__iregex=term)|Q(about__iregex=term)|Q(user__first_name__iregex=term)|Q(user__last_name__iregex=term))
    paginator=Paginator(qs.order_by('-updated_at'),20)
    try: page_obj=paginator.page(request.GET.get('page',1))
    except (PageNotAnInteger,EmptyPage): page_obj=paginator.page(1)
    params=request.GET.copy(); params.pop('page',None)
    return render(request,'market/candidate_directory.html',{'profiles':page_obj.object_list,'page_obj':page_obj,'query_string':params.urlencode(),'q':q,'selected_city':city_slug,'cities':City.objects.filter(is_active=True).order_by('name'),'active_city':city})

@login_required
def edit_candidate_profile(request):
    profile,_=CandidateProfile.objects.get_or_create(user=request.user)
    form=CandidateProfileForm(request.POST or None,instance=profile)
    if request.method=='POST' and form.is_valid():
        form.save()
        messages.success(request,'Профиль соискателя сохранён.')
        return redirect('dashboard')
    return render(request,'market/candidate_profile_form.html',{'form':form,'profile':profile})

def candidate_profile(request,user_id):
    profile=get_object_or_404(CandidateProfile.objects.select_related('user','city'),user_id=user_id,public=True,user__is_active=True)
    reviews=Review.objects.filter(reviewee=profile.user,is_published=True).select_related('reviewer','application__listing')
    rating=reviews.aggregate(value=Avg('rating'))['value']
    return render(request,'market/candidate_profile.html',{'profile':profile,'reviews':reviews[:10],'average_rating':rating,'review_count':reviews.count()})

def _safe_next(request, fallback='dashboard'):
    target=request.POST.get('next') or request.GET.get('next') or ''
    if target.startswith('/') and not target.startswith('//'):
        return redirect(target)
    return redirect(fallback)

def register(request):
    form=RegisterForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        with transaction.atomic():
            user=form.save()
            UserConsent.objects.create(
                user=user,
                terms_version=settings.TERMS_VERSION,
                privacy_policy_version=settings.PRIVACY_POLICY_VERSION,
            )
        login(request,user,backend='django.contrib.auth.backends.ModelBackend')
        return _safe_next(request)
    return render(request,'market/auth.html',{'form':form,'heading':'Создать аккаунт','button':'Зарегистрироваться'})
def login_view(request):
    if request.method=='POST':
        user=authenticate(request,username=request.POST.get('username'),password=request.POST.get('password'))
        if user: login(request,user); return _safe_next(request)
        messages.error(request,'Неверный логин или пароль.')
    return render(request,'market/auth.html',{'heading':'Войти','login_mode':True,'button':'Войти'})
@login_required
def logout_view(request):
    if request.method == 'POST':
        logout(request)
    return redirect('home')
@login_required
def add_comment(request,pk):
    listing=get_object_or_404(Listing,pk=pk,status='published')
    form=CommentForm(request.POST)
    if form.is_valid(): c=form.save(commit=False); c.listing=listing; c.author=request.user; c.save(); messages.success(request,'Комментарий добавлен.')
    return redirect('listing_detail',pk=pk)
def terms(request):
    body = """1. СТАТУС ДОКУМЕНТА И ПРЕДМЕТ СОГЛАШЕНИЯ

Настоящее Пользовательское соглашение регулирует доступ к сайту trud-vsem.pro и использование его функций. Продолжая пользоваться сайтом, создавая аккаунт, размещая объявление, откликаясь на объявление или используя личный кабинет, пользователь подтверждает, что ознакомился с условиями и принимает их в применимой к соответствующему действию части. Если пользователь не согласен с условиями, он должен прекратить использование сайта.

Сайт является информационной онлайн-площадкой для размещения и поиска объявлений о работе, подработке и услугах, поиска исполнителей и установления контакта между пользователями. Само по себе размещение объявления не означает, что владелец сайта является работодателем, заказчиком, исполнителем, агентом по найму или стороной последующей сделки между пользователями.

2. ТЕРМИНЫ И РОЛИ

«Оператор» — лицо, которое законно владеет и администрирует сайт; его идентификационные и контактные сведения подлежат указанию в разделе реквизитов сайта.
«Пользователь» — любое лицо, использующее сайт.
«Автор объявления» — пользователь, разместивший объявление.
«Откликающийся пользователь» — пользователь, направивший отклик или сообщение по объявлению.
«Платные услуги площадки» — дополнительные цифровые услуги оператора, например приоритетное размещение или продвижение объявления, если они доступны и описаны на странице заказа.
«Контент» — тексты, изображения, сведения, контакты и иные материалы, загруженные пользователем.

3. РЕГИСТРАЦИЯ И УЧЁТНАЯ ЗАПИСЬ

Пользователь обязан указывать достоверные сведения, поддерживать их актуальность, не выдавать себя за другое лицо и не создавать аккаунты с целью обмана, обхода блокировок или нарушения прав третьих лиц. Пользователь самостоятельно обеспечивает конфиденциальность данных доступа и несёт ответственность за действия, совершённые через его аккаунт, кроме случаев, когда доступ получен третьими лицами не по его вине и пользователь своевременно уведомил оператора.

При подозрении на компрометацию аккаунта пользователь должен незамедлительно сообщить оператору через опубликованные контакты. Оператор вправе запросить разумное подтверждение владения аккаунтом для защиты пользователя.

4. ПРАВИЛА ОБЪЯВЛЕНИЙ И КОНТЕНТА

Автор объявления гарантирует, что обладает правами и полномочиями на размещение материалов, что сведения не являются заведомо ложными или вводящими в заблуждение и что предложение соответствует законодательству РФ. Для вакансий автор обязан указывать реальный характер работы, существенные условия, требования к кандидату и оплату либо понятный способ её определения. Запрещены фиктивные вакансии, незаконные схемы заработка, финансовые пирамиды, мошенничество, дискриминационные требования, незаконные предложения труда, обман относительно работодателя или заказчика, публикация чужих персональных данных без законного основания, вредоносные ссылки и спам.

Запрещено размещать материалы, нарушающие авторские и иные исключительные права, право на изображение, честь, достоинство и деловую репутацию, а также содержащие угрозы, травлю, экстремистские призывы или сведения, распространение которых запрещено законом.

Пользователь отвечает за содержание объявления, достоверность контактов, наличие необходимых разрешений и законность предлагаемой работы или услуги. Оператор не подтверждает автоматически достоверность каждого объявления и не гарантирует трудоустройство, заключение сделки, платёжеспособность, квалификацию или добросовестность другого пользователя.

5. МОДЕРАЦИЯ И МЕРЫ ЗАЩИТЫ

Оператор вправе проверять объявления и сообщения в объёме, необходимом для работы площадки, реагирования на жалобы, соблюдения закона и защиты пользователей. При наличии признаков нарушения оператор вправе запросить пояснения, временно ограничить видимость материала, отказать в публикации, удалить материал, ограничить отдельные функции или заблокировать аккаунт. По возможности пользователю сообщается причина и способ обжалования. Срочное ограничение допускается для предотвращения очевидного вреда, мошенничества, утечки данных или нарушения закона.

Пользователь может направить жалобу на объявление или обратиться к оператору по контактам сайта. Оператор рассматривает обращения в разумный срок и вправе запросить сведения, необходимые для проверки. Удаление объявления с сайта не отменяет обязательств пользователя перед другими лицами, возникших до удаления.

6. ВЗАИМОДЕЙСТВИЕ ПОЛЬЗОВАТЕЛЕЙ И СДЕЛКИ

Пользователи самостоятельно проверяют личность и полномочия контрагента, условия работы или услуги, документы, безопасность места встречи и иные обстоятельства сделки. Договор найма, трудовой договор, договор подряда или оказания услуг заключается непосредственно между соответствующими пользователями, если отдельным письменным соглашением прямо не установлено иное.

Оператор не распоряжается выплатами между пользователями, не удерживает заработную плату и не гарантирует исполнение договорённостей между ними. Пользователям рекомендуется не передавать деньги, коды подтверждения, данные банковских карт и документы неизвестным лицам и сообщать о подозрительных предложениях.

7. ПЛАТНЫЕ УСЛУГИ ПЛОЩАДКИ

Если пользователь заказывает платную услугу оператора, до оплаты ему показываются её наименование, содержание, срок или период действия, стоимость и существенные ограничения. Заказ оформляется отдельно; оплата означает согласие с условиями конкретного заказа и соответствующей офертой. Платная услуга оператора касается функциональности сайта и не является оплатой труда, услуг или товара другого пользователя.

Услуга считается предоставленной в объёме, указанном в заказе. Если услуга не оказана, оказана не полностью либо пользователь отказывается от неё, возврат и расчёты производятся в соответствии с применимым законодательством РФ, включая обязательные права потребителя. Условия сайта не ограничивают право пользователя предъявлять предусмотренные законом требования. Сведения о платеже и статусе заказа доступны в личном кабинете или направляются пользователю электронным способом.

8. ИНТЕЛЛЕКТУАЛЬНЫЕ ПРАВА

Права на сайт, программный код, дизайн, базы данных, товарные обозначения и материалы оператора принадлежат их правообладателям. Пользователь сохраняет права на собственный контент и предоставляет оператору неисключительное, безвозмездное разрешение использовать его технически необходимыми способами: хранить, воспроизводить, форматировать, показывать на сайте, создавать резервные копии и передавать выбранным пользователем каналам публикации — только для предоставления функций площадки, модерации, безопасности и продвижения самого объявления в пределах выбранных настроек. Разрешение действует на период размещения контента и в течение технически необходимого срока для резервного хранения, разрешения споров и исполнения закона. Пользователь подтверждает наличие прав и согласий на такой контент.

9. ПЕРСОНАЛЬНЫЕ ДАННЫЕ И СООБЩЕНИЯ

Обработка персональных данных осуществляется на условиях отдельной Политики обработки персональных данных и применимых согласий. Пользователь обязан не использовать контакты и сведения других пользователей для спама, незаконной рассылки, профилирования или иных целей, не связанных с законным взаимодействием по объявлению. Переписка через сайт предназначена для коммуникации по объявлению; запрещено использовать её для угроз, мошенничества и распространения запрещённых материалов.

10. ДОСТУПНОСТЬ САЙТА И ОТВЕТСТВЕННОСТЬ

Оператор принимает разумные меры для поддержания работоспособности сайта, защиты данных и восстановления сервиса, однако не обещает непрерывную и безошибочную работу, поскольку возможны технические работы, сбои связи, действия провайдеров и внешних платформ. Оператор не отвечает за содержание, достоверность и исполнение пользовательских предложений, действия пользователей и решения работодателей, если иное прямо не предусмотрено законом.

Ничто в настоящем соглашении не исключает и не ограничивает ответственность оператора в случаях, когда такое исключение или ограничение запрещено законом, включая ответственность за виновное нарушение собственных обязательств, требований о персональных данных и обязательных прав потребителей. Пользователь несёт ответственность за нарушения, допущенные им, и обязан возместить причинённые его неправомерными действиями убытки в случаях и порядке, предусмотренных законом.

11. ИЗМЕНЕНИЕ УСЛОВИЙ И ПРЕКРАЩЕНИЕ ИСПОЛЬЗОВАНИЯ

Оператор может обновлять соглашение при изменении функций сайта или законодательства. Новая редакция публикуется на сайте с датой вступления в силу. Существенные изменения, затрагивающие уже заказанные платные услуги или права пользователя, не применяются задним числом и не лишают пользователя обязательных прав. Пользователь вправе прекратить использование сайта и обратиться с запросом об удалении аккаунта и данных в случаях и пределах, установленных законом.

12. ОБРАЩЕНИЯ И СПОРЫ

Обращения направляются по контактам оператора, опубликованным в разделе «Контакты». В обращении рекомендуется указать адрес аккаунта, суть вопроса и сведения, позволяющие проверить обращение. Споры разрешаются путём переговоров, а при недостижении соглашения — в порядке, установленном законодательством РФ. Обязательные правила подсудности и защиты прав потребителей сохраняют силу.

13. РЕКВИЗИТЫ ОПЕРАТОРА

Актуальные сведения об операторе, включая его наименование или ФИО, адрес для юридически значимых сообщений и контактный адрес электронной почты, должны быть опубликованы в открытом разделе сайта «Контакты и реквизиты». До публикации проверенных сведений этот раздел нельзя считать заполненным."""
    return render(request, 'market/legal.html', {'title': 'Пользовательское соглашение', 'body': body})


def privacy(request):
    body = """1. ОБЩИЕ ПОЛОЖЕНИЯ И ОПЕРАТОР

Настоящая Политика описывает обработку персональных данных при использовании сайта trud-vsem.pro. Оператором является лицо, фактически определяющее цели и состав обработки данных на сайте. Его полное имя или наименование, адрес и контакт для обращений субъектов персональных данных должны быть указаны в открытом разделе сайта «Контакты и реквизиты». Политика применяется к посетителям, зарегистрированным пользователям, авторам объявлений и лицам, направляющим отклики.

Политика разработана с учётом Федерального закона № 152-ФЗ «О персональных данных». Она не заменяет отдельные согласия, когда они требуются законом, и не означает согласие на рекламные рассылки.

2. КАКИЕ ДАННЫЕ МОГУТ ОБРАБАТЫВАТЬСЯ

В зависимости от используемых функций сайт может обрабатывать: имя пользователя и имя/фамилию, логин, адрес электронной почты и телефон, пароль в защищённом виде, город и регион, сведения профиля и профессионального опыта, содержание объявлений, откликов, комментариев и переписки, контактные данные, которые пользователь решил указать в объявлении, сведения о выбранном тарифе и платеже (идентификатор и статус платежа, сумма, дата; полные реквизиты банковской карты сайт не запрашивает и не хранит), сведения о согласии с документами, технические журналы безопасности, IP-адрес в объёме, необходимом инфраструктуре хостинга и защиты, тип браузера и технические cookie/сессионные идентификаторы.

Не следует размещать в объявлении специальные категории персональных данных, сведения о здоровье, интимной жизни, политических или религиозных убеждениях, паспортные данные и данные банковских карт, если для этого нет отдельного законного основания и специально предусмотренной функции.

3. ЦЕЛИ И ПРАВОВЫЕ ОСНОВАНИЯ

Данные обрабатываются для регистрации и аутентификации; создания и ведения профиля; публикации, поиска и модерации объявлений; передачи отклика автору объявления; организации переписки; обработки жалоб; обеспечения безопасности и предотвращения злоупотреблений; исполнения заказанных платных функций и подтверждения платежей; ведения учёта согласий; ответа на обращения; исполнения обязанностей, установленных законом; защиты прав и законных интересов оператора и пользователей при условии соблюдения их прав.

Основания обработки определяются для каждой цели отдельно: заключение и исполнение пользовательского соглашения или договора платной услуги; согласие субъекта, когда оно требуется; исполнение обязанностей оператора по закону; осуществление прав и законных интересов при условии, что этим не нарушаются права субъекта. Согласие на обработку персональных данных не объединяется с согласием на рекламные сообщения.

4. ДЕЙСТВИЯ С ДАННЫМИ И ПОЛУЧАТЕЛИ

Оператор может собирать, записывать, систематизировать, накапливать, хранить, уточнять, использовать, извлекать, передавать в предусмотренных Политикой случаях, обезличивать, блокировать и удалять данные. Доступ предоставляется только лицам, которым он необходим для работы сайта, поддержки, модерации, безопасности и исполнения платежей.

Для работы отдельных функций данные могут передаваться техническим поставщикам: хостинг-провайдеру и инфраструктурным подрядчикам; платёжному провайдеру YooKassa — сведения, необходимые для создания и проверки платежа; выбранным пользователем социальным платформам — содержание объявления и только те контактные сведения, публикацию которых пользователь отдельно разрешил; сервису определения примерного города по IP, только если оператор включил соответствующую настройку IP_GEOLOCATION_URL. Внешний геосервис получает IP-адрес посетителя при таком запросе. Перечень фактических поставщиков, их юрисдикции и поручения на обработку должны соответствовать реально включённым настройкам сайта.

Пользовательские объявления и профиль могут быть доступны неопределённому кругу лиц в соответствии с настройками публичности. Контакты не должны передаваться в социальные публикации без отдельного выбора пользователя. Данные не продаются оператором рекламодателям.

5. ЛОКАЛИЗАЦИЯ И ТРАНСГРАНИЧНАЯ ПЕРЕДАЧА

При сборе персональных данных граждан РФ через интернет оператор обеспечивает запись, систематизацию, накопление, хранение, уточнение и извлечение данных с использованием баз данных, находящихся на территории РФ, в случаях и порядке, установленных законом. Передача данных за пределы РФ допускается только при наличии законного основания и соблюдении требований о трансграничной передаче. До включения зарубежных хостингов, аналитики, геосервисов или иных подрядчиков оператор обязан проверить их роль, местонахождение баз, правовые основания и необходимые уведомления. Наличие технической возможности подключения иностранного сервиса само по себе не означает, что такая передача разрешена.

6. СРОКИ ХРАНЕНИЯ

Данные аккаунта хранятся в течение использования аккаунта и затем в течение срока, необходимого для обработки запроса на удаление, исполнения обязательных сроков хранения, разрешения претензий и защиты прав. Публичные объявления могут храниться в архиве или резервных копиях ограниченное технически необходимое время после снятия с публикации. Платёжные и бухгалтерские сведения хранятся в сроки, установленные законодательством. Журналы безопасности хранятся в течение срока, необходимого для расследования инцидентов и защиты сайта. По достижении цели данные удаляются или обезличиваются, если закон не требует дальнейшего хранения.

Конкретные сроки и регламенты удаления должны быть закреплены оператором во внутренних документах и настройках инфраструктуры; они не могут быть произвольно продлены без правового основания.

7. ЗАЩИТА ДАННЫХ

Оператор принимает необходимые правовые, организационные и технические меры: ограничение доступа по ролям, защиту учётных записей, использование защищённого соединения, хранение паролей в хешированном виде средствами платформы, резервное копирование и контроль доступа к секретам интеграций. При инцидентах оператор действует в порядке и сроки, установленные законодательством. Ни один способ передачи или хранения данных не может гарантировать абсолютную безопасность, однако это не освобождает оператора от обязанности принимать предусмотренные законом меры.

8. ПРАВА СУБЪЕКТА И ОБРАЩЕНИЯ

Субъект вправе запросить сведения об обработке, потребовать уточнения, блокирования или уничтожения неполных, устаревших, неточных, незаконно полученных или не необходимых для заявленной цели данных, отозвать согласие, возразить против обработки в предусмотренных законом случаях и обжаловать действия оператора в Роскомнадзор или суд. Отзыв согласия не делает незаконной обработку, которая до этого осуществлялась на другом самостоятельном законном основании; оператор прекращает соответствующую обработку или определяет иное основание в соответствии с законом.

Запрос направляется по контактам оператора из раздела «Контакты и реквизиты». Для защиты данных оператор может разумно проверить личность заявителя и запросить сведения, позволяющие найти данные, не требуя избыточной информации.

9. COOKIE И ТЕХНИЧЕСКИЕ ДАННЫЕ

Сайт использует технические cookie и сессионные данные, необходимые для входа, защиты форм и сохранения выбранного города и состояния пользовательской сессии. При включении аналитики могут сохраняться агрегированные сведения о посещённых публичных страницах, источнике перехода, кампании и выбранном городе; настройка аналитики отключена по умолчанию в текущей конфигурации проекта. Сайт не должен использовать необязательные рекламные или аналитические идентификаторы без надлежащего информирования и законного основания.

10. ИЗМЕНЕНИЯ ПОЛИТИКИ

Новая редакция публикуется на сайте с датой обновления и применяется с указанной даты. Если изменение требует нового согласия, оператор запрашивает его отдельно. Предыдущие редакции должны сохраняться в объёме, необходимом для подтверждения того, какой текст действовал в соответствующий период.

11. КОНТАКТЫ ОПЕРАТОРА

Наименование или ФИО оператора, адрес для обращений по персональным данным и действующий адрес электронной почты указываются в разделе сайта «Контакты и реквизиты». Запросы субъектов персональных данных принимаются по указанным там контактам."""
    return render(request, 'market/legal.html', {'title': 'Политика обработки персональных данных', 'body': body})

@login_required
def start_payment(request, payment_id):
    payment=get_object_or_404(Payment.objects.select_related('listing','plan'),pk=payment_id,user=request.user)
    _sync_payment_state(payment)
    payment.refresh_from_db()
    if payment.status=='succeeded':
        return redirect('payment_status',payment_id=payment.pk)
    if payment.status=='canceled':
        retry=Payment.objects.create(user=payment.user,listing=payment.listing,plan=payment.plan,amount=payment.amount,status='pending')
        return redirect('start_payment',payment_id=retry.pk)
    return_url=request.build_absolute_uri(reverse('payment_return',args=[payment.pk]))
    try:
        confirmation_url=create_checkout(payment,return_url)
        if confirmation_url:
            return redirect(confirmation_url)
        _sync_payment_state(payment)
        return redirect('payment_status',payment_id=payment.pk)
    except PaymentGatewayNotConfigured as exc:
        return render(request,'market/payment_status.html',{'payment':payment,'gateway_error':str(exc),'gateway_ready':False})
    except PaymentGatewayError as exc:
        return render(request,'market/payment_status.html',{'payment':payment,'gateway_error':str(exc),'gateway_ready':True})


def _sync_payment_state(payment):
    if not payment.provider_id or payment.status!='pending':
        return payment
    try:
        provider_status=verify_payment(payment)
    except (PaymentGatewayNotConfigured,PaymentGatewayError):
        return payment
    if provider_status=='succeeded':
        payment.status='succeeded'
        payment.save(update_fields=['status'])
        if payment.listing_id and payment.listing.status=='draft':
            payment.listing.status='moderation'
            payment.listing.save(update_fields=['status','updated_at'])
    elif provider_status=='canceled':
        payment.status='canceled'
        payment.save(update_fields=['status'])
    return payment


@login_required
def payment_status(request,payment_id):
    payment=get_object_or_404(Payment.objects.select_related('listing','plan'),pk=payment_id,user=request.user)
    _sync_payment_state(payment)
    payment.refresh_from_db()
    ready=bool(os.getenv('YOOKASSA_SHOP_ID') and os.getenv('YOOKASSA_SECRET_KEY'))
    return render(request,'market/payment_status.html',{'payment':payment,'gateway_ready':ready})


@login_required
def payment_return(request,payment_id):
    return payment_status(request,payment_id)


@csrf_exempt
@require_POST
def yookassa_webhook(request):
    try:
        payload=json.loads(request.body.decode('utf-8'))
    except (ValueError,UnicodeDecodeError):
        return JsonResponse({'ok':False,'error':'invalid_json'},status=400)
    event=payload.get('event','')
    provider_id=(payload.get('object') or {}).get('id','')
    if not provider_id:
        return JsonResponse({'ok':False,'error':'missing_payment_id'},status=400)
    payment=Payment.objects.select_related('listing').filter(provider_id=provider_id).first()
    if not payment:
        return JsonResponse({'ok':False,'error':'payment_not_found'},status=404)
    try:
        provider_status=verify_payment(payment)
    except PaymentGatewayNotConfigured:
        return JsonResponse({'ok':False,'error':'gateway_not_configured'},status=503)
    except PaymentGatewayError:
        return JsonResponse({'ok':False,'error':'payment_verification_failed'},status=400)
    if event=='payment.succeeded' and provider_status=='succeeded':
        payment.status='succeeded'
        payment.save(update_fields=['status'])
        if payment.listing_id and payment.listing.status=='draft':
            payment.listing.status='moderation'
            payment.listing.save(update_fields=['status','updated_at'])
    elif event=='payment.canceled' and provider_status=='canceled':
        payment.status='canceled'
        payment.save(update_fields=['status'])
    return JsonResponse({'ok':True,'status':payment.status})


@user_passes_test(lambda user: user.is_active and user.is_staff)
def pricing(request): return render(request,'market/pricing.html',{'plans':PricingPlan.objects.filter(is_active=True)})
def go_referral(request,pk):
    link=get_object_or_404(ReferralLink,pk=pk,is_active=True)
    city=None
    city_id=request.GET.get('city')
    if city_id and city_id.isdigit(): city=City.objects.filter(pk=int(city_id),is_active=True).first()
    ReferralClick.objects.create(referral_link=link,city=city,source=request.GET.get('source','site')[:100])
    return redirect(link.url)
@login_required
@require_POST
def publish_listing(request,pk):
    obj=get_object_or_404(Listing,pk=pk,author=request.user)
    if obj.status=='draft':
        if obj.pricing_plan_id and obj.pricing_plan.price>0 and not Payment.objects.filter(listing=obj,status='succeeded').exists():
            payment=Payment.objects.filter(listing=obj,user=request.user,status='pending').order_by('-created_at').first()
            messages.error(request,'Сначала завершите оплату выбранного тарифа.')
            return redirect('payment_status',payment_id=payment.pk) if payment else redirect('dashboard')
        obj.status='moderation'; obj.save(update_fields=['status'])
    messages.info(request,'Объявление отправлено на модерацию. Публикация в соцсетях доступна после подключения официальных API и прав каналов.')
    return redirect('dashboard')
@csrf_exempt
@require_POST
def run_social_queue_cron(request):
    """Authenticated endpoint for an external free cron scheduler."""
    expected = getattr(settings, 'SOCIAL_CRON_SECRET', '')
    supplied = request.headers.get('X-Cron-Secret', '')
    if not expected:
        return JsonResponse({'ok': False, 'error': 'cron_not_configured'}, status=503)
    if not supplied or not hmac.compare_digest(supplied, expected):
        return JsonResponse({'ok': False, 'error': 'unauthorized'}, status=403)

    from django.core.management import call_command
    output = StringIO()
    try:
        # One item per request keeps execution comfortably below cron-job.org's
        # 30-second request timeout and prevents long-running HTTP requests.
        call_command('publish_social_queue', limit=1, stdout=output)
        return JsonResponse({'ok': True, 'result': output.getvalue().strip()})
    except Exception:
        return JsonResponse({'ok': False, 'error': 'queue_execution_failed'}, status=500)


def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        is_postgresql = connection.vendor == 'postgresql'
        return JsonResponse({
            'status': 'ok',
            'database': 'ok',
            'database_engine': connection.vendor,
            'database_is_postgresql': is_postgresql,
            'warning': None if is_postgresql else 'Используется SQLite. Для постоянного хранения пользовательских данных подключите PostgreSQL.',
        })
    except Exception:
        return JsonResponse({'status': 'error', 'database': 'unavailable'}, status=503)


def robots_txt(request):
    site_url=os.getenv('SITE_URL',request.build_absolute_uri('/').rstrip('/')).rstrip('/')
    body='\n'.join([
        'User-agent: *',
        'Disallow: /admin/',
        'Disallow: /dashboard/',
        'Disallow: /messages/',
        'Disallow: /favorites/',
        'Disallow: /payment/',
        'Disallow: /payments/',
        'Allow: /',
        f'Sitemap: {site_url}/sitemap.xml',
        '',
    ])
    return HttpResponse(body,content_type='text/plain; charset=utf-8')
