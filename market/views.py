import json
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
def terms(request): return render(request,'market/legal.html',{'title':'Пользовательское соглашение','body':'Используя платформу, пользователь обязуется размещать достоверную информацию, соблюдать законодательство РФ и правила площадки. Объявления могут проходить модерацию, временно скрываться или удаляться при нарушении правил. Платформа предоставляет технические инструменты публикации и взаимодействия пользователей и не становится стороной сделок между заказчиками и исполнителями. Перед коммерческим запуском этот документ необходимо дополнить реквизитами оператора и проверить с юристом.'})
def privacy(request): return render(request,'market/legal.html',{'title':'Политика обработки персональных данных','body':'ЧЕРНОВИК — документ нельзя считать готовым к коммерческому запуску до заполнения реквизитов оператора и юридической проверки.\\n\\nОператор: [указать ФИО / наименование ИП или ООО]. Адрес: [указать]. Контакт для обращений по персональным данным: [указать].\\n\\nДля регистрации и работы платформы могут обрабатываться имя, адрес электронной почты, данные профиля, город, содержание объявлений, контактные данные, отклики и переписка, а также сведения о платежах и безопасности. Цели обработки: создание аккаунта, размещение и поиск объявлений, взаимодействие пользователей, модерация, безопасность, исполнение платежей и выполнение требований закона.\\n\\nНа текущей тестовой площадке город приблизительно определяется по IP через внешний сервис IPAPI. Для определения города IP-адрес посетителя передаётся этому геосервису; сам сайт не записывает IP-адрес в аналитику или профиль. Пользователь может изменить город вручную. Перед коммерческим запуском и особенно перед работой с персональными данными граждан РФ оператор обязан заменить внешний геосервис на подходящее решение с учётом локализации, указать подрядчика и правовые основания в окончательной политике. Аналитика платформы не сохраняет IP, сырые поисковые фразы, cookie или идентификаторы пользователей; она включается отдельной настройкой.\\n\\nДо запуска оператор обязан заполнить категории получателей и подрядчиков, правовые основания, сроки хранения и удаления, место хранения основной базы и резервных копий, порядок отзыва согласия и адрес для запросов субъектов. Персональные данные граждан РФ должны обрабатываться с соблюдением требований локализации в РФ и иных применимых требований 152-ФЗ.'})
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
