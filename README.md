# Automated Job Market & Skill Demand Analyzer

End-to-end Data Mining Final Project implementing a **Scheduled Micro-Batch, Asynchronous** data pipeline with **n8n + LLM/Python ETL**, a **PostgreSQL Medallion Data Warehouse (`bronze` → `silver` → `gold`)**, a **scikit-learn ML Salary Predictor**, and an interactive **Streamlit Dashboard**.

## Architecture at a Glance

1. **Data Source:** RemoteOK & Arbeitnow public job APIs (with offline snapshot fallback) — **Scheduled / Micro-batch (6h) / Asynchronous**.
2. **ETL Pipeline:** Self-hosted **n8n** workflow (`n8n/workflows/job_market_etl.json`) + pluggable **Gemini/OpenAI LLM extractor** with deterministic taxonomy fallback (`etl/`).
3. **Medallion Data Warehouse (PostgreSQL 16):**
   - `bronze.raw_job_postings` (immutable raw JSONB + SHA-256 hash)
   - `silver.jobs`, `silver.job_skills`, `silver.data_quality_issues` (cleaned, deduplicated, standardized)
   - `gold.fact_job_market`, `gold.mart_skill_demand`, `gold.mart_role_salary_summary`, `gold.mart_daily_trends`, `gold.mart_ml_features`
4. **Serving Layer (Gold-only):** Streamlit multi-tab dashboard (`dashboard/app.py`) + `scikit-learn` salary prediction model (`ml/train_salary_model.py`).

## Quick Start

```powershell
# 1. Start PostgreSQL (port 5433) & n8n (port 5678) in Docker
docker compose up -d

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. (Optional) Copy .env.example to .env and add GEMINI_API_KEY
#    (If using a local PostgreSQL on port 5432 instead of Docker, set POSTGRES_PORT=5432)
Copy-Item .env.example .env

# 4. Run the end-to-end Medallion ETL pipeline (Bronze -> Silver -> Gold)
python -m etl.run_pipeline

# 5. (Optional) Start the HTTP bridge so n8n can trigger Silver/Gold transforms
python -m etl.webhook_server

# 6. Train the ML Salary Predictor strictly from gold.mart_ml_features
python -m ml.train_salary_model

# 7. Launch the Streamlit Dashboard (Gold-only Serving Layer)
streamlit run dashboard/app.py
```

- **n8n UI:** http://localhost:5678 (import `n8n/workflows/job_market_etl.json`)
- **Streamlit Dashboard:** http://localhost:8501

## Documentation
- [Project Report (Submission Ready)](docs/project_report.md)
- [Architecture & Data Classification](docs/architecture.md)
- [Prompt Engineering & AI Automation](docs/prompt_engineering.md)
- [10-Minute Presentation Outline](docs/presentation_outline.md)
