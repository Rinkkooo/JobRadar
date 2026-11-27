import os

from sqlalchemy import URL, create_engine


def make_engine():
    """Build a URL without interpolating credentials into a connection string."""
    return create_engine(
        os.getenv("DATABASE_URL")
        or URL.create(
            "postgresql+psycopg",
            username=os.getenv("POSTGRES_USER", "jobradar"),
            password=os.getenv("POSTGRES_PASSWORD", "jobradar-local"),
            host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
            port=int(os.getenv("POSTGRES_PORT", "5432")),
            database=os.getenv("POSTGRES_DB", "jobradar"),
        ),
        pool_pre_ping=True,
    )


ROLES = (
    "Data Analyst",
    "Data Engineer",
    "BI Analyst",
    "Analytics Engineer",
    "Data Automation Specialist",
    "Python Developer",
    "DevOps Engineer",
    "ETL Developer",
)


def configured_roles():
    return (
        tuple(
            dict.fromkeys(
                role.strip()
                for role in os.getenv("JOBRADAR_ROLES", ",".join(ROLES)).split(",")
                if role.strip()
            )
        )
        or ROLES
    )
