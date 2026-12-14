from __future__ import annotations

from decimal import Decimal

import pytest

from routing.station_projection import StationProjectionError, project_matched_stations_to_route


def matched(lat: float, lon: float, price: str, external_id: str = "1", name: str = "S"):
    return {
        "osm": {"latitude": lat, "longitude": lon, "osm_id": int(external_id), "name": name},
        "station": {
            "id": int(external_id),
            "external_id": external_id,
            "name": name,
            "city": "City",
            "state": "OK",
            "retail_price": price,
        },
    }


def test_projects_along_route_and_sorts():
    # Route: lon -100 to -99 along lat 35 (approx 55 miles)
    coords = [[-100.0, 35.0], [-99.5, 35.0], [-99.0, 35.0]]
    items = [
        matched(35.0, -99.2, "3.00", "2", "B"),
        matched(35.0, -99.8, "3.10", "1", "A"),
    ]
    result = project_matched_stations_to_route(items, coords, max_distance_from_route_miles=1.0)
    assert [s.name for s in result] == ["A", "B"]
    assert result[0].route_distance_miles < result[1].route_distance_miles
    assert result[0].latitude == 35.0
    assert result[0].longitude == -99.8


def test_rejects_station_too_far_from_route():
    coords = [[-100.0, 35.0], [-99.0, 35.0]]
    items = [matched(36.0, -99.5, "3.00")]
    assert project_matched_stations_to_route(items, coords, max_distance_from_route_miles=1.0) == []


def test_dedup_nearly_same_position_keeps_cheaper():
    coords = [[-100.0, 35.0], [-99.0, 35.0]]
    items = [
        matched(35.0, -99.5, "4.00", "1", "Expensive"),
        matched(35.00001, -99.50001, "3.00", "2", "Cheaper"),
    ]
    result = project_matched_stations_to_route(items, coords, dedupe_distance_miles=0.5)
    assert len(result) == 1
    assert result[0].name == "Cheaper"


def test_missing_price_raises():
    coords = [[-100.0, 35.0], [-99.0, 35.0]]
    item = matched(35.0, -99.5, "3.00")
    item["station"]["retail_price"] = None
    with pytest.raises(StationProjectionError, match="Missing fuel price"):
        project_matched_stations_to_route([item], coords)
