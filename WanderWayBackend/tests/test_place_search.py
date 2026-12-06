import os
from unittest.mock import patch

import gpxpy
import requests
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse
from rest_framework.test import APITestCase

from WanderWayBackend.models.poi_model import POI


@patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'test-key'})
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
