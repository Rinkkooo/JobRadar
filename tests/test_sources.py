from datetime import UTC, datetime

import httpx
import pytest

from jobradar.sources import Requester, SourceError, demo_rows, files, hh, remotive


def test_429_retry_after():
    waits = []
    responses = iter(
        [httpx.Response(429, headers={"Retry-After": "6"}), httpx.Response(200, json={"ok": True})]
    )
    with httpx.Client(transport=httpx.MockTransport(lambda req: next(responses))) as client:
        assert Requester(client, interval=0, sleep=waits.append).get("https://example.invalid") == {
            "ok": True
        }
    assert waits == [6]


def test_server_backoff_and_timeout():
    waits = []

    def fail(request):
        raise httpx.ConnectTimeout("unavailable", request=request)

    with (
        httpx.Client(transport=httpx.MockTransport(fail)) as client,
        pytest.raises(SourceError, match="transport_unavailable"),
    ):
        Requester(client, interval=0, sleep=waits.append).get("https://example.invalid")
    assert waits == [1, 2]


def test_corrupted_response_and_partial_hh_page():
    def handler(request):
        if request.url.params["page"] == "0":
            return httpx.Response(
                200,
                json={
                    "page": 0,
                    "pages": 2,
                    "items": [
                        {
                            "id": "one",
                            "name": "Data Engineer",
                            "employer": {"name": "Example"},
                            "area": {"name": "Bishkek"},
                            "published_at": "2026-01-15T12:00:00+06:00",
                            "alternate_url": "https://hh.ru/vacancy/1",
                        }
                    ],
                },
            )
        return httpx.Response(200, text="malformed")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        rows = hh(
            Requester(client, interval=0),
            roles=["Data Engineer"],
            markets=[("KG", "48", "headhunter.kg")],
        )
        assert next(rows)["external_id"] == "one"
        with pytest.raises(SourceError, match="malformed_json"):
            next(rows)


def test_remotive_attribution_and_unknown_pay():
    row = {
        "id": 1,
        "title": "Data Analyst",
        "company_name": "Example",
        "publication_date": "2026-01-15T12:00:00",
        "candidate_required_location": "Worldwide",
        "description": "<p>SQL</p>",
        "salary": "$80K",
        "url": "https://remotive.com/remote-jobs/data/1",
    }
    response = {"jobs": [row, {**row, "url": "https://invalid.example/"}], "job-count": 2}
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    ) as client:
        good, rejected = list(remotive(Requester(client)))
    assert good["eligible_countries"] == [] and good["description"] == "SQL"
    assert good["salary"] is None and rejected.reason == "invalid_remotive_origin"


def test_seed_and_file_formats(tmp_path):
    anchor = datetime(2026, 1, 15, tzinfo=UTC)
    assert list(demo_rows(6, anchor=anchor)) == list(demo_rows(6, anchor=anchor))
    assert list(demo_rows(6, anchor=anchor)) != list(demo_rows(6, anchor=anchor, seed=12))
    csv = tmp_path / "input.csv"
    csv.write_text('external_id,skills\nabc,"[""SQL""]"\nbad,invalid\n', encoding="utf-8")
    assert list(files(csv)) == [{"external_id": "abc", "skills": ["SQL"]}, None]
    csv.rename(tmp_path / "input.json")
    (tmp_path / "input.json").write_text('{"items":[]}', encoding="utf-8")
    with pytest.raises(SourceError, match="invalid_json_root"):
        list(files(tmp_path / "input.json"))


def test_arbeitnow_first_page_attribution_and_missing_fields():
    from jobradar.domain import JobInput
    from jobradar.sources import arbeitnow

    row = {
        "slug": "job-id",
        "url": "https://www.arbeitnow.com/jobs/job-id",
        "title": "Data Engineer",
        "company_name": "Example",
        "location": "Berlin",
        "remote": True,
        "created_at": 1768478400,
        "tags": ["Python"],
        "description": "<p>SQL</p>",
    }
    result = {
        "data": [row, {**row, "url": "https://example.invalid/job-id"}],
        "links": {"next": "https://example.invalid/pagination"},
    }
    requests = []

    def handler(request):
        requests.append(str(request.url))
        return httpx.Response(200, json=result)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        item, invalid = list(arbeitnow(Requester(client)))
    job = JobInput.model_validate(item)
    assert job.country == "DE" and job.work_format == "remote"
    assert (
        job.salary is None
        and job.eligible_countries is None
        and invalid.reason == "invalid_arbeitnow_origin"
    )
    assert requests == ["https://www.arbeitnow.com/api/job-board-api"]


def test_explicit_remotive_salary_and_location():
    from jobradar.sources import remote_eligibility, remotive_salary

    pay = remotive_salary("USD 80k – 125k / year")
    assert pay == {
        "minimum": 80000,
        "maximum": 125000,
        "gross": None,
        "period": "year",
        "currency": "USD",
    }
    assert remotive_salary("$80k / year") is None
    assert remotive_salary("USD 80k – 75k / year") is None
    assert remote_eligibility("United States, Canada") == ["CA", "US"]
    assert remote_eligibility("USA Only") == ["US"]
    assert remote_eligibility("EMEA") is None


def test_retry_after_retains_provider_deadline():
    result = httpx.Response(429, headers={"Retry-After": "86400"})
    with httpx.Client(transport=httpx.MockTransport(lambda _: result)) as client:
        with pytest.raises(SourceError) as raised:
            Requester(client, attempts=1).get("https://example.invalid")
    assert (raised.value.retry_at - datetime.now(UTC)).total_seconds() > 86000


def test_regional_arbeitnow_ids_and_original_attribution():
    from jobradar.sources import arbeitnow_job

    base = dict(
        slug="same",
        title="Data Engineer",
        company_name="Example",
        location="Remote",
        remote=True,
        created_at=1768478400,
    )
    ids = set()
    for host in (
        "arbeitnow.com",
        "arbeitnow.fr",
        "arbeitnow.co.uk",
        "arbeitnow.ch",
        "arbeitnow.nl",
    ):
        url = "https://www." + host + "/jobs/ordinary"
        job = arbeitnow_job(dict(base, url=url))
        assert job["url"] == url and job.get("eligible_countries") is None
        ids.add(job["external_id"])
    assert len(ids) == 5 and "same" in ids


def test_hh_auth_probe_and_salary_mapping(monkeypatch):
    import jobradar.sources as adapters

    for key, value in {
        "HH_POLICY_APPROVED": "true",
        "HH_USER_AGENT": "JobRadar fixture",
        "HH_ACCESS_TOKEN": "fixture",
    }.items():
        monkeypatch.setenv(key, value)

    real_client = httpx.Client
    observed = []

    def handler(request):
        observed.append(
            (str(request.url), request.headers["Authorization"], request.headers["HH-User-Agent"])
        )
        return httpx.Response(200, json={"identity": "must never be returned"})

    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw)
    )
    assert adapters.check_hh_authorization() == {"status": "success", "http_status": 200}
    assert observed == [("https://api.hh.ru/me", "Bearer fixture", "JobRadar fixture")]
    job = adapters.hh_job(
        {
            "id": "one",
            "name": "Data Engineer",
            "employer": {"name": "Example"},
            "area": {"name": "Moscow"},
            "published_at": "2026-11-27T10:00:00+03:00",
            "alternate_url": "https://hh.ru/vacancy/1",
            "salary_range": {
                "from": 180000,
                "to": 260000,
                "currency": "RUR",
                "mode": {"id": "MONTH"},
                "gross": True,
            },
            "work_format": [{"id": "REMOTE"}],
            "experience": {"id": "between1And3"},
        },
        "RU",
    )
    assert job["salary"] == {
        "minimum": 180000,
        "maximum": 260000,
        "currency": "RUB",
        "period": "month",
        "gross": True,
    }
    assert job["experience_years"] == 1 and job["work_format"] == "remote"
