"""Начальная схема: таблицы этапа 1.

Revision ID: 0001
Revises:
Create Date: 2026-11-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UPGRADE_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE public.profiles (
        id uuid NOT NULL,
        email text,
        display_name text,
        plan text NOT NULL DEFAULT 'free',
        locale text NOT NULL DEFAULT 'ru',
        onboarding_completed boolean NOT NULL DEFAULT false,
        terms_accepted_at timestamptz,
        data_improvement_consent boolean NOT NULL DEFAULT false,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_profiles PRIMARY KEY (id),
        CONSTRAINT fk_profiles_id_users FOREIGN KEY (id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_profiles_plan CHECK (plan IN ('free', 'starter', 'pro'))
    )
    """,
    """
    CREATE TABLE public.projects (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        mode text NOT NULL,
        source_type text NOT NULL,
        source_url text,
        title text NOT NULL DEFAULT '',
        status text NOT NULL DEFAULT 'created',
        duration numeric(10, 3),
        created_at timestamptz NOT NULL DEFAULT now(),
        deleted_at timestamptz,
        CONSTRAINT pk_projects PRIMARY KEY (id),
        CONSTRAINT fk_projects_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_projects_mode CHECK (mode IN ('review', 'clipping')),
        CONSTRAINT ck_projects_source_type CHECK (source_type IN ('upload', 'youtube'))
    )
    """,
    "CREATE INDEX ix_projects_user_id ON public.projects (user_id)",
    """
    CREATE TABLE public.videos (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        project_id uuid NOT NULL,
        user_id uuid NOT NULL,
        storage_path text,
        version_of uuid,
        status text NOT NULL DEFAULT 'created',
        duration numeric(10, 3),
        created_at timestamptz NOT NULL DEFAULT now(),
        deleted_at timestamptz,
        CONSTRAINT pk_videos PRIMARY KEY (id),
        CONSTRAINT fk_videos_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE CASCADE,
        CONSTRAINT fk_videos_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_videos_version_of_videos FOREIGN KEY (version_of)
            REFERENCES public.videos (id) ON DELETE SET NULL
    )
    """,
    "CREATE INDEX ix_videos_project_id ON public.videos (project_id)",
    "CREATE INDEX ix_videos_user_id ON public.videos (user_id)",
    """
    CREATE TABLE public.transcripts (
        video_id uuid NOT NULL,
        user_id uuid NOT NULL,
        language text,
        words jsonb NOT NULL DEFAULT '[]',
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_transcripts PRIMARY KEY (video_id),
        CONSTRAINT fk_transcripts_video_id_videos FOREIGN KEY (video_id)
            REFERENCES public.videos (id) ON DELETE CASCADE,
        CONSTRAINT fk_transcripts_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX ix_transcripts_user_id ON public.transcripts (user_id)",
    """
    CREATE TABLE public.jobs (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        project_id uuid NOT NULL,
        user_id uuid NOT NULL,
        step text NOT NULL,
        status text NOT NULL DEFAULT 'pending',
        progress smallint NOT NULL DEFAULT 0,
        error text,
        started_at timestamptz,
        finished_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_jobs PRIMARY KEY (id),
        CONSTRAINT fk_jobs_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE CASCADE,
        CONSTRAINT fk_jobs_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_jobs_progress CHECK (progress BETWEEN 0 AND 100)
    )
    """,
    "CREATE INDEX ix_jobs_project_id ON public.jobs (project_id)",
    "CREATE INDEX ix_jobs_user_id ON public.jobs (user_id)",
    """
    CREATE TABLE public.reports (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        video_id uuid NOT NULL,
        user_id uuid NOT NULL,
        score smallint,
        verdict text,
        subscores jsonb NOT NULL DEFAULT '{}',
        criteria jsonb NOT NULL DEFAULT '[]',
        advice jsonb NOT NULL DEFAULT '[]',
        model_versions jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_reports PRIMARY KEY (id),
        CONSTRAINT fk_reports_video_id_videos FOREIGN KEY (video_id)
            REFERENCES public.videos (id) ON DELETE CASCADE,
        CONSTRAINT fk_reports_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_reports_score CHECK (score IS NULL OR score BETWEEN 0 AND 100)
    )
    """,
    "CREATE INDEX ix_reports_video_id ON public.reports (video_id)",
    "CREATE INDEX ix_reports_user_id ON public.reports (user_id)",
    """
    CREATE TABLE public.chat_messages (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        project_id uuid,
        role text NOT NULL,
        content text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_chat_messages PRIMARY KEY (id),
        CONSTRAINT fk_chat_messages_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_chat_messages_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE CASCADE,
        CONSTRAINT ck_chat_messages_role CHECK (role IN ('user', 'assistant', 'tool'))
    )
    """,
    """
    CREATE INDEX ix_chat_messages_user_id_created_at
        ON public.chat_messages (user_id, created_at)
    """,
    """
    CREATE TABLE public.user_notes (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        key text NOT NULL,
        value text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_user_notes PRIMARY KEY (id),
        CONSTRAINT fk_user_notes_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT uq_user_notes_user_id_key UNIQUE (user_id, key)
    )
    """,
    """
    CREATE TABLE public.agent_runs (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        model text NOT NULL,
        input_tokens integer NOT NULL DEFAULT 0,
        output_tokens integer NOT NULL DEFAULT 0,
        cost_usd numeric(12, 6) NOT NULL DEFAULT 0,
        steps smallint NOT NULL DEFAULT 0,
        status text NOT NULL DEFAULT 'completed',
        error text,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_agent_runs PRIMARY KEY (id),
        CONSTRAINT fk_agent_runs_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE
    )
    """,
    "CREATE INDEX ix_agent_runs_user_id ON public.agent_runs (user_id)",
    """
    CREATE TABLE public.results (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        video_id uuid NOT NULL,
        user_id uuid NOT NULL,
        views_48h bigint,
        views_7d bigint,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_results PRIMARY KEY (id),
        CONSTRAINT fk_results_video_id_videos FOREIGN KEY (video_id)
            REFERENCES public.videos (id) ON DELETE CASCADE,
        CONSTRAINT fk_results_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT uq_results_video_id UNIQUE (video_id),
        CONSTRAINT ck_results_views_48h CHECK (views_48h IS NULL OR views_48h >= 0),
        CONSTRAINT ck_results_views_7d CHECK (views_7d IS NULL OR views_7d >= 0)
    )
    """,
    "CREATE INDEX ix_results_user_id ON public.results (user_id)",
    """
    CREATE TABLE public.subscriptions (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        plan text NOT NULL,
        status text NOT NULL,
        provider text,
        provider_customer_id text,
        provider_subscription_id text,
        current_period_end timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_subscriptions PRIMARY KEY (id),
        CONSTRAINT fk_subscriptions_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT uq_subscriptions_user_id UNIQUE (user_id),
        CONSTRAINT ck_subscriptions_plan CHECK (plan IN ('free', 'starter', 'pro'))
    )
    """,
    """
    CREATE TABLE public.usage_counters (
        user_id uuid NOT NULL,
        period date NOT NULL,
        minutes_used numeric(10, 2) NOT NULL DEFAULT 0,
        messages_used integer NOT NULL DEFAULT 0,
        CONSTRAINT pk_usage_counters PRIMARY KEY (user_id, period),
        CONSTRAINT fk_usage_counters_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_usage_counters_minutes_used CHECK (minutes_used >= 0),
        CONSTRAINT ck_usage_counters_messages_used CHECK (messages_used >= 0)
    )
    """,
)

# Порядок обратный зависимостям внешних ключей.
TABLES_IN_DROP_ORDER: tuple[str, ...] = (
    "usage_counters",
    "subscriptions",
    "results",
    "agent_runs",
    "user_notes",
    "chat_messages",
    "reports",
    "jobs",
    "transcripts",
    "videos",
    "projects",
    "profiles",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет таблицы вместе с данными. Запускать только осознанно.
    for table in TABLES_IN_DROP_ORDER:
        op.execute(f"DROP TABLE IF EXISTS public.{table}")
