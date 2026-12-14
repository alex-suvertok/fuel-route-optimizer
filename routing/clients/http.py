from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


class ExternalAPIError(RuntimeError):
    """Raised when an external API request fails or returns invalid data."""


@dataclass
class HttpClient:
    timeout_seconds: float = 10.0
    # Nominatim rejects placeholder "contact:" User-Agents; use an identifying URL.
    # Replace this URL with the deployment's real contact page before production use.
    user_agent: str = "FuelRouteOptimizer/0.1 (+https://example.com/fuel-route-optimizer)"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        if extra:
            headers.update(extra)
        return headers

    def get_json(self, url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None) -> Any:
        try:
            response = requests.get(url, params=params, headers=self._headers(headers), timeout=self.timeout_seconds)
        except requests.Timeout as exc:
            raise ExternalAPIError(f"Request timed out: {url}") from exc
        except requests.RequestException as exc:
            raise ExternalAPIError(f"Request failed: {url}: {exc}") from exc

        if response.status_code >= 400:
            raise ExternalAPIError(f"HTTP {response.status_code} from {url}: {response.text[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise ExternalAPIError(f"Invalid JSON response from {url}") from exc

    def post_form_json(
        self,
        url: str,
        *,
        data: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> Any:
        return self._post(url, data=data, headers=headers)

    def post_json(
        self,
        url: str,
        *,
        json_body: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> Any:
        """POST a JSON body (used by Geoapify Places structured filters)."""
        return self._post(url, json=json_body, headers=headers)

    def _post(
        self,
        url: str,
        *,
        data: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        try:
            response = requests.post(
                url,
                data=data,
                json=json,
                headers=self._headers(headers),
                timeout=self.timeout_seconds,
            )
        except requests.Timeout as exc:
            raise ExternalAPIError(f"Request timed out: {url}") from exc
        except requests.RequestException as exc:
            raise ExternalAPIError(f"Request failed: {url}: {exc}") from exc

        if response.status_code >= 400:
            raise ExternalAPIError(f"HTTP {response.status_code} from {url}: {response.text[:300]}")
        try:
            return response.json()
        except ValueError as exc:
            raise ExternalAPIError(f"Invalid JSON response from {url}") from exc
