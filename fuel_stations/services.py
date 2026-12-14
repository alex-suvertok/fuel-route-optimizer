from __future__ import annotations

import csv
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

from .models import FuelStation


COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "external_id": ("OPIS Truckstop ID", "OPIS TruckstopID", "Truckstop ID", "external_id", "id"),
    "name": ("Truckstop Name", "Name", "name"),
    "address": ("Address", "address"),
    "city": ("City", "city"),
    "state": ("State", "state"),
    "rack_id": ("Rack ID", "RackID", "rack_id"),
    "retail_price": ("Retail Price", "RetailPrice", "Price", "retail_price"),
    "latitude": ("Latitude", "latitude", "lat"),
    "longitude": ("Longitude", "longitude", "lng", "lon"),
}


@dataclass
class ImportResult:
    total_csv_rows: int = 0
    unique_opis_ids: int = 0
    duplicate_opis_ids: int = 0
    different_price_opis_ids: int = 0
    aggregated_records: int = 0
    duplicate_rows_collapsed: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return self.total_csv_rows

    @property
    def ids_with_duplicate_rows(self) -> int:
        return self.duplicate_opis_ids

    @property
    def ids_with_different_prices(self) -> int:
        return self.different_price_opis_ids

    @property
    def records_aggregated(self) -> int:
        return self.aggregated_records


@dataclass
class _StationGroup:
    """Valid CSV rows sharing one OPIS Truckstop ID."""

    external_id: str
    name: str
    address: str
    city: str
    state: str
    rack_id: str
    latitude: Decimal | None
    longitude: Decimal | None
    prices: list[Decimal] = field(default_factory=list)
    row_count: int = 0

    def add(
        self,
        *,
        name: str,
        address: str,
        city: str,
        state: str,
        rack_id: str,
        latitude: Decimal | None,
        longitude: Decimal | None,
        price: Decimal,
    ) -> None:
        # Non-price fields follow the previous importer behaviour: the last
        # valid row wins. Only the price is aggregated across all valid rows.
        self.name = name
        self.address = address
        self.city = city
        self.state = state
        self.rack_id = rack_id
        self.latitude = latitude
        self.longitude = longitude
        self.prices.append(price)
        self.row_count += 1

    def defaults(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "address": self.address,
            "city": self.city,
            "state": self.state,
            "rack_id": self.rack_id,
            "retail_price": average_price(self.prices),
            "latitude": self.latitude,
            "longitude": self.longitude,
        }


def average_price(prices: Iterable[Decimal]) -> Decimal:
    """Return the arithmetic mean using Decimal arithmetic only."""
    values = list(prices)
    if not values:
        raise ValueError("At least one price is required to calculate an average")
    return sum(values, Decimal("0")) / Decimal(len(values))


def _pick(row: dict[str, Any], field: str) -> str:
    for key in COLUMN_ALIASES[field]:
        if key in row and row[key] is not None:
            value = str(row[key]).strip()
            if value != "":
                return value
        # also try case-insensitive match
        lower = key.lower()
        for k, v in row.items():
            if k is not None and k.strip().lower() == lower and v is not None:
                value = str(v).strip()
                if value != "":
                    return value
    return ""


def _parse_price(raw: str) -> Decimal | None:
    if not raw:
        return None
    cleaned = raw.replace("$", "").replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None


def _parse_coord(raw: str) -> Decimal | None:
    if not raw:
        return None
    try:
        return Decimal(raw.strip())
    except (InvalidOperation, ValueError):
        return None


def _normalize_state(value: str) -> str:
    return value.strip().upper()[:2]


def import_fuel_stations_from_csv(path: str | Path, *, dry_run: bool = False) -> ImportResult:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"CSV file not found: {file_path}")

    result = ImportResult()
    groups: dict[str, _StationGroup] = {}

    with file_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader: Iterable[dict[str, Any]] = csv.DictReader(fh)
        for index, row in enumerate(reader, start=2):  # header is line 1
            result.total_csv_rows += 1

            external_id = _pick(row, "external_id")
            name = _pick(row, "name")
            state = _normalize_state(_pick(row, "state"))
            price = _parse_price(_pick(row, "retail_price"))

            if not external_id or not name or not state or price is None:
                result.skipped += 1
                result.errors.append(
                    f"Line {index}: missing required field(s) (external_id/name/state/retail_price)"
                )
                continue

            group = groups.get(external_id)
            if group is None:
                group = _StationGroup(
                    external_id=external_id,
                    name=name,
                    address=_pick(row, "address"),
                    city=_pick(row, "city"),
                    state=state,
                    rack_id=_pick(row, "rack_id"),
                    latitude=_parse_coord(_pick(row, "latitude")),
                    longitude=_parse_coord(_pick(row, "longitude")),
                )
                groups[external_id] = group

            group.add(
                name=name,
                address=_pick(row, "address"),
                city=_pick(row, "city"),
                state=state,
                rack_id=_pick(row, "rack_id"),
                latitude=_parse_coord(_pick(row, "latitude")),
                longitude=_parse_coord(_pick(row, "longitude")),
                price=price,
            )

    result.unique_opis_ids = len(groups)
    result.duplicate_opis_ids = sum(1 for group in groups.values() if group.row_count > 1)
    result.different_price_opis_ids = sum(
        1 for group in groups.values() if len(set(group.prices)) > 1
    )
    result.aggregated_records = sum(
        group.row_count for group in groups.values() if group.row_count > 1
    )
    result.duplicate_rows_collapsed = sum(
        group.row_count - 1 for group in groups.values() if group.row_count > 1
    )

    if dry_run:
        existing_ids = set(FuelStation.objects.values_list("external_id", flat=True))
        for external_id in groups:
            if external_id in existing_ids:
                result.updated += 1
            else:
                result.created += 1
        return result

    for group in groups.values():
        _, created = FuelStation.objects.update_or_create(
            external_id=group.external_id,
            defaults=group.defaults(),
        )
        if created:
            result.created += 1
        else:
            result.updated += 1

    return result
