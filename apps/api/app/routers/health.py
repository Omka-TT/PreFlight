from fastapi import APIRouter

from app import __version__
from app.core.config import get_settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> HealthResponse:
    """Проверка, что API запущен."""
    settings = get_settings()
    return HealthResponse(status="ok", version=__version__, environment=settings.app_env)
