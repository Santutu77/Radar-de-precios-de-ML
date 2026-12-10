"""Settings & Multi-Country Configuration tab view (Pestaña 3)."""

from __future__ import annotations

import threading
from typing import Any, Callable

import customtkinter as ctk

from config_manager import ARG_RATE_SOURCES, SITES_INFO, ConfigManager
from currency_converter import CurrencyConverter
from ml_api import MercadoLibreAPIError, MercadoLibreClient
from notifier import TelegramNotifier, TelegramNotifierError
from ui_components import PALETTE


class SettingsTab(ctk.CTkScrollableFrame):
    """Tab 3: Mercado Libre OAuth credentials, Country/USD source, Telegram alerts."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        config: ConfigManager,
        ml_client: MercadoLibreClient,
        converter: CurrencyConverter,
        notifier: TelegramNotifier,
        on_settings_applied: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.config = config
        self.ml_client = ml_client
        self.converter = converter
        self.notifier = notifier
        self.on_settings_applied = on_settings_applied

        self._site_label_to_id: dict[str, str] = {}
        self._site_id_to_label: dict[str, str] = {}
        for s_id, meta in SITES_INFO.items():
            label = f"{s_id} · {meta['name']} ({meta['currency']})"
            self._site_label_to_id[label] = s_id
            self._site_id_to_label[s_id] = label

        self._arg_label_to_key = {v: k for k, v in ARG_RATE_SOURCES.items()}
        self._arg_key_to_label = dict(ARG_RATE_SOURCES)

        self.grid_columnconfigure(0, weight=1)
        self._build_ui()
        self.load_from_config()

    def _build_ui(self) -> None:
        # --- Section 1: Mercado Libre API ---
        ml_card = self._create_section_card(
            row=0,
            title="Credenciales API de Mercado Libre (OAuth 2.0)",
            subtitle="Las credenciales se guardan localmente en config.json y se renuevan automáticamente.",
        )

        form_ml = ctk.CTkFrame(ml_card, fg_color="transparent")
        form_ml.pack(fill="x", padx=16, pady=(0, 12))
        form_ml.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            form_ml, text="Client ID:", width=120, anchor="w", font=("Segoe UI", 12)
        ).grid(row=0, column=0, pady=6)
        self.client_id_entry = ctk.CTkEntry(
            form_ml,
            placeholder_text="Tu APP_ID / Client ID de Mercado Libre Developers",
            height=34,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.client_id_entry.grid(row=0, column=1, sticky="ew", pady=6)

        ctk.CTkLabel(
            form_ml, text="Client Secret:", width=120, anchor="w", font=("Segoe UI", 12)
        ).grid(row=1, column=0, pady=6)

        secret_box = ctk.CTkFrame(form_ml, fg_color="transparent")
        secret_box.grid(row=1, column=1, sticky="ew", pady=6)
        secret_box.grid_columnconfigure(0, weight=1)

        self.client_secret_entry = ctk.CTkEntry(
            secret_box,
            placeholder_text="Tu Client Secret",
            show="•",
            height=34,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.client_secret_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self._show_secret_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            secret_box,
            text="Mostrar",
            variable=self._show_secret_var,
            width=75,
            checkbox_width=18,
            checkbox_height=18,
            command=lambda: self.client_secret_entry.configure(
                show="" if self._show_secret_var.get() else "•"
            ),
        ).grid(row=0, column=1)

        ml_actions = ctk.CTkFrame(ml_card, fg_color="transparent")
        ml_actions.pack(fill="x", padx=16, pady=(0, 14))

        self.test_ml_btn = ctk.CTkButton(
            ml_actions,
            text="Probar Conexión",
            width=150,
            height=34,
            font=("Segoe UI", 12, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=self._test_ml_connection,
        )
        self.test_ml_btn.pack(side="left", padx=(0, 12))

        self.ml_status_lbl = ctk.CTkLabel(
            ml_actions,
            text="",
            font=("Segoe UI", 12),
            text_color=PALETTE["text_secondary"],
            wraplength=560,
            justify="left",
        )
        self.ml_status_lbl.pack(side="left")

        # --- Section 2: País y Cotización USD ---
        geo_card = self._create_section_card(
            row=1,
            title="País y Conversión a Dólares (USD)",
            subtitle="Configura el sitio de Mercado Libre y la fuente para calcular la burbuja verde en US$.",
        )

        form_geo = ctk.CTkFrame(geo_card, fg_color="transparent")
        form_geo.pack(fill="x", padx=16, pady=(0, 14))
        form_geo.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            form_geo, text="País (Sitio ML):", width=160, anchor="w", font=("Segoe UI", 12)
        ).grid(row=0, column=0, pady=6)

        self.site_var = ctk.StringVar(value=self._site_id_to_label["MLA"])
        self.site_menu = ctk.CTkOptionMenu(
            form_geo,
            values=list(self._site_label_to_id.keys()),
            variable=self.site_var,
            height=34,
            fg_color=PALETTE["bg_card"],
            button_color=PALETTE["border"],
            command=self._on_site_selection_changed,
        )
        self.site_menu.grid(row=0, column=1, sticky="w", pady=6)

        ctk.CTkLabel(
            form_geo,
            text="Fuente USD (Argentina):",
            width=160,
            anchor="w",
            font=("Segoe UI", 12),
        ).grid(row=1, column=0, pady=6)

        self.arg_source_var = ctk.StringVar(value=self._arg_key_to_label["usdt"])
        self.arg_source_menu = ctk.CTkOptionMenu(
            form_geo,
            values=list(self._arg_label_to_key.keys()),
            variable=self.arg_source_var,
            height=34,
            fg_color=PALETTE["bg_card"],
            button_color=PALETTE["border"],
            command=lambda _v: self._apply_currency_selection(),
        )
        self.arg_source_menu.grid(row=1, column=1, sticky="w", pady=6)

        rate_row = ctk.CTkFrame(form_geo, fg_color="transparent")
        rate_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        self.live_rate_lbl = ctk.CTkLabel(
            rate_row,
            text="Cotización actual: cargando...",
            font=("Segoe UI", 12, "bold"),
            text_color="#4ade80",
        )
        self.live_rate_lbl.pack(side="left", padx=(0, 12))

        self.refresh_rate_btn = ctk.CTkButton(
            rate_row,
            text="Actualizar Cotización",
            width=155,
            height=30,
            font=("Segoe UI", 11, "bold"),
            fg_color=PALETTE["bg_card"],
            hover_color=PALETTE["border"],
            command=self._refresh_rate_now,
        )
        self.refresh_rate_btn.pack(side="left")

        # --- Section 3: Telegram Alerts ---
        tele_card = self._create_section_card(
            row=2,
            title="Alertas en Telegram (Opcional)",
            subtitle="Recibe un mensaje automático con precio local y US$ cuando un producto baje de su mínimo histórico.",
        )

        form_tele = ctk.CTkFrame(tele_card, fg_color="transparent")
        form_tele.pack(fill="x", padx=16, pady=(0, 10))
        form_tele.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            form_tele, text="Bot Token:", width=120, anchor="w", font=("Segoe UI", 12)
        ).grid(row=0, column=0, pady=6)

        token_box = ctk.CTkFrame(form_tele, fg_color="transparent")
        token_box.grid(row=0, column=1, sticky="ew", pady=6)
        token_box.grid_columnconfigure(0, weight=1)

        self.tele_token_entry = ctk.CTkEntry(
            token_box,
            placeholder_text="123456789:ABCdefGHI...",
            show="•",
            height=34,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.tele_token_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self._show_tele_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            token_box,
            text="Mostrar",
            variable=self._show_tele_var,
            width=75,
            checkbox_width=18,
            checkbox_height=18,
            command=lambda: self.tele_token_entry.configure(
                show="" if self._show_tele_var.get() else "•"
            ),
        ).grid(row=0, column=1)

        ctk.CTkLabel(
            form_tele, text="Chat ID:", width=120, anchor="w", font=("Segoe UI", 12)
        ).grid(row=1, column=0, pady=6)
        self.tele_chat_entry = ctk.CTkEntry(
            form_tele,
            placeholder_text="Tu Chat ID numérico (ej: 987654321)",
            height=34,
            fg_color=PALETTE["bg_card"],
            border_color=PALETTE["border"],
        )
        self.tele_chat_entry.grid(row=1, column=1, sticky="ew", pady=6)

        self.tele_notify_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            tele_card,
            text="Notificar automáticamente cuando un producto en seguimiento baje de su mínimo anterior",
            variable=self.tele_notify_var,
            font=("Segoe UI", 12),
            checkbox_width=18,
            checkbox_height=18,
        ).pack(anchor="w", padx=16, pady=(2, 10))

        tele_actions = ctk.CTkFrame(tele_card, fg_color="transparent")
        tele_actions.pack(fill="x", padx=16, pady=(0, 14))

        self.test_tele_btn = ctk.CTkButton(
            tele_actions,
            text="Enviar mensaje de prueba",
            width=185,
            height=34,
            font=("Segoe UI", 12, "bold"),
            fg_color="#065f46",
            hover_color="#047857",
            command=self._send_telegram_test,
        )
        self.test_tele_btn.pack(side="left", padx=(0, 12))

        self.tele_status_lbl = ctk.CTkLabel(
            tele_actions,
            text="",
            font=("Segoe UI", 12),
            text_color=PALETTE["text_secondary"],
            wraplength=520,
            justify="left",
        )
        self.tele_status_lbl.pack(side="left")

        # --- Save Bar ---
        save_bar = ctk.CTkFrame(self, fg_color="transparent")
        save_bar.grid(row=3, column=0, sticky="ew", padx=8, pady=(6, 16))

        self.save_btn = ctk.CTkButton(
            save_bar,
            text="Guardar Configuración",
            width=200,
            height=40,
            font=("Segoe UI", 13, "bold"),
            fg_color=PALETTE["accent"],
            hover_color=PALETTE["accent_hover"],
            command=self.save_settings,
        )
        self.save_btn.pack(side="left", padx=(0, 14))

        self.save_status_lbl = ctk.CTkLabel(
            save_bar,
            text="",
            font=("Segoe UI", 12, "bold"),
            text_color="#4ade80",
        )
        self.save_status_lbl.pack(side="left")

    def _create_section_card(
        self, row: int, title: str, subtitle: str
    ) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            self,
            fg_color=PALETTE["bg_panel"],
            corner_radius=12,
            border_width=1,
            border_color=PALETTE["border"],
        )
        card.grid(row=row, column=0, sticky="ew", padx=8, pady=8)

        ctk.CTkLabel(
            card,
            text=title,
            font=("Segoe UI", 15, "bold"),
            text_color=PALETTE["text_primary"],
        ).pack(anchor="w", padx=16, pady=(14, 2))

        ctk.CTkLabel(
            card,
            text=subtitle,
            font=("Segoe UI", 11),
            text_color=PALETTE["text_secondary"],
        ).pack(anchor="w", padx=16, pady=(0, 12))
        return card

    def load_from_config(self) -> None:
        cfg = self.config.get_all()
        self.client_id_entry.delete(0, "end")
        self.client_id_entry.insert(0, str(cfg.get("ml_client_id", "") or ""))

        self.client_secret_entry.delete(0, "end")
        self.client_secret_entry.insert(0, str(cfg.get("ml_client_secret", "") or ""))

        site_id = str(cfg.get("site_id", "MLA") or "MLA").upper()
        self.site_var.set(self._site_id_to_label.get(site_id, self._site_id_to_label["MLA"]))

        arg_src = str(cfg.get("arg_rate_source", "usdt") or "usdt").lower()
        self.arg_source_var.set(
            self._arg_key_to_label.get(arg_src, self._arg_key_to_label["usdt"])
        )
        self._toggle_arg_source_state(site_id)

        self.tele_token_entry.delete(0, "end")
        self.tele_token_entry.insert(0, str(cfg.get("telegram_bot_token", "") or ""))

        self.tele_chat_entry.delete(0, "end")
        self.tele_chat_entry.insert(0, str(cfg.get("telegram_chat_id", "") or ""))

        self.tele_notify_var.set(bool(cfg.get("telegram_notify_on_drop", True)))
        self.update_rate_display(self.converter.get_rate_info())

    def _toggle_arg_source_state(self, site_id: str) -> None:
        state = "normal" if site_id == "MLA" else "disabled"
        self.arg_source_menu.configure(state=state)

    def _on_site_selection_changed(self, _label: str) -> None:
        site_id = self._site_label_to_id.get(self.site_var.get(), "MLA")
        self._toggle_arg_source_state(site_id)
        self._apply_currency_selection()

    def _apply_currency_selection(self) -> None:
        site_id = self._site_label_to_id.get(self.site_var.get(), "MLA")
        arg_src = self._arg_label_to_key.get(self.arg_source_var.get(), "usdt")
        self.config.update({"site_id": site_id, "arg_rate_source": arg_src})
        self._refresh_rate_now()
        if self.on_settings_applied:
            self.on_settings_applied()

    def _refresh_rate_now(self) -> None:
        self.live_rate_lbl.configure(
            text="Consultando cotización en vivo...", text_color=PALETTE["text_secondary"]
        )
        self.converter.refresh_async(
            on_done=lambda info: self.after(0, lambda i=info: self.update_rate_display(i))
        )

    def update_rate_display(self, info: dict[str, Any]) -> None:
        badge_txt = CurrencyConverter.format_rate_badge(info)
        if info.get("error") and not info.get("rate"):
            self.live_rate_lbl.configure(
                text=f"Error: {info['error']}", text_color=PALETTE["danger_fg"]
            )
        elif info.get("error"):
            self.live_rate_lbl.configure(
                text=f"Cotización en vivo (usando caché): {badge_txt}",
                text_color=PALETTE["warn_fg"],
            )
        else:
            updated = info.get("updated_at", "")
            extra = f"  ·  Actualizado: {updated}" if updated else ""
            self.live_rate_lbl.configure(
                text=f"Cotización detectada: {badge_txt}{extra}",
                text_color="#4ade80",
            )

    def save_settings(self, silent: bool = False) -> None:
        prev_cid = str(self.config.get("ml_client_id", "") or "")
        prev_csec = str(self.config.get("ml_client_secret", "") or "")
        new_cid = self.client_id_entry.get().strip()
        new_csec = self.client_secret_entry.get().strip()

        site_id = self._site_label_to_id.get(self.site_var.get(), "MLA")
        arg_src = self._arg_label_to_key.get(self.arg_source_var.get(), "usdt")

        updates: dict[str, Any] = {
            "ml_client_id": new_cid,
            "ml_client_secret": new_csec,
            "site_id": site_id,
            "arg_rate_source": arg_src,
            "telegram_bot_token": self.tele_token_entry.get().strip(),
            "telegram_chat_id": self.tele_chat_entry.get().strip(),
            "telegram_notify_on_drop": self.tele_notify_var.get(),
        }
        if new_cid != prev_cid or new_csec != prev_csec:
            updates["ml_access_token"] = ""
            updates["ml_token_expires_at"] = 0.0

        self.config.update(updates)
        if not silent:
            self.save_status_lbl.configure(
                text="✓ Configuración guardada en config.json.", text_color="#4ade80"
            )
        if self.on_settings_applied:
            self.on_settings_applied()

    def _test_ml_connection(self) -> None:
        self.save_settings(silent=True)
        self.test_ml_btn.configure(state="disabled", text="Probando...")
        self.ml_status_lbl.configure(
            text="Validando credenciales con Mercado Libre...",
            text_color=PALETTE["text_secondary"],
        )

        def _worker() -> None:
            try:
                res = self.ml_client.test_connection()
                msg = (
                    f"✓ Conexión exitosa · Sitio {res['site_id']} "
                    f"({res['site_name']} - {res['default_currency_id']})"
                )
                self.after(0, lambda m=msg: self._on_ml_test_done(True, m))
            except MercadoLibreAPIError as exc:
                self.after(0, lambda e=str(exc): self._on_ml_test_done(False, f"✕ {e}"))
            except Exception as exc:
                self.after(
                    0,
                    lambda e=str(exc): self._on_ml_test_done(False, f"✕ Error inesperado: {e}"),
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ml_test_done(self, ok: bool, msg: str) -> None:
        self.test_ml_btn.configure(state="normal", text="Probar Conexión")
        self.ml_status_lbl.configure(
            text=msg, text_color="#4ade80" if ok else PALETTE["danger_fg"]
        )

    def _send_telegram_test(self) -> None:
        self.save_settings(silent=True)
        token = self.tele_token_entry.get().strip()
        chat_id = self.tele_chat_entry.get().strip()

        self.test_tele_btn.configure(state="disabled", text="Enviando...")
        self.tele_status_lbl.configure(
            text="Enviando mensaje de prueba...", text_color=PALETTE["text_secondary"]
        )

        def _worker() -> None:
            try:
                self.notifier.send_test_message(bot_token=token, chat_id=chat_id)
                self.after(
                    0,
                    lambda: self._on_tele_test_done(
                        True, "✓ Mensaje de prueba enviado correctamente a Telegram."
                    ),
                )
            except TelegramNotifierError as exc:
                self.after(0, lambda e=str(exc): self._on_tele_test_done(False, f"✕ {e}"))
            except Exception as exc:
                self.after(
                    0,
                    lambda e=str(exc): self._on_tele_test_done(False, f"✕ Error: {e}"),
                )

        threading.Thread(target=_worker, daemon=True).start()

    def _on_tele_test_done(self, ok: bool, msg: str) -> None:
        self.test_tele_btn.configure(state="normal", text="Enviar mensaje de prueba")
        self.tele_status_lbl.configure(
            text=msg, text_color="#4ade80" if ok else PALETTE["danger_fg"]
        )
