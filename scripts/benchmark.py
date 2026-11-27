"""Benchmark each input size on a clean disposable PostgreSQL database."""

import argparse
import json
import platform
from datetime import UTC, datetime
from time import perf_counter

from sqlalchemy import func, select, text

from jobradar import schema
from jobradar.analytics import Filters, metrics, postgres_facts
from jobradar.config import make_engine
from jobradar.etl import ingest

ANCHOR = datetime(2026, 1, 15, tzinfo=UTC)


def benchmark(engine, count):
    names = ", ".join(table.name for table in schema.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY"))
    start = perf_counter()
    result = ingest(engine, "demo", count=count, anchor=ANCHOR)
    elapsed = perf_counter() - start
    assert result["received"] == result["changed"] == count and not result["rejected"]
    start = perf_counter()
    replay = ingest(engine, "demo", count=count, anchor=ANCHOR)
    replay_time = perf_counter() - start
    assert replay["received"] == count and not replay["changed"]
    start = perf_counter()
    with engine.connect() as conn:
        db_count = conn.scalar(select(func.count()).select_from(schema.vacancies))
        assert (
            metrics(postgres_facts(conn, Filters()), Filters(), now=ANCHOR)["sample"]
            == db_count
            == count
        )
    analytics_time = perf_counter() - start
    return {
        "records": count,
        "ingest_sec": round(elapsed, 3),
        "records_per_sec": round(count / elapsed),
        "replay_sec": round(replay_time, 3),
        "analytics_sec": round(analytics_time, 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", nargs="*", type=int, default=[10_000, 100_000])
    args = parser.parse_args()
    if any(size < 1 for size in args.sizes):
        parser.error("sizes must be positive")
    engine = make_engine()
    if not engine.url.database or not engine.url.database.endswith("_benchmark"):
        parser.error(
            "A database name ending in _benchmark is required. Its JobRadar tables will be cleared."
        )
    print(
        json.dumps({"python": platform.python_version(), "system": platform.platform()}), flush=True
    )
    for size in args.sizes:
        print(json.dumps(benchmark(engine, size)), flush=True)


if __name__ == "__main__":
    main()
