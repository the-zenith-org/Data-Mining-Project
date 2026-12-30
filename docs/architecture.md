# Architecture & Data Classification

## 1. Data Source & Classification (Step 1)

| Property | Classification | Justification |
| :--- | :--- | :--- |
| **Data Sources** | RemoteOK Public API (`remoteok.com/api`), Arbeitnow API (`arbeitnow.com/api/job-board-api`), plus offline JSON snapshot fallback | Publicly accessible JSON feeds containing tech/data job postings updated periodically throughout the day. |
| **Data Type** | **Scheduled (Batch) Data** | Job boards do not emit high-frequency streaming events; new postings appear gradually over hours/days. Polling continuously would waste quota and violate API etiquette. |
| **Batching Strategy** | **Micro-batch** (every 6 hours via n8n Schedule Trigger) | Captures fresh postings 4 times/day while keeping batch sizes small (~100–200 records/run) and easy to reprocess idempotently. |
| **Execution Mode** | **Asynchronous** | Ingestion (Bronze), transformation/LLM extraction (Silver), Data Mart refresh (Gold), ML training, and Dashboard serving are decoupled through PostgreSQL tables and `meta.pipeline_runs`. |

## 2. Four-Stage End-to-End Pipeline

```mermaid
flowchart LR
    S1["1. Data Source<br/>RemoteOK + Arbeitnow<br/>(Scheduled Micro-batch)"]
    S2["2. ETL Pipeline<br/>n8n Orchestration +<br/>LLM / Python Transforms"]
    S3B["3a. Bronze Layer<br/>bronze.raw_job_postings"]
    S3S["3b. Silver Layer<br/>silver.jobs + silver.job_skills"]
    S3G["3c. Gold Layer<br/>gold.fact_job_market +<br/>gold.mart_*"]
    S4["4. Serving Layer<br/>Streamlit Dashboard +<br/>ML Salary Predictor"]

    S1 --> S2 --> S3B --> S3S --> S3G --> S4
```

## 3. Medallion Data Warehouse Design (PostgreSQL)

1. **Bronze Layer (`bronze` schema):**
   - `bronze.raw_job_postings`: Append-only raw JSONB payloads with `batch_id`, `source_name`, `source_job_id`, `payload_hash` (SHA-256), and `ingested_at`.
   - Preserves complete raw lineage for auditing and replayability.

2. **Silver Layer (`silver` schema):**
   - `silver.jobs`: HTML-stripped descriptions, cross-source deduplication via `canonical_key = sha256(company|title)`, standardized annual USD salaries (converting EUR/GBP/hourly rates with sanity bounds), normalized `role_family`, `seniority_level`, `work_mode`, and `region`.
   - `silver.job_skills`: Normalized skill names mapped via canonical taxonomy (e.g., `k8s` → `Kubernetes`, `postgres` → `PostgreSQL`, `pyspark` → `Apache Spark`).
   - `silver.data_quality_issues`: Explicit audit log of missing required fields and dropped duplicates.

3. **Gold Layer (`gold` schema — Data Mart):**
   - `gold.fact_job_market`: Curated job-level fact table with skill arrays and counts.
   - `gold.mart_skill_demand`: Skill frequency, role share %, average and median salary per `(skill_name, role_family)`.
   - `gold.mart_role_salary_summary`: P25/Median/P75/Mean salary and remote share by `(role_family, seniority_level, work_mode)`.
   - `gold.mart_daily_trends`: Daily job posting counts and remote counts by `role_family`.
   - `gold.mart_ml_features`: Feature-engineered table strictly for training the `scikit-learn` salary predictor.

4. **Serving Layer (Gold-Only Contract):**
   - Both `dashboard/app.py` and `ml/train_salary_model.py` read exclusively from `gold.*` (plus `meta.pipeline_runs` for observability).
