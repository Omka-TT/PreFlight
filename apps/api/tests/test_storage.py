"""Клиент Supabase Storage на подменном HTTP: ссылка на чтение и скачивание исходника."""

import json
from pathlib import Path

import httpx
import pytest

from app.services import storage as storage_module
from app.services.storage import StorageError, StorageObjectMissing, SupabaseStorage

BASE = "https://project.supabase.test"
PATH = "aaaaaaaa-0000-4000-8000-000000000001/bbbbbbbb-0000-4000-8000-000000000002/source"


def _storage(handler: httpx.MockTransport) -> SupabaseStorage:
    return SupabaseStorage(
        base_url=BASE,
        service_key="service-key",
        bucket="videos",
        client=httpx.Client(transport=handler),
    )


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage_module, "BACKOFF_SECONDS", 0.0)


def test_signed_download_url_uses_sign_endpoint_and_ttl() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"signedURL": f"/object/sign/videos/{PATH}?token=abc"})

    url = _storage(httpx.MockTransport(handle)).create_signed_download_url(PATH, 600)

    assert url == f"{BASE}/storage/v1/object/sign/videos/{PATH}?token=abc"
    assert seen[0].method == "POST"
    assert seen[0].url.path == f"/storage/v1/object/sign/videos/{PATH}"
    assert json.loads(seen[0].read()) == {"expiresIn": 600}


def test_signed_download_url_for_missing_file() -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"statusCode": "404", "error": "not_found"})

    with pytest.raises(StorageObjectMissing):
        _storage(httpx.MockTransport(handle)).create_signed_download_url(PATH, 600)


def test_download_writes_file_and_retries_server_errors(tmp_path: Path) -> None:
    calls: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if len(calls) == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, content=b"video-bytes")

    target = tmp_path / "source.mp4"
    size = _storage(httpx.MockTransport(handle)).download_to(PATH, target, max_bytes=100)

    assert size == 11
    assert target.read_bytes() == b"video-bytes"
    assert calls == [f"/storage/v1/object/videos/{PATH}"] * 2


def test_download_refuses_file_over_limit(tmp_path: Path) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 50)

    with pytest.raises(StorageError):
        _storage(httpx.MockTransport(handle)).download_to(PATH, tmp_path / "s.mp4", max_bytes=10)


def test_download_of_missing_file(tmp_path: Path) -> None:
    def handle(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "not_found"})

    with pytest.raises(StorageObjectMissing):
        _storage(httpx.MockTransport(handle)).download_to(PATH, tmp_path / "s.mp4", max_bytes=10)
