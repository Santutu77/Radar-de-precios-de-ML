"""Historical Price Tracker tab view (Pestaña 2)."""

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
from ml_api import MercadoLibreAPIError, MercadoLibreClient
from notifier import TelegramNotifier
from ui_components import PALETTE, UsdBadge, format_local_price, format_usd


INTERVAL_OPTIONS = {"15 min": 15, "30 min": 30, "60 min": 60}


class PriceHistoryDialog(ctk.CTkToplevel):
    """Modal window displaying full price check history for a tracked item."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        item: dict[str, Any],
        history: list[dict[str, Any]],
    ) -> None:
        super().__init__(master)
        self.title(f"Historial de Precios · {item.get('item_id', '')}")
        self.geometry("680x440")
        self.configure(fg_color=PALETTE["bg_root"])
        self.transient(master.winfo_toplevel())
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))

        ctk.CTkLabel(
            header,
            text=item.get("title", ""),
            font=("Segoe UI", 13, "bold"),
            text_color=PALETTE["text_primary"],
            wraplength=620,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(10, 2))

        site_id = str(item.get("site_id") or "MLA")
        currency_id = str(item.get("currency_id") or "")
        summary_txt = (
            f"Inicial: {format_local_price(item['initial_price'], currency_id, site_id)}   ·   "
            f"Mínimo: {format_local_price(item['min_price'], currency_id, site_id)}   ·   "
            f"Máximo: {format_local_price(item['max_price'], currency_id, site_id)}"
        )
        ctk.CTkLabel(
            header,
            text=summary_txt,
            font=("Segoe UI", 11),
            text_color=PALETTE["text_secondary"],
        ).pack(anchor="w", padx=12, pady=(0, 10))

        scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        scroll.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        scroll.grid_columnconfigure(0, weight=1)

        if not history:
            ctk.CTkLabel(
                scroll,
                text="Sin registros históricos todavía.",
                text_color=PALETTE["text_muted"],
            ).pack(pady=30)
            return

        # Chronological comparison (history is newest-first)
        for idx, entry in enumerate(history):
            bg = PALETTE["bg_card"] if idx % 2 == 0 else PALETTE["bg_card_alt"]
            row = ctk.CTkFrame(scroll, fg_color=bg, corner_radius=6)
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
            row.grid_columnconfigure(1, weight=1)

            ctk.CTkLabel(
                row,
                text=entry.get("checked_at", ""),
                width=155,
                font=("Segoe UI", 11),
                text_color=PALETTE["text_secondary"],
                anchor="w",
            ).grid(row=0, column=0, padx=10, pady=7)

            price_val = float(entry.get("price") or 0.0)
            ctk.CTkLabel(
                row,
                text=format_local_price(price_val, currency_id, site_id),
                font=("Segoe UI", 12, "bold"),
                text_color=PALETTE["text_primary"],
                anchor="w",
            ).grid(row=0, column=1, sticky="w", padx=8, pady=7)

            usd_val = entry.get("usd_price")
            UsdBadge(row, usd_amount=float(usd_val) if usd_val else None).grid(
                row=0, column=2, padx=8, pady=6
            )

            delta_txt = "-"
            delta_color = PALETTE["text_muted"]
            if idx + 1 < len(history):
                prev_price = float(history[idx + 1].get("price") or 0.0)
                if prev_price > 0:
                    diff_pct = ((price_val - prev_price) / prev_price) * 100.0
                    if diff_pct < -0.01:
                        delta_txt = f"{diff_pct:.2f}%"
                        delta_color = "#4ade80"
                    elif diff_pct > 0.01:
                        delta_txt = f"+{diff_pct:.2f}%"
                        delta_color = "#f87171"
                    else:
                        delta_txt = "0.00%"

            ctk.CTkLabel(
                row,
                text=delta_txt,
                width=75,
                font=("Segoe UI", 11, "bold"),
                text_color=delta_color,
                anchor="e",
            ).grid(row=0, column=3, padx=(4, 12), pady=7)


class TrackerTab(ctk.CTkFrame):
    """Tab 2: Tracked products radar, historical min/max, auto-monitoring & Telegram alerts."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        config: ConfigManager,
        ml_client: MercadoLibreClient,
        converter: CurrencyConverter,
        db: DatabaseManager,
        notifier: TelegramNotifier,
        on_item_deleted: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.config = config
        self.ml_client = ml_client
        self.converter = converter
        self.db = db
        self.notifier = notifier
        self.on_item_deleted = on_item_deleted

        self._is_updating = False
        self._auto_job_id: str | None = None
        self._usd_badges: list[tuple[UsdBadge, float]] = []

        self._build_ui()
        self.reload_items()
        self._schedule_auto_monitor()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # --- Top Controls Card ---
        top_card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        top_card.grid(row=0, column=0, sticky="ew", padx=6, pady=(4, 8))
        top_card.grid_columnconfigure(0, weight=1)

        add_row = ctk.CTkFrame(top_card, fg_color="transparent")
        add_row.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        add_row.grid_columnconfigure(0, weight=1)

        self.manual_entry = ctk.CTkEntry(
            add_row,
            placeholder_text="Pegá una URL de Mercado Libre o un ID (ej: MLA123456789) para seguirlo...",
            height=36,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
            font=("Segoe UI", 12),
        )
        self.manual_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.manual_entry.bind("<Return>", lambda _e: self.add_manual_item())

        self.add_btn = ctk.CTkButton(
            add_row,
            text="+ Agregar",
            width=110,
            height=36,
            font=("Segoe UI", 12, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=self.add_manual_item,
        )
        self.add_btn.grid(row=0, column=1, padx=(0, 8))

        self.refresh_all_btn = ctk.CTkButton(
            add_row,
            text="Actualizar Todo Ahora",
            width=165,
            height=36,
            font=("Segoe UI", 12, "bold"),
            fg_color="#065f46",
            hover_color="#047857",
            command=self.refresh_all_items,
        )
        self.refresh_all_btn.grid(row=0, column=2, padx=(0, 8))

        self.export_btn = ctk.CTkButton(
            add_row,
            text="Exportar",
            width=90,
            height=36,
            font=("Segoe UI", 12),
            fg_color=PALETTE["bg_card"],
            hover_color=PALETTE["border"],
            command=self._export_tracked,
        )
        self.export_btn.grid(row=0, column=3)

        # Monitoring row
        mon_row = ctk.CTkFrame(top_card, fg_color="transparent")
        mon_row.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))

        self.auto_switch_var = ctk.BooleanVar(
            value=bool(self.config.get("auto_monitor_enabled", False))
        )
        self.auto_switch = ctk.CTkSwitch(
            mon_row,
            text="Monitoreo Automático",
            variable=self.auto_switch_var,
            font=("Segoe UI", 12, "bold"),
            command=self._on_monitor_setting_changed,
        )
        self.auto_switch.pack(side="left", padx=(0, 14))

        ctk.CTkLabel(
            mon_row,
            text="Intervalo:",
            text_color=PALETTE["text_secondary"],
            font=("Segoe UI", 12),
        ).pack(side="left", padx=(0, 6))

        saved_min = int(self.config.get("auto_monitor_interval_min", 30) or 30)
        default_label = f"{saved_min} min" if f"{saved_min} min" in INTERVAL_OPTIONS else "30 min"
        self.interval_var = ctk.StringVar(value=default_label)
        self.interval_menu = ctk.CTkOptionMenu(
            mon_row,
            values=list(INTERVAL_OPTIONS.keys()),
            variable=self.interval_var,
            width=95,
            height=28,
            fg_color=PALETTE["bg_card"],
            button_color=PALETTE["border"],
            command=lambda _v: self._on_monitor_setting_changed(),
        )
        self.interval_menu.pack(side="left", padx=(0, 16))

        self.monitor_status_lbl = ctk.CTkLabel(
            mon_row,
            text="",
            font=("Segoe UI", 11),
            text_color=PALETTE["text_secondary"],
        )
        self.monitor_status_lbl.pack(side="left")

        # --- Status Bar ---
        self.status_label = ctk.CTkLabel(
            self,
            text="",
            font=("Segoe UI", 12),
            text_color=PALETTE["text_secondary"],
            anchor="w",
        )
        self.status_label.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 4))

        # --- Tracked Items Scrollable List ---
        self.scroll_frame = ctk.CTkScrollableFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        self.scroll_frame.grid(row=2, column=0, sticky="nsew", padx=6, pady=(0, 4))
        self.scroll_frame.grid_columnconfigure(0, weight=1)

    def _on_monitor_setting_changed(self) -> None:
        enabled = self.auto_switch_var.get()
        interval_min = INTERVAL_OPTIONS.get(self.interval_var.get(), 30)
        self.config.update(
            {
                "auto_monitor_enabled": enabled,
                "auto_monitor_interval_min": interval_min,
            }
        )
        self._schedule_auto_monitor()

    def _schedule_auto_monitor(self) -> None:
        if self._auto_job_id is not None:
            try:
                self.after_cancel(self._auto_job_id)
            except Exception:
                pass
            self._auto_job_id = None

        if not self.auto_switch_var.get():
            self.monitor_status_lbl.configure(
                text="Monitoreo automático desactivado.",
                text_color=PALETTE["text_muted"],
            )
            return

        interval_min = INTERVAL_OPTIONS.get(self.interval_var.get(), 30)
        self.monitor_status_lbl.configure(
            text=f"Activo: chequeo automático cada {interval_min} min.",
            text_color="#4ade80",
        )
        self._auto_job_id = self.after(
            interval_min * 60 * 1000, self._on_auto_monitor_tick
        )

    def _on_auto_monitor_tick(self) -> None:
        self._auto_job_id = None
        if self.auto_switch_var.get():
            self.refresh_all_items(from_auto=True)
            self._schedule_auto_monitor()

    def add_manual_item(self) -> None:
        raw = self.manual_entry.get().strip()
        if not raw:
            return

        self.add_btn.configure(state="disabled", text="Buscando...")
        self.status_label.configure(
            text="Consultando publicación en Mercado Libre...",
            text_color=PALETTE["text_secondary"],
        )

        def _worker() -> None:
            try:
                item = self.ml_client.get_item(raw)
                usd_rate = self.converter.get_rate()
                usd_price = (
                    round(float(item["price"]) / usd_rate, 2)
                    if usd_rate and usd_rate > 0
                    else None
                )
                added = self.db.add_tracked_item(item, usd_price=usd_price, usd_rate=usd_rate)
                self.after(0, lambda: self._on_manual_added(item["id"], added))
            except MercadoLibreAPIError as exc:
                self.after(0, lambda e=str(exc): self._on_manual_error(e))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self._on_manual_error(f"Error: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_manual_added(self, item_id: str, added: bool) -> None:
        self.add_btn.configure(state="normal", text="+ Agregar")
        self.manual_entry.delete(0, "end")
        if added:
            self.status_label.configure(
                text=f"Producto {item_id} agregado al Radar de Seguimiento.",
                text_color="#4ade80",
            )
        else:
            self.status_label.configure(
                text=f"El producto {item_id} ya se encuentra en seguimiento.",
                text_color=PALETTE["warn_fg"],
            )
        self.reload_items()

    def _on_manual_error(self, msg: str) -> None:
        self.add_btn.configure(state="normal", text="+ Agregar")
        self.status_label.configure(text=msg, text_color=PALETTE["danger_fg"])

    def refresh_all_items(self, from_auto: bool = False) -> None:
        if self._is_updating:
            return
        items = self.db.list_tracked_items()
        if not items:
            if not from_auto:
                self.status_label.configure(
                    text="No hay productos en seguimiento para actualizar.",
                    text_color=PALETTE["text_muted"],
                )
            return

        self._is_updating = True
        self.refresh_all_btn.configure(state="disabled", text="Actualizando...")
        self.status_label.configure(
            text=f"Actualizando {len(items)} producto(s)...",
            text_color=PALETTE["text_secondary"],
        )

        def _worker() -> None:
            updated_count = 0
            alerts_sent = 0
            errors: list[str] = []
            usd_rate = self.converter.get_rate()

            for idx, tracked in enumerate(items, start=1):
                item_id = tracked["item_id"]
                self.after(
                    0,
                    lambda i=idx, n=len(items), iid=item_id: self.status_label.configure(
                        text=f"Chequeando {iid} ({i}/{n})..."
                    ),
                )
                try:
                    live = self.ml_client.get_item(item_id)
                    new_price = float(live["price"])
                    usd_price = (
                        round(new_price / usd_rate, 2)
                        if usd_rate and usd_rate > 0
                        else None
                    )
                    res = self.db.record_price_check(
                        item_id=item_id,
                        new_price=new_price,
                        original_price=live.get("original_price"),
                        status=live.get("status"),
                        title=live.get("title"),
                        permalink=live.get("permalink"),
                        free_shipping=live.get("free_shipping"),
                        usd_price=usd_price,
                        usd_rate=usd_rate,
                    )
                    updated_count += 1
                    if res["dropped_below_min"]:
                        try:
                            sent = self.notifier.notify_price_drop(
                                item=res["item"],
                                old_min_price=res["old_min_price"],
                                new_price=res["new_price"],
                                usd_rate=usd_rate,
                            )
                            if sent:
                                alerts_sent += 1
                        except Exception as tele_exc:
                            errors.append(f"Telegram ({item_id}): {tele_exc}")
                except Exception as exc:
                    errors.append(f"{item_id}: {exc}")

            self.after(
                0,
                lambda: self._on_refresh_done(updated_count, alerts_sent, errors),
            )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_refresh_done(
        self, updated_count: int, alerts_sent: int, errors: list[str]
    ) -> None:
        self._is_updating = False
        self.refresh_all_btn.configure(state="normal", text="Actualizar Todo Ahora")
        summary = f"Actualizados: {updated_count} producto(s)."
        if alerts_sent:
            summary += f" Alertas Telegram enviadas: {alerts_sent}."
        if errors:
            summary += f" Errores: {len(errors)} ({errors[0]})."
            color = PALETTE["warn_fg"]
        else:
            color = "#4ade80"
        self.status_label.configure(text=summary, text_color=color)
        self.reload_items()

    def reload_items(self) -> None:
        self._usd_badges.clear()
        for child in self.scroll_frame.winfo_children():
            child.destroy()

        items = self.db.list_tracked_items()
        if not items:
            ctk.CTkLabel(
                self.scroll_frame,
                text="Todavía no hay productos en seguimiento.\nEnvía ofertas desde el Explorador o pegá una URL/ID arriba.",
                text_color=PALETTE["text_muted"],
                font=("Segoe UI", 13),
                pady=45,
            ).pack(fill="x")
            return

        usd_rate = self.converter.get_rate()
        for idx, item in enumerate(items):
            self._create_item_card(item, idx, usd_rate)

    def _create_item_card(
        self, item: dict[str, Any], idx: int, usd_rate: float | None
    ) -> None:
        card = ctk.CTkFrame(
            self.scroll_frame,
            fg_color=PALETTE["bg_card"] if idx % 2 == 0 else PALETTE["bg_card_alt"],
            corner_radius=10,
            border_width=1,
            border_color=PALETTE["border"],
        )
        card.grid(row=idx, column=0, sticky="ew", padx=6, pady=5)
        card.grid_columnconfigure(0, weight=1)

        site_id = str(item.get("site_id") or "MLA")
        currency_id = str(item.get("currency_id") or "")

        # Header Row: Title + Status Badge + ID + Last Checked
        header = ctk.CTkFrame(card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text=item.get("title", ""),
            font=("Segoe UI", 13, "bold"),
            text_color=PALETTE["text_primary"],
            anchor="w",
            wraplength=760,
            justify="left",
        ).grid(row=0, column=0, sticky="w")

        meta_right = ctk.CTkFrame(header, fg_color="transparent")
        meta_right.grid(row=0, column=1, sticky="e", padx=(10, 0))

        status = str(item.get("status") or "active").lower()
        status_map = {
            "active": ("Activo", "#14532d", "#4ade80"),
            "paused": ("Pausado", "#78350f", "#fcd34d"),
            "closed": ("Finalizado", "#7f1d1d", "#fca5a5"),
        }
        st_text, st_bg, st_fg = status_map.get(
            status, (status.upper(), "#334155", "#cbd5e1")
        )
        ctk.CTkLabel(
            meta_right,
            text=st_text,
            corner_radius=8,
            fg_color=st_bg,
            text_color=st_fg,
            font=("Segoe UI", 10, "bold"),
            padx=8,
            pady=2,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkLabel(
            meta_right,
            text=f"{item.get('item_id', '')}  ·  Último chequeo: {item.get('last_checked_at', '')}",
            font=("Segoe UI", 11),
            text_color=PALETTE["text_muted"],
        ).pack(side="left")

        # Metrics & Actions Grid
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))
        for col in range(5):
            body.grid_columnconfigure(col, weight=1)

        init_p = float(item.get("initial_price") or 0.0)
        curr_p = float(item.get("current_price") or 0.0)
        prev_p = float(item.get("previous_price") or curr_p)
        min_p = float(item.get("min_price") or curr_p)
        max_p = float(item.get("max_price") or curr_p)

        def _usd(v: float) -> float | None:
            return round(v / usd_rate, 2) if usd_rate and usd_rate > 0 and v > 0 else None

        # Col 0: Precio Inicial
        self._metric_box(
            body,
            col=0,
            title="Precio Inicial",
            local_text=format_local_price(init_p, currency_id, site_id),
            usd_val=None,
        )

        # Col 1: Precio Actual + Burbuja Verde US$
        self._metric_box(
            body,
            col=1,
            title="Precio Actual",
            local_text=format_local_price(curr_p, currency_id, site_id),
            usd_val=_usd(curr_p),
            raw_price=curr_p,
            highlight=True,
        )

        # Col 2: Mínimo Histórico + US$
        self._metric_box(
            body,
            col=2,
            title="Mínimo Histórico",
            local_text=format_local_price(min_p, currency_id, site_id),
            usd_val=_usd(min_p),
            raw_price=min_p,
        )

        # Col 3: Máximo Histórico + US$
        self._metric_box(
            body,
            col=3,
            title="Máximo Histórico",
            local_text=format_local_price(max_p, currency_id, site_id),
            usd_val=_usd(max_p),
            raw_price=max_p,
        )

        # Col 4: Variación Real (%) vs Inicial & vs Anterior
        var_box = ctk.CTkFrame(body, fg_color=PALETTE["bg_panel"], corner_radius=8)
        var_box.grid(row=0, column=4, sticky="nsew", padx=4)
        ctk.CTkLabel(
            var_box,
            text="Variación Real",
            font=("Segoe UI", 10),
            text_color=PALETTE["text_muted"],
        ).pack(anchor="w", padx=10, pady=(6, 0))

        var_init = ((curr_p - init_p) / init_p) * 100.0 if init_p > 0 else 0.0
        var_prev = ((curr_p - prev_p) / prev_p) * 100.0 if prev_p > 0 else 0.0

        def _var_style(val: float) -> tuple[str, str]:
            if val < -0.01:
                return f"▼ {val:.2f}%", "#4ade80"
            if val > 0.01:
                return f"▲ +{val:.2f}%", "#f87171"
            return "● 0.00%", PALETTE["text_secondary"]

        vi_txt, vi_col = _var_style(var_init)
        vp_txt, vp_col = _var_style(var_prev)

        ctk.CTkLabel(
            var_box,
            text=f"vs Inicial: {vi_txt}",
            font=("Segoe UI", 12, "bold"),
            text_color=vi_col,
        ).pack(anchor="w", padx=10, pady=(2, 0))

        ctk.CTkLabel(
            var_box,
            text=f"vs Anterior: {vp_txt}",
            font=("Segoe UI", 11),
            text_color=vp_col,
        ).pack(anchor="w", padx=10, pady=(0, 6))

        # Col 5: Action buttons
        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.grid(row=0, column=5, sticky="e", padx=(8, 0))

        ctk.CTkButton(
            actions,
            text="Abrir",
            width=70,
            height=28,
            font=("Segoe UI", 11),
            fg_color=PALETTE["bg_panel"],
            hover_color=PALETTE["border"],
            command=lambda url=item.get("permalink", ""): webbrowser.open(url) if url else None,
        ).pack(pady=(0, 4))

        ctk.CTkButton(
            actions,
            text="Historial",
            width=70,
            height=28,
            font=("Segoe UI", 11, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=lambda it=item: self._open_history(it),
        ).pack(pady=(0, 4))

        ctk.CTkButton(
            actions,
            text="Eliminar",
            width=70,
            height=28,
            font=("Segoe UI", 11),
            fg_color="#7f1d1d",
            hover_color="#991b1b",
            command=lambda iid=item["item_id"]: self._delete_item(iid),
        ).pack()

    def _metric_box(
        self,
        parent: ctk.CTkFrame,
        col: int,
        title: str,
        local_text: str,
        usd_val: float | None,
        raw_price: float | None = None,
        highlight: bool = False,
    ) -> None:
        box = ctk.CTkFrame(parent, fg_color=PALETTE["bg_panel"], corner_radius=8)
        box.grid(row=0, column=col, sticky="nsew", padx=4)

        ctk.CTkLabel(
            box,
            text=title,
            font=("Segoe UI", 10),
            text_color=PALETTE["text_muted"],
        ).pack(anchor="w", padx=10, pady=(6, 0))

        ctk.CTkLabel(
            box,
            text=local_text,
            font=("Segoe UI", 14 if highlight else 13, "bold"),
            text_color=PALETTE["text_primary"],
        ).pack(anchor="w", padx=10, pady=(2, 2))

        if raw_price is not None:
            badge = UsdBadge(box, usd_amount=usd_val)
            badge.pack(anchor="w", padx=10, pady=(0, 6))
            self._usd_badges.append((badge, raw_price))
        else:
            ctk.CTkLabel(
                box,
                text="Referencia base",
                font=("Segoe UI", 10),
                text_color=PALETTE["text_muted"],
            ).pack(anchor="w", padx=10, pady=(0, 6))

    def _open_history(self, item: dict[str, Any]) -> None:
        history = self.db.get_price_history(item["item_id"])
        PriceHistoryDialog(self, item, history)

    def _delete_item(self, item_id: str) -> None:
        self.db.delete_tracked_item(item_id)
        self.reload_items()
        if self.on_item_deleted:
            self.on_item_deleted()

    def _export_tracked(self) -> None:
        items = self.db.list_tracked_items()
        if not items:
            messagebox.showinfo(
                "Sin datos", "No hay productos en seguimiento para exportar."
            )
            return

        filepath = filedialog.asksaveasfilename(
            title="Exportar Seguimiento Histórico",
            defaultextension=".xlsx",
            filetypes=[("Excel (*.xlsx)", "*.xlsx"), ("CSV (*.csv)", "*.csv")],
            initialfile="seguimiento_radarofertas.xlsx",
        )
        if not filepath:
            return
        try:
            export_items(filepath, items, usd_rate=self.converter.get_rate(), mode="tracker")
            self.status_label.configure(
                text=f"Seguimiento exportado a {filepath}", text_color="#4ade80"
            )
        except Exception as exc:
            messagebox.showerror("Error al exportar", str(exc))

    def refresh_usd_badges(self) -> None:
        rate = self.converter.get_rate()
        alive: list[tuple[UsdBadge, float]] = []
        for badge, raw_price in self._usd_badges:
            if badge.winfo_exists():
                usd_val = round(raw_price / rate, 2) if rate and rate > 0 else None
                badge.set_amount(usd_val)
                alive.append((badge, raw_price))
        self._usd_badges = alive
