"""ИИ-тренер: запуски с учётом лимита, сообщения с привязкой к отчёту, карточки подтверждения.

Перед изменениями миграция проверяет, что chat_messages, agent_runs и user_notes пусты:
до этапа 6 в них никто не писал, а provider NOT NULL без значения по умолчанию и новые
CHECK на непустых таблицах упали бы на середине. Если строки есть, миграция
останавливается целиком.

Одно приветствие на отчёт держит уникальный индекс uq_chat_messages_greeting_report.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-19
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD_EMPTY_TABLES = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.chat_messages) THEN
        RAISE EXCEPTION 'Миграция 0005 остановлена: таблица chat_messages не пуста';
    END IF;
    IF EXISTS (SELECT 1 FROM public.agent_runs) THEN
        RAISE EXCEPTION 'Миграция 0005 остановлена: таблица agent_runs не пуста';
    END IF;
    IF EXISTS (SELECT 1 FROM public.user_notes) THEN
        RAISE EXCEPTION 'Миграция 0005 остановлена: таблица user_notes не пуста';
    END IF;
END;
$$
"""

UPGRADE_STATEMENTS: tuple[str, ...] = (
    GUARD_EMPTY_TABLES,
    # Запуски тренера: один ответ = одна строка, расход и учёт в дневном лимите.
    """
    ALTER TABLE public.agent_runs ADD COLUMN project_id uuid
        CONSTRAINT fk_agent_runs_project_id_projects
        REFERENCES public.projects (id) ON DELETE SET NULL
    """,
    "ALTER TABLE public.agent_runs ADD COLUMN provider text NOT NULL",
    "ALTER TABLE public.agent_runs ADD COLUMN kind text NOT NULL DEFAULT 'chat'",
    # Только имена инструментов и итог (ok/error), без аргументов и содержимого.
    "ALTER TABLE public.agent_runs ADD COLUMN tool_calls jsonb NOT NULL DEFAULT '[]'",
    # false: приветствие с планом и ответы, не дошедшие до пользователя.
    "ALTER TABLE public.agent_runs ADD COLUMN counted boolean NOT NULL DEFAULT true",
    "ALTER TABLE public.agent_runs ADD COLUMN finished_at timestamptz",
    "ALTER TABLE public.agent_runs ALTER COLUMN status SET DEFAULT 'running'",
    """
    ALTER TABLE public.agent_runs ADD CONSTRAINT ck_agent_runs_status
        CHECK (status IN ('running', 'completed', 'failed', 'cancelled', 'blocked'))
    """,
    """
    ALTER TABLE public.agent_runs ADD CONSTRAINT ck_agent_runs_kind
        CHECK (kind IN ('chat', 'greeting'))
    """,
    """
    ALTER TABLE public.agent_runs ADD CONSTRAINT ck_agent_runs_provider
        CHECK (provider IN ('gemini', 'anthropic'))
    """,
    "CREATE INDEX ix_agent_runs_user_id_created_at ON public.agent_runs (user_id, created_at)",
    # Сообщения чата: к какому отчёту относится и служебные данные.
    """
    ALTER TABLE public.chat_messages ADD COLUMN report_id uuid
        CONSTRAINT fk_chat_messages_report_id_reports
        REFERENCES public.reports (id) ON DELETE SET NULL
    """,
    """
    ALTER TABLE public.chat_messages ADD COLUMN agent_run_id uuid
        CONSTRAINT fk_chat_messages_agent_run_id_agent_runs
        REFERENCES public.agent_runs (id) ON DELETE SET NULL
    """,
    # kind (greeting/answer/user), проверенные ссылки, флаг замены фильтром.
    "ALTER TABLE public.chat_messages ADD COLUMN meta jsonb NOT NULL DEFAULT '{}'",
    """
    ALTER TABLE public.chat_messages ADD CONSTRAINT ck_chat_messages_content_length
        CHECK (char_length(content) <= 8000)
    """,
    """
    CREATE INDEX ix_chat_messages_user_id_project_id_created_at
        ON public.chat_messages (user_id, project_id, created_at)
    """,
    # Одно приветствие на отчёт: двойное открытие панели не создаст второе.
    """
    CREATE UNIQUE INDEX uq_chat_messages_greeting_report
        ON public.chat_messages (report_id)
        WHERE meta ->> 'kind' = 'greeting'
    """,
    # Заметки тренера: только разрешённые ключи (онбординг этапа 12 пишет те же).
    """
    ALTER TABLE public.user_notes ADD CONSTRAINT ck_user_notes_key
        CHECK (key IN ('platform', 'niche', 'goal', 'style', 'frequent_mistakes'))
    """,
    """
    ALTER TABLE public.user_notes ADD CONSTRAINT ck_user_notes_value_length
        CHECK (char_length(value) <= 500)
    """,
    # Карточки подтверждения: платное действие выполняется только кнопкой пользователя.
    """
    CREATE TABLE public.agent_actions (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        project_id uuid NOT NULL,
        agent_run_id uuid,
        kind text NOT NULL,
        payload jsonb NOT NULL DEFAULT '{}',
        status text NOT NULL DEFAULT 'pending',
        expires_at timestamptz NOT NULL,
        decided_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_agent_actions PRIMARY KEY (id),
        CONSTRAINT fk_agent_actions_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_agent_actions_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE CASCADE,
        CONSTRAINT fk_agent_actions_agent_run_id_agent_runs FOREIGN KEY (agent_run_id)
            REFERENCES public.agent_runs (id) ON DELETE SET NULL,
        CONSTRAINT ck_agent_actions_kind CHECK (kind IN ('recheck')),
        CONSTRAINT ck_agent_actions_status
            CHECK (status IN ('pending', 'confirmed', 'declined', 'expired'))
    )
    """,
    "CREATE INDEX ix_agent_actions_user_id ON public.agent_actions (user_id)",
    "CREATE INDEX ix_agent_actions_project_id ON public.agent_actions (project_id)",
    "CREATE INDEX ix_agent_actions_agent_run_id ON public.agent_actions (agent_run_id)",
    "ALTER TABLE public.agent_actions ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON TABLE public.agent_actions FROM anon, authenticated",
    "GRANT SELECT ON TABLE public.agent_actions TO authenticated",
    """
    CREATE POLICY agent_actions_select_own ON public.agent_actions
        FOR SELECT TO authenticated
        USING ((SELECT auth.uid()) = user_id)
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS public.agent_actions",
    "ALTER TABLE public.user_notes DROP CONSTRAINT IF EXISTS ck_user_notes_value_length",
    "ALTER TABLE public.user_notes DROP CONSTRAINT IF EXISTS ck_user_notes_key",
    "DROP INDEX IF EXISTS public.uq_chat_messages_greeting_report",
    "DROP INDEX IF EXISTS public.ix_chat_messages_user_id_project_id_created_at",
    "ALTER TABLE public.chat_messages DROP CONSTRAINT IF EXISTS ck_chat_messages_content_length",
    "ALTER TABLE public.chat_messages DROP COLUMN IF EXISTS meta",
    "ALTER TABLE public.chat_messages DROP COLUMN IF EXISTS agent_run_id",
    "ALTER TABLE public.chat_messages DROP COLUMN IF EXISTS report_id",
    "DROP INDEX IF EXISTS public.ix_agent_runs_user_id_created_at",
    "ALTER TABLE public.agent_runs DROP CONSTRAINT IF EXISTS ck_agent_runs_provider",
    "ALTER TABLE public.agent_runs DROP CONSTRAINT IF EXISTS ck_agent_runs_kind",
    "ALTER TABLE public.agent_runs DROP CONSTRAINT IF EXISTS ck_agent_runs_status",
    "ALTER TABLE public.agent_runs ALTER COLUMN status SET DEFAULT 'completed'",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS finished_at",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS counted",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS tool_calls",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS kind",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS provider",
    "ALTER TABLE public.agent_runs DROP COLUMN IF EXISTS project_id",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет карточки подтверждения и служебные поля чата вместе с данными.
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
