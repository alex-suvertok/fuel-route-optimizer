from __future__ import annotations

from decimal import Decimal

import pytest

from routing.clients.nominatim import GeocodedLocation
from routing.clients.osrm import RouteResult
from routing.clients.overpass import DiscoveredStation
from routing.services import RoutePlanningService


class FakeGeocoder:
    def geocode_us(self, query: str) -> GeocodedLocation:
        return GeocodedLocation(query=query, latitude=35.0, longitude=-100.0, display_name=query)


class FakeRouter:
    def __init__(self, *, distance_miles: float, end_lon: float = -90.0) -> None:
        self.distance_miles = distance_miles
        self.end_lon = end_lon

    def route(self, start_lon: float, start_lat: float, end_lon: float, end_lat: float) -> RouteResult:
        return RouteResult(
            geometry={
                "type": "LineString",
                "coordinates": [[start_lon, start_lat], [self.end_lon, start_lat]],
            },
            distance_miles=self.distance_miles,
            distance_meters=self.distance_miles * 1609.344,
            duration_seconds=3600.0,
        )


class FakeOverpass:
    def find_fuel_stations_along_route(self, route_coordinates_lon_lat, *, radius_meters=5000, max_sample_points=60):
        return [
            DiscoveredStation(
                osm_type="node",
                osm_id=1,
                name="Station A",
                city="Tulsa",
                state="OK",
                latitude=35.0,
                longitude=-95.0,
                tags={},
            )
        ]


@pytest.mark.django_db
def test_service_short_route_no_stations_returns_zero_cost(monkeypatch) -> None:
    from routing import services as module

    matched = [
        {
            "osm": {"latitude": 35.0, "longitude": -99.0, "osm_id": 1, "name": "A"},
            "station": {
                "id": 1,
                "external_id": "1",
                "name": "A",
                "city": "Tulsa",
                "state": "OK",
                "retail_price": "3.00",
                "latitude": 35.0,
                "longitude": -99.0,
            },
        }
    ]
    monkeypatch.setattr(module, "match_discovered_stations", lambda discovered: type("R", (), {"matched": matched, "unmatched": []})())

    service = RoutePlanningService(
        geocoder=FakeGeocoder(),  # type: ignore[arg-type]
        router=FakeRouter(distance_miles=100.0),  # type: ignore[arg-type]
        station_finder=FakeOverpass(),  # type: ignore[arg-type]
    )
    result = service.plan_route_with_fuel("Start, OK", "Finish, OK")

    assert result["fuel"]["total_cost"] == 0.0
    assert result["fuel"]["initial_gallons"] == 50.0
    assert result["stops"] == []
    assert result["route"]["geometry"]["type"] == "LineString"


@pytest.mark.django_db
def test_service_uses_csv_price_and_returns_stop(monkeypatch) -> None:
    from routing import services as module

    matched = [
        {
            "osm": {"latitude": 35.0, "longitude": -95.0, "osm_id": 1, "name": "A"},
            "station": {
                "id": 1,
                "external_id": "1",
                "name": "A",
                "city": "Tulsa",
                "state": "OK",
                "retail_price": "3.25",
                "latitude": 35.0,
                "longitude": -95.0,
            },
        }
    ]
    monkeypatch.setattr(module, "match_discovered_stations", lambda discovered: type("R", (), {"matched": matched, "unmatched": []})())

    service = RoutePlanningService(
        geocoder=FakeGeocoder(),  # type: ignore[arg-type]
        router=FakeRouter(distance_miles=600.0),  # type: ignore[arg-type]
        station_finder=FakeOverpass(),  # type: ignore[arg-type]
    )
    result = service.plan_route_with_fuel("Start, OK", "Finish, OK")

    assert len(result["stops"]) == 1
    assert result["stops"][0]["price_per_gallon"] == 3.25
    assert result["stops"][0]["gallons_purchased"] > 0
    assert result["fuel"]["total_cost"] > 0
