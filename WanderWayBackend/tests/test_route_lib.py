import os
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, call, patch

from django.conf import settings
from django.test import TestCase
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.settings import BASE_DIR
from WanderWayBackend.views.route.lib import (
    get_route_obj, get_route_file, get_poi_img, get_route_img, _encode_polyline,
    _encode_markers, _generate_google_maps_url, _generate_route_img, _parse_gpx
)


@patch.dict(os.environ, {'GOOGLE_MAPS_API_KEY': 'test-key'})
class RouteLibTests(TestCase):

    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        (directory / 'gpx').mkdir()
        copyfile(BASE_DIR / 'gpx' / 'test.gpx', directory / 'gpx' / 'test.gpx')
        self.enterContext(patch('WanderWayBackend.views.route.lib.BASE_DIR', directory))
        # Set up test data
        self.route = Route.objects.create(filePath='test.gpx')
        self.poi = POI.objects.create(name='Test POI', description="POI created in order to conduct unit tests.", latitude=40.757937, longitude=-73.985563)

    def test_get_route_obj(self):
        route, status = get_route_obj(self.route.id)
        self.assertIsNotNone(route)
        self.assertEqual(status, "Ok")

    def test_get_route_file(self):
        route_file, file_name, status = get_route_file(self.route)
        self.assertIsNotNone(route_file)
        self.addCleanup(route_file.close)
        self.assertEqual(file_name, 'test.gpx')
        self.assertEqual(status, "Ok")

    @patch('WanderWayBackend.views.route.lib.requests.get')
    def test_get_poi_img(self, google_get):
        search = Mock(status_code=200)
        search.json.return_value = {'results': [{}, {'photos': [{'photo_reference': 'photo'}]}]}
        photo = Mock(status_code=200)
        photo.iter_content.return_value = [b'jpeg']
        google_get.side_effect = [search, photo]
        img_file, filename, status, _ = get_poi_img(self.poi.id)
        self.assertIsNotNone(img_file)
        self.addCleanup(img_file.close)
        self.assertEqual(filename, f'{self.poi.id}.jpg')
        self.assertEqual(status, "Ok")

    @patch('WanderWayBackend.views.route.lib.requests.get')
    def test_get_route_img(self, google_get):
        google_get.return_value = Mock(status_code=200)
        google_get.return_value.iter_content.return_value = [b'jpeg']
        img_file, filename, status = get_route_img(self.route.id, 'roadmap')
        self.assertIsNotNone(img_file)
        self.addCleanup(img_file.close)
        self.assertEqual(filename, f'{self.route.id}_roadmap.jpg')
        self.assertEqual(status, "Ok")

    @patch('WanderWayBackend.views.route.lib.requests.get')
    @patch('WanderWayBackend.views.route.lib._route_img_url', return_value='https://example.com/preview')
    def test_generated_preview_cache_reuses_only_matching_route_and_map_type(self, build_url, google_get):
        route = Route.objects.create(itinerary={'poi_ids': [self.poi.id], 'mode': 'DRIVE'})
        directory = Path(self.enterContext(TemporaryDirectory()))
        cache_settings = {
            **settings.CACHES,
            'dev_route_previews': {**settings.CACHES['dev_route_previews'], 'LOCATION': directory},
        }
        response = google_get.return_value.__enter__.return_value

        def load_preview(map_type):
            image, filename, status = get_route_img(route.id, map_type)
            self.assertEqual(filename, f'{route.id}_{map_type}.jpg')
            self.assertEqual(status, 'Ok')
            with image:
                return image.read()

        with self.settings(CACHES=cache_settings, DEBUG=True, DEV_CACHE_ROUTE_PREVIEWS=True):
            response.content = b'roadmap preview'
            self.assertEqual(load_preview('roadmap'), b'roadmap preview')
            response.content = b'satellite preview'
            self.assertEqual(load_preview('satellite'), b'satellite preview')
            self.assertEqual(load_preview('roadmap'), b'roadmap preview')
            self.assertEqual(google_get.call_count, 2)
            self.assertEqual(build_url.call_count, 2)
            self.assertEqual(len(list(directory.glob('*.djcache'))), 2)

            route.itinerary['mode'] = 'WALK'
            route.save(update_fields=['itinerary'])
            response.content = b'updated preview'
            self.assertEqual(load_preview('roadmap'), b'updated preview')

            with self.settings(DEBUG=False):
                response.content = b'uncached preview'
                self.assertEqual(load_preview('satellite'), b'uncached preview')

        self.assertEqual(google_get.call_count, 4)

    @patch('WanderWayBackend.views.route.lib.requests.get')
    @patch('WanderWayBackend.views.route.lib._route_img_url')
    def test_regional_aerial_restriction_falls_back_without_rebuilding_geometry(self, build_url, google_get):
        route = Route.objects.create(itinerary={'poi_ids': [self.poi.id], 'mode': 'DRIVE'})
        base_url = 'https://example.com/preview?path=route'
        build_url.side_effect = lambda route, map_type: f'{base_url}&maptype={map_type}'
        denied, roadmap = MagicMock(), MagicMock()
        denied_response = denied.__enter__.return_value
        denied_response.status_code = 403
        denied_response.text = (
            'Your request cannot be served because satellite and hybrid map types '
            'are not available for your account and region.'
        )
        roadmap.__enter__.return_value.content = b'roadmap preview'
        google_get.side_effect = [denied, roadmap, roadmap]
        cache_settings = {
            **settings.CACHES,
            'default': {**settings.CACHES['default'], 'LOCATION': 'route-preview-restriction-test'},
        }

        with self.settings(CACHES=cache_settings, DEBUG=False):
            for map_type in ('hybrid', 'satellite'):
                image, filename, status = get_route_img(route.id, map_type)
                self.assertEqual(status, 'Ok')
                self.assertEqual(filename, f'{route.id}_{map_type}.jpg')
                with image:
                    self.assertEqual(image.read(), b'roadmap preview')

        self.assertEqual(build_url.call_args_list, [call(route, 'hybrid'), call(route, 'roadmap')])
        self.assertEqual(
            [request.args[0] for request in google_get.call_args_list],
            [f'{base_url}&maptype={map_type}' for map_type in ('hybrid', 'roadmap', 'roadmap')],
        )

    def test_encode_polyline(self):
        points = [(1.0, 2.0), (3.0, 4.0)]
        encoded = _encode_polyline(points)
        self.assertIsInstance(encoded, str)

    def test_encode_markers(self):
        pois = [(1.0, 2.0, 'label1'), (3.0, 4.0, 'label2')]
        encoded = _encode_markers(pois)
        self.assertIsInstance(encoded, str)

    def test_generate_google_maps_url(self):
        url = _generate_google_maps_url('encoded_polyline', 'encoded_markers', 'roadmap')
        self.assertIn('https://maps.googleapis.com/maps/api/staticmap', url)

    @patch('WanderWayBackend.views.route.lib._save_img', return_value=True)
    def test_generate_route_img(self, save_img):
        result = _generate_route_img(self.route, 'roadmap')
        self.assertTrue(result)
        self.assertIn('path=', save_img.call_args.args[0])

    def test_parse_gpx(self):
        with open(os.path.join(BASE_DIR, 'gpx', 'test.gpx'), 'rb') as file:
            points, pois = _parse_gpx(file)
            self.assertIsInstance(points, list)
            self.assertIsInstance(pois, list)
