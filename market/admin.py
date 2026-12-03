from django.contrib import admin
from django.db.models import Q
from django.utils import timezone
from .models import City, Category, PricingPlan, BannerAd, SocialChannel, PartnerProgram, ReferralLink, Listing, Comment, Application, ApplicationMessage, Review, Publication, Payment, Favorite, Notification, ReferralClick, ListingReport, UserConsent
from .distribution import queue_social_publications
from .management.commands.publish_social_queue import send_publication
admin.site.site_header='Труд всем · Управление платформой'
admin.site.site_title='Труд всем'
admin.site.index_title='Панель управления'
admin.site.index_template='market/admin_index.html'
@admin.register(City)
class CityAdmin(admin.ModelAdmin): list_display=('name','region','is_active','is_million_plus'); list_filter=('region','is_active'); search_fields=('name','region'); prepopulated_fields={'slug':('name',)}
@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin): list_display=('name','parent','hashtag','is_active','sort_order'); list_filter=('parent','is_active'); search_fields=('name','hashtag','slug'); prepopulated_fields={'slug':('name',)}
@admin.register(PricingPlan)
class PricingPlanAdmin(admin.ModelAdmin): list_display=('title','price','cities_included','priority_days','is_active'); list_filter=('is_active',)
@admin.register(BannerAd)
class BannerAdAdmin(admin.ModelAdmin): list_display=('title','advertiser','placement','is_active','starts_at','ends_at'); list_filter=('placement','is_active')
@admin.register(SocialChannel)
class ChannelAdmin(admin.ModelAdmin):
    list_display=('name','city','platform','is_active')
    list_filter=('platform','city','is_active')
    search_fields=('name','external_id','city__name')
    def formfield_for_dbfield(self,db_field,request,**kwargs):
        field=super().formfield_for_dbfield(db_field,request,**kwargs)
        if db_field.name=='external_id':
            field.help_text='VK: ID сообщества или club12345; Telegram: @канал или chat_id; MAX: числовой chat_id; OK: числовой ID группы.'
        if db_field.name=='credential_env_key':
            field.help_text='Укажите имя переменной окружения с токеном (например VK_ACCESS_TOKEN, TELEGRAM_BOT_TOKEN, MAX_BOT_TOKEN или OK_ACCESS_TOKEN). Сами токены храните только в секретах хостинга.'
        return field
@admin.register(PartnerProgram)
class PartnerAdmin(admin.ModelAdmin): list_display=('name','category','is_active')
@admin.register(ReferralLink)
class ReferralAdmin(admin.ModelAdmin): list_display=('partner','city','verified','is_active'); list_filter=('partner','city','verified')
@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display=('title','kind','category_ref','city','distribution_scope','status','publish_contacts','created_at')
    list_filter=('kind','category_ref','distribution_scope','status','city')
    search_fields=('title','description','contact_name','contact_phone')
    filter_horizontal=('target_cities',)
    actions=['approve_listings','reject_listings']
    @admin.action(description='Одобрить объявления и отправить готовые посты')
    def approve_listings(self, request, queryset):
        queued = sent = failed = waiting = skipped = 0
        approved = 0
        for listing in queryset:
            if listing.pricing_plan_id and listing.pricing_plan.price > 0 and not Payment.objects.filter(listing=listing,status='succeeded').exists():
                listing.status = 'draft'; listing.save(update_fields=['status']); skipped += 1
                continue
            listing.status = 'published'; listing.save(update_fields=['status'])
            approved += 1
            queued += queue_social_publications(listing)
            due = Publication.objects.filter(listing=listing,status='queued').filter(
                Q(scheduled_for__isnull=True) | Q(scheduled_for__lte=timezone.now())
            ).select_related('channel','listing')
            for publication in due:
                try:
                    external_id = send_publication(publication)
                    if external_id is None:
                        waiting += 1
                        continue
                    publication.status='sent'
                    publication.external_post_id=external_id
                    publication.published_at=timezone.now()
                    publication.error=''
                    publication.save(update_fields=['status','external_post_id','published_at','error'])
                    sent += 1
                except Exception as exc:
                    publication.status='failed'
                    publication.error=str(exc)[:2000]
                    publication.save(update_fields=['status','error'])
                    failed += 1
        self.message_user(request, f'Одобрено объявлений: {approved}; в очереди создано: {queued}; отправлено сейчас: {sent}; ожидают токены: {waiting}; ошибок отправки: {failed}; не допущено без оплаты: {skipped}.')
    @admin.action(description='Отклонить объявления')
    def reject_listings(self, request, queryset): queryset.update(status='rejected')
@admin.register(Publication)
class PublicationAdmin(admin.ModelAdmin):
    list_display=('listing','channel','status','published_at')
    list_filter=('status','channel__platform','channel__city')
    search_fields=('listing__title','channel__name','error')
    actions=['retry_failed','send_queued_now']
    @admin.action(description='Отправить выбранные публикации из очереди сейчас')
    def send_queued_now(self,request,queryset):
        sent=failed=waiting=0
        rows=queryset.filter(status='queued').select_related('channel','listing')
        for publication in rows:
            if publication.scheduled_for and publication.scheduled_for>timezone.now():
                waiting+=1
                continue
            try:
                external_id=send_publication(publication)
                if external_id is None:
                    waiting+=1
                    continue
                publication.status='sent'; publication.external_post_id=external_id
                publication.published_at=timezone.now(); publication.error=''
                publication.save(update_fields=['status','external_post_id','published_at','error'])
                sent+=1
            except Exception as exc:
                publication.status='failed'; publication.error=str(exc)[:2000]
                publication.save(update_fields=['status','error'])
                failed+=1
        self.message_user(request,f'Отправлено: {sent}; ожидают токены или времени: {waiting}; ошибок: {failed}.')
    @admin.action(description='Повторить отправку выбранных публикаций с ошибкой')
    def retry_failed(self, request, queryset):
        sent = failed = waiting = 0
        rows=queryset.filter(status='failed').select_related('channel','listing')
        for publication in rows:
            publication.status='queued'; publication.error=''
            publication.save(update_fields=['status','error'])
            if publication.scheduled_for and publication.scheduled_for>timezone.now():
                waiting += 1
                continue
            try:
                external_id=send_publication(publication)
                if external_id is None:
                    waiting += 1
                    continue
                publication.status='sent'; publication.external_post_id=external_id
                publication.published_at=timezone.now()
                publication.save(update_fields=['status','external_post_id','published_at','error'])
                sent += 1
            except Exception as exc:
                publication.status='failed'; publication.error=str(exc)[:2000]
                publication.save(update_fields=['status','error'])
                failed += 1
        self.message_user(request, f'Отправлено повторно: {sent}; ожидают настройки/времени: {waiting}; ошибок: {failed}.')
@admin.register(ReferralClick)
class ReferralClickAdmin(admin.ModelAdmin): list_display=('referral_link','city','source','created_at'); list_filter=('source','city','referral_link__partner')
@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display=('listing','applicant','status','created_at')
    list_filter=('status','created_at')
    search_fields=('listing__title','applicant__username','applicant__email','message')
    actions=['mark_viewed','mark_accepted','mark_rejected']
    @admin.action(description='Отметить как просмотренные')
    def mark_viewed(self,request,queryset): queryset.update(status='viewed')
    @admin.action(description='Пригласить кандидатов')
    def mark_accepted(self,request,queryset): queryset.update(status='accepted')
    @admin.action(description='Отклонить отклики')
    def mark_rejected(self,request,queryset): queryset.update(status='rejected')
admin.site.register([Comment,Payment,Favorite,Notification])


@admin.register(ApplicationMessage)
class ApplicationMessageAdmin(admin.ModelAdmin):
    list_display=('application','sender','created_at','read_at')
    list_filter=('created_at','read_at')
    search_fields=('body','sender__username','application__listing__title')
    readonly_fields=('created_at','read_at')


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display=('reviewee','reviewer','rating','application','is_published','created_at')
    list_filter=('rating','is_published','created_at')
    search_fields=('reviewee__username','reviewer__username','body','application__listing__title')
    actions=['publish_reviews','hide_reviews']
    @admin.action(description='Опубликовать выбранные отзывы')
    def publish_reviews(self,request,queryset):
        count=queryset.update(is_published=True)
        self.message_user(request,f'Опубликовано отзывов: {count}.')
    @admin.action(description='Скрыть выбранные отзывы')
    def hide_reviews(self,request,queryset):
        count=queryset.update(is_published=False)
        self.message_user(request,f'Скрыто отзывов: {count}.')


@admin.register(ListingReport)
class ListingReportAdmin(admin.ModelAdmin):
    list_display=('listing','reporter','reason','status','created_at','reviewed_at')
    list_filter=('status','reason','created_at')
    search_fields=('listing__title','reporter__username','details')
    readonly_fields=('created_at',)
    actions=['mark_reviewing','resolve_reports','dismiss_reports']
    @admin.action(description='Взять жалобы на проверку')
    def mark_reviewing(self,request,queryset):
        count=queryset.filter(status='new').update(status='reviewing')
        self.message_user(request,f'На проверку отправлено жалоб: {count}.')
    @admin.action(description='Подтвердить нарушения')
    def resolve_reports(self,request,queryset):
        count=queryset.exclude(status='resolved').update(status='resolved',reviewed_at=timezone.now())
        self.message_user(request,f'Подтверждено жалоб: {count}.')
    @admin.action(description='Отклонить жалобы')
    def dismiss_reports(self,request,queryset):
        count=queryset.exclude(status='dismissed').update(status='dismissed',reviewed_at=timezone.now())
        self.message_user(request,f'Отклонено жалоб: {count}.')



@admin.register(UserConsent)
class UserConsentAdmin(admin.ModelAdmin):
    list_display = ('user', 'terms_version', 'privacy_policy_version', 'accepted_at')
    search_fields = ('user__username', 'user__email')
    readonly_fields = ('user', 'terms_version', 'privacy_policy_version', 'accepted_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
