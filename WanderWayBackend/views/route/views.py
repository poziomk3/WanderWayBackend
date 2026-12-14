from django.db import transaction
from django.http import FileResponse
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.serializers import POISerializer
from WanderWayBackend.views.route.lib import get_poi_img, get_route_file, get_route_img, get_route_obj
from WanderWayBackend.views.route.places import (
    PlacesUnavailable,
    get_place_display,
    populate_route_coordinates,
    search_places,
)
from WanderWayBackend.views.route.planning import (
    MAX_POIS,
    RoutingUnavailable,
    ordered_pois,
    rank_itineraries,
    travel_mode,
)


class GetAllPOIs(APIView):
    """
        get:
        Return a list of all POIs.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        responses={
            status.HTTP_200_OK: openapi.Schema(
                title="POIs",
                type=openapi.TYPE_OBJECT,
                properties={
                    "pois": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(
                            type=openapi.TYPE_OBJECT,
                            properties={
                                "id": openapi.Schema(type=openapi.TYPE_INTEGER),
                                "name": openapi.Schema(type=openapi.TYPE_STRING),
                                "description": openapi.Schema(type=openapi.TYPE_STRING),
                                "latitude": openapi.Schema(type=openapi.TYPE_NUMBER),
                                "longitude": openapi.Schema(type=openapi.TYPE_NUMBER),
                            },
                        ),
                    ),
                },
            )
        },
    )
    def get(self, request):
        pois = POI.objects.filter(google_place_id__isnull=True)
        serializer = POISerializer(pois, many=True)
        return Response({'pois': serializer.data})


class SearchPOIs(APIView):
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(manual_parameters=[
        openapi.Parameter(
            'q', openapi.IN_QUERY, type=openapi.TYPE_STRING, required=True,
            description='Complete place search text',
        ),
    ])
    def get(self, request):
        query = ' '.join(request.query_params.get('q', '').split())
        if not 2 <= len(query) <= 200:
            return Response({'error': 'Search text must be 2 to 200 characters'}, status=400)

        try:
            pois = search_places(query)
        except PlacesUnavailable as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)

        return Response(
            {'pois': POISerializer(pois, many=True).data},
            headers={'Cache-Control': 'no-store'},
        )


class GetPOI(APIView):
    """
        get:
        Return a POI by its ID.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        responses={
            status.HTTP_200_OK: openapi.Schema(
                title="POI",
                type=openapi.TYPE_OBJECT,
                properties={
                    "id": openapi.Schema(type=openapi.TYPE_INTEGER),
                    "name": openapi.Schema(type=openapi.TYPE_STRING),
                    "description": openapi.Schema(type=openapi.TYPE_STRING),
                    "latitude": openapi.Schema(type=openapi.TYPE_NUMBER),
                    "longitude": openapi.Schema(type=openapi.TYPE_NUMBER),
                },
            ),
            status.HTTP_404_NOT_FOUND: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="POI not found"),
                },
            ),
        },
    )
    def get(self, request, poi_id):
        try:
            poi = POI.objects.get(id=poi_id)
        except POI.DoesNotExist:
            return Response({'error': 'POI not found'}, status=404)

        if poi.google_place_id is None:
            return Response(POISerializer(poi).data)

        try:
            result = get_place_display(poi)
        except PlacesUnavailable as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if result is None:
            return Response({'error': 'POI not found'}, status=404)
        return Response(POISerializer(result).data, headers={'Cache-Control': 'no-store'})


class GetPOIImg(APIView):
    """
        get:
        Return a POI image by the POI's ID.
    """
    permission_classes = [AllowAny]

    @swagger_auto_schema(
        responses={
            status.HTTP_200_OK: openapi.Response(
                description="Image file",
                content={'image/jpeg': {}},
                schema=openapi.Schema(type=openapi.TYPE_FILE),
            ),
            status.HTTP_404_NOT_FOUND: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="POI not found"),
                },
            ),
        },
    )
    def get(self, request, poi_id):
        try:
            img_file, filename, op_status, headers = get_poi_img(
                poi_id, separate_attribution=request.query_params.get('attribution') == 'separate',
            )
        except PlacesUnavailable as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if not img_file:
            return Response({'error': op_status}, status=404)

        return FileResponse(
            img_file,
            as_attachment=False,
            filename=filename,
            content_type='image/jpeg',
            headers={'Cache-Control': 'no-store', **headers},
        )


class GenRoutes(APIView):
    """
        post:
        Generate routes based on provided POIs and preferences.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        request_body=openapi.Schema(
            type=openapi.TYPE_OBJECT,
            properties={
                'pois': openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Schema(type=openapi.TYPE_INTEGER),
                ),
                'preferences': openapi.Schema(
                    type=openapi.TYPE_OBJECT,
                    description='Preference labels. Older clients can send the string "preferences".',
                    properties={},
                ),
            },
        ),
        responses={
            status.HTTP_201_CREATED: openapi.Schema(
                title="Route IDs",
                type=openapi.TYPE_OBJECT,
                properties={
                    "routeIds": openapi.Schema(
                        type=openapi.TYPE_ARRAY,
                        items=openapi.Schema(type=openapi.TYPE_INTEGER),
                    ),
                },
            ),
            status.HTTP_400_BAD_REQUEST: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="No POIs provided"),
                },
            ),
        },
    )
    def post(self, request):
        if not hasattr(request.data, 'get'):
            return Response({'error': 'Expected a JSON object'}, status=400)
        poi_ids = request.data.get('pois')
        if not poi_ids:
            return Response({'error': 'No POIs provided'}, status=400)
        if not isinstance(poi_ids, list) or any(
            type(poi_id) is not int or not 0 < poi_id <= 2_147_483_647 for poi_id in poi_ids
        ):
            return Response({'error': 'POIs must be a list of positive integer IDs'}, status=400)

        prefs = request.data.get('preferences')
        if not prefs:
            return Response({'error': 'No preferences provided'}, status=400)

        poi_ids = list(dict.fromkeys(poi_ids))
        if len(poi_ids) > MAX_POIS:
            return Response({'error': f'At most {MAX_POIS} POIs are supported'}, status=400)
        pois = ordered_pois(poi_ids)
        if len(pois) != len(poi_ids):
            return Response({'error': 'One or more POIs were not found'}, status=400)

        preferences = prefs if isinstance(prefs, dict) else {}
        mode = travel_mode(preferences)
        try:
            populate_route_coordinates(pois)
            orders = rank_itineraries(pois, mode, preferences)
        except (PlacesUnavailable, RoutingUnavailable) as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if not orders:
            return Response({'error': 'No route connects all selected POIs'}, status=400)

        with transaction.atomic():
            route_ids = [
                Route.objects.create(itinerary={'poi_ids': order, 'mode': mode}).id
                for order in orders
            ]
        return Response({'routeIds': route_ids}, status=status.HTTP_201_CREATED)


class GetRoute(APIView):
    """
        get:
        Return a route by its ID.
    """
    permission_classes = [IsAuthenticated]

    @swagger_auto_schema(
        responses={
            status.HTTP_200_OK: openapi.Response(
                description="Route file",
                content={'application/gpx+xml': {}},
                schema=openapi.Schema(type=openapi.TYPE_FILE),
            ),
            status.HTTP_404_NOT_FOUND: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="Route not found"),
                },
            ),
        },
    )
    def get(self, request, route_id):
        route, op_status = get_route_obj(route_id)
        if not route:
            return Response({'error': op_status}, status=404)

        try:
            file, filename, op_status = get_route_file(route)
        except (PlacesUnavailable, RoutingUnavailable) as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if not file:
            return Response({'error': op_status}, status=404)

        response = FileResponse(
            file,
            as_attachment=False,
            filename=filename,
            content_type='application/gpx+xml'
        )
        if route.itinerary is not None:
            response['Cache-Control'] = 'no-store'
        return response


class GetRouteImg(APIView):
    """
        get:
        Return a Route image by the route's ID.
    """
    permission_classes = [AllowAny]

    @swagger_auto_schema(
        manual_parameters=[
            openapi.Parameter(
                'imgtype',
                openapi.IN_QUERY,
                type=openapi.TYPE_STRING,
                enum=['roadmap', 'satellite', 'hybrid', 'terrain'],
                default='roadmap',
                description='Type of image to return',
            ),
        ],
        responses={
            status.HTTP_200_OK: openapi.Response(
                description="Image file",
                content={'image/jpeg': {}},
                schema=openapi.Schema(type=openapi.TYPE_FILE),
            ),
            status.HTTP_400_BAD_REQUEST: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="Invalid image type"),
                },
            ),
            status.HTTP_404_NOT_FOUND: openapi.Schema(
                title="Error",
                type=openapi.TYPE_OBJECT,
                properties={
                    "error": openapi.Schema(type=openapi.TYPE_STRING, example="Failed to generate image"),
                },
            ),
        },
    )
    def get(self, request, route_id):
        img_type = request.GET.get('imgtype', 'roadmap')
        if img_type not in ['roadmap', 'satellite', 'hybrid', 'terrain']:
            return Response({'error': 'Invalid image type'}, status=400)

        try:
            route_img, filename, op_status = get_route_img(
                route_id, img_type, embed_notice=request.GET.get('notice') != 'separate',
            )
        except (PlacesUnavailable, RoutingUnavailable) as exc:
            return Response({'error': str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        if not route_img:
            return Response({'error': op_status}, status=404)

        return FileResponse(
            route_img,
            as_attachment=False,
            filename=filename,
            content_type='image/jpeg',
            headers={'Cache-Control': 'no-store'},
        )
