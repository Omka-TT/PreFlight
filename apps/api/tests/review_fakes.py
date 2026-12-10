"""Подменные Groq и Gemini для тестов: без сети и без ключей."""

import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.schemas.review import Transcript, Word
from app.services.ai_review import ModelReply


def ai_payload(score: int = 70, **criterion_overrides: dict[str, Any]) -> dict[str, Any]:
    """Корректный ответ модели. criterion_overrides меняет поля отдельных критериев."""
    criteria: dict[str, Any] = {}
    for key in ("hook", "pace", "sound", "subtitles", "clarity", "cta"):
        criteria[key] = {
            "score": score,
            "reason": f"Обоснование для {key}.",
            "evidence_sec": 1.0,
            "fix": f"Совет для {key}.",
        }
        criteria[key].update(criterion_overrides.get(key, {}))
    return {
        "criteria": criteria,
        "observations": {
            "burned_subtitles": "partial",
            "subtitles_position": "bottom",
            "subtitles_position_frames": [1, 2],
            "face_in_first_3s": True,
            "audio_quality_score": 60,
            "audio_issues": ["музыка заглушает голос"],
            "cta_present": True,
            "cta_sec": 50.0,
            "topic": "Обзор нового приложения",
        },
    }


@dataclass
class FakeSession:
    replies: list[str]
    prompts: list[str] = field(default_factory=list)
    system_instructions: list[str] = field(default_factory=list)

    def generate(
        self, *, system_instruction: str, prompt: str, frames: Sequence[Any] | None = None
    ) -> ModelReply:
        if frames is not None:
            self.frames = list(frames)
            if self.owner is not None:
                self.owner.frames = list(frames)
        self.system_instructions.append(system_instruction)
        self.prompts.append(prompt)
        text = self.replies.pop(0) if self.replies else self.last
        self.last = text
        return ModelReply(text=text, input_tokens=1000, output_tokens=200, model_version="fake-1")

    last: str = ""
    frames: list[Any] = field(default_factory=list)
    owner: "FakeVideoModel | None" = None


@dataclass
class FakeVideoModel:
    replies: list[str]
    opened: list[Path] = field(default_factory=list)
    mime_types: list[str] = field(default_factory=list)
    closed: int = 0
    schema: dict[str, Any] | None = None
    session: FakeSession | None = None
    frames: list[Any] = field(default_factory=list)
    unavailable: Exception | None = None

    @property
    def model(self) -> str:
        return "fake-model"

    def ensure_available(self) -> None:
        if self.unavailable is not None:
            raise self.unavailable

    @contextmanager
    def open_video(
        self,
        video_path: Path,
        mime_type: str,
        *,
        response_schema: dict[str, Any],
        frames: Sequence[Any] = (),
    ) -> Iterator[FakeSession]:
        self.opened.append(video_path)
        self.mime_types.append(mime_type)
        self.schema = response_schema
        self.frames = list(frames)
        self.session = FakeSession(list(self.replies), owner=self)
        try:
            yield self.session
        finally:
            self.closed += 1


def replies(*payloads: dict[str, Any] | str) -> list[str]:
    return [
        item if isinstance(item, str) else json.dumps(item, ensure_ascii=False) for item in payloads
    ]


@dataclass
class FakeTranscriber:
    words: list[tuple[str, float, float]]
    calls: int = 0

    def transcribe(self, audio_path: Path, language: str | None) -> Transcript:
        self.calls += 1
        assert audio_path.is_file()
        return Transcript(
            language=language or "ru",
            text=" ".join(word for word, _s, _e in self.words),
            words=[Word(word=w, start=s, end=e) for w, s, e in self.words],
        )
