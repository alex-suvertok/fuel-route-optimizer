from __future__ import annotations

import pytest

from routing.clients.osrm import OSRMClient
from routing.services import RoutePlanningService, get_request_metrics, reset_request_metrics


class FakeHttp:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def get_json(self, url, *, params=None, headers=None):
        self.calls += 1
        return self.payload


class FakeGeocoder:
    def __init__(self):
        self.calls: list[str] = []

    def geocode_us(self, query: str):
        self.calls.append(query)
        raise AssertionError("geocode_us should not be called when coordinates are provided")


class CountingGeocoder:
    def __init__(self):
        self.calls: list[str] = []

    def geocode_us(self, query: str):
        self.calls.append(query)
        from routing.clients.nominatim import GeocodedLocation

        if "new york" in query.lower():
            return GeocodedLocation(query=query, latitude=40.7128, longitude=-74.0060, display_name="New York, NY")
        return GeocodedLocation(query=query, latitude=34.0522, longitude=-118.2437, display_name="Los Angeles, CA")


class FakeRouter:
    def __init__(self):
        self.calls = 0

    def route(self, start_lon: float, start_lat: float, end_lon: float, end_lat: float):
        self.calls += 1
        from routing.clients.osrm import RouteResult

        return RouteResult(
            geometry={"type": "LineString", "coordinates": [[start_lon, start_lat], [end_lon, end_lat]]},
            distance_meters=1609.344,
            distance_miles=1.0,
            duration_seconds=60.0,
        )


class FakeOverpass:
    def find_fuel_stations_along_route(self, route_coordinates_lon_lat, *, radius_meters=5000, max_sample_points=60):
        return []


@pytest.mark.django_db
def test_direct_coordinates_skip_geocoding(monkeypatch) -> None:
    from routing import services as services_module

    monkeypatch.setattr(services_module, "match_discovered_stations", lambda discovered: type("R", (), {"matched": [], "unmatched": []})())

    geocoder = FakeGeocoder()
    service = RoutePlanningService(geocoder=geocoder, router=FakeRouter(), station_finder=FakeOverpass())

    plan = service.plan_route((40.7128, -74.0060), (34.0522, -118.2437))

    assert geocoder.calls == []
    assert plan.start["latitude"] == pytest.approx(40.7128)
    assert plan.start["longitude"] == pytest.approx(-74.0060)
    assert plan.finish["display_name"].startswith("finish coordinates")


@pytest.mark.django_db
def test_string_inputs_still_use_nominatim(monkeypatch) -> None:
    from routing import services as services_module

    monkeypatch.setattr(services_module, "match_discovered_stations", lambda discovered: type("R", (), {"matched": [], "unmatched": []})())

    geocoder = CountingGeocoder()
    service = RoutePlanningService(geocoder=geocoder, router=FakeRouter(), station_finder=FakeOverpass())

    plan = service.plan_route("New York, NY", "Los Angeles, CA")

    assert geocoder.calls == ["New York, NY", "Los Angeles, CA"]
    assert plan.start["display_name"] == "New York, NY"


def test_osrm_cache_hit_prevents_second_http_request() -> None:
    reset_request_metrics()
    http = FakeHttp(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": 1609.344,
                    "duration": 60.0,
                    "geometry": {"type": "LineString", "coordinates": [[-74.0, 40.7], [-118.2, 34.0]]},
                }
            ],
        }
    )
    client = OSRMClient(http_client=http)  # type: ignore[arg-type]

    first = client.route(-74.0, 40.7, -118.2, 34.0)
    second = client.route(-74.0, 40.7, -118.2, 34.0)

    assert http.calls == 1
    assert second == first
    metrics = get_request_metrics()
    assert metrics["osrm_requests"] == 1
    assert metrics["osrm_cache_misses"] == 1
    assert metrics["osrm_cache_hits"] == 1


def test_osrm_cache_miss_calls_external_api() -> None:
    reset_request_metrics()
    http = FakeHttp(
        {
            "code": "Ok",
            "routes": [
                {
                    "distance": 1000.0,
                    "duration": 10.0,
                    "geometry": {"type": "LineString", "coordinates": [[-74.0, 40.7], [-75.0, 41.0]]},
                }
            ],
        }
    )
    client = OSRMClient(http_client=http)  # type: ignore[arg-type]
    client.route(-74.0, 40.7, -75.0, 41.0)

    assert http.calls == 1
    metrics = get_request_metrics()
    assert metrics["osrm_requests"] == 1
    assert metrics["osrm_cache_misses"] == 1


def test_coordinate_validation_rejects_out_of_range_and_non_us() -> None:
    service = RoutePlanningService(geocoder=FakeGeocoder(), router=FakeRouter(), station_finder=FakeOverpass())

    with pytest.raises(ValueError, match="latitude out of range"):
        service.plan_route((123.0, -74.0), (34.0, -118.0))

    with pytest.raises(ValueError, match="outside supported US bounds"):
        service.plan_route((48.8566, 2.3522), (34.0522, -118.2437))  # Paris
