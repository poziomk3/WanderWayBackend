from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('WanderWayBackend', 'forum_post_init'),
    ]

    operations = [
        migrations.AddField(
            model_name='route',
            name='itinerary',
            field=models.JSONField(null=True),
        ),
    ]
