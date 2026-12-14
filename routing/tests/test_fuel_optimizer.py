from __future__ import annotations

from decimal import Decimal

import pytest

from routing.fuel_optimizer import FuelOptimizationError, RouteStationInput, optimize_fuel_stops


def station(mile: float, price: str, name: str = "Station", sid: int | None = None) -> RouteStationInput:
    return RouteStationInput(
        station_id=sid if sid is not None else int(mile),
        name=f"{name} @{mile}",
        latitude=35.0 + mile / 1000.0,
        longitude=-97.0 - mile / 1000.0,
        route_distance_miles=mile,
        price_per_gallon=Decimal(price),
    )


def test_short_route_no_purchase():
    plan = optimize_fuel_stops([], total_route_miles=450)
    assert plan.total_cost == Decimal("0.00")
    assert plan.total_gallons_purchased == Decimal("0.000")
    assert plan.stops == []
    assert plan.remaining_gallons == Decimal("5.000")


def test_destination_exactly_at_max_range_no_purchase():
    plan = optimize_fuel_stops([], total_route_miles=500)
    assert plan.total_cost == Decimal("0.00")
    assert plan.stops == []


def test_one_stop_cheapest_reachable_selected():
    # 600 miles: must stop. Cheapest reachable station selected.
    stations = [station(100, "3.00", "Cheap"), station(100, "4.00", "Expensive")]
    plan = optimize_fuel_stops(stations, total_route_miles=600)
    assert len(plan.stops) == 1
    assert "Cheap" in plan.stops[0].name
    assert plan.stops[0].price_per_gallon == Decimal("3.00")
    assert plan.total_gallons_purchased > 0


def test_avoid_expensive_station_for_cheaper_reachable():
    # 700 miles. Expensive at 250, cheaper at 400 reachable from start.
    stations = [station(250, "5.00", "Expensive"), station(400, "3.00", "Cheaper")]
    plan = optimize_fuel_stops(stations, total_route_miles=700)
    assert all("Expensive" not in s.name for s in plan.stops)
    assert any("Cheaper" in s.name for s in plan.stops)


def test_expensive_selected_when_necessary():
    # Only expensive station at 400 for 900-mile route; must buy there.
    stations = [station(400, "5.00", "Only")]
    plan = optimize_fuel_stops(stations, total_route_miles=900)
    assert len(plan.stops) >= 1
    assert any("Only" in s.name for s in plan.stops)


def test_multiple_stops_capacity_respected():
    # 1600 miles, stations roughly every 350 miles, increasing prices so fill-ups happen.
    stations = [
        station(300, "3.00", "S1"),
        station(650, "3.10", "S2"),
        station(1000, "3.20", "S3"),
        station(1350, "3.30", "S4"),
    ]
    plan = optimize_fuel_stops(stations, total_route_miles=1600)
    assert len(plan.stops) >= 2
    assert plan.total_gallons_purchased <= Decimal("110.001")  # 160 miles/10 MPG - initial 50 gallons
    for stop in plan.stops:
        assert stop.gallons_purchased <= Decimal("50")
        assert stop.gallons_purchased >= Decimal("0")


def test_equal_prices_no_unnecessary_purchase_at_same_price():
    stations = [station(300, "3.00", "A"), station(300, "3.00", "A-dup"), station(600, "3.00", "B")]
    plan = optimize_fuel_stops(stations, total_route_miles=900)
    # Equal prices: should not buy at one equal-price station just to "save" money.
    for s in plan.stops:
        assert s.gallons_purchased >= Decimal("0")
    # At most one stop at the same position due to dedupe
    pos_counts: dict[float, int] = {}
    for s in plan.stops:
        key = float(s.route_distance_miles)
        pos_counts[key] = pos_counts.get(key, 0) + 1
    assert all(v <= 1 for v in pos_counts.values())


def test_duplicate_positions_deduped_keeps_cheaper():
    stations = [
        station(300, "4.00", "Expensive"),
        station(300.01, "3.00", "CheaperDup"),
        station(600, "3.50", "FinalStop"),
    ]
    plan = optimize_fuel_stops(stations, total_route_miles=900)
    assert all("Expensive" not in s.name for s in plan.stops)


def test_insufficient_stations_raises():
    # 1400 miles, only station at 100; after 100 with full tank reach 600, then stuck.
    stations = [station(100, "3.00", "Only")]
    with pytest.raises(FuelOptimizationError, match="Cannot complete route"):
        optimize_fuel_stops(stations, total_route_miles=1400)


def test_no_stations_for_long_route_raises():
    with pytest.raises(FuelOptimizationError, match="Cannot complete route"):
        optimize_fuel_stops([], total_route_miles=501)


def test_missing_and_invalid_prices_raise():
    bad = station(100, "3.00")
    from dataclasses import replace
    bad = replace(bad, price_per_gallon=None)  # type: ignore[arg-type]
    with pytest.raises(FuelOptimizationError, match="Invalid fuel price|Missing fuel price"):
        optimize_fuel_stops([bad], total_route_miles=600)

    zero = station(100, "0.00")
    with pytest.raises(FuelOptimizationError, match="Invalid fuel price"):
        optimize_fuel_stops([zero], total_route_miles=600)


def test_never_exceeds_capacity():
    stations = [station(300, "3.00"), station(500, "3.00"), station(700, "3.00"), station(900, "3.00")]
    plan = optimize_fuel_stops(stations, total_route_miles=1400)
    for stop in plan.stops:
        assert stop.gallons_purchased <= Decimal("50")
    assert all(s.gallons_purchased >= Decimal("0") for s in plan.stops)


def _assert_plan_invariants(plan, total_route_miles: float) -> None:
    """Replay the plan and verify every physical and accounting constraint."""
    total = Decimal(str(total_route_miles))
    pos = Decimal("0")
    fuel = Decimal("50")

    for stop in plan.stops:
        leg = Decimal(str(stop.route_distance_miles)) - pos
        assert Decimal("0") <= leg <= Decimal("500")
        assert leg <= fuel * Decimal("10") + Decimal("0.0001")
        fuel -= leg / Decimal("10")

        assert stop.gallons_purchased >= Decimal("0")
        assert fuel + stop.gallons_purchased <= Decimal("50") + Decimal("0.0001")
        fuel += stop.gallons_purchased
        pos = Decimal(str(stop.route_distance_miles))

    final_leg = total - pos
    assert Decimal("0") <= final_leg <= Decimal("500")
    assert final_leg <= fuel * Decimal("10") + Decimal("0.0001")
    fuel -= final_leg / Decimal("10")
    fuel = max(Decimal("0"), fuel)

    assert abs(plan.remaining_gallons - fuel) <= Decimal("0.002")
    assert plan.total_gallons_purchased == sum((s.gallons_purchased for s in plan.stops), Decimal("0"))
    assert plan.total_cost == sum((s.cost for s in plan.stops), Decimal("0.00"))


def test_plan_invariants_across_multiple_stops() -> None:
    stations = [
        station(300, "3.00", "S1"),
        station(650, "2.50", "S2"),
        station(1000, "3.20", "S3"),
        station(1350, "2.80", "S4"),
    ]
    plan = optimize_fuel_stops(stations, total_route_miles=1600)
    assert plan.stops
    _assert_plan_invariants(plan, 1600)


def test_globally_optimal_full_tank_lookahead_regression() -> None:
    # A cheaper station beyond the current fuel reach must still be considered
    # because it is reachable on a full tank. Previous logic bought too much at
    # mile 218 and cost 54.50 instead of the global optimum 45.00.
    stations = [
        station(218, "2.00", "A"),
        station(483, "2.00", "B"),
        station(588, "2.00", "C"),
        station(623, "1.00", "Cheap"),
    ]
    plan = optimize_fuel_stops(stations, total_route_miles=827)

    assert [s.name.split(" @")[0] for s in plan.stops] == ["A", "Cheap"]
    assert plan.total_gallons_purchased == Decimal("32.700")
    assert plan.total_cost == Decimal("45.00")
    _assert_plan_invariants(plan, 827)


def test_short_route_invariants_no_purchase() -> None:
    plan = optimize_fuel_stops([], total_route_miles=500)
    _assert_plan_invariants(plan, 500)
