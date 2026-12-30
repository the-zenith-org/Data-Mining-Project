"""Stage 1 -> Bronze Layer: Immutable raw JSONB ingestion with SHA-256 deduplication."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Iterable

from psycopg.types.json import Jsonb

from etl.db import get_connection
from etl.sources import RawJobRecord

logger = logging.getLogger(__name__)


def compute_payload_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ingest_to_bronze(records: Iterable[RawJobRecord], batch_id: str) -> int:
    """Insert raw payloads into bronze.raw_job_postings; returns newly inserted row count."""
    inserted = 0
    sql = """
        INSERT INTO bronze.raw_job_postings (
            batch_id, source_name, source_job_id, raw_payload, payload_hash
        )
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (source_name, source_job_id, payload_hash) DO NOTHING
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            for rec in records:
                payload_hash = compute_payload_hash(rec.payload)
                cur.execute(
                    sql,
                    (
                        batch_id,
                        rec.source_name,
                        rec.source_job_id,
                        Jsonb(rec.payload),
                        payload_hash,
                    ),
                )
                if cur.rowcount > 0:
                    inserted += 1
    logger.info("Bronze ingestion complete (batch=%s): %d new rows inserted", batch_id, inserted)
    return inserted
