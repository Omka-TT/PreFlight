"""Клиент Supabase Storage: подписанные ссылки, сведения о файле, скачивание, удаление.

Используется ключ service role, поэтому путь к файлу всегда формирует бэкенд
(см. services/uploads.py) и никогда не принимает от клиента.
"""

import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from app.core.config import ConfigurationError, get_settings

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 15.0
# Скачивание исходника воркером: соединение 15 с, между порциями данных до 60 с.
DOWNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=15.0)
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 0.5


class StorageError(Exception):
    """Хранилище недоступно или вернуло неожиданный ответ."""


class StorageObjectMissing(StorageError):
    """Файла по этому пути нет."""


@dataclass(frozen=True)
class StoredObject:
    size_bytes: int
    content_type: str | None


class Storage(Protocol):
    def create_signed_upload_url(self, path: str) -> str:
        """Ссылка, по которой браузер может загрузить один файл по этому пути."""
        ...

    def get_object_info(self, path: str) -> StoredObject | None:
        """Сведения о файле или None, если файла нет."""
        ...

    def delete_object(self, path: str) -> None: ...

    def create_signed_download_url(self, path: str, expires_in_sec: int) -> str:
        """Временная ссылка на чтение одного файла (плеер в отчёте)."""
        ...

    def download_to(self, path: str, target: Path, max_bytes: int) -> int:
        """Скачивает файл в target и возвращает размер. Больше max_bytes — ошибка."""
        ...


class CoverStorage(Protocol):
    """Бакет обложек: загрузка с бэкенда и пакетные операции (одно обращение на список)."""

    def upload_bytes(self, path: str, data: bytes, content_type: str) -> None: ...

    def create_signed_download_urls(self, paths: list[str], expires_in_sec: int) -> dict[str, str]:
        """Ссылки на чтение по путям; путь без файла в ответ не попадает."""
        ...

    def delete_objects(self, paths: list[str]) -> None: ...


class SupabaseStorage:
    def __init__(
        self,
        *,
        base_url: str,
        service_key: str,
        bucket: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._storage_url = f"{base_url.rstrip('/')}/storage/v1"
        self._bucket = bucket
        self._client = client or httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS)
        self._headers = {"apikey": service_key, "Authorization": f"Bearer {service_key}"}

    def create_signed_upload_url(self, path: str) -> str:
        response = self._request("POST", f"/object/upload/sign/{self._object_path(path)}", json={})
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("create_signed_upload_url", response)
        relative_url = _json_object(response).get("url")
        if not isinstance(relative_url, str) or "token=" not in relative_url:
            raise StorageError("Хранилище не вернуло ссылку на загрузку")
        return f"{self._storage_url}{relative_url}"

    def get_object_info(self, path: str) -> StoredObject | None:
        response = self._request("GET", f"/object/info/{self._object_path(path)}")
        if _is_not_found(response):
            return None
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("get_object_info", response)
        body = _json_object(response)
        metadata = body.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        size = body.get("size", metadata.get("size"))
        if isinstance(size, bool) or not isinstance(size, int):
            raise StorageError("Хранилище не вернуло размер файла")
        content_type = body.get("content_type") or metadata.get("mimetype")
        return StoredObject(
            size_bytes=size,
            content_type=content_type if isinstance(content_type, str) else None,
        )

    def delete_object(self, path: str) -> None:
        response = self._request("DELETE", f"/object/{self._bucket}", json={"prefixes": [path]})
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("delete_object", response)

    def upload_bytes(self, path: str, data: bytes, content_type: str) -> None:
        """Загрузка небольшого файла (обложки) с перезаписью: повторная проверка той же версии."""
        url = f"{self._storage_url}/object/{self._object_path(path)}"
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.post(
                    url,
                    content=data,
                    headers={**self._headers, "Content-Type": content_type, "x-upsert": "true"},
                )
            except httpx.TransportError as exc:
                last_error = exc
            else:
                if response.status_code == httpx.codes.OK:
                    return
                if response.status_code < httpx.codes.INTERNAL_SERVER_ERROR:
                    raise self._unexpected("upload_bytes", response)
                last_error = self._unexpected("upload_bytes", response)
            if attempt < MAX_ATTEMPTS:
                time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
        raise StorageError("Хранилище недоступно") from last_error

    def delete_objects(self, paths: list[str]) -> None:
        if not paths:
            return
        response = self._request("DELETE", f"/object/{self._bucket}", json={"prefixes": paths})
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("delete_objects", response)

    def create_signed_download_urls(self, paths: list[str], expires_in_sec: int) -> dict[str, str]:
        if not paths:
            return {}
        response = self._request(
            "POST",
            f"/object/sign/{self._bucket}",
            json={"expiresIn": expires_in_sec, "paths": paths},
        )
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("create_signed_download_urls", response)
        try:
            body = response.json()
        except ValueError as exc:
            raise StorageError("Хранилище вернуло не JSON") from exc
        if not isinstance(body, list):
            raise StorageError("Хранилище вернуло неожиданный ответ")
        urls: dict[str, str] = {}
        for item in body:
            if not isinstance(item, dict):
                continue
            path, relative = item.get("path"), item.get("signedURL")
            # У отсутствующего файла signedURL пустой, а в error — причина.
            if isinstance(path, str) and isinstance(relative, str) and "token=" in relative:
                urls[path] = f"{self._storage_url}{relative}"
        return urls

    def create_signed_download_url(self, path: str, expires_in_sec: int) -> str:
        response = self._request(
            "POST", f"/object/sign/{self._object_path(path)}", json={"expiresIn": expires_in_sec}
        )
        if _is_not_found(response):
            raise StorageObjectMissing("Файл не найден в хранилище")
        if response.status_code != httpx.codes.OK:
            raise self._unexpected("create_signed_download_url", response)
        relative_url = _json_object(response).get("signedURL")
        if not isinstance(relative_url, str) or "token=" not in relative_url:
            raise StorageError("Хранилище не вернуло ссылку на чтение")
        return f"{self._storage_url}{relative_url}"

    def download_to(self, path: str, target: Path, max_bytes: int) -> int:
        """Потоковое скачивание с повторами при сетевых сбоях и ответах 5xx."""
        url = f"{self._storage_url}/object/{self._object_path(path)}"
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return self._download_once(url, target, max_bytes)
            except httpx.TransportError as exc:
                last_error = exc
                logger.warning(
                    "Сбой скачивания из хранилища",
                    extra={"attempt": attempt, "error": type(exc).__name__},
                )
            except _RetryableStatus as exc:
                last_error = exc
            if attempt < MAX_ATTEMPTS:
                time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
        raise StorageError("Хранилище недоступно") from last_error

    def _download_once(self, url: str, target: Path, max_bytes: int) -> int:
        with self._client.stream(
            "GET", url, headers=self._headers, timeout=DOWNLOAD_TIMEOUT
        ) as response:
            if response.status_code >= httpx.codes.INTERNAL_SERVER_ERROR:
                raise _RetryableStatus(response.status_code)
            if response.status_code in {httpx.codes.NOT_FOUND, httpx.codes.BAD_REQUEST}:
                response.read()
                if _is_not_found(response):
                    raise StorageObjectMissing("Файл не найден в хранилище")
            if response.status_code != httpx.codes.OK:
                response.read()
                raise self._unexpected("download_to", response)
            written = 0
            with target.open("wb") as file:
                for chunk in response.iter_bytes(DOWNLOAD_CHUNK_BYTES):
                    written += len(chunk)
                    if written > max_bytes:
                        raise StorageError("Файл в хранилище больше допустимого размера")
                    file.write(chunk)
            return written

    def _object_path(self, path: str) -> str:
        return f"{self._bucket}/{quote(path, safe='/')}"

    def _request(self, method: str, path: str, *, json: Any = None) -> httpx.Response:
        """Запрос с таймаутом и повторами при сетевых сбоях и ответах 5xx."""
        last_error: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.request(
                    method, f"{self._storage_url}{path}", headers=self._headers, json=json
                )
            except httpx.TransportError as exc:
                last_error = exc
                logger.warning(
                    "Сбой запроса к хранилищу",
                    extra={"attempt": attempt, "error": type(exc).__name__},
                )
            else:
                if response.status_code < httpx.codes.INTERNAL_SERVER_ERROR:
                    return response
                last_error = self._unexpected("request", response)
            if attempt < MAX_ATTEMPTS:
                time.sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
        raise StorageError("Хранилище недоступно") from last_error

    def _unexpected(self, operation: str, response: httpx.Response) -> StorageError:
        # Тело ответа хранилища не содержит секретов; обрезаем на случай длинной страницы.
        logger.error(
            "Неожиданный ответ хранилища",
            extra={
                "operation": operation,
                "status": response.status_code,
                "body": response.text[:300],
            },
        )
        return StorageError(f"Хранилище ответило кодом {response.status_code}")


class _RetryableStatus(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"Хранилище ответило кодом {status}")
        self.status = status


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as exc:
        raise StorageError("Хранилище вернуло не JSON") from exc
    if not isinstance(body, dict):
        raise StorageError("Хранилище вернуло неожиданный ответ")
    return body


def _is_not_found(response: httpx.Response) -> bool:
    """Storage API отвечает на отсутствующий файл кодом 404 или 400 с признаком not_found."""
    if response.status_code == httpx.codes.NOT_FOUND:
        return True
    if response.status_code != httpx.codes.BAD_REQUEST:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    markers = {str(body.get("statusCode", "")), str(body.get("error", "")).lower()}
    return bool(markers & {"404", "not_found", "not found"})


@lru_cache
def get_cover_storage() -> CoverStorage:
    settings = get_settings()
    key = settings.supabase_service_role_key
    if key is None:
        raise ConfigurationError("Не задана переменная SUPABASE_SERVICE_ROLE_KEY")
    return SupabaseStorage(
        base_url=settings.supabase_base_url,
        service_key=key.get_secret_value(),
        bucket=settings.covers_bucket,
    )


@lru_cache
def get_receipt_storage() -> SupabaseStorage:
    """Бакет чеков об оплате (миграция 0008)."""
    settings = get_settings()
    key = settings.supabase_service_role_key
    if key is None:
        raise ConfigurationError("Не задана переменная SUPABASE_SERVICE_ROLE_KEY")
    return SupabaseStorage(
        base_url=settings.supabase_base_url,
        service_key=key.get_secret_value(),
        bucket=settings.receipts_bucket,
    )


@lru_cache
def get_storage() -> Storage:
    settings = get_settings()
    key = settings.supabase_service_role_key
    if key is None:
        raise ConfigurationError("Не задана переменная SUPABASE_SERVICE_ROLE_KEY")
    return SupabaseStorage(
        base_url=settings.supabase_base_url,
        service_key=key.get_secret_value(),
        bucket=settings.storage_bucket,
    )
