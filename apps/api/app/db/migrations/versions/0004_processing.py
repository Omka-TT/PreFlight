"""Очередь обработки, отчёт целиком, версии ролика, результаты по платформам.

Перед изменениями миграция проверяет, что reports, results и jobs пусты: до этапа 5
в них никто не писал, а удаление столбцов criteria/advice, новый CHECK статуса задачи
и столбец platform NOT NULL без значения по умолчанию на непустых таблицах потеряли бы
данные или упали бы на середине. Если строки есть, миграция останавливается целиком.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_EMPTY_TABLES = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.reports) THEN
        RAISE EXCEPTION 'Миграция 0004 остановлена: таблица reports не пуста';
    END IF;
    IF EXISTS (SELECT 1 FROM public.results) THEN
        RAISE EXCEPTION 'Миграция 0004 остановлена: таблица results не пуста';
    END IF;
    IF EXISTS (SELECT 1 FROM public.jobs) THEN
        RAISE EXCEPTION 'Миграция 0004 остановлена: таблица jobs не пуста';
    END IF;
END;
$$
"""

UPGRADE_STATEMENTS: tuple[str, ...] = (
    GUARD_EMPTY_TABLES,
    # Версии ролика, хеш содержимого, удаление исходника через 48 часов.
    "ALTER TABLE public.videos ADD COLUMN content_sha256 text",
    "ALTER TABLE public.videos ADD COLUMN version_number integer NOT NULL DEFAULT 1",
    "ALTER TABLE public.videos ADD COLUMN source_delete_after timestamptz",
    "ALTER TABLE public.videos ADD COLUMN source_deleted_at timestamptz",
    """
    ALTER TABLE public.videos ADD CONSTRAINT ck_videos_version_number
        CHECK (version_number >= 1)
    """,
    """
    ALTER TABLE public.videos ADD CONSTRAINT ck_videos_content_sha256
        CHECK (content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$')
    """,
    "CREATE INDEX ix_videos_user_id_content_sha256 ON public.videos (user_id, content_sha256)",
    """
    CREATE INDEX ix_videos_source_delete_after ON public.videos (source_delete_after)
        WHERE source_deleted_at IS NULL
    """,
    # Отчёт целиком и исходные данные для пересчёта и сравнения версий.
    "ALTER TABLE public.reports ADD COLUMN report jsonb",
    "ALTER TABLE public.reports ADD COLUMN inputs jsonb",
    "ALTER TABLE public.reports ADD COLUMN content_sha256 text",
    "ALTER TABLE public.reports ADD COLUMN rubric_version text",
    "ALTER TABLE public.reports ADD COLUMN scoring_version text",
    "ALTER TABLE public.reports ADD COLUMN language text",
    """
    CREATE INDEX ix_reports_cache
        ON public.reports (user_id, content_sha256, rubric_version, scoring_version)
    """,
    # Подтверждено владельцем 19.11.2026: столбцы пустые и дублируют report.
    "ALTER TABLE public.reports DROP COLUMN criteria",
    "ALTER TABLE public.reports DROP COLUMN advice",
    # Отчёты неизменяемые: строку можно создать или удалить, но не изменить.
    """
    CREATE FUNCTION public.reports_immutable() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
    BEGIN
        RAISE EXCEPTION 'reports are immutable';
    END;
    $$
    """,
    "REVOKE EXECUTE ON FUNCTION public.reports_immutable() FROM PUBLIC, anon, authenticated",
    """
    CREATE TRIGGER reports_no_update BEFORE UPDATE ON public.reports
        FOR EACH ROW EXECUTE FUNCTION public.reports_immutable()
    """,
    # Очередь задач.
    """
    ALTER TABLE public.jobs ADD COLUMN video_id uuid
        CONSTRAINT fk_jobs_video_id_videos REFERENCES public.videos (id) ON DELETE CASCADE
    """,
    "ALTER TABLE public.jobs ADD COLUMN kind text NOT NULL DEFAULT 'review'",
    "ALTER TABLE public.jobs ADD COLUMN attempt integer NOT NULL DEFAULT 0",
    "ALTER TABLE public.jobs ADD COLUMN heartbeat_at timestamptz",
    "ALTER TABLE public.jobs ADD COLUMN payload jsonb NOT NULL DEFAULT '{}'",
    "ALTER TABLE public.jobs ALTER COLUMN status SET DEFAULT 'queued'",
    """
    ALTER TABLE public.jobs ADD CONSTRAINT ck_jobs_status
        CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled'))
    """,
    "CREATE INDEX ix_jobs_queue ON public.jobs (created_at) WHERE status = 'queued'",
    # Одна активная задача на видео: двойное нажатие «Проверить» не запустит две оплаты.
    """
    CREATE UNIQUE INDEX uq_jobs_active_video ON public.jobs (video_id)
        WHERE status IN ('queued', 'running')
    """,
    # Результаты по платформам и связь с отчётом (личная точность).
    """
    ALTER TABLE public.results ADD COLUMN report_id uuid
        CONSTRAINT fk_results_report_id_reports REFERENCES public.reports (id) ON DELETE SET NULL
    """,
    "ALTER TABLE public.results ADD COLUMN platform text NOT NULL",
    "ALTER TABLE public.results ADD COLUMN published_at timestamptz",
    """
    ALTER TABLE public.results ADD CONSTRAINT ck_results_platform
        CHECK (platform IN ('tiktok', 'youtube_shorts', 'instagram_reels'))
    """,
    # Подтверждено владельцем 19.11.2026: «одна строка на видео» → «на видео и платформу».
    "ALTER TABLE public.results DROP CONSTRAINT uq_results_video_id",
    """
    ALTER TABLE public.results ADD CONSTRAINT uq_results_video_id_platform
        UNIQUE (video_id, platform)
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE public.results DROP CONSTRAINT IF EXISTS uq_results_video_id_platform",
    "ALTER TABLE public.results ADD CONSTRAINT uq_results_video_id UNIQUE (video_id)",
    "ALTER TABLE public.results DROP CONSTRAINT IF EXISTS ck_results_platform",
    "ALTER TABLE public.results DROP COLUMN IF EXISTS published_at",
    "ALTER TABLE public.results DROP COLUMN IF EXISTS platform",
    "ALTER TABLE public.results DROP COLUMN IF EXISTS report_id",
    "DROP INDEX IF EXISTS public.uq_jobs_active_video",
    "DROP INDEX IF EXISTS public.ix_jobs_queue",
    "ALTER TABLE public.jobs DROP CONSTRAINT IF EXISTS ck_jobs_status",
    "ALTER TABLE public.jobs ALTER COLUMN status SET DEFAULT 'pending'",
    "ALTER TABLE public.jobs DROP COLUMN IF EXISTS payload",
    "ALTER TABLE public.jobs DROP COLUMN IF EXISTS heartbeat_at",
    "ALTER TABLE public.jobs DROP COLUMN IF EXISTS attempt",
    "ALTER TABLE public.jobs DROP COLUMN IF EXISTS kind",
    "ALTER TABLE public.jobs DROP COLUMN IF EXISTS video_id",
    "DROP TRIGGER IF EXISTS reports_no_update ON public.reports",
    "DROP FUNCTION IF EXISTS public.reports_immutable()",
    "ALTER TABLE public.reports ADD COLUMN criteria jsonb NOT NULL DEFAULT '[]'",
    "ALTER TABLE public.reports ADD COLUMN advice jsonb NOT NULL DEFAULT '[]'",
    "DROP INDEX IF EXISTS public.ix_reports_cache",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS language",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS scoring_version",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS rubric_version",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS content_sha256",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS inputs",
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS report",
    "DROP INDEX IF EXISTS public.ix_videos_source_delete_after",
    "DROP INDEX IF EXISTS public.ix_videos_user_id_content_sha256",
    "ALTER TABLE public.videos DROP CONSTRAINT IF EXISTS ck_videos_content_sha256",
    "ALTER TABLE public.videos DROP CONSTRAINT IF EXISTS ck_videos_version_number",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS source_deleted_at",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS source_delete_after",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS version_number",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS content_sha256",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет отчёты, очередь и результаты по платформам вместе с данными.
    # Восстановить uq_results_video_id можно только если на видео не больше одной строки.
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
