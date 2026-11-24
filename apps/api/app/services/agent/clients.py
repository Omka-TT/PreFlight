"""Модель тренера по AGENT_PROVIDER из .env. Ключи и названия моделей — только из .env."""

from app.core.agent_config import AgentConfig
from app.core.config import ConfigurationError, get_settings
from app.services.agent.anthropic_coach import AnthropicCoachModel, make_anthropic_client
from app.services.agent.gemini_coach import GeminiCoachModel, make_coach_sdk_client
from app.services.agent.model import CoachModel
from app.services.model_quota import get_model_quota


def build_coach_model(config: AgentConfig) -> CoachModel:
    """Бросает ConfigurationError, если провайдер, ключ или модель не заданы."""
    settings = get_settings()
    provider = settings.require_agent_provider()
    model = settings.require_model("agent_model")
    if provider == "gemini":
        return GeminiCoachModel(
            client=make_coach_sdk_client(settings.require_secret("gemini_api_key"), config),
            model=model,
            fallback_models=settings.agent_fallback_model_list,
            config=config,
            quota=get_model_quota(),
        )
    if provider == "anthropic":
        if settings.agent_fallback_model_list:
            raise ConfigurationError(
                "AGENT_FALLBACK_MODELS поддерживается только для AGENT_PROVIDER=gemini"
            )
        return AnthropicCoachModel(
            client=make_anthropic_client(settings.require_secret("anthropic_api_key"), config),
            model=model,
            config=config,
        )
    raise ConfigurationError(f"Неизвестный AGENT_PROVIDER: {provider}")
