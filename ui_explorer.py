"""Explorer & Offer Classifier tab view (Pestaña 1)."""

from __future__ import annotations

import threading
import webbrowser
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from config_manager import ConfigManager
from currency_converter import CurrencyConverter
from database import DatabaseManager
from exporter import export_items
from ml_api import TIER_DEFINITIONS, MercadoLibreAPIError, MercadoLibreClient
from ui_components import PALETTE, UsdBadge, format_local_price


class ExplorerTab(ctk.CTkFrame):
    """Tab 1: Keyword search, multi-tier discount classifier, USD green pill, export."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        config: ConfigManager,
        ml_client: MercadoLibreClient,
        converter: CurrencyConverter,
        db: DatabaseManager,
        on_item_tracked: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.config = config
        self.ml_client = ml_client
        self.converter = converter
        self.db = db
        self.on_item_tracked = on_item_tracked

        self._all_results: list[dict[str, Any]] = []
        self._filtered_results: list[dict[str, Any]] = []
        self._active_tier_filter: str = "all"
        self._is_searching = False
        self._render_job_id: str | None = None
        self._row_usd_badges: list[tuple[UsdBadge, float]] = []
        self._follow_buttons: dict[str, ctk.CTkButton] = {}

        self._build_ui()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # --- Search Controls Card ---
        search_card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        search_card.grid(row=0, column=0, sticky="ew", padx=6, pady=(4, 8))
        search_card.grid_columnconfigure(0, weight=1)

        top_row = ctk.CTkFrame(search_card, fg_color="transparent")
        top_row.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        top_row.grid_columnconfigure(0, weight=1)

        self.keywords_entry = ctk.CTkEntry(
            top_row,
            placeholder_text="Palabras clave separadas por coma (ej: attack shark, mouse inalambrico, teclado mecanico)",
            height=36,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
            font=("Segoe UI", 12),
        )
        self.keywords_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.keywords_entry.bind("<Return>", lambda _e: self.start_search())

        ctk.CTkLabel(
            top_row, text="Cant:", text_color=PALETTE["text_secondary"], font=("Segoe UI", 12)
        ).grid(row=0, column=1, padx=(0, 4))

        self.limit_var = ctk.StringVar(value="50")
        self.limit_menu = ctk.CTkOptionMenu(
            top_row,
            values=["50", "100", "200"],
            variable=self.limit_var,
            width=78,
            height=36,
            fg_color=PALETTE["bg_card"],
            button_color=PALETTE["border"],
        )
        self.limit_menu.grid(row=0, column=2, padx=(0, 8))

        self.min_price_entry = ctk.CTkEntry(
            top_row,
            placeholder_text="Precio mín.",
            width=100,
            height=36,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.min_price_entry.grid(row=0, column=3, padx=(0, 6))

        self.max_price_entry = ctk.CTkEntry(
            top_row,
            placeholder_text="Precio máx.",
            width=100,
            height=36,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.max_price_entry.grid(row=0, column=4, padx=(0, 8))

        self.search_btn = ctk.CTkButton(
            top_row,
            text="Buscar Ofertas",
            width=140,
            height=36,
            font=("Segoe UI", 12, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=self.start_search,
        )
        self.search_btn.grid(row=0, column=5)

        # Quick Filter Checkboxes
        checks_row = ctk.CTkFrame(search_card, fg_color="transparent")
        checks_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))

        self.only_discount_var = ctk.BooleanVar(value=True)
        self.only_free_ship_var = ctk.BooleanVar(value=False)
        self.only_green_rep_var = ctk.BooleanVar(value=False)
        self.only_new_var = ctk.BooleanVar(value=False)

        cb_kwargs = {
            "font": ("Segoe UI", 12),
            "checkbox_width": 18,
            "checkbox_height": 18,
            "border_width": 2,
        }
        ctk.CTkCheckBox(
            checks_row, text="Solo con descuento", variable=self.only_discount_var, **cb_kwargs
        ).pack(side="left", padx=(0, 16))
        ctk.CTkCheckBox(
            checks_row, text="Solo envío gratis", variable=self.only_free_ship_var, **cb_kwargs
        ).pack(side="left", padx=(0, 16))
        ctk.CTkCheckBox(
            checks_row,
            text="Solo reputación verde (5_green)",
            variable=self.only_green_rep_var,
            **cb_kwargs,
        ).pack(side="left", padx=(0, 16))
        ctk.CTkCheckBox(
            checks_row, text="Solo productos nuevos", variable=self.only_new_var, **cb_kwargs
        ).pack(side="left")

        # --- Tier Classification Pills Bar ---
        tiers_bar = ctk.CTkFrame(self, fg_color="transparent")
        tiers_bar.grid(row=1, column=0, sticky="ew", padx=6, pady=(0, 6))

        self._tier_buttons: dict[str, ctk.CTkButton] = {}
        all_btn = ctk.CTkButton(
            tiers_bar,
            text="Todos (0)",
            height=30,
            corner_radius=14,
            font=("Segoe UI", 11, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=lambda: self._select_tier("all"),
        )
        all_btn.pack(side="left", padx=(0, 6))
        self._tier_buttons["all"] = all_btn

        for tier in TIER_DEFINITIONS:
            key = tier["key"]
            btn = ctk.CTkButton(
                tiers_bar,
                text=f"{tier['code']} ({tier['range_label']}) · {tier['label']} (0)",
                height=30,
                corner_radius=14,
                font=("Segoe UI", 11, "bold"),
                fg_color=PALETTE["bg_card"],
                text_color=tier["fg"],
                border_width=1,
                border_color=tier["bg"],
                hover_color=tier["bg"],
                command=lambda k=key: self._select_tier(k),
            )
            btn.pack(side="left", padx=(0, 6))
            self._tier_buttons[key] = btn

        # --- Status & Export Bar ---
        action_bar = ctk.CTkFrame(self, fg_color="transparent")
        action_bar.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 6))
        action_bar.grid_columnconfigure(0, weight=1)

        self.status_label = ctk.CTkLabel(
            action_bar,
            text="Ingresá palabras clave y presioná Buscar Ofertas.",
            text_color=PALETTE["text_secondary"],
            font=("Segoe UI", 12),
            anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="w")

        self.export_all_btn = ctk.CTkButton(
            action_bar,
            text="Exportar a Excel / CSV",
            height=30,
            fg_color="#065f46",
            hover_color="#047857",
            font=("Segoe UI", 12, "bold"),
            command=lambda: self._export_results(self._filtered_results),
        )
        self.export_all_btn.grid(row=0, column=1, sticky="e")

        # --- Results Scrollable Table ---
        table_container = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        table_container.grid(row=3, column=0, sticky="nsew", padx=6, pady=(0, 4))
        table_container.grid_columnconfigure(0, weight=1)
        table_container.grid_rowconfigure(1, weight=1)

        # Table Column Headers
        header_row = ctk.CTkFrame(
            table_container, fg_color=PALETTE["bg_card_alt"], corner_radius=8, height=34
        )
        header_row.grid(row=0, column=0, sticky="ew", padx=8, pady=(8, 4))
        header_row.grid_columnconfigure(2, weight=1)

        headers = [
            (0, "Tramo", 120),
            (1, "% OFF", 72),
            (2, "Título del Producto", 0),
            (3, "Precio Anterior", 105),
            (4, "Precio Actual + USD", 145),
            (5, "Envío", 82),
            (6, "Reputación", 90),
            (7, "Acciones", 240),
        ]
        for col_idx, text, width in headers:
            lbl = ctk.CTkLabel(
                header_row,
                text=text,
                font=("Segoe UI", 11, "bold"),
                text_color=PALETTE["text_secondary"],
                width=width if width > 0 else 10,
                anchor="w" if col_idx == 2 else "center",
            )
            lbl.grid(
                row=0,
                column=col_idx,
                sticky="ew" if col_idx == 2 else "",
                padx=6,
                pady=6,
            )

        self.scroll_frame = ctk.CTkScrollableFrame(
            table_container, fg_color="transparent"
        )
        self.scroll_frame.grid(row=1, column=0, sticky="nsew", padx=4, pady=(0, 6))
        self.scroll_frame.grid_columnconfigure(0, weight=1)

    @staticmethod
    def _parse_float(raw: str, label: str) -> float | None:
        val = (raw or "").strip().replace(",", ".")
        if not val:
            return None
        try:
            num = float(val)
            if num < 0:
                raise ValueError
            return num
        except ValueError as exc:
            raise ValueError(f"El {label} debe ser un número válido mayor o igual a 0.") from exc

    def start_search(self) -> None:
        if self._is_searching:
            return

        keywords = self.keywords_entry.get().strip()
        if not keywords:
            self.status_label.configure(
                text="Por favor ingresá al menos una palabra clave.",
                text_color=PALETTE["warn_fg"],
            )
            return

        try:
            min_p = self._parse_float(self.min_price_entry.get(), "precio mínimo")
            max_p = self._parse_float(self.max_price_entry.get(), "precio máximo")
        except ValueError as exc:
            messagebox.showwarning("Filtro inválido", str(exc))
            return

        if min_p is not None and max_p is not None and min_p > max_p:
            messagebox.showwarning(
                "Rango inválido", "El precio mínimo no puede superar al máximo."
            )
            return

        limit_val = int(self.limit_var.get())
        site_id = str(self.config.get("site_id", "MLA") or "MLA")
        only_discount = self.only_discount_var.get()
        only_free_ship = self.only_free_ship_var.get()
        only_green = self.only_green_rep_var.get()
        only_new = self.only_new_var.get()

        self._is_searching = True
        self.search_btn.configure(state="disabled", text="Buscando...")
        self.status_label.configure(
            text="Conectando con Mercado Libre...", text_color=PALETTE["text_secondary"]
        )

        def _worker() -> None:
            try:
                items = self.ml_client.search_offers(
                    keywords_raw=keywords,
                    site_id=site_id,
                    total_limit=limit_val,
                    only_with_discount=only_discount,
                    only_free_shipping=only_free_ship,
                    only_green_rep=only_green,
                    only_new=only_new,
                    min_price=min_p,
                    max_price=max_p,
                    progress_cb=lambda msg: self.after(
                        0, lambda m=msg: self.status_label.configure(text=m)
                    ),
                )
                self.after(0, lambda: self._on_search_success(items))
            except MercadoLibreAPIError as exc:
                self.after(0, lambda e=str(exc): self._on_search_error(e))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self._on_search_error(f"Error inesperado: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_search_success(self, items: list[dict[str, Any]]) -> None:
        self._is_searching = False
        self.search_btn.configure(state="normal", text="Buscar Ofertas")
        self._all_results = items
        self._update_tier_counts()
        self._apply_tier_filter()

    def _on_search_error(self, error_msg: str) -> None:
        self._is_searching = False
        self.search_btn.configure(state="normal", text="Buscar Ofertas")
        self.status_label.configure(text=error_msg, text_color=PALETTE["danger_fg"])

    def _update_tier_counts(self) -> None:
        counts = {t["key"]: 0 for t in TIER_DEFINITIONS}
        for item in self._all_results:
            t_key = item.get("tier", {}).get("key", "")
            if t_key in counts:
                counts[t_key] += 1

        self._tier_buttons["all"].configure(text=f"Todos ({len(self._all_results)})")
        for tier in TIER_DEFINITIONS:
            k = tier["key"]
            self._tier_buttons[k].configure(
                text=f"{tier['code']} ({tier['range_label']}) · {tier['label']} ({counts[k]})"
            )

    def _select_tier(self, tier_key: str) -> None:
        self._active_tier_filter = tier_key
        self._tier_buttons["all"].configure(
            fg_color=PALETTE["accent"] if tier_key == "all" else PALETTE["bg_card"]
        )
        for tier in TIER_DEFINITIONS:
            k = tier["key"]
            btn = self._tier_buttons[k]
            btn.configure(fg_color=tier["bg"] if tier_key == k else PALETTE["bg_card"])
        self._apply_tier_filter()

    def _apply_tier_filter(self) -> None:
        if self._active_tier_filter == "all":
            self._filtered_results = list(self._all_results)
        else:
            self._filtered_results = [
                item
                for item in self._all_results
                if item.get("tier", {}).get("key") == self._active_tier_filter
            ]

        self.status_label.configure(
            text=f"Mostrando {len(self._filtered_results)} de {len(self._all_results)} ofertas encontradas (ordenadas por mayor % OFF).",
            text_color=PALETTE["text_secondary"],
        )
        self._render_results()

    def _clear_rows(self) -> None:
        if self._render_job_id is not None:
            try:
                self.after_cancel(self._render_job_id)
            except Exception:
                pass
            self._render_job_id = None

        self._row_usd_badges.clear()
        self._follow_buttons.clear()
        for child in self.scroll_frame.winfo_children():
            child.destroy()

    def _render_results(self) -> None:
        self._clear_rows()
        if not self._filtered_results:
            ctk.CTkLabel(
                self.scroll_frame,
                text="No hay resultados para mostrar con los filtros actuales.",
                text_color=PALETTE["text_muted"],
                font=("Segoe UI", 13),
                pady=40,
            ).pack(fill="x")
            return

        tracked_ids = self.db.get_tracked_ids()
        usd_rate = self.converter.get_rate()
        items = self._filtered_results
        batch_size = 15

        def _render_batch(start_idx: int) -> None:
            end_idx = min(start_idx + batch_size, len(items))
            for idx in range(start_idx, end_idx):
                self._create_result_row(items[idx], idx, tracked_ids, usd_rate)
            if end_idx < len(items):
                self._render_job_id = self.after(10, lambda: _render_batch(end_idx))
            else:
                self._render_job_id = None

        _render_batch(0)

    def _create_result_row(
        self,
        item: dict[str, Any],
        row_index: int,
        tracked_ids: set[str],
        usd_rate: float | None,
    ) -> None:
        bg = PALETTE["bg_card"] if row_index % 2 == 0 else PALETTE["bg_card_alt"]
        row_frame = ctk.CTkFrame(self.scroll_frame, fg_color=bg, corner_radius=8)
        row_frame.grid(row=row_index, column=0, sticky="ew", padx=4, pady=3)
        row_frame.grid_columnconfigure(2, weight=1)

        tier = item.get("tier") or {}
        tier_text = f"{tier.get('code', '')}\n{tier.get('label', '')}"
        tier_lbl = ctk.CTkLabel(
            row_frame,
            text=tier_text,
            width=120,
            corner_radius=8,
            fg_color=tier.get("bg", "#334155"),
            text_color=tier.get("fg", "#f8fafc"),
            font=("Segoe UI", 10, "bold"),
            pady=4,
            padx=6,
        )
        tier_lbl.grid(row=0, column=0, padx=(8, 6), pady=8)

        disc = float(item.get("discount_pct") or 0.0)
        disc_lbl = ctk.CTkLabel(
            row_frame,
            text=f"-{disc:.1f}%" if disc > 0 else "0%",
            width=72,
            font=("Segoe UI", 13, "bold"),
            text_color="#4ade80" if disc >= 15 else PALETTE["text_primary"],
        )
        disc_lbl.grid(row=0, column=1, padx=4, pady=8)

        title_lbl = ctk.CTkLabel(
            row_frame,
            text=item.get("title", ""),
            font=("Segoe UI", 12),
            text_color=PALETTE["text_primary"],
            anchor="w",
            justify="left",
            wraplength=360,
        )
        title_lbl.grid(row=0, column=2, sticky="ew", padx=6, pady=8)

        site_id = str(item.get("site_id") or "MLA")
        currency_id = str(item.get("currency_id") or "")
        orig_price = item.get("original_price")
        orig_text = (
            format_local_price(orig_price, currency_id, site_id)
            if orig_price and orig_price > item["price"]
            else "-"
        )
        orig_lbl = ctk.CTkLabel(
            row_frame,
            text=orig_text,
            width=105,
            font=("Segoe UI", 11, "overstrike") if orig_text != "-" else ("Segoe UI", 11),
            text_color=PALETTE["text_muted"],
        )
        orig_lbl.grid(row=0, column=3, padx=4, pady=8)

        # Current Price + Green USD Pill
        price_box = ctk.CTkFrame(row_frame, fg_color="transparent", width=145)
        price_box.grid(row=0, column=4, padx=4, pady=6)
        price_lbl = ctk.CTkLabel(
            price_box,
            text=format_local_price(item["price"], currency_id, site_id),
            font=("Segoe UI", 13, "bold"),
            text_color=PALETTE["text_primary"],
        )
        price_lbl.pack(anchor="center")

        usd_val = (
            round(item["price"] / usd_rate, 2)
            if usd_rate and usd_rate > 0
            else None
        )
        usd_badge = UsdBadge(price_box, usd_amount=usd_val)
        usd_badge.pack(anchor="center", pady=(2, 0))
        self._row_usd_badges.append((usd_badge, float(item["price"])))

        # Shipping
        free_ship = bool(item.get("free_shipping"))
        ship_lbl = ctk.CTkLabel(
            row_frame,
            text="Gratis" if free_ship else "Pago",
            width=82,
            font=("Segoe UI", 11, "bold" if free_ship else "normal"),
            text_color="#4ade80" if free_ship else PALETTE["text_muted"],
        )
        ship_lbl.grid(row=0, column=5, padx=4, pady=8)

        # Seller reputation
        rep = str(item.get("seller_reputation") or "-")
        rep_color = "#4ade80" if rep == "5_green" else PALETTE["text_secondary"]
        rep_lbl = ctk.CTkLabel(
            row_frame,
            text=rep,
            width=90,
            font=("Segoe UI", 11),
            text_color=rep_color,
        )
        rep_lbl.grid(row=0, column=6, padx=4, pady=8)

        # Action Buttons
        actions_box = ctk.CTkFrame(row_frame, fg_color="transparent", width=240)
        actions_box.grid(row=0, column=7, padx=(4, 8), pady=6)

        open_btn = ctk.CTkButton(
            actions_box,
            text="Abrir",
            width=64,
            height=28,
            font=("Segoe UI", 11),
            fg_color=PALETTE["bg_panel"],
            hover_color=PALETTE["border"],
            command=lambda url=item.get("permalink", ""): self._open_url(url),
        )
        open_btn.pack(side="left", padx=(0, 4))

        item_id = item.get("id", "")
        already = item_id in tracked_ids
        follow_btn = ctk.CTkButton(
            actions_box,
            text="✓ Siguiendo" if already else "+ Seguir",
            width=88,
            height=28,
            font=("Segoe UI", 11, "bold"),
            fg_color="#065f46" if already else PALETTE["accent"],
            hover_color="#047857" if already else PALETTE["accent_hover"],
            state="disabled" if already else "normal",
            command=lambda it=item: self._send_to_tracker(it),
        )
        follow_btn.pack(side="left", padx=(0, 4))
        self._follow_buttons[item_id] = follow_btn

        export_row_btn = ctk.CTkButton(
            actions_box,
            text="Exportar",
            width=72,
            height=28,
            font=("Segoe UI", 11),
            fg_color="#334155",
            hover_color="#475569",
            command=lambda it=item: self._export_results([it]),
        )
        export_row_btn.pack(side="left")

    @staticmethod
    def _open_url(url: str) -> None:
        if url:
            webbrowser.open(url)

    def _send_to_tracker(self, item: dict[str, Any]) -> None:
        usd_rate = self.converter.get_rate()
        usd_price = (
            round(float(item["price"]) / usd_rate, 2)
            if usd_rate and usd_rate > 0
            else None
        )
        added = self.db.add_tracked_item(item, usd_price=usd_price, usd_rate=usd_rate)
        item_id = item.get("id", "")
        btn = self._follow_buttons.get(item_id)
        if btn is not None and btn.winfo_exists():
            btn.configure(
                text="✓ Siguiendo",
                fg_color="#065f46",
                state="disabled",
            )
        if added:
            self.status_label.configure(
                text=f"Producto {item_id} agregado a Seguimiento Histórico.",
                text_color="#4ade80",
            )
            if self.on_item_tracked:
                self.on_item_tracked()
        else:
            self.status_label.configure(
                text=f"El producto {item_id} ya estaba en seguimiento.",
                text_color=PALETTE["warn_fg"],
            )

    def _export_results(self, items: list[dict[str, Any]]) -> None:
        if not items:
            messagebox.showinfo(
                "Sin datos", "No hay ofertas cargadas para exportar."
            )
            return

        filepath = filedialog.asksaveasfilename(
            title="Exportar Ofertas",
            defaultextension=".xlsx",
            filetypes=[
                ("Excel (*.xlsx)", "*.xlsx"),
                ("CSV (*.csv)", "*.csv"),
            ],
            initialfile="ofertas_mercadolibre.xlsx",
        )
        if not filepath:
            return

        try:
            export_items(filepath, items, usd_rate=self.converter.get_rate(), mode="explorer")
            self.status_label.configure(
                text=f"Exportado correctamente ({len(items)} ítem/s) a {filepath}",
                text_color="#4ade80",
            )
        except Exception as exc:
            messagebox.showerror("Error al exportar", f"No se pudo guardar el archivo:\n{exc}")

    def refresh_usd_badges(self) -> None:
        """Recalculate all visible green USD badges when exchange rate updates."""
        rate = self.converter.get_rate()
        alive: list[tuple[UsdBadge, float]] = []
        for badge, local_price in self._row_usd_badges:
            if badge.winfo_exists():
                usd_val = round(local_price / rate, 2) if rate and rate > 0 else None
                badge.set_amount(usd_val)
                alive.append((badge, local_price))
        self._row_usd_badges = alive

    def sync_tracked_buttons(self) -> None:
        """Refresh '+ Seguir' button states if items were deleted in Tracker tab."""
        tracked_ids = self.db.get_tracked_ids()
        for item_id, btn in list(self._follow_buttons.items()):
            if not btn.winfo_exists():
                continue
            if item_id in tracked_ids:
                btn.configure(text="✓ Siguiendo", fg_color="#065f46", state="disabled")
            else:
                btn.configure(text="+ Seguir", fg_color=PALETTE["accent"], state="normal")
