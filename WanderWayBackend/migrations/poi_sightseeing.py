from django.db import migrations, models


def tag_seeded_pois(apps, schema_editor):
    poi = apps.get_model('WanderWayBackend', 'POI')
    categories = {
        'nature': ['Ogród Japoński', 'Zoo Wrocław'],
        'modern_attractions': [
            'Sky Tower', 'Galeria Neon Side', 'Wrocławska Fontanna Multimedialna',
            'Narodowe Forum Muzyki im. Witolda Lutosławskiego', 'Teatr Muzyczny „Capitol”',
        ],
        'historical': [
            'Stary Ratusz', 'Katerdra św. Jana Chrzciciela', 'Hala Stulecia',
            'Dworzec Świebodzki', 'Hala Targowa', 'Most Grunwaldzki', 'Muzeum Narodowe',
            'Plac Nowy Targ', 'Panorama Racławicka', 'Bastion Sakwowy',
            'Pałac Królewski we Wrocławiu', 'Gmach główny Uniwersytetu Wrocławskiego',
        ],
    }
    for category, names in categories.items():
        poi.objects.using(schema_editor.connection.alias).filter(name__in=names).update(
            sightseeing=category,
        )


class Migration(migrations.Migration):
    dependencies = [('WanderWayBackend', 'route_itinerary')]

    operations = [
        migrations.AddField(
            model_name='poi',
            name='sightseeing',
            field=models.CharField(
                blank=True, max_length=18,
                choices=[
                    ('historical', 'Historical'),
                    ('nature', 'Nature'),
                    ('modern_attractions', 'Modern attractions'),
                ],
            ),
        ),
        migrations.RunPython(tag_seeded_pois, migrations.RunPython.noop),
    ]
