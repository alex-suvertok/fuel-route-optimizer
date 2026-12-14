"""Manual live smoke test for the real external APIs.

This script is intentionally NOT part of pytest. It calls Nominatim, OSRM and
the configured station discovery provider (Geoapify by default when
GEOAPIFY_API_KEY is set, otherwise Overpass) over the network and imports no
fake data. Run it only when you want to verify live upstream availability.

Example:
    python scripts/e2e_live.py "New York, NY" "Miami, FL"
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from routing.clients.http import ExternalAPIError  # noqa: E402
from routing.services import RoutePlanningError, RoutePlanningService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", nargs="?", default="New York, NY")
    parser.add_argument("finish", nargs="?", default="Miami, FL")
    args = parser.parse_args()

    service = RoutePlanningService()
    try:
        result = service.plan_route_with_fuel(args.start, args.finish)
    except ExternalAPIError as exc:
        print(json.dumps({"status": "upstream_error", "error": str(exc)}, indent=2))
        return 2
    except RoutePlanningError as exc:
        print(json.dumps({"status": "planning_error", "error": str(exc)}, indent=2))
        return 3

    print(json.dumps({"status": "ok", "result": result}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
