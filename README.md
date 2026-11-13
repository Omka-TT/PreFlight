# PreFlight

AI-студия и тренер для авторов коротких видео: проверка готового ролика перед публикацией, нарезка длинных видео в клипы, ИИ-тренер. Оценка это диагностика, она не гарантирует результат.

Полное ТЗ: [PROJECT_BRIEF.md](PROJECT_BRIEF.md). Правила и статус этапов: [CLAUDE.md](CLAUDE.md).

## Что нужно установить

- Node.js 20.19+ (лучше 22 LTS)
- Python 3.11+
- Git
- Docker Desktop (необязательно, для запуска API в контейнере)

## Первый запуск (Windows, PowerShell)

Все команды из корня репозитория, если не сказано иное.

1. Переменные окружения:

   ```powershell
   Copy-Item .env.example .env
   ```

   На этапе 0 заполнять ничего не нужно. Переменные `NEXT_PUBLIC_*` фронтенд читает из `apps/web/.env.local` (понадобится с этапа 1).

2. Фронтенд:

   ```powershell
   npm install
   npm run dev:web
   ```

   Открой http://localhost:3000 — должна появиться карточка «Каркас проекта готов».

3. Бэкенд (второе окно PowerShell):

   ```powershell
   cd apps\api
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install --resume-retries 10 --timeout 60 -e ".[dev]"
   uvicorn app.main:app --reload
   ```

   Открой http://localhost:8000/api/v1/health — ответ `{"status":"ok",...}`. Документация API: http://localhost:8000/api/docs.

   Если PowerShell запрещает активацию venv: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

4. Хуки pre-commit (из корня, с активированным venv):

   ```powershell
   pre-commit install
   ```

## Проверки

```powershell
# фронтенд (корень)
npm run lint
npm run typecheck
npm run test
npm run format:check

# бэкенд (apps\api, venv активирован)
ruff check .
ruff format --check .
mypy
pytest
```

## API в Docker

```powershell
docker compose up --build api
```

## Структура

```
apps/web      Next.js (интерфейс)
apps/api      FastAPI (бэкенд)
config/       тарифы и настройки в YAML
```
