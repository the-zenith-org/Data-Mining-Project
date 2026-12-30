"""Streamlit Serving Layer — Reads exclusively from the Gold Data Mart & ML artifacts.

Usage:
    streamlit run dashboard/app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import pandas as pd
import plotly.express as px
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from etl.db import get_connection  # noqa: E402
from ml.train_salary_model import (  # noqa: E402
    CATEGORICAL_COLS,
    METRICS_PATH,
    MODEL_PATH,
    build_feature_frame,
)

st.set_page_config(
    page_title="Job Market & Skill Demand Analyzer",
    page_icon="📊",
    layout="wide",
)


@st.cache_data(ttl=60)
def query_df(sql: str) -> pd.DataFrame:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            rows = cur.fetchall()
    return pd.DataFrame(rows)


@st.cache_resource
def load_ml_bundle():
    if not MODEL_PATH.exists():
        return None
    return joblib.load(MODEL_PATH)


def main() -> None:
    st.title("📊 Automated Job Market & Skill Demand Analyzer")
    st.caption(
        "Medallion Data Warehouse Serving Layer • Exclusively powered by PostgreSQL `gold.*` Data Marts & scikit-learn"
    )

    try:
        fact_df = query_df("SELECT * FROM gold.fact_job_market ORDER BY posted_date DESC;")
        skill_df = query_df("SELECT * FROM gold.mart_skill_demand ORDER BY job_count DESC;")
        role_df = query_df("SELECT * FROM gold.mart_role_salary_summary ORDER BY job_count DESC;")
        trend_df = query_df("SELECT * FROM gold.mart_daily_trends ORDER BY posted_date ASC;")
        runs_df = query_df("SELECT * FROM meta.pipeline_runs ORDER BY started_at DESC LIMIT 20;")
    except Exception as exc:
        st.error(
            f"Could not connect to PostgreSQL Gold Data Mart: `{exc}`\n\n"
            "Make sure Docker PostgreSQL is running (`docker compose up -d postgres`) "
            "and you have executed `python -m etl.run_pipeline`."
        )
        return

    if fact_df.empty:
        st.warning("No records found in `gold.fact_job_market`. Run `python -m etl.run_pipeline` first.")
        return

    # Sidebar global filters
    st.sidebar.header("🔎 Global Filters (Gold Layer)")
    all_roles = sorted(fact_df["role_family"].dropna().unique().tolist())
    selected_roles = st.sidebar.multiselect("Role Family", all_roles, default=all_roles)

    all_modes = sorted(fact_df["work_mode"].dropna().unique().tolist())
    selected_modes = st.sidebar.multiselect("Work Mode", all_modes, default=all_modes)

    if st.sidebar.button("🔄 Refresh Gold Data"):
        st.cache_data.clear()
        st.rerun()

    filtered_fact = fact_df[
        fact_df["role_family"].isin(selected_roles) & fact_df["work_mode"].isin(selected_modes)
    ]
    filtered_skills = skill_df[skill_df["role_family"].isin(selected_roles)]

    if filtered_fact.empty:
        st.info("No Gold records match the selected sidebar filters. Select at least one Role Family and Work Mode.")
        return

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "📌 Executive Overview",
            "🛠️ Skill Demand Explorer",
            "💰 Salary & Role Analytics",
            "📈 Trends & Pipeline Health",
            "🤖 ML Salary Estimator",
        ]
    )

    # ------------------------------------------------------------------
    # TAB 1: Executive Overview
    # ------------------------------------------------------------------
    with tab1:
        total_jobs = len(filtered_fact)
        companies = filtered_fact["company"].nunique()
        salary_series = pd.to_numeric(filtered_fact["salary_mid_usd"], errors="coerce").dropna()
        median_sal = f"${salary_series.median():,.0f}" if not salary_series.empty else "N/A"
        remote_pct = (
            (filtered_fact["work_mode"] == "Remote").mean() * 100.0 if total_jobs > 0 else 0.0
        )
        top_skill = (
            filtered_skills.groupby("skill_name")["job_count"].sum().idxmax()
            if not filtered_skills.empty
            else "N/A"
        )

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Jobs Analyzed", f"{total_jobs:,}")
        c2.metric("Hiring Companies", f"{companies:,}")
        c3.metric("Median Annual Salary", median_sal)
        c4.metric("Remote Share", f"{remote_pct:.1f}%")
        c5.metric("#1 In-Demand Skill", top_skill)

        st.divider()
        col_left, col_right = st.columns(2)

        with col_left:
            st.subheader("Top 12 In-Demand Skills")
            if not filtered_skills.empty:
                agg_sk = (
                    filtered_skills.groupby(["skill_name", "skill_category"], as_index=False)["job_count"]
                    .sum()
                    .sort_values("job_count", ascending=False)
                    .head(12)
                )
                fig = px.bar(
                    agg_sk.sort_values("job_count", ascending=True),
                    x="job_count",
                    y="skill_name",
                    color="skill_category",
                    orientation="h",
                    labels={"job_count": "Job Postings", "skill_name": "Skill", "skill_category": "Category"},
                )
                fig.update_layout(height=420, margin=dict(l=10, r=10, t=20, b=10))
                st.plotly_chart(fig, use_container_width=True)

        with col_right:
            st.subheader("Job Volume by Role Family")
            role_counts = (
                filtered_fact.groupby("role_family", as_index=False)["job_id"]
                .count()
                .rename(columns={"job_id": "job_count"})
                .sort_values("job_count", ascending=False)
            )
            fig_r = px.bar(
                role_counts,
                x="role_family",
                y="job_count",
                color="role_family",
                labels={"role_family": "Role Family", "job_count": "Jobs"},
            )
            fig_r.update_layout(showlegend=False, height=420, margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig_r, use_container_width=True)

        st.subheader("Latest Curated Job Postings (`gold.fact_job_market`)")
        display_cols = [
            "posted_date",
            "title",
            "company",
            "role_family",
            "seniority_level",
            "work_mode",
            "region",
            "salary_mid_usd",
            "skill_count",
            "extraction_method",
        ]
        st.dataframe(filtered_fact[display_cols].head(50), use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 2: Skill Demand Explorer
    # ------------------------------------------------------------------
    with tab2:
        st.subheader("Skill Demand & Compensation Breakdown (`gold.mart_skill_demand`)")
        if filtered_skills.empty:
            st.info("No skill demand rows match current filters.")
        else:
            cats = sorted(filtered_skills["skill_category"].dropna().unique().tolist())
            sel_cats = st.multiselect("Filter Skill Category", cats, default=cats)
            sk_view = filtered_skills[filtered_skills["skill_category"].isin(sel_cats)]

            c1, c2 = st.columns([3, 2])
            with c1:
                pivot = (
                    sk_view.pivot_table(
                        index="skill_name",
                        columns="role_family",
                        values="job_count",
                        aggfunc="sum",
                        fill_value=0,
                    )
                )
                top_15 = pivot.sum(axis=1).sort_values(ascending=False).head(15).index
                fig_hm = px.imshow(
                    pivot.loc[top_15],
                    text_auto=True,
                    aspect="auto",
                    color_continuous_scale="Blues",
                    title="Top 15 Skills × Role Family Heatmap",
                )
                st.plotly_chart(fig_hm, use_container_width=True)

            with c2:
                cat_agg = (
                    sk_view.groupby("skill_category", as_index=False)["job_count"]
                    .sum()
                    .sort_values("job_count", ascending=False)
                )
                fig_pie = px.pie(
                    cat_agg,
                    names="skill_category",
                    values="job_count",
                    hole=0.45,
                    title="Skill Mentions by Category",
                )
                st.plotly_chart(fig_pie, use_container_width=True)

            st.subheader("Skill Demand & Median Salary Table")
            st.dataframe(sk_view.head(50), use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 3: Salary & Role Analytics
    # ------------------------------------------------------------------
    with tab3:
        st.subheader("Compensation & Work Mode Analytics (`gold.mart_role_salary_summary`)")
        sal_fact = filtered_fact[filtered_fact["has_salary"]].copy()
        sal_fact["salary_mid_usd"] = pd.to_numeric(sal_fact["salary_mid_usd"], errors="coerce")

        if sal_fact.empty:
            st.info("No disclosed salaries in the currently filtered slice.")
        else:
            c1, c2 = st.columns(2)
            with c1:
                fig_box = px.box(
                    sal_fact,
                    x="role_family",
                    y="salary_mid_usd",
                    color="role_family",
                    points="all",
                    title="Annual Salary Distribution (USD) by Role Family",
                    labels={"role_family": "Role Family", "salary_mid_usd": "Midpoint Salary (USD)"},
                )
                fig_box.update_layout(showlegend=False)
                st.plotly_chart(fig_box, use_container_width=True)

            with c2:
                sen_agg = (
                    sal_fact.groupby("seniority_level", as_index=False)["salary_mid_usd"]
                    .median()
                    .sort_values("salary_mid_usd", ascending=False)
                )
                fig_sen = px.bar(
                    sen_agg,
                    x="seniority_level",
                    y="salary_mid_usd",
                    color="seniority_level",
                    title="Median Annual Salary (USD) by Seniority",
                    labels={"seniority_level": "Seniority", "salary_mid_usd": "Median Salary (USD)"},
                )
                fig_sen.update_layout(showlegend=False)
                st.plotly_chart(fig_sen, use_container_width=True)

        st.subheader("Aggregated Role & Salary Summary Mart")
        st.dataframe(role_df, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 4: Trends & Pipeline Health
    # ------------------------------------------------------------------
    with tab4:
        st.subheader("Daily Posting Volume (`gold.mart_daily_trends`)")
        if not trend_df.empty:
            t_filtered = trend_df[trend_df["role_family"].isin(selected_roles)]
            fig_t = px.area(
                t_filtered,
                x="posted_date",
                y="job_count",
                color="role_family",
                title="Job Postings Over Time by Role Family",
                labels={"posted_date": "Date", "job_count": "Postings"},
            )
            st.plotly_chart(fig_t, use_container_width=True)

        st.subheader("Medallion Pipeline Execution History (`meta.pipeline_runs`)")
        if not runs_df.empty:
            latest = runs_df.iloc[0]
            funnel_df = pd.DataFrame(
                {
                    "Layer": [
                        "Bronze (Raw Ingested)",
                        "Silver (Cleaned & Deduped)",
                        "Gold (Curated Fact Rows)",
                    ],
                    "Rows": [
                        int(runs_df["bronze_inserted"].sum()),
                        int(runs_df["silver_upserted"].sum()),
                        int(latest["gold_fact_rows"]),
                    ],
                }
            )
            fig_funnel = px.funnel(
                funnel_df,
                x="Rows",
                y="Layer",
                title="Cumulative Medallion Data Flow (Bronze → Silver → Gold)",
            )
            st.plotly_chart(fig_funnel, use_container_width=True)
            st.dataframe(runs_df, use_container_width=True, hide_index=True)

        st.subheader("Extraction Method Distribution (LLM vs. Deterministic Fallback)")
        method_df = (
            fact_df.groupby("extraction_method", as_index=False)["job_id"]
            .count()
            .rename(columns={"job_id": "jobs"})
        )
        st.bar_chart(method_df.set_index("extraction_method"))

    # ------------------------------------------------------------------
    # TAB 5: ML Salary Estimator
    # ------------------------------------------------------------------
    with tab5:
        st.subheader("🤖 ML Salary Predictor (Trained Exclusively on `gold.mart_ml_features`)")
        bundle = load_ml_bundle()
        if bundle is None:
            st.warning(
                "ML model artifact not found yet. Run `python -m ml.train_salary_model` "
                "to train and save the model from `gold.mart_ml_features`."
            )
        else:
            metrics = bundle["metrics"]
            opts = bundle["categorical_options"]
            top_skills = bundle["top_skills"]

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Selected Model", metrics["selected_model"])
            m2.metric("Training Samples (Gold)", f"{metrics['n_total']:,}")
            m3.metric("Test MAE", f"${metrics['mae_usd']:,.0f}")
            m4.metric("Test R²", f"{metrics['r2_score']:.3f}")

            if metrics["n_total"] < 30:
                st.info(
                    f"Note: Model trained on {metrics['n_total']} salary-disclosed Gold records. "
                    "Predictions improve automatically as more scheduled micro-batches accumulate."
                )

            with st.form("salary_predict_form"):
                fc1, fc2 = st.columns(2)
                role_in = fc1.selectbox("Role Family", opts["role_family"])
                sen_in = fc1.selectbox("Seniority Level", opts["seniority_level"])
                mode_in = fc2.selectbox("Work Mode", opts["work_mode"])
                reg_in = fc2.selectbox("Region", opts["region"])
                skills_in = st.multiselect(
                    "Select Technical Skills",
                    options=top_skills,
                    default=top_skills[:3] if len(top_skills) >= 3 else top_skills,
                )
                submitted = st.form_submit_button("Predict Annual Salary (USD)")

            if submitted:
                row_df = pd.DataFrame(
                    [
                        {
                            "role_family": role_in,
                            "seniority_level": sen_in,
                            "work_mode": mode_in,
                            "region": reg_in,
                            "skill_count": len(skills_in),
                            "skills_list": skills_in,
                        }
                    ]
                )
                X_in = build_feature_frame(row_df, top_skills)
                pred = float(bundle["pipeline"].predict(X_in)[0])
                mae = float(metrics["mae_usd"])
                low = max(15_000.0, pred - mae)
                high = pred + mae
                st.success(
                    f"**Estimated Annual Salary:** `${pred:,.0f} USD`  "
                    f"(Expected Range: `${low:,.0f}` – `${high:,.0f}`)"
                )

            st.subheader("Top Predictive Features")
            feat_df = pd.DataFrame(metrics["top_features"])
            if not feat_df.empty:
                fig_f = px.bar(
                    feat_df.sort_values("importance", ascending=True),
                    x="importance",
                    y="feature",
                    orientation="h",
                    title="Top Feature Weights / Importances",
                )
                st.plotly_chart(fig_f, use_container_width=True)


if __name__ == "__main__":
    main()
