"""Профиль канала («Бренд»), контент-план («Календарь») и отпечаток профиля у отчёта.

SQL согласован владельцем 30.11.2026. brand_profiles — одна строка на пользователя: ниша,
аудитория, тон, цель, платформы; передаётся разбору видео и тренеру как данные (баллы не
меняет). scheduled_posts — публикация проекта или слот под идею на дату; имя таблицы из
брифа (этап 10 добавит автопубликацию). reports.context_hash — отпечаток профиля канала,
с которым сделан отчёт: кеш не отдаёт разбор, сделанный с другим профилем.
Удалений столбцов и данных нет.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NICHES = (
    "games",
    "education",
    "beauty",
    "business",
    "humor",
    "travel",
    "food",
    "sport",
    "lifestyle",
    "expert",
    "other",
)
TONES = ("friendly", "provocative", "calm_expert", "energetic", "humorous", "other")
GOALS = ("followers", "sales", "reach", "other")
PLATFORMS = ("tiktok", "instagram_reels", "youtube_shorts")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _rls(table: str) -> tuple[str, ...]:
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
    f"""
    CREATE TABLE public.brand_profiles (
        user_id uuid NOT NULL,
        niche text,
        niche_details text NOT NULL DEFAULT '',
        audience text NOT NULL DEFAULT '',
        tone text,
        tone_details text NOT NULL DEFAULT '',
        goal text,
        platforms jsonb NOT NULL DEFAULT '[]'::jsonb,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_brand_profiles PRIMARY KEY (user_id),
        CONSTRAINT fk_brand_profiles_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_brand_profiles_niche CHECK (niche IS NULL OR niche IN ({_in(NICHES)})),
        CONSTRAINT ck_brand_profiles_tone CHECK (tone IS NULL OR tone IN ({_in(TONES)})),
        CONSTRAINT ck_brand_profiles_goal CHECK (goal IS NULL OR goal IN ({_in(GOALS)})),
        CONSTRAINT ck_brand_profiles_niche_details CHECK (char_length(niche_details) <= 200),
        CONSTRAINT ck_brand_profiles_audience CHECK (char_length(audience) <= 400),
        CONSTRAINT ck_brand_profiles_tone_details CHECK (char_length(tone_details) <= 200),
        CONSTRAINT ck_brand_profiles_platforms CHECK (jsonb_typeof(platforms) = 'array')
    )
    """,
    *_rls("brand_profiles"),
    f"""
    CREATE TABLE public.scheduled_posts (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        project_id uuid,
        title text NOT NULL DEFAULT '',
        note text NOT NULL DEFAULT '',
        platform text NOT NULL,
        planned_date date NOT NULL,
        planned_time time,
        status text NOT NULL DEFAULT 'planned',
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_scheduled_posts PRIMARY KEY (id),
        CONSTRAINT fk_scheduled_posts_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_scheduled_posts_project_id_projects FOREIGN KEY (project_id)
            REFERENCES public.projects (id) ON DELETE SET NULL,
        CONSTRAINT ck_scheduled_posts_platform CHECK (platform IN ({_in(PLATFORMS)})),
        CONSTRAINT ck_scheduled_posts_status CHECK (status IN ('planned', 'published')),
        CONSTRAINT ck_scheduled_posts_title CHECK (char_length(title) <= 120),
        CONSTRAINT ck_scheduled_posts_note CHECK (char_length(note) <= 500),
        CONSTRAINT ck_scheduled_posts_subject
            CHECK (project_id IS NOT NULL OR char_length(btrim(title)) > 0)
    )
    """,
    """
    CREATE INDEX ix_scheduled_posts_user_id_planned_date
        ON public.scheduled_posts (user_id, planned_date)
    """,
    *_rls("scheduled_posts"),
    "ALTER TABLE public.reports ADD COLUMN context_hash text",
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE public.reports DROP COLUMN IF EXISTS context_hash",
    "DROP TABLE IF EXISTS public.scheduled_posts",
    "DROP TABLE IF EXISTS public.brand_profiles",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет профили каналов и контент-план пользователей.
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
