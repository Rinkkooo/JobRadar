import os
from contextlib import closing
from datetime import UTC, datetime
from secrets import compare_digest
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from jobradar import schema as s
from jobradar.analytics import (
    FACTS,
    C,
    Dataset,
    Filters,
    ch_client,
    clickhouse_facts,
    filter_sql,
    metrics,
    postgres_facts,
)
from jobradar.config import configured_roles, make_engine
from jobradar.personal import (
    PROFILE_ID,
    Profile,
    assess,
    ensure_profile,
    get_profile,
    put_profile,
    skill_gap,
)
from jobradar.sources import POLICIES, available, enabled

app = FastAPI(
    title="JobRadar",
    version="1.0.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url="/api/redoc",
    swagger_ui_oauth2_redirect_url="/api/docs/oauth2-redirect",
)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=os.getenv("JOBRADAR_ALLOWED_HOSTS", "localhost,127.0.0.1").split(","),
)
api = APIRouter(prefix="/api")
engine = make_engine()
bearer = HTTPBearer(auto_error=False)


@app.middleware("http")
async def private_api(request: Request, call_next):
    path = request.scope["path"]
    if path.startswith("/api/"):
        public = path in {
            "/api/health",
            "/api/ready",
            "/api/openapi.json",
            "/api/docs",
            "/api/redoc",
        }
        token = os.getenv("JOBRADAR_API_TOKEN", "")
        if (
            not public
            and not token
            and request.headers.get("host", "").partition(":")[0].lower()
            not in {"localhost", "127.0.0.1"}
        ):
            return JSONResponse({"detail": "Authentication required for this host"}, 401)
        if token and not public:
            credentials: HTTPAuthorizationCredentials | None = await bearer(request)
            if not credentials or not compare_digest(
                credentials.credentials.encode(), token.encode()
            ):
                return JSONResponse(
                    {"detail": "Authentication required"},
                    401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            try:
                allowed_origin = not origin or urlsplit(origin).netloc == request.headers.get(
                    "host"
                )
            except ValueError:
                allowed_origin = False
            if not allowed_origin or (request.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Cross-site write denied"}, 403)
            # Read a bounded stream even when Content-Length is absent or inaccurate.
            data = bytearray()
            async for part in request.stream():
                data.extend(part)
                if len(data) > 32_768:
                    return JSONResponse({"detail": "Request too large"}, 413)
            request._body = bytes(data)
    response = await call_next(request)
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@api.get("/health")
def health():
    return {"status": "ok"}


@api.get("/ready")
def ready():
    try:
        with engine.connect() as conn:
            conn.execute(select(s.sources.c.id).limit(1))
        if os.getenv("CLICKHOUSE_ENABLED") == "true":
            with closing(ch_client()) as client:
                if not client.ping():
                    raise RuntimeError("ClickHouse unavailable")
    except Exception as exc:
        raise HTTPException(503, "Storage unavailable") from exc
    return {"status": "ready"}


def source_settings(conn):
    controls = {
        row.name: row
        for row in conn.execute(select(s.sources.c.name, s.sources.c.enabled, s.sources.c.retry_at))
    }
    return [
        {
            "name": name,
            "enabled": enabled(name, row.enabled if (row := controls.get(name)) else None),
            "available": available(name),
            "retry_at": row.retry_at if row else None,
            "synthetic": policy.synthetic,
            "cooldown_hours": policy.cooldown_hours,
            "policy": policy.reference,
        }
        for name, policy in POLICIES.items()
    ]


@api.get("/settings")
def settings():
    with engine.connect() as conn:
        sources = source_settings(conn)
    return {
        "dataset": Filters().cohort,
        "sources": sources,
        "roles": configured_roles(),
        "analytics_engines": ["postgres", "clickhouse"]
        if os.getenv("CLICKHOUSE_ENABLED") == "true"
        else ["postgres"],
        "telegram_enabled": os.getenv("TELEGRAM_ENABLED") == "true",
    }


class SourceControl(BaseModel):
    enabled: bool


@api.put("/settings/sources/{name}")
def update_source(name: str, payload: SourceControl):
    if name not in POLICIES:
        raise HTTPException(404, "Unknown source")
    if payload.enabled and not available(name):
        raise HTTPException(409, "Source approval or credentials required")
    with engine.begin() as conn:
        statement = insert(s.sources).values(
            name=name,
            synthetic=POLICIES[name].synthetic,
            enabled=payload.enabled,
        )
        conn.execute(
            statement.on_conflict_do_update(
                index_elements=["name"],
                set_={"enabled": statement.excluded.enabled},
            )
        )
    return {"name": name, "enabled": payload.enabled}


class VacancyQuery(Filters):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=1_000_000)
    favorite: bool = False


@api.get("/vacancies")
def vacancies(filters: Annotated[VacancyQuery, Query()]):
    limit, offset, favorite = filters.limit, filters.offset, filters.favorite
    membership = select(s.favorites.c.vacancy_id).where(s.favorites.c.user_id == PROFILE_ID)
    conditions = filter_sql(filters, active=None if favorite else True)
    if favorite:
        conditions.append(C.id.in_(membership))
    with engine.connect() as conn:
        total = conn.scalar(select(func.count()).select_from(FACTS).where(*conditions))
        items = (
            conn.execute(
                select(FACTS, C.id.in_(membership).label("favorite"))
                .where(*conditions)
                .order_by(C.published_at.desc(), C.id.desc())
                .limit(limit)
                .offset(offset)
            )
            .mappings()
            .all()
        )
    return {"total": total, "items": [dict(row) for row in items], "limit": limit, "offset": offset}


class AnalyticsQuery(Filters):
    warehouse: Literal["postgres", "clickhouse"] = "postgres"


@api.get("/analytics")
def analytics(query: Annotated[AnalyticsQuery, Query()]):
    warehouse = query.warehouse
    filters = Filters.model_validate(query.model_dump(exclude={"warehouse"}))
    if warehouse == "clickhouse":
        if os.getenv("CLICKHOUSE_ENABLED") != "true":
            raise HTTPException(409, "ClickHouse is disabled")
        try:
            rows, refreshed_at = clickhouse_facts(filters)
        except Exception as exc:
            raise HTTPException(503, "ClickHouse snapshot unavailable") from exc
        return dict(metrics(rows, filters), warehouse=warehouse, refreshed_at=refreshed_at)
    with engine.connect() as conn:
        return dict(
            metrics(postgres_facts(conn, filters), filters),
            warehouse=warehouse,
            refreshed_at=datetime.now(UTC),
        )


@api.get("/profile")
def profile():
    with engine.connect() as conn:
        return get_profile(conn)


@api.put("/profile")
def save_profile(payload: Profile):
    with engine.begin() as conn:
        put_profile(conn, payload)
    return payload


class AlertSettings(BaseModel):
    alerts: list[Literal["match", "digest", "salary", "error"]] = Field(max_length=4)


@api.put("/profile/alerts")
def save_alerts(payload: AlertSettings):
    with engine.begin() as conn:
        ensure_profile(conn)
        conn.execute(
            select(s.user_profiles.c.id).where(s.user_profiles.c.id == PROFILE_ID).with_for_update()
        )
        profile = get_profile(conn).model_copy(update={"alerts": payload.alerts})
        put_profile(conn, profile)
    return profile


def get_job(conn, vacancy_id):
    job = conn.execute(select(FACTS).where(C.id == vacancy_id)).mappings().first()
    if job is None:
        raise HTTPException(404, "Vacancy not found")
    return job


@api.get("/vacancies/{vacancy_id}/match")
def match(vacancy_id: int):
    with engine.connect() as conn:
        return assess(get_job(conn, vacancy_id), get_profile(conn))


@api.get("/skill-gap")
def gap(filters: Annotated[Filters, Query()]):
    with engine.connect() as conn:
        profile = get_profile(conn)
        selected = filters.model_copy(update={"role": filters.role or profile.role or None})
        return dict(
            skill_gap(postgres_facts(conn, selected, active=True), profile),
            filters=selected.model_dump(mode="json"),
        )


@api.put("/favorites/{vacancy_id}", status_code=204)
def add_favorite(vacancy_id: int):
    with engine.begin() as conn:
        get_job(conn, vacancy_id)
        ensure_profile(conn)
        conn.execute(
            insert(s.favorites)
            .values(user_id=PROFILE_ID, vacancy_id=vacancy_id)
            .on_conflict_do_nothing()
        )
    return Response(status_code=204)


@api.delete("/favorites/{vacancy_id}", status_code=204)
def remove_favorite(vacancy_id: int):
    with engine.begin() as conn:
        conn.execute(
            delete(s.favorites).where(
                s.favorites.c.user_id == PROFILE_ID, s.favorites.c.vacancy_id == vacancy_id
            )
        )
    return Response(status_code=204)


class SavedSearch(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[^\x00]*$")
    filters: Filters


@api.get("/saved-searches")
def saved_searches():
    with engine.connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                select(s.saved_searches)
                .where(s.saved_searches.c.user_id == PROFILE_ID)
                .order_by(s.saved_searches.c.name)
                .limit(200)
            ).mappings()
        ]


@api.put("/saved-searches")
def save_search(payload: SavedSearch):
    with engine.begin() as conn:
        ensure_profile(conn)
        q = insert(s.saved_searches).values(
            user_id=PROFILE_ID, name=payload.name, filters=payload.filters.model_dump(mode="json")
        )
        conn.execute(
            q.on_conflict_do_update(
                index_elements=["user_id", "name"], set_={"filters": q.excluded.filters}
            )
        )
    return payload


@api.delete("/saved-searches/{search_id}", status_code=204)
def delete_search(search_id: int):
    with engine.begin() as conn:
        conn.execute(
            delete(s.saved_searches).where(
                s.saved_searches.c.user_id == PROFILE_ID, s.saved_searches.c.id == search_id
            )
        )
    return Response(status_code=204)


class Application(BaseModel):
    stage: Literal["planned", "applied", "interview", "offer", "closed"] = "planned"
    notes: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")


@api.put("/applications/{vacancy_id}/plan", status_code=204)
def plan_application(vacancy_id: int):
    with engine.begin() as conn:
        get_job(conn, vacancy_id)
        ensure_profile(conn)
        conn.execute(
            insert(s.applications)
            .values(user_id=PROFILE_ID, vacancy_id=vacancy_id, stage="planned", notes="")
            .on_conflict_do_nothing()
        )
    return Response(status_code=204)


@api.get("/applications")
def applications(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0, le=1_000_000),
    dataset: Dataset | None = None,
):
    synthetic = Filters(dataset=dataset).cohort == "demo"
    with engine.connect() as conn:
        return [
            dict(row)
            for row in conn.execute(
                select(
                    s.applications,
                    s.vacancies.c.title,
                    s.vacancies.c.url,
                    s.employers.c.name.label("employer"),
                )
                .join(s.vacancies, s.vacancies.c.id == s.applications.c.vacancy_id)
                .join(s.employers, s.vacancies.c.employer_id == s.employers.c.id)
                .join(s.sources, s.sources.c.id == s.vacancies.c.source_id)
                .where(s.applications.c.user_id == PROFILE_ID, s.sources.c.synthetic.is_(synthetic))
                .order_by(s.applications.c.updated_at.desc(), s.applications.c.vacancy_id)
                .limit(limit)
                .offset(offset)
            ).mappings()
        ]


@api.put("/applications/{vacancy_id}")
def save_application(vacancy_id: int, payload: Application):
    with engine.begin() as conn:
        get_job(conn, vacancy_id)
        ensure_profile(conn)
        q = insert(s.applications).values(
            user_id=PROFILE_ID, vacancy_id=vacancy_id, **payload.model_dump()
        )
        conn.execute(
            q.on_conflict_do_update(
                index_elements=["user_id", "vacancy_id"],
                set_={
                    "stage": q.excluded.stage,
                    "notes": q.excluded.notes,
                    "updated_at": func.now(),
                },
            )
        )
    return payload


@api.delete("/applications/{vacancy_id}", status_code=204)
def delete_application(vacancy_id: int):
    with engine.begin() as conn:
        conn.execute(
            delete(s.applications).where(
                s.applications.c.user_id == PROFILE_ID, s.applications.c.vacancy_id == vacancy_id
            )
        )
    return Response(status_code=204)


@api.get("/data-health")
def data_health(limit: int = Query(30, ge=1, le=100)):
    with engine.connect() as conn:
        runs = (
            conn.execute(
                select(s.ingestion_runs, s.sources.c.name.label("source"))
                .join(s.sources)
                .order_by(s.ingestion_runs.c.id.desc())
                .limit(limit)
            )
            .mappings()
            .all()
        )
        sources = source_settings(conn)
        table = s.ingestion_runs
        latest = {
            row["source"]: dict(row)
            for row in conn.execute(
                select(table, s.sources.c.name.label("source"))
                .join(s.sources)
                .distinct(table.c.source_id)
                .order_by(table.c.source_id, table.c.id.desc())
            ).mappings()
        }
        last_success = dict(
            conn.execute(
                select(s.sources.c.name, func.max(table.c.finished_at))
                .join(table)
                .where(table.c.status == "success")
                .group_by(s.sources.c.name)
            )
            .tuples()
            .all()
        )
        ids = {row["id"] for row in [*runs, *latest.values()]}
        errors = {}
        for error in conn.execute(
            select(s.ingestion_errors).where(s.ingestion_errors.c.run_id.in_(ids))
        ):
            errors.setdefault(error.run_id, []).append(error.code)
        rejected = s.rejected_records
        reasons = {}
        for row in conn.execute(
            select(rejected.c.run_id, rejected.c.reason, func.count().label("count"))
            .where(rejected.c.run_id.in_(ids))
            .group_by(rejected.c.run_id, rejected.c.reason)
            .order_by(rejected.c.reason)
        ):
            reasons.setdefault(row.run_id, {})[row.reason] = row.count
        details = {
            row["id"]: dict(
                row, errors=errors.get(row["id"], []), rejections=reasons.get(row["id"], {})
            )
            for row in [*runs, *latest.values()]
        }
        warehouse = conn.scalar(text("SELECT current_database()"))
    return {
        "sources": [
            dict(
                source,
                last_success=last_success.get(source["name"]),
                last_run=(details[last["id"]] if (last := latest.get(source["name"])) else None),
            )
            for source in sources
        ],
        "runs": [details[row["id"]] for row in runs],
        "database": warehouse,
        "clickhouse_configured": os.getenv("CLICKHOUSE_ENABLED") == "true",
    }


@api.get("/notifications")
def notifications(limit: int = Query(30, ge=1, le=100)):
    with engine.connect() as conn:
        # Stale reservations are ambiguous and visible to the operator. Never redeliver them.
        status = s.notification_history.c.status
        return [
            dict(row)
            for row in conn.execute(
                select(s.notification_history)
                .where(
                    or_(
                        status != "reserved",
                        s.notification_history.c.created_at
                        <= func.now() - text("INTERVAL '1 minute'"),
                    )
                )
                .order_by(s.notification_history.c.id.desc())
                .limit(limit)
            ).mappings()
        ]


app.include_router(api)
