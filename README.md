# WanderWay - Backend

### Dockerizing

#### Run the following command to build the docker image
```docker-compose up```

### Route generation

Enable billing, the Routes API, and the Maps Static API in the Google Cloud
project. Set `GOOGLE_MAPS_API_KEY` in the backend environment and run
`python manage.py migrate`. The route matrix is billed per origin-destination
pair. A request with 25 unique stops uses 625 matrix elements.

`POST /route/generate` accepts `pois` and a `preferences` object and returns
`201` with ranked `routeIds`. The updated Android app sends saved choices and
defaults using their preference labels. Older clients that send the string
`"preferences"` get walking routes ranked by travel time.

The backend keeps every selected POI in each itinerary. It returns three
distinct orders when available. One stop yields one itinerary, and two stops
yield up to two. Google can report unavailable connections, which can further
reduce the number of viable orders.

- `transport` selects walking, cycling, driving, or public transit. Transit
  estimates and geometry are requested per leg, so timing is approximate.
- `sightseeing` ranks matching POIs earlier. The migration tags the original
  POI catalog with historical, nature, and modern attraction categories.
- `duration`, `difficulty`, and `activity` balance travel time, distance,
  and the longest leg. Educational routes favor earlier historical stops.
- `scenic: true`, adventurous activity, or a nature request with no nature
  stops ranks longer options within 25% of the shortest candidate first.
  Other viable orders can fill the remaining slots.

Group, weather, meal, and budget preferences are sent by Android. Ranking
currently has no supporting data for those preferences.

The backend stores the selected POI order and travel mode.
The GPX and preview endpoints fetch current geometry from Google when requested,
so the same itinerary can follow different streets as Google's data changes.
Existing GPX routes and forum links remain available.

### Place search

Enable Places API (New) on the backend's Google Cloud project and run
`python manage.py migrate`. The Android location picker calls authenticated
`GET /route/poi/search?q=...` when the user submits a search. It shows up to
eight matches and lets the user confirm the selected location on the map.
Search results use the same numeric POI IDs as the route generator.

The backend stores stable Google Place IDs and caches coordinates in memory
for 24 hours. Empty searches are cached for five minutes. For ten minutes,
a repeated search with only one match uses a Place Details request in place
of Text Search. Searches with multiple matches fetch fresh names and addresses
under Google's [Places API caching rules](https://developers.google.com/maps/documentation/places/web-service/policies).
The updated Android picker also reuses the latest results while the screen is
open. New places use a live map thumbnail in the forum. Legacy POI images
continue to use the existing file cache.

Sightseeing tags apply to the seeded POI catalog. Google search results use
the remaining route-ranking preferences and the nature distance fallback.

