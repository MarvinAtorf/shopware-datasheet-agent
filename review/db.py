"""SQLite log of one row per run and one row per field."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shopware.client import FieldTypeMismatch


@dataclass(frozen=True)
class Run:
    """One extraction, plus the outcome of its approve attempt."""

    id: int
    product_id: str
    product_number: str
    product_name: str
    category: str
    model: str
    input_tokens: int
    output_tokens: int
    duration_seconds: float
    created_at: str
    pdf_path: str
    approve_state: str | None
    approve_payload: str | None
    approve_status: int | None
    approve_body: str | None
    field_set_outcome: str | None
    field_type_mismatches: tuple[FieldTypeMismatch, ...]


@dataclass(frozen=True)
class FieldDecision:
    """The proposed value and the reviewer's decision for one field."""

    run_id: int
    field_name: str
    position: int
    schema_type: str
    unit: str | None
    status: str
    proposed_value: Any
    final_value: Any
    decision: str | None
    evidence: str
    rounding_flag: bool
    shopware_value: Any


def init_db(path: Path) -> None:
    """Create the log tables when they are missing."""
    with _connect(path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                id INTEGER PRIMARY KEY,
                product_id TEXT NOT NULL,
                product_number TEXT NOT NULL,
                product_name TEXT NOT NULL,
                category TEXT NOT NULL,
                model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL,
                output_tokens INTEGER NOT NULL,
                duration_seconds REAL NOT NULL,
                created_at TEXT NOT NULL,
                pdf_path TEXT NOT NULL,
                approve_state TEXT,
                approve_payload TEXT,
                approve_status INTEGER,
                approve_body TEXT,
                field_set_outcome TEXT,
                field_type_mismatches TEXT
            )
            """
        )
        _add_column_if_missing(connection, "field_type_mismatches", "TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS field_decisions (
                id INTEGER PRIMARY KEY,
                run_id INTEGER NOT NULL REFERENCES runs(id),
                field_name TEXT NOT NULL,
                position INTEGER NOT NULL,
                schema_type TEXT NOT NULL,
                unit TEXT,
                status TEXT NOT NULL,
                proposed_value TEXT NOT NULL,
                final_value TEXT,
                decision TEXT,
                evidence TEXT NOT NULL,
                rounding_flag INTEGER NOT NULL,
                shopware_value TEXT NOT NULL,
                UNIQUE (run_id, field_name)
            )
            """
        )


def insert_run(
    path: Path,
    *,
    product_id: str,
    product_number: str,
    product_name: str,
    category: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    duration_seconds: float,
    pdf_path: str,
    fields: list[dict[str, Any]],
) -> Run:
    """Insert the run and one undecided row per field. Returns the run."""
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _connect(path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO runs (
                product_id, product_number, product_name, category, model,
                input_tokens, output_tokens, duration_seconds, created_at, pdf_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                product_number,
                product_name,
                category,
                model,
                input_tokens,
                output_tokens,
                duration_seconds,
                created_at,
                pdf_path,
            ),
        )
        run_id = int(cursor.lastrowid or 0)
        connection.executemany(
            """
            INSERT INTO field_decisions (
                run_id, field_name, position, schema_type, unit, status,
                proposed_value, evidence, rounding_flag, shopware_value
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    run_id,
                    field["field_name"],
                    field["position"],
                    field["schema_type"],
                    field["unit"],
                    field["status"],
                    json.dumps(field["proposed_value"], ensure_ascii=False),
                    field["evidence"],
                    1 if field["rounding_flag"] else 0,
                    json.dumps(field["shopware_value"], ensure_ascii=False),
                )
                for field in fields
            ],
        )
    run = get_run(path, run_id)
    if run is None:
        raise RuntimeError("The run row was not stored.")
    return run


def get_run(path: Path, run_id: int) -> Run | None:
    """Return one run, or None when the id is unknown."""
    with _connect(path) as connection:
        row = connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return None
    return _run(row)


def list_fields(path: Path, run_id: int) -> list[FieldDecision]:
    """Return the run's fields in schema order."""
    with _connect(path) as connection:
        rows = connection.execute(
            """
            SELECT * FROM field_decisions
            WHERE run_id = ?
            ORDER BY position
            """,
            (run_id,),
        ).fetchall()
    return [_field(row) for row in rows]


def get_field(path: Path, run_id: int, field_name: str) -> FieldDecision | None:
    """Return one field decision, or None when the field is not on the run."""
    with _connect(path) as connection:
        row = connection.execute(
            """
            SELECT * FROM field_decisions
            WHERE run_id = ? AND field_name = ?
            """,
            (run_id, field_name),
        ).fetchone()
    if row is None:
        return None
    return _field(row)


def set_decision(
    path: Path,
    run_id: int,
    field_name: str,
    decision: str,
    final_json: str | None,
) -> None:
    """Store accept, reject, or edit. final_json is null for reject."""
    with _connect(path) as connection:
        cursor = connection.execute(
            """
            UPDATE field_decisions
            SET decision = ?, final_value = ?
            WHERE run_id = ? AND field_name = ?
            """,
            (decision, final_json, run_id, field_name),
        )
        if cursor.rowcount != 1:
            raise KeyError(field_name)


def record_approve(
    path: Path,
    run_id: int,
    *,
    state: str,
    payload_json: str | None,
    status_code: int | None,
    body: str | None,
    field_set_outcome: str | None,
    field_type_mismatches: tuple[FieldTypeMismatch, ...] = (),
) -> None:
    """Store the approve outcome. state is 'approved' or 'failed'."""
    with _connect(path) as connection:
        cursor = connection.execute(
            """
            UPDATE runs
            SET approve_state = ?, approve_payload = ?, approve_status = ?,
                approve_body = ?, field_set_outcome = ?, field_type_mismatches = ?
            WHERE id = ?
            """,
            (
                state,
                payload_json,
                status_code,
                body,
                field_set_outcome,
                _mismatch_json(field_type_mismatches),
                run_id,
            ),
        )
        if cursor.rowcount != 1:
            raise KeyError(run_id)


def _add_column_if_missing(
    connection: sqlite3.Connection,
    name: str,
    definition: str,
) -> None:
    found = {row[1] for row in connection.execute("PRAGMA table_info(runs)")}
    if name not in found:
        connection.execute(f"ALTER TABLE runs ADD COLUMN {name} {definition}")


def _mismatch_json(mismatches: tuple[FieldTypeMismatch, ...]) -> str | None:
    if not mismatches:
        return None
    return json.dumps(
        [
            {
                "name": item.name,
                "shopware_type": item.shopware_type,
                "schema_type": item.schema_type,
            }
            for item in mismatches
        ],
        ensure_ascii=False,
    )


def _mismatches(raw: str | None) -> tuple[FieldTypeMismatch, ...]:
    if not raw:
        return ()
    loaded = json.loads(raw)
    if not isinstance(loaded, list):
        return ()
    return tuple(
        FieldTypeMismatch(
            name=item["name"],
            shopware_type=item["shopware_type"],
            schema_type=item["schema_type"],
        )
        for item in loaded
        if isinstance(item, dict)
    )


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _run(row: sqlite3.Row) -> Run:
    return Run(
        id=row["id"],
        product_id=row["product_id"],
        product_number=row["product_number"],
        product_name=row["product_name"],
        category=row["category"],
        model=row["model"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        duration_seconds=row["duration_seconds"],
        created_at=row["created_at"],
        pdf_path=row["pdf_path"],
        approve_state=row["approve_state"],
        approve_payload=row["approve_payload"],
        approve_status=row["approve_status"],
        approve_body=row["approve_body"],
        field_set_outcome=row["field_set_outcome"],
        field_type_mismatches=_mismatches(row["field_type_mismatches"]),
    )


def _field(row: sqlite3.Row) -> FieldDecision:
    final_json = row["final_value"]
    return FieldDecision(
        run_id=row["run_id"],
        field_name=row["field_name"],
        position=row["position"],
        schema_type=row["schema_type"],
        unit=row["unit"],
        status=row["status"],
        proposed_value=json.loads(row["proposed_value"]),
        final_value=None if final_json is None else json.loads(final_json),
        decision=row["decision"],
        evidence=row["evidence"],
        rounding_flag=bool(row["rounding_flag"]),
        shopware_value=json.loads(row["shopware_value"]),
    )
