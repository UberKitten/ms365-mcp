"""Focused contracts for mail tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from ms365_mcp.tools import mail


class _CapturingMCP:
    def __init__(self) -> None:
        self.tools: dict[str, Callable[..., Any]] = {}

    def tool(self, function: Callable[..., Any]) -> Callable[..., Any]:
        self.tools[function.__name__] = function
        return function


class _RecordingGraph:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any], int | None, int | None]] = []

    async def collect(
        self,
        path: str,
        *,
        params: dict[str, Any],
        max_pages: int | None = None,
        max_items: int | None = None,
    ) -> list[dict[str, Any]]:
        self.calls.append((path, params, max_pages, max_items))
        return []


class _Context:
    def __init__(self, graph: _RecordingGraph) -> None:
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        return upn or "hi@astra.lol"


def test_list_messages_explicit_null_uses_user_messages_route(monkeypatch) -> None:
    mcp = _CapturingMCP()
    mail.register(mcp)  # type: ignore[arg-type]
    graph = _RecordingGraph()
    monkeypatch.setattr(mail, "get_context", lambda: _Context(graph))

    result = asyncio.run(mcp.tools["list_messages"](folder_id=None))

    assert result == {"messages": [], "warnings": [], "count": 0}
    assert len(graph.calls) == 1
    path, params, max_pages, max_items = graph.calls[0]
    assert path == "/users/hi@astra.lol/messages"
    assert params["$orderby"] == "receivedDateTime desc"
    assert max_pages == 1
    assert max_items == 25


def test_list_mail_folders_preserves_root_route(monkeypatch) -> None:
    mcp = _CapturingMCP()
    mail.register(mcp)  # type: ignore[arg-type]
    graph = _RecordingGraph()
    monkeypatch.setattr(mail, "get_context", lambda: _Context(graph))

    result = asyncio.run(mcp.tools["list_mail_folders"]())

    assert result == {"folders": []}
    assert graph.calls == [("/users/hi@astra.lol/mailFolders", {"$top": 100}, None, None)]


def test_list_mail_folders_selects_well_known_parent(monkeypatch) -> None:
    mcp = _CapturingMCP()
    mail.register(mcp)  # type: ignore[arg-type]
    graph = _RecordingGraph()
    monkeypatch.setattr(mail, "get_context", lambda: _Context(graph))

    result = asyncio.run(
        mcp.tools["list_mail_folders"](
            parent_id="Inbox",
            include_hidden=True,
            top=25,
            upn="other@example.com",
        )
    )

    assert result == {"folders": []}
    assert graph.calls == [
        (
            "/users/other@example.com/mailFolders/inbox/childFolders",
            {"$top": 25, "includeHiddenFolders": "true"},
            None,
            None,
        )
    ]
