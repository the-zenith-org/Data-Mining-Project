"""Data source fetchers for Scheduled Micro-Batch ingestion.

Supported sources:
- RemoteOK API (https://remoteok.com/api)
- Arbeitnow API (https://www.arbeitnow.com/api/job-board-api)
- Local offline snapshot fallback (etl/sample_data/jobs_snapshot.json)
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from etl.config import PROJECT_ROOT, get_settings

logger = logging.getLogger(__name__)

REMOTEOK_URL = "https://remoteok.com/api"
ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"
SNAPSHOT_PATH = PROJECT_ROOT / "etl" / "sample_data" / "jobs_snapshot.json"

HEADERS = {
    "User-Agent": "JobMarketSkillAnalyzer/1.0 (Academic Data Mining Project)",
    "Accept": "application/json",
}


@dataclass
class RawJobRecord:
    source_name: str
    source_job_id: str
    payload: dict[str, Any]


def fetch_remoteok(limit: int = 120) -> list[RawJobRecord]:
    """Fetch jobs from RemoteOK public API (element 0 is API legal metadata)."""
    settings = get_settings()
    resp = requests.get(
        REMOTEOK_URL,
        headers=HEADERS,
        timeout=settings.request_timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    records: list[RawJobRecord] = []
    for item in data:
        if not isinstance(item, dict) or not item.get("position"):
            continue
        job_id = str(item.get("id") or item.get("slug") or item.get("url") or "")
        if not job_id:
            continue
        records.append(RawJobRecord(source_name="remoteok", source_job_id=job_id, payload=item))
        if len(records) >= limit:
            break
    logger.info("Fetched %d jobs from RemoteOK", len(records))
    return records


def fetch_arbeitnow(limit: int = 120) -> list[RawJobRecord]:
    """Fetch jobs from Arbeitnow public job-board API."""
    settings = get_settings()
    resp = requests.get(
        ARBEITNOW_URL,
        headers=HEADERS,
        timeout=settings.request_timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json().get("data", [])
    records: list[RawJobRecord] = []
    for item in data:
        if not isinstance(item, dict) or not item.get("title"):
            continue
        job_id = str(item.get("slug") or item.get("url") or "")
        if not job_id:
            continue
        records.append(RawJobRecord(source_name="arbeitnow", source_job_id=job_id, payload=item))
        if len(records) >= limit:
            break
    logger.info("Fetched %d jobs from Arbeitnow", len(records))
    return records


def load_offline_snapshot(path: Path = SNAPSHOT_PATH) -> list[RawJobRecord]:
    """Load local snapshot JSON for offline demos or network fallback."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    records: list[RawJobRecord] = []
    for entry in raw:
        records.append(
            RawJobRecord(
                source_name=entry["source_name"],
                source_job_id=str(entry["source_job_id"]),
                payload=entry["payload"],
            )
        )
    logger.info("Loaded %d jobs from offline snapshot %s", len(records), path.name)
    return records


def fetch_all_sources(offline: bool = False, limit_per_source: int = 100) -> list[RawJobRecord]:
    """Fetch from all configured sources with graceful fallback to offline snapshot."""
    if offline:
        return load_offline_snapshot()

    all_records: list[RawJobRecord] = []
    for name, fetcher in (("remoteok", fetch_remoteok), ("arbeitnow", fetch_arbeitnow)):
        try:
            all_records.extend(fetcher(limit=limit_per_source))
        except Exception as exc:
            logger.warning("Failed to fetch from %s: %s", name, exc)

    if not all_records:
        logger.warning("All live APIs failed; falling back to offline snapshot.")
        all_records = load_offline_snapshot()

    return all_records
