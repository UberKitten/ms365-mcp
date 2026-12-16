"""Shared server-context object the tool modules consult.

We keep this as a module-level singleton so tool functions decorated with
``@mcp.tool`` can reach the GraphClient and default UPN without juggling
closures over the FastMCP instance.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import Settings
    from .graph import GraphClient


class ServerContext:
    """Holds runtime singletons used by tool implementations."""

    def __init__(self, settings: Settings, graph: GraphClient) -> None:
        self.settings = settings
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        """Return ``upn`` if provided, else the configured default."""
        return upn if upn is not None and upn.strip() else self.settings.default_upn


_ctx: ServerContext | None = None


def set_context(ctx: ServerContext) -> None:
    """Install the global server context. Called once at startup."""
    global _ctx  # ruff: ignore[global-statement] - intentional module-level singleton
    _ctx = ctx


def get_context() -> ServerContext:
    """Return the installed server context. Raises if not yet initialised."""
    if _ctx is None:
        raise RuntimeError("ServerContext has not been initialised — call set_context() first.")
    return _ctx
