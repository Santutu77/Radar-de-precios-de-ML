"""Export utilities for Excel (.xlsx) and CSV (.csv) using openpyxl and stdlib csv."""

from __future__ import annotations

import csv
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def _prepare_explorer_rows(
    items: list[dict[str, Any]], usd_rate: float | None
) -> tuple[list[str], list[list[Any]]]:
    headers = [
        "Tramo",
        "% Descuento",
        "ID",
        "Título",
        "Precio Anterior",
        "Precio Actual",
        "Moneda",
        "Precio USD (US$)",
        "Cotización USD",
        "Condición",
        "Envío Gratis",
        "Reputación",
        "Enlace",
    ]
    rows: list[list[Any]] = []
    for item in items:
        price = float(item.get("price") or 0.0)
        orig = item.get("original_price")
        orig_val = float(orig) if orig is not None else ""
        usd_val = round(price / usd_rate, 2) if usd_rate and usd_rate > 0 else ""
        tier = item.get("tier") or {}
        tier_text = f"{tier.get('code', '')} - {tier.get('label', '')}".strip(" -")
        cond = "Nuevo" if item.get("condition") == "new" else (
            "Usado" if item.get("condition") == "used" else str(item.get("condition") or "")
        )
        rows.append(
            [
                tier_text,
                round(float(item.get("discount_pct") or 0.0), 2),
                item.get("id", ""),
                item.get("title", ""),
                orig_val,
                price,
                item.get("currency_id", ""),
                usd_val,
                round(usd_rate, 2) if usd_rate else "",
                cond,
                "Sí" if item.get("free_shipping") else "No",
                item.get("seller_reputation", ""),
                item.get("permalink", ""),
            ]
        )
    return headers, rows


def _prepare_tracker_rows(
    items: list[dict[str, Any]], usd_rate: float | None
) -> tuple[list[str], list[list[Any]]]:
    headers = [
        "ID",
        "Título",
        "Estado",
        "Precio Inicial",
        "Precio Actual",
        "Moneda",
        "Precio Actual (US$)",
        "Mínimo Histórico",
        "Mínimo (US$)",
        "Máximo Histórico",
        "Máximo (US$)",
        "Variación vs Inicial (%)",
        "Último Chequeo",
        "Enlace",
    ]
    rows: list[list[Any]] = []
    for item in items:
        init_p = float(item.get("initial_price") or 0.0)
        curr_p = float(item.get("current_price") or 0.0)
        min_p = float(item.get("min_price") or 0.0)
        max_p = float(item.get("max_price") or 0.0)
        var_pct = round(((curr_p - init_p) / init_p) * 100.0, 2) if init_p > 0 else 0.0

        def _usd(v: float) -> Any:
            return round(v / usd_rate, 2) if usd_rate and usd_rate > 0 and v > 0 else ""

        rows.append(
            [
                item.get("item_id", ""),
                item.get("title", ""),
                item.get("status", ""),
                init_p,
                curr_p,
                item.get("currency_id", ""),
                _usd(curr_p),
                min_p,
                _usd(min_p),
                max_p,
                _usd(max_p),
                var_pct,
                item.get("last_checked_at", ""),
                item.get("permalink", ""),
            ]
        )
    return headers, rows


def export_items(
    filepath: str,
    items: list[dict[str, Any]],
    usd_rate: float | None,
    mode: str = "explorer",
) -> None:
    """Export Explorer or Tracker items to .xlsx or .csv based on file extension."""
    if mode == "tracker":
        headers, rows = _prepare_tracker_rows(items, usd_rate)
    else:
        headers, rows = _prepare_explorer_rows(items, usd_rate)

    if filepath.lower().endswith(".csv"):
        _write_csv(filepath, headers, rows)
    else:
        if not filepath.lower().endswith(".xlsx"):
            filepath = f"{filepath}.xlsx"
        _write_xlsx(filepath, headers, rows, mode=mode)


def _write_csv(filepath: str, headers: list[str], rows: list[list[Any]]) -> None:
    with open(filepath, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh, delimiter=",")
        writer.writerow(headers)
        writer.writerows(rows)


def _write_xlsx(
    filepath: str, headers: list[str], rows: list[list[Any]], mode: str = "explorer"
) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Seguimiento" if mode == "tracker" else "Ofertas ML"

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="F8FAFC")
    body_font = Font(name="Segoe UI", size=10, color="0F172A")
    link_font = Font(name="Segoe UI", size=10, color="2563EB", underline="single")

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    link_col_idx = len(headers)
    for r_idx, row in enumerate(rows, start=2):
        ws.append(row)
        for c_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.font = body_font
            cell.alignment = Alignment(vertical="center")

            header_name = headers[c_idx - 1]
            if c_idx == link_col_idx and isinstance(cell.value, str) and cell.value.startswith("http"):
                cell.hyperlink = cell.value
                cell.font = link_font
            elif "(US$)" in header_name or "Cotización" in header_name:
                if isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0.00"
            elif "Precio" in header_name or "Mínimo" in header_name or "Máximo" in header_name:
                if isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0.00"
            elif "(%)" in header_name or "% Descuento" in header_name:
                if isinstance(cell.value, (int, float)):
                    cell.number_format = '0.00"%"'

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows) + 1)}"

    for col_idx, header in enumerate(headers, start=1):
        max_len = len(str(header))
        for r_idx in range(2, len(rows) + 2):
            val = ws.cell(row=r_idx, column=col_idx).value
            if val is not None:
                max_len = max(max_len, min(len(str(val)), 55))
        ws.column_dimensions[get_column_letter(col_idx)].width = max_len + 4

    wb.save(filepath)
