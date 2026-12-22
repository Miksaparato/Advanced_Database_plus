"""FastAPI 应用入口：挂载 /api/v1 与无构建 Vue3 前端（SPA fallback）。"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .api import router as api_router
from .config import Settings, get_settings
from .errors import ApiError, NotFoundError
from .repositories import build_repository


def _frontend_dir(settings: Settings) -> Path:
    return settings.project_root / "frontend"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="B站石头扫地机器人评论区售后痛点与避坑研判 API（成员C）",
    )
    app.state.settings = settings
    app.state.repo = build_repository(settings)
    app.include_router(api_router)

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": exc.code})

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        msg = f"请求参数校验失败：{loc or 'body'} {first.get('msg', '')}".strip()
        return JSONResponse(status_code=422, content={"detail": msg, "code": "request_validation_error"})

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JSONResponse(status_code=exc.status_code, content={"detail": detail, "code": f"http_{exc.status_code}"})

    frontend = _frontend_dir(settings)
    index_file = frontend / "index.html"

    def _safe_frontend_file(full_path: str) -> Path | None:
        if not full_path:
            return None
        try:
            candidate = (frontend / full_path).resolve()
            candidate.relative_to(frontend.resolve())
        except (ValueError, OSError):
            return None
        return candidate if candidate.is_file() else None

    @app.get("/", include_in_schema=False)
    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str = ""):
        if full_path.startswith("api/") or full_path == "api":
            raise NotFoundError("接口不存在")
        if full_path:
            file = _safe_frontend_file(full_path)
            if file is not None:
                headers = {"Cache-Control": "public, max-age=3600"} if any(
                    part in full_path for part in ("assets/", "vendor/")
                ) else {"Cache-Control": "no-cache"}
                return FileResponse(file, headers=headers)
            # 带扩展名却不存在的静态文件直接 404，其余交给前端路由。
            if "." in full_path.rsplit("/", 1)[-1]:
                raise NotFoundError(f"静态资源不存在：{full_path}")
        if not index_file.is_file():
            return JSONResponse(status_code=503, content={"detail": "frontend/build not found", "code": "frontend_missing"})
        return FileResponse(index_file, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
