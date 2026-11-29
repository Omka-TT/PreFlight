"""Sentry: что не уходит в отчёт об ошибке и когда он выключен."""

from pydantic import SecretStr

from app.core.config import Settings
from app.core.observability import (
    HIDDEN,
    init_sentry,
    scrub_breadcrumb,
    scrub_event,
    scrub_text,
    sentry_options,
)

DSN = "https://public@o1.ingest.sentry.io/2"


def test_secrets_in_text_are_hidden() -> None:
    text = (
        "POST https://api.telegram.org/bot123456:AAH-secret_token/sendMessage failed; "
        "GET https://x.supabase.co/storage/v1/object/sign/videos/a?token=abc.def "
        "Authorization: Bearer eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl "
        "key gsk_abcdefghijklmnop AIzaSyA1234567890abcdefghijk "
        "/api/v1/public/reports/AbCdEfGhIjKlMnOpQrStUv/markers.csv /r/AbCdEfGhIjKlMnOpQrStUv"
    )
    cleaned = scrub_text(text)
    for secret in (
        "AAH-secret_token",
        "token=abc",
        "eyJhbGciOi",
        "gsk_abcdefghijklmnop",
        "AIzaSyA",
        "AbCdEfGhIjKlMnOpQrStUv",
    ):
        assert secret not in cleaned, secret
    assert "api.telegram.org/bot" + HIDDEN in cleaned
    assert "/storage/v1/object/sign/videos/a?" + HIDDEN in cleaned


def test_event_without_body_cookies_headers_locals_and_email() -> None:
    event = {
        "request": {
            "url": "https://api.example.com/api/v1/me?x=1",
            "data": {"text": "речь пользователя"},
            "cookies": {"sb": "1"},
            "query_string": "token=1",
            "headers": {"Authorization": "Bearer abc", "User-Agent": "test"},
        },
        "user": {"id": "u1", "email": "a@example.com", "ip_address": "1.2.3.4"},
        "exception": {
            "values": [
                {
                    "value": "Ошибка https://api.telegram.org/bot1:AAA/getUpdates",
                    "stacktrace": {"frames": [{"function": "f", "vars": {"transcript": "речь"}}]},
                }
            ]
        },
        "extra": {"email": "a@example.com", "job_id": "j1"},
    }

    cleaned = scrub_event(event)

    assert "data" not in cleaned["request"] and "cookies" not in cleaned["request"]
    assert "query_string" not in cleaned["request"]
    assert cleaned["request"]["headers"] == {"Authorization": HIDDEN, "User-Agent": "test"}
    assert cleaned["request"]["url"].endswith("?" + HIDDEN)
    assert cleaned["user"] == {"id": "u1"}
    frame = cleaned["exception"]["values"][0]["stacktrace"]["frames"][0]
    assert "vars" not in frame
    assert "AAA" not in cleaned["exception"]["values"][0]["value"]
    assert cleaned["extra"] == {"email": HIDDEN, "job_id": "j1"}
    assert "речь" not in str(cleaned)


def test_breadcrumb_without_query() -> None:
    crumb = {
        "category": "httplib",
        "data": {"url": "https://x.supabase.co/a?token=1", "http.query": "token=1"},
    }
    cleaned = scrub_breadcrumb(crumb)
    assert "http.query" not in cleaned["data"]
    assert "token=1" not in str(cleaned)


def test_sentry_is_off_without_dsn_and_in_tests() -> None:
    assert sentry_options(Settings(sentry_dsn=None), "api") is None
    # Под pytest Sentry не включается даже с DSN: тесты не шлют события.
    assert sentry_options(Settings(sentry_dsn=SecretStr(DSN)), "api") is None
    assert init_sentry(Settings(sentry_dsn=SecretStr(DSN)), "worker") is False


def test_options_keep_personal_data_and_locals_out() -> None:
    # Явно, без SENTRY_ENVIRONMENT из .env разработчика.
    settings = Settings(
        sentry_dsn=SecretStr(DSN),
        app_env="production",
        sentry_environment=None,
        sentry_traces_sample_rate=0.0,
    )
    options = sentry_options(settings, "worker", in_tests=False)
    assert options is not None
    assert options["send_default_pii"] is False
    assert options["include_local_variables"] is False
    assert options["max_request_body_size"] == "never"
    assert options["environment"] == "production" and options["traces_sample_rate"] == 0.0
    assert options["before_send"] is scrub_event
    assert sentry_options(Settings(sentry_dsn=SecretStr("off")), "api", in_tests=False) is None
