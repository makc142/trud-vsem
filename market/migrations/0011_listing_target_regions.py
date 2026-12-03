from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('market', '0010_userconsent'),
    ]

    operations = [
        migrations.AlterField(
            model_name='listing',
            name='distribution_scope',
            field=models.CharField(
                choices=[
                    ('one', 'Один город'),
                    ('selected', 'Выбранные города'),
                    ('regions', 'Выбранные регионы'),
                    ('all', 'Все активные города'),
                ],
                default='one',
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name='listing',
            name='target_regions',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
