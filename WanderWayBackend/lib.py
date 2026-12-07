import gpxpy
from WanderWayBackend.views.route.lib import get_route_file
from WanderWayBackend.views.route.planning import ordered_pois


def get_route_pois(route):
    if route.itinerary is not None:
        return ordered_pois(route.itinerary['poi_ids']), "Ok"

    gpx_file, gpx_file_name, status = get_route_file(route)

    if not gpx_file:
        return None, status

    with gpx_file:
        gpx = gpxpy.parse(gpx_file)

    poi_ids = []
    for waypoint in gpx.waypoints:
        if waypoint.extensions:
            try:
                poi_ids.append(int(waypoint.extensions[0].text))
            except (TypeError, ValueError):
                continue
    return ordered_pois(poi_ids), "Ok"
