from __future__ import annotations

from dataclasses import asdict

import pytest

from routing.clients.nominatim import GeocodedLocation
from routing.clients.osrm import RouteResult
from routing.clients.overpass import DiscoveredStation
from routing.services import RoutePlanningService


class FakeGeocoder:
    def __init__(self):
        self.calls: list[str] = []

    def geocode_us(self, query: str) -> GeocodedLocation:
        self.calls.append(query)
        if "new york" in query.lower():
            return GeocodedLocation(query=query, latitude=40.7128, longitude=-74.0060, display_name="New York, NY")
        return GeocodedLocation(query=query, latitude=34.0522, longitude=-118.2437, display_name="Los Angeles, CA")


class FakeRouter:
    def route(self, start_lon: float, start_lat: float, end_lon: float, end_lat: float) -> RouteResult:
        assert start_lon == pytest.approx(-74.0060)
        assert start_lat == pytest.approx(40.7128)
        return RouteResult(
            geometry={"type": "LineString", "coordinates": [[start_lon, start_lat], [end_lon, end_lat]]},
            distance_meters=4500000.0,
            distance_miles=2796.17,
            duration_seconds=150000.0,
        )


class FakeOverpass:
    def find_fuel_stations_along_route(self, route_coordinates_lon_lat, *, radius_meters=5000, max_sample_points=60):
        assert len(route_coordinates_lon_lat) == 2
        return [
            DiscoveredStation(
                osm_type="node",
                osm_id=99,
                name="Pilot",
                city="Somewhere",
                state="KS",
                latitude=39.0,
                longitude=-98.0,
                tags={},
            )
        ]


@pytest.mark.django_db
def test_route_planning_service_orchestrates_and_returns_normalized_shape(monkeypatch) -> None:
    # Avoid DB dependency for matching in this orchestration test.
    from routing import services as services_module

    def fake_match(discovered):
        return type("R", (), {"matched": [{"station": {"external_id": "1"}}], "unmatched": []})()

    monkeypatch.setattr(services_module, "match_discovered_stations", fake_match)

    service = RoutePlanningService(geocoder=FakeGeocoder(), router=FakeRouter(), station_finder=FakeOverpass())
    plan = service.plan_route("New York, NY", "Los Angeles, CA")

    assert plan.start["display_name"] == "New York, NY"
    assert plan.finish["display_name"] == "Los Angeles, CA"
    assert plan.route["geometry"]["type"] == "LineString"
    assert plan.route["distance_miles"] == 2796.17
    assert plan.fuel_stations["discovered_count"] == 1
    assert plan.fuel_stations["matched_count"] == 1
    assert plan.fuel_stations["unmatched_count"] == 0
