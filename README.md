# PreFlight

AI-студия и тренер для авторов коротких видео: проверка готового ролика перед публикацией, нарезка длинных видео в клипы, ИИ-тренер. Оценка это диагностика, она не гарантирует результат.

Полное ТЗ: [PROJECT_BRIEF.md](PROJECT_BRIEF.md). Правила и статус этапов: [CLAUDE.md](CLAUDE.md).

## Что нужно установить

- Node.js 20.19+ (лучше 22 LTS)
- Python 3.11+
- Git
- ffmpeg и ffprobe в PATH (`winget install Gyan.FFmpeg`)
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

## Настройка Supabase (этап 1)

1. В корневой `.env` впиши `SUPABASE_URL` и `DATABASE_URL` (строка **Session pooler**, порт 5432; пароль БД подставь вручную).
2. Создай `apps/web/.env.local`:

   ```
   NEXT_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co
   NEXT_PUBLIC_SUPABASE_ANON_KEY=<publishable или anon key>
   NEXT_PUBLIC_API_URL=http://localhost:8000
   ```

3. Миграции (каталог `apps\api`, venv активирован):

   ```powershell
   alembic upgrade head --sql   # посмотреть SQL, ничего не применяя
   alembic upgrade head         # применить
   ```

4. Перезапусти `uvicorn` и `npm run dev:web`, открой http://localhost:3000 и зарегистрируйся по email.

## Проверка видео целиком (этап 4)

1. В корневой `.env` впиши ключи `GROQ_API_KEY` и `GEMINI_API_KEY` и названия моделей
   (точные строки, сверены с документацией Google 18.11.2026; у всех трёх моделей Gemini есть
   бесплатный уровень):

   ```
   WHISPER_MODEL=whisper-large-v3
   GEMINI_MODEL=gemini-3.6-flash
   GEMINI_FALLBACK_MODELS=gemini-3.8-flash
   ```

   Запасные модели пробуются по порядку, если основная перегружена (503 — один быстрый
   повтор) или исчерпала квоту. Какая модель ответила, видно в отчёте. Проверки идут только
   на 3.6/3.8, тренер — на flash-lite: бесплатные квоты считаются по каждой модели отдельно,
   и так они не делят суточный лимит (раздел «Квоты Gemini» ниже).

   **Квоты Gemini (бесплатный уровень, AI Studio, 24.11.2026).** `gemini-3.6-flash` и
   `gemini-3.8-flash` — по 5 запросов в минуту и 20 в сутки, `gemini-3.5-flash-lite` — 15 в
   минуту и 500 в сутки. Сутки сбрасываются в полночь по Лос-Анджелесу (зимой 14:00 по
   Бишкеку). Лимиты — в `config/ai.yaml` (раздел `quotas`), состояние — в
   `tmp/model_quota.json`; сколько осталось, печатает `python ../../scripts/job_timings.py`.

2. Прогон (каталог `apps\api`, venv активирован):

   ```powershell
   python ..\..\scripts\review_video.py ..\..\tmp\test1.mp4 --language ru
   ```

   Скрипт откажется от видео длиннее 3 минут, напечатает оценку стоимости и спросит
   подтверждение до первого платного запроса. Флаг `--out ..\..\tmp\report.json` сохранит отчёт.
   Видео, аудио и текст речи в файлы и в лог не сохраняются.

3. Если Gemini отвечает ошибкой, пошаговая диагностика на синтетическом ролике (меньше $0.01):

   ```powershell
   python ..\..\scripts\gemini_check.py
   ```

## Проверка ролика в интерфейсе (этап 5)

1. Миграция 0004 (после согласования SQL; перед изменениями она сама проверяет, что таблицы
   `reports`, `results` и `jobs` пустые):

   ```powershell
   cd apps\api
   alembic upgrade head
   ```

2. Три окна PowerShell: фронтенд (`npm run dev:web` из корня), API (`uvicorn app.main:app --reload`)
   и воркер (каталог `apps\api`, venv активирован, ключи Groq и Gemini в `.env`):

   ```powershell
   python -m app.worker
   ```

3. На главной загрузи ролик в режиме «Проверить готовое видео»: откроется страница проекта.
   Нажми «Проверить» — экран обработки обновляется раз в 2 секунды, затем появляется отчёт.
   Остановка воркера: Ctrl+C (текущая задача вернётся в очередь).

## ИИ-тренер (этап 6)

1. В корневой `.env` (названия моделей сверены с документацией Google и Anthropic 19.11.2026):

   ```
   AGENT_PROVIDER=gemini
   AGENT_MODEL=gemini-3.6-flash
   AGENT_FALLBACK_MODELS=gemini-3.5-flash-lite
   ```

   Решение владельца 29.11.2026 (промпт v10): основная — `gemini-3.6-flash`, облегчённая —
   только запасная. Нужен платный уровень Gemini API: на бесплатном у `gemini-3.6-flash`
   20 запросов в сутки на проект, и их же тратят проверки видео. Для Claude вместо этого:
   `AGENT_PROVIDER=anthropic`, `AGENT_MODEL=claude-sonnet-5-5`, `ANTHROPIC_API_KEY=`,
   `AGENT_FALLBACK_MODELS` пустой.

2. Проверка модели на вымышленных данных (каталог `apps\api`, venv активирован; 3-4 запроса):

   ```powershell
   python ..\..\scripts\coach_check.py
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
