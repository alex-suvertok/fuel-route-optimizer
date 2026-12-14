from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.cache import cache

from .http import ExternalAPIError, HttpClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GeocodedLocation:
    query: str
    latitude: float
    longitude: float
    display_name: str


class NominatimClient:
    BASE_URL = "https://nominatim.openstreetmap.org/search"

    def __init__(self, http_client: HttpClient | None = None, *, cache_ttl_seconds: int | None = None) -> None:
        self.http = http_client or HttpClient()
        self.cache_ttl_seconds = (
            settings.GEOCODE_CACHE_TTL_SECONDS if cache_ttl_seconds is None else cache_ttl_seconds
        )

    def geocode_us(self, query: str) -> GeocodedLocation:
        normalized = " ".join(query.strip().split())
        if not normalized:
            raise ValueError("Location query must not be empty")

        digest = hashlib.sha256(normalized.lower().encode("utf-8")).hexdigest()[:32]
        cache_key = f"geocode:us:{digest}"
        cached = cache.get(cache_key)
        if isinstance(cached, dict):
            _inc_metric("geocode_cache_hits")
            logger.info("nominatim cache hit", extra={"query": normalized})
            return GeocodedLocation(**cached)

        _inc_metric("geocode_cache_misses")
        _inc_metric("geocode_requests")
        logger.info("nominatim request", extra={"query": normalized})

        params = {
            "q": normalized,
            "format": "jsonv2",
            "limit": 1,
            "countrycodes": "us",
            "addressdetails": 0,
        }
        payload = self.http.get_json(self.BASE_URL, params=params)
        location = self._parse_response(normalized, payload)
        cache.set(cache_key, location.__dict__, self.cache_ttl_seconds)
        return location

    def _parse_response(self, query: str, payload: Any) -> GeocodedLocation:
        if not isinstance(payload, list) or not payload:
            raise ExternalAPIError(f"No geocoding results for: {query}")
        first = payload[0]
        if not isinstance(first, dict):
            raise ExternalAPIError("Invalid geocoding response shape")
        try:
            lat = float(first["lat"])
            lon = float(first["lon"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ExternalAPIError("Geocoding response missing lat/lon") from exc
        display_name = str(first.get("display_name") or query)
        return GeocodedLocation(query=query, latitude=lat, longitude=lon, display_name=display_name)


def _inc_metric(name: str) -> None:
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", None)
    if isinstance(metrics, dict) and name in metrics:
        metrics[name] = int(metrics[name]) + 1
