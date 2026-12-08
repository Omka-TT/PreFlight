"""Тексты отчёта, которые пишет код (не ИИ), на трёх языках (этап 3, 30.11.2026).

Язык отчёта — язык пользователя при постановке проверки (jobs.payload.report_language).
Метки источника («измерено», «по оценке ИИ», «оценка») — ключи данных: фронтенд узнаёт их
по значению и показывает на своём языке, поэтому они здесь не переводятся.
"""

from dataclasses import dataclass, field

from app.core.locale import Locale


@dataclass(frozen=True)
class ReportTexts:
    locale: Locale
    disclaimer: str
    calibration_note: str
    main_weakness_title: str
    criteria: dict[str, str]
    subscores: dict[str, str]
    verdicts: dict[str, str]
    subtitle_values: dict[str, str]
    subtitle_positions: dict[str, str]
    orientations: dict[str, str]
    yes: str
    no: str
    trend_note: str
    cta_cap_label: str  # {cap}
    verdict_note: str  # {criterion}, {limit}
    advice_at: str  # {time}
    advice_at_end: str  # {time}
    loudness_title: str
    loudness_text: str  # {lufs}
    weakness_text: str  # {title}, {score}, {reason}
    out_of_100: str  # {score}
    frames: str  # {numbers}
    cta_at: str  # {sec}
    observation_titles: dict[str, str]
    measured_titles: dict[str, str]
    seconds: str  # {value}
    about: str  # {value}
    wpm: str  # {value}
    first_word: str  # {value}
    hidden_promise: str
    decimal_comma: bool = True
    extra: dict[str, str] = field(default_factory=dict)

    def number(self, value: float, digits: int = 1) -> str:
        """Десятичная запятая и знак «−» (ru, ky) или точка (en)."""
        text = f"{value:.{digits}f}"
        if self.decimal_comma:
            text = text.replace(".", ",")
        return text.replace("-", "−")


RU = ReportTexts(
    locale="ru",
    disclaimer="Диагностика на основе анализа видео. Не гарантирует результат",
    calibration_note="Не откалибровано: веса оценки пока не проверены на реальных просмотрах",
    main_weakness_title="Главная слабость",
    criteria={
        "hook": "Хук",
        "pace": "Темп",
        "sound": "Звук",
        "subtitles": "Субтитры",
        "clarity": "Ясность темы",
        "cta": "Призыв к действию",
    },
    subscores={
        "hook": "Хук",
        "flow": "Темп",
        "value": "Ценность",
        "trend": "Актуальность форматов",
    },
    verdicts={
        "high": "Высокий потенциал",
        "medium": "Средний потенциал",
        "low": "Низкий потенциал",
    },
    subtitle_values={"yes": "есть", "partial": "частично", "no": "нет"},
    subtitle_positions={
        "top": "вверху",
        "center": "по центру",
        "bottom": "внизу",
        "mixed": "меняется",
        "none": "нет субтитров",
        "unsure": "не уверен",
    },
    orientations={
        "vertical": "вертикальный",
        "square": "квадратный",
        "horizontal": "горизонтальный",
    },
    yes="да",
    no="нет",
    trend_note="приблизительная оценка",
    cta_cap_label="не выше {cap}: призыва нет",
    verdict_note="Вердикт не выше «среднего»: критерий «{criterion}» ниже {limit}",
    advice_at="На {time}",
    advice_at_end="В конце ролика (около {time})",
    loudness_title="Громкость",
    loudness_text=(
        "Общая громкость {lufs} LUFS ниже типичного уровня для соцсетей (ориентир справочный). "
        "Если голос слышен нормально, смотри на баланс голоса и фона."
    ),
    weakness_text="{title}: {score} из 100. {reason}",
    out_of_100="{score} из 100",
    frames="кадры {numbers}",
    cta_at="есть, на {sec} с",
    observation_titles={
        "topic": "Тема",
        "burned_subtitles": "Субтитры в кадре",
        "subtitles_position": "Положение субтитров",
        "face_in_first_3s": "Лицо в первые 3 секунды",
        "audio_quality": "Разборчивость и чистота голоса на слух",
        "cta": "Призыв к действию",
    },
    measured_titles={
        "duration": "Длительность",
        "resolution": "Кадр",
        "cuts": "Склейки",
        "avg_shot": "Средняя длина плана",
        "loudness": "Громкость",
        "loudness_range": "Разброс громкости",
        "true_peak": "Истинный пик",
        "overload": "Перегруз",
        "silence": "Доля тишины",
        "audio": "Звуковая дорожка",
        "wpm": "Скорость речи",
        "first_word": "Первое слово",
    },
    seconds="{value} с",
    about="около {value}",
    wpm="{value} слов/мин",
    first_word="на {value} с",
    hidden_promise="Формулировка скрыта: в ней было обещание результата.",
    extra={"cta_present": "есть"},
)

EN = ReportTexts(
    locale="en",
    disclaimer="A diagnosis based on video analysis. Results are not guaranteed",
    calibration_note="Not calibrated: the score weights haven't been tested on real views yet",
    main_weakness_title="Main weakness",
    criteria={
        "hook": "Hook",
        "pace": "Pacing",
        "sound": "Sound",
        "subtitles": "Captions",
        "clarity": "Clear topic",
        "cta": "Call to action",
    },
    subscores={"hook": "Hook", "flow": "Pacing", "value": "Value", "trend": "Format relevance"},
    verdicts={"high": "High potential", "medium": "Medium potential", "low": "Low potential"},
    subtitle_values={"yes": "yes", "partial": "partly", "no": "no"},
    subtitle_positions={
        "top": "top",
        "center": "center",
        "bottom": "bottom",
        "mixed": "varies",
        "none": "no captions",
        "unsure": "not sure",
    },
    orientations={"vertical": "vertical", "square": "square", "horizontal": "horizontal"},
    yes="yes",
    no="no",
    trend_note="rough estimate",
    cta_cap_label="capped at {cap}: no call to action",
    verdict_note="Verdict capped at “medium”: the “{criterion}” criterion is below {limit}",
    advice_at="At {time}",
    advice_at_end="At the end of the video (around {time})",
    loudness_title="Loudness",
    loudness_text=(
        "Overall loudness of {lufs} LUFS is below the typical level for social media (a rough "
        "reference). If the voice sounds fine, focus on the balance between voice and background."
    ),
    weakness_text="{title}: {score} out of 100. {reason}",
    out_of_100="{score} out of 100",
    frames="frames {numbers}",
    cta_at="yes, at {sec} s",
    observation_titles={
        "topic": "Topic",
        "burned_subtitles": "On-screen captions",
        "subtitles_position": "Caption position",
        "face_in_first_3s": "Face in the first 3 seconds",
        "audio_quality": "Voice clarity by ear",
        "cta": "Call to action",
    },
    measured_titles={
        "duration": "Length",
        "resolution": "Frame",
        "cuts": "Cuts",
        "avg_shot": "Average shot length",
        "loudness": "Loudness",
        "loudness_range": "Loudness range",
        "true_peak": "True peak",
        "overload": "Clipping",
        "silence": "Silence share",
        "audio": "Audio track",
        "wpm": "Speech rate",
        "first_word": "First word",
    },
    seconds="{value} s",
    about="about {value}",
    wpm="{value} words/min",
    first_word="at {value} s",
    hidden_promise="Wording hidden: it promised a result.",
    decimal_comma=False,
    extra={"cta_present": "yes"},
)

KY = ReportTexts(
    locale="ky",
    disclaimer="Видео анализинин негизиндеги диагностика. Натыйжага кепилдик бербейт",
    calibration_note=(
        "Калибрленген эмес: баанын салмактары чыныгы көрүүлөрдө азырынча текшерилген эмес"
    ),
    main_weakness_title="Негизги алсыз жери",
    criteria={
        "hook": "Хук",
        "pace": "Темп",
        "sound": "Үн",
        "subtitles": "Субтитрлер",
        "clarity": "Теманын түшүнүктүүлүгү",
        "cta": "Аракетке чакыруу",
    },
    subscores={
        "hook": "Хук",
        "flow": "Темп",
        "value": "Баалуулук",
        "trend": "Форматтын актуалдуулугу",
    },
    verdicts={"high": "Жогорку потенциал", "medium": "Орточо потенциал", "low": "Төмөн потенциал"},
    subtitle_values={"yes": "бар", "partial": "жарым-жартылай", "no": "жок"},
    subtitle_positions={
        "top": "жогоруда",
        "center": "ортосунда",
        "bottom": "ылдыйда",
        "mixed": "өзгөрүп турат",
        "none": "субтитр жок",
        "unsure": "так эмес",
    },
    orientations={"vertical": "вертикалдуу", "square": "чарчы", "horizontal": "горизонталдуу"},
    yes="бар",
    no="жок",
    trend_note="болжолдуу баа",
    cta_cap_label="{cap} баллдан жогору эмес: чакыруу жок",
    verdict_note="Вердикт «орточодон» жогору эмес: «{criterion}» критерийи {limit} баллдан төмөн",
    advice_at="{time} убагында",
    advice_at_end="Роликтин аягында ({time} чамасында)",
    loudness_title="Үндүн катуулугу",
    loudness_text=(
        "Жалпы катуулук {lufs} LUFS — соцтармактар үчүн кадимки деңгээлден төмөн (болжолдуу "
        "ориентир). Үн жакшы угулса, үн менен фондун тең салмактуулугуна көңүл бур."
    ),
    weakness_text="{title}: 100дөн {score}. {reason}",
    out_of_100="100дөн {score}",
    frames="кадрлар {numbers}",
    cta_at="бар, {sec}-секундада",
    observation_titles={
        "topic": "Тема",
        "burned_subtitles": "Кадрдагы субтитрлер",
        "subtitles_position": "Субтитрлердин орду",
        "face_in_first_3s": "Алгачкы 3 секунддагы жүз",
        "audio_quality": "Үндүн тазалыгы жана угулушу",
        "cta": "Аракетке чакыруу",
    },
    measured_titles={
        "duration": "Узундугу",
        "resolution": "Кадр",
        "cuts": "Кесиндилер",
        "avg_shot": "Пландын орточо узундугу",
        "loudness": "Катуулук",
        "loudness_range": "Катуулуктун айырмасы",
        "true_peak": "Чыныгы чоку",
        "overload": "Ашыкча жүктөлүү",
        "silence": "Тынчтыктын үлүшү",
        "audio": "Үн жолу",
        "wpm": "Кептин ылдамдыгы",
        "first_word": "Биринчи сөз",
    },
    seconds="{value} с",
    about="{value} чамасында",
    wpm="{value} сөз/мүн",
    first_word="{value} с учурунда",
    hidden_promise="Сөз айкашы жашырылды: анда натыйжа убада кылынган.",
    extra={"cta_present": "бар"},
)

TEXTS: dict[Locale, ReportTexts] = {"ru": RU, "en": EN, "ky": KY}

# Язык ответа ИИ в рубрике (правило 3 системной инструкции Gemini).
AI_LANGUAGE_RULE: dict[Locale, str] = {
    "ru": "Пиши по-русски, коротко и дружелюбно, обращайся на «ты».",
    "en": (
        "Все тексты для автора (reason, fix, topic, audio_issues) пиши по-английски (English), "
        "коротко и дружелюбно, обращайся на «you». Никаких обещаний результата "
        "(guaranteed, go viral, millions of views)."
    ),
    "ky": (
        "Все тексты для автора (reason, fix, topic, audio_issues) пиши на кыргызском языке "
        "(кыргызча), простым живым языком, обращайся на «сен». Названия брендов и игр не "
        "переводи. Натыйжаны убада кылба (кепилдик берем, сөзсүз тарайт, миллион көрүү)."
    ),
}


def texts(locale: Locale) -> ReportTexts:
    return TEXTS.get(locale, RU)
