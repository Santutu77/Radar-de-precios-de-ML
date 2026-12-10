"""Configuration management and path resolution for RadarOfertas ML."""

from __future__ import annotations

import json
import os
import sys
import threading
from copy import deepcopy
from typing import Any


SITES_INFO: dict[str, dict[str, str]] = {
    "MLA": {
        "name": "Argentina",
        "currency": "ARS",
        "symbol": "$",
        "domain": "mercadolibre.com.ar",
    },
    "MLM": {
        "name": "México",
        "currency": "MXN",
        "symbol": "$",
        "domain": "mercadolibre.com.mx",
    },
    "MLC": {
        "name": "Chile",
        "currency": "CLP",
        "symbol": "$",
        "domain": "mercadolibre.cl",
    },
    "MCO": {
        "name": "Colombia",
        "currency": "COP",
        "symbol": "$",
        "domain": "mercadolibre.com.co",
    },
    "MLB": {
        "name": "Brasil",
        "currency": "BRL",
        "symbol": "R$",
        "domain": "mercadolivre.com.br",
    },
}

ARG_RATE_SOURCES: dict[str, str] = {
    "usdt": "USDT / Binance P2P",
    "blue": "Dólar Blue",
}

DEFAULT_CONFIG: dict[str, Any] = {
    "ml_client_id": "",
    "ml_client_secret": "",
    "ml_access_token": "",
    "ml_token_expires_at": 0.0,
    "site_id": "MLA",
    "arg_rate_source": "usdt",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "telegram_notify_on_drop": True,
    "auto_monitor_enabled": False,
    "auto_monitor_interval_min": 30,
    "cached_rates": {},
}


def get_app_dir() -> str:
    """Return the persistent directory beside the script or compiled PyInstaller .exe."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


class ConfigManager:
    """Thread-safe JSON configuration manager backed by config.json."""

    def __init__(self, config_path: str | None = None) -> None:
        self.config_path = config_path or os.path.join(get_app_dir(), "config.json")
        self._lock = threading.RLock()
        self._data: dict[str, Any] = deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> dict[str, Any]:
        """Load configuration from disk, creating config.json with defaults if missing."""
        with self._lock:
            if not os.path.exists(self.config_path):
                self._data = deepcopy(DEFAULT_CONFIG)
                self.save()
                return deepcopy(self._data)

            try:
                with open(self.config_path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                merged = deepcopy(DEFAULT_CONFIG)
                if isinstance(loaded, dict):
                    merged.update(loaded)
                self._data = merged
            except (OSError, json.JSONDecodeError):
                self._data = deepcopy(DEFAULT_CONFIG)
            return deepcopy(self._data)

    def save(self) -> None:
        """Persist current configuration atomically to disk."""
        with self._lock:
            parent = os.path.dirname(self.config_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp_path = f"{self.config_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self.config_path)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return deepcopy(self._data.get(key, default))

    def get_all(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._data)

    def set(self, key: str, value: Any, save: bool = True) -> None:
        with self._lock:
            self._data[key] = deepcopy(value)
            if save:
                self.save()

    def update(self, values: dict[str, Any], save: bool = True) -> None:
        with self._lock:
            self._data.update(deepcopy(values))
            if save:
                self.save()
