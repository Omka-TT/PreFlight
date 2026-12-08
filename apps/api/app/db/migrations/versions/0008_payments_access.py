"""Оплата по QR с подтверждением в Telegram, периоды доступа, приватный бакет чеков.

SQL согласован владельцем 29.11.2026. `payments.user_id` без каскада: при удалении аккаунта
связь обнуляется, сумма, дата, код и статус остаются для учёта. Периоды доступа удаляются
вместе с аккаунтом, но не по «Удалить все мои данные». Удалений данных нет; пересоздаётся
ck_usage_events_kind (добавлены виды payment_submitted и access_granted).

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RECEIPT_FILE_SIZE_LIMIT_BYTES = 5_242_880

OLD_USAGE_KINDS = "'review', 'review_cached', 'compare_versions', 'export_markers', 'share_link'"
NEW_USAGE_KINDS = OLD_USAGE_KINDS + ", 'payment_submitted', 'access_granted'"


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
    """
    CREATE TABLE public.payments (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid,
        amount numeric(12, 2) NOT NULL,
        currency text NOT NULL DEFAULT 'KGS',
        plan text NOT NULL,
        days integer NOT NULL,
        reviews integer NOT NULL,
        payment_code text NOT NULL,
        receipt_path text,
        status text NOT NULL DEFAULT 'pending',
        provider text NOT NULL DEFAULT 'manual_qr',
        telegram_message_id bigint,
        decided_at timestamptz,
        decided_by text,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_payments PRIMARY KEY (id),
        CONSTRAINT fk_payments_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE SET NULL,
        CONSTRAINT ck_payments_amount CHECK (amount > 0),
        CONSTRAINT ck_payments_currency CHECK (currency ~ '^[A-Z]{3}$'),
        CONSTRAINT ck_payments_days CHECK (days > 0),
        CONSTRAINT ck_payments_reviews CHECK (reviews > 0),
        CONSTRAINT ck_payments_code CHECK (payment_code ~ '^PAY-[A-Z0-9]{6}$'),
        CONSTRAINT ck_payments_status CHECK (status IN ('pending', 'approved', 'rejected')),
        CONSTRAINT ck_payments_provider CHECK (provider IN ('manual_qr', 'script')),
        CONSTRAINT ck_payments_decided CHECK ((status = 'pending') = (decided_at IS NULL))
    )
    """,
    "CREATE UNIQUE INDEX uq_payments_payment_code ON public.payments (payment_code)",
    """
    CREATE UNIQUE INDEX uq_payments_one_pending ON public.payments (user_id)
        WHERE status = 'pending'
    """,
    "CREATE INDEX ix_payments_user_id_created_at ON public.payments (user_id, created_at DESC)",
    "CREATE INDEX ix_payments_status_created_at ON public.payments (status, created_at)",
    *_select_own("payments"),
    """
    CREATE TABLE public.access_periods (
        id uuid NOT NULL DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL,
        plan text NOT NULL,
        starts_at timestamptz NOT NULL,
        ends_at timestamptz NOT NULL,
        reviews_limit integer NOT NULL,
        reviews_used integer NOT NULL DEFAULT 0,
        payment_id uuid,
        granted_by text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT pk_access_periods PRIMARY KEY (id),
        CONSTRAINT fk_access_periods_user_id_users FOREIGN KEY (user_id)
            REFERENCES auth.users (id) ON DELETE CASCADE,
        CONSTRAINT fk_access_periods_payment_id_payments FOREIGN KEY (payment_id)
            REFERENCES public.payments (id) ON DELETE SET NULL,
        CONSTRAINT ck_access_periods_dates CHECK (ends_at > starts_at),
        CONSTRAINT ck_access_periods_limit CHECK (reviews_limit > 0),
        CONSTRAINT ck_access_periods_used
            CHECK (reviews_used >= 0 AND reviews_used <= reviews_limit),
        CONSTRAINT ck_access_periods_granted_by CHECK (granted_by IN ('telegram', 'script'))
    )
    """,
    """
    CREATE UNIQUE INDEX uq_access_periods_payment_id ON public.access_periods (payment_id)
        WHERE payment_id IS NOT NULL
    """,
    """
    CREATE INDEX ix_access_periods_user_id_ends_at
        ON public.access_periods (user_id, ends_at DESC)
    """,
    *_select_own("access_periods"),
    "ALTER TABLE public.usage_events DROP CONSTRAINT ck_usage_events_kind",
    f"""
    ALTER TABLE public.usage_events ADD CONSTRAINT ck_usage_events_kind
        CHECK (kind IN ({NEW_USAGE_KINDS}))
    """,
    f"""
    INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    VALUES (
        'receipts',
        'receipts',
        false,
        {RECEIPT_FILE_SIZE_LIMIT_BYTES},
        ARRAY['image/jpeg', 'image/png', 'image/webp']
    )
    ON CONFLICT (id) DO UPDATE SET
        public = false,
        file_size_limit = EXCLUDED.file_size_limit,
        allowed_mime_types = EXCLUDED.allowed_mime_types
    """,
)

DOWNGRADE_STATEMENTS: tuple[str, ...] = (
    "DROP TABLE IF EXISTS public.access_periods",
    "DROP TABLE IF EXISTS public.payments",
    "DELETE FROM public.usage_events WHERE kind IN ('payment_submitted', 'access_granted')",
    "ALTER TABLE public.usage_events DROP CONSTRAINT IF EXISTS ck_usage_events_kind",
    f"""
    ALTER TABLE public.usage_events ADD CONSTRAINT ck_usage_events_kind
        CHECK (kind IN ({OLD_USAGE_KINDS}))
    """,
    # Бакет receipts не удаляется: в нём могут быть файлы (Storage API удаляет их отдельно).
)


def upgrade() -> None:
    for statement in UPGRADE_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    # ВНИМАНИЕ: удаляет платежи и периоды доступа.
    for statement in DOWNGRADE_STATEMENTS:
        op.execute(statement)
