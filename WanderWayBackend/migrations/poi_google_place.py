from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('WanderWayBackend', 'poi_sightseeing')]

    operations = [
        migrations.AddField(
            model_name='poi', name='google_place_id', field=models.TextField(null=True, unique=True),
        ),
        migrations.AlterField(model_name='poi', name='latitude', field=models.FloatField(null=True)),
        migrations.AlterField(model_name='poi', name='longitude', field=models.FloatField(null=True)),
    ]
