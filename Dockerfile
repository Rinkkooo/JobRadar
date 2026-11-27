FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/jobradar
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock \
    && useradd --system --uid 10001 --home-dir /srv/jobradar jobradar
COPY jobradar jobradar
COPY alembic.ini ./
COPY migrations migrations
USER jobradar
EXPOSE 8000
CMD ["uvicorn", "jobradar.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
