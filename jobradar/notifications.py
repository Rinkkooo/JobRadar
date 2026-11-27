"""At-most-once Telegram sends with a durable reservation before any network I/O."""

import os
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from jobradar import schema as s
from jobradar.analytics import Filters, postgres_facts
from jobradar.personal import above_salary, assess, get_profile


def dispatch(engine, key, kind, message, *, sender):
    with engine.begin() as conn:
        reservation = conn.scalar(
            insert(s.notification_history)
            .values(dedup_key=key, kind=kind, message=message, status="reserved")
            .on_conflict_do_nothing(index_elements=["dedup_key"])
            .returning(s.notification_history.c.id)
        )
    if reservation is None:
        return False
    # A timeout may mean Telegram accepted the send. Keep the reservation on errors
    # and do not retry automatically since the Bot API has no client idempotency key.
    try:
        status = "sent" if sender(message) else "rejected"
    except (httpx.HTTPError, ValueError):
        status = "uncertain"
    with engine.begin() as conn:
        conn.execute(
            update(s.notification_history)
            .where(s.notification_history.c.id == reservation)
            .values(status=status, sent_at=datetime.now(UTC) if status == "sent" else None)
        )
    return status == "sent"


def telegram_sender(message):
    token, chat = os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    with httpx.Client(timeout=12, trust_env=False) as client:
        response = client.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat,
                "text": message,
                "link_preview_options": {"is_disabled": True},
            },
        )
    if response.status_code >= 500:
        return_code = response.status_code
        raise ValueError(f"Telegram server response {return_code}")
    return response.is_success and response.json().get("ok") is True


def attribution(job):
    if job["source"] == "remotive" and urlsplit(job["url"]).hostname == "remotive.com":
        return f"Remotive — {job['url']}"
    return f"{job['source']} — {job['url']}"


def prepare_alerts(engine, now=None):
    now = now or datetime.now(UTC)
    with engine.connect() as conn:
        profile = get_profile(conn)
        if not profile.alerts:
            return []
        cutoff = now - timedelta(days=1)
        jobs = list(postgres_facts(conn, Filters(role=profile.role or None), active=True))
        candidates = [j for j in jobs if not j["synthetic"] and j["first_seen_at"] >= cutoff]
        failed = conn.execute(
            select(s.ingestion_runs.c.id, s.sources.c.name)
            .join(s.sources)
            .where(
                s.ingestion_runs.c.status.in_(["failed", "partial", "interrupted"]),
                s.ingestion_runs.c.started_at >= cutoff,
            )
        ).all()
    alerts, matches = [], []
    for job in candidates:
        evaluation = assess(job, profile)
        if evaluation["geography"] == "ineligible":
            continue
        line = f"{job['title']}\n{attribution(job)}"
        if evaluation["geography"] == "eligible" and evaluation["score"] >= profile.match_threshold:
            matches.append(line)
            if "match" in profile.alerts:
                alerts.append((f"match:{job['id']}", "match", line))
        if "salary" in profile.alerts and above_salary(job, profile):
            alerts.append((f"salary:{job['id']}", "salary", f"Above salary threshold\n{line}"))
    if matches and "digest" in profile.alerts:
        alerts.append(
            (f"digest:{now.date()}", "digest", "Daily matches\n\n" + "\n\n".join(matches[:8]))
        )
    if "error" in profile.alerts:
        alerts.extend(
            (f"error:{id_}", "error", f"JobRadar ingestion needs review: {source} run #{id_}")
            for id_, source in failed
        )
    return alerts


def notify(engine):
    if (
        os.getenv("TELEGRAM_ENABLED") != "true"
        or not os.getenv("TELEGRAM_BOT_TOKEN")
        or not os.getenv("TELEGRAM_CHAT_ID")
    ):
        return 0
    return sum(
        dispatch(engine, key, kind, message[:3900], sender=telegram_sender)
        for key, kind, message in prepare_alerts(engine)
    )
