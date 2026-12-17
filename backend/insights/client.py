"""HTTP client for Time Chamber's public meta insights JSON endpoints."""
from __future__ import annotations

import requests

SIM_BASE = "https://sim.time-chamber.net/api/ranked"
WEB_BASE = "https://time-chamber.net/api/v1/dashboard"
# (connect_timeout, read_timeout): short connect timeout avoids 50s hangs during ISP Cloudflare blocks.
TIMEOUT = (5, 20)
INTERACTIVE_TIMEOUT = (3, 10)
HEADERS = {
    "User-Agent": "DragonBall-EnhancedAPI/1.0",
    "Accept": "application/json",
}


class TimeChamberError(RuntimeError):
    """Raised when a Time Chamber API request fails or returns invalid data."""


def _get_json(url: str, params: dict | None = None, timeout=TIMEOUT) -> dict | list:
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise TimeChamberError(f"Time Chamber request failed ({url}): {exc}") from exc


def fetch_ranked_insights(season: str = "", timeout=TIMEOUT) -> dict:
    """Fetch ranked ladder meta snapshot (humansOnly=1)."""
    params = {"humansOnly": "1"}
    if season:
        params["season"] = season
    data = _get_json(f"{SIM_BASE}/insights", params=params, timeout=timeout)
    if not isinstance(data, dict):
        raise TimeChamberError("Unexpected ranked insights payload")
    return data


def fetch_leader_detail(leader_number: str, season: str = "", timeout=INTERACTIVE_TIMEOUT) -> dict:
    """Fetch per-leader deck breakdown (main, z, sidedIn, sidedOut)."""
    params = {"humansOnly": "1", "leader": leader_number}
    if season:
        params["season"] = season
    data = _get_json(f"{SIM_BASE}/leader", params=params, timeout=timeout)
    if not isinstance(data, dict):
        raise TimeChamberError("Unexpected leader detail payload")
    return data


def fetch_event_insights(season: str = "", timeout=TIMEOUT) -> dict:
    """Fetch tournament / events dashboard insights."""
    params = {}
    if season:
        params["season"] = season
    data = _get_json(f"{WEB_BASE}/insights", params=params, timeout=timeout)
    if not isinstance(data, dict):
        raise TimeChamberError("Unexpected event insights payload")
    return data


def fetch_event_seasons() -> list[dict]:
    """Fetch available tournament event seasons."""
    data = _get_json(f"{WEB_BASE}/event-seasons")
    if isinstance(data, dict):
        seasons = data.get("seasons") or data.get("items") or []
        return seasons if isinstance(seasons, list) else []
    return data if isinstance(data, list) else []
