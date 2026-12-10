"""Real-time USD exchange rate manager with caching and background refresh."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any, Callable

import requests

from config_manager import ConfigManager, SITES_INFO


DOLARAPI_BLUE_URL = "https://dolarapi.com/v1/dolares/blue"
CRIPTOYA_BINANCE_P2P_URL = "https://criptoya.com/api/binancep2p/usdt/ars/0.1"
DOLARAPI_CRIPTO_URL = "https://dolarapi.com/v1/dolares/cripto"
OPEN_ER_API_URL = "https://open.er-api.com/v6/latest/USD"

REFRESH_INTERVAL_SECONDS = 20 * 60  # 20 minutes


class CurrencyConverter:
    """Manages USD conversion rates, config.json caching, and 20-min auto-refresh."""

    def __init__(self, config: ConfigManager, timeout: float = 10.0) -> None:
        self.config = config
        self.timeout = timeout
        self._lock = threading.RLock()
        self._callbacks: list[Callable[[dict[str, Any]], None]] = []
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "RadarOfertasML/1.0"})

        self._current_info: dict[str, Any] = self._load_cached_for_active()

    def _active_cache_key(
        self, site_id: str | None = None, arg_source: str | None = None
    ) -> str:
        s_id = (site_id or self.config.get("site_id", "MLA") or "MLA").upper()
        if s_id == "MLA":
            src = (arg_source or self.config.get("arg_rate_source", "usdt") or "usdt").lower()
            return f"MLA_{src}"
        return s_id

    def _load_cached_for_active(self) -> dict[str, Any]:
        site_id = str(self.config.get("site_id", "MLA") or "MLA").upper()
        arg_source = str(self.config.get("arg_rate_source", "usdt") or "usdt").lower()
        key = self._active_cache_key(site_id, arg_source)
        cached_map = self.config.get("cached_rates", {}) or {}
        entry = cached_map.get(key)
        site_meta = SITES_INFO.get(site_id, SITES_INFO["MLA"])

        if isinstance(entry, dict) and float(entry.get("rate") or 0) > 0:
            return {
                "site_id": site_id,
                "currency": site_meta["currency"],
                "symbol": site_meta["symbol"],
                "rate": float(entry["rate"]),
                "source_label": str(entry.get("source_label") or "Caché"),
                "updated_at": str(entry.get("updated_at") or ""),
                "from_cache": True,
                "error": None,
            }

        return {
            "site_id": site_id,
            "currency": site_meta["currency"],
            "symbol": site_meta["symbol"],
            "rate": None,
            "source_label": "Sin datos",
            "updated_at": "",
            "from_cache": True,
            "error": None,
        }

    def add_listener(self, callback: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def _notify_listeners(self, info: dict[str, Any]) -> None:
        with self._lock:
            listeners = list(self._callbacks)
        for cb in listeners:
            try:
                cb(info)
            except Exception:
                pass

    def get_rate_info(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._current_info)

    def get_rate(self) -> float | None:
        with self._lock:
            rate = self._current_info.get("rate")
            return float(rate) if rate and float(rate) > 0 else None

    def convert_to_usd(self, local_amount: float | None) -> float | None:
        if local_amount is None or local_amount <= 0:
            return None
        rate = self.get_rate()
        if not rate or rate <= 0:
            return None
        return round(float(local_amount) / rate, 2)

    def start_background_updates(self) -> None:
        """Start daemon thread refreshing the exchange rate every 20 minutes."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._background_loop, name="CurrencyRefreshThread", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _background_loop(self) -> None:
        self.refresh_rate()
        while not self._stop_event.wait(REFRESH_INTERVAL_SECONDS):
            self.refresh_rate()

    def refresh_async(
        self, on_done: Callable[[dict[str, Any]], None] | None = None
    ) -> None:
        def _worker() -> None:
            info = self.refresh_rate()
            if on_done:
                try:
                    on_done(info)
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def refresh_rate(self) -> dict[str, Any]:
        """Fetch live exchange rate for current site/source, falling back to cache on failure."""
        site_id = str(self.config.get("site_id", "MLA") or "MLA").upper()
        arg_source = str(self.config.get("arg_rate_source", "usdt") or "usdt").lower()
        site_meta = SITES_INFO.get(site_id, SITES_INFO["MLA"])
        currency = site_meta["currency"]

        rate: float | None = None
        source_label = ""
        error_msg: str | None = None

        try:
            if site_id == "MLA":
                if arg_source == "blue":
                    rate, source_label = self._fetch_arg_blue()
                else:
                    rate, source_label = self._fetch_arg_usdt()
            else:
                rate, source_label = self._fetch_open_er_rate(currency)
        except Exception as exc:
            error_msg = str(exc)

        if rate and rate > 0:
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cache_key = self._active_cache_key(site_id, arg_source)
            cached_map = self.config.get("cached_rates", {}) or {}
            cached_map[cache_key] = {
                "rate": round(float(rate), 4),
                "source_label": source_label,
                "updated_at": now_str,
            }
            self.config.set("cached_rates", cached_map, save=True)

            info = {
                "site_id": site_id,
                "currency": currency,
                "symbol": site_meta["symbol"],
                "rate": float(rate),
                "source_label": source_label,
                "updated_at": now_str,
                "from_cache": False,
                "error": None,
            }
        else:
            info = self._load_cached_for_active()
            info["error"] = error_msg or "No se pudo obtener la cotización."

        with self._lock:
            self._current_info = info

        self._notify_listeners(info)
        return info

    def _fetch_arg_blue(self) -> tuple[float, str]:
        resp = self._session.get(DOLARAPI_BLUE_URL, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        val = float(data.get("venta") or data.get("compra") or 0)
        if val <= 0:
            raise ValueError("DolarApi Blue devolvió un valor inválido.")
        return val, "Blue"

    def _fetch_arg_usdt(self) -> tuple[float, str]:
        # Primary: CriptoYa Binance P2P
        try:
            resp = self._session.get(CRIPTOYA_BINANCE_P2P_URL, timeout=self.timeout)
            resp.raise_for_status()
            data = resp.json()
            val = float(
                data.get("totalAsk")
                or data.get("ask")
                or data.get("totalBid")
                or data.get("bid")
                or 0
            )
            if val > 0:
                return val, "USDT"
        except Exception:
            pass

        # Automatic fallback: DolarApi Cripto
        resp = self._session.get(DOLARAPI_CRIPTO_URL, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        val = float(data.get("venta") or data.get("compra") or 0)
        if val <= 0:
            raise ValueError("No se pudo obtener cotización USDT/Cripto.")
        return val, "USDT (Cripto)"

    def _fetch_open_er_rate(self, currency_code: str) -> tuple[float, str]:
        resp = self._session.get(OPEN_ER_API_URL, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        rates = data.get("rates") or {}
        val = float(rates.get(currency_code) or 0)
        if val <= 0:
            raise ValueError(f"Moneda {currency_code} no disponible en open.er-api.com.")
        return val, "Oficial"

    @staticmethod
    def format_rate_badge(info: dict[str, Any]) -> str:
        """Format rate string for header display, e.g. '1 USD = $1.210 ARS · USDT'."""
        rate = info.get("rate")
        currency = info.get("currency", "ARS")
        symbol = info.get("symbol", "$")
        source = info.get("source_label", "")
        if not rate:
            return f"1 USD = Sin cotización ({currency})"

        rate_f = float(rate)
        if rate_f >= 100:
            formatted = f"{rate_f:,.0f}".replace(",", ".")
        else:
            formatted = f"{rate_f:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        cache_tag = " (caché)" if info.get("from_cache") else ""
        return f"1 USD = {symbol}{formatted} {currency} · {source}{cache_tag}"
