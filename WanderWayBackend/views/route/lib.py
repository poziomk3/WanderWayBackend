import os
from io import BytesIO
from urllib.parse import quote
from xml.etree.ElementTree import Element

import gpxpy
import requests
from decouple import config
from gpxpy.gpx import GPX, GPXRoute, GPXRoutePoint, GPXWaypoint
from PIL import Image, ImageDraw, ImageFont
from polyline import polyline

from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.settings import BASE_DIR
from WanderWayBackend.views.route.places import PlacesUnavailable, coordinates_for, populate_route_coordinates
from WanderWayBackend.views.route.planning import RoutingUnavailable, ordered_pois, route_geometry


ACTIVE_TRAVEL_MODES = {'WALK', 'BICYCLE'}
ACTIVE_TRAVEL_NOTICE = (
    "Google's walking and cycling routes are in beta.\n"
    "They may omit sidewalks, pedestrian paths, or bike paths."
)


def get_route_obj(route_id: int):
    try:
        return Route.objects.get(id=route_id), "Ok"
    except Route.DoesNotExist:
        return None, "Route not found"


def get_poi_obj(poi_id: int):
    try:
        return POI.objects.get(id=poi_id), "Ok"
    except POI.DoesNotExist:
        return None, "POI not found"


def get_route_file(route: Route):
    if route.itinerary is not None:
        pois = ordered_pois(route.itinerary['poi_ids'])
        if len(pois) != len(route.itinerary['poi_ids']):
            return None, None, "A POI on this route no longer exists"

        populate_route_coordinates(pois)
        mode = route.itinerary['mode']
        points = route_geometry(pois, mode)
        gpx = GPX()
        gpx.creator = 'WanderWay'
        gpx.name = str(route.id)
        if len(pois) > 1 and mode in ACTIVE_TRAVEL_MODES:
            gpx.description = ACTIVE_TRAVEL_NOTICE.replace('\n', ' ')
        gpx.nsmap['wanderway'] = 'urn:wanderway:gpx'
        # The Android Maps handoff expects both an origin and a destination.
        waypoints = pois if len(pois) > 1 else pois * 2
        for poi in waypoints:
            waypoint = GPXWaypoint(
                poi.latitude, poi.longitude, name=poi.name, description=poi.description,
            )
            poi_id = Element('{urn:wanderway:gpx}poiId')
            poi_id.text = str(poi.id)
            waypoint.extensions.append(poi_id)
            gpx.waypoints.append(waypoint)
        gpx_route = GPXRoute()
        gpx_route.points = [GPXRoutePoint(lat, lng) for lat, lng in points]
        gpx.routes.append(gpx_route)
        return BytesIO(gpx.to_xml().encode('utf-8')), f'{route.id}.gpx', "Ok"

    file_name = route.filePath
    file_path = os.path.join(BASE_DIR, 'gpx', file_name)
    try:
        route_file = open(file_path, 'rb')
        return route_file, file_name, "Ok"
    except FileNotFoundError:
        return None, None, "Route file not found on server"


def get_poi_img(poi_id: int):
    poi, op_status = get_poi_obj(poi_id)
    if not poi: return None, None, op_status
    filename = f"{poi.id}.jpg"
    if poi.google_place_id is not None:
        return _place_map_preview(poi), filename, "Ok"

    img_path = os.path.join(BASE_DIR, 'images', 'poi', filename)

    if not os.path.exists(img_path):
        if not _generate_poi_img(poi):
            return None, None, "Failed to generate image"

    try:
        img_file = open(img_path, 'rb')
        return img_file, filename, "Ok"
    except FileNotFoundError:
        return None, None, "Image file not found on server"


def get_route_img(route_id: int, img_type: str):
    route, op_status = get_route_obj(route_id)
    if not route: return None, None, op_status
    filename = f"{route.id}_{img_type}.jpg"
    if route.itinerary is not None:
        url = _route_img_url(route, img_type)
        if url is None:
            return None, None, "Failed to generate image"
        try:
            with requests.get(url, timeout=(3, 8)) as response:
                response.raise_for_status()
                image = BytesIO(response.content)
                if len(route.itinerary['poi_ids']) > 1 and route.itinerary['mode'] in ACTIVE_TRAVEL_MODES:
                    image = _add_route_notice(image)
                return image, filename, "Ok"
        except (OSError, requests.RequestException) as exc:
            raise RoutingUnavailable("Google Maps preview is unavailable") from exc

    img_path = os.path.join(BASE_DIR, 'images', 'route', filename)

    if not os.path.exists(img_path):
        if not _generate_route_img(route, img_type):
            return None, None, "Failed to generate image"

    try:
        img_file = open(img_path, 'rb')
        return img_file, filename, "Ok"
    except FileNotFoundError:
        return None, None, "Image file not found on server"


def _encode_polyline(points: list) -> str:
    return polyline.encode(points)


def _encode_markers(pois: list) -> str:
    marker_strs = [
        f"&markers=label%3A{chr(ord('A') + index)}%7C{lat},{lng}"
        for index, (lat, lng, _) in enumerate(pois)
    ]
    return "".join(marker_strs)


def _generate_google_maps_url(encoded_polyline: str, encoded_markers: str, img_type: str) -> str:
    key = config('GOOGLE_MAPS_API_KEY', default='')
    path = f'&path=color%3Ared%7Cweight%3A5%7Cenc%3A{quote(encoded_polyline, safe="")}' if encoded_polyline else ''
    return (
        'https://maps.googleapis.com/maps/api/staticmap?size=640x360&scale=2&format=jpg'
        f'{encoded_markers}&style=feature%3Apoi%7Cvisibility%3Aoff{path}'
        f'&key={quote(key, safe="")}&maptype={img_type}'
    )


def _generate_poi_img(poi: POI) -> bool:
    search_url = f"https://maps.googleapis.com/maps/api/place/nearbysearch/json?location={poi.latitude},{poi.longitude}&radius=200&key={config('GOOGLE_MAPS_API_KEY')}"
    response = requests.get(search_url)
    if response.status_code != 200:
        return False

    data = response.json()
    if not data['results']:
        return False

    photo_ref = None

    for place in data['results'][1:]:
        if 'photos' in place.keys():
            photo_ref = place['photos'][0]['photo_reference']
            break

    if not photo_ref:
        return False

    img_url = f"https://maps.googleapis.com/maps/api/place/photo?maxwidth=400&photoreference={photo_ref}&key={config('GOOGLE_MAPS_API_KEY')}"

    return _save_img(img_url, os.path.join(BASE_DIR, 'images', 'poi', f'{poi.id}.jpg'))


def _place_map_preview(poi: POI):
    latitude, longitude = coordinates_for(poi)
    key = config('GOOGLE_MAPS_API_KEY', default='')
    if not key:
        raise PlacesUnavailable('Google Maps is not configured')
    try:
        with requests.get(
            'https://maps.googleapis.com/maps/api/staticmap',
            params={
                'size': '400x220', 'scale': 2, 'format': 'jpg', 'zoom': 16,
                'markers': f'{latitude},{longitude}', 'key': key,
            },
            timeout=(3, 7),
        ) as response:
            response.raise_for_status()
            return BytesIO(response.content)
    except requests.RequestException as exc:
        raise PlacesUnavailable('Google Maps preview is unavailable') from exc


def _generate_route_img(route: Route, img_type: str) -> bool:
    url = _route_img_url(route, img_type)
    if url is None:
        return False
    return _save_img(url, os.path.join(BASE_DIR, 'images', 'route', f'{route.id}_{img_type}.jpg'))


def _route_img_url(route: Route, img_type: str):
    route_file, _, _ = get_route_file(route)
    if route_file is None:
        return None
    with route_file:
        points, pois = _parse_gpx(route_file)
    markers = _encode_markers(pois)
    while True:
        encoded = _encode_polyline(points) if len(points) > 1 else ''
        url = _generate_google_maps_url(encoded, markers, img_type)
        if len(url) <= 16384:
            return url
        if len(points) <= 2:
            return None
        points = points[:-1:2] + [points[-1]]


def _add_route_notice(image: BytesIO) -> BytesIO:
    with Image.open(image) as original:
        width, height = original.size
        padding = width // 64
        font = ImageFont.load_default(size=width // 43)
        footer = 3 * font.size + 2 * padding
        preview = Image.new('RGB', (width, height + footer), 'white')
        preview.paste(original, (0, 0))
    ImageDraw.Draw(preview).multiline_text(
        (padding, height + padding), ACTIVE_TRAVEL_NOTICE, font=font, fill='black',
    )
    result = BytesIO()
    preview.save(result, format='JPEG', quality=90)
    result.seek(0)
    return result


def _save_img(url: str, save_path: str) -> bool:
    response = requests.get(url, stream=True)
    if response.status_code != 200:
        return False
    print("Image fetched... saving image to", save_path)

    os.makedirs(os.path.dirname(save_path), exist_ok=True)

    with open(save_path, 'wb') as file:
        for chunk in response.iter_content(chunk_size=8192):
            file.write(chunk)
    return True


def _parse_gpx(file):
    gpx = gpxpy.parse(file)
    points = [(point.latitude, point.longitude)
              for route in gpx.routes
              for point in route.points]
    pois = [(waypoint.latitude, waypoint.longitude, waypoint.name)
            for waypoint in gpx.waypoints]
    return points, pois
