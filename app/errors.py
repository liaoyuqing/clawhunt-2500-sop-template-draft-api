from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse


class ApiError(HTTPException):
    """Domain error carrying a stable machine-readable code and extra fields."""

    def __init__(self, status_code: int, code: str, message: str, **extra: object) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.code = code
        self.extra = dict(extra)

    def body(self) -> dict[str, object]:
        payload: dict[str, object] = {"detail": self.detail, "code": self.code}
        payload.update(self.extra)
        return payload


def unauthorized(code: str = "UNAUTHENTICATED") -> ApiError:
    return ApiError(401, code, "missing or unknown X-Stub-User identity")


def not_found(message: str = "template not found") -> ApiError:
    return ApiError(404, "TEMPLATE_NOT_FOUND", message)


def forbidden(message: str, **extra: object) -> ApiError:
    return ApiError(403, "EDIT_FORBIDDEN", message, **extra)


def conflict(code: str, message: str, **extra: object) -> ApiError:
    return ApiError(409, code, message, **extra)


def invalid(code: str, message: str, **extra: object) -> ApiError:
    return ApiError(422, code, message, **extra)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.body())

