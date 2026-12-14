import json
import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch

import gpxpy
import requests
from django.conf import settings
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from WanderWayBackend.models.poi_model import POI


@patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'test-key'})
@override_settings(DEV_CACHE_POI_IMAGES=False)
class PlaceSearchTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_authenticate(user=get_user_model().objects.create_user('places-test'))
        self.search_url = reverse('search_pois')
        self.place = {
            'id': 'ChIJ-example',
            'displayName': {'text': 'Japanese Garden'},
            'formattedAddress': 'Wrocław, Poland',
            'location': {'latitude': 51.109, 'longitude': 17.079},
            'attributions': [{'provider': 'Example data provider', 'providerUri': 'https://example.com'}],
        }

    @patch('WanderWayBackend.views.route.places.requests.request')
    def test_search_reuses_id_and_coordinates_without_storing_google_labels(self, request):
        request.return_value.status_code = 200
        request.return_value.json.side_effect = [
            {'places': [self.place]},
            {**self.place, 'displayName': {'text': 'Japanese Garden Wrocław'}},
        ]

        first = self.client.get(self.search_url, {'q': '  Japanese   Garden  '})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first['Cache-Control'], 'no-store')
        self.assertEqual(request.call_args.args[0], 'POST')
        self.assertEqual(request.call_args.kwargs['json']['textQuery'], 'Japanese Garden')
        result, = first.data['pois']
        self.assertEqual(result['name'], 'Japanese Garden')
        self.assertEqual(result['description'], 'Wrocław, Poland')
        self.assertEqual(result['attributions'], self.place['attributions'])

        stored = POI.objects.get(pk=result['id'])
        self.assertEqual(stored.google_place_id, 'ChIJ-example')
        self.assertEqual((stored.name, stored.description), ('', ''))
        self.assertEqual((stored.latitude, stored.longitude), (None, None))

        repeated = self.client.get(self.search_url, {'q': 'japanese garden'})
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(request.call_args.args, (
            'GET', 'https://places.googleapis.com/v1/places/ChIJ-example',
        ))
        self.assertEqual(repeated.data['pois'][0]['id'], result['id'])
        self.assertEqual(repeated.data['pois'][0]['name'], 'Japanese Garden Wrocław')

        generation = self.client.post(reverse('gen_routes'), {
            'pois': [stored.id], 'preferences': {'transport': 'walking'},
        }, format='json')
        self.assertEqual(generation.status_code, 201)
        route_id, = generation.data['routeIds']
        route = self.client.get(reverse('get_route', args=[route_id]))
        self.assertEqual(route.status_code, 200)
        document = gpxpy.parse(b''.join(route.streaming_content))
        self.assertEqual(
            [(waypoint.latitude, waypoint.longitude) for waypoint in document.waypoints],
            [(51.109, 17.079), (51.109, 17.079)],
        )
        self.assertEqual(request.call_count, 2)

        cache.clear()
        request.return_value.json.side_effect = None
        request.return_value.json.return_value = {'location': self.place['location']}
        self.client.get(reverse('get_route', args=[route_id])).close()
        self.assertEqual(request.call_args.kwargs['headers']['X-Goog-FieldMask'], 'location')

    @patch('WanderWayBackend.views.route.places.requests.request')
    def test_empty_search_is_cached_but_provider_failure_is_retryable(self, request):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {}
        self.assertEqual(self.client.get(self.search_url, {'q': '  '}).status_code, 400)
        request.assert_not_called()

        request.side_effect = requests.Timeout
        self.assertEqual(self.client.get(self.search_url, {'q': 'No matches'}).status_code, 502)
        request.side_effect = None
        for _ in range(2):
            response = self.client.get(self.search_url, {'q': '  No matches  '})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, {'pois': []})
        self.assertEqual(request.call_count, 2)

    @patch('WanderWayBackend.views.route.places.requests.request')
    def test_multiple_matches_use_one_text_search_per_submission_and_keep_provider_order(self, request):
        request.return_value.status_code = 200
        request.return_value.json.return_value = {
            'places': [self.place, {
                **self.place, 'id': 'AnotherPlace', 'displayName': {'text': 'Other garden'},
            }],
        }
        first = self.client.get(self.search_url, {'q': 'Garden'}).data['pois']
        second = self.client.get(self.search_url, {'q': 'Garden'}).data['pois']
        self.assertEqual([place['name'] for place in first], ['Japanese Garden', 'Other garden'])
        self.assertEqual(first, second)
        self.assertEqual(request.call_count, 2)
        self.assertTrue(all(call.args[0] == 'POST' for call in request.call_args_list))

    @patch('WanderWayBackend.views.route.places.requests.get')
    @patch('WanderWayBackend.views.route.places._place_details')
    def test_poi_image_uses_exact_place_photo_and_sends_fresh_jpeg(self, details, google_get):
        poi = POI.objects.create(google_place_id='ChIJ-example')
        details.return_value = {'photos': [{
            'name': 'places/ChIJ-example/photos/photo-id',
            'authorAttributions': [{'displayName': 'Photo Author'}],
        }]}
        photo_uri = 'https://lh3.googleusercontent.com/place-photo'
        media_response, download_response = MagicMock(), MagicMock()
        google_get.side_effect = [media_response, download_response]
        media = media_response.__enter__.return_value
        media.status_code = 200
        media.json.return_value = {'photoUri': photo_uri}
        download = download_response.__enter__.return_value
        download.status_code = 200
        download.headers = {'Content-Type': 'image/png'}
        png = BytesIO()
        Image.new('RGB', (400, 300), 'blue').save(png, format='PNG')
        download.content = png.getvalue()

        response = self.client.get(reverse('get_poi_img', args=[poi.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/jpeg')
        self.assertEqual(response['Cache-Control'], 'no-store')
        details.assert_called_once_with('ChIJ-example', 'photos')
        self.assertEqual(google_get.call_args_list, [
            call(
                'https://places.googleapis.com/v1/places/ChIJ-example/photos/photo-id/media',
                params={'maxWidthPx': 800, 'maxHeightPx': 600, 'skipHttpRedirect': 'true'},
                headers={'X-Goog-Api-Key': 'test-key'},
                timeout=(3, 7),
                allow_redirects=False,
            ),
            call(photo_uri, timeout=(3, 7), allow_redirects=False),
        ])
        with Image.open(BytesIO(b''.join(response.streaming_content))) as result:
            self.assertEqual(result.format, 'JPEG')
            self.assertGreater(result.height, 350)
            self.assertGreater(result.getpixel((100, 100))[2], 240)

    @patch('WanderWayBackend.views.route.lib._place_map_preview')
    @patch('WanderWayBackend.views.route.places._place_details', return_value={})
    def test_poi_image_uses_map_when_google_lists_no_photos(self, details, preview):
        poi = POI.objects.create(google_place_id='ChIJ-example')
        preview.return_value = BytesIO(b'map preview')

        response = self.client.get(reverse('get_poi_img', args=[poi.id]))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['X-POI-Image-Type'], 'map')
        self.assertEqual(b''.join(response.streaming_content), b'map preview')
        details.assert_called_once_with('ChIJ-example', 'photos')
        preview.assert_called_once_with(poi)

    @patch('WanderWayBackend.views.route.lib.get_place_photo')
    def test_separate_attribution_keeps_original_photo_dimensions(self, photo):
        poi = POI.objects.create(google_place_id='ChIJ-example')
        authors = [{'provider': 'Michał', 'providerUri': 'https://maps.google.com/example'}]
        png = BytesIO()
        Image.new('RGB', (300, 500), 'blue').save(png, format='PNG')
        photo.return_value = (png.getvalue(), authors)

        response = self.client.get(reverse('get_poi_img', args=[poi.id]), {'attribution': 'separate'})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response['X-POI-Photo-Attribution']), authors)
        with Image.open(BytesIO(b''.join(response.streaming_content))) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertEqual(image.size, (300, 500))

    @patch('WanderWayBackend.views.route.lib._render_place_photo')
    @patch('WanderWayBackend.views.route.lib.get_place_photo')
    def test_development_image_cache_reuses_photo_and_production_bypasses_it(self, photo, render):
        poi = POI.objects.create(google_place_id='ChIJ-example')
        url = reverse('get_poi_img', args=[poi.id])
        photo.return_value = (b'google photo', [{'provider': 'Photo Author', 'providerUri': None}])
        render.side_effect = [BytesIO(b'development image'), BytesIO(b'fresh image')]
        directory = self.enterContext(TemporaryDirectory())
        cache_settings = {
            **settings.CACHES,
            'dev_poi_images': {**settings.CACHES['dev_poi_images'], 'LOCATION': directory},
        }

        with self.settings(CACHES=cache_settings, DEBUG=True, DEV_CACHE_POI_IMAGES=True):
            for _ in range(2):
                response = self.client.get(url)
                self.assertEqual(b''.join(response.streaming_content), b'development image')
                self.assertEqual(response['Cache-Control'], 'no-store')
            photo.assert_called_once_with('ChIJ-example')
            self.assertTrue(list(Path(directory).glob('*.djcache')))

            with self.settings(DEBUG=False):
                response = self.client.get(url)
                self.assertEqual(b''.join(response.streaming_content), b'fresh image')
            self.assertEqual(photo.call_count, 2)
