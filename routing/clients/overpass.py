from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.core.cache import cache

from .http import ExternalAPIError, HttpClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DiscoveredStation:
    osm_type: str
    osm_id: int
    name: str
    city: str
    state: str
    latitude: float
    longitude: float
    tags: dict[str, str]


class OverpassClient:
    BASE_URL = "https://overpass-api.de/api/interpreter"

    def __init__(self, http_client: HttpClient | None = None, *, cache_ttl_seconds: int | None = None) -> None:
        # Overpass can be slower than other APIs.
        self.http = http_client or HttpClient(timeout_seconds=25.0)
        self.cache_ttl_seconds = (
            settings.OVERPASS_CACHE_TTL_SECONDS if cache_ttl_seconds is None else cache_ttl_seconds
        )

    def find_fuel_stations_along_route(
        self,
        route_coordinates_lon_lat: list[list[float]],
        *,
        radius_meters: int = 5000,
        max_sample_points: int = 60,
    ) -> list[DiscoveredStation]:
        if not route_coordinates_lon_lat:
            raise ValueError("Route coordinates are required")

        sampled = sample_route_coordinates(route_coordinates_lon_lat, max_points=max_sample_points)
        cache_key = self._cache_key(sampled, radius_meters)
        cached = cache.get(cache_key)
        if isinstance(cached, list):
            _inc_metric("overpass_cache_hits")
            logger.info("overpass cache hit", extra={"points": len(sampled), "radius_m": radius_meters})
            return [DiscoveredStation(**item) for item in cached]

        _inc_metric("overpass_cache_misses")
        _inc_metric("overpass_requests")
        logger.info("overpass request", extra={"points": len(sampled), "radius_m": radius_meters})

        query = self._build_query(sampled, radius_meters=radius_meters)
        payload = self.http.post_form_json(self.BASE_URL, data={"data": query})
        stations = self._parse_response(payload)
        cache.set(cache_key, [s.__dict__ for s in stations], self.cache_ttl_seconds)
        return stations

    def _cache_key(self, sampled: list[tuple[float, float]], radius_meters: int) -> str:
        raw = json.dumps({"r": radius_meters, "pts": [[round(lat, 4), round(lon, 4)] for lat, lon in sampled]})
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return f"overpass:fuel:{digest}"

    def _build_query(self, sampled_lat_lon: list[tuple[float, float]], *, radius_meters: int) -> str:
        # Single request with union of around filters over sampled route points.
        parts: list[str] = []
        for lat, lon in sampled_lat_lon:
            parts.append(f'nwr(around:{radius_meters},{lat:.5f},{lon:.5f})["amenity"="fuel"];')
        union = "\n".join(parts)
        return f"""
[out:json][timeout:25];
(
{union}
);
out center tags;
""".strip()

    def _parse_response(self, payload: Any) -> list[DiscoveredStation]:
        if not isinstance(payload, dict):
            raise ExternalAPIError("Invalid Overpass response shape")
        # Some Overpass instances return HTTP 200 with an error/remark field.
        error = payload.get("error") or payload.get("remark")
        if error:
            raise ExternalAPIError(f"Overpass error: {error}")
        elements = payload.get("elements")
        if not isinstance(elements, list):
            raise ExternalAPIError("Overpass response missing elements")

        stations: list[DiscoveredStation] = []
        seen: set[tuple[str, int]] = set()
        for el in elements:
            if not isinstance(el, dict):
                continue
            osm_type = str(el.get("type") or "")
            osm_id = el.get("id")
            if osm_type not in {"node", "way", "relation"} or not isinstance(osm_id, int):
                continue
            key = (osm_type, osm_id)
            if key in seen:
                continue
            seen.add(key)

            tags = el.get("tags") or {}
            if not isinstance(tags, dict):
                tags = {}
            tags_str = {str(k): str(v) for k, v in tags.items() if v is not None}

            lat, lon = _extract_lat_lon(el)
            if lat is None or lon is None:
                continue

            # OSM uses addr:* tags; state may be full name or code. Keep raw; matching normalizes.
            name = tags_str.get("name") or tags_str.get("brand") or ""
            city = (
                tags_str.get("addr:city")
                or tags_str.get("addr:town")
                or tags_str.get("addr:village")
                or tags_str.get("addr:hamlet")
                or ""
            )
            state = tags_str.get("addr:state") or ""
            stations.append(
                DiscoveredStation(
                    osm_type=osm_type,
                    osm_id=osm_id,
                    name=name,
                    city=city,
                    state=state,
                    latitude=lat,
                    longitude=lon,
                    tags=tags_str,
                )
            )
        return stations


def _inc_metric(name: str) -> None:
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", None)
    if isinstance(metrics, dict) and name in metrics:
        metrics[name] = int(metrics[name]) + 1


def _extract_lat_lon(element: dict[str, Any]) -> tuple[float | None, float | None]:
    if "lat" in element and "lon" in element:
        try:
            return float(element["lat"]), float(element["lon"])
        except (TypeError, ValueError):
            return None, None
    center = element.get("center")
    if isinstance(center, dict) and "lat" in center and "lon" in center:
        try:
            return float(center["lat"]), float(center["lon"])
        except (TypeError, ValueError):
            return None, None
    return None, None


def sample_route_coordinates(
    coordinates_lon_lat: list[list[float]],
    *,
    max_points: int = 60,
) -> list[tuple[float, float]]:
    """Sample route coordinates to keep Overpass queries bounded.

    Returns list of (lat, lon) tuples.
    """
    if not coordinates_lon_lat:
        return []
    if max_points < 2:
        max_points = 2

    # Always include endpoints; sample evenly across the route.
    total = len(coordinates_lon_lat)
    if total <= max_points:
        indexes = list(range(total))
    else:
        step = (total - 1) / (max_points - 1)
        indexes = sorted({min(total - 1, int(round(i * step))) for i in range(max_points)})
        # ensure endpoints present
        if 0 not in indexes:
            indexes.insert(0, 0)
        if (total - 1) not in indexes:
            indexes.append(total - 1)

    sampled: list[tuple[float, float]] = []
    seen: set[tuple[float, float]] = set()
    for idx in indexes:
        point = coordinates_lon_lat[idx]
        if not isinstance(point, list) or len(point) < 2:
            continue
        lon, lat = float(point[0]), float(point[1])
        key = (round(lat, 5), round(lon, 5))
        if key in seen:
            continue
        seen.add(key)
        sampled.append((lat, lon))
    return sampled
