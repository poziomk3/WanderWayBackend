import os
from io import BytesIO
from unittest.mock import Mock, patch

import gpxpy
import requests
from PIL import Image
from polyline import polyline
from rest_framework.authtoken.admin import User
from rest_framework.test import APITestCase, APIClient
from rest_framework import status
from django.urls import reverse
from WanderWayBackend.models.forum_post_model import ForumPost
from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.lib import get_route_pois


@patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'test-key'})
class RouteViewsTests(APITestCase):

    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='testuser', password='testpassword')
        self.client.force_authenticate(user=self.user)
        self.poi = POI.objects.create(name='Test POI', description="POI created in order to conduct unit tests.", longitude=0.0, latitude=0.0)
        self.route = Route.objects.create(filePath='test.gpx')

    def test_get_all_pois(self):
        url = reverse('get_pois')
        self.client.force_authenticate(user=self.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('pois', response.data)

    def test_get_poi(self):
        url = reverse('get_poi', args=[self.poi.id])
        self.client.force_authenticate(user=self.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.poi.id)

    def test_single_stop_works_with_android_payload(self):
        url = reverse('gen_routes')
        response = self.client.post(
            url, {'pois': [self.poi.id], 'preferences': 'preferences'}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        route_id, = response.data['routeIds']
        self.assertNotEqual(route_id, self.route.id)
        gpx_response = self.client.get(reverse('get_route', args=[route_id]))
        document = gpxpy.parse(b''.join(gpx_response.streaming_content))
        self.assertEqual(len(document.waypoints), 2)
        self.assertEqual(
            [int(point.extensions[0].text) for point in document.waypoints],
            [self.poi.id, self.poi.id],
        )

    @patch('WanderWayBackend.views.route.planning.requests.post')
    def test_generated_routes_follow_google_matrix_and_serve_gpx(self, google_post):
        second = POI.objects.create(name='Second', latitude=1, longitude=2)
        third = POI.objects.create(name='Third', latitude=2, longitude=3)
        pois = [self.poi, second, third]
        matrix = [
            {
                'originIndex': start,
                'destinationIndex': end,
                'condition': 'ROUTE_EXISTS',
                'duration': f'{duration}s',
                'distanceMeters': metres,
            }
            for start, end, duration, metres in [
                (0, 1, 10, 100), (1, 2, 10, 100), (2, 1, 12, 115),
                (1, 0, 11, 110), (0, 2, 30, 210), (2, 0, 30, 210),
            ]
        ]
        del matrix[0]['originIndex']
        del matrix[3]['destinationIndex']
        google_post.return_value = Mock(**{'json.return_value': matrix})
        data = {'pois': [poi.id for poi in pois], 'preferences': 'preferences'}
        generated_url = reverse('gen_routes')
        response = self.client.post(generated_url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(google_post.call_count, 1)
        route_ids = response.data['routeIds']
        self.assertEqual(len(route_ids), 3)
        fastest = Route.objects.get(pk=route_ids[0])
        self.assertEqual(fastest.itinerary, {'poi_ids': data['pois'], 'mode': 'WALK'})
        self.assertEqual(get_route_pois(fastest), (pois, 'Ok'))
        self.assertEqual(google_post.call_count, 1)

        data['preferences'] = {'sightseeing': 'nature', 'transport': 'bike'}
        scenic = self.client.post(generated_url, data, format='json')
        self.assertEqual(scenic.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(scenic.data['routeIds']), 3)
        scenic_first = Route.objects.get(pk=scenic.data['routeIds'][0])
        self.assertEqual(scenic_first.itinerary, {'poi_ids': data['pois'][::-1], 'mode': 'BICYCLE'})
        self.assertEqual(google_post.call_args.kwargs['json']['travelMode'], 'BICYCLE')

        points = [(0, 0), (0.4, 0.5), (1, 2), (2, 3)]
        google_post.return_value = Mock(**{'json.return_value': {
            'routes': [{'polyline': {'encodedPolyline': polyline.encode(points)}}],
        }})
        gpx_response = self.client.get(reverse('get_route', args=[fastest.id]))
        self.assertEqual(gpx_response['Content-Type'], 'application/gpx+xml')
        document = gpxpy.parse(b''.join(gpx_response.streaming_content))
        self.assertEqual([point.name for point in document.waypoints], [poi.name for poi in pois])
        self.assertIn('in beta', document.description)
        self.assertEqual(
            [(point.latitude, point.longitude) for point in document.routes[0].points], points,
        )
        self.assertEqual(
            google_post.call_args.kwargs['json']['intermediates'],
            [{'location': {'latLng': {'latitude': second.latitude, 'longitude': second.longitude}}}],
        )

        with patch('WanderWayBackend.views.route.lib.requests.get') as static_map:
            image = BytesIO()
            Image.new('RGB', (1280, 720), 'blue').save(image, format='JPEG')
            static_map.return_value.__enter__.return_value.content = image.getvalue()
            preview = self.client.get(reverse('get_route_img', args=[fastest.id]))
            self.assertEqual(preview['Content-Type'], 'image/jpeg')
            with Image.open(BytesIO(b''.join(preview.streaming_content))) as rendered:
                self.assertEqual(rendered.format, 'JPEG')
                self.assertGreater(rendered.height, 720)
            self.assertIn('path=', static_map.call_args.args[0])

    @patch('WanderWayBackend.views.route.planning.requests.post')
    def test_sightseeing_preferences_reorder_the_same_selected_pois(self, google_post):
        self.poi.sightseeing = 'historical'
        self.poi.save(update_fields=['sightseeing'])
        park = POI.objects.create(name='Park', latitude=1, longitude=2, sightseeing='nature')
        tower = POI.objects.create(
            name='Tower', latitude=2, longitude=3, sightseeing='modern_attractions',
        )
        ids = [self.poi.id, park.id, tower.id]
        google_post.return_value.json.return_value = [
            {'originIndex': start, 'destinationIndex': end, 'condition': 'ROUTE_EXISTS',
             'duration': '10s', 'distanceMeters': 100}
            for start in range(3) for end in range(3) if start != end
        ]
        for preference, first_poi in zip(['historical', 'nature', 'modern_attractions'], ids):
            response = self.client.post(reverse('gen_routes'), {
                'pois': ids, 'preferences': {'sightseeing': preference, 'transport': 'walking'},
            }, format='json')
            self.assertEqual(response.status_code, status.HTTP_201_CREATED)
            orders = [
                Route.objects.get(pk=route_id).itinerary['poi_ids']
                for route_id in response.data['routeIds']
            ]
            self.assertEqual(len({tuple(order) for order in orders}), 3)
            self.assertTrue(all(sorted(order) == sorted(ids) for order in orders))
            self.assertEqual(orders[0][0], first_poi)

    @patch('WanderWayBackend.views.route.planning.requests.post')
    def test_two_pois_return_both_distinct_orders(self, google_post):
        second = POI.objects.create(name='Second', latitude=1, longitude=2)
        ids = [self.poi.id, second.id]
        google_post.return_value.json.return_value = [
            {'destinationIndex': 1, 'condition': 'ROUTE_EXISTS', 'duration': '10s',
             'distanceMeters': 100},
            {'originIndex': 1, 'condition': 'ROUTE_EXISTS', 'duration': '30s',
             'distanceMeters': 300},
        ]
        response = self.client.post(reverse('gen_routes'), {
            'pois': ids, 'preferences': {'scenic': True},
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        orders = [
            Route.objects.get(pk=route_id).itinerary['poi_ids']
            for route_id in response.data['routeIds']
        ]
        self.assertEqual(orders, [ids, ids[::-1]])

    @patch('WanderWayBackend.views.route.lib.requests.get')
    @patch('WanderWayBackend.views.route.lib._route_img_url', return_value='https://example.com/map')
    def test_forum_walking_route_can_display_warning_below_preview(self, build_url, google_get):
        park = POI.objects.create(name='Park', latitude=1, longitude=2)
        route = Route.objects.create(itinerary={'poi_ids': [park.id, self.poi.id], 'mode': 'WALK'})
        post = ForumPost.objects.create(
            author=self.user, route=route, title='Park walk', body='A tour of the park.',
        )
        photo = BytesIO()
        Image.new('RGB', (640, 360), 'blue').save(photo, format='JPEG')
        upstream = google_get.return_value.__enter__.return_value
        upstream.headers = {'Content-Type': 'image/jpeg'}
        upstream.content = photo.getvalue()

        forum_post = self.client.get(reverse('get_post', args=[post.id]))
        self.assertEqual(forum_post.status_code, 200)
        self.assertEqual(forum_post.data['route_poi_ids'], [park.id, self.poi.id])
        self.assertIn('walking and cycling routes are in beta', forum_post.data['route_travel_notice'])

        url = reverse('get_route_img', args=[route.id])
        preview = self.client.get(url, {'notice': 'separate'})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(b''.join(preview.streaming_content), photo.getvalue())
        default_preview = self.client.get(url)
        with Image.open(BytesIO(b''.join(default_preview.streaming_content))) as captioned:
            self.assertGreater(captioned.height, 360)

    @patch('WanderWayBackend.views.route.planning.requests.post')
    def test_validation_and_google_failure_do_not_create_routes(self, google_post):
        url = reverse('gen_routes')
        route_count = Route.objects.count()
        unknown = self.client.post(
            url, {'pois': [self.poi.id + 1], 'preferences': 'preferences'}, format='json',
        )
        self.assertEqual(unknown.status_code, status.HTTP_400_BAD_REQUEST)
        google_post.assert_not_called()

        second = POI.objects.create(name='Second', latitude=1, longitude=2)
        data = {'pois': [self.poi.id, second.id], 'preferences': 'preferences'}
        google_post.return_value = Mock(**{'json.return_value': [
            {'destinationIndex': 1, 'condition': 'ROUTE_NOT_FOUND'},
            {'originIndex': 1, 'condition': 'ROUTE_NOT_FOUND'},
        ]})
        unavailable = self.client.post(url, data, format='json')
        self.assertEqual(unavailable.status_code, status.HTTP_400_BAD_REQUEST)

        google_post.side_effect = requests.Timeout
        failure = self.client.post(url, data, format='json')
        self.assertEqual(failure.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(Route.objects.count(), route_count)

    def test_get_route(self):
        url = reverse('get_route', args=[self.route.id])
        self.client.force_authenticate(user=self.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @patch('WanderWayBackend.views.route.views.get_route_img')
    def test_get_route_img(self, route_image):
        route_image.return_value = (BytesIO(b'jpeg preview'), 'route.jpg', 'Ok')
        url = reverse('get_route_img', args=[self.route.id])
        response = self.client.get(url, {'imgtype': 'roadmap'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
