import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from jobradar import schema as s
from jobradar.analytics import Filters, clickhouse_facts, metrics, postgres_facts, sync_clickhouse
from jobradar.etl import ingest
from jobradar.notifications import dispatch
from jobradar.sources import SourceError

pytestmark = pytest.mark.integration


def count(db, table):
    with db.connect() as conn:
        return conn.scalar(select(func.count()).select_from(table))


def test_repeat_and_history(db, record):
    assert ingest(db, "local", rows=[record])["changed"] == 1
    assert ingest(db, "local", rows=[record])["changed"] == 0
    assert count(db, s.vacancies) == count(db, s.vacancy_versions) == 1
    changed = {**record, "title": "Lead Data Engineer"}
    ingest(db, "local", rows=[changed])
    ingest(db, "local", rows=[record])
    assert count(db, s.vacancy_versions) == 3
    assert count(db, s.salary_observations) == 0


def test_concurrent_ingest(db, record):
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(ingest, db, "local", rows=[record]) for _ in range(2)]
    assert sorted(f.result()["changed"] for f in futures) == [0, 1]
    assert count(db, s.vacancies) == 1


def test_quarantine_and_partial_feed_never_closes_existing(db, record):
    ingest(db, "local", rows=[record])

    def broken():
        yield {**record, "external_id": "next", "url": "https://example.invalid/next"}
        yield {"title": "incomplete"}
        raise SourceError("http_503")

    result = ingest(db, "local", rows=broken())
    assert result["status"] == "partial" and result["changed"] == result["rejected"] == 1
    assert count(db, s.ingestion_errors) == count(db, s.rejected_records) == 1
    with db.connect() as conn:
        assert list(conn.scalars(select(s.vacancies.c.active))) == [True, True]


def test_transaction_rolls_back_after_write(db, record, monkeypatch):
    from jobradar import etl

    load_batch = etl.load_batch

    def fail_after_write(*args):
        load_batch(*args)
        raise RuntimeError("simulated after first write")

    with monkeypatch.context() as patch:
        patch.setattr(etl, "load_batch", fail_after_write)
        with pytest.raises(RuntimeError, match="simulated"):
            ingest(db, "local", rows=[record])
    assert count(db, s.vacancies) == count(db, s.vacancy_versions) == 0
    assert count(db, s.ingestion_errors) == 1
    assert ingest(db, "local", rows=[record])["changed"] == 1


def test_cross_source_duplicate_and_policy(db, record):
    ingest(
        db,
        "local",
        rows=[
            record,
            {**record, "external_id": "separate", "url": "https://example.invalid/jobs/other"},
        ],
    )
    ingest(db, "hh", rows=[{**record, "url": record["url"] + "?utm_source=somewhere"}])
    with db.connect() as conn:
        assert len(list(postgres_facts(conn, Filters(dataset="real")))) == 2
    assert count(db, s.vacancies) == 3
    assert count(db, s.vacancy_versions) == 2
    ingest(db, "local", rows=[{**record, "active": False}])
    with db.connect() as conn:
        assert {
            row["source"] for row in postgres_facts(conn, Filters(dataset="real"), active=True)
        } == {
            "hh",
            "local",
        }


def test_reservation_is_unique_even_on_timeout(db):
    calls = []

    def timeout(message):
        calls.append(message)
        raise httpx.ReadTimeout("delivery may have happened")

    with ThreadPoolExecutor(3) as pool:
        futures = [
            pool.submit(dispatch, db, "alert:1", "match", "job", sender=timeout) for _ in range(3)
        ]
    assert [f.result() for f in futures] == [False, False, False]
    assert calls == ["job"]
    with db.connect() as conn:
        assert conn.scalar(select(s.notification_history.c.status)) == "uncertain"


def test_api_persistence_filtering_and_security(db, record, monkeypatch):
    from jobradar import api

    monkeypatch.setattr(api, "engine", db)
    monkeypatch.setenv("JOBRADAR_API_TOKEN", "fixture-token")
    monkeypatch.setenv("JOBRADAR_DATASET", "real")
    ingest(
        db,
        "local",
        rows=[
            record,
            {
                **record,
                "external_id": "another",
                "title": "Data Analyst",
                "url": "https://example.invalid/another",
            },
        ],
    )
    with TestClient(api.app, base_url="http://localhost") as client:
        assert client.get("/api/ready").status_code == 200
        assert client.get("/api/profile").status_code == 401
        assert client.get("/api/profile", headers={"Host": "unexpected.invalid"}).status_code in {
            400,
            401,
        }
        client.headers.update({"Authorization": "Bearer fixture-token"})
        assert client.get("/api/health", headers={"Host": "unexpected.invalid"}).status_code == 400
        write = {"skills": ["SQL"], "role": "Data Engineer", "country": "KG"}
        assert (
            client.put(
                "/api/profile", json=write, headers={"Origin": "http://other.invalid"}
            ).status_code
            == 403
        )
        assert client.put("/api/profile", content="*" * 40_000).status_code == 413
        assert client.put("/api/profile", json=write).status_code == 200
        assert client.put("/api/profile/alerts", json={"alerts": ["digest"]}).json()["skills"] == [
            "SQL"
        ]
        assert client.get("/api/vacancies?limit=101").status_code == 422
        assert client.get("/api/analytics?start=2027-01-01&end=2026-01-01").status_code == 422
        assert client.get("/api/vacancies?q=%25").json()["total"] == 0
        result = client.get("/api/vacancies", params={"role": "Data Engineer", "limit": 1}).json()
        assert result["total"] == 1 and len(result["items"]) == 1
        job = result["items"][0]["id"]
        assert client.get(f"/api/vacancies/{job}/match").json()["geography"] == "eligible"
        assert client.put(f"/api/favorites/{job}").status_code == 204
        assert client.get("/api/vacancies?favorite=true").json()["total"] == 1
        assert client.put(f"/api/applications/{job}/plan").status_code == 204
        assert (
            client.put(
                f"/api/applications/{job}", json={"stage": "applied", "notes": "demo check"}
            ).status_code
            == 200
        )
        assert client.put(f"/api/applications/{job}/plan").status_code == 204
        assert client.get("/api/applications").json()[0]["stage"] == "applied"
        assert (
            client.put(
                "/api/saved-searches", json={"name": "Data", "filters": {"role": "Data Engineer"}}
            ).status_code
            == 200
        )
        assert len(client.get("/api/saved-searches").json()) == 1


def test_clickhouse_snapshot_matches_postgres(db, record):
    if os.getenv("TEST_CLICKHOUSE") != "1":
        pytest.skip("Set TEST_CLICKHOUSE=1 with a disposable ClickHouse database")
    if not os.environ.get("CLICKHOUSE_DB", "").endswith("_test"):
        pytest.fail("The ClickHouse test database name must end in _test")
    ingest(db, "demo", count=90)
    ingest(db, "local", rows=[record])
    sync_clickhouse(db)
    for filters in (
        Filters(),
        Filters(role="Data Analyst"),
        Filters(country="KG", salary_only=True),
        Filters(dataset="real"),
    ):
        projected, stamp = clickhouse_facts(filters)
        assert stamp is not None
        with db.connect() as conn:
            assert metrics(projected, filters) == metrics(postgres_facts(conn, filters), filters)
    sync_clickhouse(db)
    rows, _ = clickhouse_facts(Filters())
    assert len(rows) == 90


def test_cohort_and_duplicate_controls(db, record, monkeypatch):
    from jobradar import api

    monkeypatch.setattr(api, "engine", db)
    monkeypatch.delenv("HH_POLICY_APPROVED", raising=False)
    monkeypatch.delenv("REMOTIVE_ENABLED", raising=False)
    ingest(db, "demo", rows=[record])
    ingest(
        db,
        "local",
        rows=[
            record,
            {
                **record,
                "external_id": "second-id",
                "url": record["url"] + "?utm_source=demo",
            },
        ],
    )
    with TestClient(api.app, base_url="http://localhost") as client:
        for dataset, expected in (("demo", ["demo"]), ("real", ["local"])):
            value = client.get("/api/analytics", params={"dataset": dataset}).json()
            assert value["sample"] == 1 and value["sources"] == expected
        assert (
            client.get("/api/analytics", params={"dataset": "demo", "source": "local"}).json()[
                "sample"
            ]
            == 0
        )
        assert client.put("/api/settings/sources/hh", json={"enabled": True}).status_code == 409
        assert (
            client.put("/api/settings/sources/remotive", json={"enabled": True}).status_code == 200
        )
        assert client.put("/api/settings/sources/local", json={"enabled": False}).status_code == 200
        assert ingest(db, "local", path="never-read.json")["reason"] == "source_disabled"
        health = client.get("/api/data-health?limit=1").json()
        info = {item["name"]: item for item in health["sources"]}
        assert info["local"]["last_success"] and info["local"]["last_run"]["received"] == 2
        assert info["remotive"]["enabled"] and info["remotive"]["last_run"] is None
        assert not info["hh"]["available"]


def test_live_snapshot_lifecycle_and_retry_gate(db, record, monkeypatch):
    from jobradar import etl

    base = dict(record, url="https://remotive.com/remote-jobs/data/first")
    next_record = dict(base, external_id="next", url="https://remotive.com/remote-jobs/data/next")
    monkeypatch.setenv("REMOTIVE_ENABLED", "true")
    monkeypatch.setattr(etl, "external_rows", lambda _: iter([base, next_record]))
    assert ingest(db, "remotive")["changed"] == 2
    assert ingest(db, "remotive")["reason"] == "source_cooldown"

    def advance():
        with db.begin() as conn:
            conn.execute(
                update(s.ingestion_runs).values(started_at=datetime.now(UTC) - timedelta(days=1))
            )

    advance()

    def partial(_):
        yield next_record
        raise SourceError("http_429", retry_at=datetime.now(UTC) + timedelta(days=2))

    monkeypatch.setattr(etl, "external_rows", partial)
    assert ingest(db, "remotive")["status"] == "partial"
    with db.connect() as conn:
        assert sum(conn.scalars(select(s.vacancies.c.active))) == 2
    advance()
    assert ingest(db, "remotive")["reason"] == "provider_retry_after"
    with db.begin() as conn:
        conn.execute(update(s.sources).values(retry_at=None))
    monkeypatch.setattr(etl, "external_rows", lambda _: iter([next_record]))
    assert ingest(db, "remotive")["changed"] == 1
    with db.connect() as conn:
        assert sum(conn.scalars(select(s.vacancies.c.active))) == 1
    advance()
    monkeypatch.setattr(etl, "external_rows", lambda _: iter([base, next_record]))
    assert ingest(db, "remotive")["changed"] == 1
    with db.connect() as conn:
        assert sum(conn.scalars(select(s.vacancies.c.active))) == 2
