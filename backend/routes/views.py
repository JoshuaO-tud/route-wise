import os
from pathlib import Path

import requests
from django.http import FileResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET
from django.contrib.gis.db.models import GeometryField
from django.contrib.gis.db.models.functions import Intersection, Length, Transform
from django.contrib.gis.geos import LineString
from django.contrib.gis.measure import D
from django.db.models import Sum, Value
from rest_framework import status, viewsets
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import AvoidanceArea, FootfallCounter, LightingAsset, StreetSegment, StudyArea
from .permissions import StaffWriteOrReadOnly
from .serializers import AvoidanceAreaSerializer, FootfallCounterSerializer, LightingAssetSerializer, RouteEvidenceSerializer, RoutePlanSerializer, StreetSegmentSerializer, StudyAreaSerializer


class StaffManagedSpatialViewSet(viewsets.ModelViewSet):
    permission_classes = (StaffWriteOrReadOnly,)


class StudyAreaViewSet(StaffManagedSpatialViewSet):
    queryset = StudyArea.objects.all()
    serializer_class = StudyAreaSerializer


class LightingAssetViewSet(StaffManagedSpatialViewSet):
    queryset = LightingAsset.objects.all()
    serializer_class = LightingAssetSerializer


class FootfallCounterViewSet(StaffManagedSpatialViewSet):
    queryset = FootfallCounter.objects.all()
    serializer_class = FootfallCounterSerializer


class StreetSegmentViewSet(StaffManagedSpatialViewSet):
    queryset = StreetSegment.objects.all()
    serializer_class = StreetSegmentSerializer


class AvoidanceAreaViewSet(StaffManagedSpatialViewSet):
    queryset = AvoidanceArea.objects.all()
    serializer_class = AvoidanceAreaSerializer

# route lens find lights
def _route_evidence(route, buffer_m=20):
    route_metric = route.clone()
    route_metric.transform(2157)
    nearby_lights = list(
        LightingAsset.objects.annotate(location_metric=Transform("location", 2157))
        .filter(location_metric__dwithin=(route_metric, D(m=buffer_m)))
        .only("source_id", "asset_type", "location", "source_updated")
        .order_by("source_id")
    )
    avoidance_intersections = list(AvoidanceArea.objects.filter(boundary__intersects=route).values("id", "name", "category").order_by("name", "id"))
    segments = StreetSegment.objects.annotate(geometry_metric=Transform("geometry", 2157)).filter(geometry_metric__intersects=route_metric).annotate(
        overlap=Intersection("geometry_metric", Value(route_metric, output_field=GeometryField(srid=2157))),
        overlap_length=Length("overlap"),
    )
    lit_length = segments.filter(lit_value__in=["yes", "automatic"]).aggregate(total=Sum("overlap_length"))["total"]
    unlit_length = segments.filter(lit_value="no").aggregate(total=Sum("overlap_length"))["total"]
    lit_m = lit_length.m if lit_length else 0.0
    unlit_m = unlit_length.m if unlit_length else 0.0
    route_length_m = route_metric.length
    return {
        "buffer_m": buffer_m,
        "lighting_assets_within_buffer": len(nearby_lights),
        "nearby_lighting_assets": [
            {
                "source_id": asset.source_id,
                "asset_type": asset.asset_type,
                "coordinates": [asset.location.x, asset.location.y],
                "source_updated": asset.source_updated.isoformat() if asset.source_updated else None,
            }
            for asset in nearby_lights
        ],
        "avoidance_intersections": avoidance_intersections,
        "route_length_m": round(route_length_m, 1),
        "mapped_lighting_tag_length_m": {
            "tagged_lit_m": round(lit_m, 1),
            "tagged_unlit_m": round(unlit_m, 1),
            "unknown_or_unmapped_m": round(max(route_length_m - lit_m - unlit_m, 0.0), 1),
        },
        "interpretation": "Mapped lighting tags and asset locations are incomplete and do not confirm that a light is working or that a route is safe.",
    }


@api_view(["POST"])
def route_evidence(request):
    serializer = RouteEvidenceSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    return Response(_route_evidence(serializer.validated_data["route"], serializer.validated_data["buffer_m"]))


def _decode_polyline6(encoded):
    points = []
    index = lat = lon = 0
    while index < len(encoded):
        values = []
        for _ in range(2):
            result = shift = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1f) << shift
                shift += 5
                if byte < 0x20:
                    break
            values.append(~(result >> 1) if result & 1 else result >> 1)
        lat += values[0]
        lon += values[1]
        points.append([lon / 1_000_000, lat / 1_000_000])
    return points


@api_view(["POST"])
def plan_route(request):
    serializer = RoutePlanSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    costing = "pedestrian" if values["mode"] == "walk" else "auto"
    payload = {
        "locations": [
            {"lat": values["origin"]["lat"], "lon": values["origin"]["lon"], "type": "break"},
            {"lat": values["destination"]["lat"], "lon": values["destination"]["lon"], "type": "break"},
        ],
        "costing": costing,
        "units": "kilometers",
        "alternates": 2,
    }
    if costing == "pedestrian" and values["prefer_lit"]:
        payload["costing_options"] = {"pedestrian": {"use_lit": 1.0}}
    if values["avoid_polygons"]:
        payload["exclude_polygons"] = {
            "type": "FeatureCollection",
            "features": [{"type": "Feature", "properties": {}, "geometry": polygon} for polygon in values["avoid_polygons"]],
        }
    base_url = os.environ.get("VALHALLA_URL", "http://valhalla:8002").rstrip("/")
    try:
        upstream = requests.post(f"{base_url}/route", json=payload, timeout=30)
        upstream.raise_for_status()
        result = upstream.json()
    except requests.Timeout:
        return Response({"detail": "The routing service took too long. Please try again."}, status=status.HTTP_504_GATEWAY_TIMEOUT)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code < 500:
            return Response({"detail": "No route was found for those points and preferences."}, status=422)
        return Response({"detail": "The routing service is currently unavailable."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    except (requests.RequestException, ValueError):
        return Response({"detail": "The routing service is currently unavailable."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    trip = result.get("trip") or {}
    candidates = [trip, *(alternative.get("trip", alternative) for alternative in result.get("alternates", []))]
    routes = []
    for index, candidate in enumerate(candidates[:3]):
        legs = candidate.get("legs") or []
        coordinates = [point for leg in legs if leg.get("shape") for point in _decode_polyline6(leg["shape"])]
        if len(coordinates) < 2:
            continue
        line = LineString(coordinates, srid=4326)
        summary = candidate.get("summary") or {}
        routes.append({
            "id": index,
            "label": "Suggested route" if index == 0 else f"Alternative {index}",
            "geometry": {"type": "LineString", "coordinates": coordinates},
            "distance_km": round(float(summary.get("length", 0)), 2),
            "duration_min": round(float(summary.get("time", 0)) / 60, 1),
            "evidence": _route_evidence(line),
        })
    if not routes:
        return Response({"detail": "No route was found between those points."}, status=422)
    return Response({"routes": routes})

def map_home(request):
    return render(request, "map.html")







@require_GET
def service_worker(request):
    script_path = Path(__file__).resolve().parent.parent / "static" / "service-worker.js"
    response = FileResponse(script_path.open("rb"), content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response
