"""Tool registration for the MS365 MCP server.

Each submodule exposes a ``register(mcp)`` function that wires its tools onto
the FastMCP instance. Keeping registration explicit (rather than auto-discovery
via import) lets us control tool order and skip modules during testing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import calendar, contacts, mail, misc, rules, tasks

if TYPE_CHECKING:
    from fastmcp import FastMCP


def register_all(mcp: FastMCP) -> None:
    """Register every tool module on the given FastMCP instance."""
    mail.register(mcp)
    calendar.register(mcp)
    rules.register(mcp)
    tasks.register(mcp)
    contacts.register(mcp)
    misc.register(mcp)
