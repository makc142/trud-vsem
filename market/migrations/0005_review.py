# Add completed application status and verified-interaction reviews.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('market', '0004_applicationmessage'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name='application',
            name='status',
            field=models.CharField(
                choices=[
                    ('new', 'Новый отклик'),
                    ('viewed', 'Просмотрен'),
                    ('accepted', 'Приглашён'),
                    ('rejected', 'Отклонён'),
                    ('completed', 'Сотрудничество завершено'),
                ],
                default='new',
                max_length=20,
            ),
        ),
        migrations.CreateModel(
            name='Review',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('rating', models.PositiveSmallIntegerField(choices=[(1, '1 — Очень плохо'), (2, '2 — Плохо'), (3, '3 — Нормально'), (4, '4 — Хорошо'), (5, '5 — Отлично')])),
                ('body', models.TextField(blank=True, max_length=2000)),
                ('is_published', models.BooleanField(default=False, verbose_name='Опубликован после модерации')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('application', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reviews', to='market.application')),
                ('reviewer', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='given_reviews', to=settings.AUTH_USER_MODEL)),
                ('reviewee', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='received_reviews', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Отзыв',
                'verbose_name_plural': 'Отзывы',
                'ordering': ('-created_at',),
                'indexes': [models.Index(fields=['reviewee', 'is_published'], name='reviewee_public_idx')],
                'constraints': [models.UniqueConstraint(fields=('application', 'reviewer'), name='unique_review_per_application_user')],
            },
        ),
    ]
