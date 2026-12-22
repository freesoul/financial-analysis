"""FRED and ALFRED API client with point-in-time vintage support."""

import urllib.parse

from ..errors import ProviderError
from .http import CachedHttpClient

FRED_BASE = "https://api.stlouisfed.org/fred"


class FredClient:
    """Client for FRED series, observations, vintages and release dates."""

    def __init__(self, http: CachedHttpClient, api_key: str | None) -> None:
        """Initialize the client with a configured FRED API key."""
        self.http = http
        self.api_key = (api_key or "").strip()

    def _require_key(self) -> str:
        if not self.api_key:
            raise ProviderError("FRED_API_KEY is not configured")
        return self.api_key

    def _get(self, path: str, params: dict | None = None) -> tuple[dict, dict]:
        key = self._require_key()
        query = {"api_key": key, "file_type": "json"}
        if params:
            query.update(params)
        url = f"{FRED_BASE}/{path}?{urllib.parse.urlencode(query)}"
        response = self.http.get(url, provider="fred")
        if response.status != 200:
            self.http.raise_for_status(response)
            raise ProviderError(f"FRED HTTP {response.status} for {path}")
        payload = response.json()
        metadata = {
            "source_url": response.url,
            "http_status": response.status,
            "retrieved_at": response.retrieved_at.isoformat().replace("+00:00", "Z"),
            "sha256": response.sha256,
        }
        return payload, metadata

    def series_metadata(self, series_id: str) -> tuple[dict, dict]:
        """Fetch metadata for a FRED series."""
        payload, meta = self._get("series", {"series_id": series_id})
        series = payload.get("seriess", [{}])[0]
        result = {
            "series_id": series.get("id", series_id),
            "title": series.get("title"),
            "units": series.get("units"),
            "frequency": series.get("frequency"),
            "seasonal_adjustment": series.get("seasonal_adjustment"),
            "observation_start": series.get("observation_start"),
            "observation_end": series.get("observation_end"),
            "last_updated": series.get("last_updated"),
            "release_id": series.get("release_id"),
            "notes": series.get("notes"),
        }
        return result, meta

    def observations(
        self,
        series_id: str,
        *,
        observation_start: str | None = None,
        observation_end: str | None = None,
        realtime_start: str | None = None,
        realtime_end: str | None = None,
        limit: int = 100000,
        sort_order: str = "asc",
    ) -> tuple[dict, dict]:
        """Fetch observations with optional observation and vintage constraints."""
        params = {"series_id": series_id, "limit": limit, "sort_order": sort_order}
        if observation_start:
            params["observation_start"] = observation_start
        if observation_end:
            params["observation_end"] = observation_end
        if realtime_start:
            params["realtime_start"] = realtime_start
        if realtime_end:
            params["realtime_end"] = realtime_end
        payload, meta = self._get("series/observations", params)
        rows = []
        for obs in payload.get("observations", []):
            if obs.get("value") in (None, "."):
                continue
            rows.append(
                {
                    "date": obs["date"],
                    "value": float(obs["value"]),
                    "realtime_start": obs.get("realtime_start"),
                    "realtime_end": obs.get("realtime_end"),
                }
            )
        return {"series_id": series_id, "observations": rows}, meta

    def vintage_dates(self, series_id: str, limit: int = 1000, sort_order: str = "desc") -> tuple[list, dict]:
        """Fetch ALFRED vintage dates for a series."""
        payload, meta = self._get(
            "series/vintagedates",
            {"series_id": series_id, "limit": 10000, "sort_order": "asc"},
        )
        dates = sorted(payload.get("vintage_dates", []))
        if sort_order == "desc":
            dates.reverse()
        return dates[:limit], meta

    def release_dates(self, release_id: int, limit: int = 20) -> tuple[list, dict]:
        """Fetch recent release dates for a FRED release id."""
        payload, meta = self._get(
            "release/dates",
            {
                "release_id": release_id,
                "limit": limit,
                "sort_order": "desc",
                "include_release_dates_with_no_data": "true",
            },
        )
        return payload.get("release_dates", []), meta
