"""Unit tests for ETL cleaning, taxonomy, salary parsing, dedup, and fallback extraction."""

from __future__ import annotations

from etl.bronze_to_silver import build_canonical_key
from etl.ingest_bronze import compute_payload_hash
from etl.llm_extractor import extract_job_attributes
from etl.taxonomy import (
    classify_region,
    classify_role_family,
    classify_seniority,
    classify_work_mode,
    extract_skills_deterministic,
    normalize_skill_name,
    parse_salary_usd,
    strip_html,
)


def test_strip_html_removes_tags_and_entities():
    raw = "<p>Senior&nbsp;<b>Data Engineer</b> &amp; PySpark</p>"
    assert strip_html(raw) == "Senior Data Engineer & PySpark"


def test_salary_parsing_annual_currency_and_hourly():
    # Direct numeric range
    assert parse_salary_usd(120000, 150000) == (120000.0, 150000.0, 135000.0)
    # EUR text conversion
    s_min, s_max, s_mid = parse_salary_usd(text="Compensation: €60,000 - €80,000 per year")
    assert s_min == 64800.0 and s_max == 86400.0 and s_mid == 75600.0
    # Hourly conversion
    h_min, h_max, h_mid = parse_salary_usd(text="Rate: $75 - $95 /hr")
    assert h_min == 156000.0 and h_max == 197600.0 and h_mid == 176800.0
    # Out-of-bounds sanity check
    assert parse_salary_usd(500, 1000) == (None, None, None)


def test_skill_normalization_and_extraction():
    assert normalize_skill_name("k8s") == ("Kubernetes", "Cloud & DevOps")
    assert normalize_skill_name("postgres") == ("PostgreSQL", "Databases")
    assert normalize_skill_name("pyspark") == ("Apache Spark", "Data Engineering")

    skills = dict(
        extract_skills_deterministic(
            "Build ETL pipelines with Python, PySpark, Postgres, and k8s on AWS.",
            extra_tags=["airflow", "dbt"],
        )
    )
    assert "Python" in skills
    assert "Apache Spark" in skills
    assert "PostgreSQL" in skills
    assert "Kubernetes" in skills
    assert "Apache Airflow" in skills
    assert "dbt" in skills
    assert "AWS" in skills


def test_role_seniority_work_mode_and_region():
    assert classify_role_family("Senior Data Engineer") == "Data Engineer"
    assert classify_role_family("ML Engineer (LLM)") == "ML / AI Engineer"
    assert classify_seniority("Lead Data Platform Engineer") == "Lead / Principal"
    assert classify_seniority("Junior Data Analyst") == "Junior"
    assert classify_work_mode("Backend Engineer", "Berlin, Germany (Hybrid)", False) == "Hybrid"
    assert classify_work_mode("Data Scientist", "Worldwide", True) == "Remote"
    assert classify_region("Berlin, Germany") == "Europe"
    assert classify_region("Remote, USA") == "North America"


def test_canonical_key_and_payload_hash_deterministic():
    k1 = build_canonical_key("CloudScale Analytics", "Senior Data Engineer!")
    k2 = build_canonical_key("  cloudscale analytics ", "senior data engineer")
    assert k1 == k2

    h1 = compute_payload_hash({"b": 2, "a": 1})
    h2 = compute_payload_hash({"a": 1, "b": 2})
    assert h1 == h2


def test_fallback_extractor_returns_valid_schema():
    res = extract_job_attributes(
        title="Senior Data Engineer",
        description_clean="Python, SQL, Snowflake, dbt, AWS. Salary: $140k - $170k.",
        location="Remote, USA",
        tags=["python", "dbt"],
        remote_flag=True,
        allow_llm=False,
    )
    assert res.extraction_method == "fallback"
    assert res.role_family == "Data Engineer"
    assert res.seniority_level == "Senior"
    assert res.work_mode == "Remote"
    assert res.salary_min_usd == 140000.0
    assert res.salary_max_usd == 170000.0
    skill_names = {s.name for s in res.skills}
    assert {"Python", "SQL", "Snowflake", "dbt", "AWS"}.issubset(skill_names)


def test_normalize_tags_handles_list_string_and_none():
    from etl.bronze_to_silver import _normalize_tags

    assert _normalize_tags(["python", " sql "]) == ["python", "sql"]
    assert _normalize_tags("python, sql, dbt") == ["python", "sql", "dbt"]
    assert _normalize_tags(None) == []


def test_offline_snapshot_and_ml_feature_pipeline():
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    from etl.bronze_to_silver import _extract_source_fields
    from etl.sources import load_offline_snapshot
    from ml.train_salary_model import CATEGORICAL_COLS, build_feature_frame

    records = load_offline_snapshot()
    assert len(records) >= 10

    rows = []
    for idx, rec in enumerate(records, start=1):
        f = _extract_source_fields(rec.source_name, rec.payload)
        ext = extract_job_attributes(
            title=f["title"],
            description_clean=f["description"],
            location=f["location"],
            tags=f["tags"],
            raw_salary_min=f["salary_min"],
            raw_salary_max=f["salary_max"],
            remote_flag=f["remote_flag"],
            allow_llm=False,
        )
        assert ext.salary_min_usd is not None and ext.salary_max_usd is not None
        rows.append(
            {
                "job_id": idx,
                "role_family": ext.role_family,
                "seniority_level": ext.seniority_level,
                "work_mode": ext.work_mode,
                "region": classify_region(f["location"]),
                "skill_count": len(ext.skills),
                "skills_list": [s.name for s in ext.skills],
                "salary_mid_usd": (ext.salary_min_usd + ext.salary_max_usd) / 2.0,
            }
        )

    df = pd.DataFrame(rows)
    top_skills = ["Python", "SQL", "AWS", "Docker", "Kubernetes"]
    X = build_feature_frame(df, top_skills)
    y = df["salary_mid_usd"].values

    num_cols = ["skill_count"] + [f"skill__{s}" for s in top_skills]
    pipe = Pipeline(
        [
            (
                "prep",
                ColumnTransformer(
                    [
                        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_COLS),
                        ("num", StandardScaler(), num_cols),
                    ]
                ),
            ),
            ("model", Ridge(alpha=5.0)),
        ]
    )
    pipe.fit(X, y)
    preds = pipe.predict(X)
    assert len(preds) == len(df)
    assert all(15_000.0 <= p <= 600_000.0 for p in preds)


def test_n8n_workflow_json_is_valid_and_connected():
    import json
    from etl.config import PROJECT_ROOT

    wf_path = PROJECT_ROOT / "n8n" / "workflows" / "job_market_etl.json"
    wf = json.loads(wf_path.read_text(encoding="utf-8"))
    node_names = {n["name"] for n in wf["nodes"]}
    assert "Schedule Trigger (Every 6h Micro-Batch)" in node_names
    assert "Load Bronze Layer (PostgreSQL)" in node_names
    assert "LLM Extraction (Gemini Structured JSON)" in node_names
    assert "Trigger Silver & Gold Medallion Refresh" in node_names
    for src, targets in wf["connections"].items():
        assert src in node_names
        for branch in targets.get("main", []):
            for edge in branch:
                assert edge["node"] in node_names
