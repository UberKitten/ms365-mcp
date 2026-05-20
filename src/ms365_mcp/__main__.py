"""Entry point: configure logging, build the FastMCP app, run streamable HTTP."""

from __future__ import annotations

import logging
import sys

from fastmcp import FastMCP

from ._context import ServerContext, set_context
from .auth import TokenProvider
from .config import load_settings
from .graph import GraphClient
from .tools import register_all


def _configure_logging(level_name: str) -> None:
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    # Quiet noisy libraries unless we're explicitly in DEBUG.
    if level > logging.DEBUG:
        logging.getLogger("httpx").setLevel(logging.WARNING)
        logging.getLogger("httpcore").setLevel(logging.WARNING)
        logging.getLogger("msal").setLevel(logging.WARNING)


def build_app() -> tuple[FastMCP, ServerContext]:
    """Construct the FastMCP server, install context, and register all tools."""
    settings = load_settings()
    _configure_logging(settings.log_level)
    log = logging.getLogger("ms365_mcp")
    log.info(
        "starting ms365-mcp tenant=%s default_upn=%s host=%s port=%d path=%s",
        settings.tenant_id,
        settings.default_upn,
        settings.host,
        settings.port,
        settings.path,
    )

    token_provider = TokenProvider(settings)
    graph = GraphClient(token_provider)
    ctx = ServerContext(settings=settings, graph=graph)
    set_context(ctx)

    mcp: FastMCP = FastMCP(
        name="ms365-mcp",
        instructions=(
            "App-only Microsoft 365 MCP server. All tools target a fixed default user "
            "(configured via MS365_DEFAULT_UPN); pass `upn` to override per-call. "
            "Supports mail (incl. server-side rules), calendar, To Do tasks, and contacts. "
            "Bulk operations use Graph's $batch endpoint (20 ops per batch)."
        ),
    )
    register_all(mcp)
    return mcp, ctx


def cli_main() -> None:
    """Console-script entry point."""
    mcp, ctx = build_app()
    try:
        mcp.run(
            transport="http",
            host=ctx.settings.host,
            port=ctx.settings.port,
            path=ctx.settings.path,
        )
    finally:
        # GraphClient owns an httpx.AsyncClient; ensure it shuts down cleanly.
        import asyncio

        try:
            asyncio.run(ctx.graph.aclose())
        except RuntimeError:
            # Event loop may already be torn down; that's fine.
            pass


if __name__ == "__main__":
    cli_main()
