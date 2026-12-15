"""Сообщения API на языке пользователя (этап 3, 30.11.2026): каталог «русский текст → en, ky».

В коде сообщения остаются на русском (тесты и логи их знают). Перевод — на выходе:
LocaleMiddleware (app/main.py) переводит строки JSON-ответов, точно совпадающие с каталогом
или его шаблонами, если язык запроса (Accept-Language) не русский. Поэтому переводятся и
сообщения, уже сохранённые в базе (ошибки старых задач). Нет в каталоге — остаётся русский.

Не переводятся намеренно: метки источника в отчёте («измерено», «по оценке ИИ» — фронтенд
узнаёт их по значению), тексты бота Telegram для владельца, ошибки настройки сервера.
"""

import re
from collections.abc import Callable

from app.core.locale import Locale

# Русский текст → (английский, кыргызский).
EXACT: dict[str, tuple[str, str]] = {
    # Вход и общие сбои
    "Требуется вход в аккаунт": ("Please sign in", "Аккаунтка кирүү керек"),
    "Сервис авторизации временно недоступен. Попробуй ещё раз": (
        "The sign-in service is temporarily unavailable. Please try again",
        "Кирүү кызматы убактылуу иштебей жатат. Кайра аракет кылып көр",
    ),
    "Хранилище временно недоступно. Попробуй ещё раз": (
        "Storage is temporarily unavailable. Please try again",
        "Сактагыч убактылуу иштебей жатат. Кайра аракет кылып көр",
    ),
    "База данных сейчас перегружена. Попробуй через минуту": (
        "The database is overloaded right now. Try again in a minute",
        "Маалымат базасы азыр ашыкча жүктөлгөн. Бир мүнөттөн кийин кайра аракет кыл",
    ),
    "Слишком много запросов. Подожди минуту": (
        "Too many requests. Wait a minute",
        "Суроо-талаптар өтө көп. Бир мүнөт күт",
    ),
    "Проект не найден": ("Project not found", "Долбоор табылган жок"),
    "Версия не найдена": ("Version not found", "Версия табылган жок"),
    "Подсказка не найдена": ("Tip not found", "Кеңеш табылган жок"),
    # Данные и аккаунт
    "Не удалось удалить данные: хранилище не ответило. Попробуй ещё раз через минуту": (
        "Couldn't delete your data: storage didn't respond. Try again in a minute",
        "Маалыматтар өчүрүлгөн жок: сактагыч жооп берген жок. Бир мүнөттөн кийин кайра аракет кыл",
    ),
    "Данные удалены, но аккаунт удалить не удалось. Попробуй ещё раз через минуту": (
        "Your data is deleted, but the account couldn't be. Try again in a minute",
        "Маалыматтар өчүрүлдү, бирок аккаунт өчүрүлгөн жок. Бир мүнөттөн кийин кайра аракет кыл",
    ),
    # Загрузка и версии
    "Поддерживаются только видео в форматах MP4 и MOV": (
        "Only MP4 and MOV videos are supported",
        "MP4 жана MOV форматындагы видеолор гана колдоого алынат",
    ),
    "Этот файл уже добавлен в проект": (
        "This file is already in the project",
        "Бул файл долбоорго мурунтан эле кошулган",
    ),
    "Файл не найден в хранилище. Загрузи его ещё раз": (
        "The file wasn't found in storage. Upload it again",
        "Файл сактагычтан табылган жок. Аны кайра жүктө",
    ),
    "По ссылке доступна только нарезка длинного видео": (
        "Links only work for clipping long videos",
        "Шилтеме аркылуу узун видеону кесүү гана жеткиликтүү",
    ),
    "Подтверди, что у тебя есть права на это видео": (
        "Confirm that you own the rights to this video",
        "Бул видеого укугуң бар экенин ырастап кой",
    ),
    "Вставь ссылку на видео YouTube": (
        "Paste a link to a YouTube video",
        "YouTube видеосунун шилтемесин кой",
    ),
    "Версии есть только у проверки готового ролика": (
        "Versions are only available for finished-video checks",
        "Версиялар даяр роликти текшерүүдө гана бар",
    ),
    "В проекте нет первой версии": (
        "The project has no first version",
        "Долбоордо биринчи версия жок",
    ),
    "Дождись окончания проверки текущей версии": (
        "Wait for the current version's check to finish",
        "Учурдагы версиянын текшерүүсү бүткөнчө күт",
    ),
    # Проверка ролика
    "Обработка прервалась несколько раз подряд. Нажми «Проверить», чтобы попробовать снова": (
        "Processing was interrupted several times in a row. Tap “Check” to try again",
        "Иштетүү бир нече жолу катары менен үзүлдү. Кайра аракет кылуу үчүн «Текшерүүнү» бас",
    ),
    "Нарезка длинных видео появится в следующих обновлениях": (
        "Clipping long videos is coming in a future update",
        "Узун видеолорду кесүү кийинки жаңыртууларда чыгат",
    ),
    "В проекте нет загруженного видео": (
        "There's no uploaded video in the project",
        "Долбоордо жүктөлгөн видео жок",
    ),
    "Исходник удалён: видео хранится 48 часов после проверки. Загрузи ролик заново, чтобы "
    "проверить ещё раз": (
        "The source was deleted: videos are kept for 48 hours after a check. Upload the video "
        "again to check it once more",
        "Баштапкы файл өчүрүлдү: видео текшерүүдөн кийин 48 саат сакталат. Кайра текшерүү "
        "үчүн роликти кайра жүктө",
    ),
    "Исходник не найден в хранилище. Загрузи видео заново": (
        "The source wasn't found in storage. Upload the video again",
        "Баштапкы файл сактагычтан табылган жок. Видеону кайра жүктө",
    ),
    # Сбои ИИ по коду ошибки (08.12.2026): проверка видео (processing.analysis_error) и тренер
    # (loop.coach_error_message). Без названий моделей и ответов провайдера.
    "AI-анализ временно недоступен. Проверка не списана. Попробуй немного позже": (
        "AI analysis is temporarily unavailable. No check was used. Please try again shortly",
        "ЖИ-талдоо убактылуу жеткиликсиз. Текшерүү чегерилген жок. Бир аздан кийин кайра "
        "аракет кылып көр",
    ),
    "Превышен лимит запросов к AI-анализу. Проверка не списана. Попробуй позже": (
        "The AI analysis request limit has been reached. No check was used. Please try again later",
        "ЖИ-талдоого суроо-талаптардын чеги ашты. Текшерүү чегерилген жок. Кийинчерээк кайра "
        "аракет кылып көр",
    ),
    "Не удалось проанализировать видео. Проверка не списана. Попробуй ещё раз": (
        "Video analysis failed. No check was used. Please try again",
        "Видеону талдоо мүмкүн болгон жок. Текшерүү чегерилген жок. Кайра аракет кылып көр",
    ),
    "AI-тренер временно недоступен. Попробуй ещё раз чуть позже": (
        "The AI coach is temporarily unavailable. Please try again shortly",
        "ЖИ-тренер убактылуу жеткиликсиз. Бир аздан кийин кайра аракет кылып көр",
    ),
    "Слишком много запросов к AI-тренеру. Попробуй чуть позже": (
        "Too many requests to the AI coach. Please try again a little later",
        "ЖИ-тренерге суроо-талаптар өтө көп. Бир аздан кийин кайра аракет кылып көр",
    ),
    "Не удалось получить ответ. Попробуй повторить запрос": (
        "We couldn't get an answer. Please try again",
        "Жооп алуу мүмкүн болгон жок. Кайра аракет кылып көр",
    ),
    "Сервис оценки сейчас недоступен. Нажми «Проверить» ещё раз через несколько минут": (
        "The rating service is unavailable right now. Tap “Check” again in a few minutes",
        "Баалоо кызматы азыр иштебей жатат. Бир нече мүнөттөн кийин «Текшерүүнү» кайра бас",
    ),
    "Не удалось обработать видео. Проверь, что файл открывается, или загрузи другой": (
        "Couldn't process the video. Make sure the file opens, or upload another one",
        "Видео иштетилген жок. Файл ачыларын текшер же башкасын жүктө",
    ),
    "Сервис анализа сейчас перегружен. Проверка не списана. Нажми «Повторить» через несколько "
    "минут": (
        "The analysis service is overloaded right now. No check was used. Tap “Try again” in a "
        "few minutes",
        "Анализ кызматы азыр ашыкча жүктөлгөн. Текшерүү чегерилген жок. Бир нече мүнөттөн "
        "кийин «Кайра аракет кылууну» бас",
    ),
    "Пропала связь с базой во время проверки. Проверка не списана. Нажми «Проверить» ещё раз": (
        "We lost the database connection during the check. No check was used. Tap “Check” again",
        "Текшерүү учурунда база менен байланыш үзүлдү. Текшерүү чегерилген жок. «Текшерүүнү» "
        "кайра бас",
    ),
    "Что-то пошло не так при проверке. Нажми «Проверить» ещё раз": (
        "Something went wrong during the check. Tap “Check” again",
        "Текшерүү учурунда бир нерсе туура эмес болуп калды. «Текшерүүнү» кайра бас",
    ),
    "Модель не вернула корректный ответ. Попробуй ещё раз": (
        "The model didn't return a valid answer. Please try again",
        "Модель туура жооп кайтарган жок. Кайра аракет кылып көр",
    ),
    "Не удалось прочитать видео. Возможно, файл повреждён или это не видео": (
        "Couldn't read the video. The file may be damaged or not a video",
        "Видео окулган жок. Балким, файл бузулган же бул видео эмес",
    ),
    "Сервис распознавания речи недоступен": (
        "The speech recognition service is unavailable",
        "Кепти таануу кызматы иштебей жатат",
    ),
    "Сервис распознавания речи перегружен. Попробуй позже": (
        "The speech recognition service is overloaded. Try again later",
        "Кепти таануу кызматы ашыкча жүктөлгөн. Кийинчерээк аракет кыл",
    ),
    "Отчёта пока нет: нажми «Проверить»": (
        "No report yet: tap “Check”",
        "Азырынча отчёт жок: «Текшерүүнү» бас",
    ),
    "Видео удалено через 48 часов после проверки. Отчёт остаётся доступным": (
        "The video was deleted 48 hours after the check. The report is still available",
        "Видео текшерүүдөн 48 саат өткөндөн кийин өчүрүлдү. Отчёт жеткиликтүү бойдон калат",
    ),
    # Тариф и платная стена
    "Первое сравнение версий бесплатно, дальше — с оплаченным доступом. Оплати доступ на "
    "странице «Тариф»": (
        "Your first version comparison is free; after that you need paid access. Get access on "
        "the Plan page",
        "Версияларды биринчи салыштыруу акысыз, андан ары — төлөнгөн жеткиликтүүлүк менен. "
        "«Тариф» барагында төлө",
    ),
    "Экспорт маркеров — с оплаченным доступом. Оплати доступ на странице «Тариф»": (
        "Marker export needs paid access. Get access on the Plan page",
        "Маркерлерди экспорттоо — төлөнгөн жеткиликтүүлүк менен. «Тариф» барагында төлө",
    ),
    "Личная точность — с оплаченным доступом. Оплати доступ на странице «Тариф»": (
        "Personal accuracy needs paid access. Get access on the Plan page",
        "Жеке тактык — төлөнгөн жеткиликтүүлүк менен. «Тариф» барагында төлө",
    ),
    "С временной почты бесплатные проверки недоступны. Войди с обычной почтой или оплати доступ": (
        "Free checks aren't available for temporary email addresses. Sign in with a regular "
        "email or get paid access",
        "Убактылуу почтадан акысыз текшерүүлөр жеткиликсиз. Кадимки почта менен кир же "
        "жеткиликтүүлүк үчүн төлө",
    ),
    "Дождись окончания проверок, которые уже идут": (
        "Wait for the checks that are already running to finish",
        "Жүрүп жаткан текшерүүлөр бүткөнчө күт",
    ),
    "Оплата временно недоступна. Напиши в поддержку": (
        "Payment is temporarily unavailable. Please contact support",
        "Төлөм убактылуу жеткиликсиз. Колдоо кызматына жаз",
    ),
    "Не удалось создать платёж. Попробуй ещё раз": (
        "Couldn't create the payment. Please try again",
        "Төлөм түзүлгөн жок. Кайра аракет кылып көр",
    ),
    "Платёж не найден": ("Payment not found", "Төлөм табылган жок"),
    "Платёж уже отправлен на проверку": (
        "The payment has already been sent for review",
        "Төлөм мурунтан эле текшерүүгө жөнөтүлгөн",
    ),
    "Платёж уже отправлен на проверку. Дождись решения, потом можно оплатить другой тариф": (
        "The payment has already been sent for review. Wait for the decision, then you can pay "
        "for another plan",
        "Төлөм мурунтан эле текшерүүгө жөнөтүлгөн. Чечимди күт, андан кийин башка тарифти "
        "төлөсөң болот",
    ),
    "Тариф или цена изменились. Открой оплату заново: сумма и код обновятся": (
        "The plan or price has changed. Open the payment again to get the current amount and code",
        "Тариф же баа өзгөрдү. Төлөмдү кайра ач: сумма жана код жаңырат",
    ),
    "Платёж уже отправляется. Подожди минуту": (
        "The payment is already being sent. Wait a minute",
        "Төлөм азыр жөнөтүлүп жатат. Бир мүнөт күт",
    ),
    (
        "Заявка по прошлому платежу могла уже дойти до администратора. Дождись решения или "
        "отправь уведомление ещё раз на странице «Тариф»"
    ): (
        "The request for your previous payment may have already reached the administrator. "
        "Wait for the decision or send the notification again on the Plan page",
        "Мурунку төлөм боюнча өтүнүч администраторго жетип калышы мүмкүн. Чечимди күт же "
        "«Тариф» барагында билдирүүнү кайра жөнөт",
    ),
    (
        "Платёж изменился в другом окне или на другом устройстве. Обнови страницу, чтобы увидеть "
        "актуальный"
    ): (
        "The payment was changed in another window or on another device. Refresh the page to see "
        "the current one",
        "Төлөм башка терезеде же башка түзмөктө өзгөрдү. Учурдагысын көрүү үчүн баракты жаңырт",
    ),
    (
        "Уведомление отправлено, но его статус не сохранился. Не переводи деньги повторно: обнови "
        "страницу через пару минут"
    ): (
        "The notification was sent, but its status wasn't saved. Don't transfer the money again: "
        "refresh the page in a couple of minutes",
        "Билдирүү жөнөтүлдү, бирок анын абалы сакталган жок. Акчаны кайра которбо: бир-эки "
        "мүнөттөн кийин баракты жаңырт",
    ),
    "Чек — картинка JPG, PNG или WebP": (
        "The receipt must be a JPG, PNG or WebP image",
        "Чек — JPG, PNG же WebP сүрөт болушу керек",
    ),
    "Чек должен быть картинкой до 5 МБ": (
        "The receipt must be an image up to 5 MB",
        "Чек 5 МБга чейинки сүрөт болушу керек",
    ),
    "Хранилище не ответило. Попробуй ещё раз": (
        "Storage didn't respond. Please try again",
        "Сактагыч жооп берген жок. Кайра аракет кылып көр",
    ),
    "Не удалось отправить платёж на проверку. Попробуй ещё раз через минуту": (
        "Couldn't send the payment for review. Try again in a minute",
        "Төлөм текшерүүгө жөнөтүлгөн жок. Бир мүнөттөн кийин кайра аракет кыл",
    ),
    # Сравнение, результаты, точность, ссылки
    "Диагностика на основе анализа видео. Не гарантирует результат": (
        "A diagnosis based on video analysis. Results are not guaranteed",
        "Видео анализинин негизиндеги диагностика. Натыйжага кепилдик бербейт",
    ),
    "Приблизительное сравнение: версии проверены разными рубриками": (
        "Approximate comparison: the versions were checked with different rubrics",
        "Болжолдуу салыштыруу: версиялар ар башка рубрикалар менен текшерилген",
    ),
    "Приблизительное сравнение: баллы посчитаны разными формулами": (
        "Approximate comparison: the scores were calculated with different formulas",
        "Болжолдуу салыштыруу: баллдар ар башка формулалар менен эсептелген",
    ),
    "Выбери две разные версии": ("Pick two different versions", "Эки башка версияны танда"),
    "Для сравнения нужны две проверенные версии": (
        "You need two checked versions to compare",
        "Салыштыруу үчүн эки текшерилген версия керек",
    ),
    "Для сравнения: угадывая наугад, можно совпасть примерно в половине случаев.": (
        "For reference: random guessing would match about half the time.",
        "Салыштыруу үчүн: туш келди божомолдоо болжол менен жарым учурда дал келет.",
    ),
    "Совпадение — когда видео и по оценке, и по просмотрам за 48 часов выше твоей медианы на "
    "этой платформе или и там и там ниже. Считается только по твоим видео.": (
        "A match is when a video is above your median on this platform both by score and by "
        "48-hour views, or below on both. Only your own videos count.",
        "Дал келүү — видео баа боюнча да, 48 сааттагы көрүүлөр боюнча да бул платформадагы "
        "сенин медианаңдан жогору болсо, же экөөндө тең төмөн болсо. Сенин видеолоруң гана "
        "эсептелет.",
    ),
    "Укажи просмотры за 48 часов или за 7 дней": (
        "Enter views for 48 hours or 7 days",
        "48 саатта же 7 күндө канча көрүлгөнүн жаз",
    ),
    "Сначала проверь эту версию: результат сравнивается с оценкой": (
        "Check this version first: the result is compared with the score",
        "Адегенде бул версияны текшер: натыйжа баа менен салыштырылат",
    ),
    "Результат не найден": ("Result not found", "Натыйжа табылган жок"),
    "Результат уже сохраняется, обнови страницу": (
        "The result is already being saved, refresh the page",
        "Натыйжа сакталып жатат, баракты жаңыла",
    ),
    "Ссылка недействительна или срок её действия истёк": (
        "This link is invalid or has expired",
        "Шилтеме жарактуу эмес же мөөнөтү бүткөн",
    ),
    "Сначала проверь эту версию: делиться пока нечем": (
        "Check this version first: there's nothing to share yet",
        "Адегенде бул версияны текшер: азырынча бөлүшө турган эч нерсе жок",
    ),
    "Ссылка не найдена": ("Link not found", "Шилтеме табылган жок"),
    "Маркеры по этой ссылке недоступны": (
        "Markers aren't available via this link",
        "Бул шилтеме аркылуу маркерлер жеткиликсиз",
    ),
    # Тренер
    "Карточка не найдена": ("Card not found", "Карточка табылган жок"),
    "Карточка уже использована или срок её действия истёк": (
        "This card has already been used or has expired",
        "Карточка колдонулуп бүткөн же мөөнөтү өткөн",
    ),
    "Отчёта по этому проекту пока нет": (
        "There's no report for this project yet",
        "Бул долбоор боюнча азырынча отчёт жок",
    ),
    "Первое сообщение по этому отчёту уже было. Задай вопрос тренеру": (
        "The first message for this report has already been sent. Ask the coach a question",
        "Бул отчёт боюнча биринчи билдирүү болгон. Тренерге суроо бер",
    ),
    "Совет не найден в отчёте": ("Tip not found in the report", "Кеңеш отчёттон табылган жок"),
    "Диалог стал слишком длинным. Очисти его кнопкой «Новый диалог» и продолжим": (
        "This chat got too long. Clear it with “New chat” and let's continue",
        "Диалог өтө узун болуп кетти. Аны «Жаңы диалог» баскычы менен тазала да, улантабыз",
    ),
    "Не получилось сформулировать ответ. Спроси ещё раз, пожалуйста.": (
        "I couldn't put an answer together. Please ask again.",
        "Жооп түзүлгөн жок. Кайра сураачы.",
    ),
    "Что-то пошло не так. Попробуй ещё раз": (
        "Something went wrong. Please try again",
        "Бир нерсе туура эмес болуп калды. Кайра аракет кылып көр",
    ),
    "Ответ прервался: тренер временно недоступен. Нажми «Повторить»": (
        "The answer was cut off: the coach is temporarily unavailable. Tap “Try again”",
        "Жооп үзүлдү: тренер убактылуу жеткиликсиз. «Кайра аракет кылууну» бас",
    ),
    "Тренер не успел ответить вовремя. Нажми «Повторить»": (
        "The coach didn't answer in time. Tap “Try again”",
        "Тренер өз убагында жооп бере алган жок. «Кайра аракет кылууну» бас",
    ),
    "Смотрю отчёт": ("Reading the report", "Отчётту карап жатам"),
    "Читаю речь": ("Reading the speech", "Кепти окуп жатам"),
    "Смотрю прошлые проверки": ("Looking at past checks", "Мурунку текшерүүлөрдү карап жатам"),
    "Запоминаю": ("Saving a note", "Эсимде сактап жатам"),
    "Готовлю карточку подтверждения": (
        "Preparing a confirmation card",
        "Ырастоо карточкасын даярдап жатам",
    ),
    "Сравниваю версии": ("Comparing versions", "Версияларды салыштырып жатам"),
    "Готовлю карточку с результатом": (
        "Preparing a result card",
        "Натыйжа карточкасын даярдап жатам",
    ),
    "Работаю с данными": ("Working with the data", "Маалыматтар менен иштеп жатам"),
    "Запись в календаре не найдена": (
        "Calendar entry not found",
        "Календардагы жазуу табылган жок",
    ),
    "Выбери проект или напиши идею": (
        "Choose a project or write an idea",
        "Долбоорду танда же идеяны жаз",
    ),
    "В календаре слишком много записей. Удали старые и попробуй снова": (
        "There are too many calendar entries. Delete old ones and try again",
        "Календарда жазуулар өтө көп. Эскилерин өчүрүп, кайра аракет кыл",
    ),
    "Ответ оборвался": ("The answer was cut off", "Жооп үзүлүп калды"),
    "Пустой ответ после обрыва": (
        "Empty answer after a cut-off",
        "Үзүлгөндөн кийин жооп бош болуп калды",
    ),
    (
        "Не могу дать прогноз просмотров или шансов: оценка PreFlight — диагностика, а не "
        "гарантия. Давай разберём, что исправить в ролике: спроси про конкретный совет из отчёта."
    ): (
        "I can't predict views or chances: the PreFlight score is a diagnosis, not a "
        "guarantee. Let's look at what to fix in the video: ask about a specific tip from "
        "the report.",
        "Көрүүлөрдү же мүмкүнчүлүктү алдын ала айта албайм: PreFlight баасы — диагностика, "
        "кепилдик эмес. Келчи, роликте эмнени оңдоону карайлы: отчёттогу белгилүү бир кеңеш "
        "жөнүндө сура.",
    ),
    (
        "В отчёте нет данных для точного ответа на этот вопрос. Спроси про конкретный совет из "
        "отчёта."
    ): (
        "The report has no data for an exact answer to this question. Ask about a specific "
        "tip from the report.",
        "Отчётто бул суроого так жооп берүүгө маалымат жок. Отчёттогу белгилүү бир кеңеш "
        "жөнүндө сура.",
    ),
}

_MINUTES = re.compile(r"^(\d+) (?:минуты|минут|мин)$")
_SECONDS = re.compile(r"^(\d+) (?:секунды|секунд|с)$")


def duration(text: str, locale: Locale) -> str:
    """«3 минуты» → «3 minutes» / «3 мүнөт»; «90 секунд» → «90 seconds» / «90 секунд»."""
    if minutes := _MINUTES.match(text.strip()):
        n = int(minutes.group(1))
        return f"{n} minute{'s' if n != 1 else ''}" if locale == "en" else f"{n} мүнөт"
    if seconds := _SECONDS.match(text.strip()):
        n = int(seconds.group(1))
        return f"{n} second{'s' if n != 1 else ''}" if locale == "en" else f"{n} секунд"
    return text


Render = Callable[[re.Match[str], Locale], str]


def _pattern(
    regex: str, en: str, ky: str, durations: tuple[str, ...] = ()
) -> tuple[re.Pattern[str], Render]:
    compiled = re.compile(f"^{regex}$")

    def render(match: re.Match[str], locale: Locale) -> str:
        values = {
            key: duration(value, locale) if key in durations else value
            for key, value in match.groupdict().items()
        }
        return (en if locale == "en" else ky).format(**values)

    return compiled, render


PATTERNS: list[tuple[re.Pattern[str], Render]] = [
    _pattern(
        r"Бесплатные проверки закончились \((?P<n>\d+) из (?P<m>\d+)\)\. Оплати доступ на "
        r"странице «Тариф», чтобы проверять дальше",
        "You've used all free checks ({n} of {m}). Get access on the Plan page to keep checking",
        "Акысыз текшерүүлөр бүттү ({m} ичинен {n}). Текшерүүнү улантуу үчүн «Тариф» барагында төлө",
    ),
    _pattern(
        r"Проверки этого периода закончились \((?P<n>\d+) из (?P<m>\d+)\)\. Продли доступ на "
        r"странице «Тариф»",
        "You've used all checks for this period ({n} of {m}). Extend access on the Plan page",
        "Бул мөөнөттүн текшерүүлөрү бүттү ({m} ичинен {n}). «Тариф» барагында мөөнөттү узарт",
    ),
    _pattern(
        r"Файл слишком большой: (?P<size>\d+) МБ\. Максимальный размер файла — (?P<max>\d+) МБ",
        "The file is too big: {size} MB. Maximum file size is {max} MB",
        "Файл өтө чоң: {size} МБ. Файлдын эң чоң өлчөмү — {max} МБ",
    ),
    _pattern(
        r"Файл (?P<size>\d+) МБ: бесплатно проверяются файлы до (?P<free>\d+) МБ\. С оплатой — "
        r"до (?P<paid>\d+) МБ\. Сожми видео или оплати доступ на странице «Тариф»",
        "This file is {size} MB: free checks accept files up to {free} MB, paid ones up to "
        "{paid} MB. Compress the video or get access on the Plan page",
        "Файл {size} МБ: акысыз {free} МБ чейинки файлдар текшерилет, төлөм менен — {paid} МБ "
        "чейин. Видеону кыс же «Тариф» барагында төлө",
    ),
    _pattern(
        r"Ролик длиннее (?P<max>.+?): такие пока не проверяем\. Сократи ролик до (?P<cut>.+)",
        "The video is longer than {max}: we don't check videos that long yet. Trim it to {cut}",
        "Ролик {max} узун: мындайларды азырынча текшербейбиз. Роликти {cut} чейин кыскарт",
        durations=("max", "cut"),
    ),
    _pattern(
        r"Ролик длиннее (?P<free>.+?): бесплатно проверяются ролики до (?P<free2>.+?)\. С "
        r"оплатой — до (?P<paid>.+)",
        "The video is longer than {free}: free checks accept videos up to {free2}, paid ones up "
        "to {paid}",
        "Ролик {free} узун: акысыз {free2} чейинки роликтер текшерилет, төлөм менен — {paid} чейин",
        durations=("free", "free2", "paid"),
    ),
    _pattern(
        r"Чек больше (?P<n>\d+) МБ",
        "The receipt is larger than {n} MB",
        "Чек {n} МБдан чоң",
    ),
    _pattern(
        r"Версия (?P<n>\d+) ещё не проверена",
        "Version {n} hasn't been checked yet",
        "{n}-версия азырынча текшериле элек",
    ),
    _pattern(
        r"Приблизительное сравнение: версии проверяли разные модели \((?P<a>[^()]+) и "
        r"(?P<b>[^()]+)\)",
        "Approximate comparison: the versions were checked by different models ({a} and {b})",
        "Болжолдуу салыштыруу: версияларды ар башка моделдер текшерген ({a} жана {b})",
    ),
    _pattern(
        r"Разница меньше (?P<t>[\d.,]+) баллов показана как «без изменений»: столько оценка "
        r"может меняться между проверками одного и того же ролика\.",
        "Differences under {t} points are shown as “no change”: the score can vary that much "
        "between checks of the very same video.",
        "{t} баллдан аз айырма «өзгөрүүсүз» деп көрсөтүлөт: бир эле роликти текшергенде баа "
        "ушунчалык өзгөрүшү мүмкүн.",
    ),
    _pattern(
        r"Из (?P<n>\d+) видео оценка совпала в (?P<k>\d+)\.",
        "The score matched in {k} of {n} videos.",
        "{n} видеонун {k}-да баа дал келди.",
    ),
    _pattern(
        r"Данных пока мало: нужно хотя бы (?P<m>\d+) видео с просмотрами за 48 часов, сейчас "
        r"(?P<n>\d+)\.",
        "Not enough data yet: you need at least {m} videos with 48-hour views, you have {n}.",
        "Маалымат азырынча аз: 48 сааттык көрүүлөрү бар кеминде {m} видео керек, азыр {n}.",
    ),
    _pattern(
        r"Сообщения тренеру на сегодня закончились \((?P<n>\d+) из (?P<m>\d+)\)\. Лимит "
        r"обновится в 00:00 UTC, либо можно улучшить тариф",
        "You're out of coach messages for today ({n} of {m}). The limit resets at 00:00 UTC, or "
        "you can upgrade your plan",
        "Бүгүнкү тренерге билдирүүлөр бүттү ({m} ичинен {n}). Лимит 00:00 UTC убагында "
        "жаңыланат, же тарифти жакшыртсаң болот",
    ),
    _pattern(
        r"Тренер сейчас недоступен \(модели: (?P<models>[^()]+)\)\. Попробуй через пару минут",
        "The coach is unavailable right now (models: {models}). Try again in a couple of minutes",
        "Тренер азыр жеткиликсиз (моделдер: {models}). Бир-эки мүнөттөн кийин аракет кыл",
    ),
    _pattern(
        r"Видео слишком короткое: (?P<d>.+?)\. Минимальная длительность — (?P<m>.+)",
        "The video is too short: {d}. Minimum length is {m}",
        "Видео өтө кыска: {d}. Эң аз узундугу — {m}",
    ),
    _pattern(
        r"Видео слишком длинное: (?P<d>.+?)\. Максимальная длительность — (?P<m>.+)",
        "The video is too long: {d}. Maximum length is {m}",
        "Видео өтө узун: {d}. Эң чоң узундугу — {m}",
    ),
]

_ORIENTATIONS = {
    "вертикальное": ("vertical", "вертикалдуу"),
    "квадратное": ("square", "чарчы"),
    "горизонтальное": ("horizontal", "горизонталдуу"),
}
_SHAPE = re.compile(
    r"^Видео (?P<o>\w+) \((?P<w>\d+)×(?P<h>\d+)\)\. Для этого режима нужно (?P<need>.+) видео$"
)
_DURATION_UNITS = re.compile(r"(\d+) мин(?: (\d+) с)?|(\d+) с")


def _durations_in(text: str, locale: Locale) -> str:
    """«1 мин 30 с», «45 с» внутри сообщений о длине видео."""

    def render(match: re.Match[str]) -> str:
        minutes, seconds, only = match.group(1), match.group(2), match.group(3)
        if only is not None:
            return f"{only} s" if locale == "en" else f"{only} сек"
        tail = (f" {seconds} s" if locale == "en" else f" {seconds} сек") if seconds else ""
        return (f"{minutes} min" if locale == "en" else f"{minutes} мүн") + tail

    return _DURATION_UNITS.sub(render, text)


def translate(text: str, locale: Locale) -> str:
    """Сообщение на языке пользователя; нет в каталоге — исходный русский текст."""
    if locale == "ru" or not text:
        return text
    pair = EXACT.get(text)
    if pair is not None:
        return pair[0] if locale == "en" else pair[1]
    for regex, render in PATTERNS:
        match = regex.match(text)
        if match:
            result = render(match, locale)
            return _durations_in(result, locale) if "Видео" in text else result
    shape = _SHAPE.match(text)
    if shape:
        orientation = _ORIENTATIONS.get(shape["o"], (shape["o"], shape["o"]))
        need = " / ".join(
            (_ORIENTATIONS.get(word, (word, word))[0 if locale == "en" else 1])
            for word in shape["need"].split(" или ")
        )
        if locale == "en":
            return (
                f"The video is {orientation[0]} ({shape['w']}×{shape['h']}). This mode needs a "
                f"{need} video"
            )
        return (
            f"Видео {orientation[1]} ({shape['w']}×{shape['h']}). Бул режим үчүн {need} видео керек"
        )
    return text


def translate_json(value: object, locale: Locale) -> object:
    """Все строки в JSON-структуре (ответ API), совпадающие с каталогом."""
    if locale == "ru":
        return value
    if isinstance(value, str):
        return translate(value, locale)
    if isinstance(value, list):
        return [translate_json(item, locale) for item in value]
    if isinstance(value, dict):
        return {key: translate_json(item, locale) for key, item in value.items()}
    return value
