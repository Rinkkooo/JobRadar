"""Source contracts and application-level request limits."""

import csv
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from functools import partial
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from random import Random
from urllib.parse import urlsplit

import httpx

from jobradar.config import configured_roles


@dataclass(frozen=True)
class Policy:
    synthetic: bool = False
    history: bool = False
    raw: bool = False
    reference: str | None = None
    cooldown_hours: int = 0


POLICIES = {
    "demo": Policy(True, True, True),
    "local": Policy(history=True),
    "hh": Policy(reference="https://api.hh.ru/openapi/redoc", cooldown_hours=4),
    "remotive": Policy(reference="https://remotive.com/remote-jobs/api", cooldown_hours=12),
    "arbeitnow": Policy(reference="https://www.arbeitnow.com/terms/#11-api", cooldown_hours=24),
}


def available(source):
    # The browser can toggle an approved integration, but cannot grant access or set credentials.
    return source != "hh" or (
        os.getenv("HH_POLICY_APPROVED") == "true"
        and bool(os.getenv("HH_USER_AGENT"))
        and bool(os.getenv("HH_ACCESS_TOKEN"))
    )


def enabled(source, override=None):
    defaults = {
        "demo": ("DEMO_ENABLED", "true"),
        "local": ("LOCAL_ENABLED", "true"),
        "remotive": ("REMOTIVE_ENABLED", "false"),
        "arbeitnow": ("ARBEITNOW_ENABLED", "false"),
        "hh": ("HH_ENABLED", "false"),
    }
    env, fallback = defaults[source]
    return available(source) and (
        override if override is not None else os.getenv(env, fallback) == "true"
    )


class SourceError(Exception):
    def __init__(self, code, *, retry_at=None):
        self.code = code
        self.retry_at = retry_at
        super().__init__(code)


def demo_rows(count=480, *, seed=42, anchor=None):
    """Freeze anchor for benchmarks. Default to today's UTC midnight for a fresh checkout."""
    random = Random(seed)
    anchor = anchor or datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    roles = configured_roles()
    markets = [
        ("RU", "Moscow", "RUB", 145000),
        ("KG", "Bishkek", "KGS", 95000),
        ("KZ", "Almaty", "KZT", 650000),
        (None, "International", "USD", 85000),
    ]
    skills = [
        ["SQL", "Python", "Excel", "Tableau"],
        ["SQL", "Python", "Airflow", "ClickHouse"],
        ["Power BI", "SQL", "Excel", "Tableau"],
        ["dbt", "SQL", "PostgreSQL", "Git"],
        ["Python", "Polars", "Airflow", "Docker"],
        ["Python", "FastAPI", "PostgreSQL", "Git"],
        ["Docker", "Kubernetes", "Terraform", "Linux"],
        ["Airflow", "SQL", "Spark", "Python"],
    ]
    employers = [
        "Northstar Labs",
        "Meridian Works",
        "Juniper Systems",
        "Atlas Metrics",
        "Sundial Studio",
        "Bluehaven Analytics",
        "Cedar Signal",
        "Orbit Foundry",
    ]
    for index in range(count):
        # Generate the same underlying vacancy for the same ID, including its publication date.
        published = anchor - timedelta(days=index % 90, hours=index % 20)
        country, region, currency, base = random.choice(markets)
        role_index = random.randrange(len(roles))
        level, years = random.choice([("Junior", 0), ("Middle", 2), ("Senior", 4), ("Lead", 6)])
        employer = random.choice(employers)
        minimum = round(base * random.uniform(0.55, 1.45) / 100) * 100
        yield {
            "external_id": f"demo-{index + 1}",
            "title": f"{level} {roles[role_index]}",
            "employer": employer,
            "url": f"https://example.invalid/jobs/{index + 1}",
            "published_at": published.isoformat(),
            "country": country,
            "region": region,
            "eligible_countries": [country] if country else [],
            "work_format": random.choice(["remote", "remote", "hybrid", "onsite"])
            if country
            else "remote",
            "experience_years": years,
            "english": "B2" if not country else None,
            "skills": random.sample(skills[role_index % len(skills)], 3),
            "salary": {
                "minimum": minimum,
                "maximum": round(minimum * 1.25),
                "currency": currency,
                "period": "month" if country else "year",
                "gross": True,
            }
            if random.random() > 0.26
            else None,
            "active": index % 17 != 0,
        }


def files(path):
    path = Path(path)
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, list):
            raise SourceError("invalid_json_root")
        yield from data
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                try:
                    record = {key: value for key, value in row.items() if key and value != ""}
                    for key in ("skills", "eligible_countries", "salary"):
                        if key in record:
                            record[key] = json.loads(record[key])
                    yield record
                except ValueError:
                    yield None  # Keep processing other rows and quarantine this row.
    else:
        raise SourceError("unsupported_file")


class Requester:
    def __init__(self, client, *, interval=1, attempts=3, sleep=time.sleep, clock=time.monotonic):
        self.client, self.interval, self.attempts = client, interval, attempts
        self.sleep, self.clock, self.last = sleep, clock, None

    def get(self, url, **kwargs):
        for attempt in range(self.attempts):
            if self.last is not None:
                delay = self.interval - (self.clock() - self.last)
                if delay > 0:
                    self.sleep(delay)
            self.last = self.clock()
            try:
                response = self.client.get(url, **kwargs)
            except httpx.TransportError:
                code, retry_after = "transport_unavailable", None
            else:
                if response.is_success:
                    try:
                        return response.json()
                    except ValueError as exc:
                        raise SourceError("malformed_json") from exc
                code = f"http_{response.status_code}"
                retry_after = response.headers.get("Retry-After")
                if response.status_code != 429 and response.status_code not in (500, 502, 503, 504):
                    raise SourceError(code)
            wait = retry_seconds(retry_after)
            if attempt + 1 == self.attempts:
                break
            delay = max(2**attempt, wait)
            if delay > 300:
                # Yield to the next scheduled run instead of retrying ahead of the server's window.
                break
            self.sleep(delay)
        retry_at = datetime.now(UTC) + timedelta(seconds=wait) if wait else None
        raise SourceError(code, retry_at=retry_at)


def retry_seconds(header):
    if not header:
        return 0
    try:
        return min(3153600000, max(0, int(header)))
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(value):
    parser = PlainText()
    parser.feed(value or "")
    return " ".join(parser.parts)[:250_000]


def items(payload, key):
    if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
        raise SourceError("invalid_response_shape")
    return payload[key]


@dataclass(frozen=True)
class RejectedSourceRecord:
    reason: str


def mapped(rows, mapper):
    for row in rows:
        try:
            yield mapper(row)
        except SourceError as exc:
            yield RejectedSourceRecord(exc.code)
        except (KeyError, ValueError, TypeError, AttributeError, OSError, OverflowError) as exc:
            yield RejectedSourceRecord(f"adapter_{type(exc).__name__}")


def hh(request, *, roles=None, markets=None, max_pages=5):
    # HH exposes separate national domains; use only known area IDs and a bounded search window.
    markets = markets or (
        ("RU", "113", "hh.ru"),
        ("KG", "48", "headhunter.kg"),
        ("KZ", "40", "hh.kz"),
    )
    truncated = False
    for country, area, host in markets:
        for role in roles or configured_roles():
            for page in range(max_pages):
                payload = request.get(
                    "https://api.hh.ru/vacancies",
                    params={
                        "text": role,
                        "area": area,
                        "host": host,
                        "page": page,
                        "per_page": 100,
                        "order_by": "publication_time",
                        "period": 7,
                    },
                )
                rows = items(payload, "items")
                pages = payload.get("pages")
                if type(pages) is not int or pages < 0 or payload.get("page", page) != page:
                    raise SourceError("invalid_pagination")
                if not rows and page < pages:
                    raise SourceError("incomplete_page")
                yield from mapped(rows, partial(hh_job, country=country))
                if page + 1 >= pages:
                    break
            else:
                # A bounded extract can still be loaded. Absence there never closes records.
                # Continue other role and market queries before reporting truncation.
                truncated = True
    if truncated:
        raise SourceError("search_window_truncated")


def hh_job(row, country):
    salary = row.get("salary_range") or row.get("salary")
    formats = {item["id"] for item in (row.get("work_format") or [])}
    schedule = (row.get("schedule") or {}).get("id")
    work = {"REMOTE": "remote", "HYBRID": "hybrid", "ON_SITE": "onsite"}
    work_format = work.get(next(iter(formats), ""), "unknown") if len(formats) <= 1 else "unknown"
    if not formats and schedule == "remote":
        work_format = "remote"
    experience = {"noExperience": 0, "between1And3": 1, "between3And6": 3, "moreThan6": 7}
    return {
        "external_id": str(row["id"]),
        "title": row["name"],
        "employer": row["employer"]["name"],
        "employer_ref": str(row["employer"]["id"]) if row["employer"].get("id") else None,
        "region": row["area"]["name"],
        "country": country,
        "url": row["alternate_url"],
        "published_at": row["published_at"],
        "active": not row.get("archived", False),
        "work_format": work_format,
        "experience_years": experience.get((row.get("experience") or {}).get("id")),
        "description": plain_text(
            " ".join(v for v in (row.get("snippet") or {}).values() if isinstance(v, str))
        ),
        "salary": {
            "minimum": salary.get("from"),
            "maximum": salary.get("to"),
            "currency": {"RUR": "RUB", "BYR": "BYN"}.get(salary["currency"], salary["currency"]),
            # Legacy HH monthly salary is distinct from the salary_range object with explicit mode.
            "period": {
                "MONTH": "month",
                "HOUR": "hour",
                "DAY": "day",
                "WEEK": "week",
                "YEAR": "year",
            }.get((salary.get("mode") or {}).get("id"), "unknown")
            if row.get("salary_range")
            else "month",
            "gross": salary.get("gross"),
        }
        if salary and (salary.get("from") is not None or salary.get("to") is not None)
        else None,
    }


def remotive(request):
    payload = request.get("https://remotive.com/api/remote-jobs")
    rows = items(payload, "jobs")
    if payload.get("job-count") != len(rows):
        raise SourceError("invalid_job_count")
    yield from mapped(rows, remotive_job)


COUNTRY_NAMES = {
    "united states": "US",
    "usa": "US",
    "us": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "canada": "CA",
    "germany": "DE",
    "france": "FR",
    "india": "IN",
    "brazil": "BR",
    "australia": "AU",
    "spain": "ES",
    "poland": "PL",
    "kazakhstan": "KZ",
    "kyrgyzstan": "KG",
    "russia": "RU",
    "netherlands": "NL",
    "portugal": "PT",
    "mexico": "MX",
    "colombia": "CO",
    "argentina": "AR",
    "philippines": "PH",
}


def remote_eligibility(region):
    label = region.strip().casefold().removesuffix(" only")
    if label in {"worldwide", "anywhere"}:
        return []
    parts = [part.strip() for part in label.split(",")]
    if parts and all(part in COUNTRY_NAMES for part in parts):
        return sorted({COUNTRY_NAMES[part] for part in parts})
    return None


# Retain only ranges with an explicit ISO currency and pay period.
AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k)?"
PAY = re.compile(
    rf"\s*(USD|EUR|GBP|CAD|AUD)\s*{AMOUNT}(?:\s*[-–]\s*{AMOUNT})?"
    r"\s*(?:/|per\s+)\s*(hour|day|week|month|year)\s*(gross|net)?\s*",
    re.I,
)


def remotive_salary(value):
    match = PAY.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    currency, minimum, min_k, maximum, max_k, period, basis = match.groups()
    # Omitted suffixes in mixed ranges are ambiguous, such as 80–100k.
    if maximum and bool(min_k) != bool(max_k):
        return None
    low = Decimal(minimum.replace(",", "")) * (1000 if min_k else 1)
    high = Decimal(maximum.replace(",", "")) * (1000 if max_k else 1) if maximum else None
    if high is not None and high < low:
        return None
    return {
        "minimum": low,
        "maximum": high,
        "currency": currency.upper(),
        "period": period.lower(),
        "gross": basis.lower() == "gross" if basis else None,
    }


def remotive_job(row):
    url = urlsplit(row["url"])
    if url.scheme != "https" or url.hostname not in {"remotive.com", "www.remotive.com"}:
        raise SourceError("invalid_remotive_origin")
    value = datetime.fromisoformat(row["publication_date"])
    region = row.get("candidate_required_location") or ""
    return {
        "external_id": str(row["id"]),
        "title": row["title"],
        "employer": row["company_name"],
        "url": row["url"],
        "published_at": (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat(),
        "region": region,
        "eligible_countries": remote_eligibility(region),
        "work_format": "remote",
        "description": plain_text(row.get("description")),
        "salary": remotive_salary(row.get("salary")),
    }


ARBEITNOW_HOSTS = {
    "arbeitnow.com",
    "arbeitnow.co.uk",
    "arbeitnow.fr",
    "arbeitnow.ch",
    "arbeitnow.nl",
}


def arbeitnow_job(row):
    url = urlsplit(row["url"])
    host = (url.hostname or "").removeprefix("www.")
    if url.scheme != "https" or host not in ARBEITNOW_HOSTS or url.port not in (None, 443):
        raise SourceError("invalid_arbeitnow_origin")
    if type(row["remote"]) is not bool or type(row["created_at"]) is not int:
        raise SourceError("invalid_arbeitnow_format_or_timestamp")
    region = row.get("location") or ""
    geography = COUNTRY_NAMES.get(region.casefold())
    if region.casefold() in {
        "berlin",
        "hamburg",
        "munich",
        "münchen",
        "frankfurt",
        "cologne",
        "köln",
        "stuttgart",
        "düsseldorf",
        "leipzig",
        "bremen",
    }:
        geography = "DE"
    slug = row["slug"]
    if not isinstance(slug, str) or not slug.strip():
        raise SourceError("invalid_arbeitnow_slug")
    # Preserve already imported German identities. Regional domains can reuse a slug.
    identity = slug if host == "arbeitnow.com" else f"{host}:{sha256(slug.encode()).hexdigest()}"
    return {
        "external_id": identity,
        "title": row["title"],
        "employer": row["company_name"],
        "url": row["url"],
        "published_at": datetime.fromtimestamp(row["created_at"], UTC),
        "region": region,
        "country": geography,
        # A remote flag describes the arrangement. It supplies no verified candidate eligibility.
        "work_format": "remote" if row["remote"] else "unknown",
        "description": plain_text(row.get("description")),
        "skills": row.get("tags") or [],
    }


def arbeitnow(request):
    # The rolling first page is a bounded cohort. Never infer closure from it.
    payload = request.get("https://www.arbeitnow.com/api/job-board-api")
    yield from mapped(items(payload, "data"), arbeitnow_job)


def hh_headers():
    if not available("hh"):
        raise SourceError("hh_registration_and_policy_required")
    return {
        "HH-User-Agent": os.environ["HH_USER_AGENT"],
        "Authorization": f"Bearer {os.environ['HH_ACCESS_TOKEN']}",
    }


def check_hh_authorization():
    # Check the application token without persisting or logging the identity response.
    headers = hh_headers()
    with httpx.Client(timeout=10, headers=headers, trust_env=False) as client:
        try:
            response = client.get("https://api.hh.ru/me")
        except httpx.TransportError as exc:
            raise SourceError("transport_unavailable") from exc
    if not response.is_success:
        raise SourceError(f"http_{response.status_code}")
    return {"status": "success", "http_status": response.status_code}


def external_rows(source):
    headers = hh_headers() if source == "hh" else {}
    adapters = {"hh": hh, "remotive": remotive, "arbeitnow": arbeitnow}
    with httpx.Client(
        timeout=httpx.Timeout(20, connect=5), headers=headers, trust_env=False
    ) as client:
        request = Requester(
            client,
            interval=1 if source == "hh" else 60,
            attempts={"hh": 3, "remotive": 2, "arbeitnow": 1}[source],
        )
        yield from adapters[source](request)
