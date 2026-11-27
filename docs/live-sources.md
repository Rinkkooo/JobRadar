# Live source operations

JobRadar uses the public APIs for local, personal, non-commercial operation. A fresh checkout starts in Demo with external sources disabled.

## Datasets and schedules

Choose **Demo** or **Live data** in the header. Vacancy lists, applications, skill gap and both analytics engines select one dataset at a time. Set `JOBRADAR_DATASET=real` in the ignored local `.env` to make Live data the default. The datasets use the same database with an explicit cohort filter.

Use **Settings → Source updates** to activate or pause a source. PostgreSQL persists the setting and checks it before Airflow or the CLI starts an ingest. A request already in progress can finish. Existing listings remain available. **Data Health** reports every source, including the latest run, last success, counts, error codes, rejection reasons and an outstanding provider retry deadline.

Airflow uses staggered half-hour ticks. In PostgreSQL a source can start a new HTTP run only after its cooldown and any longer `Retry-After` deadline. An ineligible tick skips the fetch. The scheduler checks Remotive every 30 minutes against a 12-hour cooldown, Arbeitnow against 24 hours and HeadHunter against four hours.

- **Remotive.** The public feed is delayed by 24 hours. Preserve the provider name and original listing link. The app uses up to two attempts per run, at least one minute apart when both are needed. The public feed rules restrict redistribution and use behind signup walls. [Terms](https://remotive.com/remote-jobs/api) · [API limits](https://github.com/remotive-com/remote-jobs-api)
- **Arbeitnow.** Use the public `/api/job-board-api` endpoint and preserve original attribution. The adapter processes the first response and does not follow its pagination links. The API-specific terms require a link back and allow revocation. The provider requests separate contact for commercial access. The 24-hour cooldown is a JobRadar policy. [API guidance](https://www.arbeitnow.com/blog/job-board-api) · [API-specific terms](https://www.arbeitnow.com/terms/)
- **HeadHunter.** Search is bounded by markets, configured roles and page count. An operator must supply an application token and confirm the granted scope. The adapter preserves normalized facts and original listing links. [Developer agreement](https://dev.hh.ru/admin/developer_agreement) · [OpenAPI](https://api.hh.ru/openapi/redoc)

External ingestion retains normalized facts. The app discards raw job descriptions after deriving skills. A non-empty, completely validated Remotive snapshot can mark omitted listings inactive. An incomplete extract, an empty Remotive response or a bounded feed from Arbeitnow or HeadHunter preserves the last observed active flags. Salary and candidate geography remain unknown when the provider fields cannot support a reliable interpretation.

## Register with HeadHunter

1. Sign in to the [HeadHunter developer dashboard](https://dev.hh.ru/admin) and start application registration.
2. Describe the private job search, automated read-only use of `/vacancies`, markets, stored fields, retention and attribution. Confirm that the granted scope covers these operations. [Developer agreement](https://dev.hh.ru/admin/developer_agreement)
3. Obtain an application access token. HeadHunter documents the `client_credentials` flow for the application ID and secret. The application token can be viewed in the developer dashboard after generation. [Application authorization](https://github.com/hhru/api/blob/master/docs/authorization_for_application.md) · [Token endpoint specification](https://api.hh.ru/openapi/redoc)
4. Add `HH_POLICY_APPROVED=true`, `HH_USER_AGENT=JobRadar/1.0 (your contact address)` and `HH_ACCESS_TOKEN` to the ignored local `.env`. Keep the client secret in your local secret manager. Recreate the API and Airflow with the full Compose command from the README.
5. Run `docker compose exec -T api python -m jobradar.cli check-hh-auth`. The check calls `/me` and prints the HTTP status only. Enable HeadHunter under **Settings → Source updates** after a successful check.
6. Review the next eligible run under **Data Health**. On a `401` or `403`, check the token or app scope in the developer dashboard and rotate the token if necessary.
