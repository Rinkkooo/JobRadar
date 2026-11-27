from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from jobradar.analytics import Filters, metrics
from jobradar.domain import JobInput, Salary, canonical_link, classify, extract_skills
from jobradar.personal import Profile, assess, geography, skill_gap


def test_link_roles_and_skill_boundaries():
    assert classify("Старший инженер данных") == "Data Engineer"
    assert classify("Data Ops Engineer", ["Data Ops Engineer"]) == "Data Ops Engineer"
    assert extract_skills("NoSQL pipeline R&D GitHub TypeScript k8s C++ C# PostgreSQL") == [
        "C#",
        "C++",
        "Kubernetes",
        "PostgreSQL",
        "TypeScript",
    ]
    assert extract_skills("R, SQL and Power BI") == ["Power BI", "R", "SQL"]
    assert (
        canonical_link("https://example.com/jobs?a=1&utm_medium=mail#x")
        == "https://example.com/jobs?a=1"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"published_at": "2026-01-01"},
        {"url": "javascript:alert(1)"},
        {"url": "https://user:pass@example.com/"},
        {"eligible_countries": ["worldwide"]},
        {"salary": {"minimum": 70000, "maximum": 20000, "currency": "USD"}},
        {"salary": {"currency": "USD"}},
        {"salary": {"minimum": -1, "currency": "USD"}},
    ],
)
def test_invalid_record(record, changes):
    with pytest.raises(ValidationError):
        JobInput.model_validate({**record, **changes})


def test_match_salary_and_geography(record):
    job = {
        **record,
        "english": None,
        "minimum": Decimal(100),
        "maximum": Decimal(200),
        "currency": "USD",
        "period": "year",
        "gross": True,
    }
    profile = Profile(
        country="KG",
        work_format="remote",
        skills=["sql"],
        experience_years=4,
        salary=Salary(minimum=90, currency="USD", period="month", gross=True),
        match_threshold=65,
    )
    result = assess(job, profile)
    assert result["score"] == 55
    assert result["known_weight"] == 75
    assert result["unknown"] == ["salary", "english"]
    assert result["missing"] == ["Airflow"]
    assert geography(job, profile.model_copy(update={"country": "RU"})) == "ineligible"
    assert geography({**job, "eligible_countries": None}, profile) == "unknown"
    assert geography({**job, "eligible_countries": []}, profile) == "eligible"
    assert skill_gap([job], profile)["skills"] == [{"label": "Airflow", "count": 1}]


def test_metrics_cohorts_quartiles_and_nulls(record):
    base = {
        **record,
        "role": "Data Engineer",
        "english": None,
        "active": True,
        "published_at": datetime(2026, 1, 1, tzinfo=UTC),
        "source": "demo",
        "synthetic": True,
        "gross": True,
        "currency": "USD",
        "period": "year",
        "maximum": None,
    }
    rows = [{**base, "minimum": Decimal(x)} for x in (10, 20, 30, 40)]
    rows.extend(
        [
            {**base, "minimum": Decimal(1000), "period": "month"},
            {**base, "minimum": Decimal(100), "gross": False},
            {**base, "minimum": Decimal(80000), "currency": "RUB"},
            {**base, "minimum": None, "currency": None, "work_format": "unknown"},
            {**base, "minimum": Decimal(4000), "active": False},
        ]
    )
    result = metrics(rows, Filters(), now=datetime(2026, 1, 15, tzinfo=UTC))
    cohort = next(
        row
        for row in result["salary"]
        if (row["currency"], row["period"], row["basis"], row.get("role"))
        == ("USD", "year", "gross", None)
    )
    assert (cohort["q1"], cohort["median"], cohort["q3"], cohort["count"]) == (17.5, 25, 32.5, 4)
    assert result["new"] == 9 and result["active"] == 8
    assert result["coverage"]["currency"] == 7
    assert result["remote"] == {"count": 7, "known": 7, "share": 1}
    assert result["facets"]["skills"][0]["count"] == 8
    assert metrics([], Filters())["remote"]["share"] is None


def test_skill_gap_uses_the_same_rounding_as_match():
    job = {
        "skills": ["SQL", "Python", "Airflow"],
        "work_format": "remote",
        "eligible_countries": [],
        "experience_years": None,
        "english": None,
    }
    profile = Profile(
        skills=["SQL", "Python"],
        match_threshold=2,
        weights={"skills": 2, "experience": 98, "salary": 0, "work_format": 0, "english": 0},
    )
    assert assess(job, profile)["score"] == 1.3
    assert assess(job, profile.model_copy(update={"skills": job["skills"]}))["score"] == 2
    assert skill_gap([job], profile)["skills"] == [{"label": "Airflow", "count": 1}]
