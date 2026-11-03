# RouteWise Dublin

RouteWise is a central-Dublin mapping project for comparing walking and driving routes alongside public spatial context. It helps users inspect mapped information and its gaps; it does not rate personal safety or guarantee that a route is safe.

## Current features

- Responsive Leaflet map with route origin/destination selection, up to three Valhalla route options, walking/driving modes, and a preference for streets tagged as lit when walking.
- Click-and-drag avoidance rectangle shown as a red preview while drawing.
- Optional map layers for DCC lighting assets, DCC pedestrian-counter locations, OSM street information, and avoidance areas.
- Route context: DCC asset locations within 20 m of a route, mapped avoidance-area intersections, and route length with OSM lighting tags classified as tagged lit, tagged unlit, or unknown/unmapped.
- Django REST GeoJSON endpoints with public read access and staff-only create/update/delete operations.
- PostGIS point, line, and polygon storage with spatial indexes; Docker Compose services for Django, PostGIS, PgAdmin, and local Valhalla.

## Run locally

Prerequisites: Docker Desktop with Compose, Git, and the local source data listed below. Run these commands from the repository root.

1. Copy .env.example to .env and set private local values. Never commit .env.
2. Place the three source files in data/valhalla/:
   - Dublin.osm.pbf from the [Geofabrik Ireland extract](https://download.geofabrik.de/europe/ireland-and-northern-ireland.html) (used by Valhalla and the OSM street importer)
   - dcc-public-lighting.geojson from the DCC [Public Lighting dataset](https://data.smartdublin.ie/en/dataset/street-lighting-dublin-city)
   - footfall-counter-locations.csv from the DCC [footfall-counter locations dataset](https://data.smartdublin.ie/dataset/dublin-city-centre-footfall-counters)
3. Start the stack:

       docker compose --env-file .env up --build -d

   The first Valhalla start builds a local routing graph from the PBF and can take several minutes.
4. Apply database migrations and import the pilot data:

       docker compose --env-file .env exec web python manage.py migrate
       docker compose --env-file .env exec web python manage.py import_dublin_data

5. Open the map at http://localhost:8010. PgAdmin is at http://localhost:5052. Valhalla is exposed locally at http://localhost:8012.

The import command is repeatable. It imports data within the pilot rectangle (longitude -6.290 to -6.240, latitude 53.340 to 53.360). Source files, the PBF, and generated Valhalla graph data are ignored by Git and are not included in a source checkout.

## Checks

    docker compose --env-file .env exec web python manage.py check
    docker compose --env-file .env exec web python manage.py makemigrations --check --dry-run
    docker compose --env-file .env exec web python manage.py test routes

If the local test database already exists, use python manage.py test routes --keepdb or remove only the test database using your normal local database workflow.

## API

All collection endpoints return GeoJSON FeatureCollections. Public users can read records; writes require a staff account.

| Method and path | Purpose |
|---|---|
| GET/POST /api/study-areas/ | Study area records |
| GET/POST /api/lighting-assets/ | DCC lighting asset points |
| GET/POST /api/footfall-counters/ | DCC pedestrian-counter locations |
| GET/POST /api/street-segments/ | OSM road/path lines and selected tags |
| GET/POST /api/avoidance-areas/ | Saved avoidance polygons |
| POST /api/routes/plan/ | Valhalla route alternatives and route context |
| POST /api/spatial/route-evidence/ | Analyze a supplied GeoJSON LineString |

Staff endpoints also support retrieve, update, partial update, and delete on individual records. Route planning accepts origin and destination coordinates inside the pilot extent, mode (walk or drive), optional prefer_lit, and optional GeoJSON avoidance polygons. The route-evidence request accepts a GeoJSON LineString and optional buffer_m.

## Data sources, attribution, and limits

- Dublin City Council, [Public Lighting](https://data.smartdublin.ie/en/dataset/street-lighting-dublin-city), Creative Commons Attribution. The asset inventory is historical and does not confirm current operation.
- Dublin City Council, [Dublin City Centre Footfall Counter locations](https://data.smartdublin.ie/dataset/dublin-city-centre-footfall-counters), Creative Commons Attribution. Markers are counter station locations; this project does not infer footfall between stations.
- [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. Missing lit or sidewalk tags mean unknown or unmapped, not absent.
- Basemap tiles use the FOSSGIS tile service with visible provider and OpenStreetMap attribution.

DCC records can be incomplete or outdated, OSM tagging is community-maintained and incomplete, and route preferences are not guarantees. Valhalla's lit preference guides routing but cannot ensure every segment is tagged lit. The application makes no safety score or safety claim.

## Screenshots

Desktop view after the map’s four data layers have loaded, with the footfall-counter layer visible:

![RouteWise desktop view showing central Dublin and footfall counter locations](docs/screenshots/routewise-desktop.png)

Narrow mobile view:

![RouteWise mobile layout with route controls and map](docs/screenshots/routewise-mobile.png)

## Known issues

- The first Valhalla graph build can take several minutes and needs the local OSM PBF plus enough Docker disk and memory.
- The map loads all 13,098 pilot features from the API. Initial layer loading can take time on a slower computer or connection.
- Data freshness and coverage are limited as described above. The source snapshots are kept out of Git, so a new checkout must download them and run the importer.
- The mobile layout was checked at a narrow viewport; keyboard and WCAG 2.1 AA compliance have not had a full formal audit.

## Cloud deployment notes

The verified deployment is local Docker Compose; no cloud instance has been configured or tested. A cloud deployment would need a managed/persistent PostGIS database, a web service image, a private Valhalla service with persistent graph storage, internal service networking, HTTPS and production static-file serving. Set the equivalent environment variables in the host's secret configuration, set DEBUG off and ALLOWED_HOSTS to the deployment hostname, and do not expose the database or Valhalla publicly. The current Compose development server and local PBF/graph workflow are intended for the assessed local demo, not a production deployment.

## Project documentation

- [User guide, architecture, and spatial data model (Word document)](docs/RouteWise_Project_Guide.docx)
- Local source audit: DATA_SOURCE_AUDIT.md (kept outside Git by design)

## Submission packaging

The assignment requires the GitHub Classroom repository and a Brightspace ZIP. Check the CA1 brief/course submission page to confirm that this personal repository is the correct Classroom repository before relying on it as the repository submission. The ZIP contains the source, Word project guide, and desktop and narrow-viewport screenshots; it omits .env, downloaded source datasets, and generated Valhalla tiles.
