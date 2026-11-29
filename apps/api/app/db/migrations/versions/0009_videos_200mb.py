"""Лимит файла бакета videos: 50 МБ → 200 МБ (Supabase Pro).

SQL согласован владельцем 29.11.2026. Бакет пускает файлы до 200 МБ; лимит по тарифу
(бесплатно — 50 МБ, с оплатой — 200 МБ) проверяет бэкенд: ссылка на загрузку, регистрация
файла и воркер по настоящему размеру (config/plans.yaml). Менять вместе с
upload.storage_max_file_mb и Global file size limit в панели Supabase.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_LIMIT_BYTES = 200 * 1024 * 1024  # 209715200
OLD_LIMIT_BYTES = 50 * 1024 * 1024  # 52428800


def upgrade() -> None:
    op.execute(
        f"UPDATE storage.buckets SET file_size_limit = {NEW_LIMIT_BYTES} WHERE id = 'videos'"
    )


def downgrade() -> None:
    # Уже загруженные большие файлы не трогаются.
    op.execute(
        f"UPDATE storage.buckets SET file_size_limit = {OLD_LIMIT_BYTES} WHERE id = 'videos'"
    )
