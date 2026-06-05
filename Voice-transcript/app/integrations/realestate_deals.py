"""Real-estate comparable-transactions client (feature 036).

Async client over the public Israeli govmap.gov.il deals API. Given a free-text
location it resolves coordinates, finds nearby street polygons, and returns the
recent normalized deal records used to ground a Real-Estate lead briefing in
real market figures.

Ported from the exploratory ``realstatescript/test.py`` and made production-safe:
  * fully async (``httpx.AsyncClient``) — never blocks the event loop;
  * the whole multi-request flow is wrapped in a single ``asyncio.wait_for``
    wall-clock budget (``GOVMAP_TIMEOUT_SECONDS``, spec FR-017);
  * it NEVER raises — any error/timeout returns ``[]`` so the caller degrades to
    a non-market briefing (spec FR-016). Coverage is Israeli transactions only.

Nothing is persisted here; the caller caches results in Redis by location.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

_HEADERS = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}


async def _resolve_location(client: httpx.AsyncClient, search_query: str) -> Optional[tuple[float, float]]:
    """Resolve a free-text address to its ITM (x, y) coordinates, or None."""
    url = f"{settings.GOVMAP_BASE_URL}/search-service/autocomplete"
    payload = {
        "searchText": search_query,
        "language": "he",
        "isAccurate": False,
        "maxResults": 10,
    }
    res = await client.post(url, json=payload)
    res.raise_for_status()

    results = res.json().get("results", [])
    # Prefer a street/address hit over a POI.
    results.sort(key=lambda r: 0 if r.get("type") == "street" else 1)

    for r in results:
        shape = r.get("shape", "")
        if shape.startswith("POINT("):
            x, y = shape[6:-1].split()
            return float(x), float(y)
    return None


async def _polygons_near(
    client: httpx.AsyncClient, x: float, y: float, radius: int
) -> list[dict[str, Any]]:
    """Return polygon metadata records within `radius` meters of (x, y)."""
    url = f"{settings.GOVMAP_BASE_URL}/real-estate/deals/{x},{y}/{radius}"
    res = await client.get(url)
    res.raise_for_status()
    data = res.json()
    return data if isinstance(data, list) else []


async def _street_deals(
    client: httpx.AsyncClient, polygon_id: str, limit: int, deal_type: int
) -> list[dict[str, Any]]:
    """Return the actual deal records for one street polygon."""
    url = f"{settings.GOVMAP_BASE_URL}/real-estate/street-deals/{polygon_id}"
    res = await client.get(url, params={"limit": limit, "dealType": deal_type})
    res.raise_for_status()
    data = res.json()
    return data.get("data", []) if isinstance(data, dict) else (data or [])


def _normalize(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "City": row.get("settlementNameHeb"),
        "Street": row.get("streetNameHeb"),
        "Neighborhood": row.get("neighborhood"),
        "House #": row.get("houseNum"),
        "Price (ILS)": row.get("dealAmount"),
        "Rooms": row.get("assetRoomNum"),
        "Floor": row.get("floorNo"),
        "Sqm": row.get("assetArea"),
        "Type": row.get("propertyTypeDescription"),
        "Date": row.get("dealDate"),
    }


async def _collect(
    search_query: str,
    radius: int,
    deal_type: int,
    years_back: int,
    max_deals: int,
) -> list[dict[str, Any]]:
    """The full resolve → polygons → deals flow. Inner coroutine; may raise —
    the public wrapper converts any failure into ``[]``."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=365 * years_back)).isoformat()

    timeout = httpx.Timeout(settings.GOVMAP_TIMEOUT_SECONDS)
    async with httpx.AsyncClient(headers=_HEADERS, timeout=timeout) as client:
        point = await _resolve_location(client, search_query)
        if point is None:
            return []
        x, y = point

        polygons = await _polygons_near(client, x, y, radius)

        deals: list[dict[str, Any]] = []
        for poly in polygons:
            polygon_id = poly.get("polygon_id")
            if not polygon_id:
                continue
            for row in await _street_deals(client, polygon_id, limit=100, deal_type=deal_type):
                date = row.get("dealDate")
                if date and date < cutoff:  # ISO strings sort lexicographically
                    continue
                deals.append(_normalize(row))

    # govmap can return the same deal under several overlapping polygons —
    # dedupe so the briefing gets distinct comparables within the cap.
    seen: set = set()
    unique: list[dict[str, Any]] = []
    for d in deals:
        key = (
            d["City"], d["Street"], d["House #"], d["Sqm"],
            d["Rooms"], d["Price (ILS)"], d["Date"],
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(d)

    # Most-recent first, then cap.
    unique.sort(key=lambda d: d["Date"] or "", reverse=True)
    return unique[:max_deals]


async def fetch_comparable_deals(
    search_query: str,
    *,
    radius: Optional[int] = None,
    deal_type: int = 2,
    years_back: int = 5,
    max_deals: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Fetch recent comparable real-estate deals near `search_query`.

    `deal_type`: 1 = new construction, 2 = resale (default).
    Returns a list of normalized deal dicts (most-recent first, capped), or an
    empty list on ANY failure or on exceeding the configured wall-clock budget
    (spec FR-016/FR-017). Never raises.
    """
    if not search_query or not search_query.strip():
        return []

    radius = radius if radius is not None else settings.GOVMAP_RADIUS_METERS
    max_deals = max_deals if max_deals is not None else settings.GOVMAP_MAX_DEALS

    try:
        return await asyncio.wait_for(
            _collect(search_query.strip(), radius, deal_type, years_back, max_deals),
            timeout=settings.GOVMAP_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError:
        logger.warning("govmap lookup timed out after %ss for %r", settings.GOVMAP_TIMEOUT_SECONDS, search_query)
        return []
    except Exception as exc:  # noqa: BLE001 — degrade on any external failure
        logger.warning("govmap lookup failed for %r: %r", search_query, exc)
        return []
