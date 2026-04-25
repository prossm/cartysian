"""Instacart Developer Platform API client.

The platform generates a *shoppable URL*, not an order. Final checkout still
happens in Instacart's app/web. This module wraps the two endpoints we need:

* POST /idp/v1/products/products_link  -> create a shopping_list page
* GET  /idp/v1/retailers               -> look up retailer keys by postal code
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

import httpx

from config import env_config

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15.0
PRODUCTS_LINK_PATH = "/idp/v1/products/products_link"
RETAILERS_PATH = "/idp/v1/retailers"


class InstacartError(RuntimeError):
    def __init__(self, message: str, *, status: int | None = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class ShoppingListResult:
    url: str
    raw: dict


def _client() -> httpx.Client:
    cfg = env_config()
    if not cfg.instacart_api_key or cfg.instacart_api_key.startswith("keys.REPLACE"):
        raise InstacartError("INSTACART_API_KEY is not configured")
    headers = {
        "Authorization": f"Bearer {cfg.instacart_api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    return httpx.Client(base_url=cfg.instacart_base_url, headers=headers, timeout=DEFAULT_TIMEOUT)


def _redact_for_log(headers: dict) -> dict:
    return {k: ("<redacted>" if k.lower() == "authorization" else v) for k, v in headers.items()}


def build_line_items(items: list[dict]) -> list[dict]:
    """Convert our internal item dicts to Instacart line_items.

    Each input dict expects keys: name, quantity, unit, preferred_brand,
    upcs (list[str]), display_text. Missing/empty fields are omitted.
    """
    out: list[dict] = []
    for it in items:
        line: dict[str, Any] = {
            "name": it["name"],
            "quantity": it.get("quantity") or 1,
        }
        if it.get("unit"):
            line["unit"] = it["unit"]
        if it.get("display_text"):
            line["display_text"] = it["display_text"]

        filters: dict[str, Any] = {}
        brand = (it.get("preferred_brand") or "").strip()
        if brand:
            filters["brand_filters"] = [brand]
        upcs = [u for u in (it.get("upcs") or []) if u]
        if upcs:
            filters["upc_filters"] = upcs
        if filters:
            line["filters"] = filters
        out.append(line)
    return out


def build_request_payload(
    *,
    title: str,
    line_items: list[dict],
    expires_in_days: int,
) -> dict:
    return {
        "title": title,
        "link_type": "shopping_list",
        "expires_in": int(expires_in_days),
        "line_items": line_items,
        "landing_page_configuration": {"enable_pantry_items": True},
    }


def _append_retailer(url: str, retailer_key: str) -> str:
    if not retailer_key:
        return url
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["retailer_key"] = retailer_key
    return urlunparse(parsed._replace(query=urlencode(query)))


def create_shopping_list(
    *,
    title: str,
    line_items: list[dict],
    expires_in_days: int = 7,
    retailer_key: str | None = None,
) -> ShoppingListResult:
    """Call products_link and return the shoppable URL (with retailer appended)."""
    body = build_request_payload(
        title=title, line_items=line_items, expires_in_days=expires_in_days
    )
    log.info(
        "Instacart products_link request title=%r items=%d retailer=%s",
        title,
        len(line_items),
        retailer_key,
    )

    last_exc: Exception | None = None
    for attempt in (1, 2):
        try:
            with _client() as c:
                resp = c.post(PRODUCTS_LINK_PATH, json=body)
            if resp.status_code == 429 and attempt == 1:
                delay = float(resp.headers.get("Retry-After", "2"))
                log.warning("Instacart 429; retrying after %ss", delay)
                time.sleep(min(delay, 30.0))
                continue
            if resp.status_code >= 400:
                snippet = resp.text[:1000]
                raise InstacartError(
                    f"Instacart API {resp.status_code}: {snippet}",
                    status=resp.status_code,
                    body=_safe_json(resp),
                )
            data = resp.json()
            url = (
                data.get("products_link_url")
                or data.get("url")
                or (data.get("data") or {}).get("products_link_url")
                or (data.get("data") or {}).get("url")
            )
            if not url:
                raise InstacartError(
                    "Instacart response missing URL field", status=resp.status_code, body=data
                )
            url = _append_retailer(url, retailer_key or "")
            return ShoppingListResult(url=url, raw=data)
        except httpx.HTTPError as e:
            last_exc = e
            log.exception("Instacart request failed (attempt %d)", attempt)
            if attempt == 2:
                raise InstacartError(f"Instacart request failed: {e}") from e
    if last_exc:
        raise InstacartError(str(last_exc)) from last_exc
    raise InstacartError("Instacart request failed for unknown reason")


def lookup_retailers(postal_code: str, country_code: str = "US") -> list[dict]:
    """Return the list of retailers serving a postal code."""
    params = {"postal_code": postal_code, "country_code": country_code}
    log.info("Instacart retailers lookup zip=%s", postal_code)
    with _client() as c:
        resp = c.get(RETAILERS_PATH, params=params)
    if resp.status_code >= 400:
        raise InstacartError(
            f"Instacart retailers {resp.status_code}: {resp.text[:500]}",
            status=resp.status_code,
            body=_safe_json(resp),
        )
    data = resp.json()
    if isinstance(data, dict):
        return data.get("retailers") or data.get("data") or []
    if isinstance(data, list):
        return data
    return []


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return resp.text
