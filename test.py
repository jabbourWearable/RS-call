import json
import sys
from datetime import datetime, timedelta, timezone

import requests

BASE_URL = "https://www.govmap.gov.il/api"
HEADERS = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}


def _resolve_location(session: requests.Session, search_query: str):
    """Resolve a free-text address to its ITM (x, y) coordinates.

    Returns (x, y) on success, or None if nothing matched.
    """
    url = f"{BASE_URL}/search-service/autocomplete"
    payload = {
        "searchText": search_query,
        "language": "he",
        "isAccurate": False,
        "maxResults": 10,
    }
    res = session.post(url, json=payload, timeout=30)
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


def _polygons_near(session: requests.Session, x: float, y: float, radius: int):
    """Return polygon metadata records within `radius` meters of (x, y)."""
    url = f"{BASE_URL}/real-estate/deals/{x},{y}/{radius}"
    res = session.get(url, timeout=30)
    res.raise_for_status()
    return res.json()


def _street_deals(session: requests.Session, polygon_id: str, limit: int, deal_type: int):
    """Return the actual deal records for one street polygon."""
    url = f"{BASE_URL}/real-estate/street-deals/{polygon_id}"
    params = {"limit": limit, "dealType": deal_type}
    res = session.get(url, params=params, timeout=30)
    res.raise_for_status()
    data = res.json()
    return data.get("data", []) if isinstance(data, dict) else data


def get_real_transactions(
    search_query: str,
    radius: int = 100,
    deal_type: int = 2,
    years_back: int = 5,
    max_deals: int = 40,
):
    """Fetch real-estate deals near `search_query` from the govmap.gov.il API.

    deal_type: 1 = new construction, 2 = resale (default).
    years_back: only keep deals newer than this many years (default 5).
    max_deals:  cap the returned list, most-recent first (default 40).
    Returns a list of normalized deal dicts — held in memory, nothing saved.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(days=365 * years_back)).isoformat()
    session = requests.Session()
    session.headers.update(HEADERS)

    print(f"[*] Resolving location: '{search_query}'")
    point = _resolve_location(session, search_query)
    if point is None:
        print("Error: Could not resolve that address.")
        return []

    x, y = point
    print(f"[*] Coordinates (ITM): {x}, {y}")

    polygons = _polygons_near(session, x, y, radius)
    print(f"[*] Found {len(polygons)} polygons within {radius}m")

    deals = []
    for poly in polygons:
        polygon_id = poly.get("polygon_id")
        if not polygon_id:
            continue
        for row in _street_deals(session, polygon_id, limit=100, deal_type=deal_type):
            date = row.get("dealDate")
            if date and date < cutoff:  # ISO strings sort lexicographically
                continue
            deals.append(
                {
                    "City": row.get("settlementNameHeb"),
                    "Street": row.get("streetNameHeb"),
                    "Neighborhood": row.get("neighborhood"),
                    "House #": row.get("houseNum"),
                    "Price (ILS)": row.get("dealAmount"),
                    "Rooms": row.get("assetRoomNum"),
                    "Floor": row.get("floorNo"),
                    "Sqm": row.get("assetArea"),
                    "Type": row.get("propertyTypeDescription"),
                    "Date": date,
                }
            )

    # Most-recent first, then cap.
    deals.sort(key=lambda d: d["Date"] or "", reverse=True)
    deals = deals[:max_deals]

    print(f"[*] Collected {len(deals)} deals (last {years_back}y, capped at {max_deals})")
    return deals


if __name__ == "__main__":
    # Quick manual test — prints to stdout, saves nothing.
    query = sys.argv[1] if len(sys.argv) > 1 else "חיפה ארלוזורוב"
    deals = get_real_transactions(query)
    print(json.dumps(deals[:5], ensure_ascii=False, indent=2))
