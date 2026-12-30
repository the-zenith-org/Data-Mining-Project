"""Stage 3 -> Gold Layer (Data Mart): Aggregated business-ready tables for BI and ML."""

from __future__ import annotations

import logging

from etl.db import get_connection

logger = logging.getLogger(__name__)


def refresh_gold_marts() -> dict[str, int]:
    """Rebuild all Gold Data Mart tables transactionally from Silver tables."""
    counts: dict[str, int] = {}

    with get_connection() as conn:
        with conn.cursor() as cur:
            # 1. gold.fact_job_market
            cur.execute("TRUNCATE TABLE gold.fact_job_market;")
            cur.execute(
                """
                INSERT INTO gold.fact_job_market (
                    job_id, source_name, title, company, role_family,
                    seniority_level, work_mode, region,
                    salary_min_usd, salary_max_usd, salary_mid_usd, has_salary,
                    skill_count, skills_list, posted_date, url, extraction_method, refreshed_at
                )
                SELECT
                    j.job_id,
                    j.source_name,
                    j.title,
                    j.company,
                    j.role_family,
                    j.seniority_level,
                    j.work_mode,
                    j.region,
                    j.salary_min_usd,
                    j.salary_max_usd,
                    j.salary_mid_usd,
                    j.has_salary,
                    COALESCE(s.skill_count, 0),
                    COALESCE(s.skills_list, ARRAY[]::TEXT[]),
                    COALESCE(j.posted_at::DATE, CURRENT_DATE),
                    j.url,
                    j.extraction_method,
                    NOW()
                FROM silver.jobs j
                LEFT JOIN (
                    SELECT
                        job_id,
                        COUNT(*)::INTEGER AS skill_count,
                        ARRAY_AGG(skill_name ORDER BY skill_name) AS skills_list
                    FROM silver.job_skills
                    GROUP BY job_id
                ) s ON s.job_id = j.job_id;
                """
            )
            counts["fact_job_market"] = cur.rowcount

            # 2. gold.mart_skill_demand
            cur.execute("TRUNCATE TABLE gold.mart_skill_demand;")
            cur.execute(
                """
                WITH role_totals AS (
                    SELECT role_family, COUNT(*)::NUMERIC AS total_role_jobs
                    FROM silver.jobs
                    GROUP BY role_family
                )
                INSERT INTO gold.mart_skill_demand (
                    skill_name, skill_category, role_family,
                    job_count, demand_share_pct, avg_salary_usd, median_salary_usd, refreshed_at
                )
                SELECT
                    sk.skill_name,
                    MIN(sk.skill_category) AS skill_category,
                    j.role_family,
                    COUNT(DISTINCT j.job_id)::INTEGER AS job_count,
                    ROUND(COUNT(DISTINCT j.job_id)::NUMERIC * 100.0 / NULLIF(rt.total_role_jobs, 0), 2) AS demand_share_pct,
                    ROUND(AVG(j.salary_mid_usd), 2) AS avg_salary_usd,
                    ROUND(
                        (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY j.salary_mid_usd))::NUMERIC,
                        2
                    ) AS median_salary_usd,
                    NOW()
                FROM silver.job_skills sk
                JOIN silver.jobs j ON j.job_id = sk.job_id
                JOIN role_totals rt ON rt.role_family = j.role_family
                GROUP BY sk.skill_name, j.role_family, rt.total_role_jobs;
                """
            )
            counts["mart_skill_demand"] = cur.rowcount

            # 3. gold.mart_role_salary_summary
            cur.execute("TRUNCATE TABLE gold.mart_role_salary_summary;")
            cur.execute(
                """
                INSERT INTO gold.mart_role_salary_summary (
                    role_family, seniority_level, work_mode,
                    job_count, jobs_with_salary,
                    p25_salary_usd, median_salary_usd, p75_salary_usd, avg_salary_usd,
                    remote_share_pct, refreshed_at
                )
                SELECT
                    role_family,
                    seniority_level,
                    work_mode,
                    COUNT(*)::INTEGER AS job_count,
                    COUNT(*) FILTER (WHERE has_salary)::INTEGER AS jobs_with_salary,
                    ROUND((PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY salary_mid_usd))::NUMERIC, 2) AS p25_salary_usd,
                    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY salary_mid_usd))::NUMERIC, 2) AS median_salary_usd,
                    ROUND((PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY salary_mid_usd))::NUMERIC, 2) AS p75_salary_usd,
                    ROUND(AVG(salary_mid_usd), 2) AS avg_salary_usd,
                    ROUND(
                        COUNT(*) FILTER (WHERE work_mode = 'Remote')::NUMERIC * 100.0 / NULLIF(COUNT(*), 0),
                        2
                    ) AS remote_share_pct,
                    NOW()
                FROM silver.jobs
                GROUP BY role_family, seniority_level, work_mode;
                """
            )
            counts["mart_role_salary_summary"] = cur.rowcount

            # 4. gold.mart_daily_trends
            cur.execute("TRUNCATE TABLE gold.mart_daily_trends;")
            cur.execute(
                """
                INSERT INTO gold.mart_daily_trends (
                    posted_date, role_family, job_count, avg_salary_usd, remote_count, refreshed_at
                )
                SELECT
                    COALESCE(posted_at::DATE, CURRENT_DATE) AS posted_date,
                    role_family,
                    COUNT(*)::INTEGER AS job_count,
                    ROUND(AVG(salary_mid_usd), 2) AS avg_salary_usd,
                    COUNT(*) FILTER (WHERE work_mode = 'Remote')::INTEGER AS remote_count,
                    NOW()
                FROM silver.jobs
                GROUP BY COALESCE(posted_at::DATE, CURRENT_DATE), role_family;
                """
            )
            counts["mart_daily_trends"] = cur.rowcount

            # 5. gold.mart_ml_features (strictly curated for ML salary modeling)
            cur.execute("TRUNCATE TABLE gold.mart_ml_features;")
            cur.execute(
                """
                INSERT INTO gold.mart_ml_features (
                    job_id, role_family, seniority_level, work_mode, region,
                    skill_count, skills_list, salary_mid_usd, refreshed_at
                )
                SELECT
                    job_id,
                    role_family,
                    seniority_level,
                    work_mode,
                    region,
                    skill_count,
                    skills_list,
                    salary_mid_usd,
                    NOW()
                FROM gold.fact_job_market
                WHERE has_salary = TRUE AND salary_mid_usd IS NOT NULL;
                """
            )
            counts["mart_ml_features"] = cur.rowcount

    logger.info("Gold Data Mart refreshed: %s", counts)
    return counts
