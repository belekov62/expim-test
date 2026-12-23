from __future__ import annotations

import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).with_name("schema.sql")
DEFAULT_DB = ROOT / "data" / "expim.db"


def db_path() -> Path:
    return Path(os.environ.get("EXPIM_DB", DEFAULT_DB))


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(path or db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executemany("INSERT OR IGNORE INTO marketplaces(code, name) VALUES (?, ?)",
                     [("ozon", "Ozon"), ("wb", "Wildberries")])
    conn.commit()
    return conn


def reset(conn: sqlite3.Connection) -> None:
    """Очищает операционные данные (для демо: «вернуть тестовые данные»)."""
    with conn:
        for table in ("cogs_allocations", "financial_operations", "returns", "sales",
                      "receipts", "listings", "products", "raw_imports"):
            conn.execute(f"DELETE FROM {table}")


def rub_to_kop(value) -> int:
    return int(round(float(value) * 100))
