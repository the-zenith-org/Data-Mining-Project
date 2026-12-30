"""End-to-end Scheduled Micro-Batch ETL Pipeline Runner.

Usage:
    python -m etl.run_pipeline [--offline] [--limit-per-source 100] [--max-llm-calls 20]
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone

from etl.bronze_to_silver import transform_bronze_to_silver
from etl.db import ensure_schema_initialized, get_connection
from etl.ingest_bronze import ingest_to_bronze
from etl.silver_to_gold import refresh_gold_marts
from etl.sources import fetch_all_sources

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("etl.run_pipeline")


def run_pipeline(
    offline: bool = False,
    limit_per_source: int = 100,
    max_llm_calls: int | None = None,
    trigger_source: str = "cli",
) -> dict:
    """Execute Bronze -> Silver -> Gold pipeline and record audit entry in meta.pipeline_runs."""
    ensure_schema_initialized()
    batch_id = datetime.now(timezone.utc).strftime("batch_%Y%m%d_%H%M%S")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO meta.pipeline_runs (batch_id, trigger_source, status)
                VALUES (%s, %s, 'running')
                """,
                (batch_id, trigger_source),
            )

    try:
        records = fetch_all_sources(offline=offline, limit_per_source=limit_per_source)
        bronze_inserted = ingest_to_bronze(records, batch_id=batch_id)
        silver_stats = transform_bronze_to_silver(batch_id=batch_id, max_llm_calls=max_llm_calls)
        gold_counts = refresh_gold_marts()

        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE meta.pipeline_runs
                    SET finished_at = NOW(),
                        status = 'success',
                        bronze_inserted = %s,
                        silver_upserted = %s,
                        dedup_dropped = %s,
                        dq_flagged = %s,
                        gold_fact_rows = %s,
                        llm_calls = %s,
                        fallback_calls = %s,
                        notes = %s
                    WHERE batch_id = %s
                    """,
                    (
                        bronze_inserted,
                        silver_stats.silver_upserted,
                        silver_stats.dedup_dropped,
                        silver_stats.dq_flagged,
                        gold_counts.get("fact_job_market", 0),
                        silver_stats.llm_calls,
                        silver_stats.fallback_calls,
                        f"offline={offline}, gold={gold_counts}",
                        batch_id,
                    ),
                )

        summary = {
            "batch_id": batch_id,
            "bronze_inserted": bronze_inserted,
            "silver_upserted": silver_stats.silver_upserted,
            "dedup_dropped": silver_stats.dedup_dropped,
            "dq_flagged": silver_stats.dq_flagged,
            "llm_calls": silver_stats.llm_calls,
            "fallback_calls": silver_stats.fallback_calls,
            "gold_counts": gold_counts,
        }
        logger.info("Pipeline completed successfully: %s", summary)
        return summary

    except Exception as exc:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE meta.pipeline_runs
                    SET finished_at = NOW(), status = 'failed', notes = %s
                    WHERE batch_id = %s
                    """,
                    (str(exc)[:1000], batch_id),
                )
        logger.exception("Pipeline failed for batch %s", batch_id)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Job Market Medallion ETL Pipeline")
    parser.add_argument("--offline", action="store_true", help="Use local snapshot instead of live APIs")
    parser.add_argument("--limit-per-source", type=int, default=100, help="Max jobs to pull per API")
    parser.add_argument("--max-llm-calls", type=int, default=None, help="Max LLM calls per run")
    parser.add_argument("--trigger-source", type=str, default="cli", help="Origin label (cli or n8n)")
    args = parser.parse_args()

    run_pipeline(
        offline=args.offline,
        limit_per_source=args.limit_per_source,
        max_llm_calls=args.max_llm_calls,
        trigger_source=args.trigger_source,
    )


if __name__ == "__main__":
    main()
