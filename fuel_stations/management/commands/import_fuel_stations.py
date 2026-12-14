from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from fuel_stations.services import import_fuel_stations_from_csv


class Command(BaseCommand):
    help = (
        "Import fuel stations from a CSV file (one station per OPIS Truckstop ID; "
        "duplicate prices are averaged)."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("csv_path", type=str, help="Path to the fuel stations CSV file")
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Parse and validate without writing to the database",
        )

    def handle(self, *args, **options) -> None:
        csv_path: str = options["csv_path"]
        dry_run: bool = options["dry_run"]

        try:
            result = import_fuel_stations_from_csv(csv_path, dry_run=dry_run)
        except FileNotFoundError as exc:
            raise CommandError(str(exc)) from exc
        except Exception as exc:  # pragma: no cover - defensive
            raise CommandError(f"Import failed: {exc}") from exc

        mode = "DRY RUN" if dry_run else "IMPORT"
        self.stdout.write(self.style.SUCCESS(f"[{mode}] Fuel stations import complete"))
        self.stdout.write(f"  total csv rows: {result.total_csv_rows}")
        self.stdout.write(f"  unique opis ids: {result.unique_opis_ids}")
        self.stdout.write(f"  ids with duplicate rows: {result.duplicate_opis_ids}")
        self.stdout.write(f"  ids with different prices: {result.different_price_opis_ids}")
        self.stdout.write(f"  records aggregated: {result.aggregated_records}")
        self.stdout.write(f"  duplicate rows collapsed: {result.duplicate_rows_collapsed}")
        self.stdout.write(f"  created: {result.created}")
        self.stdout.write(f"  updated: {result.updated}")
        self.stdout.write(f"  skipped: {result.skipped}")
        if result.errors:
            self.stdout.write(self.style.WARNING(f"  errors: {len(result.errors)} (showing up to 10)"))
            for err in result.errors[:10]:
                self.stdout.write(f"    - {err}")
