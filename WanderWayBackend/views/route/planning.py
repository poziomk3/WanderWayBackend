import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from heapq import nsmallest
from itertools import repeat
from typing import NamedTuple

import requests
from decouple import config
from polyline import polyline

from WanderWayBackend.models.poi_model import POI


logger = logging.getLogger(__name__)
ROUTES_URL = 'https://routes.googleapis.com'
MAX_POIS = 25  # Google allows 625 origin-destination pairs per matrix.
MAX_ROUTES = 3
BEAM_WIDTH = 64
TRANSIT_BLOCK_SIZE = 10  # Google allows at most 100 pairs per transit matrix.
TRAVEL_MODES = {
    'car': 'DRIVE',
    'bike': 'BICYCLE',
    'walking': 'WALK',
    'public_transport': 'TRANSIT',
}


class RoutingUnavailable(Exception):
    pass


def ordered_pois(poi_ids):
    pois_by_id = POI.objects.in_bulk(poi_ids)
    return [pois_by_id[poi_id] for poi_id in poi_ids if poi_id in pois_by_id]


class Candidate(NamedTuple):
    order: tuple[int, ...]
    remaining: frozenset[int]
    seconds: float = 0
    metres: int = 0
    longest_leg: float = 0
    sightseeing_cost: int = 0


def travel_mode(preferences):
    transport = preferences.get('transport')
    return TRAVEL_MODES.get(transport, 'WALK') if isinstance(transport, str) else 'WALK'


def _waypoint(poi):
    return {'location': {'latLng': {'latitude': poi.latitude, 'longitude': poi.longitude}}}


def _request_routes(method, body, fields):
    key = config('GOOGLE_MAPS_API_KEY', default='')
    if not key:
        raise RoutingUnavailable('Google Maps is not configured')

    try:
        response = requests.post(
            f'{ROUTES_URL}/{method}',
            json=body,
            headers={'X-Goog-Api-Key': key, 'X-Goog-FieldMask': fields},
            timeout=(3, 8),
        )
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        status_code = exc.response.status_code if (
            isinstance(exc, requests.HTTPError) and exc.response is not None
        ) else None
        logger.warning('Google Routes request failed for %s (HTTP status %s)', method, status_code)
        raise RoutingUnavailable('Google Maps routing is unavailable') from exc


def _route_matrix(pois, mode):
    waypoints = [{'waypoint': _waypoint(poi)} for poi in pois]
    block_size = TRANSIT_BLOCK_SIZE if mode == 'TRANSIT' else len(pois)
    blocks = [range(start, min(start + block_size, len(pois)))
              for start in range(0, len(pois), block_size)]

    if len(blocks) == 1:
        return _matrix_block(waypoints, blocks[0], blocks[0], mode)

    with ThreadPoolExecutor(max_workers=6) as executor:
        requests_in_flight = [
            executor.submit(_matrix_block, waypoints, origins, destinations, mode)
            for origins in blocks for destinations in blocks
        ]
        legs = {}
        for future in requests_in_flight:
            legs.update(future.result())
    return legs


def _matrix_block(waypoints, origins, destinations, mode):
    elements = _request_routes(
        'distanceMatrix/v2:computeRouteMatrix',
        {
            'origins': [waypoints[index] for index in origins],
            'destinations': [waypoints[index] for index in destinations],
            'travelMode': mode,
        },
        'originIndex,destinationIndex,status,condition,distanceMeters,duration',
    )

    legs = {}
    try:
        for element in elements:
            # Proto JSON may omit index zero and zero-valued distances.
            pair = (origins[element.get('originIndex', 0)],
                    destinations[element.get('destinationIndex', 0)])
            if pair[0] == pair[1]:
                continue
            condition = element['condition']
            if condition == 'ROUTE_NOT_FOUND':
                legs[pair] = None
            elif condition == 'ROUTE_EXISTS' and not element.get('status', {}).get('code'):
                seconds = float(element['duration'].removesuffix('s'))
                legs[pair] = (seconds, element.get('distanceMeters', 0))
        if any((start, end) not in legs for start in origins for end in destinations if start != end):
            raise ValueError('Incomplete route matrix')
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as exc:
        raise RoutingUnavailable('Google Maps returned an incomplete route matrix') from exc
    return legs


def rank_itineraries(pois, mode, preferences):
    if len(pois) == 1:
        return [[pois[0].id]]

    legs = _route_matrix(pois, mode)
    options = {key: value for key, value in preferences.items() if isinstance(value, str)}
    time_weight = {'half_day': 1.5, 'weekend': 0.75}.get(options.get('duration'), 1)
    distance_weight = {'easy': 0.4, 'moderate': 0.2}.get(options.get('difficulty'), 0)
    activity = options.get('activity')
    leg_weight = 0.25 if activity == 'relaxing' else 0
    sightseeing = options.get('sightseeing')
    matches = [bool(sightseeing and poi.sightseeing == sightseeing) for poi in pois]
    scenic = (preferences.get('scenic') is True or activity == 'adventurous'
              or (sightseeing == 'nature' and not any(matches)))

    def score(candidate):
        return (time_weight * candidate.seconds + distance_weight * candidate.metres
                + leg_weight * candidate.longest_leg + candidate.sightseeing_cost,
                candidate.seconds, candidate.metres, candidate.order)

    def add_stop(candidate, stop):
        seconds, metres = legs[candidate.order[-1], stop]
        position = len(candidate.order)
        earlier_stop_weight = 60 * matches[stop]
        if activity == 'educational' and pois[stop].sightseeing == POI.Sightseeing.HISTORICAL:
            earlier_stop_weight += 30
        return Candidate(
            (*candidate.order, stop), candidate.remaining - {stop},
            candidate.seconds + seconds, candidate.metres + metres,
            max(candidate.longest_leg, seconds),
            candidate.sightseeing_cost + position * earlier_stop_weight,
        )

    stops = frozenset(range(len(pois)))
    starts = [Candidate((start,), stops - {start}) for start in sorted(stops)]
    candidates = starts
    for _ in range(len(pois) - 1):
        extensions = (
            add_stop(candidate, end)
            for candidate in candidates
            for end in candidate.remaining
            if legs[candidate.order[-1], end] is not None
        )
        candidates = nsmallest(BEAM_WIDTH, extensions, key=score)
        if not candidates:
            break

    if len(pois) >= 3 and len(candidates) < MAX_ROUTES:
        # Some orders can be pruned early when Google reports missing legs.
        seen = {candidate.order for candidate in candidates}
        for order in _find_viable_orders(stops, legs):
            if order in seen:
                continue
            candidate = starts[order[0]]
            for end in order[1:]:
                candidate = add_stop(candidate, end)
            candidates.append(candidate)

    if not candidates:
        return []

    if scenic:
        # Put longer options inside the detour budget first, then fill by score.
        distance_limit = min(candidate.metres for candidate in candidates) * 1.25
        candidates.sort(key=lambda candidate: (
            candidate.metres > distance_limit,
            -candidate.metres if candidate.metres <= distance_limit else 0,
            score(candidate),
        ))
    else:
        candidates.sort(key=score)

    return [[pois[index].id for index in candidate.order] for candidate in candidates[:MAX_ROUTES]]


def _find_viable_orders(stops, legs):
    successors = {
        start: {end for end in stops if start != end and legs[start, end] is not None}
        for start in stops
    }

    @lru_cache(maxsize=32768)
    def suffixes(start, remaining):
        if not remaining:
            return ((),)

        reachable = {start}
        frontier = {start}
        while frontier:
            neighbors = set.union(*(successors[node] for node in frontier))
            frontier = (neighbors & remaining) - reachable
            reachable.update(frontier)
        if len(reachable) != len(remaining) + 1:
            return ()

        found = []
        for end in sorted(successors[start] & remaining):
            for path in suffixes(end, remaining - {end}):
                found.append((end, *path))
                if len(found) == MAX_ROUTES:
                    return tuple(found)
        return tuple(found)

    orders = []
    for start in sorted(stops):
        orders.extend((start, *path) for path in suffixes(start, stops - {start}))
        if len(orders) >= MAX_ROUTES:
            break
    return orders[:MAX_ROUTES]


def route_geometry(pois, mode):
    if len(pois) == 1:
        return [(pois[0].latitude, pois[0].longitude)]

    if mode == 'TRANSIT':
        # Google does not accept intermediate stops for transit itineraries.
        with ThreadPoolExecutor(max_workers=6) as executor:
            legs = executor.map(_compute_geometry, zip(pois, pois[1:]), repeat(mode))
            points = []
            for leg in legs:
                points.extend(leg[1:] if points and points[-1] == leg[0] else leg)
        return points

    return _compute_geometry(pois, mode)


def _compute_geometry(pois, mode):
    body = {
        'origin': _waypoint(pois[0]),
        'destination': _waypoint(pois[-1]),
        'travelMode': mode,
        'polylineQuality': 'HIGH_QUALITY',
    }
    if len(pois) > 2:
        body['intermediates'] = [_waypoint(poi) for poi in pois[1:-1]]
    result = _request_routes(
        'directions/v2:computeRoutes', body, 'routes.polyline.encodedPolyline',
    )
    try:
        encoded = result['routes'][0]['polyline']['encodedPolyline']
        points = polyline.decode(encoded)
        if points:
            return points
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        pass
    raise RoutingUnavailable('Google Maps returned no route geometry')
