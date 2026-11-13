"""Ошибки предметной логики, которые показываются пользователю."""


class ServiceError(Exception):
    """Отказ с кодом HTTP и понятным русским текстом для интерфейса."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
