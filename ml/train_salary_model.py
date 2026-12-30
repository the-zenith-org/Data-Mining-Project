"""Train a lightweight ML salary predictor strictly from gold.mart_ml_features.

Usage:
    python -m ml.train_salary_model
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from etl.config import PROJECT_ROOT
from etl.db import get_connection

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("ml.train_salary_model")

ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"
MODEL_PATH = ARTIFACTS_DIR / "salary_model.joblib"
METRICS_PATH = ARTIFACTS_DIR / "metrics.json"
CATEGORICAL_COLS = ["role_family", "seniority_level", "work_mode", "region"]
TOP_N_SKILLS = 25


def load_gold_ml_features() -> pd.DataFrame:
    """Read training data exclusively from gold.mart_ml_features."""
    query = """
        SELECT
            job_id,
            role_family,
            seniority_level,
            work_mode,
            region,
            skill_count,
            skills_list,
            salary_mid_usd::FLOAT AS salary_mid_usd
        FROM gold.mart_ml_features
        WHERE salary_mid_usd IS NOT NULL
        ORDER BY job_id ASC
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            rows = cur.fetchall()
    return pd.DataFrame(rows)


def build_feature_frame(df: pd.DataFrame, top_skills: list[str]) -> pd.DataFrame:
    """Expand categorical columns, skill_count, and multi-hot binary skill columns."""
    out = df[CATEGORICAL_COLS + ["skill_count"]].copy()
    skills_sets = [set(s or []) for s in df["skills_list"]]
    for skill in top_skills:
        col_name = f"skill__{skill}"
        out[col_name] = [1 if skill in sset else 0 for sset in skills_sets]
    return out


def train_and_save() -> dict:
    df = load_gold_ml_features()
    if len(df) < 5:
        raise RuntimeError(
            f"Not enough rows with salary in gold.mart_ml_features ({len(df)} found; need >= 5). "
            "Run `python -m etl.run_pipeline` first."
        )

    skill_counts: Counter[str] = Counter()
    for skills in df["skills_list"]:
        if skills:
            skill_counts.update(skills)
    top_skills = [s for s, _ in skill_counts.most_common(TOP_N_SKILLS)]

    X = build_feature_frame(df, top_skills)
    y = df["salary_mid_usd"].astype(float).values
    numeric_cols = ["skill_count"] + [f"skill__{s}" for s in top_skills]

    test_size = 0.25 if len(df) >= 12 else 0.2
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=42
    )

    preprocessor = ColumnTransformer(
        transformers=[
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_COLS),
            ("num", StandardScaler(), numeric_cols),
        ]
    )

    candidates = {
        "Ridge": Pipeline([("prep", preprocessor), ("model", Ridge(alpha=5.0))]),
        "RandomForest": Pipeline(
            [
                ("prep", preprocessor),
                (
                    "model",
                    RandomForestRegressor(
                        n_estimators=150,
                        max_depth=8,
                        min_samples_leaf=2,
                        random_state=42,
                    ),
                ),
            ]
        ),
    }

    results = {}
    best_name = None
    best_mae = float("inf")
    best_pipeline = None

    for name, pipe in candidates.items():
        pipe.fit(X_train, y_train)
        preds = pipe.predict(X_test)
        mae = float(mean_absolute_error(y_test, preds))
        rmse = float(np.sqrt(mean_squared_error(y_test, preds)))
        r2 = float(r2_score(y_test, preds)) if len(y_test) >= 2 else 0.0
        results[name] = {"mae": round(mae, 2), "rmse": round(rmse, 2), "r2": round(r2, 4)}
        logger.info("Model %s -> MAE=$%.0f | RMSE=$%.0f | R2=%.3f", name, mae, rmse, r2)
        if mae < best_mae:
            best_mae = mae
            best_name = name
            best_pipeline = pipe

    assert best_pipeline is not None and best_name is not None
    # Refit best model on full Gold feature set for serving predictions
    best_pipeline.fit(X, y)

    # Extract top feature importances / weights
    feature_names = best_pipeline.named_steps["prep"].get_feature_names_out()
    estimator = best_pipeline.named_steps["model"]
    if hasattr(estimator, "feature_importances_"):
        weights = estimator.feature_importances_
    else:
        weights = np.abs(estimator.coef_)
    top_idx = np.argsort(weights)[::-1][:10]
    top_features = [
        {"feature": str(feature_names[i]).replace("cat__", "").replace("num__", ""), "importance": round(float(weights[i]), 4)}
        for i in top_idx
    ]

    categorical_options = {
        col: sorted(df[col].dropna().unique().tolist()) for col in CATEGORICAL_COLS
    }

    metrics = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "source_table": "gold.mart_ml_features",
        "selected_model": best_name,
        "n_total": int(len(df)),
        "n_train": int(len(X_train)),
        "n_test": int(len(X_test)),
        "mae_usd": results[best_name]["mae"],
        "rmse_usd": results[best_name]["rmse"],
        "r2_score": results[best_name]["r2"],
        "all_candidates": results,
        "top_features": top_features,
    }

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    bundle = {
        "pipeline": best_pipeline,
        "top_skills": top_skills,
        "categorical_options": categorical_options,
        "metrics": metrics,
    }
    joblib.dump(bundle, MODEL_PATH)
    METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    logger.info("Saved ML model (%s) to %s", best_name, MODEL_PATH)
    return metrics


if __name__ == "__main__":
    train_and_save()
