# JobRadar

![CI](https://github.com/Rinkkooo/JobRadar/actions/workflows/ci.yml/badge.svg)

JobRadar is a personal workspace for collecting job postings, analysing a defined sample, and tracking applications. It covers configurable data and engineering roles in Russia, Kyrgyzstan, Kazakhstan, and the international remote market.

![JobRadar overview running against the synthetic dataset](docs/screenshots/overview.png)

The [dark-theme vacancy search](docs/screenshots/vacancies-dark.png) shows the role filter, salary provenance and application actions.

## Project highlights

- Python ETL with source adapters, data validation, replay-safe ingestion and vacancy history.
- PostgreSQL for operational data and ClickHouse for analytical snapshots, orchestrated by Airflow in the full stack.
- FastAPI and React/TypeScript workspace with salary analytics, explainable matching and application tracking.
- Reproducible synthetic dataset, integration tests, browser tests and documented benchmarks.

This is a local, personal-use project, not a hosted multi-user service. Live feeds are restricted by provider policies; HeadHunter requires approved credentials. Salary coverage depends on the source, and currency conversion is not implemented. See the [technical audit](docs/technical-audit.md) for verified limitations.

## Quick start

Use Docker Desktop with Linux containers on Windows 11 / WSL2, or Docker Engine with the Compose plugin on Linux. Run from the repository root.

```console
docker compose up --build -d --wait
```

Open [JobRadar](http://localhost:8090) or the [API reference](http://localhost:8090/api/redoc). The bootstrap service applies Alembic migrations and loads 480 synthetic records with seed 42. No account, API key, or manual import is required. The browser uses the same FastAPI service and PostgreSQL database as the ETL.

For the local stack with Airflow and ClickHouse:

```console
docker compose -f compose.yaml -f compose.full.yaml up --build -d --wait --wait-timeout 360
docker compose -f compose.yaml -f compose.full.yaml exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated
```

Open [Airflow](http://localhost:8091) and sign in with the generated admin credentials. Choose ClickHouse under **Settings → Analytics engine** to query the latest warehouse snapshot. The lightweight stack uses live PostgreSQL analytics and omits these two services.

Compose binds only the web interface and Airflow to the host loopback. Copy `.env.example` to `.env` to override ports, occupations, and integrations. Set `DEMO_ENABLED=false` before starting an empty workspace for your own data. The bootstrap writes demo fixtures once per vacancy identity and subsequent runs retain the first synthetic publication anchor.

```console
docker compose ps -a
docker compose logs bootstrap api
docker compose down
```

The last command stops containers and preserves data volumes.

## Live sources

Use the full stack and enable Remotive or Arbeitnow in **Settings → Source updates**. Switch the dataset selector to **Live data** and check the latest run in **Data Health**. See [source operations and HeadHunter registration](docs/live-sources.md) and the [independent technical audit](docs/technical-audit.md).

## Import local data

Place a file you have permission to store in `imports/`, then run the one-off load from the API container.

```console
docker compose exec api python -m jobradar.cli ingest local --path /imports/jobs.json
```

In Airflow the equivalent is the manual `jobradar_local` DAG, with run configuration `{"file":"jobs.json"}`. It publishes ClickHouse and handles configured alerts after loading.

JSON accepts an array of canonical records. CSV uses the same field names and JSON values in cells for `salary`, `skills`, and `eligible_countries`. Use a stable, unique `external_id` across your local imports. Timestamps require a timezone. An empty eligibility array is an explicit worldwide posting. An omitted array represents unknown eligibility.

```json
[
  {
    "external_id": "myfeed-001",
    "title": "Data Engineer",
    "employer": "Example Analytics",
    "url": "https://example.invalid/jobs/myfeed-001",
    "published_at": "2026-11-26T12:00:00+06:00",
    "country": "KG",
    "region": "Bishkek",
    "work_format": "remote",
    "eligible_countries": ["KG"],
    "experience_years": 2,
    "skills": ["SQL", "Airflow"],
    "salary": {"minimum": 90000, "currency": "KGS", "period": "month", "gross": true}
  }
]
```

## Architecture and operation

See [architecture, data model and metrics](docs/architecture.md), [source policies and operations](docs/operations.md), and [verification and benchmarks](docs/verification.md). API routes live under `/api`. Use [OpenAPI JSON](http://localhost:8090/api/openapi.json) for programmatic discovery.

| Workflow | Endpoint |
| --- | --- |
| Vacancy search and paging | `GET /api/vacancies` |
| PostgreSQL / ClickHouse analytics | `GET /api/analytics?warehouse=postgres` |
| Profile and explainable matching | `GET/PUT /api/profile`, `GET /api/vacancies/{id}/match` |
| Skill gap | `GET /api/skill-gap` |
| Favorites, saved searches and applications | `/api/favorites/{id}`, `/api/saved-searches`, `/api/applications` |
| Pipeline and notification history | `GET /api/data-health`, `GET /api/notifications` |
| Liveness and storage readiness | `GET /api/health`, `GET /api/ready` |

## Development

Python 3.12 and Node.js 24 are the development targets. Install the Python lock with `python -m pip install -r requirements-dev.lock`. Install the frontend lock with `npm ci --prefix frontend`.

```console
ruff check .
ruff format --check .
pytest -q
npm --prefix frontend run build
```

Integration tests use disposable databases. Set `TEST_DATABASE_URL` to PostgreSQL with a database name ending in `_test`. For warehouse parity also set `TEST_CLICKHOUSE=1`, configure `CLICKHOUSE_HOST`, `CLICKHOUSE_PORT`, `CLICKHOUSE_USER`, `CLICKHOUSE_PASSWORD`, and use a ClickHouse database name ending in `_test`. Start the Compose app, install Playwright Chromium with `npx playwright install chromium` from `frontend/`, then run `npm --prefix frontend run test:e2e`.

The GitHub Actions workflow lints Python, checks migration drift, exercises PostgreSQL and ClickHouse, checks dependencies, builds TypeScript and Docker, runs the Airflow DAG, and drives the real browser workflow.
