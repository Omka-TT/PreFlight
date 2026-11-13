import uuid

from pydantic import BaseModel, Field

from app.core.plans import UploadMode


class SignUploadRequest(BaseModel):
    mode: UploadMode
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    content_type: str = Field(min_length=1, max_length=100)


class SignUploadResponse(BaseModel):
    upload_id: uuid.UUID
    # Ссылка для PUT-запроса с файлом. Действует ограниченное время.
    upload_url: str
    max_size_bytes: int
