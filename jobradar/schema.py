from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)

metadata = MetaData()


def pk():
    return Column("id", BigInteger, Identity(), primary_key=True)


def fk(name, target, **options):
    return Column(name, BigInteger, ForeignKey(target), **options)


def timestamp(name):
    return Column(name, DateTime(timezone=True), nullable=False, server_default=func.now())


sources = Table(
    "sources",
    metadata,
    pk(),
    Column("name", String(40), nullable=False, unique=True),
    Column("synthetic", Boolean, nullable=False),
    Column("enabled", Boolean),  # NULL uses the deployment default.
    Column("retry_at", DateTime(timezone=True)),
)
source_policies = Table(
    "source_policies",
    metadata,
    fk("source_id", "sources.id", primary_key=True),
    Column("reference", Text),
    Column("keep_history", Boolean, nullable=False),
    Column("keep_raw", Boolean, nullable=False),
)
employers = Table(
    "employers",
    metadata,
    pk(),
    Column("identity", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False),
)
locations = Table(
    "locations",
    metadata,
    pk(),
    Column("country", String(8), nullable=False),
    Column("region", Text, nullable=False),
    UniqueConstraint("country", "region"),
)
vacancies = Table(
    "vacancies",
    metadata,
    pk(),
    fk("source_id", "sources.id", nullable=False),
    Column("external_id", String(160), nullable=False),
    fk("employer_id", "employers.id", nullable=False),
    fk("location_id", "locations.id", nullable=False),
    fk("duplicate_of", "vacancies.id"),
    Column("link_key", Text, nullable=False, index=True),
    Column("url", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("role", String(100), nullable=False),
    Column("work_format", String(20), nullable=False),
    Column("level", String(20), nullable=False),
    Column("experience_years", Integer),
    Column("english", String(2)),
    Column("eligible_countries", JSON),
    Column("published_at", DateTime(timezone=True), nullable=False, index=True),
    timestamp("first_seen_at"),
    timestamp("last_seen_at"),
    Column("active", Boolean, nullable=False),
    Column("content_hash", String(64), nullable=False),
    UniqueConstraint("source_id", "external_id"),
)
Index("ix_vacancy_active_role", vacancies.c.active, vacancies.c.role)
vacancy_versions = Table(
    "vacancy_versions",
    metadata,
    pk(),
    fk("vacancy_id", "vacancies.id", nullable=False, index=True),
    Column("snapshot", JSON, nullable=False),
    Column("raw", JSON),
    timestamp("observed_at"),
)
skills = Table(
    "skills",
    metadata,
    pk(),
    Column("name", String(80), nullable=False, unique=True),
)
skill_aliases = Table(
    "skill_aliases",
    metadata,
    Column("alias", String(80), primary_key=True),
    fk("skill_id", "skills.id", nullable=False),
)
vacancy_skills = Table(
    "vacancy_skills",
    metadata,
    fk("vacancy_id", "vacancies.id", primary_key=True),
    fk("skill_id", "skills.id", primary_key=True),
)
exchange_rates = Table(
    "exchange_rates",
    metadata,
    pk(),
    Column("currency", String(3), nullable=False),
    Column("target", String(3), nullable=False),
    Column("rate", Numeric(22, 10), nullable=False),
    Column("rate_date", Date, nullable=False),
    Column("source", Text, nullable=False),
    CheckConstraint("rate > 0"),
    UniqueConstraint("currency", "target", "rate_date", "source"),
)
salary_observations = Table(
    "salary_observations",
    metadata,
    fk("vacancy_id", "vacancies.id", primary_key=True),
    Column("minimum", Numeric(14, 2)),
    Column("maximum", Numeric(14, 2)),
    Column("currency", String(3), nullable=False),
    Column("period", String(10), nullable=False),
    Column("gross", Boolean),
    fk("exchange_rate_id", "exchange_rates.id"),
    CheckConstraint("minimum IS NOT NULL OR maximum IS NOT NULL"),
    CheckConstraint("minimum >= 0 AND maximum >= 0"),
    CheckConstraint("minimum <= maximum"),
)
ingestion_runs = Table(
    "ingestion_runs",
    metadata,
    pk(),
    fk("source_id", "sources.id", nullable=False),
    timestamp("started_at"),
    Column("finished_at", DateTime(timezone=True)),
    Column("status", String(20), nullable=False),
    Column("received", Integer, nullable=False),
    Column("changed", Integer, nullable=False),
    Column("rejected", Integer, nullable=False),
)
ingestion_errors = Table(
    "ingestion_errors",
    metadata,
    pk(),
    fk("run_id", "ingestion_runs.id", nullable=False, index=True),
    Column("code", String(100), nullable=False),
)
rejected_records = Table(
    "rejected_records",
    metadata,
    pk(),
    fk("run_id", "ingestion_runs.id", nullable=False, index=True),
    Column("position", Integer, nullable=False),
    Column("reason", Text, nullable=False),
    Column("raw", JSON),
)
user_profiles = Table(
    "user_profiles",
    metadata,
    pk(),
    Column("settings", JSON, nullable=False),
)
user_skills = Table(
    "user_skills",
    metadata,
    fk("user_id", "user_profiles.id", primary_key=True),
    fk("skill_id", "skills.id", primary_key=True),
)
saved_searches = Table(
    "saved_searches",
    metadata,
    pk(),
    fk("user_id", "user_profiles.id", nullable=False),
    Column("name", String(100), nullable=False),
    Column("filters", JSON, nullable=False),
    UniqueConstraint("user_id", "name"),
)
favorites = Table(
    "favorites",
    metadata,
    fk("user_id", "user_profiles.id", primary_key=True),
    fk("vacancy_id", "vacancies.id", primary_key=True),
)
applications = Table(
    "applications",
    metadata,
    fk("user_id", "user_profiles.id", primary_key=True),
    fk("vacancy_id", "vacancies.id", primary_key=True),
    Column("stage", String(20), nullable=False),
    Column("notes", Text, nullable=False),
    timestamp("updated_at"),
)
notification_history = Table(
    "notification_history",
    metadata,
    pk(),
    Column("dedup_key", String(160), unique=True, nullable=False),
    Column("kind", String(30), nullable=False),
    Column("status", String(20), nullable=False),
    Column("message", Text, nullable=False),
    timestamp("created_at"),
    Column("sent_at", DateTime(timezone=True)),
)
