"""Canonical input and conservative rules shared by all ingestion adapters."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field, HttpUrl, StringConstraints, field_validator, model_validator

from jobradar.config import configured_roles

Money = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Period = Literal["hour", "day", "week", "month", "year", "unknown"]
Work = Literal["remote", "hybrid", "onsite", "unknown"]
English = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
SKILLS = {
    "SQL": ("sql",),
    "Python": ("python",),
    "Airflow": ("airflow",),
    "PostgreSQL": ("postgres", "postgresql"),
    "ClickHouse": ("clickhouse",),
    "Power BI": ("power bi", "powerbi"),
    "Docker": ("docker",),
    "Kubernetes": ("kubernetes", "k8s"),
    "Git": ("git",),
    "dbt": ("dbt",),
    "Spark": ("spark", "pyspark"),
    "Tableau": ("tableau",),
    "Pandas": ("pandas",),
    "Polars": ("polars",),
    "Excel": ("excel",),
    "FastAPI": ("fastapi",),
    "Terraform": ("terraform",),
    "Linux": ("linux",),
    "AWS": ("aws",),
    "JavaScript": ("javascript",),
    "TypeScript": ("typescript",),
    "R": ("R",),
    "C++": ("c++",),
    "C#": ("c#",),
}
SKILL_PATTERNS = {
    name: re.compile(
        r"(?<![\w+#-])(?:"
        + "|".join(map(re.escape, aliases))
        + r")"
        + (r"(?![\w+#&-])" if name == "R" else r"(?![\w+#-])"),
        0 if name == "R" else re.IGNORECASE,
    )
    for name, aliases in SKILLS.items()
}
ROLE_ALIASES = {
    "Data Analyst": ("аналитик данных",),
    "Data Engineer": ("инженер данных", "дата-инженер"),
    "BI Analyst": ("bi-аналитик", "bi аналитик"),
    "Python Developer": ("python-разработчик",),
    "DevOps Engineer": ("devops",),
    "ETL Developer": ("etl-разработчик",),
}


class Salary(BaseModel):
    minimum: Money | None = None
    maximum: Money | None = None
    currency: Currency
    period: Period = "unknown"
    gross: bool | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.minimum is None and self.maximum is None:
            raise ValueError("salary requires a bound")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("inverted salary range")
        return self


class JobInput(BaseModel):
    external_id: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=500)
    employer: str = Field(min_length=1, max_length=500)
    employer_ref: str | None = Field(default=None, max_length=160)
    url: HttpUrl
    published_at: datetime
    country: Country | None = None
    region: str = Field(default="", max_length=200)
    eligible_countries: list[Country] | None = Field(default=None, max_length=100)
    work_format: Work = "unknown"
    experience_years: int | None = Field(default=None, ge=0, le=60)
    english: English | None = None
    description: str = Field(default="", max_length=250_000)
    skills: list[str] = Field(default_factory=list, max_length=150)
    salary: Salary | None = None
    active: bool = True

    @field_validator("title", "employer", "region", "external_id", "employer_ref", mode="before")
    @classmethod
    def clean_text(cls, value):
        return " ".join(value.split()) if isinstance(value, str) else value

    @field_validator("published_at")
    @classmethod
    def utc_date(cls, value):
        if value.tzinfo is None:
            raise ValueError("publication time requires a timezone")
        return value.astimezone(UTC)

    @field_validator("url")
    @classmethod
    def public_link(cls, value):
        if value.username or value.password:
            raise ValueError("listing links cannot contain credentials")
        return value


def classify(title, roles=None):
    for role in sorted(roles or configured_roles(), key=len, reverse=True):
        for text in (role, *ROLE_ALIASES.get(role, ())):
            if re.search(r"(?<!\w)" + re.escape(text) + r"(?!\w)", title, re.I):
                return role
    return "Other"


def extract_skills(text):
    return sorted(name for name, pattern in SKILL_PATTERNS.items() if pattern.search(text))


def canonical_link(url):
    # Preserve meaningful query parameters. Strip only known tracking fields and fragments.
    parsed = urlsplit(str(url))
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"gclid", "fbclid"}
    )
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))


def level(title):
    levels = {
        "junior": r"junior|стаж[её]р|intern|джуниор",
        "mid": r"middle|mid|мидл",
        "senior": r"senior|сеньор",
        "lead": r"lead|ведущий|principal",
    }
    for value, aliases in levels.items():
        if re.search(r"\b(?:" + aliases + r")\b", title, re.I):
            return value
    return "unknown"
