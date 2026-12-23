#!/usr/bin/env bash
# Идемпотентный деплой на сервере: pull → build → миграции → up → healthcheck.
# Секреты и адреса — в .env рядом с docker-compose.yml.
set -euo pipefail

cd "$(dirname "$0")/.."

HEALTH_URL="${HEALTH_URL:-http://localhost:8000/health/live}"

if git symbolic-ref -q HEAD >/dev/null; then
  git pull --ff-only
else
  echo "detached HEAD: git pull skipped (rollback by tag)"
fi

# Версия считается после pull, чтобы отмечать хэш кода, который реально деплоится.
VERSION="$(git rev-parse --short HEAD)"
export APP_VERSION="$VERSION"

echo "==> deploy $VERSION"
# Все закреплённые образы (включая caddy профиля prod) обязательны:
# ошибка pull останавливает деплой, чтобы не поднять старую версию.
if ! docker compose --profile prod pull postgres qdrant caddy; then
  echo "error: не удалось скачать закреплённые образы" >&2
  exit 1
fi
APP_VERSION="$VERSION" docker compose build --no-cache --build-arg "APP_VERSION=$VERSION" app
# Миграции падают до up -d: старая версия продолжает работать.
docker compose run --rm migrate
docker compose up -d

for _ in $(seq 1 30); do
  if curl -fsS "$HEALTH_URL" >/dev/null; then
    echo "==> deploy ok: $VERSION"
    exit 0
  fi
  sleep 2
done

echo "healthcheck failed: $HEALTH_URL" >&2
exit 1
