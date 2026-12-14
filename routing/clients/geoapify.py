from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from django.conf import settings
from django.core.cache import cache

from .http import ExternalAPIError, HttpClient
from .overpass import DiscoveredStation, sample_route_coordinates

logger = logging.getLogger(__name__)


class GeoapifyPlacesClient:
    """Discover fuel stations in bounded corridor queries along an OSRM polyline.

    Geoapify Places accepts an inline GeoJSON LineString with a `polyline` filter
    and a buffer (metres). Long routes are split into a fixed, small number of
    segments because a single Places response is capped at 500 results.
    No prices are returned or used here; CSV remains the only price source.
    """

    BASE_URL = "https://api.geoapify.com/v2/places"
    MAX_INLINE_POSITIONS = 10_000
    MAX_INLINE_BYTES = 102_400
    MAX_BUFFER_METERS = 100_000

    def __init__(
        self,
        http_client: HttpClient | None = None,
        *,
        api_key: str | None = None,
        cache_ttl_seconds: int | None = None,
        category: str | None = None,
        buffer_meters: int | None = None,
        result_limit: int | None = None,
        max_geometry_points: int | None = None,
        route_segments: int | None = None,
    ) -> None:
        self.http = http_client or HttpClient(timeout_seconds=25.0)
        self.api_key = api_key if api_key is not None else str(settings.GEOAPIFY_API_KEY)
        if not self.api_key:
            raise ExternalAPIError("Geoapify API key is not configured (set GEOAPIFY_API_KEY)")
        self.cache_ttl_seconds = (
            settings.GEOAPIFY_CACHE_TTL_SECONDS if cache_ttl_seconds is None else cache_ttl_seconds
        )
        self.category = category or str(settings.GEOAPIFY_FUEL_CATEGORY)
        self.buffer_meters = (
            int(settings.GEOAPIFY_SEARCH_BUFFER_METERS) if buffer_meters is None else int(buffer_meters)
        )
        self.result_limit = int(settings.GEOAPIFY_RESULT_LIMIT) if result_limit is None else int(result_limit)
        self.max_geometry_points = (
            int(settings.GEOAPIFY_MAX_GEOMETRY_POINTS)
            if max_geometry_points is None
            else int(max_geometry_points)
        )
        self.route_segments = (
            int(settings.GEOAPIFY_ROUTE_SEGMENTS)
            if route_segments is None
            else int(route_segments)
        )

        if not 0 < self.buffer_meters <= self.MAX_BUFFER_METERS:
            raise ExternalAPIError(f"Geoapify buffer must be 1..{self.MAX_BUFFER_METERS} metres")
        if not 1 <= self.result_limit <= 500:
            raise ExternalAPIError("Geoapify result limit must be 1..500")
        if not 1 <= self.route_segments <= 10:
            raise ExternalAPIError("Geoapify route segments must be 1..10")

    def find_fuel_stations_along_route(
        self,
        route_coordinates_lon_lat: list[list[float]],
        *,
        radius_meters: int | None = None,
        max_sample_points: int = 60,
    ) -> list[DiscoveredStation]:
        """Return CSV-matchable station metadata from bounded corridor searches.

        `max_sample_points` is accepted for interface compatibility with the
        Overpass client. Geoapify uses its own bounded geometry simplification.
        """
        del max_sample_points  # interface compatibility only
        if not route_coordinates_lon_lat:
            raise ValueError("Route coordinates are required")

        buffer_meters = self.buffer_meters if radius_meters is None else int(radius_meters)
        if not 0 < buffer_meters <= self.MAX_BUFFER_METERS:
            raise ExternalAPIError(f"Geoapify buffer must be 1..{self.MAX_BUFFER_METERS} metres")

        segments = self._split_route(route_coordinates_lon_lat)
        stations: list[DiscoveredStation] = []
        seen: set[str] = set()

        for index, segment in enumerate(segments, start=1):
            geometry = self._build_geometry(segment)
            body = {
                "categories": [self.category],
                "filter": {
                    "type": "polyline",
                    "geometry": geometry,
                    "buffer": buffer_meters,
                },
                "limit": self.result_limit,
                "offset": 0,
            }

            cache_key = self._cache_key(body)
            cached = cache.get(cache_key)
            if isinstance(cached, list):
                _inc_metric("geoapify_cache_hits")
                logger.info(
                    "geoapify cache hit",
                    extra={"segment": index, "total": len(segments), "points": len(geometry["coordinates"])},
                )
                segment_stations = [DiscoveredStation(**item) for item in cached]
            else:
                _inc_metric("geoapify_cache_misses")
                _inc_metric("geoapify_requests")
                logger.info(
                    "geoapify places request",
                    extra={"segment": index, "total": len(segments), "points": len(geometry["coordinates"])},
                )
                # Keep the key out of URLs/logs; pass it via header instead.
                payload = self.http.post_json(
                    self.BASE_URL,
                    json_body=body,
                    headers={"x-api-key": self.api_key},
                )
                segment_stations = self._parse_response(payload)
                cache.set(cache_key, [s.__dict__ for s in segment_stations], self.cache_ttl_seconds)

            for station in segment_stations:
                key = station.tags.get("place_id") or f"{station.latitude:.6f},{station.longitude:.6f}"
                if key in seen:
                    continue
                seen.add(key)
                stations.append(station)

        return stations

    def _split_route(self, coordinates_lon_lat: list[list[float]]) -> list[list[float]]:
        """Split a long polyline into a fixed number of overlapping-safe segments."""
        if self.route_segments <= 1 or len(coordinates_lon_lat) < 2:
            return [coordinates_lon_lat]

        last = len(coordinates_lon_lat) - 1
        segments: list[list[float]] = []
        for i in range(self.route_segments):
            start = int(i * last / self.route_segments)
            end = int((i + 1) * last / self.route_segments)
            part = coordinates_lon_lat[start : end + 1]
            if len(part) >= 2:
                segments.append(part)
        return segments or [coordinates_lon_lat]

    def _build_geometry(self, coordinates_lon_lat: list[list[float]]) -> dict[str, Any]:
        """Bound inline geometry to Geoapify's documented limits."""
        max_points = min(max(2, self.max_geometry_points), self.MAX_INLINE_POSITIONS)
        limits = [max_points]
        while limits[-1] > 100:
            limits.append(max(100, limits[-1] // 2))

        for limit in limits:
            sampled = sample_route_coordinates(coordinates_lon_lat, max_points=limit)
            geometry = {
                "type": "LineString",
                "coordinates": [[float(lon), float(lat)] for lat, lon in sampled],
            }
            encoded = json.dumps(geometry, separators=(",", ":")).encode("utf-8")
            if len(geometry["coordinates"]) <= self.MAX_INLINE_POSITIONS and len(encoded) <= self.MAX_INLINE_BYTES:
                return geometry
        raise ExternalAPIError("Route geometry is too large for a Geoapify Places corridor query")

    def _cache_key(self, body: dict[str, Any]) -> str:
        raw = json.dumps({"provider": "geoapify", "body": body}, sort_keys=True, separators=(",", ":"))
        return "geoapify:places:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _parse_response(self, payload: Any) -> list[DiscoveredStation]:
        if not isinstance(payload, dict):
            raise ExternalAPIError("Invalid Geoapify Places response shape")

        error = payload.get("error") or payload.get("message")
        if error:
            raise ExternalAPIError(f"Geoapify Places error: {error}")

        features = payload.get("features")
        if not isinstance(features, list):
            raise ExternalAPIError("Geoapify Places response missing features")

        if len(features) >= self.result_limit:
            logger.warning(
                "Geoapify Places result limit reached; corridor results may be truncated",
                extra={"limit": self.result_limit},
            )

        stations: list[DiscoveredStation] = []
        seen: set[str] = set()
        for index, feature in enumerate(features):
            if not isinstance(feature, dict):
                continue
            geometry = feature.get("geometry") or {}
            if not isinstance(geometry, dict) or geometry.get("type") != "Point":
                continue
            coords = geometry.get("coordinates")
            if not isinstance(coords, list) or len(coords) < 2:
                continue
            try:
                lon, lat = float(coords[0]), float(coords[1])
            except (TypeError, ValueError):
                continue

            props = feature.get("properties") or {}
            if not isinstance(props, dict):
                props = {}
            place_id = str(props.get("place_id") or "").strip()
            key = place_id or f"coords:{lat:.6f},{lon:.6f}"
            if key in seen:
                continue
            seen.add(key)

            name = str(props.get("name") or props.get("address_line1") or "").strip()
            city = str(props.get("city") or "").strip()
            state = str(props.get("state") or "").strip()
            tags = {str(k): str(v) for k, v in props.items() if v is not None}
            tags["provider"] = "geoapify"
            if place_id:
                tags["place_id"] = place_id

            stations.append(
                DiscoveredStation(
                    osm_type="geoapify",
                    osm_id=_place_id_int(place_id) or index + 1,
                    name=name,
                    city=city,
                    state=state,
                    latitude=lat,
                    longitude=lon,
                    tags=tags,
                )
            )
        return stations


def _place_id_int(place_id: str) -> int:
    """Stable numeric id for the shared DiscoveredStation dataclass."""
    if not place_id:
        return 0
    try:
        return int(place_id, 16) % (2**63 - 1)
    except ValueError:
        return 0


def _inc_metric(name: str) -> None:
    metrics = getattr(settings, "ROUTING_REQUEST_METRICS", None)
    if isinstance(metrics, dict) and name in metrics:
        metrics[name] = int(metrics[name]) + 1
