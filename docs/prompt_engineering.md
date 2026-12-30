# Prompt Engineering & AI Automation Documentation

This document satisfies the project guideline requirement:
> *"If using AI automation, prompts/instructions are well-structured and documented."*

## 1. Role of the LLM in the ETL Pipeline

Raw job descriptions from APIs (RemoteOK, Arbeitnow) contain unstructured HTML, inconsistent job titles, mixed currencies (`$`, `€`, `£`, hourly vs. annual), and unstandardized skill aliases (`k8s`, `postgres`, `pyspark`).

Our hybrid **Track B** pipeline uses an LLM (Gemini `gemini-2.5-flash` via n8n HTTP node or `etl/llm_extractor.py`) to extract structured JSON attributes, backed by a **deterministic taxonomy fallback** (`etl/taxonomy.py`) if API credentials are absent or rate-limited.

## 2. Production System Prompt

Used identically in `etl/llm_extractor.py` and `n8n/workflows/job_market_etl.json`:

```text
You are a precise data-engineering ETL assistant.
Extract structured job-market fields from a raw job posting and return ONLY valid JSON matching this schema:
{
  "role_family": "Data Engineer | Data Scientist | Data Analyst | ML / AI Engineer | Backend Engineer | Full-Stack / Frontend | DevOps / Cloud | Software Engineer | Product / Business | Other",
  "seniority_level": "Intern | Junior | Mid | Senior | Lead / Principal | Unspecified",
  "work_mode": "Remote | Hybrid | Onsite | Unspecified",
  "salary_min_usd": number or null,
  "salary_max_usd": number or null,
  "skills": [{"name": "canonical skill name", "category": "Languages | Data Engineering | ML / AI | Databases | Cloud & DevOps | BI & Visualization | Web / Backend | Other"}]
}
Rules:
1. Convert annual salaries to USD if currency is clear; set null if not stated.
2. Normalize skill aliases (e.g., k8s -> Kubernetes, postgres -> PostgreSQL, pyspark -> Apache Spark).
3. Extract only concrete technical skills mentioned in the title, tags, or description.
4. Output pure JSON with no markdown fences or commentary.
```

## 3. Validation & Guardrails

1. **Structured Output Enforcement:** `responseMimeType: "application/json"` with `temperature: 0.1` minimizes hallucinations and formatting drift.
2. **Pydantic Schema Validation:** Every LLM response is validated through `ExtractedJobAttributes` (`etl/llm_extractor.py`).
3. **Post-Extraction Normalization:** Extracted skill names are passed through `normalize_skill_name()` to ensure canonical casing and categories, and salaries are checked against sanity bounds (`$15,000`–`$600,000` USD/year).
4. **Graceful Fallback & Lineage:** If the LLM call times out, fails validation, or no API key is configured, the pipeline falls back to `extract_skills_deterministic()` and logs `extraction_method = 'fallback'` (vs. `'gemini'` / `'openai'`) in `silver.jobs` and `gold.fact_job_market`.
