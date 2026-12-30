"""Stage 2 -> Silver Layer: Clean, deduplicate, standardize, and extract skills."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from etl.config import get_settings
from etl.db import get_connection
from etl.llm_extractor import extract_job_attributes
from etl.taxonomy import classify_region, strip_html

logger = logging.getLogger(__name__)


@dataclass
class SilverTransformStats:
    silver_upserted: int = 0
    dedup_dropped: int = 0
    dq_flagged: int = 0
    llm_calls: int = 0
    fallback_calls: int = 0


def build_canonical_key(company: str, title: str) -> str:
    norm_company = re.sub(r"[^a-z0-9]+", " ", company.lower()).strip()
    norm_title = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    raw = f"{norm_company}|{norm_title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _parse_posted_at(source_name: str, payload: dict[str, Any]) -> datetime | None:
    if source_name == "remoteok":
        raw_date = payload.get("date")
        if isinstance(raw_date, str) and raw_date:
            try:
                return datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            except ValueError:
                pass
        epoch = payload.get("epoch")
        if isinstance(epoch, (int, float)):
            return datetime.fromtimestamp(float(epoch), tz=timezone.utc)
    elif source_name == "arbeitnow":
        created = payload.get("created_at")
        if isinstance(created, (int, float)):
            return datetime.fromtimestamp(float(created), tz=timezone.utc)
        if isinstance(created, str) and created:
            try:
                return datetime.fromisoformat(created.replace("Z", "+00:00"))
            except ValueError:
                pass
    return datetime.now(timezone.utc)


def _normalize_tags(raw_tags: Any) -> list[str]:
    if isinstance(raw_tags, list):
        return [str(t).strip() for t in raw_tags if t]
    if isinstance(raw_tags, str) and raw_tags.strip():
        return [t.strip() for t in raw_tags.split(",") if t.strip()]
    return []


def _extract_source_fields(source_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    if source_name == "remoteok":
        return {
            "title": str(payload.get("position") or "").strip(),
            "company": str(payload.get("company") or "").strip(),
            "location": str(payload.get("location") or "Worldwide").strip(),
            "remote_flag": True,
            "tags": _normalize_tags(payload.get("tags")),
            "salary_min": payload.get("salary_min"),
            "salary_max": payload.get("salary_max"),
            "url": str(payload.get("url") or payload.get("apply_url") or "").strip(),
            "description": strip_html(payload.get("description")),
            "posted_at": _parse_posted_at(source_name, payload),
        }
    # Arbeitnow or generic schema
    return {
        "title": str(payload.get("title") or payload.get("position") or "").strip(),
        "company": str(payload.get("company_name") or payload.get("company") or "").strip(),
        "location": str(payload.get("location") or "").strip(),
        "remote_flag": bool(payload.get("remote")) if "remote" in payload else None,
        "tags": _normalize_tags(payload.get("tags")),
        "salary_min": payload.get("salary_min"),
        "salary_max": payload.get("salary_max"),
        "url": str(payload.get("url") or "").strip(),
        "description": strip_html(payload.get("description")),
        "posted_at": _parse_posted_at(source_name, payload),
    }


def transform_bronze_to_silver(
    batch_id: str,
    max_llm_calls: int | None = None,
) -> SilverTransformStats:
    """Process unprocessed Bronze rows into Silver jobs, skills, and DQ logs."""
    settings = get_settings()
    llm_budget = settings.max_llm_calls_per_run if max_llm_calls is None else max_llm_calls
    stats = SilverTransformStats()

    fetch_sql = """
        SELECT b.id, b.source_name, b.source_job_id, b.raw_payload
        FROM bronze.raw_job_postings b
        LEFT JOIN silver.jobs s ON s.bronze_id = b.id
        LEFT JOIN silver.data_quality_issues dq ON dq.bronze_id = b.id
        WHERE s.bronze_id IS NULL AND dq.bronze_id IS NULL
        ORDER BY b.id ASC
    """

    upsert_job_sql = """
        INSERT INTO silver.jobs (
            bronze_id, canonical_key, source_name, source_job_id,
            title, company, role_family, seniority_level, work_mode,
            location_raw, region, salary_min_usd, salary_max_usd, salary_mid_usd,
            has_salary, posted_at, url, description_clean, extraction_method
        )
        VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s
        )
        ON CONFLICT (canonical_key) DO NOTHING
        RETURNING job_id
    """

    insert_skill_sql = """
        INSERT INTO silver.job_skills (job_id, skill_name, skill_category, extraction_source)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (job_id, skill_name) DO NOTHING
    """

    insert_dq_sql = """
        INSERT INTO silver.data_quality_issues (batch_id, bronze_id, source_name, issue_type, details)
        VALUES (%s, %s, %s, %s, %s)
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(fetch_sql)
            rows = cur.fetchall()

            for row in rows:
                bronze_id = row["id"]
                source_name = row["source_name"]
                source_job_id = row["source_job_id"]
                payload = row["raw_payload"]

                fields = _extract_source_fields(source_name, payload)
                if not fields["title"] or not fields["company"]:
                    cur.execute(
                        insert_dq_sql,
                        (
                            batch_id,
                            bronze_id,
                            source_name,
                            "missing_required_field",
                            f"Missing title or company for source_job_id={source_job_id}",
                        ),
                    )
                    stats.dq_flagged += 1
                    continue

                canonical_key = build_canonical_key(fields["company"], fields["title"])
                allow_llm = stats.llm_calls < llm_budget

                extracted = extract_job_attributes(
                    title=fields["title"],
                    description_clean=fields["description"],
                    location=fields["location"],
                    tags=fields["tags"],
                    raw_salary_min=fields["salary_min"],
                    raw_salary_max=fields["salary_max"],
                    remote_flag=fields["remote_flag"],
                    allow_llm=allow_llm,
                )

                if extracted.extraction_method in ("gemini", "openai"):
                    stats.llm_calls += 1
                else:
                    stats.fallback_calls += 1

                s_min = extracted.salary_min_usd
                s_max = extracted.salary_max_usd
                s_mid = round((s_min + s_max) / 2.0, 2) if (s_min is not None and s_max is not None) else None
                has_salary = s_mid is not None
                region = classify_region(fields["location"])

                cur.execute(
                    upsert_job_sql,
                    (
                        bronze_id,
                        canonical_key,
                        source_name,
                        source_job_id,
                        fields["title"],
                        fields["company"],
                        extracted.role_family,
                        extracted.seniority_level,
                        extracted.work_mode,
                        fields["location"],
                        region,
                        s_min,
                        s_max,
                        s_mid,
                        has_salary,
                        fields["posted_at"],
                        fields["url"],
                        fields["description"][:4000],
                        extracted.extraction_method,
                    ),
                )
                result = cur.fetchone()
                if result is None:
                    cur.execute(
                        insert_dq_sql,
                        (
                            batch_id,
                            bronze_id,
                            source_name,
                            "duplicate_job",
                            f"Duplicate canonical_key={canonical_key} ({fields['company']} - {fields['title']})",
                        ),
                    )
                    stats.dedup_dropped += 1
                    continue

                job_id = result["job_id"]
                stats.silver_upserted += 1

                for skill in extracted.skills:
                    cur.execute(
                        insert_skill_sql,
                        (job_id, skill.name, skill.category, extracted.extraction_method),
                    )

    logger.info(
        "Silver transform complete: upserted=%d, dedup_dropped=%d, dq_flagged=%d, llm=%d, fallback=%d",
        stats.silver_upserted,
        stats.dedup_dropped,
        stats.dq_flagged,
        stats.llm_calls,
        stats.fallback_calls,
    )
    return stats
