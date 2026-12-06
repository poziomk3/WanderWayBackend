from unittest.mock import patch

from django.test import SimpleTestCase
from polyline import polyline

from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.views.route.planning import rank_itineraries, route_geometry


class RoutePlanningTests(SimpleTestCase):
    @patch('WanderWayBackend.views.route.planning.BEAM_WIDTH', 1)
    @patch('WanderWayBackend.views.route.planning._route_matrix')
    def test_recovers_viable_orders_if_search_discards_them(self, route_matrix):
        pois = [POI(id=index) for index in range(1, 5)]
        route_matrix.return_value = {
            (start, end): (1, 100) if end != 3 or start == 2 else None
            for start in range(4) for end in range(4) if start != end
        }

        orders = rank_itineraries(pois, 'WALK', {'scenic': True})

        self.assertEqual(len({tuple(order) for order in orders}), 3)
        for order in orders:
            self.assertEqual(sorted(order), [1, 2, 3, 4])
            self.assertTrue(all(
                route_matrix.return_value[start - 1, end - 1] is not None
                for start, end in zip(order, order[1:])
            ))

    @patch('WanderWayBackend.views.route.planning._request_routes')
    def test_transit_uses_small_matrix_blocks_and_routes_each_leg(self, request_routes):
        pois = [POI(id=index, latitude=index, longitude=17) for index in range(1, 12)]

        def provider(method, body, fields):
            self.assertEqual(body['travelMode'], 'TRANSIT')
            if method == 'distanceMatrix/v2:computeRouteMatrix':
                self.assertLessEqual(len(body['origins']) * len(body['destinations']), 100)
                return [
                    {'originIndex': start, 'destinationIndex': end, 'condition': 'ROUTE_EXISTS',
                     'distanceMeters': 100, 'duration': '15s'}
                    for start in range(len(body['origins']))
                    for end in range(len(body['destinations']))
                ]
            self.assertNotIn('intermediates', body)
            points = [
                (body[key]['location']['latLng']['latitude'], 17)
                for key in ('origin', 'destination')
            ]
            return {'routes': [{'polyline': {'encodedPolyline': polyline.encode(points)}}]}

        request_routes.side_effect = provider
        self.assertEqual(len(rank_itineraries(pois, 'TRANSIT', {})), 3)
        self.assertEqual(request_routes.call_count, 4)
        self.assertEqual(route_geometry(pois[:3], 'TRANSIT'), [(1, 17), (2, 17), (3, 17)])
        self.assertEqual(request_routes.call_count, 6)
