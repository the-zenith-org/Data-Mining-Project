"""Canonical skill taxonomy, role family rules, seniority, work mode, and salary parsing."""

from __future__ import annotations

import html
import re
from typing import Iterable

# Canonical Skill -> (Category, list of regex patterns / aliases)
SKILL_TAXONOMY: dict[str, tuple[str, list[str]]] = {
    # Languages
    "Python": ("Languages", [r"\bpython\b", r"\bpython3\b"]),
    "SQL": ("Languages", [r"\bsql\b", r"\btsql\b", r"\bpl/sql\b"]),
    "JavaScript": ("Languages", [r"\bjavascript\b", r"\bjs\b"]),
    "TypeScript": ("Languages", [r"\btypescript\b", r"\bts\b"]),
    "Java": ("Languages", [r"\bjava\b"]),
    "Go": ("Languages", [r"\bgolang\b", r"\bgo\s+developer\b", r"\bgo\b(?=\s*[,/\)\-])"]),
    "Rust": ("Languages", [r"\brust\b"]),
    "C++": ("Languages", [r"c\+\+"]),
    "C#": ("Languages", [r"c#", r"\.net\b"]),
    "Scala": ("Languages", [r"\bscala\b"]),
    "R": ("Languages", [r"\br\s+programming\b", r"\brstudio\b"]),
    "Bash": ("Languages", [r"\bbash\b", r"\bshell\s+scripting\b"]),
    # Data Engineering
    "Apache Spark": ("Data Engineering", [r"\bpyspark\b", r"\bapache\s+spark\b", r"\bspark\b"]),
    "Apache Kafka": ("Data Engineering", [r"\bkafka\b"]),
    "Apache Airflow": ("Data Engineering", [r"\bairflow\b"]),
    "dbt": ("Data Engineering", [r"\bdbt\b"]),
    "Hadoop": ("Data Engineering", [r"\bhadoop\b", r"\bhive\b"]),
    "ETL / ELT": ("Data Engineering", [r"\betl\b", r"\belt\b", r"\bdata\s+pipeline"]),
    "Snowflake": ("Data Engineering", [r"\bsnowflake\b"]),
    "Databricks": ("Data Engineering", [r"\bdatabricks\b"]),
    "BigQuery": ("Data Engineering", [r"\bbigquery\b"]),
    "Redshift": ("Data Engineering", [r"\bredshift\b"]),
    "n8n": ("Data Engineering", [r"\bn8n\b"]),
    # ML / AI
    "Machine Learning": ("ML / AI", [r"\bmachine\s+learning\b", r"\bml\b"]),
    "Deep Learning": ("ML / AI", [r"\bdeep\s+learning\b"]),
    "PyTorch": ("ML / AI", [r"\bpytorch\b"]),
    "TensorFlow": ("ML / AI", [r"\btensorflow\b", r"\bkeras\b"]),
    "scikit-learn": ("ML / AI", [r"\bscikit-learn\b", r"\bsklearn\b"]),
    "LLM / GenAI": ("ML / AI", [r"\bllm\b", r"\bllms\b", r"\bgenerative\s+ai\b", r"\bgenai\b", r"\brag\b", r"\blangchain\b", r"\bopenai\b", r"\bgemini\b"]),
    "NLP": ("ML / AI", [r"\bnlp\b", r"\bnatural\s+language\s+processing\b"]),
    "Pandas": ("ML / AI", [r"\bpandas\b", r"\bnumpy\b"]),
    # Databases
    "PostgreSQL": ("Databases", [r"\bpostgresql\b", r"\bpostgres\b"]),
    "MySQL": ("Databases", [r"\bmysql\b", r"\bmariadb\b"]),
    "MongoDB": ("Databases", [r"\bmongodb\b", r"\bmongo\b"]),
    "Redis": ("Databases", [r"\bredis\b"]),
    "Elasticsearch": ("Databases", [r"\belasticsearch\b"]),
    "DuckDB": ("Databases", [r"\bduckdb\b"]),
    # Cloud & DevOps
    "AWS": ("Cloud & DevOps", [r"\baws\b", r"\bamazon\s+web\s+services\b"]),
    "GCP": ("Cloud & DevOps", [r"\bgcp\b", r"\bgoogle\s+cloud\b"]),
    "Azure": ("Cloud & DevOps", [r"\bazure\b"]),
    "Docker": ("Cloud & DevOps", [r"\bdocker\b"]),
    "Kubernetes": ("Cloud & DevOps", [r"\bkubernetes\b", r"\bk8s\b"]),
    "Terraform": ("Cloud & DevOps", [r"\bterraform\b"]),
    "CI/CD": ("Cloud & DevOps", [r"\bci/cd\b", r"\bgithub\s+actions\b", r"\bgitlab\s+ci\b", r"\bjenkins\b"]),
    "Linux": ("Cloud & DevOps", [r"\blinux\b"]),
    "Git": ("Cloud & DevOps", [r"\bgit\b", r"\bgithub\b"]),
    # BI & Visualization
    "Power BI": ("BI & Visualization", [r"\bpower\s*bi\b"]),
    "Tableau": ("BI & Visualization", [r"\btableau\b"]),
    "Looker": ("BI & Visualization", [r"\blooker\b"]),
    "Excel": ("BI & Visualization", [r"\bexcel\b"]),
    "Streamlit": ("BI & Visualization", [r"\bstreamlit\b"]),
    # Web / Backend
    "React": ("Web / Backend", [r"\breact\b", r"\breactjs\b", r"\bnext\.?js\b"]),
    "Node.js": ("Web / Backend", [r"\bnode\.?js\b", r"\bnodejs\b"]),
    "FastAPI": ("Web / Backend", [r"\bfastapi\b"]),
    "Django": ("Web / Backend", [r"\bdjango\b"]),
    "Flask": ("Web / Backend", [r"\bflask\b"]),
    "GraphQL": ("Web / Backend", [r"\bgraphql\b"]),
    "REST API": ("Web / Backend", [r"\brest\s+api\b", r"\brestful\b"]),
}

SKILL_ALIAS_MAP: dict[str, tuple[str, str]] = {}
for _canonical, (_cat, _patterns) in SKILL_TAXONOMY.items():
    SKILL_ALIAS_MAP[_canonical.lower()] = (_canonical, _cat)
SKILL_ALIAS_MAP.update(
    {
        "postgres": ("PostgreSQL", "Databases"),
        "pyspark": ("Apache Spark", "Data Engineering"),
        "spark": ("Apache Spark", "Data Engineering"),
        "kafka": ("Apache Kafka", "Data Engineering"),
        "airflow": ("Apache Airflow", "Data Engineering"),
        "k8s": ("Kubernetes", "Cloud & DevOps"),
        "sklearn": ("scikit-learn", "ML / AI"),
        "js": ("JavaScript", "Languages"),
        "ts": ("TypeScript", "Languages"),
        "node": ("Node.js", "Web / Backend"),
        "golang": ("Go", "Languages"),
        "powerbi": ("Power BI", "BI & Visualization"),
        "genai": ("LLM / GenAI", "ML / AI"),
        "llm": ("LLM / GenAI", "ML / AI"),
    }
)

COMPILED_SKILL_PATTERNS: list[tuple[str, str, list[re.Pattern[str]]]] = [
    (name, cat, [re.compile(p, re.IGNORECASE) for p in patterns])
    for name, (cat, patterns) in SKILL_TAXONOMY.items()
]

CURRENCY_TO_USD = {
    "$": 1.0,
    "USD": 1.0,
    "EUR": 1.08,
    "€": 1.08,
    "GBP": 1.27,
    "£": 1.27,
    "CAD": 0.73,
    "AUD": 0.65,
}

MIN_REASONABLE_SALARY_USD = 15_000.0
MAX_REASONABLE_SALARY_USD = 600_000.0


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    unescaped = html.unescape(text)
    cleaned = re.sub(r"<[^>]+>", " ", unescaped)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def normalize_skill_name(raw_name: str, fallback_category: str = "Other") -> tuple[str, str]:
    key = raw_name.strip().lower()
    if key in SKILL_ALIAS_MAP:
        return SKILL_ALIAS_MAP[key]
    for canonical, cat, patterns in COMPILED_SKILL_PATTERNS:
        if any(pat.search(raw_name) for pat in patterns):
            return canonical, cat
    return raw_name.strip().title(), fallback_category


def extract_skills_deterministic(text: str, extra_tags: Iterable[str] = ()) -> list[tuple[str, str]]:
    """Extract canonical (skill_name, skill_category) pairs using regex taxonomy + tags."""
    combined = f"{text} {' '.join(extra_tags)}"
    found: dict[str, str] = {}
    for canonical, cat, patterns in COMPILED_SKILL_PATTERNS:
        if any(pat.search(combined) for pat in patterns):
            found[canonical] = cat
    for tag in extra_tags:
        key = str(tag).strip().lower()
        if key in SKILL_ALIAS_MAP:
            canon, cat = SKILL_ALIAS_MAP[key]
            found[canon] = cat
    return sorted(found.items(), key=lambda x: (x[1], x[0]))


def classify_role_family(title: str, tags: Iterable[str] = ()) -> str:
    t = f"{title} {' '.join(tags)}".lower()
    if any(k in t for k in ("data engineer", "analytics engineer", "etl", "data platform", "bi engineer")):
        return "Data Engineer"
    if any(k in t for k in ("machine learning", "ml engineer", "ai engineer", "llm", "nlp", "computer vision", "deep learning")):
        return "ML / AI Engineer"
    if any(k in t for k in ("data scientist", "research scientist", "applied scientist", "quantitative")):
        return "Data Scientist"
    if any(k in t for k in ("data analyst", "business analyst", "bi analyst", "product analyst", "analytics")):
        return "Data Analyst"
    if any(k in t for k in ("devops", "sre", "site reliability", "cloud engineer", "platform engineer", "infrastructure")):
        return "DevOps / Cloud"
    if any(k in t for k in ("backend", "back-end", "api engineer", "distributed systems")):
        return "Backend Engineer"
    if any(k in t for k in ("frontend", "front-end", "full stack", "full-stack", "fullstack", "web developer", "mobile", "ios", "android", "react")):
        return "Full-Stack / Frontend"
    if any(k in t for k in ("software engineer", "software developer", "engineer", "developer")):
        return "Software Engineer"
    if any(k in t for k in ("product manager", "project manager", "designer", "ux", "ui", "marketing", "sales")):
        return "Product / Business"
    return "Other"


def classify_seniority(title: str, description: str = "") -> str:
    t = title.lower()
    if any(k in t for k in ("intern", "internship", "working student", "werkstudent")):
        return "Intern"
    if any(k in t for k in ("principal", "staff", "lead", "head of", "director", "vp ", "architect", "chief")):
        return "Lead / Principal"
    if any(k in t for k in ("senior", "sr.", "sr ", "iii", "iv")):
        return "Senior"
    if any(k in t for k in ("junior", "jr.", "jr ", "entry", "graduate", "associate")):
        return "Junior"
    if any(k in t for k in ("mid", "mid-level", "intermediate", "ii")):
        return "Mid"

    d = description.lower()[:1200]
    if re.search(r"\b(5|6|7|8|9|10)\+?\s+years", d):
        return "Senior"
    if re.search(r"\b(2|3|4)\+?\s+years", d):
        return "Mid"
    if re.search(r"\b(0-1|1)\+?\s+year", d):
        return "Junior"
    return "Unspecified"


def classify_work_mode(title: str, location: str, remote_flag: bool | None = None) -> str:
    combined = f"{title} {location}".lower()
    if "hybrid" in combined:
        return "Hybrid"
    if remote_flag is True or any(k in combined for k in ("remote", "anywhere", "worldwide", "distributed")):
        return "Remote"
    if any(k in combined for k in ("on-site", "onsite", "in-office")):
        return "Onsite"
    return "Onsite" if location.strip() else "Unspecified"


def classify_region(location: str) -> str:
    loc = (location or "").lower()
    if any(k in loc for k in ("usa", "united states", "us ", ", us", "san francisco", "new york", "austin", "seattle", "canada", "north america")):
        return "North America"
    if any(k in loc for k in ("germany", "berlin", "munich", "uk", "united kingdom", "london", "france", "paris", "netherlands", "spain", "europe", "eu ", "poland", "switzerland", "austria")):
        return "Europe"
    if any(k in loc for k in ("singapore", "india", "japan", "tokyo", "australia", "sydney", "thailand", "bangkok", "vietnam", "apac", "asia")):
        return "APAC"
    if any(k in loc for k in ("brazil", "mexico", "argentina", "colombia", "latam")):
        return "LATAM"
    if not loc or any(k in loc for k in ("worldwide", "anywhere", "global", "remote")):
        return "Global / Remote"
    return "Other"


def _parse_amount(num_str: str, has_k: bool) -> float:
    val = float(num_str.replace(",", ""))
    if has_k:
        val *= 1000.0
    return val


def parse_salary_usd(
    salary_min: float | int | None = None,
    salary_max: float | int | None = None,
    text: str = "",
) -> tuple[float | None, float | None, float | None]:
    """Parse and normalize annual USD salary (min, max, mid) with sanity bounds."""
    s_min = float(salary_min) if salary_min and float(salary_min) > 0 else None
    s_max = float(salary_max) if salary_max and float(salary_max) > 0 else None

    if s_min is None and s_max is None and text:
        pattern = re.compile(
            r"(?P<curr>\$|€|£|USD|EUR|GBP)\s*"
            r"(?P<low>\d{2,3}(?:,\d{3})+|\d{2,3})(?P<low_k>[kK])?"
            r"(?:\s*(?:-|–|to)\s*(?:\$|€|£|USD|EUR|GBP)?\s*"
            r"(?P<high>\d{2,3}(?:,\d{3})+|\d{2,3})(?P<high_k>[kK])?)?"
            r"(?:\s*/?\s*(?P<period>hr|hour|hourly|yr|year|annual|annum|mo|month))?",
            re.IGNORECASE,
        )
        match = pattern.search(text)
        if match:
            curr = match.group("curr").upper()
            rate = CURRENCY_TO_USD.get(curr, 1.0)
            low = _parse_amount(match.group("low"), bool(match.group("low_k")))
            high = (
                _parse_amount(match.group("high"), bool(match.group("high_k")))
                if match.group("high")
                else low
            )
            period = (match.group("period") or "").lower()
            if period in ("hr", "hour", "hourly") or (low < 250 and not match.group("low_k")):
                low *= 2080.0
                high *= 2080.0
            elif period in ("mo", "month"):
                low *= 12.0
                high *= 12.0
            s_min = round(low * rate, 2)
            s_max = round(high * rate, 2)

    if s_min is not None and s_max is None:
        s_max = s_min
    if s_max is not None and s_min is None:
        s_min = s_max

    if s_min is not None and s_max is not None:
        if s_min > s_max:
            s_min, s_max = s_max, s_min
        if s_min < MIN_REASONABLE_SALARY_USD or s_max > MAX_REASONABLE_SALARY_USD:
            return None, None, None
        mid = round((s_min + s_max) / 2.0, 2)
        return round(s_min, 2), round(s_max, 2), mid

    return None, None, None
