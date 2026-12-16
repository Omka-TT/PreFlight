"""Настоящие клиенты распознавания речи (Groq или Cloudflare) и Gemini с ключами и моделями
из .env (воркер и ручные скрипты)."""

from app.core.ai_config import AiConfig
from app.core.config import get_settings
from app.services.model_quota import get_model_quota
from app.services.review import ReviewDeps


def build_review_deps(ai_config: AiConfig) -> ReviewDeps:
    """Бросает ConfigurationError, если ключа или модели нет в .env."""
    # Импорт здесь: SDK Gemini нужен только для настоящего прогона, не для тестов и API.
    from app.services.gemini_client import GeminiVideoModel
    from app.services.transcription import CloudflareTranscriber, GroqTranscriber

    settings = get_settings()
    whisper_model = settings.require_model("whisper_model")
    transcriber: GroqTranscriber | CloudflareTranscriber
    if settings.transcription_provider == "cloudflare":
        transcriber = CloudflareTranscriber(
            account_id=settings.require_model("cloudflare_account_id"),
            api_key=settings.require_secret("cloudflare_ai_token"),
            model=whisper_model,
            config=ai_config.transcription,
        )
    else:
        transcriber = GroqTranscriber(
            api_key=settings.require_secret("groq_api_key"),
            model=whisper_model,
            config=ai_config.transcription,
        )
    video_model = GeminiVideoModel(
        api_key=settings.require_secret("gemini_api_key"),
        model=settings.require_model("gemini_model"),
        fallback_models=settings.gemini_fallback_model_list,
        config=ai_config.ai_review,
        quota=get_model_quota(),
    )
    return ReviewDeps(
        transcriber=transcriber,
        whisper_model=whisper_model,
        video_model=video_model,
        transcription_provider=settings.transcription_provider,
    )
