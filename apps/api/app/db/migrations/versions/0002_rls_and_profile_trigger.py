"""RLS, права доступа и триггер создания профиля.

Пользователь (роль authenticated) может только читать свои строки. Любая запись идёт
через бэкенд, который подключается напрямую и RLS обходит. Роль anon не имеет доступа.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-13
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Таблица -> столбец с идентификатором владельца.
OWNER_COLUMNS: dict[str, str] = {
    "profiles": "id",
    "projects": "user_id",
    "videos": "user_id",
    "transcripts": "user_id",
    "jobs": "user_id",
    "reports": "user_id",
    "chat_messages": "user_id",
    "user_notes": "user_id",
    "agent_runs": "user_id",
    "results": "user_id",
    "subscriptions": "user_id",
    "usage_counters": "user_id",
}

CREATE_PROFILE_FUNCTION = """
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.profiles (id, email)
    VALUES (NEW.id, NEW.email)
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$
"""


def upgrade() -> None:
    for table, owner_column in OWNER_COLUMNS.items():
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON TABLE public.{table} FROM anon, authenticated")
        op.execute(f"GRANT SELECT ON TABLE public.{table} TO authenticated")
        op.execute(
            f"""
            CREATE POLICY {table}_select_own ON public.{table}
                FOR SELECT TO authenticated
                USING ((SELECT auth.uid()) = {owner_column})
            """
        )

    # Служебная таблица Alembic тоже лежит в public: закрываем её от ролей Data API.
    op.execute("ALTER TABLE public.alembic_version ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON TABLE public.alembic_version FROM anon, authenticated")

    op.execute(CREATE_PROFILE_FUNCTION)
    op.execute(
        "REVOKE EXECUTE ON FUNCTION public.handle_new_user() FROM PUBLIC, anon, authenticated"
    )
    op.execute(
        """
        CREATE TRIGGER on_auth_user_created
            AFTER INSERT ON auth.users
            FOR EACH ROW EXECUTE FUNCTION public.handle_new_user()
        """
    )
    # Профили для аккаунтов, созданных до появления триггера.
    op.execute(
        """
        INSERT INTO public.profiles (id, email)
        SELECT id, email FROM auth.users
        ON CONFLICT (id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users")
    op.execute("DROP FUNCTION IF EXISTS public.handle_new_user()")
    for table in OWNER_COLUMNS:
        op.execute(f"DROP POLICY IF EXISTS {table}_select_own ON public.{table}")
        op.execute(f"REVOKE SELECT ON TABLE public.{table} FROM authenticated")
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.alembic_version DISABLE ROW LEVEL SECURITY")
