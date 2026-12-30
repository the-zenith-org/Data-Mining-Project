# Final Project Report: Automated Job Market & Skill Demand Analyzer

**Course:** Data Mining — Final Assignment & Group Project  
**Architecture:** Scheduled Micro-Batch, Asynchronous ETL → Medallion Data Warehouse (PostgreSQL) → Streamlit Dashboard + ML Salary Predictor

---

## 1. Introduction & Problem Statement

Online job boards publish thousands of technical job postings daily, but the data is fragmented across multiple platforms, wrapped in noisy HTML, and written with inconsistent skill names (e.g., `k8s` vs. `Kubernetes`, `postgres` vs. `PostgreSQL`), mixed currencies (`$`, `€`, `£`), and mixed pay intervals (hourly vs. annual).

**Objective:** Design and implement an end-to-end automated data pipeline that ingests job postings on a schedule, cleans and enriches them using AI/structured extraction into a three-layer **Medallion Data Warehouse (Bronze → Silver → Gold)**, and serves actionable skill-demand analytics and ML-based salary estimates exclusively from the **Gold Data Mart**.

---

## 2. Data Source & Classification

### 2.1 Data Sources
- **RemoteOK Public API** (`https://remoteok.com/api`) — global remote tech job postings with tags and disclosed salary bands.
- **Arbeitnow Public API** (`https://www.arbeitnow.com/api/job-board-api`) — European and remote engineering/data postings.
- **Offline JSON Snapshot Fallback** (`etl/sample_data/jobs_snapshot.json`) — ensures reliable, reproducible execution if external APIs are rate-limited or offline during live demos.

### 2.2 Explicit Classification
- **Data Type:** **Scheduled (Batch) Data** — job postings are published periodically over hours/days rather than as high-frequency real-time telemetry.
- **Batching Strategy:** **Micro-batch** — scheduled every **6 hours** (4 runs/day, ~100–200 postings per source) via n8n's Schedule Trigger.
- **Execution Mode:** **Asynchronous** — ingestion into Bronze, LLM/Python enrichment into Silver, Data Mart aggregation into Gold, ML training, and Dashboard queries are decoupled via PostgreSQL tables and `meta.pipeline_runs`.

---

## 3. ETL Pipeline & AI Automation (Track B Hybrid)

Our pipeline combines **n8n** (self-hosted low-code orchestration in Docker) with **pluggable LLM extraction** (Gemini `gemini-2.5-flash` / OpenAI `gpt-4o-mini`) and **Python Medallion transforms**:

1. **Orchestration (`n8n/workflows/job_market_etl.json`):**
   - `Schedule Trigger (Every 6h Micro-Batch)` + `Manual Trigger (Class Demo)`
   - Parallel `HTTP Request` nodes fetching RemoteOK and Arbeitnow APIs
   - `Code` node computing a deterministic SHA-256 `payload_hash` and batch metadata
   - `PostgreSQL` node performing idempotent inserts into `bronze.raw_job_postings`
   - `HTTP Request` LLM node calling Gemini with strict JSON output (`responseMimeType: application/json`, `temperature: 0.1`)
   - `HTTP Request` node triggering `POST /transform` on `etl/webhook_server.py` to execute Silver cleaning and Gold Data Mart refresh.
2. **Prompt Engineering & Guardrails (`docs/prompt_engineering.md`):**
   - All LLM responses are validated via Pydantic (`ExtractedJobAttributes`), post-normalized against canonical skill aliases (`etl/taxonomy.py`), and checked against annual USD salary sanity bounds (`$15,000`–`$600,000`).
   - If no API key is set or an API call fails/times out, the pipeline automatically falls back to deterministic regex/taxonomy extraction and logs `extraction_method = 'fallback'` for full auditability.

---

## 4. Medallion Data Warehouse Design (PostgreSQL 16)

All tables are defined in `db/init/001_init_schemas.sql` across four schemas:

| Layer | Tables | Purpose & Transformations |
| :--- | :--- | :--- |
| **Meta** | `meta.pipeline_runs` | Audit log of every batch (`batch_id`, `trigger_source`, row counts, dedup drops, LLM vs. fallback counts, status). |
| **Bronze (Raw)** | `bronze.raw_job_postings` | Immutable raw `JSONB` payloads with `source_name`, `source_job_id`, `payload_hash`, and `UNIQUE (source_name, source_job_id, payload_hash)` for idempotency. |
| **Silver (Cleaned)** | `silver.jobs`, `silver.job_skills`, `silver.data_quality_issues` | HTML stripped, cross-source deduplication via `canonical_key = sha256(company\|title)`, currency/hourly-to-annual USD salary normalization, canonical skill mapping, and explicit DQ logging of dropped duplicates/invalid records. |
| **Gold (Data Mart)** | `gold.fact_job_market`, `gold.mart_skill_demand`, `gold.mart_role_salary_summary`, `gold.mart_daily_trends`, `gold.mart_ml_features` | Business-ready aggregated Data Marts supporting BI dashboards and ML modeling with zero direct reads from Bronze or Silver. |

---

## 5. Serving Layer: Dashboard & ML Salary Prediction

Both serving outputs draw **exclusively from the `gold` schema**:

1. **Interactive Streamlit Dashboard (`dashboard/app.py`):**
   - **Executive Overview:** Total jobs analyzed, hiring companies, median annual salary, remote share, #1 in-demand skill, top skills bar chart, and role distribution.
   - **Skill Demand Explorer:** Role Family × Skill heatmap, skill category donut chart, and skill compensation table (`gold.mart_skill_demand`).
   - **Salary & Role Analytics:** Salary boxplots by role family and median salary by seniority (`gold.mart_role_salary_summary`).
   - **Trends & Pipeline Health:** Daily posting volume (`gold.mart_daily_trends`), cumulative Medallion funnel (`Bronze → Silver → Gold`), and LLM vs. fallback extraction breakdown.
   - **ML Salary Estimator:** Interactive form allowing users to select role family, seniority, work mode, region, and skills to obtain an estimated annual USD salary range (`± MAE`) and inspect top predictive features.
2. **ML Salary Predictor (`ml/train_salary_model.py`):**
   - Reads strictly from `gold.mart_ml_features`.
   - Builds a `scikit-learn` pipeline (`OneHotEncoder` for categoricals + `StandardScaler` for skill count & top-25 multi-hot skills).
   - Evaluates **Ridge Regression** vs. **Random Forest Regressor** on holdout MAE/RMSE/R², selects the best performer, and saves artifacts to `ml/artifacts/salary_model.joblib` and `ml/artifacts/metrics.json`.

---

## 6. Verification & Testing

- **Automated Unit Tests (`pytest tests/ -v`):** Verify HTML stripping, multi-currency & hourly salary parsing, skill alias normalization, role/seniority/work-mode/region classification, deterministic deduplication keys, fallback extraction schema, ML feature matrix construction, and n8n workflow JSON integrity.
- **Idempotency Guarantee:** Re-running the pipeline on identical API payloads inserts `0` duplicate Bronze rows (`ON CONFLICT DO NOTHING`) and `0` duplicate Silver rows (excluding both `silver.jobs` and `silver.data_quality_issues` bronze IDs).

---

## 7. Challenges & Future Improvements

- **Missing Salary Disclosures:** Many job boards omit salary ranges; we explicitly track `has_salary` and isolate ML training to verified salary records in `gold.mart_ml_features`.
- **Skill Taxonomy Drift:** New tools emerge rapidly; combining an LLM extractor with a versioned canonical alias map balances recall with analytical consistency.
- **Future Work:** Add scheduled historical snapshots to track month-over-month skill velocity and integrate vector embeddings for semantic job-description clustering.

---

## 8. Pre-Submission Checklist Verification

- [x] Data source clearly identified and classified as **Scheduled (Micro-batch, Asynchronous)**
- [x] Pipeline strategy matches data type (6-hour n8n Schedule Trigger + async PostgreSQL Medallion stages)
- [x] ETL tools chosen and implemented (**n8n + Gemini/OpenAI LLM + Python Medallion transforms**)
- [x] AI automation prompts/instructions are well-structured and documented (`docs/prompt_engineering.md`)
- [x] Data Warehouse clearly shows all three layers: **Bronze**, **Silver**, and **Gold (Data Mart)**
- [x] Visualization Dashboard and ML Prediction pull **exclusively from the Gold layer**
- [x] Presentation outline prepared to fit within the **10-minute** limit (`docs/presentation_outline.md`)
- [x] Comprehensive project report completed and proofread (`docs/project_report.md`)
