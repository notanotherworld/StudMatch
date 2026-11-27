#!/bin/bash
# Скрипт прямого деплоя на VPS (Smart Deploy: быстрый перезапуск vs пересборка)
set -euo pipefail

echo "📁 Переходим в папку проекта..."
cd ~/apps/bot-univer || cd "$(dirname "$0")"

PREV_COMMIT="${1:-}"
NEW_COMMIT="${2:-}"

if [ -z "$PREV_COMMIT" ] || [ -z "$NEW_COMMIT" ]; then
  echo "⬇️ Получаем последний код из main..."
  PREV_COMMIT=$(git rev-parse HEAD 2>/dev/null || echo "")
  git remote set-url origin https://github.com/notanotherworld/StudMatch.git 2>/dev/null || true
  git fetch origin main
  git reset --hard origin/main
  NEW_COMMIT=$(git rev-parse HEAD 2>/dev/null || echo "")
fi

echo "📁 Подготавливаем папки..."
mkdir -p web/static/uploads/avatars web/static/uploads/projects backups
chmod -R 775 web/static/uploads 2>/dev/null || true
chown -R 1000:1000 backups 2>/dev/null || chmod 775 backups 2>/dev/null || true

# Определяем, изменились ли зависимости или файлы контейнеризации
NEED_BUILD=false
if [ -n "$PREV_COMMIT" ] && [ "$PREV_COMMIT" != "$NEW_COMMIT" ]; then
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
  echo "🐳 Пересобираем контейнеры (зависимости/Docker изменились)..."
  docker compose up -d --build web bot backup
  docker image prune -f || true
else
  echo "⚡ Применяем изменения и принудительно перезапускаем Python-процессы..."
  docker compose up -d --force-recreate web bot backup
fi

echo "🗄️ Применяем миграции БД (alembic upgrade head)..."
docker compose exec -T web alembic upgrade head

echo "🩺 Проверяем статус веб-сервиса (127.0.0.1:8000)..."
HEALTHY=false
STATUS="000"
for i in $(seq 1 15); do
  STATUS=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 3 --max-time 5 http://127.0.0.1:8000/admin/login || echo "000")
  if [ "$STATUS" = "200" ] || [ "$STATUS" = "302" ]; then
    HEALTHY=true
    break
  fi
  echo "⏳ Попытка $i/15: статус $STATUS, ждём 2с..."
  sleep 2
done

if [ "$HEALTHY" = "true" ]; then
  echo "✅ Сервис веба доступен и отвечает (HTTP $STATUS)!"
else
  echo "❌ Веб-панель не поднялась (последний HTTP статус: $STATUS)!"
  docker compose logs --tail=50 web || true
  exit 1
fi

echo "✅ Деплой успешно завершён!"
