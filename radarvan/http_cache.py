"""Serving the built frontend: cache headers, and the SPA fallback."""
# `/assets/*` is content-hashed, so immutable; the rest revalidates, because a stale
# index.html names bundles that are gone. Assumes a mount at the site root.
# Unmatched paths get index.html, except `/api`, which keeps its JSON 404.

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from .seo import ShellPage

# (index.html template, request path, query string) -> what to send.
ShellRenderer = Callable[[str, str, str], ShellPage]

_IMMUTABLE = "public, max-age=31536000, immutable"

# Paths the fallback must never claim: they belong to the API, and a 404 there
# is an answer, not a missing page.
_API_PREFIX = "api"


class CachedStaticFiles(StaticFiles):
    """StaticFiles with cache headers, and index.html for client-routed paths."""

    def __init__(self, *, shell: ShellRenderer | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.shell = shell

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        is_asset = scope["path"].startswith("/assets/")
        response.headers["Cache-Control"] = _IMMUTABLE if is_asset else "no-cache"
        return response

    async def get_response(self, path: str, scope: Scope) -> Response:
        # "." is the mount root.
        if self.shell is not None and path in (".", "index.html"):
            return await self._shell_response(self.shell, scope)
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or not self._is_client_route(path):
                raise
            if self.shell is None:
                return await super().get_response("index.html", scope)
            # The shell renderer picks the status: 200 for a real page, 404
            # (still the app shell, so the client shows its not-found) otherwise.
            return await self._shell_response(self.shell, scope)

    async def _shell_response(self, shell: ShellRenderer, scope: Scope) -> Response:
        template = (Path(self.directory or "") / "index.html").read_text()
        page = await run_in_threadpool(
            shell,
            template,
            scope["path"],
            scope.get("query_string", b"").decode("latin-1"),
        )
        if page.location is not None:
            return RedirectResponse(page.location, status_code=page.status)
        return HTMLResponse(
            page.html or template,
            status_code=page.status,
            headers={"Cache-Control": "no-cache"},
        )

    @staticmethod
    def _is_client_route(path: str) -> bool:
        """Whether the React router should get a chance to handle this path."""
        # A missing `/assets/` file stays a 404: HTML there would be a baffling syntax
        # error.
        first = Path(path).parts[0] if path else ""
        return first not in (_API_PREFIX, "assets")
