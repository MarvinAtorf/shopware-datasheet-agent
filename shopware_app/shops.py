"""Per-shop credentials in the review SQLite database."""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class Shop:
    """One registered shop. Credentials are active only after confirmation."""

    shop_id: str
    shop_url: str | None
    shop_secret: str | None
    pending_shop_secret: str | None
    pending_shop_url: str | None
    api_key: str | None
    secret_key: str | None

    @property
    def is_confirmed(self) -> bool:
        return bool(self.shop_url and self.shop_secret and self.api_key and self.secret_key)


def init_shops(path: Path) -> None:
    """Create the shops table when it is missing."""
    with _connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS shops (
                shop_id TEXT PRIMARY KEY,
                shop_url TEXT,
                shop_secret TEXT,
                pending_shop_secret TEXT,
                pending_shop_url TEXT,
                api_key TEXT,
                secret_key TEXT,
                confirmed_at TEXT
            )
            """
        )


def get_shop(path: Path, shop_id: str) -> Shop | None:
    """Return the shop row, or None when the id is unknown."""
    with _connect(path) as connection:
        row = connection.execute(
            "SELECT * FROM shops WHERE shop_id = ?",
            (shop_id,),
        ).fetchone()
    if row is None:
        return None
    return _shop(row)


def save_pending(path: Path, shop_id: str, shop_url: str, pending_secret: str) -> None:
    """Store a registration that is not active until confirmation.

    An existing shop keeps its current secret and API keys.
    """
    with _connect(path) as connection:
        connection.execute(
            """
            INSERT INTO shops (
                shop_id, shop_url, shop_secret, pending_shop_secret, pending_shop_url,
                api_key, secret_key, confirmed_at
            ) VALUES (?, NULL, NULL, ?, ?, NULL, NULL, NULL)
            ON CONFLICT(shop_id) DO UPDATE SET
                pending_shop_secret = excluded.pending_shop_secret,
                pending_shop_url = excluded.pending_shop_url
            """,
            (shop_id, pending_secret, shop_url),
        )


def confirm_shop(path: Path, shop_id: str, shop_url: str, api_key: str, secret_key: str) -> bool:
    """Promote the pending secret and store the Admin API keys.

    Returns False when there is no matching pending registration.
    """
    confirmed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _connect(path) as connection:
        cursor = connection.execute(
            """
            UPDATE shops
            SET shop_url = ?,
                shop_secret = pending_shop_secret,
                api_key = ?,
                secret_key = ?,
                confirmed_at = ?,
                pending_shop_secret = NULL,
                pending_shop_url = NULL
            WHERE shop_id = ?
              AND pending_shop_secret IS NOT NULL
              AND pending_shop_url = ?
            """,
            (shop_url, api_key, secret_key, confirmed_at, shop_id, shop_url),
        )
        return cursor.rowcount == 1


def generate_shop_secret(*blocked: str | None) -> str:
    """Return a new 64-character shop secret, different from the blocked values."""
    taken = {item for item in blocked if item}
    for _ in range(5):
        secret = secrets.token_hex(32)
        if secret not in taken:
            return secret
    raise RuntimeError("Could not generate a shop secret.")


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def _shop(row: sqlite3.Row) -> Shop:
    return Shop(
        shop_id=row["shop_id"],
        shop_url=row["shop_url"],
        shop_secret=row["shop_secret"],
        pending_shop_secret=row["pending_shop_secret"],
        pending_shop_url=row["pending_shop_url"],
        api_key=row["api_key"],
        secret_key=row["secret_key"],
    )
