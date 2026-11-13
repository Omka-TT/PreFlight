"""Загрузка видео: опции проекта, сведения о файле, приватный бакет videos.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 50 МБ: предел Supabase Free на один файл. Менять вместе с config/plans.yaml
# (upload.storage_max_file_mb) и Global file size limit в панели Supabase.
BUCKET_FILE_SIZE_LIMIT_BYTES = 50 * 1024 * 1024

UPGRADE_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE public.projects ADD COLUMN options jsonb NOT NULL DEFAULT '{}'",
    "ALTER TABLE public.projects ADD COLUMN rights_confirmed_at timestamptz",
    "ALTER TABLE public.videos ADD COLUMN original_filename text",
    "ALTER TABLE public.videos ADD COLUMN size_bytes bigint",
    "ALTER TABLE public.videos ADD COLUMN content_type text",
    """
    ALTER TABLE public.videos ADD CONSTRAINT ck_videos_size_bytes
        CHECK (size_bytes IS NULL OR size_bytes >= 0)
    """,
    "ALTER TABLE public.videos ADD CONSTRAINT uq_videos_storage_path UNIQUE (storage_path)",
    # Приватный бакет. Политик на storage.objects для него нет, поэтому роли anon и
    # authenticated не могут ни читать, ни писать напрямую: загрузка идёт только по
    # подписанной ссылке, которую выдаёт бэкенд, чтение только через бэкенд.
    f"""
    INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    VALUES (
        'videos',
        'videos',
        false,
        {BUCKET_FILE_SIZE_LIMIT_BYTES},
        ARRAY['video/mp4', 'video/quicktime']
    )
    ON CONFLICT (id) DO UPDATE SET
        public = false,
        file_size_limit = EXCLUDED.file_size_limit,
        allowed_mime_types = EXCLUDED.allowed_mime_types
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "ALTER TABLE public.videos DROP CONSTRAINT IF EXISTS uq_videos_storage_path",
    "ALTER TABLE public.videos DROP CONSTRAINT IF EXISTS ck_videos_size_bytes",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS content_type",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS size_bytes",
    "ALTER TABLE public.videos DROP COLUMN IF EXISTS original_filename",
    "ALTER TABLE public.projects DROP COLUMN IF EXISTS rights_confirmed_at",
    "ALTER TABLE public.projects DROP COLUMN IF EXISTS options",
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет столбцы вместе с данными. Бакет videos не удаляется:
    # в нём могут лежать файлы пользователей, его убирают вручную.
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
