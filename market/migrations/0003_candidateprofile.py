# Generated for public candidate profiles.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    dependencies = [('market','0002_application'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.CreateModel(name='CandidateProfile', fields=[('id',models.BigAutoField(auto_created=True,primary_key=True,serialize=False,verbose_name='ID')),('profession',models.CharField(blank=True,max_length=140,verbose_name='Желаемая профессия')),('experience',models.CharField(blank=True,max_length=160,verbose_name='Опыт работы')),('about',models.TextField(blank=True,max_length=3000,verbose_name='О себе')),('salary_min',models.PositiveIntegerField(blank=True,null=True,verbose_name='Желаемая зарплата от, ₽')),('salary_max',models.PositiveIntegerField(blank=True,null=True,verbose_name='Желаемая зарплата до, ₽')),('public',models.BooleanField(default=False,verbose_name='Показывать профиль работодателям')),('updated_at',models.DateTimeField(auto_now=True)),('city',models.ForeignKey(blank=True,null=True,on_delete=django.db.models.deletion.SET_NULL,related_name='candidate_profiles',to='market.city',verbose_name='Город')),('user',models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,related_name='candidate_profile',to=settings.AUTH_USER_MODEL))],options={'verbose_name':'Профиль соискателя','verbose_name_plural':'Профили соискателей'})]
