"""Google Places API (New) for Map Grid (``mos.map_grid``; README in this folder).

Four reads, all with the platform's own API key (``X-Goog-Api-Key``) and a field mask
(``X-Goog-FieldMask``), and nothing that changes anything at Google:

- ``find``: Text Search with ``places.id,places.displayName,places.formattedAddress`` (Text
  Search Pro), so a person can pick their own business. The names and addresses are shown
  once and never stored; only the chosen place ID is.
- ``centre``: Place Details with ``location`` only (Place Details Essentials), read at the
  start of every check and never stored (the terms allow 30 days; we keep none).
- ``ranking``: Text Search with ``places.id,nextPageToken`` only (Text Search Essentials IDs
  Only, no charge), biased to a circle round one grid point. Up to three pages of 20 (the
  documented most is 60), stopping at the page that holds the business.
- ``names``: Place Details with ``displayName`` (Place Details Pro), when a person opens a
  grid point to see who is ahead there. Shown, never stored.

The twin makes no network calls and serves demo checks only. Error messages never contain
the key.
"""

import hashlib
import math
from dataclasses import dataclass
from typing import Any, Final, Protocol

import httpx
from pydantic import SecretStr

BASE: Final = "https://places.googleapis.com/v1"
PAGE: Final = 20
MAX_PAGES: Final = 3
MAX_RADIUS_M: Final = 50_000
TIMEOUT: Final = httpx.Timeout(30.0, connect=10.0)
NEEDS: Final = "a Google Maps Platform API key with Places API (New) on and billing set up"


@dataclass(frozen=True)
class Candidate:
    place_id: str
    name: str
    address: str


@dataclass(frozen=True)
class Point:
    latitude: float
    longitude: float


class PlacesError(Exception):
    """Google did not answer; ``code`` is short and safe to store. ``retry`` says asking
    again later can help (busy or briefly down), unlike a refused key."""

    def __init__(self, code: str, detail: str, *, retry: bool = False) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.retry = retry


class Places(Protocol):
    simulated: bool

    async def find(self, query: str, region: str, language: str) -> list[Candidate]: ...

    async def centre(self, place_id: str) -> Point: ...

    async def ranking(
        self,
        keyword: str,
        at: Point,
        radius_m: int,
        region: str,
        language: str,
        look_for: str,
    ) -> list[str]: ...

    async def names(self, place_ids: list[str], language: str) -> dict[str, str]: ...


PLACE_ID: Final = r"^[A-Za-z0-9_-]{10,300}$"


def _raise_for(response: httpx.Response, what: str) -> None:
    status = response.status_code
    if status == 200:
        return
    try:
        reason = str(response.json().get("error", {}).get("status") or status)
    except (ValueError, AttributeError):
        reason = str(status)
    if status == 429:
        raise PlacesError("rate_limited", f"Google asked us to slow down ({what})", retry=True)
    if status >= 500:
        raise PlacesError(
            "unavailable", f"Places API is unavailable ({what}: {status})", retry=True
        )
    if status in (401, 403):
        raise PlacesError("key_refused", f"Google refused the API key ({what}: {reason})")
    if status == 404:
        raise PlacesError("not_found", f"Google has no such place ({what})")
    raise PlacesError("refused", f"Places API refused the request ({what}: {reason})")


class LivePlaces:
    simulated = False

    def __init__(self, key: SecretStr, http: httpx.AsyncClient) -> None:
        self._key = key
        self._http = http

    def _headers(self, mask: str) -> dict[str, str]:
        return {
            "X-Goog-Api-Key": self._key.get_secret_value(),
            "X-Goog-FieldMask": mask,
            "Accept": "application/json",
        }

    async def _call(self, method: str, url: str, mask: str, what: str, **kw: Any) -> dict[str, Any]:
        try:
            response = await self._http.request(
                method, url, headers=self._headers(mask), timeout=TIMEOUT, **kw
            )
        except httpx.HTTPError as err:
            raise PlacesError(
                "network", f"Places API could not be reached ({what})", retry=True
            ) from err
        _raise_for(response, what)
        try:
            body = response.json()
        except ValueError as err:
            raise PlacesError("bad_answer", f"Places API sent no JSON ({what})") from err
        return body if isinstance(body, dict) else {}

    async def find(self, query: str, region: str, language: str) -> list[Candidate]:
        body = await self._call(
            "POST",
            f"{BASE}/places:searchText",
            "places.id,places.displayName,places.formattedAddress",
            "find",
            json={
                "textQuery": query,
                "regionCode": region,
                "languageCode": language,
                "pageSize": 10,
            },
        )
        out = []
        for p in body.get("places") or []:
            if isinstance(p, dict) and isinstance(p.get("id"), str):
                name = (p.get("displayName") or {}).get("text") or ""
                out.append(Candidate(p["id"], str(name), str(p.get("formattedAddress") or "")))
        return out

    async def centre(self, place_id: str) -> Point:
        body = await self._call("GET", f"{BASE}/places/{place_id}", "location", "centre")
        loc = body.get("location") or {}
        try:
            return Point(float(loc["latitude"]), float(loc["longitude"]))
        except (KeyError, TypeError, ValueError) as err:
            raise PlacesError("no_location", "Google gave no location for the place") from err

    async def ranking(
        self,
        keyword: str,
        at: Point,
        radius_m: int,
        region: str,
        language: str,
        look_for: str,
    ) -> list[str]:
        request: dict[str, Any] = {
            "textQuery": keyword,
            "regionCode": region,
            "languageCode": language,
            "pageSize": PAGE,
            "locationBias": {
                "circle": {
                    "center": {"latitude": at.latitude, "longitude": at.longitude},
                    "radius": float(min(max(radius_m, 1), MAX_RADIUS_M)),
                }
            },
        }
        ids: list[str] = []
        for _ in range(MAX_PAGES):
            body = await self._call(
                "POST",
                f"{BASE}/places:searchText",
                "places.id,nextPageToken",
                "ranking",
                json=request,
            )
            ids += [
                p["id"]
                for p in body.get("places") or []
                if isinstance(p, dict) and isinstance(p.get("id"), str)
            ]
            token = body.get("nextPageToken")
            if look_for in ids or not isinstance(token, str) or not token:
                break
            # Every other parameter must match the first call (the docs).
            request = {**request, "pageToken": token}
        return ids

    async def names(self, place_ids: list[str], language: str) -> dict[str, str]:
        out = {}
        for pid in place_ids:
            body = await self._call(
                "GET",
                f"{BASE}/places/{pid}",
                "displayName",
                "names",
                params={"languageCode": language},
            )
            out[pid] = str((body.get("displayName") or {}).get("text") or "")
        return out


# --- the twin ---------------------------------------------------------------------------

DEMO_CENTRE: Final = Point(28.6315, 77.2167)  # Connaught Place, New Delhi
DEMO_SELF: Final = "demo-self-place-0000"
DEMO_RIVALS: Final = (
    "Sample Holidays",
    "Example Tours",
    "Demo Travels",
    "Placeholder Trips",
    "Model Journeys",
    "Specimen Getaways",
)


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:8], 16)


class SimulatedPlaces:
    """Google as a demo: the business ranks well near its own shop and drops further out,
    with some noise from the keyword and the point, the same every time for the same
    input. Rival IDs are ``demo-rival-<n>``."""

    simulated = True

    def __init__(self, brand: str) -> None:
        self.brand = brand

    async def find(self, query: str, region: str, language: str) -> list[Candidate]:
        return [
            Candidate(DEMO_SELF, self.brand, "Connaught Place, New Delhi (sample)"),
            Candidate("demo-rival-0000000001", DEMO_RIVALS[0], "Karol Bagh, New Delhi (sample)"),
        ]

    async def centre(self, place_id: str) -> Point:
        return DEMO_CENTRE

    async def ranking(
        self,
        keyword: str,
        at: Point,
        radius_m: int,
        region: str,
        language: str,
        look_for: str,
    ) -> list[str]:
        dy = (at.latitude - DEMO_CENTRE.latitude) * 111_320
        dx = (at.longitude - DEMO_CENTRE.longitude) * 111_320 * math.cos(math.radians(at.latitude))
        km = math.hypot(dx, dy) / 1000
        noise = _seed(keyword.lower(), round(at.latitude, 5), round(at.longitude, 5)) % 7
        # Right at the shop it is first or second; further out the noise grows.
        place = 1 + int(km * km * 1.6) + (noise - 3 if km > 0.5 else noise % 2)
        rivals = [f"demo-rival-{n:010d}" for n in range(1, PAGE * MAX_PAGES + 1)]
        start = _seed(keyword.lower(), round(at.latitude, 3)) % len(DEMO_RIVALS)
        rivals = rivals[start:] + rivals[:start]
        if place > PAGE * MAX_PAGES:
            return rivals
        place = max(place, 1)
        return [*rivals[: place - 1], look_for, *rivals[place - 1 : PAGE * MAX_PAGES - 1]]

    async def names(self, place_ids: list[str], language: str) -> dict[str, str]:
        out = {}
        for pid in place_ids:
            if pid == DEMO_SELF:
                out[pid] = self.brand
            elif pid.startswith("demo-rival-"):
                n = int(pid.rsplit("-", 1)[1])
                out[pid] = (
                    f"{DEMO_RIVALS[(n - 1) % len(DEMO_RIVALS)]} {1 + (n - 1) // len(DEMO_RIVALS)}"
                )
        return out


def places_for(
    realm: str, key: SecretStr | None, http: httpx.AsyncClient | None, brand: str
) -> Places | None:
    """The twin for demo; the live client when the platform has a key; else none."""
    if realm == "demo":
        return SimulatedPlaces(brand)
    if realm == "live" and key is not None and http is not None:
        return LivePlaces(key, http)
    return None
