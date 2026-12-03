from django.db import models
from django.contrib.auth.models import User
from django.utils.text import slugify

class City(models.Model):
    name=models.CharField(max_length=100, unique=True)
    region=models.CharField(max_length=120, blank=True)
    slug=models.SlugField(unique=True)
    is_active=models.BooleanField(default=True)
    is_million_plus=models.BooleanField(default=False)
    def __str__(self): return self.name

class Category(models.Model):
    """Hierarchical catalogue category; one leaf category per listing."""
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='children')
    listing_kinds = models.JSONField(default=list, blank=True, help_text='job, gig, service, partner')
    hashtag = models.CharField(max_length=80, blank=True, help_text='Без #; например сантехник')
    sort_order = models.PositiveIntegerField(default=100)
    is_active = models.BooleanField(default=True)
    class Meta:
        ordering = ('sort_order', 'name')
        verbose_name = 'Рубрика каталога'
        verbose_name_plural = 'Рубрики каталога'
    def __str__(self):
        return f'{self.parent.name} → {self.name}' if self.parent_id else self.name
    @property
    def url_segment(self):
        if self.parent_id:
            prefix = self.parent.slug + '-'
            if self.slug.startswith(prefix):
                return self.slug[len(prefix):]
        return self.slug

    @property
    def url_path(self):
        parts = []
        node = self
        while node is not None:
            parts.append(node.url_segment)
            node = node.parent
        return '/'.join(reversed(parts))

    @property
    def full_path(self):
        parts = [self.name]
        node = self.parent
        while node is not None:
            parts.append(node.name)
            node = node.parent
        return ' → '.join(reversed(parts))

class PricingPlan(models.Model):
    code = models.SlugField(unique=True)
    title = models.CharField(max_length=120)
    price = models.PositiveIntegerField()
    description = models.CharField(max_length=240, blank=True)
    cities_included = models.PositiveIntegerField(default=1, help_text='0 означает все города')
    priority_days = models.PositiveIntegerField(default=0)
    queue_days = models.PositiveIntegerField(default=3, help_text='Ориентировочный срок обычной очереди')
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=100)
    class Meta:
        ordering = ('sort_order', 'price')
        verbose_name = 'Тариф размещения'
        verbose_name_plural = 'Тарифы размещения'
    def __str__(self): return f'{self.title} — {self.price} ₽'

class BannerAd(models.Model):
    PLACEMENTS = [('home_top','Главная — верх'),('home_middle','Главная — середина'),('catalog','Каталог'),('city','Страница города'),('category','Страница рубрики'),('listing','Карточка объявления')]
    title = models.CharField(max_length=160)
    advertiser = models.CharField(max_length=160, blank=True)
    placement = models.CharField(max_length=30, choices=PLACEMENTS)
    image = models.URLField(blank=True)
    html_code = models.TextField(blank=True, help_text='Код рекламной сети/баннера. Вставлять только доверенный код администратора.')
    target_url = models.URLField(blank=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    def __str__(self): return f'{self.title} ({self.get_placement_display()})'

class SocialChannel(models.Model):
    PLATFORM=[('vk','ВКонтакте'),('telegram','Telegram'),('max','MAX'),('ok','Одноклассники'),('zen','Дзен')]
    city=models.ForeignKey(City,on_delete=models.CASCADE,related_name='channels')
    platform=models.CharField(max_length=20,choices=PLATFORM)
    name=models.CharField(max_length=160)
    public_url=models.URLField(blank=True)
    external_id=models.CharField(max_length=160,blank=True)
    credential_env_key=models.CharField(max_length=120,blank=True,help_text='Имя переменной окружения с секретом, не сам токен')
    is_active=models.BooleanField(default=False)
    notes=models.TextField(blank=True)
    def __str__(self): return f'{self.city} · {self.get_platform_display()} · {self.name}'

class PartnerProgram(models.Model):
    name=models.CharField(max_length=160)
    category=models.CharField(max_length=100,default='Курьерская доставка')
    description=models.TextField(blank=True)
    logo_url=models.URLField(blank=True)
    is_active=models.BooleanField(default=True)
    def __str__(self): return self.name

class ReferralLink(models.Model):
    partner=models.ForeignKey(PartnerProgram,on_delete=models.CASCADE,related_name='links')
    city=models.ForeignKey(City,on_delete=models.CASCADE,related_name='referral_links',null=True,blank=True)
    url=models.URLField()
    label=models.CharField(max_length=160,blank=True)
    verified=models.BooleanField(default=False)
    is_active=models.BooleanField(default=True)
    def __str__(self): return f'{self.partner} / {self.city or "Все города"}'

class Listing(models.Model):
    TYPES=[('job','Работа'),('gig','Подработка / шабашка'),('service','Услуги'),('partner','Партнёрская регистрация')]
    STATUS=[('draft','Черновик'),('moderation','На модерации'),('published','Опубликовано'),('closed','Закрыто'),('rejected','Отклонено')]
    author=models.ForeignKey(User,on_delete=models.CASCADE,related_name='listings')
    kind=models.CharField(max_length=20,choices=TYPES)
    title=models.CharField(max_length=180)
    description=models.TextField()
    city=models.ForeignKey(City,on_delete=models.PROTECT,related_name='listings')
    category=models.CharField(max_length=100,default='Другое', blank=True)
    category_ref=models.ForeignKey(Category,on_delete=models.SET_NULL,null=True,blank=True,related_name='listings')
    target_cities=models.ManyToManyField(City,blank=True,related_name='targeted_listings')
    distribution_scope=models.CharField(max_length=20,choices=[('one','Один город'),('selected','Выбранные города'),('regions','Выбранные регионы'),('all','Все активные города')],default='one')
    target_regions=models.JSONField(default=list,blank=True)
    pricing_plan=models.ForeignKey(PricingPlan,on_delete=models.SET_NULL,null=True,blank=True)
    hashtag_override=models.CharField(max_length=180,blank=True)
    salary_from=models.PositiveIntegerField(null=True,blank=True)
    salary_to=models.PositiveIntegerField(null=True,blank=True)
    price_text=models.CharField(max_length=100,blank=True,default='Договорная')
    schedule=models.CharField(max_length=100,blank=True)
    contact_text=models.CharField(max_length=180,blank=True)
    contact_name=models.CharField(max_length=120,blank=True)
    contact_phone=models.CharField(max_length=40,blank=True)
    location_details=models.CharField(max_length=180,blank=True,help_text='Район, улица или ориентир; точный адрес публикуйте только по своему желанию')
    budget=models.CharField(max_length=100,blank=True,help_text='Например: 5 000 ₽ или договорная')
    deadline=models.CharField(max_length=120,blank=True,help_text='Когда нужно выполнить работу')
    publish_contacts=models.BooleanField(default=False,help_text='Разрешаю публиковать указанные контакты в соцсетях')
    privacy_consent=models.BooleanField(default=False,help_text='Согласие на обработку данных')
    anonymous=models.BooleanField(default=False)
    status=models.CharField(max_length=20,choices=STATUS,default='moderation')
    publish_to_site=models.BooleanField(default=True)
    publish_now=models.BooleanField(default=False)
    publish_at=models.DateTimeField(null=True,blank=True)
    platforms=models.JSONField(default=list,blank=True)
    partner_program=models.ForeignKey(PartnerProgram,on_delete=models.SET_NULL,null=True,blank=True)
    referral_link=models.ForeignKey(ReferralLink,on_delete=models.SET_NULL,null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    def __str__(self): return self.title
    @property
    def display_author(self): return 'Частный заказчик' if self.anonymous else self.author.get_full_name() or self.author.username

class Comment(models.Model):
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,related_name='comments')
    author=models.ForeignKey(User,on_delete=models.CASCADE)
    body=models.TextField(max_length=2000)
    created_at=models.DateTimeField(auto_now_add=True)
    def __str__(self): return f'Комментарий к {self.listing_id}'

class Application(models.Model):
    STATUS=[('new','Новый отклик'),('viewed','Просмотрен'),('accepted','Приглашён'),('rejected','Отклонён'),('completed','Сотрудничество завершено')]
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,related_name='applications')
    applicant=models.ForeignKey(User,on_delete=models.CASCADE,related_name='job_applications')
    message=models.TextField(max_length=2000,blank=True)
    status=models.CharField(max_length=20,choices=STATUS,default='new')
    created_at=models.DateTimeField(auto_now_add=True)
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        ordering=('-created_at',)
        constraints=[models.UniqueConstraint(fields=('listing','applicant'),name='unique_listing_applicant')]
    def __str__(self): return f'{self.applicant} → {self.listing}'

class Publication(models.Model):
    STATUS=[('queued','В очереди'),('sent','Опубликовано'),('failed','Ошибка'),('skipped','Пропущено')]
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,related_name='publications')
    channel=models.ForeignKey(SocialChannel,on_delete=models.CASCADE)
    status=models.CharField(max_length=20,choices=STATUS,default='queued')
    external_post_id=models.CharField(max_length=180,blank=True)
    error=models.TextField(blank=True)
    post_text=models.TextField(blank=True)
    scheduled_for=models.DateTimeField(null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)
    published_at=models.DateTimeField(null=True,blank=True)

class Payment(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE)
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,null=True,blank=True)
    plan=models.ForeignKey(PricingPlan,on_delete=models.SET_NULL,null=True,blank=True)
    amount=models.PositiveIntegerField()
    status=models.CharField(max_length=30,default='pending')
    provider_id=models.CharField(max_length=180,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

class ReferralClick(models.Model):
    referral_link=models.ForeignKey(ReferralLink,on_delete=models.CASCADE)
    source=models.CharField(max_length=100,blank=True)
    city=models.ForeignKey(City,on_delete=models.SET_NULL,null=True,blank=True)
    created_at=models.DateTimeField(auto_now_add=True)


class CandidateProfile(models.Model):
    user=models.OneToOneField(User,on_delete=models.CASCADE,related_name='candidate_profile')
    profession=models.CharField(max_length=140,blank=True,verbose_name='Желаемая профессия')
    city=models.ForeignKey(City,on_delete=models.SET_NULL,null=True,blank=True,related_name='candidate_profiles',verbose_name='Город')
    experience=models.CharField(max_length=160,blank=True,verbose_name='Опыт работы')
    about=models.TextField(max_length=3000,blank=True,verbose_name='О себе')
    salary_min=models.PositiveIntegerField(null=True,blank=True,verbose_name='Желаемая зарплата от, ₽')
    salary_max=models.PositiveIntegerField(null=True,blank=True,verbose_name='Желаемая зарплата до, ₽')
    public=models.BooleanField(default=False,verbose_name='Показывать профиль работодателям')
    updated_at=models.DateTimeField(auto_now=True)
    class Meta:
        verbose_name='Профиль соискателя'
        verbose_name_plural='Профили соискателей'
    def __str__(self): return f'Профиль соискателя: {self.user}'


class ApplicationMessage(models.Model):
    application=models.ForeignKey(Application,on_delete=models.CASCADE,related_name='messages')
    sender=models.ForeignKey(User,on_delete=models.CASCADE,related_name='application_messages')
    body=models.TextField(max_length=3000)
    created_at=models.DateTimeField(auto_now_add=True)
    read_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        ordering=('created_at',)
        indexes=[
            models.Index(fields=('application','created_at'),name='appmsg_thread_time'),
            models.Index(fields=('sender','read_at'),name='appmsg_sender_read'),
        ]
        verbose_name='Сообщение переписки'
        verbose_name_plural='Сообщения переписок'
    def __str__(self):
        return f'Сообщение #{self.pk} к отклику #{self.application_id}'


class Review(models.Model):
    RATING_CHOICES=[(1,'1 — Очень плохо'),(2,'2 — Плохо'),(3,'3 — Нормально'),(4,'4 — Хорошо'),(5,'5 — Отлично')]
    application=models.ForeignKey(Application,on_delete=models.CASCADE,related_name='reviews')
    reviewer=models.ForeignKey(User,on_delete=models.CASCADE,related_name='given_reviews')
    reviewee=models.ForeignKey(User,on_delete=models.CASCADE,related_name='received_reviews')
    rating=models.PositiveSmallIntegerField(choices=RATING_CHOICES)
    body=models.TextField(max_length=2000,blank=True)
    is_published=models.BooleanField(default=False,verbose_name='Опубликован после модерации')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=('-created_at',)
        constraints=[models.UniqueConstraint(fields=('application','reviewer'),name='unique_review_per_application_user')]
        indexes=[models.Index(fields=('reviewee','is_published'),name='reviewee_public_idx')]
        verbose_name='Отзыв'
        verbose_name_plural='Отзывы'
    def __str__(self):
        return f'Отзыв {self.rating}/5: {self.reviewer} → {self.reviewee}'


class Favorite(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name='favorites')
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,related_name='favorites')
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=('-created_at',)
        constraints=[models.UniqueConstraint(fields=('user','listing'),name='unique_user_favorite_listing')]
        verbose_name='Избранное объявление'
        verbose_name_plural='Избранные объявления'
    def __str__(self):
        return f'{self.user} ♥ {self.listing}'


class ListingReport(models.Model):
    REASONS=[
        ('scam','Мошенничество или подозрительное предложение'),
        ('spam','Спам или реклама'),
        ('false_info','Недостоверная информация'),
        ('abuse','Оскорбления или дискриминация'),
        ('prohibited','Запрещённое содержание'),
        ('other','Другая причина'),
    ]
    STATUSES=[
        ('new','Новая жалоба'),
        ('reviewing','На проверке'),
        ('resolved','Нарушение подтверждено'),
        ('dismissed','Нарушение не подтверждено'),
    ]
    listing=models.ForeignKey(Listing,on_delete=models.CASCADE,related_name='reports')
    reporter=models.ForeignKey(User,on_delete=models.CASCADE,related_name='listing_reports')
    reason=models.CharField(max_length=20,choices=REASONS)
    details=models.TextField(max_length=1000,blank=True)
    status=models.CharField(max_length=20,choices=STATUSES,default='new')
    created_at=models.DateTimeField(auto_now_add=True)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        ordering=('-created_at',)
        constraints=[models.UniqueConstraint(fields=('listing','reporter'),name='unique_listing_reporter')]
        indexes=[models.Index(fields=('status','created_at'),name='report_status_time')]
        verbose_name='Жалоба на объявление'
        verbose_name_plural='Жалобы на объявления'
    def __str__(self):
        return f'Жалоба #{self.pk}: {self.listing}'


class Notification(models.Model):
    user=models.ForeignKey(User,on_delete=models.CASCADE,related_name='notifications')
    title=models.CharField(max_length=160)
    body=models.CharField(max_length=300,blank=True)
    url=models.CharField(max_length=500,blank=True)
    is_read=models.BooleanField(default=False)
    created_at=models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=('-created_at',)
        indexes=[models.Index(fields=('user','is_read','created_at'),name='user_notif_unread_idx')]
        verbose_name='Уведомление'
        verbose_name_plural='Уведомления'
    def __str__(self):
        return f'{self.user}: {self.title}'


class SiteVisit(models.Model):
    """Privacy-minimal first-party pageview; no IP, user ID, cookie or raw search text."""
    path = models.CharField(max_length=500)
    source = models.CharField(max_length=100, default='direct')
    campaign = models.CharField(max_length=80, blank=True)
    referrer_host = models.CharField(max_length=255, blank=True)
    city = models.ForeignKey(City, on_delete=models.SET_NULL, null=True, blank=True, related_name='site_visits')
    has_search_query = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(fields=('created_at',), name='sitevisit_time_idx'),
            models.Index(fields=('path', 'created_at'), name='sitevisit_path_time_idx'),
            models.Index(fields=('source', 'created_at'), name='sitevisit_src_time_idx'),
        ]
        verbose_name = 'Просмотр страницы'
        verbose_name_plural = 'Просмотры страниц'

    def __str__(self):
        return f'{self.path} — {self.created_at:%Y-%m-%d %H:%M}'


class UserConsent(models.Model):
    """Versioned record of a user's acceptance of the platform's legal documents."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='legal_consent')
    terms_version = models.CharField(max_length=32)
    privacy_policy_version = models.CharField(max_length=32)
    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Согласие пользователя с документами'
        verbose_name_plural = 'Согласия пользователей'

    def __str__(self):
        return f'{self.user} — {self.accepted_at:%Y-%m-%d}'
