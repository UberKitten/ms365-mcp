"""MSAL-based application credential token acquisition with in-memory cache.

The token is acquired via the OAuth 2.0 client credentials flow against the
``https://graph.microsoft.com/.default`` scope. ``msal`` caches the token
internally but we layer a small wrapper that proactively refreshes when the
remaining lifetime drops below a safety threshold and serializes concurrent
refreshes with an ``asyncio.Lock`` to avoid thundering-herd refresh storms.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any, cast

import msal

if TYPE_CHECKING:
    from .config import Settings

_LOG = logging.getLogger(__name__)

_GRAPH_SCOPE: list[str] = ["https://graph.microsoft.com/.default"]
_SAFETY_REFRESH_SECONDS: int = 300  # refresh when fewer than 5 min remain


class GraphTokenError(RuntimeError):
    """Raised when a Graph token could not be acquired."""


class TokenProvider:
    """Acquire and cache Graph application tokens.

    Thread-safety: the public ``get_token`` coroutine is safe to call from
    arbitrary async tasks concurrently. An ``asyncio.Lock`` guards the
    underlying MSAL acquire call so only one refresh runs at a time.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._app: msal.ConfidentialClientApplication = msal.ConfidentialClientApplication(
            client_id=settings.client_id,
            authority=f"https://login.microsoftonline.com/{settings.tenant_id}",
            client_credential=settings.client_secret,
        )
        self._token: str | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    async def get_token(self) -> str:
        """Return a valid access token, refreshing if needed."""
        now = time.time()
        if self._token is not None and now < self._expires_at - _SAFETY_REFRESH_SECONDS:
            return self._token

        async with self._lock:
            # Re-check under lock — another waiter may have refreshed already.
            now = time.time()
            if self._token is not None and now < self._expires_at - _SAFETY_REFRESH_SECONDS:
                return self._token

            # msal is sync; run in a worker thread so we don't block the event loop.
            result = await asyncio.to_thread(
                self._app.acquire_token_for_client,
                scopes=_GRAPH_SCOPE,
            )
            return self._store_result(result)

    def _store_result(self, result: object) -> str:
        if not isinstance(result, dict):
            raise GraphTokenError(f"unexpected MSAL response type: {type(result).__name__}")
        result_dict = cast("dict[str, Any]", result)
        if "access_token" not in result_dict:
            error = result_dict.get("error", "unknown_error")
            description = result_dict.get("error_description", "no description")
            raise GraphTokenError(f"failed to acquire token: {error}: {description}")
        token_raw = result_dict["access_token"]
        if not isinstance(token_raw, str):
            raise GraphTokenError("access_token in MSAL response was not a string")
        expires_in_raw = result_dict.get("expires_in", 3600)
        if not isinstance(expires_in_raw, int):
            try:
                expires_in_raw = int(expires_in_raw)
            except (TypeError, ValueError):
                expires_in_raw = 3600
        self._token = token_raw
        self._expires_at = time.time() + expires_in_raw
        _LOG.info("acquired Graph token, expires in %d seconds", expires_in_raw)
        return token_raw
