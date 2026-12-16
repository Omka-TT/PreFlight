"""Транскрипт, ответ Gemini и итоговый отчёт проверки видео (режим A)."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.core.scoring_config import CriterionKey, SubscoreKey

MAX_TEXT_CHARS = 400


def _trim(value: str) -> str:
    """Обрезает слишком длинный текст модели вместо отказа всего ответа."""
    value = " ".join(value.split())
    return value if len(value) <= MAX_TEXT_CHARS else value[: MAX_TEXT_CHARS - 1].rstrip() + "…"


ShortText = Annotated[str, AfterValidator(_trim)]

# ---------- транскрипт ----------


class Word(BaseModel):
    word: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)


class Transcript(BaseModel):
    language: str | None
    text: str
    words: list[Word]
    duration_sec: float | None = None


class SpeechMetrics(BaseModel):
    word_count: int
    words_per_minute: float | None
    first_word_sec: float | None
    speech_ratio: float
    words_in_hook: int


# ---------- ответ Gemini (проверяется Pydantic) ----------


class AiCriterion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    score: int = Field(ge=0, le=100, description="Балл 0-100 по рубрике")
    reason: ShortText = Field(description="Короткое обоснование по-русски, на «ты»")
    evidence_sec: float | None = Field(
        default=None, ge=0, description="Секунда от начала ролика, где видно проблему или пример"
    )
    fix: ShortText = Field(description="Один конкретный совет, что изменить")


class AiCriteria(BaseModel):
    model_config = ConfigDict(extra="ignore")

    hook: AiCriterion
    pace: AiCriterion
    sound: AiCriterion
    subtitles: AiCriterion
    clarity: AiCriterion
    cta: AiCriterion


class AiObservations(BaseModel):
    model_config = ConfigDict(extra="ignore")

    burned_subtitles: Literal["yes", "partial", "no"] = Field(
        description="Есть ли в кадре субтитры или текст речи"
    )
    subtitles_position: Literal["top", "center", "bottom", "mixed", "none", "unsure"] = Field(
        description=(
            "Где в кадре субтитры, по приложенным кадрам: top — верхняя треть, center — "
            "средняя, bottom — нижняя, mixed — меняется, none — субтитров нет, "
            "unsure — не уверен"
        )
    )
    subtitles_position_frames: list[int] = Field(
        default_factory=list,
        max_length=12,
        description="Номера приложенных кадров, на которых видно положение субтитров",
    )
    face_in_first_3s: bool = Field(description="Видно ли лицо человека в первые 3 секунды")
    audio_quality_score: int = Field(
        ge=0,
        le=100,
        description="Разборчивость и чистота голоса на слух; громкость не учитывать",
    )
    audio_issues: list[ShortText] = Field(
        default_factory=list,
        max_length=5,
        description="Проблемы разборчивости и чистоты голоса, до 5 пунктов; без громкости",
    )
    cta_present: bool = Field(description="Есть ли призыв к действию")
    cta_sec: float | None = Field(default=None, ge=0, description="Секунда призыва к действию")
    topic: ShortText = Field(description="Тема ролика одной фразой")


class AiReviewResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    criteria: AiCriteria
    observations: AiObservations

    def texts(self) -> list[str]:
        """Все тексты ответа: для фильтра обещаний."""
        items: list[str] = [self.observations.topic, *self.observations.audio_issues]
        for key in ("hook", "pace", "sound", "subtitles", "clarity", "cta"):
            criterion: AiCriterion = getattr(self.criteria, key)
            items += [criterion.reason, criterion.fix]
        return items


# ---------- расход и стоимость ----------


class CostEstimate(BaseModel):
    duration_sec: float
    whisper_billed_sec: float
    whisper_usd: float
    gemini_input_tokens: int
    gemini_output_tokens: int
    gemini_usd: float
    total_usd: float


class Usage(BaseModel):
    # Модель Gemini, которая реально ответила (может быть запасной).
    gemini_model: str
    audio_sec: float
    whisper_billed_sec: float
    gemini_calls: int
    gemini_input_tokens: int | None
    gemini_output_tokens: int | None
    # Расход в USD: Gemini по ответившей модели и цене на день проверки, речь — по провайдеру.
    # None — цены модели нет в config/ai.yaml (не ноль): см. cost_known.
    estimated_cost_usd: float | None
    gemini_cost_usd: float | None = None
    transcription_cost_usd: float | None = None
    transcription_provider: str | None = None
    cost_known: bool = True


# ---------- итоговый отчёт ----------

SourceLabel = Literal["измерено", "по оценке ИИ", "измерено + по оценке ИИ"]


class CriterionReport(BaseModel):
    key: CriterionKey
    title: str
    score: int
    source: SourceLabel
    measured_score: int | None
    ai_score: int
    reason: str
    evidence_sec: float | None
    fix: str
    # Подписи для интерфейса: «оценка», «по оценке ИИ».
    labels: list[str]


class SubscoreReport(BaseModel):
    key: SubscoreKey
    title: str
    score: int
    note: str | None = None


class AdviceItem(BaseModel):
    # Устойчивый идентификатор: одинаков у версий одного ролика (сравнение на этапе 7).
    id: str
    criterion: CriterionKey
    title: str
    text: str
    evidence_sec: float | None
    # Чем больше, тем сильнее исправление поднимет балл (вес × недобор до 100).
    impact: float
    source: Literal["по оценке ИИ", "измерено"] = "по оценке ИИ"


class MainWeakness(BaseModel):
    """Критерий ниже порога из scoring.yaml: из-за него вердикт не выше «среднего»."""

    title: str = "Главная слабость"
    criterion: CriterionKey
    criterion_title: str
    score: int
    text: str
    evidence_sec: float | None


class ObservationReport(BaseModel):
    key: str
    title: str
    value: str
    label: Literal["по оценке ИИ"] = "по оценке ИИ"


class MeasuredValue(BaseModel):
    key: str
    title: str
    value: str
    label: Literal["измерено", "оценка"] = "измерено"


class ReviewReport(BaseModel):
    score: int
    verdict: Literal["high", "medium", "low"]
    verdict_title: str
    # Пояснение, если вердикт ограничен из-за слабого критерия.
    verdict_note: str | None = None
    main_weakness: MainWeakness | None = None
    disclaimer: str
    calibrated: bool
    calibration_note: str | None
    subscores: list[SubscoreReport]
    criteria: list[CriterionReport]
    advice: list[AdviceItem]
    observations: list[ObservationReport]
    measured: list[MeasuredValue]
    model_versions: dict[str, str]
    usage: Usage | None = None
