"""Pluggable LLM structured extractor with deterministic taxonomy fallback.

Supports:
- Gemini REST API (when GEMINI_API_KEY is configured)
- OpenAI REST API (when OPENAI_API_KEY is configured)
- Deterministic regex/taxonomy fallback (always available, zero-cost, offline-safe)
"""

from __future__ import annotations

import json
import logging
from typing import Iterable

import requests
from pydantic import BaseModel, Field

from etl.config import get_settings
from etl.taxonomy import (
    classify_role_family,
    classify_seniority,
    classify_work_mode,
    extract_skills_deterministic,
    normalize_skill_name,
    parse_salary_usd,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a precise data-engineering ETL assistant.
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
4. Output pure JSON with no markdown fences or commentary."""


class ExtractedSkill(BaseModel):
    name: str
    category: str = "Other"


class ExtractedJobAttributes(BaseModel):
    role_family: str = "Other"
    seniority_level: str = "Unspecified"
    work_mode: str = "Unspecified"
    salary_min_usd: float | None = None
    salary_max_usd: float | None = None
    skills: list[ExtractedSkill] = Field(default_factory=list)
    extraction_method: str = "fallback"


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _call_gemini(user_prompt: str, api_key: str, model: str, timeout: int) -> dict:
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(_strip_json_fences(text))


def _call_openai(user_prompt: str, api_key: str, model: str, timeout: int) -> dict:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return json.loads(_strip_json_fences(content))


def extract_job_attributes(
    title: str,
    description_clean: str,
    location: str = "",
    tags: Iterable[str] = (),
    raw_salary_min: float | int | None = None,
    raw_salary_max: float | int | None = None,
    remote_flag: bool | None = None,
    allow_llm: bool = True,
) -> ExtractedJobAttributes:
    """Extract structured job attributes using LLM (if configured) or deterministic fallback."""
    settings = get_settings()
    tags_list = [str(t) for t in tags if t]

    if allow_llm and (settings.gemini_api_key or settings.openai_api_key):
        user_prompt = (
            f"Title: {title}\n"
            f"Location: {location}\n"
            f"Tags: {', '.join(tags_list)}\n"
            f"Description:\n{description_clean[:2500]}"
        )
        try:
            if settings.gemini_api_key:
                raw_json = _call_gemini(
                    user_prompt,
                    settings.gemini_api_key,
                    settings.gemini_model,
                    settings.request_timeout_seconds,
                )
                method = "gemini"
            else:
                raw_json = _call_openai(
                    user_prompt,
                    settings.openai_api_key,
                    settings.openai_model,
                    settings.request_timeout_seconds,
                )
                method = "openai"

            parsed = ExtractedJobAttributes.model_validate({**raw_json, "extraction_method": method})
            # Normalize skill names & merge any explicit taxonomy matches
            normalized: dict[str, str] = {}
            for s in parsed.skills:
                canon, cat = normalize_skill_name(s.name, s.category)
                normalized[canon] = cat
            parsed.skills = [
                ExtractedSkill(name=k, category=v) for k, v in sorted(normalized.items())
            ]
            # Validate salary bounds
            s_min, s_max, _ = parse_salary_usd(
                parsed.salary_min_usd or raw_salary_min,
                parsed.salary_max_usd or raw_salary_max,
                description_clean,
            )
            parsed.salary_min_usd = s_min
            parsed.salary_max_usd = s_max
            return parsed
        except Exception as exc:
            logger.warning("LLM extraction failed (%s); falling back to taxonomy.", exc)

    # Deterministic fallback
    s_min, s_max, _ = parse_salary_usd(raw_salary_min, raw_salary_max, description_clean)
    skills_pairs = extract_skills_deterministic(f"{title} {description_clean}", tags_list)
    return ExtractedJobAttributes(
        role_family=classify_role_family(title, tags_list),
        seniority_level=classify_seniority(title, description_clean),
        work_mode=classify_work_mode(title, location, remote_flag),
        salary_min_usd=s_min,
        salary_max_usd=s_max,
        skills=[ExtractedSkill(name=name, category=cat) for name, cat in skills_pairs],
        extraction_method="fallback",
    )
