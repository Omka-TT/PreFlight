"""Вспомогательные функции для тестов: ключи и токены в формате Supabase Auth."""

import datetime as dt
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

ISSUER = "https://test-project.supabase.co/auth/v1"
AUDIENCE = "authenticated"


def generate_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def make_token(
    key: Any,
    user_id: uuid.UUID | str,
    *,
    email: str | None = "user@example.com",
    expires_in: int = 3600,
    audience: str = AUDIENCE,
    issuer: str = ISSUER,
    role: str = "authenticated",
    algorithm: str = "ES256",
    omit: tuple[str, ...] = (),
) -> str:
    now = dt.datetime.now(dt.UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "aud": audience,
        "iss": issuer,
        "iat": int(now.timestamp()),
        "exp": int((now + dt.timedelta(seconds=expires_in)).timestamp()),
    }
    for claim in omit:
        payload.pop(claim, None)
    return jwt.encode(payload, key, algorithm=algorithm, headers={"kid": "test-key"})
