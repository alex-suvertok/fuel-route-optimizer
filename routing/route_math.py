from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

METERS_PER_MILE = 1609.344
EARTH_RADIUS_M = 6371008.8


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles (used for small route-station offsets)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a)) / METERS_PER_MILE


@dataclass(frozen=True)
class RouteProjection:
    route_distance_miles: float
    distance_from_route_miles: float
    projected_latitude: float
    projected_longitude: float


class RouteGeometry:
    """Precomputed route polyline for projecting points onto route distance."""

    def __init__(self, coordinates_lon_lat: list[list[float]]) -> None:
        if len(coordinates_lon_lat) < 2:
            raise ValueError("Route geometry must contain at least 2 coordinates")
        self.coordinates = coordinates_lon_lat
        self._prefix_miles: list[float] = [0.0]
        self._segments: list[tuple[float, float, float, float, float]] = []
        # segment tuple: (lat1, lon1, lat2, lon2, seg_len_miles)
        total = 0.0
        for i in range(len(coordinates_lon_lat) - 1):
            lon1, lat1 = float(coordinates_lon_lat[i][0]), float(coordinates_lon_lat[i][1])
            lon2, lat2 = float(coordinates_lon_lat[i + 1][0]), float(coordinates_lon_lat[i + 1][1])
            seg_len = haversine_miles(lat1, lon1, lat2, lon2)
            self._segments.append((lat1, lon1, lat2, lon2, seg_len))
            total += seg_len
            self._prefix_miles.append(total)
        self.total_miles = total

    def project(self, lat: float, lon: float) -> RouteProjection:
        """Project a point onto the polyline and return along-route distance.

        Uses an equirectangular projection per segment (adequate for local distances)
        and haversine for segment lengths / offsets.
        """
        best: RouteProjection | None = None
        for idx, (lat1, lon1, lat2, lon2, seg_len) in enumerate(self._segments):
            proj_lat, proj_lon, t = _project_to_segment(lat, lon, lat1, lon1, lat2, lon2)
            dist_from_route = haversine_miles(lat, lon, proj_lat, proj_lon)
            along = self._prefix_miles[idx] + seg_len * t
            candidate = RouteProjection(
                route_distance_miles=along,
                distance_from_route_miles=dist_from_route,
                projected_latitude=proj_lat,
                projected_longitude=proj_lon,
            )
            if best is None or candidate.distance_from_route_miles < best.distance_from_route_miles:
                best = candidate
        assert best is not None
        return best


def _project_to_segment(
    plat: float,
    plon: float,
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> tuple[float, float, float]:
    """Project point P onto segment AB. Returns (lat, lon, t) with t in [0,1]."""
    # Equirectangular approximation around segment midpoint for projection math.
    mean_lat = math.radians((lat1 + lat2) / 2.0)
    cos_mean = math.cos(mean_lat)

    ax, ay = lon1 * cos_mean, lat1
    bx, by = lon2 * cos_mean, lat2
    px, py = plon * cos_mean, plat

    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        return lat1, lon1, 0.0
    t = ((px - ax) * dx + (py - ay) * dy) / denom
    t = max(0.0, min(1.0, t))
    proj_lon = lon1 + t * (lon2 - lon1)
    proj_lat = lat1 + t * (lat2 - lat1)
    return proj_lat, proj_lon, t
