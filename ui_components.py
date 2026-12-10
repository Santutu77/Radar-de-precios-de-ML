"""Shared dark-theme styling helpers and reusable widgets for RadarOfertas ML."""

from __future__ import annotations

import customtkinter as ctk

from config_manager import SITES_INFO


PALETTE = {
    "bg_root": "#0b1120",
    "bg_panel": "#111827",
    "bg_card": "#1e293b",
    "bg_card_alt": "#172033",
    "border": "#334155",
    "text_primary": "#f8fafc",
    "text_secondary": "#94a3b8",
    "text_muted": "#64748b",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "usd_bg": "#14532d",
    "usd_fg": "#4ade80",
    "danger": "#ef4444",
    "danger_bg": "#7f1d1d",
    "danger_fg": "#fca5a5",
    "warn_bg": "#78350f",
    "warn_fg": "#fcd34d",
}


def format_local_price(
    amount: float | None, currency_id: str = "", site_id: str = "MLA"
) -> str:
    """Format monetary amount in local currency cleanly."""
    if amount is None:
        return "-"
    val = float(amount)
    meta = SITES_INFO.get(site_id, SITES_INFO["MLA"])
    symbol = meta.get("symbol", "$")
    curr = currency_id or meta.get("currency", "")

    if val >= 1000 or curr in ("ARS", "CLP", "COP"):
        num_str = f"{val:,.0f}".replace(",", ".")
    else:
        num_str = f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{symbol}{num_str}"


def format_usd(usd_amount: float | None) -> str:
    """Format USD value for the green bubble badge."""
    if usd_amount is None or usd_amount <= 0:
        return "US$ --"
    return f"US$ {usd_amount:,.2f}"


class UsdBadge(ctk.CTkLabel):
    """Green pill badge displaying USD price (e.g. 'US$ 42.50')."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        usd_amount: float | None = None,
        font_size: int = 11,
        **kwargs,
    ) -> None:
        super().__init__(
            master,
            text=format_usd(usd_amount),
            corner_radius=10,
            fg_color=PALETTE["usd_bg"],
            text_color=PALETTE["usd_fg"],
            font=("Segoe UI", font_size, "bold"),
            padx=8,
            pady=2,
            **kwargs,
        )

    def set_amount(self, usd_amount: float | None) -> None:
        self.configure(text=format_usd(usd_amount))
