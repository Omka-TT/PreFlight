"""Авторизация запросов: текущий пользователь берётся только из проверенного JWT."""

import logging
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.jwt_verifier import (
    InvalidTokenError,
    KeyResolutionError,
    TokenVerifier,
    build_jwks_key_resolver,
)

logger = logging.getLogger(__name__)

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: uuid.UUID
    email: str | None


@lru_cache
def get_token_verifier() -> TokenVerifier:
    settings = get_settings()
    secret = settings.supabase_jwt_secret
    return TokenVerifier(
        issuer=settings.supabase_issuer,
        audience=settings.supabase_jwt_audience,
        key_resolver=build_jwks_key_resolver(settings.supabase_jwks_url),
        hs256_secret=secret.get_secret_value() if secret else None,
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
) -> AuthenticatedUser:
    if credentials is None:
        raise _unauthorized("Требуется вход в аккаунт")
    try:
        claims = verifier.verify(credentials.credentials)
    except InvalidTokenError as exc:
        # Причина пишется в лог (без самого токена), чтобы отказ можно было разобрать.
        logger.warning("Токен отклонён", extra={"reason": str(exc), "cause": repr(exc.__cause__)})
        raise _unauthorized(str(exc)) from exc
    except KeyResolutionError as exc:
        logger.error("Не удалось получить ключи подписи JWKS")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Сервис авторизации временно недоступен. Попробуй ещё раз",
        ) from exc
    return AuthenticatedUser(id=claims.user_id, email=claims.email)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


CurrentUser = Annotated[AuthenticatedUser, Depends(get_current_user)]
