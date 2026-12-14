from __future__ import annotations

import json
import re
from typing import Any

from django import forms

_COORD_PAIR = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


def _validated_coordinates(lat: float, lon: float, label: str) -> tuple[float, float]:
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise forms.ValidationError(
            f"{label}: latitude must be between -90 and 90 and longitude between -180 and 180."
        )
    return lat, lon


def normalize_location(value: Any, label: str) -> str | tuple[float, float]:
    """Keep text locations as text; convert coordinate input to (lat, lon)."""
    text = str(value or "").strip()
    if not text:
        raise forms.ValidationError(f"{label} is required.")

    match = _COORD_PAIR.fullmatch(text)
    if match:
        return _validated_coordinates(float(match.group(1)), float(match.group(2)), label)

    if text.startswith("[") or text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError(f"{label}: invalid coordinate JSON.") from exc

        if isinstance(parsed, dict):
            lat = parsed.get("lat", parsed.get("latitude"))
            lon = parsed.get("lon", parsed.get("lng", parsed.get("longitude")))
        elif isinstance(parsed, (list, tuple)) and len(parsed) == 2:
            lat, lon = parsed
        else:
            raise forms.ValidationError(
                f"{label}: use a location string or coordinates [lat, lon]."
            )

        try:
            return _validated_coordinates(float(lat), float(lon), label)
        except (TypeError, ValueError) as exc:
            raise forms.ValidationError(f"{label}: coordinates must be numeric.") from exc

    return text


class RoutePlannerForm(forms.Form):
    start = forms.CharField(
        label="Start location",
        max_length=255,
        initial="New York, NY",
        widget=forms.TextInput(attrs={"placeholder": "City, ST or lat, lon"}),
    )
    finish = forms.CharField(
        label="Destination location",
        max_length=255,
        initial="Miami, FL",
        widget=forms.TextInput(attrs={"placeholder": "City, ST or lat, lon"}),
    )

    def clean_start(self) -> str | tuple[float, float]:
        return normalize_location(self.cleaned_data["start"], "Start location")

    def clean_finish(self) -> str | tuple[float, float]:
        return normalize_location(self.cleaned_data["finish"], "Destination location")
