from __future__ import annotations

import copy
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from fuel_stations.models import FuelStation
from routing.clients.http import ExternalAPIError
from routing.models import SavedRoute
from routing.services import RoutePlanningError

SAMPLE_RESULT = {
    "start": {
        "query": "New York, NY",
        "latitude": 40.7,
        "longitude": -74.0,
        "display_name": "New York, NY",
    },
    "finish": {
        "query": "Miami, FL",
        "latitude": 25.7,
        "longitude": -80.2,
        "display_name": "Miami, FL",
    },
    "route": {
        "distance_miles": 1279.553,
        "duration_seconds": 87062.2,
        "geometry": {
            "type": "LineString",
            "coordinates": [[-74.0, 40.7], [-80.2, 25.7]],
        },
    },
    "fuel": {
        "initial_gallons": 50.0,
        "capacity_gallons": 50.0,
        "mpg": 10.0,
        "total_gallons_purchased": 77.956,
        "total_cost": 233.59,
        "remaining_gallons": 0.001,
    },
    "stops": [
        {
            "name": "52367 DOSWELL TRUCK STOP",
            "latitude": 37.5,
            "longitude": -77.5,
            "route_distance_miles": 310.612,
            "price_per_gallon": 2.899,
            "gallons_purchased": 31.061,
            "cost": 90.05,
            "city": "Doswell",
            "state": "VA",
            "external_id": "52367",
        },
        {
            "name": "70784 CIRCLE K #2723046",
            "latitude": 35.2,
            "longitude": -78.9,
            "route_distance_miles": 625.18,
            "price_per_gallon": 2.909,
            "gallons_purchased": 31.061,
            "cost": 90.36,
            "city": "Fayetteville",
            "state": "NC",
            "external_id": "70784",
        },
        {
            "name": "65246 DOBBS PLACE",
            "latitude": 32.4,
            "longitude": -81.1,
            "route_distance_miles": 940.25,
            "price_per_gallon": 3.159,
            "gallons_purchased": 31.061,
            "cost": 98.12,
            "city": "Savannah",
            "state": "GA",
            "external_id": "65246",
        },
        {
            "name": "7798 CIRCLE K #2745100",
            "latitude": 28.9,
            "longitude": -81.4,
            "route_distance_miles": 1180.4,
            "price_per_gallon": 3.2323,
            "gallons_purchased": 31.061,
            "cost": 100.39,
            "city": "Orlando",
            "state": "FL",
            "external_id": "7798",
        },
    ],
    "request_metrics": {
        "geocode_requests": 2,
        "geoapify_requests": 4,
        "geoapify_cache_hits": 2,
        "osrm_cache_misses": 1,
    },
    "meta": {
        "matched_stations_count": 81,
        "projected_stations_count": 45,
        "unmatched_stations_count": 1711,
    },
}

SERVICE_TARGET = "routing.services.RoutePlanningService.plan_route_with_fuel"


def make_saved_route(
    *,
    result: dict | None = None,
    origin_input: str = "New York, NY",
    destination_input: str = "Miami, FL",
    previous_version: SavedRoute | None = None,
) -> SavedRoute:
    return SavedRoute.create_from_result(
        result=copy.deepcopy(result or SAMPLE_RESULT),
        origin_input=origin_input,
        destination_input=destination_input,
        previous_version=previous_version,
    )


@pytest.mark.django_db
def test_dashboard_shows_real_database_and_csv_statistics(admin_client) -> None:
    FuelStation.objects.create(
        external_id="1001",
        name="Alpha Fuel",
        city="Austin",
        state="TX",
        retail_price=Decimal("3.4990"),
    )
    FuelStation.objects.create(
        external_id="1002",
        name="Bravo Fuel",
        city="Dallas",
        state="TX",
        retail_price=Decimal("3.2990"),
    )

    response = admin_client.get(reverse("admin:index"))

    assert response.status_code == 200
    assert response.context["total_stations"] == 2
    assert response.context["unique_opis_ids"] == 2
    assert response.context["csv_records"] == 8151
    assert b"Total fuel stations" in response.content
    assert b"Route Planner" in response.content


@pytest.mark.django_db
def test_fuel_station_changelist_uses_compact_columns(admin_client) -> None:
    FuelStation.objects.create(
        external_id="1001",
        name="Alpha Fuel",
        city="Austin",
        state="TX",
        retail_price=Decimal("3.4990"),
    )

    response = admin_client.get(reverse("admin:fuel_stations_fuelstation_changelist"))

    assert response.status_code == 200
    assert b"OPIS ID" in response.content
    assert b"Retail price" in response.content
    assert b"$3.4990/gal" in response.content


def test_route_planner_requires_authentication(client) -> None:
    response = client.get(reverse("admin:route-planner"))

    assert response.status_code == 302
    assert "/admin/login/" in response["Location"]


@pytest.mark.django_db
def test_route_planner_requires_staff_permission(client) -> None:
    user = User.objects.create_user("regular", password="test-pass")
    client.force_login(user)

    response = client.get(reverse("admin:route-planner"))

    assert response.status_code == 302


@pytest.mark.django_db
def test_route_planner_page_is_available_to_admin(admin_client) -> None:
    response = admin_client.get(reverse("admin:route-planner"))

    assert response.status_code == 200
    assert b"Calculate Route" in response.content
    assert b"Start location" in response.content
    assert b"Destination location" in response.content


@pytest.mark.django_db
def test_valid_route_submission_saves_and_redirects_to_detail(admin_client) -> None:
    with override_settings(GEOAPIFY_API_KEY="unit-test-map-key"):
        with patch(SERVICE_TARGET, return_value=copy.deepcopy(SAMPLE_RESULT)) as mocked:
            post_response = admin_client.post(
                reverse("admin:route-planner"),
                {"start": "New York, NY", "finish": "Miami, FL"},
            )

    assert post_response.status_code == 302
    mocked.assert_called_once_with(start="New York, NY", finish="Miami, FL")
    assert SavedRoute.objects.count() == 1

    saved_route = SavedRoute.objects.get()
    assert post_response["Location"] == reverse(
        "admin:saved-route-detail", args=[saved_route.pk]
    )
    assert saved_route.origin_input == "New York, NY"
    assert saved_route.destination_input == "Miami, FL"
    assert "New York, NY" in saved_route.name
    assert "Miami, FL" in saved_route.name
    assert saved_route.distance_miles == Decimal("1279.553")
    assert saved_route.duration_seconds == Decimal("87062.2000")
    assert saved_route.total_fuel_cost == Decimal("233.59")
    assert saved_route.total_gallons_purchased == Decimal("77.9560")
    assert saved_route.remaining_gallons == Decimal("0.0010")
    assert saved_route.stop_count == 4
    assert saved_route.fuel_stops[0]["external_id"] == "52367"
    assert saved_route.fuel_stops[0]["name"] == "52367 DOSWELL TRUCK STOP"
    assert saved_route.fuel_stops[0]["price_per_gallon"] == 2.899
    assert saved_route.request_metrics["geoapify_cache_hits"] == 2
    assert saved_route.route_geometry["coordinates"][0] == [-74.0, 40.7]
    assert saved_route.origin_coordinates["display_name"] == "New York, NY"

    with override_settings(GEOAPIFY_API_KEY="unit-test-map-key"):
        response = admin_client.get(post_response["Location"])

    assert response.status_code == 200
    result = response.context["result"]
    assert result["route"]["distance_miles"] == 1279.553
    assert result["fuel"]["total_cost"] == 233.59
    assert result["stops"] == SAMPLE_RESULT["stops"]
    assert b"1279.553" in response.content
    assert b"233.59" in response.content
    for stop in SAMPLE_RESULT["stops"]:
        assert stop["name"].encode() in response.content
    assert b"geoapify_cache_hits" in response.content
    assert b"leaflet" in response.content.lower()


@pytest.mark.django_db
def test_route_map_uses_geoapify_tiles_and_keeps_route_markers(admin_client) -> None:
    api_key = "unit-test-map-key"

    with override_settings(GEOAPIFY_API_KEY=api_key):
        with patch(SERVICE_TARGET, return_value=copy.deepcopy(SAMPLE_RESULT)):
            post_response = admin_client.post(
                reverse("admin:route-planner"),
                {"start": "New York, NY", "finish": "Miami, FL"},
            )
        assert post_response.status_code == 302
        response = admin_client.get(post_response["Location"])

    content = response.content
    assert response.status_code == 200
    assert response.context["map_config"] == {
        "api_key": api_key,
        "tile_url": "https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png",
        "max_zoom": 20,
    }
    assert b'id="route-planner-map-config"' in content
    assert api_key.encode() in content
    assert b"https://maps.geoapify.com/v1/tile/osm-carto/{z}/{x}/{y}.png" in content
    assert b"encodeURIComponent(mapConfig.api_key)" in content
    assert b"maxZoom: mapConfig.max_zoom" in content
    assert b'"max_zoom": 20' in content
    assert b"Powered by" in content
    assert b"Geoapify" in content
    assert b"OpenStreetMap" in content
    assert b"tile.openstreetmap.org" not in content
    assert b"L.geoJSON(data.route.geometry" in content
    assert b"L.marker([stop.latitude, stop.longitude])" in content
    # Init must wait for layout: Leaflet caches a 0x0 size if created while
    # the HTML is still parsing, which makes fitBounds pick maxZoom.
    assert b"DOMContentLoaded" in content
    assert b"requestAnimationFrame(initRouteMap)" in content
    assert b"map.invalidateSize()" in content
    assert b"map.fitBounds(coordinates" in content
    for stop in SAMPLE_RESULT["stops"]:
        assert stop["name"].encode() in content


@pytest.mark.django_db
def test_route_map_shows_configuration_message_when_key_missing(admin_client) -> None:
    with override_settings(GEOAPIFY_API_KEY=""):
        with patch("routing.services.RoutePlanningService") as service_cls:
            service_cls.return_value.plan_route_with_fuel.return_value = copy.deepcopy(
                SAMPLE_RESULT
            )
            post_response = admin_client.post(
                reverse("admin:route-planner"),
                {"start": "New York, NY", "finish": "Miami, FL"},
            )
        assert post_response.status_code == 302
        response = admin_client.get(post_response["Location"])

    content = response.content
    assert response.status_code == 200
    assert response.context["map_config"]["api_key"] == ""
    assert b"Map tiles are not configured" in content
    assert b"GEOAPIFY_API_KEY" in content
    assert b'id="fr-route-map"' not in content
    assert b"L.tileLayer(" not in content
    assert b"tile.openstreetmap.org" not in content


@pytest.mark.django_db
def test_coordinate_locations_are_passed_to_existing_service(admin_client) -> None:
    with patch(SERVICE_TARGET, return_value=SAMPLE_RESULT) as mocked:
        response = admin_client.post(
            reverse("admin:route-planner"),
            {"start": "40.7128, -74.0060", "finish": "[25.7617, -80.1918]"},
        )

    assert response.status_code == 302
    mocked.assert_called_once_with(
        start=(40.7128, -74.0060),
        finish=(25.7617, -80.1918),
    )
    saved_route = SavedRoute.objects.get()
    assert saved_route.origin_input == "40.7128, -74.0060"
    assert saved_route.destination_input == "[25.7617, -80.1918]"


@pytest.mark.django_db
def test_invalid_input_does_not_call_route_service(admin_client) -> None:
    with patch(SERVICE_TARGET) as mocked:
        response = admin_client.post(
            reverse("admin:route-planner"),
            {"start": "   ", "finish": "Miami, FL"},
        )

    assert response.status_code == 200
    assert response.context["result"] is None
    assert response.context["form"].errors
    assert SavedRoute.objects.count() == 0
    mocked.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "error",
    [
        RoutePlanningError("No matched fuel stations along the route"),
        ExternalAPIError("upstream service unavailable"),
    ],
)
def test_route_service_errors_are_displayed(admin_client, error: Exception) -> None:
    with patch(SERVICE_TARGET, side_effect=error):
        response = admin_client.post(
            reverse("admin:route-planner"),
            {"start": "New York, NY", "finish": "Miami, FL"},
        )

    assert response.status_code == 200
    assert response.context["result"] is None
    assert response.context["error_message"] == str(error)
    assert SavedRoute.objects.count() == 0
    assert str(error).encode() in response.content


@pytest.mark.django_db
def test_csrf_protection_is_enabled() -> None:
    user = User.objects.create_superuser("admin", "admin@example.com", "test-pass")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)

    response = client.post(
        reverse("admin:route-planner"),
        {"start": "New York, NY", "finish": "Miami, FL"},
    )

    assert response.status_code == 403
    assert SavedRoute.objects.count() == 0


@pytest.mark.django_db
def test_saved_routes_list_shows_route_summary_and_links_to_detail(admin_client) -> None:
    saved_route = make_saved_route()

    response = admin_client.get(reverse("admin:routing_savedroute_changelist"))

    assert response.status_code == 200
    assert b"New York, NY" in response.content
    assert "→".encode() in response.content
    assert b"Miami, FL" in response.content
    assert b"1279.553 mi" in response.content
    assert b"$233.59" in response.content
    assert reverse("admin:saved-route-detail", args=[saved_route.pk]).encode() in (
        response.content
    )

    search_response = admin_client.get(
        reverse("admin:routing_savedroute_changelist"), {"q": "Miami"}
    )
    assert search_response.status_code == 200
    assert b"Miami, FL" in search_response.content

    alias_response = admin_client.get(reverse("admin:saved-routes"))
    assert alias_response.status_code == 302
    assert alias_response["Location"] == reverse(
        "admin:routing_savedroute_changelist"
    )

    change_response = admin_client.get(
        reverse("admin:routing_savedroute_change", args=[saved_route.pk])
    )
    assert change_response.status_code == 200
    assert b"52367 DOSWELL TRUCK STOP" in change_response.content


@pytest.mark.django_db
def test_saved_route_detail_renders_snapshot_without_calling_service(admin_client) -> None:
    saved_route = make_saved_route()

    with patch(SERVICE_TARGET) as mocked:
        response = admin_client.get(
            reverse("admin:saved-route-detail", args=[saved_route.pk])
        )

    assert response.status_code == 200
    mocked.assert_not_called()
    assert response.context["saved_route"] == saved_route
    assert response.context["result"]["stops"][0]["price_per_gallon"] == 2.899
    assert b"52367 DOSWELL TRUCK STOP" in response.content
    assert b"$2.8990" in response.content
    assert b"7798 CIRCLE K #2745100" in response.content
    assert b"geoapify_cache_hits" in response.content
    assert b"L.geoJSON(data.route.geometry" in response.content
    assert b"L.marker([stop.latitude, stop.longitude])" in response.content


@pytest.mark.django_db
def test_refreshing_saved_route_detail_does_not_call_route_service(admin_client) -> None:
    saved_route = make_saved_route()
    detail_url = reverse("admin:saved-route-detail", args=[saved_route.pk])

    with patch(SERVICE_TARGET) as mocked:
        first = admin_client.get(detail_url)
        second = admin_client.get(detail_url)

    assert first.status_code == 200
    assert second.status_code == 200
    mocked.assert_not_called()


@pytest.mark.django_db
def test_historical_prices_remain_unchanged_after_station_price_update(
    admin_client,
) -> None:
    station = FuelStation.objects.create(
        external_id="52367",
        name="52367 DOSWELL TRUCK STOP",
        city="Doswell",
        state="VA",
        retail_price=Decimal("2.8990"),
    )
    saved_route = make_saved_route()

    station.retail_price = Decimal("9.9990")
    station.save(update_fields=["retail_price", "updated_at"])

    with patch(SERVICE_TARGET) as mocked:
        response = admin_client.get(
            reverse("admin:saved-route-detail", args=[saved_route.pk])
        )

    refreshed = SavedRoute.objects.get(pk=saved_route.pk)
    assert mocked.call_count == 0
    assert response.status_code == 200
    assert refreshed.fuel_stops[0]["price_per_gallon"] == 2.899
    assert refreshed.total_fuel_cost == Decimal("233.59")
    assert b"$2.8990" in response.content
    assert b"9.9990" not in response.content


@pytest.mark.django_db
def test_recalculation_creates_new_version_with_current_database_prices(
    admin_client,
) -> None:
    station = FuelStation.objects.create(
        external_id="52367",
        name="52367 DOSWELL TRUCK STOP",
        city="Doswell",
        state="VA",
        retail_price=Decimal("2.8990"),
    )
    previous = make_saved_route()
    station.retail_price = Decimal("4.2500")
    station.save(update_fields=["retail_price", "updated_at"])

    def fake_plan(*, start, finish):
        assert start == "New York, NY"
        assert finish == "Miami, FL"
        current_price = float(
            FuelStation.objects.get(external_id="52367").retail_price
        )
        result = copy.deepcopy(SAMPLE_RESULT)
        result["stops"][0]["price_per_gallon"] = current_price
        result["stops"][0]["cost"] = 132.06
        result["fuel"]["total_cost"] = 275.76
        return result

    with patch(SERVICE_TARGET, side_effect=fake_plan) as mocked:
        response = admin_client.post(
            reverse("admin:saved-route-recalculate", args=[previous.pk])
        )

    assert response.status_code == 302
    mocked.assert_called_once_with(start="New York, NY", finish="Miami, FL")
    assert SavedRoute.objects.count() == 2

    new_route = SavedRoute.objects.get(previous_version=previous)
    assert response["Location"] == reverse(
        "admin:saved-route-detail", args=[new_route.pk]
    )
    assert new_route.origin_input == previous.origin_input
    assert new_route.destination_input == previous.destination_input
    assert new_route.fuel_stops[0]["price_per_gallon"] == 4.25
    assert new_route.total_fuel_cost == Decimal("275.76")

    previous.refresh_from_db()
    assert previous.fuel_stops[0]["price_per_gallon"] == 2.899
    assert previous.total_fuel_cost == Decimal("233.59")
    assert previous.previous_version is None


@pytest.mark.django_db
def test_recalculation_parses_original_coordinate_inputs(admin_client) -> None:
    previous = make_saved_route(
        origin_input="40.7128, -74.0060",
        destination_input="[25.7617, -80.1918]",
    )

    with patch(
        SERVICE_TARGET, return_value=copy.deepcopy(SAMPLE_RESULT)
    ) as mocked:
        response = admin_client.post(
            reverse("admin:saved-route-recalculate", args=[previous.pk])
        )

    assert response.status_code == 302
    mocked.assert_called_once_with(
        start=(40.7128, -74.0060),
        finish=(25.7617, -80.1918),
    )
    assert SavedRoute.objects.get(previous_version=previous).origin_input == (
        "40.7128, -74.0060"
    )


@pytest.mark.django_db
def test_recalculation_requires_post_and_preserves_previous_on_error(admin_client) -> None:
    previous = make_saved_route()
    recalculate_url = reverse("admin:saved-route-recalculate", args=[previous.pk])

    with patch(SERVICE_TARGET) as mocked:
        get_response = admin_client.get(recalculate_url)
    assert get_response.status_code == 405
    mocked.assert_not_called()

    with patch(
        SERVICE_TARGET,
        side_effect=ExternalAPIError("upstream service unavailable"),
    ):
        response = admin_client.post(recalculate_url, follow=True)

    assert response.status_code == 200
    assert b"upstream service unavailable" in response.content
    assert SavedRoute.objects.count() == 1
    previous.refresh_from_db()
    assert previous.total_fuel_cost == Decimal("233.59")


@pytest.mark.django_db
def test_saved_route_delete_requires_post(admin_client) -> None:
    saved_route = make_saved_route()
    delete_url = reverse("admin:saved-route-delete", args=[saved_route.pk])

    get_response = admin_client.get(delete_url)
    assert get_response.status_code == 405

    response = admin_client.post(delete_url)
    assert response.status_code == 302
    assert response["Location"] == reverse("admin:routing_savedroute_changelist")
    assert SavedRoute.objects.filter(pk=saved_route.pk).exists() is False


@pytest.mark.django_db
def test_saved_route_pages_require_authentication(client) -> None:
    saved_route = make_saved_route()

    detail_response = client.get(
        reverse("admin:saved-route-detail", args=[saved_route.pk])
    )
    list_response = client.get(reverse("admin:routing_savedroute_changelist"))
    recalculate_response = client.post(
        reverse("admin:saved-route-recalculate", args=[saved_route.pk])
    )

    assert detail_response.status_code == 302
    assert "/admin/login/" in detail_response["Location"]
    assert list_response.status_code == 302
    assert "/admin/login/" in list_response["Location"]
    assert recalculate_response.status_code == 302
    assert SavedRoute.objects.count() == 1


@pytest.mark.django_db
def test_saved_route_pages_require_staff_permission(client) -> None:
    saved_route = make_saved_route()
    user = User.objects.create_user("regular", password="test-pass")
    client.force_login(user)

    detail_response = client.get(
        reverse("admin:saved-route-detail", args=[saved_route.pk])
    )
    with patch(SERVICE_TARGET) as mocked:
        recalculate_response = client.post(
            reverse("admin:saved-route-recalculate", args=[saved_route.pk])
        )

    assert detail_response.status_code == 302
    assert recalculate_response.status_code == 302
    mocked.assert_not_called()
    assert SavedRoute.objects.count() == 1


@pytest.mark.django_db
def test_recalculation_and_delete_csrf_protection_is_enabled() -> None:
    saved_route = make_saved_route()
    user = User.objects.create_superuser("admin", "admin@example.com", "test-pass")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)

    with patch(SERVICE_TARGET) as mocked:
        recalculate_response = client.post(
            reverse("admin:saved-route-recalculate", args=[saved_route.pk])
        )
    delete_response = client.post(
        reverse("admin:saved-route-delete", args=[saved_route.pk])
    )

    assert recalculate_response.status_code == 403
    assert delete_response.status_code == 403
    mocked.assert_not_called()
    assert SavedRoute.objects.count() == 1

