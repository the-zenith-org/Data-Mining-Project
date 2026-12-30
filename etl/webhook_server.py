"""Lightweight HTTP bridge allowing n8n to trigger Silver & Gold Medallion transforms.

Usage:
    python -m etl.webhook_server [--port 8000]

Endpoints:
    GET  /health     -> Returns service status
    POST /transform  -> Runs bronze_to_silver + silver_to_gold and logs to meta.pipeline_runs
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

from etl.bronze_to_silver import transform_bronze_to_silver
from etl.db import ensure_schema_initialized, get_connection
from etl.silver_to_gold import refresh_gold_marts

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("etl.webhook_server")


class TransformHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "service": "job-market-etl-bridge"})
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/transform":
            self._send_json(404, {"error": "Not found"})
            return

        content_len = int(self.headers.get("Content-Length", "0"))
        body_raw = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            req = json.loads(body_raw.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            req = {}

        batch_id = str(
            req.get("batch_id")
            or datetime.now(timezone.utc).strftime("n8n_%Y%m%d_%H%M%S")
        )
        max_llm = req.get("max_llm_calls")

        try:
            ensure_schema_initialized()
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO meta.pipeline_runs (batch_id, trigger_source, status)
                        VALUES (%s, 'n8n', 'running')
                        ON CONFLICT (batch_id) DO NOTHING
                        """,
                        (batch_id,),
                    )

            silver_stats = transform_bronze_to_silver(batch_id=batch_id, max_llm_calls=max_llm)
            gold_counts = refresh_gold_marts()

            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE meta.pipeline_runs
                        SET finished_at = NOW(),
                            status = 'success',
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
                            silver_stats.silver_upserted,
                            silver_stats.dedup_dropped,
                            silver_stats.dq_flagged,
                            gold_counts.get("fact_job_market", 0),
                            silver_stats.llm_calls,
                            silver_stats.fallback_calls,
                            f"n8n webhook transform; gold={gold_counts}",
                            batch_id,
                        ),
                    )

            self._send_json(
                200,
                {
                    "status": "success",
                    "batch_id": batch_id,
                    "silver_upserted": silver_stats.silver_upserted,
                    "dedup_dropped": silver_stats.dedup_dropped,
                    "gold_counts": gold_counts,
                },
            )
        except Exception as exc:
            logger.exception("Webhook transform failed")
            self._send_json(500, {"status": "failed", "error": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser(description="Start n8n -> Python Medallion Transform Bridge")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    server = HTTPServer((args.host, args.port), TransformHandler)
    logger.info("Listening on http://%s:%d (POST /transform, GET /health)", args.host, args.port)
    server.serve_forever()


if __name__ == "__main__":
    main()
