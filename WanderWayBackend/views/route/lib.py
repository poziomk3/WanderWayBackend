import json
import os
from hashlib import sha256
from io import BytesIO
from textwrap import fill
from urllib.parse import quote
from xml.etree.ElementTree import Element

import gpxpy
import requests
from decouple import config
from django.conf import settings
from django.core.cache import caches
from gpxpy.gpx import GPX, GPXRoute, GPXRoutePoint, GPXWaypoint
from PIL import Image, ImageDraw, ImageFont, ImageOps
from polyline import polyline

from WanderWayBackend.models.poi_model import POI
from WanderWayBackend.models.route_model import Route
from WanderWayBackend.settings import BASE_DIR
from WanderWayBackend.views.route.places import (
    PlacesUnavailable,
    coordinates_for,
    get_place_photo,
    populate_route_coordinates,
)
from WanderWayBackend.views.route.planning import RoutingUnavailable, ordered_pois, route_geometry


ACTIVE_TRAVEL_MODES = {'WALK', 'BICYCLE'}
ACTIVE_TRAVEL_NOTICE = (
    "Google's walking and cycling routes are in beta.\n"
    "They may omit sidewalks, pedestrian paths, or bike paths."
)
STATIC_MAP_AERIAL_TYPES = {'hybrid', 'satellite'}
STATIC_MAP_AERIAL_RESTRICTION = 'satellite and hybrid map types are not available'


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


def get_route_travel_notice(route: Route):
    itinerary = route.itinerary
    if itinerary and len(itinerary['poi_ids']) > 1 and itinerary['mode'] in ACTIVE_TRAVEL_MODES:
        return ACTIVE_TRAVEL_NOTICE
    return None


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
        if notice := get_route_travel_notice(route):
            gpx.description = notice.replace('\n', ' ')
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


def get_poi_img(poi_id: int, *, separate_attribution: bool = False):
    poi, op_status = get_poi_obj(poi_id)
    if not poi:
        return None, None, op_status, {}
    filename = f"{poi.id}.jpg"
    if poi.google_place_id is not None:
        image, headers = _get_google_poi_image(poi, separate_attribution=separate_attribution)
        return image, filename, "Ok", headers

    img_path = os.path.join(BASE_DIR, 'images', 'poi', filename)

    if not os.path.exists(img_path):
        if not _generate_poi_img(poi):
            return None, None, "Failed to generate image", {}

    try:
        img_file = open(img_path, 'rb')
        return img_file, filename, "Ok", {}
    except FileNotFoundError:
        return None, None, "Image file not found on server", {}


def get_route_img(route_id: int, img_type: str, *, embed_notice: bool = True):
    route, op_status = get_route_obj(route_id)
    if not route: return None, None, op_status
    filename = f"{route.id}_{img_type}.jpg"
    if route.itinerary is not None:
        image = _get_generated_route_preview(route, img_type)
        if image is None:
            return None, None, "Failed to generate image"
        if embed_notice and get_route_travel_notice(route):
            try:
                with image:
                    captioned_image = _add_route_notice(image)
            except OSError as exc:
                raise RoutingUnavailable("Google Maps preview is unavailable") from exc
            return captioned_image, filename, "Ok"
        return image, filename, "Ok"

    img_path = os.path.join(BASE_DIR, 'images', 'route', filename)

    if not os.path.exists(img_path):
        if not _generate_route_img(route, img_type):
            return None, None, "Failed to generate image"

    try:
        img_file = open(img_path, 'rb')
        return img_file, filename, "Ok"
    except FileNotFoundError:
        return None, None, "Image file not found on server"


def _get_generated_route_preview(route: Route, img_type: str):
    preview_cache = (
        caches['dev_route_previews'] if settings.DEBUG and settings.DEV_CACHE_ROUTE_PREVIEWS else None
    )
    map_types = (img_type,)
    if img_type in STATIC_MAP_AERIAL_TYPES:
        api_key = config('GOOGLE_MAPS_API_KEY', default='')
        restriction_key = f'static-maps:aerial-unavailable:{sha256(api_key.encode()).hexdigest()}'
        if caches['default'].get(restriction_key):
            map_types = ('roadmap',)
        else:
            map_types = (img_type, 'roadmap')

    url = None
    for map_type in map_types:
        if preview_cache is not None:
            recipe = json.dumps(route.itinerary, sort_keys=True)
            key = sha256(f'preview-v2:{route.id}:{map_type}:{recipe}'.encode()).hexdigest()
            cached = preview_cache.get(key)
            if cached is not None:
                return BytesIO(cached)

        if url is None:
            url = _route_img_url(route, map_type)
            if url is None:
                return None
        else:
            # The renderer appends maptype last. Reuse the existing route geometry.
            url = f'{url.rsplit("&maptype=", 1)[0]}&maptype={map_type}'

        try:
            with requests.get(url, timeout=(3, 8)) as response:
                if (map_type in STATIC_MAP_AERIAL_TYPES and response.status_code == 403
                        and STATIC_MAP_AERIAL_RESTRICTION in response.text.lower()):
                    caches['default'].set(restriction_key, True, timeout=3600)
                    continue
                response.raise_for_status()
                content_type = response.headers.get('Content-Type', '')
                if content_type and not content_type.startswith('image/'):
                    raise RoutingUnavailable("Google Maps returned an invalid preview")
                image = BytesIO(response.content)
        except (OSError, requests.RequestException) as exc:
            raise RoutingUnavailable("Google Maps preview is unavailable") from exc

        if preview_cache is not None:
            preview_cache.set(key, image.getvalue())
        return image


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


def _get_google_poi_image(poi: POI, *, separate_attribution: bool):
    cache = caches['dev_poi_images'] if settings.DEBUG and settings.DEV_CACHE_POI_IMAGES else None
    if cache is not None:
        key = sha256(f'{poi.google_place_id}:{separate_attribution}'.encode()).hexdigest()
        cached = cache.get(key)
        if cached is not None:
            content, headers = cached
            return BytesIO(content), headers

    photo = get_place_photo(poi.google_place_id)
    headers = {}
    if photo is None:
        image = _place_map_preview(poi)
        headers['X-POI-Image-Type'] = 'map'
    else:
        content, authors = photo
        if separate_attribution:
            image = _render_place_photo(content, authors=None)
            headers['X-POI-Photo-Attribution'] = json.dumps(authors, ensure_ascii=True)
        else:
            image = _render_place_photo(content, [author['provider'] for author in authors])

    if cache is not None:
        cache.set(key, (image.getvalue(), headers))
    return image, headers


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


def _render_place_photo(content, authors):
    try:
        with Image.open(BytesIO(content)) as source:
            photo = ImageOps.exif_transpose(source).convert('RGB')
            result = photo
            if authors is not None:
                caption = 'Google Maps'
                if authors:
                    caption += '\n' + fill('Photo by ' + ', '.join(authors), width=40)
                canvas_width = max(400, photo.width)
                font = ImageFont.load_default(size=canvas_width // 28)
                padding = 10
                caption_height = (font.size + 5) * len(caption.splitlines())
                result = Image.new('RGB', (canvas_width, photo.height + caption_height + 2 * padding), 'white')
                result.paste(photo, ((canvas_width - photo.width) // 2, 0))
                ImageDraw.Draw(result).multiline_text(
                    (padding, photo.height + padding), caption, font=font, fill='black',
                )
            stream = BytesIO()
            result.save(stream, format='JPEG', quality=90)
            stream.seek(0)
            return stream
    except (OSError, Image.DecompressionBombError) as exc:
        raise PlacesUnavailable('Google Places returned an invalid photo') from exc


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
