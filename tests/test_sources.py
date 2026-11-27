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
    assert "salary" not in good and rejected is None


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
