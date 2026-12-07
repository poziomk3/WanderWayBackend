from django.db import migrations


# The coordinates identify old seed rows. Only the Google Place IDs are stored
# for the migrated POIs.
GOOGLE_PLACES = {
    'Stary Ratusz': (51.109562, 17.031937, 'ChIJZbdqsXXCD0cRaN5OXkzLH5o'),
    'Katerdra św. Jana Chrzciciela': (51.114187, 17.046563, 'ChIJOYQ7UNfpD0cRdtMQIfwwU94'),
    'Hala Stulecia': (51.106938, 17.077312, 'ChIJaT7HDCfoD0cRlyH-4MIQYJU'),
    'Ogród Japoński': (51.109687, 17.079062, 'ChIJg1sdgyboD0cR2Nhu9MSp4_8'),
    'Zoo Wrocław': (51.105688, 17.076188, 'ChIJT86vfifoD0cRLbauTNu0ARo'),
    'Sky Tower': (51.094562, 17.018937, 'ChIJ69Bg72rCD0cR64Mzy2JkKEY'),
    'Dworzec Świebodzki': (51.108062, 17.020063, 'ChIJd2MLCQzCD0cR4W7ob2UeBCc'),
    'Galeria Neon Side': (51.109938, 17.024563, 'ChIJXeor3GzDD0cR91kLJ8SCOK4'),
    'Hala Targowa': (51.112562, 17.039813, 'ChIJF4XX9tjpD0cRDzM_nahxFQU'),
    'Most Grunwaldzki': (51.109437, 17.052563, 'ChIJ9bdIjdXpD0cRy6hTne-lHFk'),
    'Muzeum Narodowe': (51.110937, 17.047688, 'ChIJETCeNdbpD0cRb5LArfNTaCY'),
    'Wrocławska Fontanna Multimedialna': (51.108812, 17.078938, 'ChIJX5cfeijoD0cRSLGsxqvLLKA'),
    'Plac Nowy Targ': (51.111312, 17.038312, 'ChIJg0QwnNjpD0cR1LSjJYnsGk8'),
    'Narodowe Forum Muzyki im. Witolda Lutosławskiego': (
        51.107062, 17.026438, 'ChIJZ1PHZHPCD0cR6_pEv0czOxw',
    ),
    'Panorama Racławicka': (51.110312, 17.044938, 'ChIJt3QO4tfpD0cRGn3pBQc7SDc'),
    'Bastion Sakwowy': (51.104813, 17.038562, 'ChIJN6GwQADDD0cRRd91md71Duo'),
    'Teatr Muzyczny „Capitol”': (51.100562, 17.029812, 'ChIJ_0HIGm7CD0cRbhd4KwFKfAE'),
    'Pałac Królewski we Wrocławiu': (51.107437, 17.028813, 'ChIJQzaTiHTCD0cRcUGQCGGX4ZM'),
    'Gmach główny Uniwersytetu Wrocławskiego': (51.114062, 17.034438, 'ChIJi7BXA9_pD0cRQzVsROEKOmk'),
}

SAMPLE_ROUTES = {
    'rt1.gpx': ['Pałac Królewski we Wrocławiu', 'Stary Ratusz', 'Plac Nowy Targ', 'Hala Targowa'],
    'rt2.gpx': [
        'Gmach główny Uniwersytetu Wrocławskiego', 'Hala Targowa', 'Katerdra św. Jana Chrzciciela',
    ],
    'rt3.gpx': ['Zoo Wrocław', 'Hala Stulecia', 'Wrocławska Fontanna Multimedialna', 'Ogród Japoński'],
    'rt4.gpx': [
        'Dworzec Świebodzki', 'Galeria Neon Side', 'Narodowe Forum Muzyki im. Witolda Lutosławskiego',
    ],
    'rt5.gpx': ['Panorama Racławicka', 'Muzeum Narodowe', 'Most Grunwaldzki'],
}


def seed_google_routes(apps, schema_editor):
    using = schema_editor.connection.alias
    pois = apps.get_model('WanderWayBackend', 'POI').objects.using(using)
    routes = apps.get_model('WanderWayBackend', 'Route').objects.using(using)
    posts = apps.get_model('WanderWayBackend', 'ForumPost').objects.using(using)

    original_pois = {
        name: list(pois.filter(
            name=name, latitude=latitude, longitude=longitude, google_place_id__isnull=True,
        ).order_by('pk'))
        for name, (latitude, longitude, _) in GOOGLE_PLACES.items()
    }
    assigned_routes = routes.filter(itinerary__isnull=False)
    used_poi_ids = {
        poi_id for itinerary in assigned_routes.values_list('itinerary', flat=True).iterator()
        for poi_id in itinerary['poi_ids']
    }
    sample_poi_names = {name for stops in SAMPLE_ROUTES.values() for name in stops}
    seed_ids = {}
    replacements = {}
    obsolete_ids = set()
    for name, (_, _, place_id) in GOOGLE_PLACES.items():
        matches = original_pois[name]
        old_ids = {poi.pk for poi in matches}
        obsolete_ids.update(old_ids)
        if name not in sample_poi_names and not (old_ids & used_poi_ids):
            continue

        poi = pois.filter(google_place_id=place_id).first()
        if poi is None and matches:
            # Keep the original numeric ID when a Google lookup hasn't already assigned one.
            poi = matches[0]
            poi.google_place_id = place_id
            poi.name = poi.description = ''
            poi.latitude = poi.longitude = None
            poi.save(update_fields=['google_place_id', 'name', 'description', 'latitude', 'longitude'])
            obsolete_ids.remove(poi.pk)
        elif poi is None:
            poi = pois.create(google_place_id=place_id)
        elif matches and not poi.sightseeing:
            poi.sightseeing = matches[0].sightseeing
            poi.save(update_fields=['sightseeing'])

        seed_ids[name] = poi.pk
        replacements.update((old_id, poi.pk) for old_id in old_ids if old_id != poi.pk)

    if replacements:
        for route in assigned_routes.iterator():
            itinerary = route.itinerary
            poi_ids = itinerary['poi_ids']
            updated_ids = list(dict.fromkeys(replacements.get(poi_id, poi_id) for poi_id in poi_ids))
            if updated_ids != poi_ids:
                itinerary['poi_ids'] = updated_ids
                route.save(update_fields=['itinerary'])

    for filepath, stops in SAMPLE_ROUTES.items():
        itinerary = {'poi_ids': [seed_ids[name] for name in stops], 'mode': 'WALK'}
        if not routes.filter(filePath=filepath, itinerary__isnull=True).update(
            filePath='', itinerary=itinerary,
        ):
            routes.create(filePath='', itinerary=itinerary)

    # The old bootstrap imported the test fixture as a route too. Keep IDs for
    # any forum posts that reference it, and remove the unused fixture rows.
    test_routes = routes.filter(filePath='test.gpx', itinerary__isnull=True)
    referenced_ids = posts.filter(route__in=test_routes).values_list('route_id', flat=True)
    test_routes.filter(pk__in=referenced_ids).update(
        filePath='',
        itinerary={'poi_ids': [seed_ids[name] for name in SAMPLE_ROUTES['rt5.gpx']], 'mode': 'WALK'},
    )
    test_routes.delete()

    pois.filter(pk__in=obsolete_ids).delete()


class Migration(migrations.Migration):
    dependencies = [('WanderWayBackend', 'poi_google_place')]

    operations = [migrations.RunPython(seed_google_routes)]
