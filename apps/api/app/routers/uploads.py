from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.plans import get_plans
from app.core.security import CurrentUser
from app.db.session import DbSession
from app.schemas.upload import SignUploadRequest, SignUploadResponse
from app.services import uploads as uploads_service
from app.services.storage import CoverStorage, Storage, get_cover_storage, get_storage

router = APIRouter(prefix="/uploads", tags=["uploads"])

StorageDep = Annotated[Storage, Depends(get_storage)]
CoverStorageDep = Annotated[CoverStorage, Depends(get_cover_storage)]


@router.post("/sign")
def sign_upload(
    request: SignUploadRequest, user: CurrentUser, db: DbSession, storage: StorageDep
) -> SignUploadResponse:
    """Проверяет файл и лимиты и выдаёт ссылку для загрузки прямо в хранилище."""
    return uploads_service.sign_upload(db, storage, get_plans(), user, request)
