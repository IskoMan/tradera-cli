"""Thin read-only client for the official Tradera API.

All calls go through REST v4 (the old XML API is being shut down; Tradera mail 2026-12-03).
Search is POST /v4/search/advanced, item details and reference data are GETs.

Credentials (free developer account, https://api.tradera.com/register):
env TRADERA_APP_ID / TRADERA_APP_KEY, else ~/.config/tradera-cli/env (KEY=VALUE lines).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

REST_URL = "https://api.tradera.com/v4"
CONFIG_FILE = Path.home() / ".config" / "tradera-cli" / "env"

# SearchAdvancedRequest fields (REST v4 OpenAPI schema), camelCase JSON keys.
ADVANCED_FIELDS = [
    "searchWords", "categoryId", "searchInDescription", "mode", "priceMinimum",
    "priceMaximum", "bidsMinimum", "bidsMaximum", "zipCode", "countyId", "alias",
    "orderBy", "itemStatus", "itemType", "onlyAuctionsWithBuyNow",
    "onlyItemsWithThumbnail", "itemsPerPage", "pageNumber", "itemCondition", "sellerType",
]

# String enums: probed live 2026-09-28 and documented in the REST v4 schema.
ORDER_BY = [
    "Relevance", "PriceAscending", "PriceDescending", "EndDateAscending",
    "EndDateDescending", "BidsAscending", "BidsDescending",
]
ITEM_TYPES = ["All", "Auction", "BuyItNow"]
ITEM_CONDITIONS = ["All", "OnlyNew", "OnlySecondHand"]
SELLER_TYPES = ["All", "Private", "Company"]


class CredentialsMissing(RuntimeError):
    pass


def credentials() -> tuple[str, str]:
    app_id, app_key = os.environ.get("TRADERA_APP_ID"), os.environ.get("TRADERA_APP_KEY")
    if not (app_id and app_key) and CONFIG_FILE.exists():
        vals = dict(
            line.split("=", 1)
            for line in CONFIG_FILE.read_text().splitlines()
            if "=" in line and not line.lstrip().startswith("#")
        )
        app_id = app_id or vals.get("TRADERA_APP_ID", "").strip()
        app_key = app_key or vals.get("TRADERA_APP_KEY", "").strip()
    if not (app_id and app_key):
        raise CredentialsMissing(
            "no Tradera credentials: register at https://api.tradera.com/register, "
            f"then put TRADERA_APP_ID=... and TRADERA_APP_KEY=... in {CONFIG_FILE}"
        )
    return app_id, app_key


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(60, connect=10),
        # Force IPv4: the dev machine's IPv6 default route is black-holed and httpx has no
        # happy-eyeballs, so an AAAA-first answer stalls every connect.
        transport=httpx.HTTPTransport(local_address="0.0.0.0"),
    )


def build_request(request: dict[str, Any]) -> dict[str, Any]:
    unknown = set(request) - set(ADVANCED_FIELDS)
    if unknown:
        raise ValueError(f"unknown search/advanced fields: {sorted(unknown)}")
    return {k: v for k, v in request.items() if v is not None}


def parse_search_response(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("errors"):
        raise RuntimeError(f"search errors: {data['errors']}")
    return {
        "total_items": data.get("totalNumberOfItems") or 0,
        "total_pages": data.get("totalNumberOfPages") or 0,
        "items": data.get("items") or [],
    }


def _headers() -> dict[str, str]:
    app_id, app_key = credentials()
    return {"X-App-Id": app_id, "X-App-Key": app_key}


def _check(resp: httpx.Response) -> None:
    if resp.status_code >= 400:
        raise RuntimeError(f"HTTP {resp.status_code} from Tradera: {resp.text[:300]}")


def search_page(request: dict[str, Any], client: httpx.Client | None = None) -> dict[str, Any]:
    headers = _headers()
    c = client or _client()
    try:
        resp = c.post(f"{REST_URL}/search/advanced", json=build_request(request), headers=headers)
        _check(resp)
        return parse_search_response(resp.json())
    finally:
        if client is None:
            c.close()


def search(
    request: dict[str, Any], max_pages: int = 1, client: httpx.Client | None = None
) -> Iterator[dict[str, Any]]:
    """Yield items across pages (Tradera pages are 1-based)."""
    c = client or _client()
    try:
        page = 1
        while page <= max_pages:
            data = search_page({**request, "pageNumber": page}, client=c)
            yield from data["items"]
            if page >= data["total_pages"]:
                break
            page += 1
    finally:
        if client is None:
            c.close()


def rest_get(path: str, client: httpx.Client | None = None, **params: Any) -> Any:
    headers = _headers()
    c = client or _client()
    try:
        resp = c.get(f"{REST_URL}{path}", params=params or None, headers=headers)
        _check(resp)
        return resp.json()
    finally:
        if client is None:
            c.close()
