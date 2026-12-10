"""Local SQLite database manager for RadarOfertas ML."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

from config_manager import get_app_dir


class DatabaseManager:
    """Thread-safe SQLite manager for tracked Mercado Libre items and price history."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.path.join(get_app_dir(), "radar_data.db")
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=15.0, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_db(self) -> None:
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tracked_items (
                    item_id TEXT PRIMARY KEY,
                    site_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    permalink TEXT,
                    thumbnail TEXT,
                    currency_id TEXT NOT NULL,
                    initial_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    previous_price REAL,
                    original_price REAL,
                    min_price REAL NOT NULL,
                    max_price REAL NOT NULL,
                    status TEXT DEFAULT 'active',
                    condition TEXT,
                    free_shipping INTEGER DEFAULT 0,
                    seller_reputation TEXT,
                    created_at TEXT NOT NULL,
                    last_checked_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL,
                    price REAL NOT NULL,
                    original_price REAL,
                    usd_price REAL,
                    usd_rate REAL,
                    checked_at TEXT NOT NULL,
                    FOREIGN KEY (item_id) REFERENCES tracked_items(item_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_price_history_item_time
                    ON price_history(item_id, checked_at DESC);
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    def is_tracked(self, item_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM tracked_items WHERE item_id = ?", (item_id,)
            ).fetchone()
            return row is not None

    def get_tracked_ids(self) -> set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT item_id FROM tracked_items").fetchall()
            return {row["item_id"] for row in rows}

    def add_tracked_item(
        self,
        item: dict[str, Any],
        usd_price: float | None = None,
        usd_rate: float | None = None,
    ) -> bool:
        """Insert a new tracked item and initial history entry. Returns False if duplicate."""
        item_id = str(item.get("id") or item.get("item_id") or "").strip().upper()
        if not item_id:
            raise ValueError("El producto no tiene un ID válido.")

        price = float(item.get("price") or 0.0)
        original_price = item.get("original_price")
        orig_val = float(original_price) if original_price is not None else None
        now = self._now_iso()

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM tracked_items WHERE item_id = ?", (item_id,)
            ).fetchone()
            if existing is not None:
                return False

            conn.execute(
                """
                INSERT INTO tracked_items (
                    item_id, site_id, title, permalink, thumbnail, currency_id,
                    initial_price, current_price, previous_price, original_price,
                    min_price, max_price, status, condition, free_shipping,
                    seller_reputation, created_at, last_checked_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    str(item.get("site_id") or item_id[:3]),
                    str(item.get("title") or "Sin título"),
                    str(item.get("permalink") or ""),
                    str(item.get("thumbnail") or ""),
                    str(item.get("currency_id") or "ARS"),
                    price,
                    price,
                    price,
                    orig_val,
                    price,
                    price,
                    str(item.get("status") or "active"),
                    str(item.get("condition") or ""),
                    1 if item.get("free_shipping") else 0,
                    str(item.get("seller_reputation") or ""),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO price_history (
                    item_id, price, original_price, usd_price, usd_rate, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, price, orig_val, usd_price, usd_rate, now),
            )
        return True

    def record_price_check(
        self,
        item_id: str,
        new_price: float,
        original_price: float | None = None,
        status: str | None = None,
        title: str | None = None,
        permalink: str | None = None,
        free_shipping: bool | None = None,
        usd_price: float | None = None,
        usd_rate: float | None = None,
    ) -> dict[str, Any]:
        """Update tracked item with latest price and append a price_history snapshot."""
        now = self._now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tracked_items WHERE item_id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Item {item_id} no encontrado en seguimiento.")

            old_current = float(row["current_price"])
            old_min = float(row["min_price"])
            old_max = float(row["max_price"])

            new_min = min(old_min, new_price) if new_price > 0 else old_min
            new_max = max(old_max, new_price) if new_price > 0 else old_max
            dropped_below_min = new_price > 0 and new_price < old_min

            conn.execute(
                """
                UPDATE tracked_items
                SET title = COALESCE(?, title),
                    permalink = COALESCE(?, permalink),
                    previous_price = ?,
                    current_price = ?,
                    original_price = ?,
                    min_price = ?,
                    max_price = ?,
                    status = COALESCE(?, status),
                    free_shipping = COALESCE(?, free_shipping),
                    last_checked_at = ?
                WHERE item_id = ?
                """,
                (
                    title,
                    permalink,
                    old_current,
                    new_price,
                    original_price,
                    new_min,
                    new_max,
                    status,
                    (1 if free_shipping else 0) if free_shipping is not None else None,
                    now,
                    item_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO price_history (
                    item_id, price, original_price, usd_price, usd_rate, checked_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item_id, new_price, original_price, usd_price, usd_rate, now),
            )

            updated = conn.execute(
                "SELECT * FROM tracked_items WHERE item_id = ?", (item_id,)
            ).fetchone()

        return {
            "item": dict(updated),
            "old_price": old_current,
            "old_min_price": old_min,
            "new_price": new_price,
            "dropped_below_min": dropped_below_min,
        }

    def list_tracked_items(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tracked_items ORDER BY created_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_price_history(self, item_id: str, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM price_history
                WHERE item_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (item_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_tracked_item(self, item_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM tracked_items WHERE item_id = ?", (item_id,))
