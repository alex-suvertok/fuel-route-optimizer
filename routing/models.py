from __future__ import annotations

import copy
import json
from decimal import Decimal
from typing import Any

from django.db import models


def _decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _json_safe(value: Any) -> Any:
    """Return a deep copy containing only JSON-serializable values."""

    def default(obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return float(obj)
        return str(obj)

    return json.loads(json.dumps(value, default=default))


def _coordinate_label(coordinates: Any, fallback: str) -> str:
    if isinstance(coordinates, dict):
        display_name = coordinates.get("display_name")
        if display_name:
            return str(display_name)
        latitude = coordinates.get("latitude")
        longitude = coordinates.get("longitude")
        if latitude is not None and longitude is not None:
            return f"{latitude}, {longitude}"
    return fallback


class SavedRoute(models.Model):
    """Immutable snapshot of one route calculation.

    All values needed to render a historical result are stored on this
    record. In particular, fuel-stop names, OPIS IDs, prices, gallons and
    costs are copied into ``fuel_stops`` and are never looked up from the
    live ``FuelStation`` table when a saved route is displayed.
    """

    class Status(models.TextChoices):
        COMPLETED = "completed", "Completed"

    name = models.CharField(max_length=255, blank=True, db_index=True)
    origin_input = models.CharField(max_length=255, db_index=True)
    destination_input = models.CharField(max_length=255, db_index=True)
    origin_coordinates = models.JSONField(null=True, blank=True)
    destination_coordinates = models.JSONField(null=True, blank=True)
    route_geometry = models.JSONField(default=dict, blank=True)
    distance_miles = models.DecimalField(max_digits=12, decimal_places=4)
    duration_seconds = models.DecimalField(max_digits=14, decimal_places=4)
    total_fuel_cost = models.DecimalField(max_digits=12, decimal_places=2)
    total_gallons_purchased = models.DecimalField(max_digits=12, decimal_places=4)
    remaining_gallons = models.DecimalField(max_digits=12, decimal_places=4)
    fuel_stops = models.JSONField(default=list, blank=True)
    request_metrics = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.COMPLETED,
        db_index=True,
    )
    previous_version = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="versions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    calculated_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-calculated_at", "-id"]
        indexes = [
            models.Index(fields=["calculated_at"]),
            models.Index(fields=["origin_input", "destination_input"]),
        ]

    def __str__(self) -> str:
        return self.name or self.route_label

    @classmethod
    def create_from_result(
        cls,
        *,
        result: dict[str, Any],
        origin_input: str,
        destination_input: str,
        previous_version: "SavedRoute | None" = None,
    ) -> "SavedRoute":
        start = result.get("start") if isinstance(result, dict) else None
        finish = result.get("finish") if isinstance(result, dict) else None
        route = result.get("route") or {}
        fuel = result.get("fuel") or {}

        origin_display = _coordinate_label(start, str(origin_input))
        destination_display = _coordinate_label(finish, str(destination_input))
        generated_name = f"{origin_display} → {destination_display}"[:255]

        return cls.objects.create(
            name=generated_name,
            origin_input=str(origin_input)[:255],
            destination_input=str(destination_input)[:255],
            origin_coordinates=_json_safe(copy.deepcopy(start)) if isinstance(start, dict) else None,
            destination_coordinates=_json_safe(copy.deepcopy(finish))
            if isinstance(finish, dict)
            else None,
            route_geometry=_json_safe(copy.deepcopy(route.get("geometry") or {})),
            distance_miles=_decimal(route.get("distance_miles")),
            duration_seconds=_decimal(route.get("duration_seconds")),
            total_fuel_cost=_decimal(fuel.get("total_cost")),
            total_gallons_purchased=_decimal(fuel.get("total_gallons_purchased")),
            remaining_gallons=_decimal(fuel.get("remaining_gallons")),
            fuel_stops=_json_safe(copy.deepcopy(result.get("stops") or [])),
            request_metrics=_json_safe(copy.deepcopy(result.get("request_metrics") or {})),
            status=cls.Status.COMPLETED,
            previous_version=previous_version,
        )

    @property
    def origin_display_name(self) -> str:
        return _coordinate_label(self.origin_coordinates, self.origin_input)

    @property
    def destination_display_name(self) -> str:
        return _coordinate_label(
            self.destination_coordinates, self.destination_input
        )

    @property
    def route_label(self) -> str:
        return f"{self.origin_display_name} → {self.destination_display_name}"

    @property
    def stop_count(self) -> int:
        return len(self.fuel_stops or [])

    def to_result_dict(self) -> dict[str, Any]:
        """Reconstruct the planner result shape from stored snapshot fields."""

        def location(coordinates: Any, fallback_input: str) -> dict[str, Any]:
            if isinstance(coordinates, dict):
                data = copy.deepcopy(coordinates)
                data.setdefault(
                    "display_name", _coordinate_label(coordinates, fallback_input)
                )
                data.setdefault("query", fallback_input)
                return data
            if isinstance(coordinates, (list, tuple)) and len(coordinates) == 2:
                latitude, longitude = coordinates
                return {
                    "query": fallback_input,
                    "latitude": latitude,
                    "longitude": longitude,
                    "display_name": _coordinate_label(
                        [latitude, longitude], fallback_input
                    ),
                }
            return {
                "query": fallback_input,
                "latitude": None,
                "longitude": None,
                "display_name": fallback_input,
            }

        return {
            "start": location(self.origin_coordinates, self.origin_input),
            "finish": location(
                self.destination_coordinates, self.destination_input
            ),
            "route": {
                "distance_miles": float(self.distance_miles),
                "duration_seconds": float(self.duration_seconds),
                "geometry": copy.deepcopy(self.route_geometry or {}),
            },
            "fuel": {
                "total_cost": float(self.total_fuel_cost),
                "total_gallons_purchased": float(self.total_gallons_purchased),
                "remaining_gallons": float(self.remaining_gallons),
            },
            "stops": _json_safe(copy.deepcopy(self.fuel_stops or [])),
            "request_metrics": _json_safe(copy.deepcopy(self.request_metrics or {})),
        }
