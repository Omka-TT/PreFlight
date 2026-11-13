import datetime as dt
import uuid

from pydantic import BaseModel

from app.core.plans import PlanName


class UsageOut(BaseModel):
    period: dt.date
    minutes_used: float
    minutes_limit: int


class MeResponse(BaseModel):
    id: uuid.UUID
    email: str | None
    plan: PlanName
    onboarding_completed: bool
    usage: UsageOut
