"""The web app: security checks, pages, and the parts of the API put together."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from telesearch import listing_routes, setup_routes
from telesearch.backend import Backend
from telesearch.errors import TeleSearchError

STATIC = Path(__file__).parent / "static"
LOCAL_NAMES = ("127.0.0.1", "localhost")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

HEADERS = {
    # Second line of defence: even if post text ever got into the page as
    # HTML, the browser would not run it.
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


def create_app(backend: Backend) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await backend.close()

    app = FastAPI(title="TeleSearch", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.backend = backend

    @app.middleware("http")
    async def protect(request: Request, call_next):
        problem = find_foreign_request(request)
        if problem:
            return JSONResponse({"code": "forbidden", "message": problem}, status_code=403)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(TeleSearchError)
    async def explain(request: Request, error: TeleSearchError):
        return JSONResponse(error.as_dict(), status_code=400)

    @app.exception_handler(RequestValidationError)
    async def explain_input(request: Request, error: RequestValidationError):
        # The default answer repeats what was sent, which could be a password.
        names = ", ".join(sorted({str(item["loc"][-1]) for item in error.errors()}))
        return JSONResponse({"code": "input", "message": f"Check this value: {names}."}, status_code=422)

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html") if backend.ready else RedirectResponse("/setup")

    @app.get("/setup")
    def setup():
        return RedirectResponse("/") if backend.demo else FileResponse(STATIC / "setup.html")

    app.include_router(listing_routes.router, prefix="/api")
    if not backend.demo:
        app.include_router(setup_routes.router, prefix="/api/setup")
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def find_foreign_request(request: Request) -> str | None:
    """Refuse requests that other websites make through the person's browser.

    A wrong Host means a site pointed its own name at 127.0.0.1. A wrong Origin
    means a page on another site is trying to change something here.
    """
    host = request.headers.get("host", "")
    if host.rsplit(":", 1)[0] not in LOCAL_NAMES:
        return "TeleSearch only answers on this computer."
    if request.method not in SAFE_METHODS and request.headers.get("origin") != f"http://{host}":
        return "This request did not come from the TeleSearch page."
    return None
