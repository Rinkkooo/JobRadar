# Architecture and metric definitions

```mermaid
flowchart LR
  Demo[Seeded fixture]
  Local[CSV / JSON]
  Live[Opt-in external APIs]
  Demo --> ETL
  Local --> ETL
  Live --> ETL
  Airflow --> ETL[Validate, normalize and load]
  ETL --> PG[(PostgreSQL)]
  Airflow --> Refresh[Publish snapshot]
  PG --> Refresh --> CH[(ClickHouse)]
  PG --> API[FastAPI]
  CH --> API
  API --> Web[React and ECharts]
  PG --> Alert[Match and reserve]
  Airflow --> Alert --> Telegram
```

The application is a modular Python service with SQLAlchemy Core and a single PostgreSQL source of truth. The same functions are callable from CLI, Compose bootstrap and Airflow. Airflow runs one transaction-aware ingestion task followed by warehouse refresh, profile matching and notifications. Holding the transaction in one task keeps raw source responses in the writer and gives it a clear rollback boundary. Only small run summaries enter XCom.

```mermaid
erDiagram
  SOURCES ||--|| SOURCE_POLICIES : governs
  SOURCES ||--o{ INGESTION_RUNS : records
  SOURCES ||--o{ VACANCIES : publishes
  INGESTION_RUNS ||--o{ INGESTION_ERRORS : has
  INGESTION_RUNS ||--o{ REJECTED_RECORDS : quarantines
  EMPLOYERS ||--o{ VACANCIES : offers
  LOCATIONS ||--o{ VACANCIES : locates
  VACANCIES o|--o{ VACANCIES : canonical
  VACANCIES ||--o{ VACANCY_VERSIONS : observes
  VACANCIES ||--o| SALARY_OBSERVATIONS : quotes
  EXCHANGE_RATES o|--o{ SALARY_OBSERVATIONS : contextualizes
  VACANCIES ||--o{ VACANCY_SKILLS : requires
  SKILLS ||--o{ VACANCY_SKILLS : records
  SKILLS ||--o{ SKILL_ALIASES : defines
  SKILLS ||--o{ USER_SKILLS : records
  USER_PROFILES ||--o{ USER_SKILLS : has
  USER_PROFILES ||--o{ SAVED_SEARCHES : owns
  USER_PROFILES ||--o{ FAVORITES : owns
  USER_PROFILES ||--o{ APPLICATIONS : tracks
  VACANCIES ||--o{ FAVORITES : saved
  VACANCIES ||--o{ APPLICATIONS : targeted
```

`notification_history` keeps durable delivery reservations for the workspace-wide Telegram destination. Internal generated keys join dimensions. `(source_id, external_id)` enforces the upstream identity. A separate exact canonical URL match links postings across sources with the same synthetic status. Records remain separate, active postings take precedence, and same-title jobs with different links remain independent. Analytics and the vacancy search use canonical records. Source-scoped cohorts consequently use the canonical copy's origin.

Each run claims a PostgreSQL session advisory lock, records a run and processes validated records in batches. Source failures publish the valid prefix and log the outcome. Write failures roll back the load and record the failure separately. Unchanged normalized records update last-seen time without creating another version. The warehouse reads a single PostgreSQL statement snapshot, stages rows and exchanges ClickHouse tables atomically. It retains the previous table when a stage fails. Warehouse snapshots can lag until a DAG or manual sync publishes the next version.

## Metrics

Every analytics response returns source names, applied filters, observed dates, cohort size, a synthetic flag and warehouse information. Publication dates use UTC. The UI exposes the filter values and cohort provenance alongside charts.

| Metric | Definition |
| --- | --- |
| Sample | Canonical postings matching the requested filters, including explicitly inactive records |
| Active vacancies | Sample records currently flagged active by a source or local import |
| New postings | Sample records published within the inclusive requested range, defaulting to the trailing 30 UTC calendar days |
| Publication activity | Count of sample records by UTC publication day |
| Salary quartiles | Linear Q1, median, Q3 of range midpoints or the one known bound, among active postings. Grouped by currency, pay period and tax basis, optionally by role |
| Skill frequency | Count of active postings containing the canonical skill once |
| Remote share | Known remote postings divided by active postings with a known work format |
| Experience, employers, regions, roles | Counts over active postings by dimension |
| Coverage | Active postings with a known value for each field, with active sample size as denominator |

The currency rate table holds dated rate provenance for a future conversion workflow. The current analytics and matcher keep native currencies. Dates reflect imported records or clearly labelled synthetic fixtures. The observed sample may vary by adapter query and publication window.

Match scores add weighted evidence on a 0–100 scale. The response includes known weight, each factor, matched and missing skills, and separate geography eligibility. An unknown factor contributes neither evidence nor known weight. Job Match describes requirement alignment. Skill Gap counts observed eligible jobs that would cross the configured threshold if one missing skill were added.
