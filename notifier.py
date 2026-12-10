"""Optional Telegram Bot API notifications for price drops and test alerts."""

from __future__ import annotations

from html import escape
from typing import Any

import requests

from config_manager import ConfigManager, SITES_INFO


class TelegramNotifierError(Exception):
    """Raised when Telegram configuration is invalid or the API rejects the message."""


class TelegramNotifier:
    """Sends formatted Telegram messages using Bot API."""

    def __init__(self, config: ConfigManager, timeout: float = 10.0) -> None:
        self.config = config
        self.timeout = timeout

    def is_configured(self) -> bool:
        token = str(self.config.get("telegram_bot_token", "") or "").strip()
        chat_id = str(self.config.get("telegram_chat_id", "") or "").strip()
        return bool(token and chat_id)

    def send_message(
        self,
        text: str,
        bot_token: str | None = None,
        chat_id: str | None = None,
    ) -> None:
        token = (
            bot_token
            if bot_token is not None
            else str(self.config.get("telegram_bot_token", "") or "")
        ).strip()
        target_chat = (
            chat_id
            if chat_id is not None
            else str(self.config.get("telegram_chat_id", "") or "")
        ).strip()

        if not token or not target_chat:
            raise TelegramNotifierError(
                "Ingresá Bot Token y Chat ID de Telegram antes de enviar."
            )

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            resp = requests.post(
                url,
                json={
                    "chat_id": target_chat,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise TelegramNotifierError(
                f"Error de red al contactar Telegram: {exc}"
            ) from exc

        if resp.status_code != 200:
            detail = resp.text[:200]
            try:
                detail = resp.json().get("description", detail)
            except ValueError:
                pass
            raise TelegramNotifierError(
                f"Telegram devolvió HTTP {resp.status_code}: {detail}"
            )

    def send_test_message(
        self, bot_token: str | None = None, chat_id: str | None = None
    ) -> None:
        msg = (
            "<b>RadarOfertas ML</b>\n"
            "Conexión con Telegram verificada correctamente.\n"
            "Recibirás alertas aquí cuando un producto monitoreado marque un nuevo mínimo histórico."
        )
        self.send_message(msg, bot_token=bot_token, chat_id=chat_id)

    def notify_price_drop(
        self,
        item: dict[str, Any],
        old_min_price: float,
        new_price: float,
        usd_rate: float | None,
    ) -> bool:
        """Send automatic price-drop alert if enabled and Telegram is configured."""
        if not self.config.get("telegram_notify_on_drop", True):
            return False
        if not self.is_configured():
            return False

        site_id = str(item.get("site_id") or "MLA")
        currency = str(item.get("currency_id") or SITES_INFO.get(site_id, {}).get("currency", "ARS"))
        symbol = SITES_INFO.get(site_id, {}).get("symbol", "$")

        drop_pct = (
            ((old_min_price - new_price) / old_min_price) * 100.0
            if old_min_price > 0
            else 0.0
        )

        new_local_str = f"{symbol}{new_price:,.2f} {currency}"
        old_local_str = f"{symbol}{old_min_price:,.2f} {currency}"
        usd_line = ""
        if usd_rate and usd_rate > 0:
            new_usd = new_price / usd_rate
            old_usd = old_min_price / usd_rate
            usd_line = (
                f"\nEquivalente USD: <b>US$ {new_usd:,.2f}</b> "
                f"(antes US$ {old_usd:,.2f})"
            )

        title_safe = escape(str(item.get("title") or item.get("item_id") or "Producto"))
        permalink = str(item.get("permalink") or "")
        link_line = f'\n<a href="{escape(permalink)}">Ver publicación en Mercado Libre</a>' if permalink else ""

        msg = (
            f"<b>📉 ¡Nuevo Mínimo Histórico! (-{drop_pct:.1f}%)</b>\n"
            f"{title_safe}\n\n"
            f"Precio actual: <b>{new_local_str}</b>\n"
            f"Mínimo anterior: {old_local_str}"
            f"{usd_line}"
            f"{link_line}"
        )
        self.send_message(msg)
        return True
