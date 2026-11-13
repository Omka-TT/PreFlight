import base64
import hashlib
import hmac
import json
import time
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.jwt_verifier import InvalidTokenError, TokenVerifier
from tests.jwt_helpers import AUDIENCE, ISSUER, generate_key, make_token

HS256_SECRET = "test-secret-that-is-long-enough-for-hs256-signing"


@pytest.fixture(scope="module")
def key() -> ec.EllipticCurvePrivateKey:
    return generate_key()


@pytest.fixture
def verifier(key: ec.EllipticCurvePrivateKey) -> TokenVerifier:
    public_key = key.public_key()
    return TokenVerifier(issuer=ISSUER, audience=AUDIENCE, key_resolver=lambda _token: public_key)


def test_valid_token_returns_claims(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()

    claims = verifier.verify(make_token(key, user_id, email="a@example.com"))

    assert claims.user_id == user_id
    assert claims.email == "a@example.com"
    assert claims.role == "authenticated"


def test_expired_token_is_rejected(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey
) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(key, uuid.uuid4(), expires_in=-120))


def test_wrong_audience_is_rejected(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey
) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(key, uuid.uuid4(), audience="other-app"))


def test_wrong_issuer_is_rejected(verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey) -> None:
    token = make_token(key, uuid.uuid4(), issuer="https://evil.supabase.co/auth/v1")

    with pytest.raises(InvalidTokenError):
        verifier.verify(token)


@pytest.mark.parametrize("claim", ["exp", "aud", "iss", "sub"])
def test_missing_required_claim_is_rejected(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey, claim: str
) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(key, uuid.uuid4(), omit=(claim,)))


def test_token_signed_with_another_key_is_rejected(verifier: TokenVerifier) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(generate_key(), uuid.uuid4()))


def test_non_authenticated_role_is_rejected(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey
) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(key, uuid.uuid4(), role="service_role"))


def test_non_uuid_subject_is_rejected(
    verifier: TokenVerifier, key: ec.EllipticCurvePrivateKey
) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify(make_token(key, "not-a-uuid"))


def test_garbage_token_is_rejected(verifier: TokenVerifier) -> None:
    with pytest.raises(InvalidTokenError):
        verifier.verify("not.a.token")


def test_hs256_is_rejected_when_no_secret_is_configured(verifier: TokenVerifier) -> None:
    token = make_token(HS256_SECRET, uuid.uuid4(), algorithm="HS256")

    with pytest.raises(InvalidTokenError):
        verifier.verify(token)


def _forge_hs256(secret: bytes, payload: dict[str, object]) -> str:
    """Собирает токен HS256 вручную: PyJWT сам отказывается подписывать открытым ключом."""

    def encode(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    header = encode(json.dumps({"alg": "HS256", "typ": "JWT", "kid": "test-key"}).encode())
    body = encode(json.dumps(payload).encode())
    signature = hmac.new(secret, f"{header}.{body}".encode(), hashlib.sha256).digest()
    return f"{header}.{body}.{encode(signature)}"


@pytest.mark.parametrize("hs256_secret", [None, HS256_SECRET])
def test_public_key_cannot_be_used_as_hs256_secret(
    key: ec.EllipticCurvePrivateKey, hs256_secret: str | None
) -> None:
    """Подмена алгоритма: токен HS256, «подписанный» открытым ключом, не проходит."""
    public_key = key.public_key()
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    verifier = TokenVerifier(
        issuer=ISSUER,
        audience=AUDIENCE,
        key_resolver=lambda _token: public_key,
        hs256_secret=hs256_secret,
    )
    forged = _forge_hs256(
        public_pem,
        {
            "sub": str(uuid.uuid4()),
            "role": "authenticated",
            "aud": AUDIENCE,
            "iss": ISSUER,
            "exp": int(time.time()) + 3600,
        },
    )

    with pytest.raises(InvalidTokenError):
        verifier.verify(forged)


def test_legacy_hs256_works_when_secret_is_configured() -> None:
    verifier = TokenVerifier(
        issuer=ISSUER, audience=AUDIENCE, key_resolver=None, hs256_secret=HS256_SECRET
    )
    user_id = uuid.uuid4()

    claims = verifier.verify(make_token(HS256_SECRET, user_id, algorithm="HS256"))

    assert claims.user_id == user_id
