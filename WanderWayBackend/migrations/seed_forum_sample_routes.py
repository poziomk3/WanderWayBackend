from django.contrib.auth.hashers import make_password
from django.db import migrations

from .seed_google_routes import GOOGLE_PLACES


ADDITIONAL_PLACES = {
    'Rynek': 'ChIJp6ampXXCD0cRzmLAY158xEU',
    'Plac Solny': 'ChIJ906Z43TCD0cRh8NTqFndugA',
    'Bazylika św. Elżbiety': 'ChIJyX60mBDCD0cRGOjRS-zBIqE',
    'Synagoga Pod Białym Bocianem': 'ChIJfV3xWgvCD0cRhPo9maPGe94',
    'Dzielnica Czterech Wyznań': 'ChIJX85aDwvCD0cRVtGKdxYNRkg',
    'Ogród Botaniczny': 'ChIJi1mrNADpD0cR5vV0ZjYYaTk',
    'Most Tumski': 'ChIJh3zAntnpD0cRRZEa7YFuBX0',
    'Wyspa Słodowa': 'ChIJx9krpN7pD0cRogVEaGC8mR4',
    'Bulwar Xawerego Dunikowskiego': 'ChIJX7wildfpD0cRLAP0oOm1Q8s',
    'Hydropolis': 'ChIJ00svx4DCD0cRWRQck-i2I18',
    'Park Szczytnicki': 'ChIJb3m4KTvoD0cReFlstvsfxKU',
    'Polinka na Grobli': 'ChIJHcacTX7CD0cRHvHZql2FAuY',
    'Opera Wrocławska': 'ChIJASfR7nPCD0cRMi2uKhtmevg',
    'Muzeum Współczesne Wrocław': 'ChIJP6gUKgHCD0cR26UmyH_G_IE',
    'Park Staromiejski': 'ChIJO0omFnHCD0cRtuMQv6VWJUE',
    'Muzeum Architektury': 'ChIJazJy8XfCD0cRvCTZFwTfdO4',
    'Kolejkowo': 'ChIJvZDH9QvCD0cR_6j8YM3jNww',
}

# Titles, descriptions and ordered stops for example forum posts.
FORUM_SAMPLES = (
    (
        'From the station to the Market Square',
        'Start at the former Świebodzki station and cross the western Old Town to the market.',
        ('Dworzec Świebodzki', 'Galeria Neon Side', 'Plac Solny', 'Rynek'),
    ),
    (
        'A short walk through the Four Denominations District',
        'A compact route around the district, with the White Stork Synagogue and a neon-lit courtyard.',
        ('Dzielnica Czterech Wyznań', 'Synagoga Pod Białym Bocianem', 'Galeria Neon Side'),
    ),
    (
        'Markets and historic squares',
        'Compare the Old Town squares, then end at Hala Targowa for a food stop.',
        ('Plac Solny', 'Rynek', 'Plac Nowy Targ', 'Hala Targowa'),
    ),
    (
        'Royal Palace and the music quarter',
        'A city-centre walk that pairs the Royal Palace with the opera and National Forum of Music.',
        ('Pałac Królewski we Wrocławiu', 'Opera Wrocławska', 'Narodowe Forum Muzyki im. Witolda Lutosławskiego'),
    ),
    (
        'Old Town basilica and university',
        'See St. Elizabeth’s Basilica and the main university building in a short architecture walk.',
        ('Bazylika św. Elżbiety', 'Rynek', 'Gmach główny Uniwersytetu Wrocławskiego'),
    ),
    (
        'The university and Słodowa Island',
        'Cross from the university to Słodowa Island, then continue toward the cathedral.',
        ('Gmach główny Uniwersytetu Wrocławskiego', 'Wyspa Słodowa', 'Most Tumski', 'Katerdra św. Jana Chrzciciela'),
    ),
    (
        'Riverside walk to Grunwaldzki Bridge',
        'Walk from the market hall along the Odra promenade and over Grunwaldzki Bridge.',
        ('Hala Targowa', 'Bulwar Xawerego Dunikowskiego', 'Muzeum Narodowe', 'Most Grunwaldzki'),
    ),
    (
        'Art museums along the Odra',
        'Pair the Racławice Panorama with the National Museum and finish with a walk along the river.',
        ('Panorama Racławicka', 'Muzeum Narodowe', 'Bulwar Xawerego Dunikowskiego'),
    ),
    (
        'Architecture museum and the old fortifications',
        'Start at the Architecture Museum and walk toward the remnants of the city walls at Bastion Sakwowy.',
        ('Muzeum Architektury', 'Panorama Racławicka', 'Bastion Sakwowy', 'Park Staromiejski'),
    ),
    (
        'Hydropolis and the cable car',
        'Explore the water museum, then head to the Polinka terminal by the river.',
        ('Hydropolis', 'Polinka na Grobli', 'Most Grunwaldzki'),
    ),
    (
        'Odra walk from Grunwaldzki Bridge to Hydropolis',
        'Cross the river and follow the Na Grobli side to the water museum.',
        ('Muzeum Narodowe', 'Most Grunwaldzki', 'Polinka na Grobli', 'Hydropolis'),
    ),
    (
        'Parks from the Old Town to the river',
        'Take a green break at Park Staromiejski before continuing to the Odra promenade.',
        ('Park Staromiejski', 'Bastion Sakwowy', 'Muzeum Architektury', 'Bulwar Xawerego Dunikowskiego'),
    ),
    (
        'From the opera to the Capitol theatre',
        'A walk past the opera, the Old Town park and the Capitol Musical Theatre.',
        ('Opera Wrocławska', 'Park Staromiejski', 'Teatr Muzyczny „Capitol”'),
    ),
    (
        'Sky Tower and the city’s theatres',
        'Head north from Sky Tower through the theatre district to the opera.',
        ('Sky Tower', 'Teatr Muzyczny „Capitol”', 'Opera Wrocławska'),
    ),
    (
        'Miniature trains and live music',
        'Start at Kolejkowo and finish at the National Forum of Music.',
        ('Kolejkowo', 'Teatr Muzyczny „Capitol”', 'Narodowe Forum Muzyki im. Witolda Lutosławskiego'),
    ),
    (
        'Contemporary art and neon',
        'Combine the contemporary museum’s bunker with the old railway station and Neon Side Gallery.',
        ('Muzeum Współczesne Wrocław', 'Dworzec Świebodzki', 'Galeria Neon Side'),
    ),
    (
        'Bunker to basilica',
        'A west-to-centre architecture walk from the contemporary museum to St. Elizabeth’s Basilica.',
        ('Muzeum Współczesne Wrocław', 'Dzielnica Czterech Wyznań', 'Plac Solny', 'Bazylika św. Elżbiety'),
    ),
    (
        'Family afternoon at the zoo and fountain',
        'Visit the zoo before heading to Centennial Hall and the Multimedia Fountain.',
        ('Zoo Wrocław', 'Hala Stulecia', 'Wrocławska Fontanna Multimedialna'),
    ),
    (
        'Szczytnicki Park and Japanese Garden',
        'A park-first walk with time to explore the Japanese Garden.',
        ('Park Szczytnicki', 'Ogród Japoński', 'Wrocławska Fontanna Multimedialna'),
    ),
    (
        'Centennial Hall park circuit',
        'Start at Centennial Hall and pass the fountain and Japanese Garden before entering Szczytnicki Park.',
        ('Hala Stulecia', 'Wrocławska Fontanna Multimedialna', 'Ogród Japoński', 'Park Szczytnicki'),
    ),
    (
        'East Wrocław from river to garden',
        'Walk east from Grunwaldzki Bridge toward Centennial Hall and finish at the Japanese Garden.',
        ('Most Grunwaldzki', 'Park Szczytnicki', 'Hala Stulecia', 'Ogród Japoński'),
    ),
    (
        'Island picnic and cathedral',
        'Start at Słodowa Island for a picnic break, then make the short walk to Cathedral Island.',
        ('Wyspa Słodowa', 'Most Tumski', 'Katerdra św. Jana Chrzciciela'),
    ),
    (
        'Across Cathedral Island to the market hall',
        'Begin in the Botanical Garden, cross Most Tumski and finish inside the market hall.',
        ('Ogród Botaniczny', 'Katerdra św. Jana Chrzciciela', 'Most Tumski', 'Hala Targowa'),
    ),
    (
        'A rainy-day museum route',
        'Three museum stops close to one another, with short outdoor legs between them.',
        ('Muzeum Architektury', 'Panorama Racławicka', 'Muzeum Narodowe'),
    ),
    (
        'From the Old Town Hall to the panorama',
        'Start at the medieval Town Hall and head east toward the Racławice Panorama.',
        ('Stary Ratusz', 'Plac Nowy Targ', 'Muzeum Architektury', 'Panorama Racławicka'),
    ),
    (
        'Royal Palace to the White Stork Synagogue',
        'A short history route through the palace, the synagogue and the Four Denominations District.',
        ('Pałac Królewski we Wrocławiu', 'Synagoga Pod Białym Bocianem', 'Dzielnica Czterech Wyznań'),
    ),
    (
        'Modern Wrocław from Sky Tower',
        'Visit the model railway and finish at the National Forum of Music for contemporary architecture.',
        ('Sky Tower', 'Kolejkowo', 'Narodowe Forum Muzyki im. Witolda Lutosławskiego'),
    ),
    (
        'Evening lights by Centennial Hall',
        'Come from Szczytnicki Park and finish at the fountain by Centennial Hall.',
        ('Park Szczytnicki', 'Hala Stulecia', 'Wrocławska Fontanna Multimedialna'),
    ),
    (
        'Ostrów Tumski and the Botanical Garden',
        'Cross Most Tumski to the cathedral and end with a garden walk.',
        ('Most Tumski', 'Katerdra św. Jana Chrzciciela', 'Ogród Botaniczny'),
    ),
    (
        'Old Town highlights',
        'A first visit to the Market Square, Town Hall, flower market and Royal Palace.',
        ('Rynek', 'Stary Ratusz', 'Plac Solny', 'Pałac Królewski we Wrocławiu'),
    ),
)


def seed_forum_samples(apps, schema_editor):
    using = schema_editor.connection.alias
    user_model = apps.get_model('auth', 'User')
    pois = apps.get_model('WanderWayBackend', 'POI').objects.using(using)
    routes = apps.get_model('WanderWayBackend', 'Route').objects.using(using)
    posts = apps.get_model('WanderWayBackend', 'ForumPost').objects.using(using)

    author, _ = user_model.objects.using(using).get_or_create(
        username='wanderway_samples',
        defaults={'password': make_password(None), 'is_active': False},
    )
    place_ids = {name: data[2] for name, data in GOOGLE_PLACES.items()} | ADDITIONAL_PLACES
    place_names = {name for _, _, stops in FORUM_SAMPLES for name in stops}
    poi_ids = {
        name: pois.get_or_create(google_place_id=place_ids[name])[0].pk
        for name in sorted(place_names)
    }
    for title, description, stops in FORUM_SAMPLES:
        if posts.filter(author=author, title=title).exists():
            continue
        route = routes.create(itinerary={
            'mode': 'WALK', 'poi_ids': [poi_ids[stop] for stop in stops],
        })
        body = f'{description}\n\nStops in Wrocław: {", ".join(stops)}.'
        posts.create(route=route, author=author, title=title, body=body, rating=5)


class Migration(migrations.Migration):
    dependencies = [('WanderWayBackend', 'seed_google_routes')]

    operations = [migrations.RunPython(seed_forum_samples)]
