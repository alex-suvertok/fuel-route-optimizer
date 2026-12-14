from __future__ import annotations

from rest_framework import serializers


class CoordinateInputSerializer(serializers.Serializer):
    lat = serializers.FloatField(required=False)
    latitude = serializers.FloatField(required=False)
    lon = serializers.FloatField(required=False)
    lng = serializers.FloatField(required=False)
    longitude = serializers.FloatField(required=False)

    def validate(self, attrs):
        lat = attrs.get("lat", attrs.get("latitude"))
        lon = attrs.get("lon", attrs.get("lng", attrs.get("longitude")))
        if lat is None or lon is None:
            raise serializers.ValidationError("Coordinate input must include lat/latitude and lon/lng/longitude.")
        return {"lat": float(lat), "lon": float(lon)}


class RoutePlanRequestSerializer(serializers.Serializer):
    start = serializers.JSONField()
    finish = serializers.JSONField()

    def _normalize_location(self, value, field_name: str):
        if isinstance(value, str):
            if not value.strip():
                raise serializers.ValidationError({field_name: "Location string must not be empty."})
            return value.strip()

        if isinstance(value, (list, tuple)):
            if len(value) != 2:
                raise serializers.ValidationError({field_name: "Coordinate array must be [lat, lon]."})
            try:
                lat, lon = float(value[0]), float(value[1])
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError({field_name: "Coordinates must be numeric."}) from exc
            return {"lat": lat, "lon": lon}

        if isinstance(value, dict):
            # allow {lat, lon} or {latitude, longitude}
            serializer = CoordinateInputSerializer(data=value)
            serializer.is_valid(raise_exception=True)
            return serializer.validated_data

        raise serializers.ValidationError(
            {field_name: "Must be a location string or coordinates ({lat, lon} / [lat, lon])."}
        )

    def validate(self, attrs):
        attrs["start"] = self._normalize_location(attrs["start"], "start")
        attrs["finish"] = self._normalize_location(attrs["finish"], "finish")
        return attrs
