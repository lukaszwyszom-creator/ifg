from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    status_code = 400
    code = "application_error"

    def __init__(self, message: str, *, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class UnauthorizedError(AppError):
    status_code = 401
    code = "unauthorized"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class GoneError(AppError):
    """Funkcja usunięta / niedostępna (HTTP 410)."""

    status_code = 410
    code = "gone"


class ExternalServiceError(AppError):
    status_code = 502
    code = "external_service_error"


def register_exception_handlers(app: FastAPI) -> None:
    def build_handler() -> Callable[[Request, AppError], JSONResponse]:
        async def handler(_: Request, exc: AppError) -> JSONResponse:
            payload: dict = {"error": {"code": exc.code, "message": exc.message}}
            if getattr(exc, "details", None):
                payload["error"]["details"] = exc.details
            return JSONResponse(
                status_code=exc.status_code,
                content=payload,
            )

        return handler

    app.add_exception_handler(AppError, build_handler())
