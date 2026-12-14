from __future__ import annotations

import pytest

from fuel_stations.models import FuelStation
from routing.clients.overpass import DiscoveredStation
from routing.station_matching import match_discovered_stations, normalize_city, normalize_name, normalize_state


def test_normalize_state_handles_code_and_name() -> None:
    assert normalize_state("OK") == "OK"
    assert normalize_state("ok") == "OK"
    assert normalize_state("Oklahoma") == "OK"
    assert normalize_state("  oklahoma, usa ") == "OK"
    assert normalize_state("") == ""
    assert normalize_state("Unknown") == ""


def test_normalize_name_removes_noise() -> None:
    assert normalize_name("LOVE'S TRAVEL STOP #123") == "loves 123"
    assert normalize_name("Pilot Travel Center") == "pilot"
    assert normalize_name("TA Truck Service") == "travelcenters"


def test_normalize_city_basic() -> None:
    assert normalize_city("Oklahoma City") == "oklahoma city"
    assert normalize_city("St. Louis") == "st louis"


@pytest.mark.django_db
def test_match_discovered_stations_matches_confidently() -> None:
    FuelStation.objects.create(
        external_id="1001",
        name="Love's Travel Stop",
        address="1 Main",
        city="Oklahoma City",
        state="OK",
        rack_id="1",
        retail_price="3.4990",
    )
    FuelStation.objects.create(
        external_id="1002",
        name="Pilot Travel Center",
        address="2 Main",
        city="Oklahoma City",
        state="OK",
        rack_id="2",
        retail_price="3.5990",
    )

    discovered = [
        DiscoveredStation(
            osm_type="node",
            osm_id=10,
            name="Love's",
            city="Oklahoma City",
            state="Oklahoma",
            latitude=35.0,
            longitude=-97.0,
            tags={"name": "Love's"},
        ),
        DiscoveredStation(
            osm_type="node",
            osm_id=11,
            name="Random Gas",
            city="Oklahoma City",
            state="OK",
            latitude=35.1,
            longitude=-97.1,
            tags={"name": "Random Gas"},
        ),
    ]

    result = match_discovered_stations(discovered, min_name_similarity=0.5)

    assert len(result.matched) == 1
    assert result.matched[0]["station"]["external_id"] == "1001"
    assert result.matched[0]["osm"]["osm_id"] == 10
    assert result.matched[0]["station"]["retail_price"] == "3.4990"

    assert len(result.unmatched) == 1
    assert result.unmatched[0]["osm"]["osm_id"] == 11
    assert result.unmatched[0]["reason"] in {"no_confident_match", "insufficient_osm_identity"}


@pytest.mark.django_db
def test_match_does_not_match_same_brand_wrong_city() -> None:
    FuelStation.objects.create(
        external_id="2001",
        name="Pilot Travel Center",
        address="1 Main",
        city="Austin",
        state="TX",
        rack_id="1",
        retail_price="3.1000",
    )
    discovered = [
        DiscoveredStation(
            osm_type="node",
            osm_id=20,
            name="Pilot",
            city="Dallas",
            state="TX",
            latitude=32.7,
            longitude=-96.8,
            tags={"name": "Pilot"},
        )
    ]

    result = match_discovered_stations(discovered)
    assert result.matched == []
    assert len(result.unmatched) == 1
    # should not match Austin station just because brand is similar
    assert result.unmatched[0]["osm"]["city"] == "Dallas"


@pytest.mark.django_db
def test_match_requires_sufficient_identity() -> None:
    FuelStation.objects.create(
        external_id="3001",
        name="Some Station",
        address="1 Main",
        city="Tulsa",
        state="OK",
        rack_id="1",
        retail_price="3.1000",
    )
    discovered = [
        DiscoveredStation(
            osm_type="node",
            osm_id=30,
            name="Mystery Fuel",
            city="",  # missing city
            state="OK",
            latitude=36.0,
            longitude=-95.9,
            tags={},
        )
    ]
    result = match_discovered_stations(discovered)
    assert result.matched == []
    assert result.unmatched[0]["reason"] == "insufficient_osm_identity"
