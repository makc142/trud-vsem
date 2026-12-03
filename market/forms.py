from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.models import User
from django.urls import reverse_lazy
from .models import Listing,Comment,Category,City,PricingPlan,Application,CandidateProfile,ListingReport
class RegisterForm(forms.ModelForm):
    password=forms.CharField(widget=forms.PasswordInput,min_length=8,label='Пароль')
    email=forms.EmailField(required=True,label='Электронная почта')
    accept_terms=forms.BooleanField(required=True,label='Принимаю пользовательское соглашение')
    accept_privacy=forms.BooleanField(required=True,label='Согласен на обработку персональных данных')
    class Meta:
        model=User; fields=['username','email','first_name','last_name']; labels={'username':'Логин','email':'Электронная почта','first_name':'Имя','last_name':'Фамилия'}
    def clean_email(self):
        email=self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError('Аккаунт с такой электронной почтой уже зарегистрирован.')
        return email
    def clean(self):
        cleaned=super().clean()
        password=cleaned.get('password')
        if password:
            candidate=User(username=cleaned.get('username',''),email=cleaned.get('email',''),first_name=cleaned.get('first_name',''),last_name=cleaned.get('last_name',''))
            try:
                validate_password(password,user=candidate)
            except ValidationError as error:
                self.add_error('password',error)
        return cleaned
    def save(self,commit=True):
        u=super().save(commit=False); u.set_password(self.cleaned_data['password']);
        if commit: u.save()
        return u
class ListingForm(forms.ModelForm):
    distribution_scope = forms.ChoiceField(
        choices=[
            ('one', 'Только выбранный город'),
            ('selected', 'Несколько выбранных городов'),
            ('regions', 'Один или несколько регионов'),
            ('all', 'Все активные города России'),
        ],
        label='Где показывать объявление',
        initial='one',
    )
    target_cities = forms.ModelMultipleChoiceField(
        queryset=City.objects.none(), required=False, label='Выберите города',
        widget=forms.SelectMultiple(attrs={'size': 7, 'data-city-targets': '1'}),
    )
    target_regions = forms.MultipleChoiceField(
        choices=(), required=False, label='Выберите регионы',
        widget=forms.SelectMultiple(attrs={'size': 7, 'data-region-targets': '1'}),
    )
    category_ref = forms.CharField(
        required=True,
        label='Профессия или специальность',
        widget=forms.TextInput(attrs={
            'list': 'profession-suggestions',
            'placeholder': 'Начните вводить профессию — можно указать любую',
            'autocomplete': 'off',
            'data-profession-autocomplete': '1',
            'data-suggest-url': reverse_lazy('profession_suggestions'),
        }),
    )

    class Meta:
        model = Listing
        fields = [
            'kind', 'title', 'description', 'city', 'distribution_scope', 'target_cities', 'category_ref',
            'salary_from', 'salary_to', 'price_text', 'schedule', 'budget',
            'deadline', 'location_details', 'contact_name', 'contact_phone',
            'contact_text', 'publish_contacts', 'privacy_consent', 'anonymous',
        ]
        labels = {
            'kind': 'Что размещаете', 'title': 'Заголовок', 'description': 'Описание',
            'city': 'Город', 'category_ref': 'Профессия или специальность',
            'salary_from': 'Оплата от, ₽', 'salary_to': 'Оплата до, ₽',
            'price_text': 'Условия оплаты', 'schedule': 'График / срок',
            'contact_text': 'Дополнительные контакты / способ связи',
            'contact_name': 'Имя для связи', 'contact_phone': 'Телефон',
            'location_details': 'Район / ориентир', 'budget': 'Бюджет заказчика',
            'deadline': 'Когда нужно выполнить',
            'publish_contacts': 'Разрешаю публиковать контакты в соцсетях',
            'privacy_consent': 'Согласен на обработку персональных данных',
            'anonymous': 'Опубликовать анонимно',
        }
        widgets = {
            'description': forms.Textarea(attrs={
                'rows': 5,
                'placeholder': 'Опишите задачу: что нужно сделать, объём работ, материалы и желаемый результат',
            }),
            'location_details': forms.TextInput(attrs={'placeholder': 'Например: Индустриальный район, без точного адреса'}),
            'budget': forms.TextInput(attrs={'placeholder': 'Например: 5 000 ₽ или договорная'}),
            'contact_phone': forms.TextInput(attrs={'placeholder': '+7 ...'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['kind'].choices = [
            ('job', 'Вакансия'),
            ('gig', 'Подработка или разовое задание'),
            ('service', 'Услуги'),
        ]
        self.fields['target_cities'].queryset = City.objects.filter(is_active=True).order_by('region', 'name')
        regions = City.objects.filter(is_active=True).exclude(region='').values_list('region', flat=True).distinct().order_by('region')
        self.fields['target_regions'].choices = [(region, region) for region in regions]
        if self.instance and self.instance.pk:
            self.fields['distribution_scope'].initial = self.instance.distribution_scope
            self.fields['target_regions'].initial = self.instance.target_regions

    def clean(self):
        cleaned = super().clean()
        profession = (cleaned.get('category_ref') or '').strip()
        cleaned['profession_text'] = profession
        category = (
            Category.objects.filter(pk=int(profession), is_active=True, children__isnull=True).first()
            if profession.isdigit()
            else Category.objects.filter(name__iexact=profession, is_active=True, children__isnull=True).first()
        ) if profession else None
        cleaned['category_ref'] = category
        kind = cleaned.get('kind')
        scope = cleaned.get('distribution_scope', 'one')
        if scope == 'selected' and not cleaned.get('target_cities'):
            self.add_error('target_cities', 'Выберите хотя бы один город.')
        if scope == 'regions' and not cleaned.get('target_regions'):
            self.add_error('target_regions', 'Выберите хотя бы один регион.')
        if not cleaned.get('privacy_consent'):
            self.add_error('privacy_consent', 'Необходимо согласие на обработку персональных данных.')
        if cleaned.get('publish_contacts') and not (cleaned.get('contact_phone') or cleaned.get('contact_text')):
            self.add_error('contact_phone', 'Укажите телефон или дополнительные контакты, если хотите публиковать их в соцсетях.')
        if category and kind and category.listing_kinds and kind not in category.listing_kinds:
            self.add_error('category_ref', 'Эта специальность не подходит для выбранного типа объявления. Уточните формулировку.')
        return cleaned
class CommentForm(forms.ModelForm):
    class Meta: model=Comment; fields=['body']; labels={'body':'Комментарий'}; widgets={'body':forms.Textarea(attrs={'rows':3,'placeholder':'Напишите сообщение...','maxlength':2000})}


class ApplicationForm(forms.ModelForm):
    class Meta:
        model=Application
        fields=['message']
        labels={'message':'Сопроводительное сообщение'}
        widgets={'message':forms.Textarea(attrs={'rows':4,'placeholder':'Опишите, какая помощь вам нужна или почему вы подходите для этой задачи...'})}


class CandidateProfileForm(forms.ModelForm):
    class Meta:
        model=CandidateProfile
        fields=['profession','city','experience','about','salary_min','salary_max','public']
        widgets={'about':forms.Textarea(attrs={'rows':6,'placeholder':'Расскажите о навыках, опыте и том, какую работу ищете'}),'profession':forms.TextInput(attrs={'placeholder':'Начните вводить профессию','autocomplete':'off','list':'profession-suggestions','data-profession-autocomplete':'1','data-suggest-url':reverse_lazy('profession_suggestions')}),'experience':forms.TextInput(attrs={'placeholder':'Например: 3 года, без опыта'}),'salary_min':forms.NumberInput(attrs={'min':0}),'salary_max':forms.NumberInput(attrs={'min':0})}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['city'].queryset=City.objects.filter(is_active=True).order_by('name')
        self.fields['city'].required=False
    def clean(self):
        cleaned=super().clean()
        low,high=cleaned.get('salary_min'),cleaned.get('salary_max')
        if low and high and low>high: self.add_error('salary_max','Зарплата «до» не может быть меньше зарплаты «от».')
        return cleaned


class ApplicationMessageForm(forms.Form):
    body=forms.CharField(
        max_length=3000,
        label='Сообщение',
        widget=forms.Textarea(attrs={'rows':3,'placeholder':'Напишите сообщение работодателю или кандидату…','maxlength':3000}),
    )


class ReviewForm(forms.Form):
    rating=forms.TypedChoiceField(
        choices=[(str(value),f'{value} из 5') for value in range(5,0,-1)],
        coerce=int,
        label='Оценка',
        widget=forms.Select(),
    )
    body=forms.CharField(
        max_length=2000,
        required=False,
        label='Комментарий',
        widget=forms.Textarea(attrs={'rows':5,'placeholder':'Опишите, как прошло сотрудничество — без личных контактов и оскорблений.'}),
    )


class ListingReportForm(forms.Form):
    reason=forms.ChoiceField(choices=ListingReport.REASONS,label='Причина жалобы')
    details=forms.CharField(
        max_length=1000,
        required=False,
        label='Подробности',
        widget=forms.Textarea(attrs={'rows':4,'placeholder':'Опишите, что именно вызывает подозрение (необязательно).','maxlength':1000}),
    )
