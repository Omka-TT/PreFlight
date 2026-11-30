"""Тексты тренера, которые пишет код (не модель), на трёх языках (этап 3, 30.11.2026).

Язык — язык пользователя из запроса (Accept-Language). Правила промпта остаются русскими:
модель понимает их на любом языке, а отвечает на языке из правила языка (language_rule).
Постоянные сообщения (безопасный ответ, ошибки потока, подписи инструментов) переводит
каталог app/core/messages.py; здесь — тексты, которые код собирает из отчёта.
"""

from dataclasses import dataclass

from app.core.locale import Locale


@dataclass(frozen=True)
class CoachTexts:
    locale: Locale
    # Правило языка вместо «Пиши по-русски, на «ты»,» в первом абзаце промпта.
    language_rule: str
    # Дополнительное правило в конце промпта (для ru — пусто).
    language_tail: str
    greeting_weakness: str  # {criterion}
    greeting_minor: str
    greeting_clear: str  # {strong}
    strong_tail: str  # {strong}
    greeting_offer: str
    what_else_next: str
    what_else_none: str  # {strong}
    what_else_all: str  # {titles}
    next_step_offer: str
    how_to_fix: str  # {title}
    quick_titles: dict[str, str]
    # Метки источника (как их пишет код в ответе тренера) → на языке ответа.
    labels: dict[str, str]


RU = CoachTexts(
    locale="ru",
    language_rule="Пиши по-русски, на «ты»,",
    language_tail="",
    greeting_weakness="Главная слабость — {criterion}. Что исправить по порядку:",
    greeting_minor="Критичных проблем нет. Что можно доработать по порядку:",
    greeting_clear=(
        "Критичных проблем нет: замечаний в отчёте не осталось.{strong} Можно переписать "
        "хук или описание — нажми кнопку ниже."
    ),
    strong_tail=" Сильные стороны: {strong}.",
    greeting_offer=(
        "С чего начнём: перепишу первую фразу — дам 3 варианта — или разберём первый пункт "
        "подробно?"
    ),
    what_else_next="Следующее по отчёту:",
    what_else_none="Замечаний в отчёте нет.{strong}",
    what_else_all="Остальное я уже назвал: {titles}. Других замечаний в отчёте нет.",
    next_step_offer=(
        "Хочешь, перепишу сценарий первых 10 секунд целиком или подберём призыв к действию "
        "для финала?"
    ),
    how_to_fix="Как исправить: {title}",
    quick_titles={
        "compare": "Что улучшилось и что осталось?",
        "priorities": "Что исправить в первую очередь?",
        "rewrite_hook": "Перепиши хук",
        "caption": "Сделай описание и хештеги",
    },
    labels={},
)

_TAIL = """
Язык ответа:
23. Отвечай только {language}, даже если отчёт, речь или правила выше написаны по-русски. \
Фразы-образцы из правил («В отчёте этого нет», «Остальное я уже назвал: …», «без заметных \
изменений») пиши на этом же языке. Названия критериев и советов бери из report как есть \
или переводи по смыслу. Готовые тексты для ролика (варианты первой фразы, текст на экране, \
призыв, описание, хештеги) пиши на языке речи ролика из speech; если речи нет — {language}. \
Ссылки на советы пиши только так: [совет:<id>]. Метки источника не пиши — их ставит код.
"""

EN = CoachTexts(
    locale="en",
    language_rule="Пиши по-английски (English), обращайся на «you»,",
    language_tail=_TAIL.format(language="по-английски (English), просто и по-дружески"),
    greeting_weakness="Main weakness: {criterion}. What to fix, in order:",
    greeting_minor="No critical issues. What you can polish, in order:",
    greeting_clear=(
        "No critical issues: the report has no remarks left.{strong} You can rewrite the "
        "hook or the caption — tap a button below."
    ),
    strong_tail=" Strengths: {strong}.",
    greeting_offer=(
        "Where do we start: I rewrite the first line with 3 options, or we go through the "
        "first point in detail?"
    ),
    what_else_next="Next from the report:",
    what_else_none="The report has no remarks.{strong}",
    what_else_all="I've already covered the rest: {titles}. The report has no other remarks.",
    next_step_offer=(
        "Want me to rewrite the script for the first 10 seconds, or shall we pick a call to "
        "action for the ending?"
    ),
    how_to_fix="How to fix: {title}",
    quick_titles={
        "compare": "What improved and what's left?",
        "priorities": "What should I fix first?",
        "rewrite_hook": "Rewrite the hook",
        "caption": "Write a caption and hashtags",
    },
    labels={
        "измерено": "measured",
        "измерено приблизительно": "measured roughly",
        "по оценке ИИ": "AI estimate",
        "по измерениям и оценке ИИ": "measured + AI estimate",
    },
)

KY = CoachTexts(
    locale="ky",
    language_rule="Пиши на кыргызском языке (кыргызча), обращайся на «сен»,",
    language_tail=_TAIL.format(
        language="на кыргызском языке (кыргызча), жандуу жана түшүнүктүү, без канцелярита"
    ),
    greeting_weakness="Негизги алсыз жери — {criterion}. Эмнени оңдоо керек, ирети менен:",
    greeting_minor="Олуттуу көйгөй жок. Эмнени жакшыртса болот, ирети менен:",
    greeting_clear=(
        "Олуттуу көйгөй жок: отчётто эскертүү калган жок.{strong} Хукту же сүрөттөмөнү кайра "
        "жазса болот — төмөнкү баскычты бас."
    ),
    strong_tail=" Күчтүү жактары: {strong}.",
    greeting_offer=(
        "Эмнеден баштайбыз: биринчи сүйлөмдү кайра жазып, 3 вариант берейинби, же биринчи "
        "пунктту кеңири талдайлыбы?"
    ),
    what_else_next="Отчёт боюнча кийинкиси:",
    what_else_none="Отчётто эскертүү жок.{strong}",
    what_else_all="Калганын мен айтып койдум: {titles}. Отчётто башка эскертүү жок.",
    next_step_offer=(
        "Алгачкы 10 секунддун сценарийин толугу менен кайра жазып берейинби, же финалга "
        "аракетке чакыруу тандайлыбы?"
    ),
    how_to_fix="Кантип оңдойм: {title}",
    quick_titles={
        "compare": "Эмне жакшырды, эмне калды?",
        "priorities": "Биринчи эмнени оңдойм?",
        "rewrite_hook": "Хукту кайра жаз",
        "caption": "Сүрөттөмө жана хештегдер жаз",
    },
    labels={
        "измерено": "өлчөндү",
        "измерено приблизительно": "болжолдуу өлчөндү",
        "по оценке ИИ": "ЖИ баасы боюнча",
        "по измерениям и оценке ИИ": "өлчөө жана ЖИ баасы боюнча",
    },
)

TEXTS: dict[Locale, CoachTexts] = {"ru": RU, "en": EN, "ky": KY}


def coach_texts(locale: Locale) -> CoachTexts:
    return TEXTS.get(locale, RU)
