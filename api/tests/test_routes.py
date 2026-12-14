from __future__ import annotations

from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from routing.clients.http import ExternalAPIError
from routing.services import RoutePlanningError

from api.views import RoutePlanView  # noqa: F401

SAMPLE_RESULT = {
    "start": {"query": "New York, NY", "latitude": 40.7, "longitude": -74.0, "display_name": "New York, NY"},
    "finish": {"query": "Miami, FL", "latitude": 25.7, "longitude": -80.2, "display_name": "Miami, FL"},
    "route": {
        "distance_miles": 100.0,
        "duration_seconds": 3600.0,
        "geometry": {"type": "LineString", "coordinates": [[-74.0, 40.7], [-80.2, 25.7]]},
    },
    "fuel": {
        "initial_gallons": 50.0,
        "capacity_gallons": 50.0,
        "mpg": 10.0,
        "total_gallons_purchased": 0.0,
        "total_cost": 0.0,
        "remaining_gallons": 40.0,
    },
    "stops": [],
    "request_metrics": {"osrm_requests": 1},
    "meta": {"matched_stations_count": 0, "projected_stations_count": 0, "unmatched_stations_count": 0},
}


@pytest.mark.django_db
def test_route_endpoint_success_string_locations() -> None:
    client = APIClient()
    with patch("api.views.RoutePlanningService.plan_route_with_fuel", return_value=SAMPLE_RESULT) as mocked:
        response = client.post(
            "/api/v1/routes/",
            {"start": "New York, NY", "finish": "Miami, FL"},
            format="json",
        )
    assert response.status_code == 200
    data = response.json()
    assert data["route"]["geometry"]["type"] == "LineString"
    assert data["fuel"]["total_cost"] == 0.0
    assert data["fuel"]["initial_gallons"] == 50.0
    mocked.assert_called_once()


@pytest.mark.django_db
def test_route_endpoint_success_coordinates() -> None:
    client = APIClient()
    with patch("api.views.RoutePlanningService.plan_route_with_fuel", return_value=SAMPLE_RESULT) as mocked:
        response = client.post(
            "/api/v1/routes/",
            {"start": [40.7128, -74.0060], "finish": [25.7617, -80.1918]},
            format="json",
        )
    assert response.status_code == 200
    assert mocked.call_args.kwargs["start"] == {"lat": 40.7128, "lon": -74.0060}


@pytest.mark.django_db
def test_route_endpoint_invalid_request() -> None:
    client = APIClient()
    response = client.post("/api/v1/routes/", {"start": "NYC"}, format="json")
    assert response.status_code == 400
    assert "error" in response.json() or "finish" in response.json()


@pytest.mark.django_db
def test_route_endpoint_external_api_error() -> None:
    client = APIClient()
    with patch(
        "api.views.RoutePlanningService.plan_route_with_fuel",
        side_effect=ExternalAPIError("Request timed out: OSRM"),
    ):
        response = client.post("/api/v1/routes/", {"start": "New York, NY", "finish": "Miami, FL"}, format="json")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "upstream_service_error"


@pytest.mark.django_db
def test_route_endpoint_infeasible_route_error() -> None:
    client = APIClient()
    with patch(
        "api.views.RoutePlanningService.plan_route_with_fuel",
        side_effect=RoutePlanningError("Cannot complete route: insufficient stations"),
    ):
        response = client.post("/api/v1/routes/", {"start": "New York, NY", "finish": "Miami, FL"}, format="json")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "route_infeasible"


@pytest.mark.django_db
def test_route_endpoint_rejects_invalid_coordinates() -> None:
    client = APIClient()
    response = client.post(
        "/api/v1/routes/",
        {"start": {"lat": 200, "lon": -74}, "finish": [25.7, -80.2]},
        format="json",
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_route_endpoint_outside_usa() -> None:
    client = APIClient()
    with patch(
        "api.views.RoutePlanningService.plan_route_with_fuel",
        side_effect=RoutePlanningError("start coordinates appear outside supported US bounds"),
    ):
        response = client.post(
            "/api/v1/routes/",
            {"start": [48.8566, 2.3522], "finish": [25.7, -80.2]},
            format="json",
        )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "outside_usa"


def test_leaflet_map_demo_is_served() -> None:
    client = APIClient()
    response = client.get("/map/")
    assert response.status_code == 200
    assert b"leaflet" in b"".join(response.streaming_content).lower()
