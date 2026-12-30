# 10-Minute Presentation Outline

Aligned directly with Section 4 of the **Data Mining Final Project Guideline**.

| Time | Section | Slide / Demo Focus |
| :--- | :--- | :--- |
| **0:00 – 1:00** | **Introduction & Problem Statement** | Job descriptions are unstructured and scattered across boards. Objective: build an automated end-to-end pipeline that turns raw job postings into skill demand analytics and salary predictions. |
| **1:00 – 2:30** | **Data Source & Classification** | Sources: RemoteOK & Arbeitnow APIs (+ offline snapshot). Explicitly classified as **Scheduled (Batch)** — **Micro-batch (6h)** with **Asynchronous** execution. Explain why real-time streaming is unnecessary for job postings. |
| **2:30 – 4:30** | **Architecture & ETL Pipeline** | Show the 4-stage flow diagram. Walk through the **n8n workflow canvas** (`localhost:5678`), the documented **Gemini JSON prompt**, and our deterministic fallback guardrail. |
| **4:30 – 6:30** | **Data Warehouse (Medallion)** | Show live PostgreSQL row counts across `bronze.raw_job_postings` → `silver.jobs` + `silver.job_skills` → `gold.mart_*`. Highlight cross-source dedup (`canonical_key`), salary normalization, and `silver.data_quality_issues`. |
| **6:30 – 9:00** | **Dashboard & ML Prediction Demo** | Live walkthrough of the **Streamlit Dashboard** (pulling exclusively from `gold.*`): KPIs, Skill × Role heatmap, Salary distributions, Pipeline Health, and a live **ML Salary Prediction** from `gold.mart_ml_features`. |
| **9:00 – 10:00** | **Challenges, Conclusion & Q&A** | Key challenges: missing salary disclosures (~30–50% of listings), messy HTML & skill aliases, API rate limits. Takeaways & open Q&A. |
