"""Окружение Alembic.

Подключение берётся из DATABASE_URL (Session pooler Supabase, порт 5432).
Схема auth принадлежит Supabase: при автогенерации она игнорируется.
"""

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.db.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

IGNORED_SCHEMAS = frozenset({"auth"})


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """Не трогаем объекты схемы auth (в метаданных она есть только ради внешних ключей)."""
    schema = getattr(obj, "schema", None)
    if schema is None and type_ != "table":
        table = getattr(obj, "table", None)
        schema = getattr(table, "schema", None)
    return schema not in IGNORED_SCHEMAS


def include_name(name: str | None, type_: str, parent_names: Any) -> bool:
    if type_ == "schema":
        return name not in IGNORED_SCHEMAS
    return True


def run_migrations_offline() -> None:
    """Режим --sql: печатает SQL без подключения к БД."""
    context.configure(
        dialect_name="postgresql",
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(
        get_settings().sqlalchemy_database_url,
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": 10},
    )
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
