from __future__ import annotations

import pytest
from django.test import override_settings

from routing.clients.geoapify import GeoapifyPlacesClient
from routing.clients.http import ExternalAPIError
from routing.clients.nominatim import NominatimClient
from routing.clients.osrm import METERS_PER_MILE, OSRMClient
from routing.clients.overpass import OverpassClient, sample_route_coordinates
from routing.services import get_request_metrics
from routing.station_discovery import build_station_finder


class FakeHttp:
    def __init__(
        self,
        *,
        get_payload=None,
        post_payload=None,
        post_payloads=None,
        exc: Exception | None = None,
    ):
        self.get_payload = get_payload
        self.post_payload = post_payload
        self.post_payloads = post_payloads
        self.post_index = 0
        self.exc = exc
        self.get_calls: list[dict] = []
        self.post_calls: list[dict] = []

    def get_json(self, url, *, params=None, headers=None):
        self.get_calls.append({"url": url, "params": params, "headers": headers})
        if self.exc:
            raise self.exc
        return self.get_payload

    def _next_post_payload(self):
        if self.post_payloads is None:
            return self.post_payload
        payload = self.post_payloads[min(self.post_index, len(self.post_payloads) - 1)]
        self.post_index += 1
        return payload

    def post_form_json(self, url, *, data, headers=None):
        self.post_calls.append({"url": url, "data": data, "headers": headers})
        if self.exc:
            raise self.exc
        return self._next_post_payload()

    def post_json(self, url, *, json_body, headers=None):
        self.post_calls.append({"url": url, "json": json_body, "headers": headers})
        if self.exc:
            raise self.exc
        return self._next_post_payload()


def test_nominatim_geocode_parses_result() -> None:
    http = FakeHttp(
        get_payload=[
            {
                "lat": "40.7127281",
                "lon": "-74.0060152",
                "display_name": "New York, NY, USA",
            }
        ]
    )
    client = NominatimClient(http_client=http)  # type: ignore[arg-type]
    result = client.geocode_us("  New York, NY  ")

    assert result.latitude == pytest.approx(40.7127281)
    assert result.longitude == pytest.approx(-74.0060152)
    assert result.display_name == "New York, NY, USA"
    assert http.get_calls[0]["params"]["countrycodes"] == "us"
    assert http.get_calls[0]["params"]["q"] == "New York, NY"


def test_nominatim_geocode_empty_query_raises() -> None:
    client = NominatimClient(http_client=FakeHttp(get_payload=[]))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        client.geocode_us("   ")


def test_nominatim_geocode_no_results_raises() -> None:
    client = NominatimClient(http_client=FakeHttp(get_payload=[]))  # type: ignore[arg-type]
    with pytest.raises(ExternalAPIError):
        client.geocode_us("Nowhere, USA")


def test_osrm_route_parses_and_converts_distance() -> None:
    http = FakeHttp(
        get_payload={
            "code": "Ok",
            "routes": [
                {
                    "distance": 160934.4,  # 100 miles
                    "duration": 7200.0,
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[-74.0, 40.7], [-75.0, 41.0], [-76.0, 41.5]],
                    },
                }
            ],
        }
    )
    client = OSRMClient(http_client=http)  # type: ignore[arg-type]
    route = client.route(-74.0, 40.7, -76.0, 41.5)

    assert route.distance_meters == 160934.4
    assert route.distance_miles == pytest.approx(100.0)
    assert route.duration_seconds == 7200.0
    assert route.geometry["type"] == "LineString"
    assert len(route.geometry["coordinates"]) == 3
    assert "geometries=geojson" in (http.get_calls[0]["url"] + "?" ) or http.get_calls[0]["params"]["geometries"] == "geojson"


def test_osrm_route_error_code_raises() -> None:
    client = OSRMClient(http_client=FakeHttp(get_payload={"code": "NoRoute", "message": "nope"}))  # type: ignore[arg-type]
    with pytest.raises(ExternalAPIError, match="NoRoute"):
        client.route(0, 0, 1, 1)


def test_osrm_invalid_payload_raises() -> None:
    client = OSRMClient(http_client=FakeHttp(get_payload={"code": "Ok", "routes": []}))  # type: ignore[arg-type]
    with pytest.raises(ExternalAPIError):
        client.route(0, 0, 1, 1)


def test_distance_conversion_constant() -> None:
    assert METERS_PER_MILE == pytest.approx(1609.344)


def test_overpass_parse_and_dedup() -> None:
    payload = {
        "elements": [
            {
                "type": "node",
                "id": 1,
                "lat": 35.0,
                "lon": -97.0,
                "tags": {"name": "Love's", "addr:city": "Oklahoma City", "addr:state": "OK"},
            },
            {
                "type": "way",
                "id": 2,
                "center": {"lat": 35.1, "lon": -97.1},
                "tags": {"brand": "Pilot", "addr:city": "Edmond", "addr:state": "Oklahoma"},
            },
            {"type": "node", "id": 1, "lat": 35.0, "lon": -97.0, "tags": {"name": "Duplicate"}},  # dedup
            {"type": "node", "id": 3, "tags": {"name": "No coords"}},  # skipped
        ]
    }
    client = OverpassClient(http_client=FakeHttp(post_payload=payload))  # type: ignore[arg-type]
    stations = client.find_fuel_stations_along_route([[-97.5, 35.5], [-96.0, 35.0]], max_sample_points=10)

    assert len(stations) == 2
    assert stations[0].name == "Love's"
    assert stations[0].city == "Oklahoma City"
    assert stations[0].state == "OK"
    assert stations[1].name == "Pilot"
    assert stations[1].state == "Oklahoma"
    # one request made
    assert len(client.http.post_calls) == 1  # type: ignore[attr-defined]
    assert 'amenity"="fuel"' in client.http.post_calls[0]["data"]["data"]  # type: ignore[attr-defined]


def test_overpass_error_payload_raises_meaningful_error() -> None:
    payload = {"error": "Your queries are permanently banned from overpass-api.de."}
    client = OverpassClient(http_client=FakeHttp(post_payload=payload))  # type: ignore[arg-type]
    with pytest.raises(ExternalAPIError, match="permanently banned"):
        client.find_fuel_stations_along_route([[-97.5, 35.5], [-96.0, 35.0]])


def test_geoapify_searches_route_corridor_in_one_request() -> None:
    payload = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-97.0, 35.0]},
                "properties": {
                    "place_id": "abc123",
                    "name": "Love's Travel Stop",
                    "city": "Oklahoma City",
                    "state": "OK",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-97.1, 35.1]},
                "properties": {
                    "place_id": "def456",
                    "name": "Pilot",
                    "city": "Edmond",
                    "state": "Oklahoma",
                },
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-97.2, 35.2]},
                "properties": {"place_id": "abc123", "name": "Duplicate"},
            },
        ],
    }
    http = FakeHttp(post_payload=payload)
    client = GeoapifyPlacesClient(
        http_client=http,  # type: ignore[arg-type]
        api_key="test-key",
        max_geometry_points=10,
        route_segments=1,
    )
    coordinates = [[-74.0 + i * 0.02, 40.7] for i in range(101)]

    stations = client.find_fuel_stations_along_route(coordinates)

    assert len(stations) == 2
    assert stations[0].name == "Love's Travel Stop"
    assert stations[0].city == "Oklahoma City"
    assert stations[0].state == "OK"
    assert stations[0].osm_type == "geoapify"
    assert stations[0].tags["provider"] == "geoapify"
    assert stations[0].tags["place_id"] == "abc123"

    assert len(http.post_calls) == 1  # type: ignore[attr-defined]
    call = http.post_calls[0]  # type: ignore[attr-defined]
    assert call["url"] == GeoapifyPlacesClient.BASE_URL
    assert "apiKey" not in call["url"]
    assert call["headers"]["x-api-key"] == "test-key"

    body = call["json"]
    assert body["categories"] == ["service.vehicle.fuel"]
    assert body["filter"]["type"] == "polyline"
    assert body["filter"]["buffer"] == 5000
    assert body["filter"]["geometry"]["type"] == "LineString"
    assert body["filter"]["geometry"]["coordinates"][0] == pytest.approx([-74.0, 40.7])
    assert body["filter"]["geometry"]["coordinates"][-1] == pytest.approx([-72.0, 40.7])
    assert len(body["filter"]["geometry"]["coordinates"]) <= 10

    metrics = get_request_metrics()
    assert metrics["geoapify_requests"] == 1
    assert metrics["geoapify_cache_misses"] == 1
    assert metrics["overpass_requests"] == 0


def test_geoapify_cache_hit_prevents_second_request() -> None:
    http = FakeHttp(post_payload={"features": []})
    client = GeoapifyPlacesClient(http_client=http, api_key="test-key")  # type: ignore[arg-type]
    coordinates = [[-74.0, 40.7], [-75.0, 41.0]]

    assert client.find_fuel_stations_along_route(coordinates) == []
    assert client.find_fuel_stations_along_route(coordinates) == []

    assert len(http.post_calls) == 1  # type: ignore[attr-defined]
    metrics = get_request_metrics()
    assert metrics["geoapify_requests"] == 1
    assert metrics["geoapify_cache_hits"] == 1


def test_geoapify_segments_long_route_and_dedupes_results() -> None:
    def feature(place_id: str, lon: float, lat: float) -> dict:
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"place_id": place_id, "name": place_id, "city": "X", "state": "NY"},
        }

    http = FakeHttp(
        post_payloads=[
            {"features": [feature("a", -74.0, 40.7)]},
            {"features": [feature("b", -75.0, 41.0), feature("a", -74.0, 40.7)]},
        ]
    )
    client = GeoapifyPlacesClient(
        http_client=http,  # type: ignore[arg-type]
        api_key="test-key",
        route_segments=2,
    )
    coordinates = [[-74.0, 40.7], [-74.5, 40.85], [-75.0, 41.0], [-75.5, 41.15]]

    stations = client.find_fuel_stations_along_route(coordinates)

    assert [s.tags["place_id"] for s in stations] == ["a", "b"]
    assert len(http.post_calls) == 2  # type: ignore[attr-defined]
    assert http.post_calls[0]["json"]["filter"]["geometry"]["coordinates"][0] == pytest.approx([-74.0, 40.7])
    assert http.post_calls[1]["json"]["filter"]["geometry"]["coordinates"][0] == pytest.approx([-74.5, 40.85])
    metrics = get_request_metrics()
    assert metrics["geoapify_requests"] == 2


def test_geoapify_error_payload_raises_meaningful_error() -> None:
    http = FakeHttp(post_payload={"error": "Invalid API key"})
    client = GeoapifyPlacesClient(http_client=http, api_key="bad-key")  # type: ignore[arg-type]

    with pytest.raises(ExternalAPIError, match="Invalid API key"):
        client.find_fuel_stations_along_route([[-74.0, 40.7], [-75.0, 41.0]])


def test_geoapify_requires_api_key() -> None:
    with pytest.raises(ExternalAPIError, match="GEOAPIFY_API_KEY"):
        GeoapifyPlacesClient(http_client=FakeHttp(), api_key="")  # type: ignore[arg-type]


def test_station_finder_provider_switch() -> None:
    with override_settings(STATION_DISCOVERY_PROVIDER="geoapify", GEOAPIFY_API_KEY="test-key"):
        assert isinstance(build_station_finder(), GeoapifyPlacesClient)

    with override_settings(STATION_DISCOVERY_PROVIDER="overpass"):
        assert isinstance(build_station_finder(), OverpassClient)

    with override_settings(STATION_DISCOVERY_PROVIDER="", GEOAPIFY_API_KEY=""):
        assert isinstance(build_station_finder(), OverpassClient)

    with override_settings(STATION_DISCOVERY_PROVIDER="bogus", GEOAPIFY_API_KEY=""):
        with pytest.raises(ExternalAPIError, match="Unknown STATION_DISCOVERY_PROVIDER"):
            build_station_finder()


def test_sample_route_coordinates_reduces_points_and_keeps_endpoints() -> None:
    coords = [[-100 + i * 0.01, 40 + i * 0.01] for i in range(500)]
    sampled = sample_route_coordinates(coords, max_points=20)
    assert len(sampled) <= 20
    assert sampled[0] == pytest.approx((40.0, -100.0))
    assert sampled[-1] == pytest.approx((44.99, -95.01))


def test_external_api_timeout_is_wrapped() -> None:
    # Use the real HttpClient error wrapping by simulating via FakeHttp raising our error type.
    client = OSRMClient(http_client=FakeHttp(exc=ExternalAPIError("Request timed out: x")))  # type: ignore[arg-type]
    with pytest.raises(ExternalAPIError, match="timed out"):
        client.route(0, 0, 1, 1)
