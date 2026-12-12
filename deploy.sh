#!/bin/bash
# Скрипт прямого деплоя на VPS (Smart Deploy: быстрый перезапуск vs пересборка)
set -euo pipefail

echo "📁 Переходим в папку проекта..."
cd ~/apps/bot-univer || cd "$(dirname "$0")"

PREV_COMMIT="${1:-}"
NEW_COMMIT="${2:-}"
FORCE_REBUILD="${3:-${FORCE_REBUILD:-false}}"

if [ -z "$NEW_COMMIT" ]; then
  echo "⬇️ Получаем последний код из main..."
  PREV_COMMIT=$(git rev-parse HEAD 2>/dev/null || echo "")
  git remote set-url origin https://github.com/notanotherworld/StudMatch.git 2>/dev/null || true
  git fetch origin main
  git reset --hard origin/main
  NEW_COMMIT=$(git rev-parse HEAD 2>/dev/null || echo "")
fi

if [ ! -f .env ]; then
  echo "❌ Файл .env не найден в $(pwd)/.env! Создайте его из .env.example перед деплоем."
  exit 1
fi

echo "📁 Подготавливаем папки..."
mkdir -p web/static/uploads/avatars web/static/uploads/projects uploads/resumes backups
chmod -R 775 web/static/uploads uploads/resumes 2>/dev/null || true
chown -R 1000:1000 backups 2>/dev/null || chmod 775 backups 2>/dev/null || true

# Определяем, нужна ли пересборка образов
NEED_BUILD=false
if [ "$FORCE_REBUILD" = "true" ]; then
  echo "🔨 Запрошена принудительная пересборка образов (force_rebuild=true)..."
  NEED_BUILD=true
elif [ -z "$PREV_COMMIT" ]; then
  echo "🆕 Обнаружен первичный деплой (нет предыдущего коммита): требуется сборка..."
  NEED_BUILD=true
else
  for svc in web bot backup; do
    if [ -z "$(docker compose images -q "$svc" 2>/dev/null || true)" ]; then
      echo "📦 Образ для сервиса $svc ещё не собран: требуется сборка..."
      NEED_BUILD=true
      break
    fi
  done
fi

if [ "$NEED_BUILD" = "false" ] && [ -n "$PREV_COMMIT" ] && [ "$PREV_COMMIT" != "$NEW_COMMIT" ]; then
  CHANGED=$(git diff --name-only "$PREV_COMMIT" "$NEW_COMMIT" 2>/dev/null || true)
  for f in $CHANGED; do
    if [ "$f" = "requirements.txt" ] || [ "$f" = "Dockerfile" ] || [ "$f" = "Dockerfile.web" ] || [ "$f" = "Dockerfile.bot" ] || [ "$f" = "Dockerfile.backup" ] || [ "$f" = "docker-compose.yml" ]; then
      echo "📦 Обнаружены изменения в $f: требуется пересборка..."
      NEED_BUILD=true
      break
    fi
  done
fi

if [ "$NEED_BUILD" = "true" ]; then
  echo "🐳 Собираем и запускаем контейнеры (web, bot, backup)..."
  COMPOSE_CMD=(docker compose up -d --build web bot backup)
else
  echo "⚡ Применяем изменения и принудительно перезапускаем Python-процессы..."
  COMPOSE_CMD=(docker compose up -d --force-recreate web bot backup)
fi

if ! "${COMPOSE_CMD[@]}"; then
  echo "❌ Ошибка запуска контейнеров!"
  docker compose ps || true
  docker compose logs --tail=80 web || true
  exit 1
fi

if [ "$NEED_BUILD" = "true" ]; then
  docker image prune -f || true
fi

echo "🩺 Ждём запуска веб-сервиса (127.0.0.1:8000)..."
HEALTHY=false
STATUS="000"
for i in $(seq 1 30); do
  STATUS=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 --max-time 5 http://127.0.0.1:8000/admin/login || true)
  STATUS="${STATUS:-000}"
  if [ "$STATUS" = "200" ] || [ "$STATUS" = "302" ]; then
    HEALTHY=true
    break
  fi
  echo "⏳ Попытка $i/30: статус $STATUS, ждём 2с..."
  sleep 2
done

if [ "$HEALTHY" = "true" ]; then
  echo "✅ Веб-сервис доступен и отвечает (HTTP $STATUS)!"
else
  echo "❌ Веб-панель не поднялась (последний HTTP статус: $STATUS)!"
  docker compose logs --tail=50 web || true
  exit 1
fi

echo "🗄️ Проверяем/догоняем миграции БД (alembic upgrade head)..."
docker compose exec -T web alembic upgrade head

echo "🔍 Проверяем статус контейнеров..."
sleep 3
docker compose ps
for svc in web bot backup; do
  CID=$(docker compose ps -q "$svc" || true)
  if [ -z "$CID" ] || [ "$(docker inspect -f '{{.State.Status}}' "$CID" 2>/dev/null || echo "")" != "running" ]; then
    echo "❌ Сервис $svc не запущен!"
    docker compose logs --tail=50 "$svc" || true
    exit 1
  fi
done

echo "✅ Деплой успешно завершён!"
