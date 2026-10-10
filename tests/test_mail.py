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
        self.calls: list[tuple[str, dict[str, Any], int, int]] = []

    async def collect(
        self,
        path: str,
        *,
        params: dict[str, Any],
        max_pages: int,
        max_items: int,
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
