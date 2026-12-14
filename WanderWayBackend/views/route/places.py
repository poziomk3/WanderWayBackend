from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from urllib.parse import quote, urlsplit

import requests
from decouple import config
from django.core.cache import cache

from WanderWayBackend.models.poi_model import POI


BASE_URL = 'https://places.googleapis.com/v1'
DISPLAY_FIELDS = 'id,displayName,formattedAddress,location,attributions'
MAX_RESULTS = 8
COORDINATE_TTL = 24 * 60 * 60
SEARCH_TTL = 10 * 60
EMPTY_TTL = 5 * 60


class PlacesUnavailable(Exception):
    pass


def _request_places(path, fields, body=None):
    api_key = config('GOOGLE_MAPS_API_KEY', default='')
    if not api_key:
        raise PlacesUnavailable('Google Maps is not configured')
    try:
        response = requests.request(
            'GET' if body is None else 'POST', f'{BASE_URL}/{path}',
            json=body,
            headers={'X-Goog-Api-Key': api_key, 'X-Goog-FieldMask': fields},
            timeout=(3, 7),
        )
        if response.status_code == 404 and body is None:
            return None
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            return data
    except (requests.RequestException, ValueError) as exc:
        raise PlacesUnavailable('Google Places is unavailable') from exc
    raise PlacesUnavailable('Google Places returned an invalid response')


def _place_details(place_id, fields):
    return _request_places(f'places/{quote(place_id, safe="")}', fields)


def _coordinate_key(place_id):
    digest = sha256(place_id.encode()).hexdigest()
    return f'places:coordinates:{digest}'


def _save_coordinates(place_id, data):
    location = data.get('location')
    if not isinstance(location, dict):
        raise PlacesUnavailable('Google Places returned no usable coordinates')
    latitude = location.get('latitude', 0)
    longitude = location.get('longitude', 0)
    if not (isinstance(latitude, (float, int)) and isinstance(longitude, (float, int))
            and -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise PlacesUnavailable('Google Places returned no usable coordinates')
    coordinates = (latitude, longitude)
    cache.set(_coordinate_key(place_id), coordinates, COORDINATE_TTL)
    return coordinates


def _display_poi(poi, data):
    name = data.get('displayName', {}).get('text')
    if not name or 'location' not in data:
        return None
    poi.latitude, poi.longitude = _save_coordinates(poi.google_place_id, data)
    poi.name = name
    poi.description = data.get('formattedAddress', '')
    poi.attributions = data.get('attributions', [])
    return poi


def get_place_display(poi):
    data = _place_details(poi.google_place_id, DISPLAY_FIELDS)
    return _display_poi(poi, data) if data is not None else None


def get_place_photo(place_id):
    details = _place_details(place_id, 'photos')
    photos = details.get('photos', []) if details else []
    if not photos:
        return None

    photo = photos[0]
    name = photo.get('name')
    if not isinstance(name, str):
        raise PlacesUnavailable('Google Places returned an invalid photo reference')
    prefix, _, photo_id = name.rpartition('/')
    if prefix != f'places/{place_id}/photos' or photo_id in ('', '.', '..'):
        raise PlacesUnavailable('Google Places returned an invalid photo reference')

    media_url = f'{BASE_URL}/places/{quote(place_id, safe="")}/photos/{quote(photo_id, safe="")}/media'
    try:
        with requests.get(
            media_url,
            params={'maxWidthPx': 800, 'maxHeightPx': 600, 'skipHttpRedirect': 'true'},
            headers={'X-Goog-Api-Key': config('GOOGLE_MAPS_API_KEY')},
            timeout=(3, 7),
            allow_redirects=False,
        ) as response:
            if response.status_code == 404:
                return None
            response.raise_for_status()
            photo_url = response.json()['photoUri']

        target = urlsplit(photo_url)
        if target.scheme != 'https' or not (target.hostname or '').endswith('.googleusercontent.com'):
            raise PlacesUnavailable('Google Places returned an invalid photo URL')
        # The image host uses a signed URL and receives no API key.
        with requests.get(photo_url, timeout=(3, 7), allow_redirects=False) as response:
            if response.status_code == 404:
                return None
            response.raise_for_status()
            if response.status_code != 200 or not response.headers.get('Content-Type', '').startswith('image/'):
                raise PlacesUnavailable('Google Places returned an invalid photo')
            image = response.content
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise PlacesUnavailable('Google Places photo is unavailable') from exc

    authors = [
        {'provider': author['displayName'], 'providerUri': author.get('uri')}
        for author in photo.get('authorAttributions', []) if author.get('displayName')
    ]
    return image, authors


def search_places(query):
    digest = sha256(query.casefold().encode()).hexdigest()
    search_key = f'places:search:{digest}'
    cached_ids = cache.get(search_key)
    if cached_ids == ():
        return []
    if cached_ids:
        poi = POI.objects.filter(google_place_id=cached_ids[0]).first()
        if poi is not None and (result := get_place_display(poi)) is not None:
            return [result]
        cache.delete(search_key)

    fields = ','.join(f'places.{field}' for field in DISPLAY_FIELDS.split(','))
    data = _request_places(
        'places:searchText', f'{fields},nextPageToken',
        {'textQuery': query, 'pageSize': MAX_RESULTS},
    )
    places = {
        place['id']: place for place in data.get('places', [])
        if place.get('id') and place.get('displayName', {}).get('text') and 'location' in place
    }
    if not places:
        if not data.get('places'):
            cache.set(search_key, (), EMPTY_TTL)
        return []

    existing = POI.objects.in_bulk(places, field_name='google_place_id')
    missing = places.keys() - existing.keys()
    if missing:
        POI.objects.bulk_create(
            [POI(google_place_id=place_id) for place_id in missing], ignore_conflicts=True,
        )
        existing.update(POI.objects.in_bulk(missing, field_name='google_place_id'))
    results = [_display_poi(existing[place_id], place) for place_id, place in places.items()]
    if len(results) == 1 and len(data.get('places', [])) == 1 and not data.get('nextPageToken'):
        cache.set(search_key, (results[0].google_place_id,), SEARCH_TTL)
    return results


def coordinates_for(poi):
    if poi.google_place_id is None:
        return poi.latitude, poi.longitude
    key = _coordinate_key(poi.google_place_id)
    coordinates = cache.get(key)
    if coordinates is not None:
        return coordinates
    data = _place_details(poi.google_place_id, 'location')
    if data is None:
        raise PlacesUnavailable('A selected Google place is no longer available')
    return _save_coordinates(poi.google_place_id, data)


def populate_route_coordinates(pois):
    google_pois = [poi for poi in pois if poi.google_place_id is not None]
    if not google_pois:
        return
    if len(google_pois) == 1:
        poi = google_pois[0]
        poi.latitude, poi.longitude = coordinates_for(poi)
        return
    with ThreadPoolExecutor(max_workers=min(len(google_pois), 8)) as executor:
        for poi, coordinates in zip(google_pois, executor.map(coordinates_for, google_pois)):
            poi.latitude, poi.longitude = coordinates
