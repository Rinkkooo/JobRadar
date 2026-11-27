# JobRadar engineering audit

The November 2026 review used isolated Docker Compose stacks, disposable
PostgreSQL and ClickHouse databases, and a separate browser run against live
data. See the [verification commands](verification.md) and the
[architecture notes](architecture.md).

## Verified behavior

- A clean clone starts in demo mode without provider credentials. CI runs
  migrations, the demo Airflow DAG and two Playwright scenarios. The mobile
  layout passes the existing 420 px width check. The backend suite passed 31 tests.
- Integration tests use real PostgreSQL and ClickHouse. The review reproduced
  transaction rollback and concurrent writer serialization, and verified that
  both stores keep demo and live analytics separate.
- The live Airflow runs published 117 unique vacancies in both stores. The demo
  cohort remained separate at 480 records. A browser run opened all ten live-data
  pages and created and removed a test application.

| Source | Fetched | Stored | Rejected |
| --- | ---: | ---: | ---: |
| Remotive | 17 | 17 | 0 |
| Arbeitnow | 300 | 100 | 200 |

## Fixes verified

- [ETL and analytics](../jobradar/etl.py) now deduplicate canonical URLs within
  each cohort. Partial imports publish valid records and refresh ClickHouse before
  [Airflow](../dags/jobradar.py) marks the run failed.
- The [Arbeitnow adapter](../jobradar/sources.py) accepts the five regional domains
  observed during the audit. A regression test covers regional IDs and links.
- Skill Gap uses the same scoring and rounding as Job Match. Local file imports
  no longer retain original payloads, and provider retry deadlines survive ETL runs.

## Limits

- The 200 Arbeitnow rejects predate the regional-domain fix. Its full live rerun
  remains unverified. HeadHunter requires operator credentials and was tested
  with contract fixtures. Telegram delivery was tested with a mock sender.
- Neither live feed returned a usable salary in this snapshot. Salary analysis
  depends on source coverage. Currency conversion is unimplemented, and a vacancy
  location alone does not establish remote-work eligibility.
- ClickHouse is a separately published snapshot. A manual CLI import requires
  an explicit sync. The million-record run timed out at 180 seconds with one CPU
  and 2 GiB of RAM. PostgreSQL rolled back the interrupted writes.
- The default Compose deployment is intended for loopback. See
  [operations](operations.md) and [live-source prerequisites](live-sources.md).
