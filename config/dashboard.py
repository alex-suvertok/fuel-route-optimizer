from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http import HttpRequest

from fuel_stations.models import FuelStation


def _csv_record_count(path: Path) -> int | None:
    """Count source rows without parsing prices; return None if unavailable."""
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            next(reader, None)  # header
            return sum(1 for row in reader if row)
    except (OSError, UnicodeDecodeError, csv.Error):
        return None


def dashboard_callback(request: HttpRequest, context: dict[str, Any]) -> dict[str, Any]:
    csv_path = Path(settings.BASE_DIR) / "data" / "fuel-prices.csv"
    context.update(
        {
            "total_stations": FuelStation.objects.count(),
            "unique_opis_ids": FuelStation.objects.values("external_id").distinct().count(),
            "csv_records": _csv_record_count(csv_path),
            "csv_path": csv_path.name,
        }
    )
    return context
