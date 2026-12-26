"""FastAPI app construction; handlers live in radarvan.routes."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import Response

from . import cncstats_client, middleware, replay_files, seo
from .auth_notify import notify_auth_event
from .cache import warm_caches
from .dependencies import IS_DEV, SESSION_SECRET, verify_api_key
from .http_cache import CachedStaticFiles
from .logging_config import configure_logging
from .notify import notify_async
from .request_tags import RequestTagsMiddleware
from .routes import (
    admin,
    auth,
    bracket,
    commentary,
    draft,
    ffa,
    files,
    game_night,
    generals,
    powers,
    map_upload,
    maps,
    matches,
    opening_book,
    players,
    predict,
    profile,
    push,
    scenario,
    seo as seo_routes,
    superlatives,
    teams,
    tournaments,
    votes,
    wrapped,
)
from .tracing import configure_tracing, record_process_start, record_process_stop

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Setup and shutdown of the webserver."""
    configure_logging(dev=IS_DEV)
    logger.info("hello")
    cncstats_client.cncstats_client()
    replay_files.test_connection()
    logger.info("connection tested")
    warm_caches()
    record_process_start()
    yield
    record_process_stop()
    logger.info("goodbye!")


app = FastAPI(
    title="radarvan",
    description="Stats for generals",
    version="0.1.0",
    lifespan=lifespan,
    # tracing.py owns the provider and exporter; auto_configure would attach a
    # second OTLP exporter to it (every span sent twice).
    telemetry={"auto_configure": False},
)

configure_tracing()

PROTECTED = [Depends(verify_api_key)]

# Order matters: add_middleware prepends, so the last added is outermost. Outer to
# inner: CORS, RequestContext, GZip, RateLimit, Session, RequestTags. CORS must cover
# the limiter's 429, and RequestTags reads the session.
app.add_middleware(RequestTagsMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    same_site="lax",
    https_only=not IS_DEV,
)
app.add_middleware(middleware.RateLimitMiddleware)
# Starlette defaults to level 9: ~100ms on a 1.1 MB /api/details body vs ~16ms
# at 5, for a 6% larger payload.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)
app.add_middleware(middleware.RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-Request-ID",
        "Retry-After",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    ],
)


@app.exception_handler(StarletteHTTPException)
async def handle_http_exception(
    request: Request, exc: StarletteHTTPException
) -> Response:
    """The handler for every HTTPException; also reports 401/403 to the webhook."""
    # Extend this one: a second handler would silently replace it. A gate must *raise*
    # 401/403, because a returned Response goes unreported.
    if exc.status_code in (401, 403):
        notify_auth_event(request, exc.status_code, str(exc.detail))
    return await http_exception_handler(request, exc)


@app.exception_handler(Exception)
async def my_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled exception", exc_info=exc)
    # notify_async swallows its own errors. Never echo exception details to
    # the client.
    await notify_async(f"Unhandled Exception {request.url.path} {exc!r}")
    response = JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        response.headers[middleware.REQUEST_ID_HEADER] = request_id
    return response


# Routers - all API routes require an API key (any tier); static/index routes
# below do not. Individual routes that need the admin tier tag themselves with
# `dependencies=ADMIN_ONLY` (see dependencies.require_admin_key).
app.include_router(files.router, dependencies=PROTECTED)
app.include_router(matches.router, dependencies=PROTECTED)
app.include_router(players.router, dependencies=PROTECTED)
app.include_router(profile.router, dependencies=PROTECTED)
app.include_router(generals.router, dependencies=PROTECTED)
app.include_router(powers.router, dependencies=PROTECTED)
app.include_router(ffa.router, dependencies=PROTECTED)
app.include_router(teams.router, dependencies=PROTECTED)
app.include_router(maps.router, dependencies=PROTECTED)
app.include_router(draft.router, dependencies=PROTECTED)
app.include_router(opening_book.router, dependencies=PROTECTED)
app.include_router(superlatives.router, dependencies=PROTECTED)
app.include_router(tournaments.router, dependencies=PROTECTED)
app.include_router(admin.router, dependencies=PROTECTED)
app.include_router(predict.router, dependencies=PROTECTED)
app.include_router(scenario.router, dependencies=PROTECTED)
app.include_router(commentary.router, dependencies=PROTECTED)
app.include_router(game_night.router, dependencies=PROTECTED)
app.include_router(push.router, dependencies=PROTECTED)

# Public asset routes - reachable without an API key (browser <img> loads).
app.include_router(maps.public_router)

# Auth routes - browser-/cookie-driven, deliberately not behind the API key.
app.include_router(auth.router)

# Map voting - cookie-identified (like auth), so not behind the API key.
app.include_router(votes.router)

# Wrapped - cookie-identified (like auth), so not behind the API key.
app.include_router(wrapped.router)

# Map upload - login-gated (like auth), so not behind the API key.
app.include_router(map_upload.router)

# Bracket tournament - public reads, login+admin-gated writes (checked inside
# the route handlers), so not behind the API key.
app.include_router(bracket.router)

# Cookie-gated admin routes, so included without verify_api_key: browsers only hold a
# normal-tier key.
app.include_router(admin.session_router)
app.include_router(files.session_router)
app.include_router(maps.session_router)
app.include_router(profile.session_router)
app.include_router(game_night.session_router)
app.include_router(superlatives.session_router)
app.include_router(tournaments.session_router)

# robots/sitemap - public, for crawlers.
app.include_router(seo_routes.router)


# html=True serves dist/index.html for "/". Cache-Control rules for the built
# frontend live in radarvan.http_cache. check_dir=False lets the app import
# without a frontend build (tests, scripts/dump_openapi.py).
app.mount(
    "/",
    CachedStaticFiles(
        directory="dist", html=True, check_dir=False, shell=seo.shell_page
    ),
    name="dist",
)
