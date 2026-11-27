"""One metric definition for live PostgreSQL facts and ClickHouse snapshots."""

import os
from contextlib import closing
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

import clickhouse_connect
import polars as pl
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, text

from jobradar import schema as s

Dataset = Literal["demo", "real"]

FACTS_SQL = """
SELECT v.id, v.title, v.role, v.url, v.level, v.work_format, v.experience_years,
       v.english, v.eligible_countries, v.published_at, v.first_seen_at, v.active,
       v.duplicate_of, src.name AS source, src.synthetic, e.name AS employer,
       l.country, l.region, salary.minimum, salary.maximum, salary.currency,
       salary.period, salary.gross, ARRAY(
           SELECT sk.name FROM vacancy_skills vs JOIN skills sk ON sk.id = vs.skill_id
           WHERE vs.vacancy_id = v.id ORDER BY sk.name
       ) AS skills
FROM vacancies v
JOIN sources src ON src.id = v.source_id
JOIN employers e ON e.id = v.employer_id
JOIN locations l ON l.id = v.location_id
LEFT JOIN salary_observations salary ON salary.vacancy_id = v.id
"""
FACTS = (
    text(FACTS_SQL)
    .columns(
        s.vacancies.c.id,
        s.vacancies.c.title,
        s.vacancies.c.role,
        s.vacancies.c.url,
        s.vacancies.c.level,
        s.vacancies.c.work_format,
        s.vacancies.c.experience_years,
        s.vacancies.c.english,
        s.vacancies.c.eligible_countries,
        s.vacancies.c.published_at,
        s.vacancies.c.first_seen_at,
        s.vacancies.c.active,
        s.vacancies.c.duplicate_of,
        s.sources.c.name.label("source"),
        s.sources.c.synthetic,
        s.employers.c.name.label("employer"),
        s.locations.c.country,
        s.locations.c.region,
        s.salary_observations.c.minimum,
        s.salary_observations.c.maximum,
        s.salary_observations.c.currency,
        s.salary_observations.c.period,
        s.salary_observations.c.gross,
        s.vacancies.c.title.label("skills"),
    )
    .subquery("facts")
)
C = FACTS.c


class Filters(BaseModel):
    q: str = Field(default="", max_length=160, pattern=r"^[^\x00]*$")
    role: str | None = Field(default=None, max_length=100, pattern=r"^[^\x00]*$")
    country: str | None = Field(default=None, max_length=8, pattern=r"^[^\x00]*$")
    source: Literal["demo", "local", "hh", "remotive", "arbeitnow"] | None = None
    dataset: Dataset | None = None

    @property
    def cohort(self):
        if self.dataset:
            return self.dataset
        if self.source:
            return "demo" if self.source == "demo" else "real"
        return "real" if os.getenv("JOBRADAR_DATASET") == "real" else "demo"

    work_format: Literal["remote", "onsite", "hybrid", "unknown"] | None = None
    start: date | None = None
    end: date | None = None
    salary_only: bool = False

    @model_validator(mode="after")
    def valid_dates(self):
        if self.end == date.max or (self.start and self.end and self.start > self.end):
            raise ValueError("invalid date range")
        return self


def filter_sql(filters, *, active=None):
    conditions = [C.duplicate_of.is_(None), C.synthetic.is_(filters.cohort == "demo")]
    if active is not None:
        conditions.append(C.active.is_(active))
    if filters.q:
        conditions.append(
            C.title.icontains(filters.q, autoescape=True)
            | C.employer.icontains(filters.q, autoescape=True)
        )
    for name in ("role", "country", "source", "work_format"):
        if (value := getattr(filters, name)) is not None:
            conditions.append(C[name] == ("" if name == "country" and value == "INTL" else value))
    if filters.salary_only:
        conditions.append(C.currency.is_not(None))
    if filters.start:
        conditions.append(C.published_at >= datetime.combine(filters.start, time.min, UTC))
    if filters.end:
        conditions.append(
            C.published_at < datetime.combine(filters.end + timedelta(days=1), time.min, UTC)
        )
    return conditions


def postgres_facts(conn, filters, active=None):
    yield from conn.execute(select(FACTS).where(*filter_sql(filters, active=active))).mappings()


CH_SCHEMA = """
    id UInt64, title String, role String, url String, level String, work_format String,
    experience_years Nullable(Int16), english Nullable(String),
    published_at DateTime64(6, 'UTC'), first_seen_at DateTime64(6, 'UTC'),
    active Bool, source String, synthetic Bool, employer String, country String, region String,
    minimum Nullable(Decimal(14,2)), maximum Nullable(Decimal(14,2)), currency Nullable(String),
    period Nullable(String), gross Nullable(Bool), skills Array(String),
    snapshot_at DateTime64(6, 'UTC')
"""
CH_COLUMNS = tuple(
    column for column in C.keys() if column not in {"duplicate_of", "eligible_countries"}
)


def ch_client():
    return clickhouse_connect.get_client(
        host=os.getenv("CLICKHOUSE_HOST", "127.0.0.1"),
        port=int(os.getenv("CLICKHOUSE_PORT", "8123")),
        username=os.getenv("CLICKHOUSE_USER", "jobradar"),
        password=os.getenv("CLICKHOUSE_PASSWORD", "jobradar-ch-local"),
        database=os.getenv("CLICKHOUSE_DB", "jobradar"),
        connect_timeout=5,
        send_receive_timeout=30,
    )


def sync_clickhouse(engine):
    # Publish one MVCC-consistent snapshot. A failed stage leaves the previous table queryable.
    with closing(ch_client()) as client, engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(87132042)"))
        stamp = conn.scalar(select(text("clock_timestamp()")))
        client.command(
            f"CREATE TABLE IF NOT EXISTS job_facts ({CH_SCHEMA}) ENGINE=MergeTree ORDER BY id"
        )
        client.command("DROP TABLE IF EXISTS job_facts_stage")
        client.command("CREATE TABLE job_facts_stage AS job_facts")
        query = select(FACTS).where(C.duplicate_of.is_(None)).execution_options(yield_per=3000)
        for partition in conn.execute(query).mappings().partitions():
            client.insert(
                "job_facts_stage",
                [[*(row[name] for name in CH_COLUMNS), stamp] for row in partition],
                column_names=[*CH_COLUMNS, "snapshot_at"],
            )
        client.command("EXCHANGE TABLES job_facts AND job_facts_stage")
        client.command("DROP TABLE job_facts_stage")
    return stamp


def clickhouse_facts(filters):
    params, clauses = (
        {"synthetic": int(filters.cohort == "demo")},
        ["synthetic = {synthetic:UInt8}"],
    )
    for key in ("role", "country", "source", "work_format"):
        if (value := getattr(filters, key)) is not None:
            params[key] = "" if key == "country" and value == "INTL" else value
            clauses.append(key + " = {" + key + ":String}")
    if filters.q:
        params["term"] = filters.q
        clauses.append(
            "(positionCaseInsensitiveUTF8(title,{term:String}) > 0 OR "
            "positionCaseInsensitiveUTF8(employer,{term:String}) > 0)"
        )
    if filters.salary_only:
        clauses.append("currency IS NOT NULL")
    if filters.start:
        params["start"] = filters.start.isoformat()
        clauses.append("toDate(published_at) >= toDate({start:String})")
    if filters.end:
        params["end"] = filters.end.isoformat()
        clauses.append("toDate(published_at) <= toDate({end:String})")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with closing(ch_client()) as client:
        columns = ", ".join(CH_COLUMNS)
        result = client.query(
            f"SELECT {columns}, snapshot_at FROM job_facts{where}", parameters=params
        )
        rows = list(result.named_results())
        stamp = rows[0]["snapshot_at"] if rows else None
    return rows, stamp


def ranked(frame, key):
    return (
        frame.group_by(key)
        .len(name="count")
        .sort(["count", key], descending=[True, False])
        .rename({key: "label"})
        .to_dicts()
    )


def metrics(rows, filters, *, now=None):
    rows = list(rows)
    now = now or datetime.now(UTC)
    hist = {}
    salary_data = []
    skill_data = []
    active = []
    for job in rows:
        published = job["published_at"].date().isoformat()
        hist[published] = hist.get(published, 0) + 1
        if not job["active"]:
            continue
        active.append(job)
        skill_data.extend(job["skills"])
        bounds = [job[key] for key in ("minimum", "maximum") if job[key] is not None]
        if bounds:
            salary_data.append(
                {
                    "role": job["role"],
                    "currency": job["currency"],
                    "period": job["period"],
                    "basis": {True: "gross", False: "net", None: "unknown"}[job["gross"]],
                    "pay": float(sum(bounds) / len(bounds)),
                }
            )
    salary = []
    if salary_data:
        frame = pl.DataFrame(salary_data)
        for groups in (["currency", "period", "basis"], ["currency", "period", "basis", "role"]):
            summary = (
                frame.group_by(groups)
                .agg(
                    pl.len().alias("count"),
                    pl.col("pay").quantile(0.25, "linear").alias("q1"),
                    pl.col("pay").median().alias("median"),
                    pl.col("pay").quantile(0.75, "linear").alias("q3"),
                )
                .sort(groups)
                .to_dicts()
            )
            salary.extend(summary)
    facets = {}
    for key in ("role", "work_format", "region", "employer", "experience_years"):
        column = [
            str(job[key]) if job[key] is not None and job[key] != "" else "unknown"
            for job in active
        ]
        facets[key] = ranked(pl.DataFrame({key: column}), key) if column else []
    facets["skills"] = ranked(pl.DataFrame({"skill": skill_data}), "skill") if skill_data else []
    remote = sum(job["work_format"] == "remote" for job in active)
    known_format = sum(job["work_format"] != "unknown" for job in active)
    new_end = filters.end or max(now.date(), filters.start or date.min)
    new_start = filters.start or date.fromordinal(max(1, new_end.toordinal() - 29))
    return {
        "sample": len(rows),
        "active": len(active),
        "new": sum(new_start <= job["published_at"].date() <= new_end for job in rows),
        "new_period": {"start": new_start, "end": new_end},
        "remote": {
            "count": remote,
            "known": known_format,
            "share": remote / known_format if known_format else None,
        },
        "coverage": {
            key: sum(job[key] is not None and job[key] not in ("", "unknown") for job in active)
            for key in ("currency", "work_format", "experience_years", "country", "english")
        },
        "sources": sorted({job["source"] for job in rows}),
        "synthetic": any(job["synthetic"] for job in rows),
        "period": {
            "start": filters.start or (min(hist) if hist else None),
            "end": filters.end or (max(hist) if hist else None),
        },
        "filters": filters.model_dump(mode="json"),
        "facets": facets,
        "publications": [{"label": day, "count": n} for day, n in sorted(hist.items())],
        "salary": salary,
    }
