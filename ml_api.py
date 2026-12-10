"""Mercado Libre API client with OAuth 2.0 client_credentials and offer classifier."""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable

import requests

from config_manager import ConfigManager


API_BASE_URL = "https://api.mercadolibre.com"
TOKEN_URL = f"{API_BASE_URL}/oauth/token"

TIER_DEFINITIONS: list[dict[str, Any]] = [
    {
        "key": "tramo_1",
        "code": "Tramo 1",
        "label": "Oferta Leve",
        "range_label": "1% - 15%",
        "min": 1.0,
        "max": 15.0,
        "bg": "#1e3a8a",
        "fg": "#93c5fd",
    },
    {
        "key": "tramo_2",
        "code": "Tramo 2",
        "label": "Buena Oferta",
        "range_label": "15.01% - 35%",
        "min": 15.0001,
        "max": 35.0,
        "bg": "#065f46",
        "fg": "#6ee7b7",
    },
    {
        "key": "tramo_3",
        "code": "Tramo 3",
        "label": "Oferta Agresiva",
        "range_label": "35.01% - 59.99%",
        "min": 35.0001,
        "max": 59.9999,
        "bg": "#9a3412",
        "fg": "#fdba74",
    },
    {
        "key": "tramo_4",
        "code": "Tramo 4",
        "label": "Imperdible / Posible Error",
        "range_label": "60%+",
        "min": 60.0,
        "max": 100.0,
        "bg": "#7f1d1d",
        "fg": "#fca5a5",
    },
]

_ITEM_ID_PATTERN = re.compile(r"(ML[A-Z])-?(\d{6,14})", re.IGNORECASE)


class MercadoLibreAPIError(Exception):
    """Raised when Mercado Libre API returns an error or credentials are missing."""


def calculate_discount_pct(price: float | None, original_price: float | None) -> float:
    """Calculate real percentage discount comparing original_price vs price."""
    if not price or not original_price or price <= 0 or original_price <= price:
        return 0.0
    return round(((original_price - price) / original_price) * 100.0, 2)


def classify_discount_tier(discount_pct: float) -> dict[str, Any]:
    """Classify a discount percentage into Tramo 1..4 or Sin Tramo."""
    if discount_pct >= 60.0:
        return TIER_DEFINITIONS[3]
    if discount_pct > 35.0:
        return TIER_DEFINITIONS[2]
    if discount_pct > 15.0:
        return TIER_DEFINITIONS[1]
    if discount_pct >= 1.0:
        return TIER_DEFINITIONS[0]
    if discount_pct > 0.0:
        return {
            "key": "tramo_0",
            "code": "Mínima",
            "label": "Descuento <1%",
            "range_label": "<1%",
            "bg": "#334155",
            "fg": "#cbd5e1",
        }
    return {
        "key": "none",
        "code": "Sin Descuento",
        "label": "Precio Regular",
        "range_label": "0%",
        "bg": "#1e293b",
        "fg": "#94a3b8",
    }


def extract_item_id(text: str) -> str | None:
    """Extract a normalized Mercado Libre item ID (e.g. MLA123456789) from URL or raw ID."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    match = _ITEM_ID_PATTERN.search(cleaned)
    if not match:
        return None
    return f"{match.group(1).upper()}{match.group(2)}"


class MercadoLibreClient:
    """Client for Mercado Libre OAuth 2.0 client_credentials and item/search endpoints."""

    def __init__(self, config: ConfigManager, timeout: float = 15.0) -> None:
        self.config = config
        self.timeout = timeout
        self._token_lock = threading.RLock()
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json"})

    def _get_credentials(self) -> tuple[str, str]:
        client_id = str(self.config.get("ml_client_id", "") or "").strip()
        client_secret = str(self.config.get("ml_client_secret", "") or "").strip()
        if not client_id or not client_secret:
            raise MercadoLibreAPIError(
                "Faltan Client ID y/o Client Secret en Configuración."
            )
        return client_id, client_secret

    def authenticate(self, force_refresh: bool = False) -> str:
        """Obtain or reuse a valid OAuth 2.0 access_token via client_credentials."""
        with self._token_lock:
            token = str(self.config.get("ml_access_token", "") or "").strip()
            expires_at = float(self.config.get("ml_token_expires_at", 0.0) or 0.0)
            now = time.time()

            if not force_refresh and token and expires_at > now + 60:
                return token

            client_id, client_secret = self._get_credentials()
            try:
                resp = self._session.post(
                    TOKEN_URL,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": client_id,
                        "client_secret": client_secret,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise MercadoLibreAPIError(
                    f"Error de red al autenticar con Mercado Libre: {exc}"
                ) from exc

            if resp.status_code != 200:
                detail = self._parse_error(resp)
                raise MercadoLibreAPIError(
                    f"Autenticación rechazada (HTTP {resp.status_code}): {detail}"
                )

            payload = resp.json()
            access_token = payload.get("access_token")
            expires_in = float(payload.get("expires_in", 21600))
            if not access_token:
                raise MercadoLibreAPIError(
                    "La respuesta OAuth de Mercado Libre no incluyó access_token."
                )

            self.config.update(
                {
                    "ml_access_token": access_token,
                    "ml_token_expires_at": now + expires_in,
                }
            )
            return str(access_token)

    def test_connection(self) -> dict[str, Any]:
        """Force token generation and test a lightweight API call."""
        token = self.authenticate(force_refresh=True)
        site_id = str(self.config.get("site_id", "MLA") or "MLA")
        data = self._request_json("GET", f"/sites/{site_id}", token_override=token)
        return {
            "ok": True,
            "site_id": data.get("id", site_id),
            "site_name": data.get("name", site_id),
            "default_currency_id": data.get("default_currency_id", ""),
        }

    def _request_json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        token_override: str | None = None,
    ) -> Any:
        url = f"{API_BASE_URL}{path}"
        token = token_override or self.authenticate(force_refresh=False)

        for attempt in range(2):
            headers = {"Authorization": f"Bearer {token}"}
            try:
                resp = self._session.request(
                    method, url, params=params, headers=headers, timeout=self.timeout
                )
            except requests.RequestException as exc:
                raise MercadoLibreAPIError(
                    f"Error de conexión con Mercado Libre: {exc}"
                ) from exc

            if resp.status_code == 401 and attempt == 0 and token_override is None:
                token = self.authenticate(force_refresh=True)
                continue

            if resp.status_code >= 400:
                detail = self._parse_error(resp)
                raise MercadoLibreAPIError(
                    f"Error HTTP {resp.status_code} en {path}: {detail}"
                )

            return resp.json()

        raise MercadoLibreAPIError("No se pudo completar la solicitud tras renovar el token.")

    @staticmethod
    def _parse_error(resp: requests.Response) -> str:
        try:
            body = resp.json()
            if isinstance(body, dict):
                return str(
                    body.get("message")
                    or body.get("error_description")
                    or body.get("error")
                    or resp.text[:200]
                )
        except ValueError:
            pass
        return resp.text[:200] or "Error desconocido"

    @staticmethod
    def normalize_search_item(raw: dict[str, Any], site_id: str) -> dict[str, Any]:
        """Extract standardized offer fields from a Mercado Libre search result."""
        price = float(raw.get("price") or 0.0)
        original_raw = raw.get("original_price")
        original_price = float(original_raw) if original_raw is not None else None
        discount_pct = calculate_discount_pct(price, original_price)
        tier = classify_discount_tier(discount_pct)

        seller = raw.get("seller") or {}
        seller_rep = raw.get("seller_reputation") or seller.get("seller_reputation") or {}
        rep_level = str(seller_rep.get("level_id") or "")

        shipping = raw.get("shipping") or {}
        free_shipping = bool(shipping.get("free_shipping", False))

        return {
            "id": str(raw.get("id") or ""),
            "site_id": str(raw.get("site_id") or site_id),
            "title": str(raw.get("title") or "Sin título"),
            "price": price,
            "original_price": original_price,
            "discount_pct": discount_pct,
            "tier": tier,
            "currency_id": str(raw.get("currency_id") or ""),
            "condition": str(raw.get("condition") or ""),
            "free_shipping": free_shipping,
            "seller_reputation": rep_level,
            "thumbnail": str(raw.get("thumbnail") or ""),
            "permalink": str(raw.get("permalink") or ""),
            "status": str(raw.get("status") or "active"),
        }

    def search_offers(
        self,
        keywords_raw: str,
        site_id: str,
        total_limit: int = 50,
        only_with_discount: bool = True,
        only_free_shipping: bool = False,
        only_green_rep: bool = False,
        only_new: bool = False,
        min_price: float | None = None,
        max_price: float | None = None,
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Search one or multiple comma-separated keywords, filter, classify, and sort."""
        terms = [t.strip() for t in (keywords_raw or "").split(",") if t.strip()]
        if not terms:
            raise MercadoLibreAPIError("Ingresá al menos una palabra clave para buscar.")

        per_page = 50
        max_per_term = max(1, int(total_limit))
        seen_ids: set[str] = set()
        results: list[dict[str, Any]] = []

        for idx, term in enumerate(terms, start=1):
            fetched_for_term = 0
            offset = 0
            while fetched_for_term < max_per_term:
                batch_limit = min(per_page, max_per_term - fetched_for_term)
                if progress_cb:
                    progress_cb(
                        f"Buscando '{term}' ({idx}/{len(terms)}) · offset {offset}..."
                    )

                params: dict[str, Any] = {
                    "q": term,
                    "offset": offset,
                    "limit": batch_limit,
                }
                if only_free_shipping:
                    params["shipping_cost"] = "free"
                if only_new:
                    params["condition"] = "new"

                data = self._request_json(
                    "GET", f"/sites/{site_id}/search", params=params
                )
                raw_items = data.get("results") or []
                if not raw_items:
                    break

                for raw in raw_items:
                    item_id = str(raw.get("id") or "")
                    if not item_id or item_id in seen_ids:
                        continue
                    seen_ids.add(item_id)

                    item = self.normalize_search_item(raw, site_id=site_id)
                    if item["price"] <= 0:
                        continue
                    if only_with_discount and item["discount_pct"] <= 0:
                        continue
                    if only_free_shipping and not item["free_shipping"]:
                        continue
                    if only_green_rep and item["seller_reputation"] != "5_green":
                        continue
                    if only_new and item["condition"] != "new":
                        continue
                    if min_price is not None and item["price"] < min_price:
                        continue
                    if max_price is not None and item["price"] > max_price:
                        continue

                    results.append(item)

                fetched_for_term += len(raw_items)
                paging = data.get("paging") or {}
                total_available = int(paging.get("total") or 0)
                offset += len(raw_items)
                if len(raw_items) < batch_limit or offset >= total_available:
                    break

        results.sort(key=lambda x: (x["discount_pct"], -x["price"]), reverse=True)
        return results

    def get_item(self, item_id_or_url: str) -> dict[str, Any]:
        """Fetch individual item details by ID or Mercado Libre URL."""
        item_id = extract_item_id(item_id_or_url)
        if not item_id:
            raise MercadoLibreAPIError(
                "No se reconoció un ID válido de Mercado Libre (ej: MLA123456789)."
            )

        try:
            raw = self._request_json("GET", f"/items/{item_id}")
        except MercadoLibreAPIError as exc:
            # Handle catalog URLs (/p/MLA...) where /items/ returns 404 by checking /products/
            if "HTTP 404" in str(exc):
                raw = self._try_catalog_product_fallback(item_id, original_exc=exc)
            else:
                raise

        price = float(raw.get("price") or 0.0)
        orig_raw = raw.get("original_price")
        original_price = float(orig_raw) if orig_raw is not None else None
        discount_pct = calculate_discount_pct(price, original_price)
        shipping = raw.get("shipping") or {}

        return {
            "id": str(raw.get("id") or item_id),
            "site_id": str(raw.get("site_id") or item_id[:3]),
            "title": str(raw.get("title") or "Sin título"),
            "price": price,
            "original_price": original_price,
            "discount_pct": discount_pct,
            "tier": classify_discount_tier(discount_pct),
            "currency_id": str(raw.get("currency_id") or ""),
            "condition": str(raw.get("condition") or ""),
            "free_shipping": bool(shipping.get("free_shipping", False)),
            "seller_reputation": "",
            "thumbnail": str(raw.get("thumbnail") or ""),
            "permalink": str(raw.get("permalink") or ""),
            "status": str(raw.get("status") or "active"),
        }

    def _try_catalog_product_fallback(
        self, product_id: str, original_exc: MercadoLibreAPIError
    ) -> dict[str, Any]:
        try:
            prod = self._request_json("GET", f"/products/{product_id}")
        except MercadoLibreAPIError:
            raise original_exc

        buy_box = prod.get("buy_box_winner") or {}
        winner_item_id = buy_box.get("item_id")
        if winner_item_id:
            return self._request_json("GET", f"/items/{winner_item_id}")
        raise original_exc
