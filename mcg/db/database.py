"""SQLite connection and transaction management."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator


_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


class Database:
    """Thread-safe SQLite wrapper with WAL mode and explicit transactions."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            str(self.db_path),
            check_same_thread=False,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        self._conn.row_factory = sqlite3.Row
        self._apply_schema()

    # ------------------------------------------------------------------
    # Schema management
    # ------------------------------------------------------------------

    def _apply_schema(self) -> None:
        schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        self._conn.executescript(schema_sql)
        self._conn.commit()

    # ------------------------------------------------------------------
    # Transaction context manager
    # ------------------------------------------------------------------

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        try:
            self._conn.execute("BEGIN")
            yield self._conn
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------
    # Convenience query methods
    # ------------------------------------------------------------------

    def execute(
        self, sql: str, params: dict[str, Any] | tuple = ()
    ) -> sqlite3.Cursor:
        return self._conn.execute(sql, params)

    def fetchall(
        self, sql: str, params: dict[str, Any] | tuple = ()
    ) -> list[sqlite3.Row]:
        return self._conn.execute(sql, params).fetchall()

    def fetchone(
        self, sql: str, params: dict[str, Any] | tuple = ()
    ) -> sqlite3.Row | None:
        return self._conn.execute(sql, params).fetchone()

    def log_audit(
        self,
        event_type: str,
        entity_type: str,
        entity_id: str,
        agent_name: str | None = None,
        details: dict | None = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO audit_log (event_type, entity_type, entity_id,
                                   agent_name, details)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                event_type,
                entity_type,
                entity_id,
                agent_name,
                json.dumps(details or {}),
            ),
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
