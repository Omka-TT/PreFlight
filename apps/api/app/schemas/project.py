import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mode: Literal["review", "clipping"]
    source_type: Literal["upload", "youtube"]
    source_url: str | None
    title: str
    status: str
    duration: float | None
    created_at: dt.datetime


class ProjectListResponse(BaseModel):
    items: list[ProjectOut]
