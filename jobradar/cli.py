import argparse
import json
import logging
from datetime import UTC, datetime

from jobradar.analytics import Filters, postgres_facts, sync_clickhouse
from jobradar.config import make_engine
from jobradar.etl import ingest
from jobradar.notifications import notify
from jobradar.personal import get_profile, skill_gap
from jobradar.sources import POLICIES, SourceError, check_hh_authorization


def main():
    parser = argparse.ArgumentParser(description="JobRadar pipeline operations")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("ingest")
    load.add_argument("source", choices=POLICIES)
    load.add_argument("--path")
    load.add_argument("--count", type=int, default=480)
    load.add_argument("--seed", type=int, default=42)
    load.add_argument("--anchor", type=lambda s: datetime.fromisoformat(s).astimezone(UTC))
    commands.add_parser("bootstrap")
    commands.add_parser("sync")
    commands.add_parser("match").add_argument("--dataset", choices=("demo", "real"))
    commands.add_parser("notify")
    commands.add_parser("check-hh-auth")
    args = parser.parse_args()
    if args.command == "ingest" and args.source == "local" and not args.path:
        parser.error("local ingestion requires --path")
    # HTTP client logging can include authorization-bearing Telegram URLs.
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    engine = make_engine()
    if args.command == "ingest":
        result = ingest(
            engine,
            args.source,
            path=args.path,
            count=args.count,
            seed=args.seed,
            anchor=args.anchor,
        )
    elif args.command == "sync":
        result = {"refreshed_at": sync_clickhouse(engine).isoformat()}
    elif args.command == "match":
        # The scheduler records counts for monitoring without exporting profile data to Airflow.
        with engine.connect() as conn:
            profile = get_profile(conn)
            candidates = postgres_facts(
                conn, Filters(role=profile.role or None, dataset=args.dataset), active=True
            )
            summary = skill_gap(candidates, profile)
        result = {key: summary[key] for key in ("sample", "eligible", "baseline")}
    elif args.command == "notify":
        result = {"sent": notify(engine)}
    elif args.command == "check-hh-auth":
        try:
            result = check_hh_authorization()
        except SourceError as exc:
            result = {"status": "failed", "error": exc.code}
    else:
        result = ingest(engine, "demo")
    print(json.dumps(result))
    if result.get("status") == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
