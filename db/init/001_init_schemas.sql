-- ============================================================================
-- Medallion Data Warehouse Initialization
-- Schemas: meta (observability), bronze (raw), silver (cleaned), gold (data mart)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;

-- ----------------------------------------------------------------------------
-- META: Pipeline execution audit log
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta.pipeline_runs (
    run_id          SERIAL PRIMARY KEY,
    batch_id        TEXT NOT NULL UNIQUE,
    trigger_source  TEXT NOT NULL DEFAULT 'cli',
    started_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    status          TEXT NOT NULL DEFAULT 'running',
    bronze_inserted INTEGER NOT NULL DEFAULT 0,
    silver_upserted INTEGER NOT NULL DEFAULT 0,
    dedup_dropped   INTEGER NOT NULL DEFAULT 0,
    dq_flagged      INTEGER NOT NULL DEFAULT 0,
    gold_fact_rows  INTEGER NOT NULL DEFAULT 0,
    llm_calls       INTEGER NOT NULL DEFAULT 0,
    fallback_calls  INTEGER NOT NULL DEFAULT 0,
    notes           TEXT
);

-- ----------------------------------------------------------------------------
-- BRONZE: Immutable raw ingestion layer
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS bronze.raw_job_postings (
    id              BIGSERIAL PRIMARY KEY,
    batch_id        TEXT NOT NULL,
    source_name     TEXT NOT NULL,
    source_job_id   TEXT NOT NULL,
    raw_payload     JSONB NOT NULL,
    payload_hash    TEXT NOT NULL,
    ingested_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_bronze_source_job_hash UNIQUE (source_name, source_job_id, payload_hash)
);

CREATE INDEX IF NOT EXISTS idx_bronze_ingested_at ON bronze.raw_job_postings (ingested_at DESC);
CREATE INDEX IF NOT EXISTS idx_bronze_batch_id ON bronze.raw_job_postings (batch_id);

-- ----------------------------------------------------------------------------
-- SILVER: Cleaned, deduplicated, standardized layer
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS silver.jobs (
    job_id              BIGSERIAL PRIMARY KEY,
    bronze_id           BIGINT NOT NULL REFERENCES bronze.raw_job_postings(id),
    canonical_key       TEXT NOT NULL UNIQUE,
    source_name         TEXT NOT NULL,
    source_job_id       TEXT NOT NULL,
    title               TEXT NOT NULL,
    company             TEXT NOT NULL,
    role_family         TEXT NOT NULL,
    seniority_level     TEXT NOT NULL,
    work_mode           TEXT NOT NULL,
    location_raw        TEXT,
    region              TEXT NOT NULL,
    salary_min_usd      NUMERIC(12, 2),
    salary_max_usd      NUMERIC(12, 2),
    salary_mid_usd      NUMERIC(12, 2),
    has_salary          BOOLEAN NOT NULL DEFAULT FALSE,
    posted_at           TIMESTAMPTZ,
    url                 TEXT,
    description_clean   TEXT,
    extraction_method   TEXT NOT NULL DEFAULT 'fallback',
    processed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_silver_role_family ON silver.jobs (role_family);
CREATE INDEX IF NOT EXISTS idx_silver_seniority ON silver.jobs (seniority_level);
CREATE INDEX IF NOT EXISTS idx_silver_posted_at ON silver.jobs (posted_at DESC);

CREATE TABLE IF NOT EXISTS silver.job_skills (
    job_id              BIGINT NOT NULL REFERENCES silver.jobs(job_id) ON DELETE CASCADE,
    skill_name          TEXT NOT NULL,
    skill_category      TEXT NOT NULL,
    extraction_source   TEXT NOT NULL DEFAULT 'fallback',
    PRIMARY KEY (job_id, skill_name)
);

CREATE INDEX IF NOT EXISTS idx_silver_job_skills_name ON silver.job_skills (skill_name);
CREATE INDEX IF NOT EXISTS idx_silver_job_skills_cat ON silver.job_skills (skill_category);

CREATE TABLE IF NOT EXISTS silver.data_quality_issues (
    issue_id        BIGSERIAL PRIMARY KEY,
    batch_id        TEXT NOT NULL,
    bronze_id       BIGINT REFERENCES bronze.raw_job_postings(id),
    source_name     TEXT NOT NULL,
    issue_type      TEXT NOT NULL,
    details         TEXT,
    logged_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ----------------------------------------------------------------------------
-- GOLD: Business-ready Data Mart (Serving Layer reads exclusively from here)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS gold.fact_job_market (
    job_id              BIGINT PRIMARY KEY,
    source_name         TEXT NOT NULL,
    title               TEXT NOT NULL,
    company             TEXT NOT NULL,
    role_family         TEXT NOT NULL,
    seniority_level     TEXT NOT NULL,
    work_mode           TEXT NOT NULL,
    region              TEXT NOT NULL,
    salary_min_usd      NUMERIC(12, 2),
    salary_max_usd      NUMERIC(12, 2),
    salary_mid_usd      NUMERIC(12, 2),
    has_salary          BOOLEAN NOT NULL,
    skill_count         INTEGER NOT NULL,
    skills_list         TEXT[] NOT NULL DEFAULT '{}',
    posted_date         DATE,
    url                 TEXT,
    extraction_method   TEXT NOT NULL,
    refreshed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS gold.mart_skill_demand (
    skill_name          TEXT NOT NULL,
    skill_category      TEXT NOT NULL,
    role_family         TEXT NOT NULL,
    job_count           INTEGER NOT NULL,
    demand_share_pct    NUMERIC(6, 2) NOT NULL,
    avg_salary_usd      NUMERIC(12, 2),
    median_salary_usd   NUMERIC(12, 2),
    refreshed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (skill_name, role_family)
);

CREATE TABLE IF NOT EXISTS gold.mart_role_salary_summary (
    role_family         TEXT NOT NULL,
    seniority_level     TEXT NOT NULL,
    work_mode           TEXT NOT NULL,
    job_count           INTEGER NOT NULL,
    jobs_with_salary    INTEGER NOT NULL,
    p25_salary_usd      NUMERIC(12, 2),
    median_salary_usd   NUMERIC(12, 2),
    p75_salary_usd      NUMERIC(12, 2),
    avg_salary_usd      NUMERIC(12, 2),
    remote_share_pct    NUMERIC(6, 2) NOT NULL,
    refreshed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (role_family, seniority_level, work_mode)
);

CREATE TABLE IF NOT EXISTS gold.mart_daily_trends (
    posted_date         DATE NOT NULL,
    role_family         TEXT NOT NULL,
    job_count           INTEGER NOT NULL,
    avg_salary_usd      NUMERIC(12, 2),
    remote_count        INTEGER NOT NULL,
    refreshed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (posted_date, role_family)
);

CREATE TABLE IF NOT EXISTS gold.mart_ml_features (
    job_id              BIGINT PRIMARY KEY,
    role_family         TEXT NOT NULL,
    seniority_level     TEXT NOT NULL,
    work_mode           TEXT NOT NULL,
    region              TEXT NOT NULL,
    skill_count         INTEGER NOT NULL,
    skills_list         TEXT[] NOT NULL,
    salary_mid_usd      NUMERIC(12, 2) NOT NULL,
    refreshed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
