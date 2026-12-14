from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from fuel_stations.models import FuelStation

from .clients.overpass import DiscoveredStation


US_STATE_CODES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}


NAME_NOISE_TOKENS = {
    "fuel",
    "fuels",
    "travel",
    "center",
    "centre",
    "stop",
    "truckstop",
    "truck",
    "plaza",
    "store",
    "station",
    "service",
    "services",
    "inc",
    "llc",
    "co",
    "the",
    "and",
}


@dataclass(frozen=True)
class MatchResult:
    matched: list[dict[str, Any]]
    unmatched: list[dict[str, Any]]


def normalize_state(value: str) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if len(raw) == 2 and raw.isalpha():
        return raw.upper()
    # handle values like "US-OK" or "Oklahoma, USA"
    raw = raw.replace("usa", "").replace("united states", "")
    raw = re.sub(r"[^a-z ]", " ", raw)
    raw = " ".join(raw.split())
    return US_STATE_CODES.get(raw, "")


def normalize_city(value: str) -> str:
    raw = (value or "").strip().lower()
    raw = re.sub(r"[^a-z0-9 ]", " ", raw)
    raw = " ".join(raw.split())
    # don't strip "city" - it can be part of the actual name (e.g. Oklahoma City)
    return raw


def normalize_name(value: str) -> str:
    raw = (value or "").strip().lower()
    raw = raw.replace("'s", " ")  # avoid "love s"
    raw = raw.replace("&", " and ")
    raw = re.sub(r"[^a-z0-9 ]", " ", raw)
    tokens = [t for t in raw.split() if t and t not in NAME_NOISE_TOKENS]
    # normalize common brand abbreviations
    normalized: list[str] = []
    for t in tokens:
        if t in {"ta"}:
            normalized.append("travelcenters")
        elif t in {"love", "loves"}:
            normalized.append("loves")
        else:
            normalized.append(t)
    return " ".join(normalized)


def name_similarity(a: str, b: str) -> float:
    """Conservative token-overlap similarity (0..1)."""
    na = normalize_name(a)
    nb = normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta = set(na.split())
    tb = set(nb.split())
    if not ta or not tb:
        return 0.0
    overlap = len(ta & tb)
    # require a shared meaningful token; penalize partial overlaps
    return overlap / max(len(ta), len(tb))


def match_discovered_stations(
    discovered: list[DiscoveredStation],
    *,
    min_name_similarity: float = 0.5,
) -> MatchResult:
    """Match OSM-discovered stations to local CSV FuelStation records.

    Conservative rules:
    - require state match when both sides have a state
    - require city match when both sides have a city
    - require name similarity >= min_name_similarity
    This avoids matching unrelated stations that merely share a brand token.
    """
    matched: list[dict[str, Any]] = []
    unmatched: list[dict[str, Any]] = []

    # Prefetch candidates per state to limit DB work.
    by_state: dict[str, list[FuelStation]] = {}

    for station in discovered:
        state = normalize_state(station.state)
        city = normalize_city(station.city)
        norm_name = normalize_name(station.name)

        if not state or not city or not norm_name:
            unmatched.append(_unmatched_payload(station, reason="insufficient_osm_identity"))
            continue

        if state not in by_state:
            # city filter narrows candidates; keep query simple and indexed by state.
            by_state[state] = list(
                FuelStation.objects.filter(state=state).only(
                    "id", "external_id", "name", "city", "state", "retail_price", "latitude", "longitude", "address"
                )
            )

        candidates = [s for s in by_state[state] if normalize_city(s.city) == city]
        best: FuelStation | None = None
        best_score = 0.0
        for candidate in candidates:
            score = name_similarity(station.name, candidate.name)
            if score > best_score:
                best_score = score
                best = candidate

        if best is None or best_score < min_name_similarity:
            unmatched.append(
                _unmatched_payload(
                    station,
                    reason="no_confident_match",
                    best_score=round(best_score, 3),
                )
            )
            continue

        matched.append(
            {
                "source": "osm+csv",
                "osm": {
                    "osm_type": station.osm_type,
                    "osm_id": station.osm_id,
                    "name": station.name,
                    "city": station.city,
                    "state": station.state,
                    "latitude": station.latitude,
                    "longitude": station.longitude,
                },
                "station": {
                    "id": best.id,
                    "external_id": best.external_id,
                    "name": best.name,
                    "address": best.address,
                    "city": best.city,
                    "state": best.state,
                    "retail_price": str(best.retail_price),
                },
                "match": {
                    "name_similarity": round(best_score, 3),
                    "strategy": "normalized_name_city_state",
                },
            }
        )

    return MatchResult(matched=matched, unmatched=unmatched)


def _unmatched_payload(station: DiscoveredStation, *, reason: str, **extra: Any) -> dict[str, Any]:
    payload = {
        "reason": reason,
        "osm": {
            "osm_type": station.osm_type,
            "osm_id": station.osm_id,
            "name": station.name,
            "city": station.city,
            "state": station.state,
            "latitude": station.latitude,
            "longitude": station.longitude,
            "tags": station.tags,
        },
    }
    payload.update(extra)
    return payload
