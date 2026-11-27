# Verification

The verification run took place on 27 November 2026 on Windows 11 with Docker Desktop and WSL2. The full stack started from a fresh local checkout with fresh volumes and default settings. Both PostgreSQL and ClickHouse returned 480 synthetic records, of which 451 were active.

| Definition of Done criterion | Observed result |
| --- | --- |
| Starts from a clean checkout | The lightweight stack and the full stack started with Compose. A separate fresh checkout repeated the full startup and passed readiness. |
| Demo works without API keys | The fresh checkout migrated and seeded 480 marked synthetic records without an environment file. |
| ETL loads and processes data automatically | Compose bootstrap and the scheduled Airflow run succeeded. A manual Airflow run also imported a local JSON fixture. |
| Replays avoid duplicates | The repeated 480-record run changed zero records. PostgreSQL integration tests covered concurrent loading, rollback and version history. |
| Airflow manages loads | The scheduled and manual demo DAG runs reached success. Tasks covered ingestion, warehouse refresh, match calculation and notifications. |
| Analytics metrics have tests | The 23 passing Python tests include quartiles, salary cohorts, coverage, missing values, skill extraction and geographic eligibility. |
| ClickHouse connects and is verified | Integration tests matched PostgreSQL metrics for three filter sets. The browser queried the ClickHouse snapshot through the API. |
| Frontend uses the backend | Two Playwright scenarios passed against the Compose API, including persisted application notes, analytics, mobile navigation, language and theme. The API also stayed reachable through Nginx after container replacement. |
| Telegram alerts are deduplicated | Concurrent dispatch attempts with the same key called the mock sender once, including after a simulated ambiguous timeout. |
| CI passes | Local workflow checks passed, including lint, migration drift, dependency audits, builds, Airflow and E2E. A hosted GitHub Actions run remains unverified. |
| Security and Git history are checked | Gitleaks reported zero leaks. Git object integrity, dependency advisories, origin checks, host validation, bearer authentication and request-size limits were checked. |
| README supports a third-party start | The documented Compose startup worked in a separate checkout. A PostgreSQL backup also restored all 480 vacancies into a disposable database. |

## Load test

The runs used PostgreSQL 16.15 and Python 3.12.16 in Docker on an Intel Core i5-12450H workstation. Each run started with empty JobRadar tables in a disposable database. The fixture used seed 42 and a fixed timestamp. The benchmark measured ingest, replay and computation of analytics over the imported records. It checked exact row counts and zero changed rows on replay. The largest completed case was 100,000 records. The million-record case exceeded this workstation's validation window given the measured ingest time. These figures describe this local run.

| Records | Initial ingest | Records per second | Unchanged replay | Analytics |
| ---: | ---: | ---: | ---: | ---: |
| 10,000 | 14.266 s | 701 | 5.371 s | 0.850 s |
| 100,000 | 661.844 s | 151 | 175.535 s | 7.711 s |

With the lightweight stack running, create a dedicated benchmark database and run the benchmark from the repository root.

```console
docker compose exec -T db createdb -U jobradar jobradar_benchmark
docker compose run -T --no-deps --rm -v "${PWD}/scripts:/srv/jobradar/scripts:ro" -e POSTGRES_DB=jobradar_benchmark api sh -ec 'alembic upgrade head && python -m scripts.benchmark 10000 100000'
```
