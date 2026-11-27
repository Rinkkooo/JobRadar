"""Profile and explainable matching shared by API, skill gap, and notifications."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from jobradar import schema as s
from jobradar.domain import Country, English, Salary, Work, extract_skills
from jobradar.etl import insert_rows

LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
PROFILE_ID = 1
Weight = Annotated[int, Field(ge=0, le=100)]


class Weights(BaseModel):
    skills: Weight = 40
    experience: Weight = 20
    salary: Weight = 15
    work_format: Weight = 15
    english: Weight = 10

    @model_validator(mode="after")
    def sum_to_100(self):
        if sum(self.model_dump().values()) != 100:
            raise ValueError("weights must sum to 100")
        return self


class Profile(BaseModel):
    role: str = Field(default="", max_length=100)
    skills: list[Annotated[str, StringConstraints(max_length=80)]] = Field(
        default_factory=list, max_length=100
    )
    experience_years: int | None = Field(default=None, ge=0, le=60)
    english: English | None = None
    salary: Salary | None = None
    country: Country | None = None
    allowed_countries: list[Country] = Field(default_factory=list, max_length=100)
    work_format: Work | None = None
    weights: Weights = Field(default_factory=Weights)
    match_threshold: int = Field(default=65, ge=1, le=100)
    alerts: list[Literal["match", "digest", "salary", "error"]] = Field(
        default_factory=list, max_length=4
    )

    @field_validator("skills")
    @classmethod
    def taxonomy(cls, values):
        return extract_skills(" ".join(values))


def get_profile(conn):
    row = conn.scalar(select(s.user_profiles.c.settings).where(s.user_profiles.c.id == PROFILE_ID))
    if row is None:
        return Profile()
    skills = conn.scalars(
        select(s.skills.c.name)
        .join(s.user_skills)
        .where(s.user_skills.c.user_id == PROFILE_ID)
        .order_by(s.skills.c.name)
    ).all()
    return Profile.model_validate(dict(row, skills=skills))


def ensure_profile(conn):
    conn.execute(
        insert(s.user_profiles).values(id=PROFILE_ID, settings={}).on_conflict_do_nothing()
    )


def put_profile(conn, profile):
    ensure_profile(conn)
    q = insert(s.user_profiles).values(
        id=PROFILE_ID, settings=profile.model_dump(mode="json", exclude={"skills"})
    )
    conn.execute(
        q.on_conflict_do_update(index_elements=["id"], set_={"settings": q.excluded.settings})
    )
    conn.execute(delete(s.user_skills).where(s.user_skills.c.user_id == PROFILE_ID))
    if profile.skills:
        conn.execute(
            insert(s.skills).on_conflict_do_nothing(), [{"name": name} for name in profile.skills]
        )
    ids = conn.scalars(select(s.skills.c.id).where(s.skills.c.name.in_(profile.skills))).all()
    insert_rows(conn, s.user_skills, [{"user_id": PROFILE_ID, "skill_id": id_} for id_ in ids])


def geography(job, profile):
    candidates = job["eligible_countries"]
    if candidates and profile.country and profile.country not in candidates:
        return "ineligible"
    if job["work_format"] in {"onsite", "hybrid"}:
        available = set(profile.allowed_countries) | (
            {profile.country} if profile.country else set()
        )
        if available and job["country"]:
            if job["country"] not in available:
                return "ineligible"
            return "eligible" if not candidates or profile.country else "unknown"
        return "unknown"
    return "eligible" if candidates == [] or (candidates and profile.country) else "unknown"


def assess(job, profile):
    required, owned = set(job["skills"]), set(profile.skills)
    matched, missing = required & owned, required - owned
    expected = profile.salary
    salary = None
    if (
        expected
        and expected.period != "unknown"
        and expected.gross is not None
        and job["currency"] == expected.currency
        and job["period"] == expected.period
        and job["gross"] == expected.gross
    ):
        goal = expected.minimum if expected.minimum is not None else expected.maximum
        upper = job["maximum"]
        lower = job["minimum"]
        if upper is not None or (lower is not None and lower >= goal):
            salary = int((upper if upper is not None else lower) >= goal)
    factors = {
        "skills": len(matched) / len(required) if required else None,
        "experience": int(profile.experience_years >= job["experience_years"])
        if profile.experience_years is not None and job["experience_years"] is not None
        else None,
        "salary": salary,
        "english": int(LEVELS.index(profile.english) >= LEVELS.index(job["english"]))
        if profile.english and job["english"]
        else None,
        "work_format": int(profile.work_format == job["work_format"])
        if profile.work_format not in (None, "unknown") and job["work_format"] != "unknown"
        else None,
    }
    weights = profile.weights.model_dump()
    return {
        "score": weighted_score(factors, weights),
        "known_weight": sum(w for k, w in weights.items() if factors[k] is not None),
        "geography": geography(job, profile),
        "factors": factors,
        "matched": sorted(matched),
        "missing": sorted(missing),
        "unknown": [k for k, value in factors.items() if value is None],
    }


def weighted_score(factors, weights):
    return round(sum(factors[k] * w for k, w in weights.items() if factors[k] is not None), 1)


def skill_gap(rows, profile):
    # Count incremental threshold crossings when adding exactly one skill.
    lifts, sample, baseline, eligible = {}, 0, 0, 0
    weights = profile.weights.model_dump()
    for job in rows:
        sample += 1
        result = assess(job, profile)
        if result["geography"] != "eligible":
            continue
        eligible += 1
        if result["score"] >= profile.match_threshold:
            baseline += 1
        elif result["missing"]:
            gains = dict(result["factors"])
            gains["skills"] = (len(result["matched"]) + 1) / len(set(job["skills"]))
            if weighted_score(gains, weights) < profile.match_threshold:
                continue
            for name in result["missing"]:
                lifts[name] = lifts.get(name, 0) + 1
    return {
        "sample": sample,
        "eligible": eligible,
        "baseline": baseline,
        "threshold": profile.match_threshold,
        "skills": [
            {"label": name, "count": count}
            for name, count in sorted(lifts.items(), key=lambda pair: (-pair[1], pair[0]))
        ],
    }


def above_salary(job, profile):
    expected = profile.salary
    if (
        not expected
        or expected.period == "unknown"
        or expected.gross is None
        or job["currency"] != expected.currency
        or job["period"] != expected.period
        or job["gross"] != expected.gross
        or job["minimum"] is None
    ):
        return False
    target = expected.minimum if expected.minimum is not None else expected.maximum
    return Decimal(job["minimum"]) >= target
