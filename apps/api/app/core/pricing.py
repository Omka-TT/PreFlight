"""Цены моделей по датам (USD за 1 млн токенов).

Google меняет цену модели с объявленной даты (Gemini 3.6/3.8 Flash: $0.75/$3.75 до 31.12.2026,
$1.50/$7.50 с 01.01.2027), поэтому у модели — список цен, новая первой:

    gemini-3.6-flash:
      - { since: 2027-01-01, input: 1.50, output: 7.50 }
      - { input: 0.75, output: 3.75 }

Одна цена без даты пишется как раньше: `{ input: 0.30, output: 2.50 }`. Стоимость считается по
модели, которая реально ответила, и по дате запроса. Модели без цены — None (не ноль): расход
неизвестен, токены всё равно записаны.
"""

import datetime as dt
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator


class DatedPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # С какого дня (UTC) действует цена; None — цена по умолчанию (до первой датированной).
    since: dt.date | None = None
    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float | None = Field(default=None, ge=0)
    cache_write: float | None = Field(default=None, ge=0)


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, dict) else value


class PriceSchedule(BaseModel):
    """Цены одной модели, новые первыми."""

    model_config = ConfigDict(frozen=True)

    entries: tuple[DatedPrice, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _wrap(cls, value: Any) -> Any:
        value = _as_list(value)
        return {"entries": value} if isinstance(value, list) else value

    @model_validator(mode="after")
    def _ordered(self) -> "PriceSchedule":
        dated = [entry.since for entry in self.entries if entry.since is not None]
        if dated != sorted(dated, reverse=True):
            raise ValueError("Цены модели — от новой даты к старой")
        if sum(entry.since is None for entry in self.entries) > 1:
            raise ValueError("Цена без даты у модели может быть только одна")
        return self

    def at(self, moment: dt.datetime) -> DatedPrice | None:
        day = (moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)).astimezone(dt.UTC)
        for entry in self.entries:
            if entry.since is None or entry.since <= day.date():
                return entry
        return None


PriceTable = dict[str, Annotated[PriceSchedule, BeforeValidator(_as_list)]]


def price_at(table: PriceTable, model: str | None, moment: dt.datetime) -> DatedPrice | None:
    if not model:
        return None
    schedule = table.get(model)
    return schedule.at(moment) if schedule is not None else None


def token_cost(
    price: DatedPrice,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    """USD; выход у Gemini включает размышление."""
    cache_read = price.cache_read if price.cache_read is not None else price.input
    cache_write = price.cache_write if price.cache_write is not None else price.input
    return (
        input_tokens * price.input
        + cache_read_tokens * cache_read
        + cache_write_tokens * cache_write
        + output_tokens * price.output
    ) / 1_000_000
