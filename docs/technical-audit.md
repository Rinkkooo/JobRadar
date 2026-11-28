# Technical notes

## Verified behavior

- A clean clone starts in demo mode without provider credentials. CI runs migrations, the demo Airflow DAG, and two Playwright scenarios. The browser layout passed the 420 px width check, and the backend suite passed 31 tests.
- Integration testing reproduced transaction rollback and concurrent-writer serialization, and verified that PostgreSQL and ClickHouse keep demo and live analytics separate.
- Live Airflow runs stored 117 unique vacancies in each database, separate from the 480 demo records. Remotive stored 17 of 17 fetched records and Arbeitnow stored 100 of 300. The browser check covered ten live-data pages and created and removed a test application.

## Pipeline behavior

- Imports deduplicate canonical URLs within each cohort. Partial runs publish valid records and refresh ClickHouse before Airflow reports failure. The Arbeitnow adapter accepts the five regional domains observed during the review.
- Skill Gap and Job Match use the same scoring and rounding. Local imports discard original payloads, and provider retry deadlines persist across runs.

## Limitations

- The 200 Arbeitnow rejections predate the domain fix. A full post-fix live run remains unverified. HeadHunter requires operator credentials and was checked with contract fixtures. Telegram delivery was checked with a mock sender.
- Neither live feed provided usable salary data in this snapshot. Currency conversion is unavailable, and location alone does not establish remote-work eligibility.
- Manual CLI imports require an explicit ClickHouse sync. A one-million-record run timed out after 180 seconds on 1 CPU and 2 GiB RAM. PostgreSQL rolled back the interrupted writes.
- Default Compose ports bind to loopback. See [verification](verification.md), [operations](operations.md), and [live source prerequisites](live-sources.md).
