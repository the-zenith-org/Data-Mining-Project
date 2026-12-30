"""PostgreSQL connection helpers for the Medallion Data Warehouse."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row

from etl.config import PROJECT_ROOT, get_settings


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    settings = get_settings()
    conn = psycopg.connect(settings.dsn, row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_schema_initialized() -> None:
    """Idempotently execute the Medallion DDL script if schemas/tables don't exist."""
    ddl_path = PROJECT_ROOT / "db" / "init" / "001_init_schemas.sql"
    sql = ddl_path.read_text(encoding="utf-8")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
