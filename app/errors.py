from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """Raise anywhere to answer {"error": message} with a status code."""

    def __init__(self, status_code: int, message: str, **extra):
        self.status_code = status_code
        self.message = message
        self.extra = extra


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.message, **exc.extra})

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        fields = [".".join(str(p) for p in e["loc"][1:]) or "body" for e in exc.errors()]
        return JSONResponse(status_code=400, content={"error": "Invalid request", "fields": fields})
