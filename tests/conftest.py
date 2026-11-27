import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from jobradar import schema

ANCHOR = datetime(2026, 1, 15, tzinfo=UTC)


@pytest.fixture(scope="session")
def integration_db():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a dedicated disposable PostgreSQL database")
    engine = create_engine(url)
    # Test commands explicitly target a separate database ending in _test.
    if not engine.url.database or not engine.url.database.endswith("_test"):
        pytest.fail("The test database name must end in _test")
    patch = pytest.MonkeyPatch()
    patch.setenv("DATABASE_URL", url)
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.upgrade(config, "head")
        yield engine
    finally:
        patch.undo()
        engine.dispose()


@pytest.fixture
def db(integration_db):
    names = ", ".join(table.name for table in schema.metadata.sorted_tables)
    with integration_db.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY"))
    return integration_db


@pytest.fixture
def record():
    return {
        "external_id": "test1",
        "title": "Senior Data Engineer",
        "employer": "Test data",
        "url": "https://example.invalid/jobs/abc",
        "published_at": ANCHOR.isoformat(),
        "country": "KG",
        "region": "Bishkek",
        "work_format": "remote",
        "experience_years": 3,
        "eligible_countries": ["KG"],
        "skills": ["SQL", "Airflow"],
    }
