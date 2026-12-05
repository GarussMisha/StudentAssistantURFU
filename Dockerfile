# Образ приложения: Python 3.14 + зависимости из uv.lock.
# Индексация корпуса при старте не запускается (KB-20) — только uvicorn.
FROM python:3.14-slim

ARG APP_VERSION=dev

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    APP_VERSION=${APP_VERSION}

WORKDIR /app

# Сначала только манифесты зависимостей — слой кэшируется между сборками
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY scripts ./scripts
COPY eval ./eval
COPY alembic.ini ./
COPY migrations ./migrations

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
