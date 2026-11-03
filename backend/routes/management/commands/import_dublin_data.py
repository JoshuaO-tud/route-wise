import csv
import json
import re
from datetime import date
from pathlib import Path

from django.contrib.gis.geos import GEOSGeometry, Polygon
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
import subprocess
from tempfile import TemporaryDirectory

from routes.models import FootfallCounter, LightingAsset, StreetSegment, StudyArea

WEST, SOUTH, EAST, NORTH = -6.290, 53.340, -6.240, 53.360
DATA_DIR = Path("/data/valhalla")
ALLOWED_HIGHWAYS = {
    "cycleway", "footway", "living_street", "path", "pedestrian", "primary",
    "primary_link", "residential", "road", "secondary", "secondary_link",
    "service", "steps", "tertiary", "tertiary_link", "track", "trunk",
    "trunk_link", "unclassified",
}


def _line_parts(geometry):
    if geometry.geom_type == "LineString":
        return [geometry]
    parts = []
    for child in getattr(geometry, "geoms", []):
        parts.extend(_line_parts(child))
    return parts


def _parse_hstore(value):
    if not value:
        return {}
    pairs = re.findall(r'"((?:[^"\\]|\\.)+)"=>"((?:[^"\\]|\\.)*)"', value)
    return {key.replace('\\"', '"'): val.replace('\\"', '"') for key, val in pairs}

class Command(BaseCommand):
    help = "Import central-Dublin lighting, footfall counters, and OSM street layers."

    def add_arguments(self, parser):
        parser.add_argument("--data-dir", type=Path, default=DATA_DIR)

    def handle(self, *args, **options):
        data_dir = options["data_dir"]
        lighting_path = data_dir / "dcc-public-lighting.geojson"
        counters_path = data_dir / "footfall-counter-locations.csv"
        pbf_path = data_dir / "Dublin.osm.pbf"
        missing = [str(path) for path in (lighting_path, counters_path, pbf_path) if not path.exists()]
        if missing:
            raise CommandError("Missing source file(s): " + ", ".join(missing))

        boundary = Polygon(
            ((WEST, SOUTH), (EAST, SOUTH), (EAST, NORTH), (WEST, NORTH), (WEST, SOUTH)),
            srid=4326,
        )
        with transaction.atomic():
            StudyArea.objects.update_or_create(
                name="Central Dublin pilot",
                defaults={
                    "boundary": boundary,
                    "description": "RouteWise pilot boundary. It defines the area of imported context data.",
                },
            )
            light_count = self._import_lighting(lighting_path)
            counter_count = self._import_counters(counters_path)
            segment_count = self._import_streets(pbf_path, boundary)

        self.stdout.write(self.style.SUCCESS(
            f"Imported central Dublin pilot: {light_count:,} lighting assets, "
            f"{counter_count:,} footfall counters, {segment_count:,} street segments."
        ))

    def _inside(self, lon, lat):
        return WEST <= lon <= EAST and SOUTH <= lat <= NORTH

    def _import_lighting(self, path):
        with path.open(encoding="utf-8") as source:
            collection = json.load(source)
        records = []
        for feature in collection.get("features", []):
            props = feature.get("properties") or {}
            geometry = feature.get("geometry") or {}
            coordinates = geometry.get("coordinates") or []
            if geometry.get("type") != "Point" or len(coordinates) < 2:
                continue
            lon, lat = coordinates[:2]
            if not self._inside(lon, lat) or props.get("ID") is None:
                continue
            records.append(LightingAsset(
                source_id=f"dcc-light:{props['ID']}",
                asset_type=(props.get("unit_type") or "")[:80],
                location=GEOSGeometry(json.dumps(geometry), srid=4326),
                source_attributes={
                    "site_name": props.get("site_name"),
                    "unit_no": props.get("unit_no"),
                    "source_record_id": props.get("ID"),
                },
            ))
        LightingAsset.objects.bulk_create(records, batch_size=1000, ignore_conflicts=True)
        return len(records)

    def _import_counters(self, path):
        records = []
        with path.open(encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                try:
                    lon = float(row["Longitude"])
                    lat = float(row["Latitude"])
                except (KeyError, TypeError, ValueError):
                    continue
                source_id = (row.get("_id") or "").strip()
                if not source_id or not self._inside(lon, lat):
                    continue
                setup_text = (row.get("Setup Date") or "")[:10]
                try:
                    setup_date = date.fromisoformat(setup_text) if setup_text else None
                except ValueError:
                    setup_date = None
                records.append(FootfallCounter(
                    source_id=f"dcc-footfall:{source_id}",
                    name=(row.get("Counter Locations") or "Unnamed counter")[:160],
                    location=GEOSGeometry(json.dumps({"type": "Point", "coordinates": [lon, lat]}), srid=4326),
                    setup_date=setup_date,
                    user_type=(row.get("User Type") or "")[:80],
                    source_attributes={"eco_visio_output": row.get("Eco-Visio Oupput")},
                ))
        FootfallCounter.objects.bulk_create(records, batch_size=500, ignore_conflicts=True)
        return len(records)

    def _import_streets(self, path, boundary):
        with TemporaryDirectory(prefix="routewise-osm-") as temporary_dir:
            output_path = Path(temporary_dir) / "pilot-streets.geojson"
            command = [
                "ogr2ogr", "-f", "GeoJSON", str(output_path), str(path), "lines",
                "-spat", str(WEST), str(SOUTH), str(EAST), str(NORTH),
                "-where", "highway IS NOT NULL",
                "-select", "osm_id,name,highway,other_tags",
            ]
            try:
                subprocess.run(command, check=True, capture_output=True, text=True)
            except subprocess.CalledProcessError as exc:
                raise CommandError("GDAL could not export the pilot street features from the OSM PBF.") from exc

            with output_path.open(encoding="utf-8") as source:
                collection = json.load(source)

        records = []
        count = 0
        for feature in collection.get("features", []):
            props = feature.get("properties") or {}
            highway = props.get("highway")
            geometry_json = feature.get("geometry")
            if highway not in ALLOWED_HIGHWAYS or not geometry_json:
                continue
            geometry = GEOSGeometry(json.dumps(geometry_json), srid=4326)
            if not geometry.valid or geometry.empty or not geometry.intersects(boundary):
                continue
            clipped = geometry.intersection(boundary)
            tags = _parse_hstore(props.get("other_tags"))
            base_id = f"osm-way:{props.get('osm_id')}"
            for index, line in enumerate(_line_parts(clipped)):
                if line.empty or line.length == 0:
                    continue
                source_id = base_id if index == 0 else f"{base_id}:{index}"
                records.append(StreetSegment(
                    source_id=source_id,
                    name=(props.get("name") or "")[:200],
                    highway=highway[:60],
                    lit_value=tags.get("lit") or None,
                    sidewalk_value=tags.get("sidewalk") or tags.get("sidewalk:both") or None,
                    geometry=line,
                    source_attributes={key: tags[key] for key in ("lit", "sidewalk", "foot", "access", "surface") if key in tags},
                ))
            if len(records) >= 5000:
                count += len(records)
                StreetSegment.objects.bulk_create(records, batch_size=1000, ignore_conflicts=True)
                records.clear()
        if records:
            count += len(records)
            StreetSegment.objects.bulk_create(records, batch_size=1000, ignore_conflicts=True)
        return count
