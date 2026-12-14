from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any


class FuelOptimizationError(ValueError):
    """Raised when a route cannot be completed under fuel/range constraints."""


@dataclass(frozen=True)
class RouteStationInput:
    """A candidate station with known route position and CSV-backed price."""

    station_id: str | int
    name: str
    latitude: float
    longitude: float
    route_distance_miles: float
    price_per_gallon: Decimal
    city: str = ""
    state: str = ""
    external_id: str = ""
    osm_id: int | None = None


@dataclass(frozen=True)
class FuelStop:
    station_id: str | int
    name: str
    latitude: float
    longitude: float
    route_distance_miles: float
    price_per_gallon: Decimal
    gallons_purchased: Decimal
    cost: Decimal
    city: str = ""
    state: str = ""
    external_id: str = ""


@dataclass(frozen=True)
class FuelPlan:
    initial_gallons: Decimal
    capacity_gallons: Decimal
    mpg: Decimal
    total_gallons_purchased: Decimal
    total_cost: Decimal
    remaining_gallons: Decimal
    stops: list[FuelStop]


MONEY_Q = Decimal("0.01")
GALLON_Q = Decimal("0.001")
EPS = Decimal("0.0001")


def _q_money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_Q, rounding=ROUND_HALF_UP)


def _q_gal(value: Decimal) -> Decimal:
    return value.quantize(GALLON_Q, rounding=ROUND_HALF_UP)


def _q_gal_up(value: Decimal) -> Decimal:
    return value.quantize(GALLON_Q, rounding=ROUND_CEILING)


def _to_decimal(value: Any, *, field: str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except Exception as exc:
        raise FuelOptimizationError(f"Invalid numeric value for {field}: {value!r}") from exc


def optimize_fuel_stops(
    stations: list[RouteStationInput],
    *,
    total_route_miles: float | Decimal,
    max_range_miles: float | Decimal = 500,
    mpg: float | Decimal = 10,
    tank_capacity_gallons: float | Decimal = 50,
    initial_gallons: float | Decimal = 50,
) -> FuelPlan:
    """Compute a minimum-cost fuel plan for a fixed route using greedy lookahead.

    The algorithm is globally optimal under the fixed-route assumptions: at each station it
    (a) buys just enough to reach the nearest strictly cheaper station reachable on a full
    tank, or (b) when no cheaper station is reachable, buys only what is needed (or fills
    the tank) and continues at the cheapest reachable station. This is the standard optimal
    greedy exchange argument for the fixed-route fuel-stop problem.

    Rules enforced:
    - Initial fuel cost is excluded; only purchases at stations are charged.
    - No leg exceeds max_range_miles (500 by default).
    - Tank never exceeds tank_capacity_gallons (50 by default).
    - Never buy more fuel than needed.
    - Raise FuelOptimizationError if the route cannot be completed.
    """
    total = _to_decimal(total_route_miles, field="total_route_miles")
    max_range = _to_decimal(max_range_miles, field="max_range_miles")
    mpg_d = _to_decimal(mpg, field="mpg")
    capacity = _to_decimal(tank_capacity_gallons, field="tank_capacity_gallons")
    initial = _to_decimal(initial_gallons, field="initial_gallons")
    fuel = initial

    if total < 0:
        raise FuelOptimizationError("total_route_miles must be >= 0")
    if mpg_d <= 0:
        raise FuelOptimizationError("mpg must be > 0")
    if capacity <= 0:
        raise FuelOptimizationError("tank_capacity_gallons must be > 0")
    if fuel < 0 or fuel > capacity:
        raise FuelOptimizationError("initial_gallons must be between 0 and tank capacity")
    if max_range <= 0:
        raise FuelOptimizationError("max_range_miles must be > 0")

    # Effective reachable distance on a full tank (respects both mpg/capacity and max range).
    full_tank_range = min(capacity * mpg_d, max_range)
    cleaned = _prepare_stations(stations, total=total)

    stops: list[FuelStop] = []
    total_cost = Decimal("0")
    total_gallons = Decimal("0")
    pos = Decimal("0")
    current_idx: int | None = None  # None means at start (no purchase possible)

    for _ in range(max(10, len(cleaned) * 4)):
        if _can_reach(pos, fuel, total, mpg_d, max_range):
            break

        full_reachable = _reachable_station_indexes(cleaned, pos=pos, range_miles=full_tank_range)
        if not full_reachable and current_idx is None:
            raise FuelOptimizationError(
                f"Cannot complete route: no reachable fuel station from mile {float(pos):.2f} "
                f"with a full tank."
            )

        if current_idx is None:
            # Start with free full tank: buy at the cheapest station reachable on that tank.
            target_idx = min(
                full_reachable,
                key=lambda i: (cleaned[i].price_per_gallon, cleaned[i].route_distance_miles),
            )
            target = cleaned[target_idx]
            _drive_to(target.route_distance_miles, pos, fuel * mpg_d, max_range, "start")
            fuel = max(Decimal("0"), fuel - (target.route_distance_miles - pos) / mpg_d)
            pos = target.route_distance_miles
            current_idx = target_idx
            continue

        current = cleaned[current_idx]
        if current.price_per_gallon <= 0:
            raise FuelOptimizationError(f"Invalid fuel price at station {current.name}: {current.price_per_gallon}")

        # Look ahead over stations reachable with a FULL tank from here (not just current fuel).
        cheaper_idx = _nearest_cheaper_reachable(
            cleaned, full_reachable, current_price=current.price_per_gallon
        )
        if cheaper_idx is not None:
            needed = (cleaned[cheaper_idx].route_distance_miles - pos) / mpg_d - fuel
        else:
            needed_to_end = (total - pos) / mpg_d - fuel
            needed = min(capacity - fuel, max(Decimal("0"), needed_to_end))
            if pos + full_tank_range < total:
                needed = capacity - fuel

        if needed > EPS:
            buy = _q_gal_up(max(Decimal("0"), min(needed, capacity - fuel)))
            if fuel + buy > capacity + EPS:
                buy = max(Decimal("0"), _q_gal(capacity - fuel))
            if buy > EPS:
                cost = _q_money(buy * current.price_per_gallon)
                stops.append(
                    FuelStop(
                        station_id=current.station_id,
                        name=current.name,
                        latitude=current.latitude,
                        longitude=current.longitude,
                        route_distance_miles=current.route_distance_miles,
                        price_per_gallon=current.price_per_gallon,
                        gallons_purchased=buy,
                        cost=cost,
                        city=current.city,
                        state=current.state,
                        external_id=current.external_id,
                    )
                )
                # Accumulate exactly the rounded values returned to callers.
                total_gallons += buy
                total_cost += cost
                fuel += buy

        if _can_reach(pos, fuel, total, mpg_d, max_range):
            break

        reachable_after = _reachable_station_indexes(
            cleaned,
            pos=pos,
            range_miles=min(fuel * mpg_d, max_range),
        )
        if not reachable_after:
            raise FuelOptimizationError(
                f"Cannot complete route: no reachable fuel station after stop at mile {float(pos):.2f}."
            )

        if cheaper_idx is not None and cheaper_idx in reachable_after:
            next_idx = cheaper_idx
        else:
            next_idx = min(
                reachable_after,
                key=lambda i: (cleaned[i].price_per_gallon, cleaned[i].route_distance_miles),
            )

        next_station = cleaned[next_idx]
        _drive_to(next_station.route_distance_miles, pos, fuel * mpg_d, max_range, current.name)
        fuel = max(Decimal("0"), fuel - (next_station.route_distance_miles - pos) / mpg_d)
        pos = next_station.route_distance_miles
        current_idx = next_idx

    if not _can_reach(pos, fuel, total, mpg_d, max_range):
        raise FuelOptimizationError("Cannot complete route with available stations and range constraints.")

    remaining = max(Decimal("0"), fuel - (total - pos) / mpg_d)
    return FuelPlan(
        initial_gallons=_q_gal(initial),
        capacity_gallons=_q_gal(capacity),
        mpg=_q_gal(mpg_d),
        total_gallons_purchased=_q_gal(total_gallons),
        total_cost=_q_money(total_cost),
        remaining_gallons=_q_gal(remaining),
        stops=stops,
    )


def _drive_to(target: Decimal, pos: Decimal, reachable_miles: Decimal, max_range: Decimal, label: str) -> bool:
    if target < pos - EPS:
        raise FuelOptimizationError(f"Internal error: {label} target is behind current position")
    if target - pos > min(reachable_miles, max_range) + EPS:
        raise FuelOptimizationError(
            f"Cannot complete route: leg from {label} at mile {float(pos):.2f} to mile "
            f"{float(target):.2f} exceeds reachable range."
        )
    return True


def _prepare_stations(stations: list[RouteStationInput], *, total: Decimal) -> list[RouteStationInput]:
    cleaned: list[RouteStationInput] = []
    for s in stations:
        try:
            price = _to_decimal(s.price_per_gallon, field="price_per_gallon")
        except FuelOptimizationError as exc:
            raise FuelOptimizationError(f"Invalid fuel price for station {s.name!r}: {s.price_per_gallon!r}") from exc
        if price <= 0:
            raise FuelOptimizationError(f"Invalid fuel price for station {s.name!r}: {price}")
        dist = _to_decimal(s.route_distance_miles, field="route_distance_miles")
        if dist < -EPS or dist > total + Decimal("0.1"):
            continue
        if dist <= EPS or dist >= total - EPS:
            continue
        cleaned.append(
            RouteStationInput(
                station_id=s.station_id,
                name=s.name,
                latitude=s.latitude,
                longitude=s.longitude,
                route_distance_miles=dist,
                price_per_gallon=price,
                city=s.city,
                state=s.state,
                external_id=s.external_id,
                osm_id=s.osm_id,
            )
        )

    cleaned.sort(key=lambda x: (x.route_distance_miles, x.price_per_gallon, str(x.station_id)))

    deduped: list[RouteStationInput] = []
    for s in cleaned:
        if not deduped:
            deduped.append(s)
            continue
        prev = deduped[-1]
        if abs(s.route_distance_miles - prev.route_distance_miles) <= Decimal("0.1"):
            if s.price_per_gallon < prev.price_per_gallon:
                deduped[-1] = s
            continue
        deduped.append(s)
    return deduped


def _can_reach(pos: Decimal, fuel: Decimal, target: Decimal, mpg: Decimal, max_range: Decimal) -> bool:
    return pos + min(fuel * mpg, max_range) >= target - EPS


def _reachable_station_indexes(
    stations: list[RouteStationInput], *, pos: Decimal, range_miles: Decimal
) -> list[int]:
    max_reach = pos + range_miles
    return [
        i
        for i, s in enumerate(stations)
        if s.route_distance_miles > pos + EPS and s.route_distance_miles <= max_reach + EPS
    ]


def _nearest_cheaper_reachable(
    stations: list[RouteStationInput], reachable_indexes: list[int], *, current_price: Decimal
) -> int | None:
    for idx in reachable_indexes:
        if stations[idx].price_per_gallon < current_price:
            return idx
    return None
