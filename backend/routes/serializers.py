import json

from django.contrib.gis.geos import GEOSException, GEOSGeometry
from django.contrib.gis.gdal.error import GDALException
from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from .models import AvoidanceArea, FootfallCounter, LightingAsset, StreetSegment, StudyArea


class StudyAreaSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = StudyArea
        geo_field = "boundary"
        fields = ("id", "name", "description")


class LightingAssetSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = LightingAsset
        geo_field = "location"
        fields = ("id", "source_id", "asset_type", "source_updated", "source_attributes")


class FootfallCounterSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = FootfallCounter
        geo_field = "location"
        fields = ("id", "source_id", "name", "setup_date", "user_type", "source_attributes")


class StreetSegmentSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = StreetSegment
        geo_field = "geometry"
        fields = (
            "id",
            "source_id",
            "name",
            "highway",
            "lit_value",
            "sidewalk_value",
            "source_attributes",
        )


class AvoidanceAreaSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = AvoidanceArea
        geo_field = "boundary"
        fields = ("id", "name", "category", "created_at", "updated_at")
        read_only_fields = ("created_at", "updated_at")


class RouteEvidenceSerializer(serializers.Serializer):
    route = serializers.JSONField()
    buffer_m = serializers.FloatField(min_value=5, max_value=100, default=20)

    def validate_route(self, value):
        if value.get("type") == "Feature":
            value = value.get("geometry")
        if not isinstance(value, dict):
            raise serializers.ValidationError("Provide a GeoJSON LineString geometry.")
        try:
            geometry = GEOSGeometry(json.dumps(value), srid=4326)
        except (GEOSException, TypeError, ValueError) as exc:
            raise serializers.ValidationError("The route geometry is not valid GeoJSON.") from exc
        if geometry.geom_type != "LineString":
            raise serializers.ValidationError("The route must be a LineString.")
        if not geometry.valid or geometry.empty:
            raise serializers.ValidationError("The route must be non-empty and valid.")
        return geometry


class DublinCoordinateSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=53.20, max_value=53.55)
    lon = serializers.FloatField(min_value=-6.55, max_value=-6.05)


class RoutePlanSerializer(serializers.Serializer):
    origin = DublinCoordinateSerializer()
    destination = DublinCoordinateSerializer()
    mode = serializers.ChoiceField(choices=("walk", "drive"), default="walk")
    prefer_lit = serializers.BooleanField(default=False)
    avoid_polygons = serializers.ListField(
        child=serializers.JSONField(), required=False, max_length=3, default=list
    )

    def validate_avoid_polygons(self, value):
        validated = []
        for item in value:
            geometry = item.get("geometry") if item.get("type") == "Feature" else item
            if not isinstance(geometry, dict) or geometry.get("type") != "Polygon":
                raise serializers.ValidationError("Avoid areas must be GeoJSON Polygon geometries.")
            try:
                polygon = GEOSGeometry(json.dumps(geometry), srid=4326)
            except (GDALException, GEOSException, TypeError, ValueError) as exc:
                raise serializers.ValidationError("An avoid area is not valid GeoJSON.") from exc
            if polygon.empty or not polygon.valid:
                raise serializers.ValidationError("Avoid areas must be non-empty valid polygons.")
            west, south, east, north = polygon.extent
            if not (-6.55 <= west <= east <= -6.05 and 53.20 <= south <= north <= 53.55):
                raise serializers.ValidationError("Avoid areas must be within the Dublin map area.")
            validated.append(geometry)
        return validated
