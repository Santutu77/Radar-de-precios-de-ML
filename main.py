"""RadarOfertas ML - Desktop entry point and main tabbed window."""

from __future__ import annotations

from typing import Any

import customtkinter as ctk

from config_manager import SITES_INFO, ConfigManager
from currency_converter import CurrencyConverter
from database import DatabaseManager
from ml_api import MercadoLibreClient
from notifier import TelegramNotifier
from ui_components import PALETTE
from ui_explorer import ExplorerTab
from ui_settings import SettingsTab
from ui_tracker import TrackerTab


class RadarOfertasApp(ctk.CTk):
    """Main application window for RadarOfertas ML."""

    def __init__(self) -> None:
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("RadarOfertas ML · Monitor de Ofertas y Precios Históricos")
        self.geometry("1320x820")
        self.minsize(1100, 680)
        self.configure(fg_color=PALETTE["bg_root"])

        # Core services
        self.config_manager = ConfigManager()
        self.db = DatabaseManager()
        self.ml_client = MercadoLibreClient(self.config_manager)
        self.converter = CurrencyConverter(self.config_manager)
        self.notifier = TelegramNotifier(self.config_manager)

        self._build_layout()

        # Subscribe to background currency updates and start 20-min loop
        self.converter.add_listener(self._on_rate_updated_bg)
        self.converter.start_background_updates()

        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_layout(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # --- Top Header Bar ---
        header = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=0,
            height=58,
            border_width=1,
            border_color=PALETTE["border"],
        )
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        brand_box = ctk.CTkFrame(header, fg_color="transparent")
        brand_box.grid(row=0, column=0, padx=16, pady=10, sticky="w")

        ctk.CTkLabel(
            brand_box,
            text="RadarOfertas ML",
            font=("Segoe UI", 18, "bold"),
            text_color=PALETTE["text_primary"],
        ).pack(side="left", padx=(0, 10))

        self.site_badge = ctk.CTkLabel(
            brand_box,
            text="",
            corner_radius=8,
            fg_color=PALETTE["bg_card"],
            text_color=PALETTE["text_secondary"],
            font=("Segoe UI", 11, "bold"),
            padx=8,
            pady=3,
        )
        self.site_badge.pack(side="left")

        # Right side: Live USD Rate Indicator + Small Refresh Button
        rate_box = ctk.CTkFrame(
            header,
            fg_color=PALETTE["bg_card"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        rate_box.grid(row=0, column=2, padx=16, pady=10, sticky="e")

        self.rate_indicator_lbl = ctk.CTkLabel(
            rate_box,
            text="Cotización USD: cargando...",
            font=("Segoe UI", 12, "bold"),
            text_color="#4ade80",
            padx=10,
            pady=4,
        )
        self.rate_indicator_lbl.pack(side="left")

        self.header_refresh_btn = ctk.CTkButton(
            rate_box,
            text="↻",
            width=28,
            height=26,
            corner_radius=8,
            font=("Segoe UI", 13, "bold"),
            fg_color=PALETTE["bg_panel"],
            hover_color=PALETTE["border"],
            command=self._manual_refresh_rate,
        )
        self.header_refresh_btn.pack(side="left", padx=(0, 6), pady=4)

        # --- Tabbed Navigation ---
        self.tabview = ctk.CTkTabview(
            self,
            fg_color=PALETTE["bg_root"],
            segmented_button_fg_color=PALETTE["bg_panel"],
            segmented_button_selected_color=PALETTE["accent"],
            segmented_button_selected_hover_color=PALETTE["accent_hover"],
            segmented_button_unselected_color=PALETTE["bg_panel"],
            segmented_button_unselected_hover_color=PALETTE["bg_card"],
            text_color=PALETTE["text_primary"],
        )
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=12, pady=(6, 10))

        tab_explorer = self.tabview.add("🔍 Explorador de Ofertas")
        tab_tracker = self.tabview.add("📉 Radar de Seguimiento")
        tab_settings = self.tabview.add("⚙️ Configuración")

        for t in (tab_explorer, tab_tracker, tab_settings):
            t.grid_columnconfigure(0, weight=1)
            t.grid_rowconfigure(0, weight=1)

        self.tracker_view = TrackerTab(
            tab_tracker,
            config=self.config_manager,
            ml_client=self.ml_client,
            converter=self.converter,
            db=self.db,
            notifier=self.notifier,
            on_item_deleted=self._on_tracker_changed,
        )
        self.tracker_view.grid(row=0, column=0, sticky="nsew")

        self.explorer_view = ExplorerTab(
            tab_explorer,
            config=self.config_manager,
            ml_client=self.ml_client,
            converter=self.converter,
            db=self.db,
            on_item_tracked=self.tracker_view.reload_items,
        )
        self.explorer_view.grid(row=0, column=0, sticky="nsew")

        self.settings_view = SettingsTab(
            tab_settings,
            config=self.config_manager,
            ml_client=self.ml_client,
            converter=self.converter,
            notifier=self.notifier,
            on_settings_applied=self._on_settings_applied,
        )
        self.settings_view.grid(row=0, column=0, sticky="nsew")

        self._update_header_badges(self.converter.get_rate_info())

    def _on_tracker_changed(self) -> None:
        self.explorer_view.sync_tracked_buttons()

    def _on_settings_applied(self) -> None:
        self._update_header_badges(self.converter.get_rate_info())

    def _manual_refresh_rate(self) -> None:
        self.header_refresh_btn.configure(state="disabled")
        self.rate_indicator_lbl.configure(
            text="Actualizando USD...", text_color=PALETTE["text_secondary"]
        )
        self.converter.refresh_async(
            on_done=lambda _info: self.after(
                0, lambda: self.header_refresh_btn.configure(state="normal")
            )
        )

    def _on_rate_updated_bg(self, info: dict[str, Any]) -> None:
        # Ensure all UI updates run safely on Tkinter main thread
        try:
            self.after(0, lambda i=info: self._apply_rate_to_ui(i))
        except Exception:
            pass

    def _apply_rate_to_ui(self, info: dict[str, Any]) -> None:
        self._update_header_badges(info)
        self.explorer_view.refresh_usd_badges()
        self.tracker_view.refresh_usd_badges()
        self.settings_view.update_rate_display(info)

    def _update_header_badges(self, info: dict[str, Any]) -> None:
        site_id = str(self.config_manager.get("site_id", "MLA") or "MLA").upper()
        meta = SITES_INFO.get(site_id, SITES_INFO["MLA"])
        self.site_badge.configure(text=f"{site_id} · {meta['name']}")

        badge_text = CurrencyConverter.format_rate_badge(info)
        color = PALETTE["warn_fg"] if info.get("error") else "#4ade80"
        self.rate_indicator_lbl.configure(text=badge_text, text_color=color)

    def _on_close(self) -> None:
        self.converter.stop()
        self.destroy()


def main() -> None:
    app = RadarOfertasApp()
    app.mainloop()


if __name__ == "__main__":
    main()
