"""Проверка JWT от Supabase Auth: подпись, срок действия, аудитория, издатель.

Модуль не зависит от FastAPI, чтобы его можно было тестировать отдельно.
"""

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

logger = logging.getLogger(__name__)

# Асимметричные алгоритмы, которыми Supabase подписывает токены при включённых signing keys.
ASYMMETRIC_ALGORITHMS: frozenset[str] = frozenset({"ES256", "RS256"})
LEGACY_ALGORITHM = "HS256"
REQUIRED_CLAIMS = ["exp", "sub", "aud", "iss"]

# Возвращает открытый ключ для токена (по kid из заголовка).
KeyResolver = Callable[[str], Any]


class InvalidTokenError(Exception):
    """Токен отсутствует, повреждён, просрочен или выпущен не для нас."""


class KeyResolutionError(Exception):
    """Не удалось получить открытые ключи (сеть, недоступен Supabase)."""


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    email: str | None
    role: str


class TokenVerifier:
    """Проверяет токен доступа.

    Ключ выбирается по алгоритму из заголовка, но набор допустимых алгоритмов для
    каждого типа ключа жёстко задан: открытый ключ из JWKS никогда не используется
    как секрет HS256 (защита от подмены алгоритма).
    """

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        key_resolver: KeyResolver | None,
        hs256_secret: str | None = None,
        # Допуск на расхождение часов с сервером авторизации (поля exp и iat).
        leeway_seconds: int = 30,
    ) -> None:
        self._issuer = issuer
        self._audience = audience
        self._key_resolver = key_resolver
        self._hs256_secret = hs256_secret
        self._leeway = leeway_seconds

    def verify(self, token: str) -> TokenClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Токен повреждён") from exc

        algorithm = header.get("alg")
        key: Any
        if algorithm in ASYMMETRIC_ALGORITHMS and self._key_resolver is not None:
            key = self._key_resolver(token)
        elif algorithm == LEGACY_ALGORITHM and self._hs256_secret:
            key = self._hs256_secret
        else:
            raise InvalidTokenError("Неподдерживаемый алгоритм подписи")

        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=[str(algorithm)],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError as exc:
            raise InvalidTokenError("Срок действия токена истёк") from exc
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("Токен не прошёл проверку") from exc

        try:
            user_id = uuid.UUID(str(payload["sub"]))
        except ValueError as exc:
            raise InvalidTokenError("Некорректный идентификатор пользователя") from exc

        role = payload.get("role")
        if role != "authenticated":
            raise InvalidTokenError("Токен не принадлежит вошедшему пользователю")

        email = payload.get("email")
        return TokenClaims(
            user_id=user_id,
            email=email if isinstance(email, str) and email else None,
            role=role,
        )


def build_jwks_key_resolver(
    jwks_url: str,
    *,
    timeout_seconds: int = 5,
    cache_lifespan_seconds: int = 600,
    attempts: int = 3,
    backoff_seconds: float = 0.5,
) -> KeyResolver:
    """Создаёт функцию получения открытого ключа из JWKS с кешем, таймаутом и повторами."""
    client = PyJWKClient(
        jwks_url,
        cache_keys=True,
        cache_jwk_set=True,
        lifespan=cache_lifespan_seconds,
        timeout=timeout_seconds,
    )

    def resolve(token: str) -> Any:
        for attempt in range(1, attempts + 1):
            try:
                return client.get_signing_key_from_jwt(token).key
            except PyJWKClientConnectionError as exc:
                logger.warning(
                    "Не удалось загрузить JWKS",
                    extra={"attempt": attempt, "attempts": attempts},
                )
                if attempt == attempts:
                    raise KeyResolutionError("Сервис авторизации недоступен") from exc
                time.sleep(backoff_seconds * 2 ** (attempt - 1))
            except PyJWKClientError as exc:
                # Ключа с таким kid нет: токен подписан не нашим проектом.
                raise InvalidTokenError("Неизвестный ключ подписи") from exc
        raise KeyResolutionError("Сервис авторизации недоступен")

    return resolve
