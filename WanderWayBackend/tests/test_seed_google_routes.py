from types import SimpleNamespace

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase

from WanderWayBackend.migrations.seed_forum_sample_routes import FORUM_SAMPLES
from WanderWayBackend.migrations.seed_google_routes import (
    GOOGLE_PLACES,
    SAMPLE_ROUTES,
    seed_google_routes,
)
from WanderWayBackend.models.forum_post_model import ForumPost
from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.lib import get_route_pois


class GoogleRouteMigrationTests(TestCase):
    def test_sample_routes_use_google_places_and_keep_seeded_forum_posts(self):
        self.assertFalse(POI.objects.filter(google_place_id__isnull=True).exists())
        expanded_posts = ForumPost.objects.filter(author__username='wanderway_samples')
        self.assertEqual(expanded_posts.count(), len(FORUM_SAMPLES))
        self.assertEqual(ForumPost.objects.exclude(pk__in=expanded_posts).count(), 5)
        routes = set()
        for route in Route.objects.exclude(pk__in=expanded_posts.values('route_id')):
            self.assertEqual(route.filePath, '')
            self.assertEqual(route.itinerary['mode'], 'WALK')
            places, _ = get_route_pois(route)
            self.assertTrue(all(place.latitude is None and place.longitude is None for place in places))
            routes.add(tuple(place.google_place_id for place in places))
        self.assertEqual(routes, {
            tuple(GOOGLE_PLACES[stop][2] for stop in stops)
            for stops in SAMPLE_ROUTES.values()
        })
        self.assertEqual(expanded_posts.values('route_id').distinct().count(), len(FORUM_SAMPLES))
        for post in expanded_posts.select_related('route'):
            places, _ = get_route_pois(post.route)
            self.assertGreaterEqual(len(places), 3)
            self.assertTrue(all(place.google_place_id and place.latitude is None for place in places))

    def test_upgrade_reuses_existing_google_pois_and_preserves_custom_itineraries(self):
        sky_lat, sky_lng, sky_google_id = GOOGLE_PLACES['Sky Tower']
        legacy_sky = POI.objects.create(
            name='Sky Tower', latitude=sky_lat, longitude=sky_lng, sightseeing='modern_attractions',
        )
        google_sky, _ = POI.objects.get_or_create(google_place_id=sky_google_id)
        local_poi = POI.objects.create(name='Sky Tower', latitude=50, longitude=18)
        route = Route.objects.create(itinerary={
            'poi_ids': [legacy_sky.pk, local_poi.pk, google_sky.pk], 'mode': 'BICYCLE',
        })
        sample = Route.objects.create(filePath='rt1.gpx')
        user = get_user_model().objects.create_user('migration-test')
        post = ForumPost.objects.create(author=user, route=sample, title='My walk', body='Nice route.')

        seed_google_routes(apps, SimpleNamespace(connection=connection))

        self.assertFalse(POI.objects.filter(pk=legacy_sky.pk).exists())
        self.assertTrue(POI.objects.filter(pk=local_poi.pk).exists())
        route.refresh_from_db()
        self.assertEqual(route.itinerary, {'poi_ids': [google_sky.pk, local_poi.pk], 'mode': 'BICYCLE'})
        post.refresh_from_db()
        sample.refresh_from_db()
        self.assertEqual(post.route_id, sample.pk)
        self.assertEqual(len(sample.itinerary['poi_ids']), 4)
