# Technical notes

## Verified behavior

- A clean clone starts in demo mode without provider credentials. CI runs migrations, the demo Airflow DAG, and two Playwright scenarios; the backend suite passed 31 tests, including the 420 px mobile layout check.
- PostgreSQL and ClickHouse integration tests verified transaction rollback, concurrent-writer serialization, and separation of demo and live analytics.
- A live Airflow run stored 117 unique vacancies in both databases; the demo cohort remained separate at 480 records. The browser check opened all ten live-data pages and created then removed a test application.
- In that run, Remotive stored 17 of 17 fetched jobs. Arbeitnow stored 100 of 300; its 200 rejected records predate the regional-domain fix.

## Operational limits

- A full Arbeitnow live rerun after the regional-domain fix remains unverified. HeadHunter needs operator credentials and was tested with contract fixtures; Telegram delivery used a mock sender.
- Neither live feed provided usable salary data in this snapshot. Currency conversion is not implemented, and a location alone does not establish remote-work eligibility.
- ClickHouse is a separately published snapshot, so manual CLI imports require an explicit sync. A one-million-record run timed out at 180 seconds on 1 CPU / 2 GiB RAM; PostgreSQL rolled back the interrupted writes.
- The default Compose deployment is loopback-only. See [operations](operations.md) and [live-source prerequisites](live-sources.md).
