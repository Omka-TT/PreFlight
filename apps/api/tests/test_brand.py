"""Профиль канала («Бренд»): сохранение, свой профиль, заполнение из онбординга, контекст ИИ."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import BrandProfile
from app.services.brand import brand_context, context_hash
from tests.conftest import AuthHeaders

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
PROFILE = {
    "niche": "education",
    "niche_details": "  физика   для школьников ",
    "audience": "Школьники 14-17 лет, готовятся к ОРТ",
    "tone": "calm_expert",
    "tone_details": "",
    "goal": "followers",
    "platforms": ["tiktok", "instagram_reels", "tiktok"],
}


def test_empty_profile_then_save_and_read(client: TestClient, auth_headers: AuthHeaders) -> None:
    headers = auth_headers(USER_A)
    empty = client.get("/api/v1/me/brand", headers=headers)
    assert empty.status_code == 200 and empty.json()["filled"] is False

    saved = client.put("/api/v1/me/brand", headers=headers, json=PROFILE)
    assert saved.status_code == 200, saved.text
    body = client.get("/api/v1/me/brand", headers=headers).json()
    assert body["filled"] is True
    assert body["niche_details"] == "физика для школьников"
    assert body["platforms"] == ["tiktok", "instagram_reels"]


def test_user_b_does_not_see_or_change_profile_of_a(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    client.put("/api/v1/me/brand", headers=auth_headers(USER_A), json=PROFILE)
    other = client.get("/api/v1/me/brand", headers=auth_headers(USER_B)).json()
    assert other["filled"] is False
    client.put("/api/v1/me/brand", headers=auth_headers(USER_B), json={"niche": "humor"})
    a = db.get(BrandProfile, USER_A)
    assert a is not None and a.niche == "education"


def test_profile_rejects_unknown_values_and_long_text(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    for body in (
        {"niche": "politics"},
        {"tone": "angry"},
        {"goal": "money"},
        {"platforms": ["vk"]},
        {"audience": "а" * 401},
        {"user_id": str(USER_B)},
    ):
        assert client.put("/api/v1/me/brand", headers=headers, json=body).status_code == 422


def test_onboarding_prefills_profile_once(client: TestClient, auth_headers: AuthHeaders) -> None:
    headers = auth_headers(USER_A)
    body = {
        "accept_terms": True,
        "platforms": ["tiktok"],
        "niche": "games",
        "goal": "first_followers",
    }
    assert client.post("/api/v1/me/onboarding", headers=headers, json=body).status_code == 204
    prefilled = client.get("/api/v1/me/brand", headers=headers).json()
    assert (prefilled["niche"], prefilled["goal"], prefilled["platforms"]) == (
        "games",
        "followers",
        ["tiktok"],
    )
    # Свой профиль автора повторный онбординг не перезаписывает.
    client.put("/api/v1/me/brand", headers=headers, json=PROFILE)
    client.post("/api/v1/me/onboarding", headers=headers, json=body)
    assert client.get("/api/v1/me/brand", headers=headers).json()["niche"] == "education"


def test_context_words_and_hash() -> None:
    row = BrandProfile(
        user_id=USER_A,
        niche="education",
        niche_details="физика",
        audience="школьники",
        tone="calm_expert",
        tone_details="",
        goal="sales",
        platforms=["tiktok"],
    )
    context = brand_context(row)
    assert context == {
        "niche": "образование, физика",
        "audience": "школьники",
        "tone": "спокойный экспертный",
        "goal": "продажи и заявки",
        "platforms": "TikTok",
    }
    assert context_hash(context) == context_hash(dict(reversed(list(context.items()))))
    assert context_hash(None) is None
    assert brand_context(BrandProfile(user_id=USER_A, niche_details="", audience="")) is None
