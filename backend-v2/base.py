"""Both applications are for trusted loopback use only."""
from urllib.parse import urlsplit
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, ConfigDict


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def require(condition, message, status=400):
    if not condition:
        raise HTTPException(status, message)


def service(name, lifespan=None):
    app = FastAPI(title="栖居 · " + name, lifespan=lifespan)

    @app.middleware("http")
    async def local(request, call_next):
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if (origin and urlsplit(origin).netloc != request.headers.get("host")) or (
                    request.headers.get("content-type", "").split(";")[0] != "application/json"):
                return JSONResponse({"message": "请求来源或格式有误"}, 403)
        result = await call_next(request)
        result.headers["Cache-Control"] = "no-store"
        return result

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(HTTPException)
    async def error(request, exc):
        return JSONResponse({"message": exc.detail}, exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"message": "请检查输入内容及格式"}, 422)

    @app.get("/health")
    def health():
        return {"service": name}

    return app
