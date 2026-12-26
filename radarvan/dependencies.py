"""Shared FastAPI dependencies and process-wide singletons."""
# Importing this must do nothing beyond creating the engine and sessionmaker.

from collections.abc import Callable
from enum import StrEnum
import secrets
import structlog
import os

from fastapi import Depends, HTTPException, Request, Response, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from . import db, player_ids
from .auth_notify import API_KEY_HEADER, notify_auth_event
from .cncstats_client import CncstatsClient, cncstats_client
from .db_utils import DatabaseManager, ReplayManager
from .repositories import (
    BracketPredictionRepo,
    BracketRepo,
    BracketSummaryRepo,
    GameNightSummaryRepo,
    MatchBlurbRepo,
    MapVoteRepo,
    NetstatsRepo,
    PushSubscriptionRepo,
    TournamentRepo,
    UserRepo,
)

logger = structlog.get_logger(__name__)

conn_str = os.environ["DATABASE_URL"]
db_manager = DatabaseManager(conn_str)
IS_DEV = os.getenv("DEV") is not None

# The random fallback signs everyone out on each restart.
_session_secret = os.getenv("SESSION_SECRET")
if not _session_secret:
    logger.warning("SESSION_SECRET not set; using an ephemeral per-process secret")
    _session_secret = secrets.token_urlsafe(32)
SESSION_SECRET: str = _session_secret

# Where to send the browser after a successful Discord login (the SPA root).
FRONTEND_URL = os.getenv("FRONTEND_URL", "/")


class AccessTier(StrEnum):
    """What an `X-API-Key` entitles its holder to: a privilege, not an HTTP method."""

    # NORMAL covers what the app itself does, uploads included. ADMIN is opted into per
    # route.

    NONE = "none"
    NORMAL = "normal"
    ADMIN = "admin"


def _keys_from_env(name: str, legacy: str) -> set[str]:
    """A comma-separated key list, falling back to the old variable name."""
    # The fallback matters: finding no keys at all turns auth off.
    raw = os.getenv(name)
    if raw is None:
        raw = os.getenv(legacy)
        if raw:
            logger.warning("using deprecated env var; rename it", old=legacy, new=name)
    return set(filter(None, (raw or "").split(",")))


API_KEYS_NORMAL = _keys_from_env("API_KEY_NORMAL", "API_KEY_READ")
API_KEYS_ADMIN = _keys_from_env("API_KEY_ADMIN", "API_KEY_WRITE")
ENFORCE_AUTH = os.getenv("ENFORCE_AUTH") is not None
_api_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


def _keys_configured() -> bool:
    return bool(API_KEYS_NORMAL or API_KEYS_ADMIN)


def _resolve_tier(key: str | None) -> AccessTier:
    """Map a presented key to its tier. An admin key also satisfies NORMAL."""
    if key is not None and key in API_KEYS_ADMIN:
        return AccessTier.ADMIN
    if key is not None and key in API_KEYS_NORMAL:
        return AccessTier.NORMAL
    return AccessTier.NONE


async def verify_api_key(
    request: Request,
    response: Response,
    key: str | None = Security(_api_key_header),
) -> None:
    """Baseline gate: any valid key may pass, whatever the method."""
    if not _keys_configured():
        return
    tier = _resolve_tier(key)
    response.headers["X-Auth-Valid"] = "true" if tier != AccessTier.NONE else "false"
    response.headers["X-Auth-Access"] = tier.value
    if not ENFORCE_AUTH:
        logger.info(
            "auth not enforced",
            key_present=key is not None,
            access=tier.value,
            method=request.method,
            path=request.url.path,
        )
        if tier == AccessTier.NONE:
            notify_auth_event(
                request, None, "no valid API key, but ENFORCE_AUTH is unset"
            )
        return
    if tier == AccessTier.NONE:
        raise HTTPException(status_code=403, detail="Forbidden")


async def require_admin_key(
    request: Request,
    key: str | None = Security(_api_key_header),
) -> None:
    """Elevated gate: only an admin-tier key may pass."""
    # Repeats the tier check so it also holds on an otherwise open router.
    if not _keys_configured():
        return
    tier = _resolve_tier(key)
    if not ENFORCE_AUTH:
        logger.info(
            "admin auth not enforced",
            key_present=key is not None,
            access=tier.value,
            method=request.method,
            path=request.url.path,
        )
        if tier != AccessTier.ADMIN:
            notify_auth_event(
                request, None, "admin key required, but ENFORCE_AUTH is unset"
            )
        return
    if tier != AccessTier.ADMIN:
        raise HTTPException(status_code=403, detail="Admin API key required")


# Tag for elevated routes: `@router.post(..., dependencies=ADMIN_ONLY)`.
ADMIN_ONLY = [Depends(require_admin_key)]


async def has_admin_access(key: str | None = Security(_api_key_header)) -> bool:
    """Whether the caller holds an admin-tier key; true when auth isn't enforced."""
    # For an admin-only option on a normal-tier route, like `force_refresh`.
    return _is_admin_key(key)


def _is_admin_key(key: str | None) -> bool:
    if not _keys_configured():
        return True
    if not ENFORCE_AUTH:
        return True
    return _resolve_tier(key) == AccessTier.ADMIN


# One session per request: commits on success, rolls back if the route raises.
get_db_session = db_manager.get_session


async def get_replay_manager(
    session: Session = Depends(get_db_session),
) -> ReplayManager:
    """Dependency that provides a ReplayManager instance."""
    return ReplayManager(session, notify=True)


async def get_user_repo(session: Session = Depends(get_db_session)) -> UserRepo:
    """Dependency that provides a UserRepo instance."""
    return UserRepo(session)


async def get_map_vote_repo(session: Session = Depends(get_db_session)) -> MapVoteRepo:
    """Dependency that provides a MapVoteRepo instance."""
    return MapVoteRepo(session)


async def get_push_subscription_repo(
    session: Session = Depends(get_db_session),
) -> PushSubscriptionRepo:
    return PushSubscriptionRepo(session)


async def get_bracket_repo(session: Session = Depends(get_db_session)) -> BracketRepo:
    """Dependency that provides a BracketRepo instance."""
    return BracketRepo(session)


async def get_bracket_summary_repo(
    session: Session = Depends(get_db_session),
) -> BracketSummaryRepo:
    """Dependency that provides a BracketSummaryRepo instance."""
    return BracketSummaryRepo(session)


async def get_game_night_summary_repo(
    session: Session = Depends(get_db_session),
) -> GameNightSummaryRepo:
    """Dependency that provides a GameNightSummaryRepo instance."""
    return GameNightSummaryRepo(session)


async def get_match_blurb_repo(
    session: Session = Depends(get_db_session),
) -> MatchBlurbRepo:
    """Dependency that provides a MatchBlurbRepo instance."""
    return MatchBlurbRepo(session)


async def get_netstats_repo(session: Session = Depends(get_db_session)) -> NetstatsRepo:
    return NetstatsRepo(session)


async def get_tournament_repo(
    session: Session = Depends(get_db_session),
) -> TournamentRepo:
    """Dependency that provides a TournamentRepo instance."""
    return TournamentRepo(session)


async def get_bracket_prediction_repo(
    session: Session = Depends(get_db_session),
) -> BracketPredictionRepo:
    """Dependency that provides a BracketPredictionRepo instance."""
    return BracketPredictionRepo(session)


def get_current_user(
    request: Request, repo: UserRepo = Depends(get_user_repo)
) -> db.User | None:
    """The logged-in user from the signed session cookie, or None."""
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    return repo.get_by_id(user_id)


async def require_current_user(
    user: db.User | None = Depends(get_current_user),
) -> db.User:
    """Like get_current_user but 401s when no user is authenticated."""
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def _require_logged_in_admin(
    request: Request,
    user: db.User | None,
    allowed: Callable[[str | None], bool],
) -> None:
    """Shared body of the cookie admin gates; `allowed` tests the Discord id."""
    # Keep the order key, 401, 403: the auth webhook reports those codes.
    if _is_admin_key(request.headers.get(API_KEY_HEADER)):
        return
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not allowed(user.discord_id):
        raise HTTPException(status_code=403, detail="Forbidden")


async def require_admin_login(
    request: Request,
    user: db.User | None = Depends(get_current_user),
) -> None:
    """Admin gate for browser routes: a configured admin's Discord login."""
    # The frontend ships one key to everyone, so it can't be admin-tier. Put these
    # routes on a router without `verify_api_key`.
    # An admin key also works, for scripts. It is read off the request, because
    # declaring it would advertise the wrong security scheme.
    _require_logged_in_admin(request, user, player_ids.is_admin)


async def get_cncstats_client() -> CncstatsClient:
    return cncstats_client()


# Tag for admin routes driven from the UI: `dependencies=ADMIN_LOGIN`.
ADMIN_LOGIN = [Depends(require_admin_login)]


async def require_ops_admin(
    request: Request,
    user: db.User | None = Depends(get_current_user),
) -> None:
    """`require_admin_login`, but for the narrower set of operations admins."""
    _require_logged_in_admin(request, user, player_ids.is_ops_admin)


# Tag for operational routes driven from the admin panel:
# `@session_router.post(..., dependencies=OPS_ADMIN)`.
OPS_ADMIN = [Depends(require_ops_admin)]


async def require_dev() -> None:
    """404 unless in dev: unreachable in prod, not just missing from the docs."""
    if not IS_DEV:
        raise HTTPException(status_code=404, detail="Not found")


async def cache_short(response: Response) -> None:
    """Let the browser cache the response for 60s; `private` as routes need a key."""
    response.headers["Cache-Control"] = "private, max-age=60"
