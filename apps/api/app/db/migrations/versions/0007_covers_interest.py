"""Обложки проектов и интерес к будущим разделам («Хочу, сообщите»).

Бакет covers — приватный, отдельный от videos: уборка исходников через 48 часов и поиск
«сирот» работают только с videos, поэтому обложки они не трогают. Политик на
storage.objects нет: доступ только у бэкенда (service role), браузер получает подписанные
ссылки. Удалений столбцов и данных нет.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 200 КБ: с запасом над целевыми 30-50 КБ, чтобы редкий тяжёлый кадр не ронял проверку.
COVER_FILE_SIZE_LIMIT_BYTES = 204_800

UPGRADE_STATEMENTS: tuple[str, ...] = (
    f"""
    INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    VALUES ('covers', 'covers', false, {COVER_FILE_SIZE_LIMIT_BYTES}, ARRAY['image/jpeg'])
    ON CONFLICT (id) DO UPDATE SET
        public = false,
        file_size_limit = EXCLUDED.file_size_limit,
        allowed_mime_types = EXCLUDED.allowed_mime_types
    """,
    # Путь обложки у каждой версии ролика: {user_id}/{project_id}/{video_id}.jpg.
    "ALTER TABLE public.videos ADD COLUMN cover_path text",
    # «Хочу, сообщите»: одна запись на пользователя и раздел.
    """
    CREATE TABLE public.feature_interest (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        feature text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_feature_interest PRIMARY KEY (id),
        CONSTRAINT fk_feature_interest_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT ck_feature_interest_feature CHECK (feature IN ('calendar', 'brand')),
        CONSTRAINT uq_feature_interest_user_id_feature UNIQUE (user_id, feature)
    )
    """,
    "ALTER TABLE public.feature_interest ENABLE ROW LEVEL SECURITY",
    "REVOKE ALL ON TABLE public.feature_interest FROM anon, authenticated",
    "GRANT SELECT ON TABLE public.feature_interest TO authenticated",
    """
    CREATE POLICY feature_interest_select_own ON public.feature_interest
        FOR SELECT TO authenticated USING ((SELECT auth.uid()) = user_id)
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS public.feature_interest",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS cover_path",
    # Бакет covers не удаляется: в нём могут быть файлы (Storage API удаляет их отдельно).
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет записи «Хочу, сообщите» и пути обложек (сами файлы остаются в бакете).
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
