# Build with the shared contracts folder as a second context:
#   docker build --build-context contracts=./contracts --target runtime ./backend
FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app CONTRACTS_DIR=/contracts
RUN apt-get update && apt-get install -y --no-install-recommends libmagic1 \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 app \
 && useradd --uid 10001 --gid app --no-create-home --home-dir /tmp app \
 && mkdir -p /var/lib/nirmaanops/media /var/lib/nirmaanops/beat \
 && chown -R app:app /var/lib/nirmaanops
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS dev
ENV RUFF_CACHE_DIR=/tmp/ruff MYPY_CACHE_DIR=/tmp/mypy PYTEST_ADDOPTS="-p no:cacheprovider"
COPY --from=contracts . /contracts
COPY . .
USER app

FROM base AS runtime
COPY --from=contracts . /contracts
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
USER app
CMD ["uvicorn", "app.main:create_app", "--factory", "--host=0.0.0.0", "--port=8000", "--proxy-headers", "--no-access-log"]
