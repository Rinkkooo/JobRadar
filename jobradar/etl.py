"""Idempotent ingestion. A transaction publishes one complete or partial extract."""

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from itertools import batched

from psycopg import sql
from psycopg.types.json import Json
from pydantic import ValidationError
from sqlalchemy import JSON, delete, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from jobradar import schema as s
from jobradar.domain import SKILLS, JobInput, canonical_link, classify, extract_skills, level
from jobradar.sources import (
    POLICIES,
    RejectedSourceRecord,
    SourceError,
    demo_rows,
    enabled,
    external_rows,
    files,
)

logger = logging.getLogger(__name__)
LOCK_KEY = 87132041


def log_run(source, run_id, status, **details):
    logger.info(
        json.dumps(
            {
                "event": "ingestion_finished",
                "source": source,
                "run_id": run_id,
                "status": status,
                **details,
            }
        )
    )


def insert_rows(conn, table, rows):
    if not rows:
        return
    if len(rows) < 100:
        conn.execute(insert(table), rows)
        return
    # COPY streams append-only batch rows within the caller's existing transaction.
    # SQL identifiers come from metadata, and psycopg adapts each row's values.
    columns = tuple(rows[0])
    json_keys = {key for key in columns if isinstance(table.c[key].type, JSON)}
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(table.name), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    with conn.connection.driver_connection.cursor() as cursor, cursor.copy(statement) as copy:
        for row in rows:
            copy.write_row([Json(row[key]) if key in json_keys else row[key] for key in columns])


def dimensions(conn, entries):
    # One database round-trip per dimension per batch instead of one query per vacancy.
    employers = {row["identity"]: row.pop("employer") for row in entries}
    locations = {(row.pop("country"), row.pop("region")) for row in entries}
    conn.execute(
        insert(s.employers).on_conflict_do_nothing(),
        [{"identity": key, "name": name} for key, name in employers.items()],
    )
    conn.execute(
        insert(s.locations).on_conflict_do_nothing(),
        [{"country": country, "region": region} for country, region in locations],
    )
    ids = dict(
        conn.execute(
            select(s.employers.c.identity, s.employers.c.id).where(
                s.employers.c.identity.in_(employers)
            )
        )
        .tuples()
        .all()
    )
    place_ids = {
        (r.country, r.region): r.id
        for r in conn.execute(
            select(s.locations).where(
                tuple_(s.locations.c.country, s.locations.c.region).in_(locations)
            )
        )
    }
    return ids, place_ids


def prepare(job, raw, source):
    snapshot = job.model_dump(mode="json", exclude={"description", "skills"})
    skills = extract_skills(f"{job.title} {job.description} {' '.join(job.skills)}")
    role = classify(job.title)
    snapshot = dict(snapshot, skills=skills, role=role, level=level(job.title))
    digest = sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    return {
        "external_id": job.external_id,
        "title": job.title,
        "employer": job.employer,
        "identity": f"{source}:id:{job.employer_ref}"
        if job.employer_ref
        else f"{source}:name:{job.employer.casefold()}",
        "country": job.country or "",
        "region": job.region,
        "url": str(job.url),
        "link_key": canonical_link(job.url),
        "role": role,
        "level": snapshot["level"],
        "work_format": job.work_format,
        "published_at": job.published_at,
        "experience_years": job.experience_years,
        "english": job.english,
        "eligible_countries": job.eligible_countries,
        "active": job.active,
        "content_hash": digest,
        "skills": skills,
        "salary": job.salary.model_dump() if job.salary else None,
        "snapshot": snapshot,
        "raw": raw,
    }


def load_batch(conn, source_id, policy, entries, skill_ids):
    # Search queries can return the same upstream ID more than once.
    entries = list({row["external_id"]: row for row in entries}.values())
    if not entries:
        return 0
    previous = {
        r.external_id: r
        for r in conn.execute(
            select(
                s.vacancies.c.id,
                s.vacancies.c.external_id,
                s.vacancies.c.content_hash,
                s.vacancies.c.link_key,
            ).where(
                s.vacancies.c.source_id == source_id,
                s.vacancies.c.external_id.in_([r["external_id"] for r in entries]),
            )
        )
    }
    unchanged_ids = [
        old.id
        for r in entries
        if (old := previous.get(r["external_id"])) and old.content_hash == r["content_hash"]
    ]
    if unchanged_ids:
        conn.execute(
            update(s.vacancies)
            .where(s.vacancies.c.id.in_(unchanged_ids))
            .values(last_seen_at=func.now())
        )
    changed = [
        r
        for r in entries
        if r["external_id"] not in previous
        or previous[r["external_id"]].content_hash != r["content_hash"]
    ]
    if not changed:
        return 0
    places = {r["external_id"]: (r["country"], r["region"]) for r in changed}
    employer_ids, location_ids = dimensions(conn, changed)
    details = {}
    affected_links = set()
    for row in changed:
        key = row["external_id"]
        details[key] = {field: row.pop(field) for field in ("skills", "salary", "snapshot", "raw")}
        row.update(
            source_id=source_id,
            employer_id=employer_ids[row.pop("identity")],
            location_id=location_ids[places[key]],
        )
        affected_links.add(row["link_key"])
        if key in previous:
            affected_links.add(previous[key].link_key)
    q = insert(s.vacancies).values(changed)
    cols = set(changed[0]) - {"source_id", "external_id"}
    q = q.on_conflict_do_update(
        index_elements=["source_id", "external_id"],
        set_={**{k: q.excluded[k] for k in cols}, "last_seen_at": func.now()},
    )
    ids = dict(
        conn.execute(q.returning(s.vacancies.c.external_id, s.vacancies.c.id)).tuples().all()
    )
    conn.execute(delete(s.vacancy_skills).where(s.vacancy_skills.c.vacancy_id.in_(ids.values())))
    conn.execute(
        delete(s.salary_observations).where(s.salary_observations.c.vacancy_id.in_(ids.values()))
    )
    insert_rows(
        conn,
        s.vacancy_skills,
        [
            {"vacancy_id": ids[key], "skill_id": skill_ids[name]}
            for key, detail in details.items()
            for name in detail["skills"]
        ],
    )
    insert_rows(
        conn,
        s.salary_observations,
        [
            dict(detail["salary"], vacancy_id=ids[key])
            for key, detail in details.items()
            if detail["salary"]
        ],
    )
    if policy.history:
        insert_rows(
            conn,
            s.vacancy_versions,
            [
                {
                    "vacancy_id": ids[key],
                    "snapshot": detail["snapshot"],
                    "raw": detail["raw"] if policy.raw else None,
                }
                for key, detail in details.items()
            ],
        )
    reconcile_links(conn, affected_links)
    return len(changed)


def reconcile_links(conn, links):
    # Exact listing URL within one cohort. Same-title jobs at distinct URLs stay independent.
    # Prefer an active listing. Recompute both sides whenever a listing changes its URL or state.
    v, source = s.vacancies, s.sources
    rows = conn.execute(
        select(v.c.id, v.c.link_key, v.c.duplicate_of, source.c.synthetic)
        .join(source)
        .where(v.c.link_key.in_(links))
        .order_by(v.c.active.desc(), v.c.id)
    ).all()
    canonical = {}
    edits = []
    for row in rows:
        target = canonical.setdefault((row.synthetic, row.link_key), row)
        duplicate = target.id if target.id != row.id else None
        if row.duplicate_of != duplicate:
            edits.append({"row_id": row.id, "target_id": duplicate})
    if edits:
        conn.execute(
            text("UPDATE vacancies SET duplicate_of = :target_id WHERE id = :row_id"), edits
        )


def tracked_rows(rows, errors):
    try:
        yield from rows
    except SourceError as exc:
        errors.append(exc)
    except (OSError, UnicodeError, ValueError):
        errors.append(SourceError("invalid_or_unreadable_extract"))


def transform_load(conn, source, source_id, run_id, rows, policy, *, full_feed=False):
    skill_ids = dict(
        conn.execute(select(s.skills.c.name, s.skills.c.id).where(s.skills.c.name.in_(SKILLS)))
        .tuples()
        .all()
    )
    errors, received, changed, rejected = [], 0, 0, 0
    for batch in batched(tracked_rows(rows, errors), 400):
        entries, invalid = [], []
        for raw in batch:
            received += 1
            if isinstance(raw, RejectedSourceRecord):
                invalid.append(
                    {"run_id": run_id, "position": received, "reason": raw.reason, "raw": None}
                )
                continue
            try:
                job = JobInput.model_validate(raw)
                # PostgreSQL text columns cannot represent NUL.
                if any(
                    "\x00" in value
                    for value in (job.title, job.employer, job.external_id, job.region)
                ):
                    raise ValueError("NUL character")
                entries.append(prepare(job, raw, source))
            except ValidationError as exc:
                reason = ", ".join(
                    ".".join(map(str, error["loc"])) + ": " + error["type"]
                    for error in exc.errors(include_input=False, include_url=False)
                )
                invalid.append(
                    {
                        "run_id": run_id,
                        "position": received,
                        "reason": reason,
                        "raw": raw if policy.raw else None,
                    }
                )
            except ValueError:
                invalid.append(
                    {
                        "run_id": run_id,
                        "position": received,
                        "reason": "invalid_text",
                        "raw": raw if policy.raw else None,
                    }
                )
        rejected += len(invalid)
        insert_rows(conn, s.rejected_records, invalid)
        changed += load_batch(conn, source_id, policy, entries, skill_ids)
    insert_rows(
        conn, s.ingestion_errors, [{"run_id": run_id, "code": error.code} for error in errors]
    )
    retry_at = max((error.retry_at for error in errors if error.retry_at), default=None)
    if retry_at:
        conn.execute(update(s.sources).where(s.sources.c.id == source_id).values(retry_at=retry_at))
    if received == rejected and (errors or rejected):
        status = "failed"
    elif errors or rejected:
        status = "partial"
    else:
        status = "success"
    if source == "remotive" and status == "success" and received and full_feed:
        # Only a non-empty, valid authoritative feed can mark older jobs inactive.
        # The transaction timestamp is also used for every last_seen_at in this run.
        stale = (
            conn.execute(
                update(s.vacancies)
                .where(
                    s.vacancies.c.source_id == source_id,
                    s.vacancies.c.active.is_(True),
                    s.vacancies.c.last_seen_at < func.now(),
                )
                .values(active=False, content_hash="")
                .returning(s.vacancies.c.link_key)
            )
            .scalars()
            .all()
        )
        if stale:
            reconcile_links(conn, stale)
            changed += len(stale)
    return {
        "status": status,
        "received": received,
        "changed": changed,
        "rejected": rejected,
    }


def initialize(conn, source, policy):
    conn.execute(
        insert(s.sources).values(name=source, synthetic=policy.synthetic).on_conflict_do_nothing()
    )
    source_id = conn.scalar(select(s.sources.c.id).where(s.sources.c.name == source))
    record = insert(s.source_policies).values(
        source_id=source_id,
        reference=policy.reference,
        keep_raw=policy.raw,
        keep_history=policy.history,
    )
    conn.execute(
        record.on_conflict_do_update(
            index_elements=["source_id"],
            set_={key: record.excluded[key] for key in ("reference", "keep_raw", "keep_history")},
        )
    )
    conn.execute(insert(s.skills).on_conflict_do_nothing(), [{"name": name} for name in SKILLS])
    ids = dict(conn.execute(select(s.skills.c.name, s.skills.c.id)).tuples().all())
    conn.execute(
        insert(s.skill_aliases).on_conflict_do_nothing(),
        [
            {"alias": alias, "skill_id": ids[name]}
            for name, aliases in SKILLS.items()
            for alias in aliases
        ],
    )
    return source_id


def ingest(engine, source, *, rows=None, path=None, count=480, seed=42, anchor=None):
    policy = POLICIES[source]
    with engine.connect() as conn:
        # Session lock spans run creation, loading, and error recording. Releasing it happens
        # explicitly because the connection pool would otherwise keep the session alive.
        conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": LOCK_KEY})
        conn.commit()
        try:
            return ingest_locked(conn, source, policy, rows, path, count, seed, anchor)
        finally:
            conn.rollback()
            conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
            conn.commit()


def ingest_locked(conn, source, policy, rows, path, count, seed, anchor):
    started = time.monotonic()
    with conn.begin():
        # The global lock excludes active writers. Repair abandoned runs even on a skipped tick.
        conn.execute(
            update(s.ingestion_runs)
            .where(s.ingestion_runs.c.status == "running")
            .values(status="interrupted", finished_at=func.clock_timestamp())
        )
        source_id = initialize(conn, source, policy)
        if rows is None and not enabled(
            source, conn.scalar(select(s.sources.c.enabled).where(s.sources.c.id == source_id))
        ):
            return {"status": "skipped", "reason": "source_disabled"}
        retry_at = conn.scalar(select(s.sources.c.retry_at).where(s.sources.c.id == source_id))
        if rows is None and retry_at and retry_at > datetime.now(UTC):
            return {"status": "skipped", "reason": "provider_retry_after"}
        runs = s.ingestion_runs
        previous = conn.execute(
            select(runs.c.started_at, runs.c.status)
            .where(runs.c.source_id == source_id)
            .order_by(runs.c.id.desc())
            .limit(1)
        ).first()
        if (
            policy.cooldown_hours
            and rows is None
            and previous
            and (datetime.now(UTC) - previous.started_at < timedelta(hours=policy.cooldown_hours))
        ):
            return {
                "status": "skipped",
                "reason": "source_cooldown",
                "previous_status": previous.status,
            }
        run_id = conn.scalar(
            insert(s.ingestion_runs)
            .values(source_id=source_id, status="running", received=0, changed=0, rejected=0)
            .returning(s.ingestion_runs.c.id)
        )
        first_demo_run = (
            conn.scalar(select(func.min(runs.c.started_at)).where(runs.c.source_id == source_id))
            if source == "demo"
            else None
        )
    full_feed = rows is None and source == "remotive"
    if rows is None:
        if source == "demo":
            rows = demo_rows(
                count,
                seed=seed,
                anchor=anchor
                or first_demo_run.astimezone(UTC).replace(
                    hour=0, minute=0, second=0, microsecond=0
                ),
            )
        elif source == "local":
            rows = files(path)
        else:
            rows = external_rows(source)

    try:
        with conn.begin():
            result = transform_load(
                conn, source, source_id, run_id, rows, policy, full_feed=full_feed
            )
            conn.execute(
                update(s.ingestion_runs)
                .where(s.ingestion_runs.c.id == run_id)
                .values(**result, finished_at=func.clock_timestamp())
            )
    except Exception as exc:
        with conn.begin():
            conn.execute(insert(s.ingestion_errors).values(run_id=run_id, code=type(exc).__name__))
            conn.execute(
                update(s.ingestion_runs)
                .where(s.ingestion_runs.c.id == run_id)
                .values(status="failed", finished_at=func.clock_timestamp())
            )
        log_run(source, run_id, "failed", error=type(exc).__name__)
        raise
    log_run(source, run_id, **result, elapsed_ms=round((time.monotonic() - started) * 1000))
    return {"run_id": run_id, **result}
