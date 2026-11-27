# Source policies and operations

| Source | Activation and handling |
| --- | --- |
| Synthetic fixture | Enabled on a clean checkout. Deterministic records and labels. |
| Local CSV / JSON | Manual CLI or Airflow run with authorised data. New imports keep normalized change history. |
| HeadHunter | Disabled until you have the app registration and permission for your use. Set `HH_POLICY_APPROVED=true`, `HH_USER_AGENT` and `HH_ACCESS_TOKEN` only after that review. The adapter retains normalized current listings and links. Its bounded searches cover configured roles in RU, KG and KZ. [API specification](https://api.hh.ru/openapi/redoc) · [registration portal](https://dev.hh.ru/) · [site terms](https://hh.ru/article/32801) |
| Remotive | Activate in Settings for local use. Original links and normalized facts are retained. [Terms and limits](https://github.com/remotive-com/remote-jobs-api) |
| Arbeitnow | Activate in Settings for personal non-commercial use. JobRadar makes one bounded request per eligible daily run. [API](https://www.arbeitnow.com/blog/job-board-api) · [terms](https://www.arbeitnow.com/terms/) |

See [live source operations](live-sources.md) for data retention, cooldowns, attribution, deactivation rules and HeadHunter registration. Source runs are serialized in PostgreSQL, including manual invocations.

## Telegram

Set `TELEGRAM_ENABLED=true`, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` locally, then choose subscriptions on **Notifications**. Job alerts query the live cohort and send generic vacancy IDs. The pipeline supports new matches, daily digests, salary-threshold alerts and pipeline errors. A committed unique reservation precedes Telegram I/O. Ambiguous deliveries remain flagged for inspection and automatic delivery stays at-most-once. Tests inject an in-memory sender and use mock HTTP responses.

## Backup and restore

PostgreSQL contains the authoritative jobs, profiles, history and delivery reservations. Run these commands from the workspace root. They create the binary archive inside the container, then copy it without PowerShell redirection.

```console
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/jobradar.dump'
docker compose cp db:/tmp/jobradar.dump ./jobradar.dump
```

Restore into an empty database. The commands below use a separate target to preserve the current database.

```console
docker compose cp ./jobradar.dump db:/tmp/jobradar.dump
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" jobradar_restored'
docker compose exec -T db sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d jobradar_restored /tmp/jobradar.dump'
```

Stop application services before switching the configured database to the restored target. To rebuild the warehouse, use `docker compose -f compose.yaml -f compose.full.yaml run --rm warehouse-bootstrap`. Airflow task metadata lives in its own named volume. Back up that volume separately while Airflow is stopped if you need scheduler history.

## Deployment boundaries

The stack is a single-user, loopback development deployment. Airflow Standalone uses SQLite metadata and generated authentication. For network deployment, configure TLS and an authentication boundary. Set `JOBRADAR_API_TOKEN` and `JOBRADAR_ALLOWED_HOSTS` for the intended hostname. The web app accepts a token for the current tab under Settings. Keep secrets in environment configuration, and protect backups with the same access controls as PostgreSQL.

Useful diagnostics include `docker compose ps -a`, `docker compose logs bootstrap api` and `docker compose -f compose.yaml -f compose.full.yaml logs airflow clickhouse`. API liveness and storage readiness are separate.
