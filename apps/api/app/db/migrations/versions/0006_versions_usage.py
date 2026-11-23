"""Версии и результаты: заявленный хеш версии, журнал учёта, бесплатные проверки по почте,
подсказки о тарифе, публичные ссылки на отчёт, карточка тренера «Записать результат».

Удалений столбцов и данных нет. Пересоздаётся ck_agent_actions_kind (добавляется
log_result); перед этим проверяется, что других видов карточек в таблице нет.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-23
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.agent_actions WHERE kind NOT IN ('recheck')) THEN
        RAISE EXCEPTION 'Миграция 0006 остановлена: неожиданные виды карточек в agent_actions';
    END IF;
END;
$$
"""


def _select_own(table: str) -> tuple[str, ...]:
    return (
        f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY",
        f"REVOKE ALL ON TABLE public.{table} FROM anon, authenticated",
        f"GRANT SELECT ON TABLE public.{table} TO authenticated",
        f"""
        CREATE POLICY {table}_select_own ON public.{table}
            FOR SELECT TO authenticated USING ((SELECT auth.uid()) = user_id)
        """,
    )


UPGRADE_STATEMENTS: tuple[str, ...] = (
    GUARD,
    # Заявленный браузером хеш новой версии: только для подсказки «уже проверялся».
    # Кеш и списание решает content_sha256, который считает воркер.
    "ALTER TABLE public.videos ADD COLUMN declared_sha256 text",
    """
    ALTER TABLE public.videos ADD CONSTRAINT ck_videos_declared_sha256
        CHECK (declared_sha256 IS NULL OR declared_sha256 ~ '^[0-9a-f]{64}$')
    """,
    """
    CREATE INDEX ix_videos_project_id_version_number
        ON public.videos (project_id, version_number)
    """,
    # Карточка тренера «Записать результат» подтверждается кнопкой.
    "ALTER TABLE public.agent_actions DROP CONSTRAINT ck_agent_actions_kind",
    """
    ALTER TABLE public.agent_actions ADD CONSTRAINT ck_agent_actions_kind
        CHECK (kind IN ('recheck', 'log_result'))
    """,
    # Журнал засчитанных действий (неизменяемый).
    """
    CREATE TABLE public.usage_events (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        kind text NOT NULL,
        billed boolean NOT NULL,
        plan text NOT NULL,
        job_id uuid,
        project_id uuid,
        subject_key text,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_usage_events PRIMARY KEY (id),
        CONSTRAINT fk_usage_events_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_usage_events_job_id_jobs FOREIGN KEY (job_id)
            REFERENCES public.jobs (id) ON DELETE SET NULL,
        CONSTRAINT fk_usage_events_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE SET NULL,
        CONSTRAINT ck_usage_events_kind CHECK (kind IN (
            'review', 'review_cached', 'compare_versions', 'export_markers', 'share_link'
        )),
        CONSTRAINT ck_usage_events_plan CHECK (plan IN ('free', 'starter', 'pro'))
    )
    """,
    """
    CREATE INDEX ix_usage_events_user_id_kind_created_at
        ON public.usage_events (user_id, kind, created_at)
    """,
    """
    CREATE UNIQUE INDEX uq_usage_events_job_id
        ON public.usage_events (job_id) WHERE job_id IS NOT NULL
    """,
    """
    CREATE UNIQUE INDEX uq_usage_events_subject
        ON public.usage_events (user_id, kind, subject_key) WHERE subject_key IS NOT NULL
    """,
    """
    CREATE FUNCTION public.usage_events_immutable() RETURNS trigger
        LANGUAGE plpgsql SET search_path = '' AS $$
    BEGIN
        RAISE EXCEPTION 'usage_events are immutable';
    END;
    $$
    """,
    "REVOKE EXECUTE ON FUNCTION public.usage_events_immutable() FROM PUBLIC, anon, authenticated",
    """
    CREATE TRIGGER usage_events_no_update BEFORE UPDATE ON public.usage_events
        FOR EACH ROW EXECUTE FUNCTION public.usage_events_immutable()
    """,
    *_select_own("usage_events"),
    # Бесплатные проверки по почте (этап 11): только солёный хеш, без самой почты.
    """
    CREATE TABLE public.free_allowances (
        email_hash text NOT NULL,
        reviews_used integer NOT NULL DEFAULT 0,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_free_allowances PRIMARY KEY (email_hash),
        CONSTRAINT ck_free_allowances_email_hash CHECK (email_hash ~ '^[0-9a-f]{64}$'),
        CONSTRAINT ck_free_allowances_reviews_used CHECK (reviews_used >= 0)
    )
    """,
    # Только бэкенд: ролям Data API ни чтения, ни записи (политик нет).
    "ALTER TABLE public.free_allowances ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON TABLE public.free_allowances FROM anon, authenticated",
    # Подсказки о тарифе (показ — этап 11). Каждая один раз.
    """
    CREATE TABLE public.upsell_events (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        kind text NOT NULL,
        dedupe_key text NOT NULL DEFAULT '',
        context jsonb NOT NULL DEFAULT '{}',
        shown_at timestamptz,
        dismissed_at timestamptz,
        clicked_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_upsell_events PRIMARY KEY (id),
        CONSTRAINT fk_upsell_events_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_upsell_events_kind CHECK (kind IN (
            'first_report', 'score_improved', 'one_free_left', 'paywall'
        )),
        CONSTRAINT uq_upsell_events_user_id_kind_dedupe_key UNIQUE (user_id, kind, dedupe_key)
    )
    """,
    *_select_own("upsell_events"),
    # Публичные ссылки на отчёт (только чтение, без видео). Хранится хеш токена.
    """
    CREATE TABLE public.report_shares (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        project_id uuid NOT NULL,
        report_id uuid NOT NULL,
        token_hash text NOT NULL,
        expires_at timestamptz NOT NULL,
        revoked_at timestamptz,
        view_count integer NOT NULL DEFAULT 0,
        last_viewed_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_report_shares PRIMARY KEY (id),
        CONSTRAINT fk_report_shares_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_report_shares_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE CASCADE,
        CONSTRAINT fk_report_shares_report_id_reports FOREIGN KEY (report_id)
            REFERENCES public.reports (id) ON DELETE CASCADE,
        CONSTRAINT uq_report_shares_token_hash UNIQUE (token_hash),
        CONSTRAINT ck_report_shares_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$'),
        CONSTRAINT ck_report_shares_view_count CHECK (view_count >= 0)
    )
    """,
    "CREATE INDEX ix_report_shares_user_id ON public.report_shares (user_id)",
    "CREATE INDEX ix_report_shares_project_id ON public.report_shares (project_id)",
    "CREATE INDEX ix_report_shares_report_id ON public.report_shares (report_id)",
    *_select_own("report_shares"),
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS public.report_shares",
    "DROP TABLE IF EXISTS public.upsell_events",
    "DROP TABLE IF EXISTS public.free_allowances",
    "DROP TABLE IF EXISTS public.usage_events",
    "DROP FUNCTION IF EXISTS public.usage_events_immutable()",
    "DELETE FROM public.agent_actions WHERE kind = 'log_result'",
    "ALTER TABLE public.agent_actions DROP CONSTRAINT IF EXISTS ck_agent_actions_kind",
    """
    ALTER TABLE public.agent_actions ADD CONSTRAINT ck_agent_actions_kind
        CHECK (kind IN ('recheck'))
    """,
    "DROP INDEX IF EXISTS public.ix_videos_project_id_version_number",
    "ALTER TABLE public.videos DROP CONSTRAINT IF EXISTS ck_videos_declared_sha256",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS declared_sha256",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет журнал учёта, публичные ссылки и карточки «Записать результат».
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
