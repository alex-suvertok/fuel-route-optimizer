from __future__ import annotations

from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from fuel_stations.models import FuelStation
from fuel_stations.services import average_price, import_fuel_stations_from_csv


HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price"


def _csv(*rows: str) -> str:
    return "\n".join([HEADER, *rows]) + "\n"


def _write_csv(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


CSV_CONTENT = _csv(
    "1001,Alpha Fuel,1 Main St,Austin,TX,123,3.499",
    "1002,Bravo Fuel,2 Oak Ave,Oklahoma City,OK,456,3.299",
)

CSV_CONTENT_UPDATED = _csv(
    "1001,Alpha Fuel Updated,1 Main St,Austin,TX,123,3.599",
    "1002,Bravo Fuel,2 Oak Ave,Oklahoma City,OK,456,3.299",
    "1003,Charlie Fuel,3 Pine Rd,Wichita,KS,789,3.199",
)


def test_average_price_uses_decimal_arithmetic() -> None:
    assert average_price([Decimal("0.1"), Decimal("0.2")]) == Decimal("0.15")
    assert average_price([Decimal("3.499"), Decimal("3.499")]) == Decimal("3.499")


@pytest.mark.django_db
def test_import_single_row_reports_counts(tmp_path: Path) -> None:
    csv_path = _write_csv(tmp_path, "single.csv", CSV_CONTENT.splitlines()[0] + "\n" + CSV_CONTENT.splitlines()[1] + "\n")

    result = import_fuel_stations_from_csv(csv_path)

    assert result.total_csv_rows == 1
    assert result.unique_opis_ids == 1
    assert result.duplicate_opis_ids == 0
    assert result.different_price_opis_ids == 0
    assert result.aggregated_records == 0
    assert result.duplicate_rows_collapsed == 0
    assert result.created == 1
    assert result.updated == 0
    assert result.skipped == 0
    assert FuelStation.objects.count() == 1
    assert str(FuelStation.objects.get(external_id="1001").retail_price) == "3.4990"


@pytest.mark.django_db
def test_import_identical_duplicate_prices_remain_unchanged(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "identical.csv",
        _csv(
            "1001,Alpha Fuel,1 Main St,Austin,TX,123,3.499",
            "1001,Alpha Fuel,1 Main St,Austin,TX,123,3.499",
            "1001,Alpha Fuel,1 Main St,Austin,TX,123,3.499",
        ),
    )

    result = import_fuel_stations_from_csv(csv_path)

    assert result.total_csv_rows == 3
    assert result.unique_opis_ids == 1
    assert result.duplicate_opis_ids == 1
    assert result.different_price_opis_ids == 0
    assert result.aggregated_records == 3
    assert result.duplicate_rows_collapsed == 2
    assert result.created == 1
    assert FuelStation.objects.count() == 1
    assert str(FuelStation.objects.get(external_id="1001").retail_price) == "3.4990"


@pytest.mark.django_db
def test_import_different_prices_stores_decimal_mean(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "different.csv",
        _csv(
            "2001,Mean Fuel,1 Main St,Austin,TX,111,3.10",
            "2001,Mean Fuel,1 Main St,Austin,TX,111,3.20",
            "2001,Mean Fuel,1 Main St,Austin,TX,111,3.30",
            "2002,Single Fuel,2 Oak Ave,Dallas,TX,222,4.00",
        ),
    )

    result = import_fuel_stations_from_csv(csv_path)

    assert result.total_csv_rows == 4
    assert result.unique_opis_ids == 2
    assert result.duplicate_opis_ids == 1
    assert result.different_price_opis_ids == 1
    assert result.aggregated_records == 3
    assert result.duplicate_rows_collapsed == 2
    assert result.created == 2
    assert FuelStation.objects.count() == 2
    assert str(FuelStation.objects.get(external_id="2001").retail_price) == "3.2000"
    assert str(FuelStation.objects.get(external_id="2002").retail_price) == "4.0000"


@pytest.mark.django_db
def test_duplicate_group_preserves_last_row_fields_and_averages_price(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "fields.csv",
        _csv(
            "3001,First Fuel,1 First St,Austin,TX,111,3.000",
            "3001,Second Fuel,2 Second St,Dallas,TX,222,5.000",
        ),
    )

    import_fuel_stations_from_csv(csv_path)

    station = FuelStation.objects.get(external_id="3001")
    assert station.name == "Second Fuel"
    assert station.address == "2 Second St"
    assert station.city == "Dallas"
    assert station.state == "TX"
    assert station.rack_id == "222"
    assert str(station.retail_price) == "4.0000"


@pytest.mark.django_db
def test_import_creates_exactly_one_object_per_opis_id(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "unique.csv",
        _csv(
            "4001,Alpha Fuel,1 Main St,Austin,TX,111,3.000",
            "4001,Alpha Fuel,1 Main St,Austin,TX,111,4.000",
            "4002,Bravo Fuel,2 Oak Ave,Dallas,TX,222,3.500",
            "4002,Bravo Fuel,2 Oak Ave,Dallas,TX,222,3.500",
            "4003,Charlie Fuel,3 Pine Rd,Wichita,KS,333,2.750",
        ),
    )

    result = import_fuel_stations_from_csv(csv_path)

    assert result.total_csv_rows == 5
    assert result.unique_opis_ids == 3
    assert result.created == 3
    assert FuelStation.objects.count() == 3
    assert set(FuelStation.objects.values_list("external_id", flat=True)) == {
        "4001",
        "4002",
        "4003",
    }


@pytest.mark.django_db
def test_repeated_import_with_duplicates_does_not_create_duplicates(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "repeat.csv",
        _csv(
            "5001,Alpha Fuel,1 Main St,Austin,TX,111,3.000",
            "5001,Alpha Fuel,1 Main St,Austin,TX,111,4.000",
        ),
    )

    first = import_fuel_stations_from_csv(csv_path)
    second = import_fuel_stations_from_csv(csv_path)

    assert first.created == 1
    assert first.updated == 0
    assert second.created == 0
    assert second.updated == 1
    assert second.total_csv_rows == 2
    assert second.unique_opis_ids == 1
    assert FuelStation.objects.count() == 1
    assert str(FuelStation.objects.get(external_id="5001").retail_price) == "3.5000"


@pytest.mark.django_db
def test_invalid_rows_and_dry_run_behaviour(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "invalid.csv",
        _csv(
            "6001,Valid Fuel,1 Main St,Austin,TX,123,3.499",
            "6002,,2 Oak Ave,Boston,MA,456,3.299",
            "6003,Bad Price Fuel,3 Pine Rd,Chicago,IL,789,not-a-price",
        ),
    )

    dry_run = import_fuel_stations_from_csv(csv_path, dry_run=True)

    assert dry_run.total_csv_rows == 3
    assert dry_run.unique_opis_ids == 1
    assert dry_run.skipped == 2
    assert dry_run.created == 1
    assert dry_run.updated == 0
    assert len(dry_run.errors) == 2
    assert "Line 3" in dry_run.errors[0]
    assert "Line 4" in dry_run.errors[1]
    assert FuelStation.objects.count() == 0

    imported = import_fuel_stations_from_csv(csv_path)

    assert imported.total_csv_rows == 3
    assert imported.unique_opis_ids == 1
    assert imported.skipped == 2
    assert imported.created == 1
    assert FuelStation.objects.count() == 1
    assert str(FuelStation.objects.get(external_id="6001").retail_price) == "3.4990"


@pytest.mark.django_db
def test_management_command_prints_aggregation_summary(tmp_path: Path) -> None:
    csv_path = _write_csv(
        tmp_path,
        "summary.csv",
        _csv(
            "7001,Alpha Fuel,1 Main St,Austin,TX,111,3.000",
            "7001,Alpha Fuel,1 Main St,Austin,TX,111,5.000",
            "7002,Bravo Fuel,2 Oak Ave,Dallas,TX,222,4.000",
        ),
    )
    output = StringIO()

    call_command("import_fuel_stations", str(csv_path), stdout=output)

    text = output.getvalue()
    for expected in (
        "total csv rows: 3",
        "unique opis ids: 2",
        "ids with duplicate rows: 1",
        "ids with different prices: 1",
        "records aggregated: 2",
        "duplicate rows collapsed: 1",
        "created: 2",
        "updated: 0",
        "skipped: 0",
    ):
        assert expected in text


@pytest.mark.django_db
def test_import_fuel_stations_is_idempotent_and_updates(tmp_path: Path) -> None:
    csv_path = tmp_path / "stations.csv"
    csv_path.write_text(CSV_CONTENT, encoding="utf-8")

    call_command("import_fuel_stations", str(csv_path))
    assert FuelStation.objects.count() == 2

    first = FuelStation.objects.get(external_id="1001")
    assert first.name == "Alpha Fuel"
    assert str(first.retail_price) == "3.4990"

    # Re-import same file: should not create duplicates
    call_command("import_fuel_stations", str(csv_path))
    assert FuelStation.objects.count() == 2

    # Import updated file: should update existing and add new
    csv_path.write_text(CSV_CONTENT_UPDATED, encoding="utf-8")
    call_command("import_fuel_stations", str(csv_path))
    assert FuelStation.objects.count() == 3

    updated = FuelStation.objects.get(external_id="1001")
    assert updated.name == "Alpha Fuel Updated"
    assert str(updated.retail_price) == "3.5990"

    added = FuelStation.objects.get(external_id="1003")
    assert added.city == "Wichita"
    assert added.state == "KS"
