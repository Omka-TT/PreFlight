"""Согласие с условиями и три шага после регистрации: профиль и заметки тренера."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Profile, UserNote
from tests.conftest import AuthHeaders

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")

BODY = {
    "accept_terms": True,
    "platforms": ["tiktok", "instagram_reels"],
    "niche": "games",
    "goal": "first_followers",
}


def _notes(db: Session, user_id: uuid.UUID) -> dict[str, str]:
    db.expire_all()
    rows = db.scalars(select(UserNote).where(UserNote.user_id == user_id)).all()
    return {row.key: row.value for row in rows}


def test_new_user_has_not_accepted_terms_or_onboarded(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    me = client.get("/api/v1/me", headers=auth_headers(USER_A)).json()

    assert me["terms_accepted"] is False
    assert me["onboarding_completed"] is False


def test_consent_is_saved_once(client: TestClient, db: Session, auth_headers: AuthHeaders) -> None:
    headers = auth_headers(USER_A)
    assert (
        client.post("/api/v1/me/consent", headers=headers, json={"accept_terms": True}).status_code
        == 204
    )
    first = db.get(Profile, USER_A)
    assert first is not None and first.terms_accepted_at is not None
    accepted_at = first.terms_accepted_at

    client.post("/api/v1/me/consent", headers=headers, json={"accept_terms": True})

    db.expire_all()
    again = db.get(Profile, USER_A)
    assert again is not None and again.terms_accepted_at == accepted_at
    assert client.get("/api/v1/me", headers=headers).json()["terms_accepted"] is True


def test_consent_must_be_true(client: TestClient, auth_headers: AuthHeaders) -> None:
    for body in ({"accept_terms": False}, {}):
        response = client.post("/api/v1/me/consent", headers=auth_headers(USER_A), json=body)
        assert response.status_code == 422


def test_onboarding_saves_answers_as_coach_notes_and_consent(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)

    assert client.post("/api/v1/me/onboarding", headers=headers, json=BODY).status_code == 204

    me = client.get("/api/v1/me", headers=headers).json()
    assert me["onboarding_completed"] is True
    assert me["terms_accepted"] is True
    assert _notes(db, USER_A) == {
        "platform": "TikTok, Instagram Reels",
        "niche": "игры",
        "goal": "первые подписчики",
    }
    # Чужие заметки не появились.
    assert _notes(db, USER_B) == {}


def test_onboarding_again_updates_answers_without_duplicates(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    client.post("/api/v1/me/onboarding", headers=headers, json=BODY)

    again = {**BODY, "platforms": ["youtube_shorts"], "niche": "other", "goal": "try"}
    assert client.post("/api/v1/me/onboarding", headers=headers, json=again).status_code == 204

    assert _notes(db, USER_A) == {
        "platform": "YouTube Shorts",
        "niche": "другое",
        "goal": "просто попробовать",
    }


def test_onboarding_rejects_missing_consent_and_unknown_values(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    for body in (
        {**BODY, "accept_terms": False},
        {**BODY, "platforms": []},
        {**BODY, "niche": "crypto"},
        {**BODY, "goal": "money"},
        {**BODY, "user_id": str(USER_B)},
    ):
        response = client.post("/api/v1/me/onboarding", headers=headers, json=body)
        assert response.status_code == 422, body
    assert _notes(db, USER_A) == {}


def test_name_from_onboarding_is_cleaned_and_shown_in_me(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    body = {**BODY, "display_name": "  Аза​мат \n Т.  "}
    assert client.post("/api/v1/me/onboarding", headers=headers, json=body).status_code == 204

    me = client.get("/api/v1/me", headers=headers).json()
    assert me["display_name"] == "Азамат Т."
    # Имя не попадает в заметки тренера (они уходят модели).
    assert "Азамат" not in str(_notes(db, USER_A))
    assert client.get("/api/v1/me", headers=auth_headers(USER_B)).json()["display_name"] is None


def test_onboarding_without_name_keeps_email_fallback(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    assert client.post("/api/v1/me/onboarding", headers=headers, json=BODY).status_code == 204
    assert client.get("/api/v1/me", headers=headers).json()["display_name"] is None


def test_name_can_be_changed_and_cleared_only_for_self(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    put = client.put(
        "/api/v1/me/name", headers=auth_headers(USER_A), json={"display_name": "Айпери"}
    )
    assert put.status_code == 200 and put.json() == {"display_name": "Айпери"}
    assert client.get("/api/v1/me", headers=auth_headers(USER_B)).json()["display_name"] is None
    # Чужой user_id в теле не принимается.
    foreign = client.put(
        "/api/v1/me/name",
        headers=auth_headers(USER_A),
        json={"display_name": "X", "user_id": str(USER_B)},
    )
    assert foreign.status_code == 422
    too_long = client.put(
        "/api/v1/me/name", headers=auth_headers(USER_A), json={"display_name": "я" * 41}
    )
    assert too_long.status_code == 422
    cleared = client.put(
        "/api/v1/me/name", headers=auth_headers(USER_A), json={"display_name": " "}
    )
    assert cleared.json() == {"display_name": None}


def test_locale_is_saved_in_own_profile_only(client: TestClient, auth_headers: AuthHeaders) -> None:
    assert client.get("/api/v1/me", headers=auth_headers(USER_A)).json()["locale"] == "ru"
    saved = client.put("/api/v1/me/locale", headers=auth_headers(USER_A), json={"locale": "ky"})
    assert saved.status_code == 204
    assert client.get("/api/v1/me", headers=auth_headers(USER_A)).json()["locale"] == "ky"
    assert client.get("/api/v1/me", headers=auth_headers(USER_B)).json()["locale"] == "ru"
    wrong = client.put("/api/v1/me/locale", headers=auth_headers(USER_A), json={"locale": "de"})
    assert wrong.status_code == 422


def test_accept_language_is_parsed() -> None:
    from app.core.locale import as_locale, parse_locale

    assert parse_locale("ky") == "ky"
    assert parse_locale("en-US,en;q=0.9,ru;q=0.8") == "en"
    assert parse_locale("de-DE,de;q=0.9") is None
    assert as_locale(None) == "ru"
