from __future__ import annotations

from typing import Any, Protocol

from django.conf import settings

from .clients.geoapify import GeoapifyPlacesClient
from .clients.http import ExternalAPIError
from .clients.overpass import DiscoveredStation, OverpassClient


class StationFinder(Protocol):
    """Minimal interface used by RoutePlanningService for station discovery."""

    def find_fuel_stations_along_route(
        self,
        route_coordinates_lon_lat: list[list[float]],
        **kwargs: Any,
    ) -> list[DiscoveredStation]: ...


def build_station_finder() -> StationFinder:
    """Create the configured station discovery provider.

    Selection is explicit rather than an automatic runtime cascade: a failed
    provider should surface as a clear error, not silently make a second set of
    upstream requests.
    """
    provider = str(getattr(settings, "STATION_DISCOVERY_PROVIDER", "overpass")).strip().lower()
    if not provider or provider == "auto":
        api_key = str(getattr(settings, "GEOAPIFY_API_KEY", "")).strip()
        provider = "geoapify" if api_key else "overpass"

    if provider == "geoapify":
        return GeoapifyPlacesClient()
    if provider == "overpass":
        return OverpassClient()
    raise ExternalAPIError(
        f"Unknown STATION_DISCOVERY_PROVIDER '{provider}'; use 'geoapify' or 'overpass'"
    )
