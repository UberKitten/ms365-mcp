"""Focused contracts for mail tools."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.tools.function_tool import FunctionTool
import pytest

from ms365_mcp.tools import mail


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


@pytest.fixture
async def mail_tools(monkeypatch):
    app = FastMCP(name="test-mail")
    mail.register(app)
    tools = {tool.name: tool.fn for tool in await app.list_tools() if isinstance(tool, FunctionTool)}
    graph = _RecordingGraph()
    monkeypatch.setattr(mail, "get_context", lambda: _Context(graph))
    return tools, graph


async def test_list_messages_explicit_null_uses_user_messages_route(mail_tools) -> None:
    tools, graph = mail_tools
    result = await tools["list_messages"](folder_id=None)

    assert result == {"messages": [], "warnings": [], "count": 0}
    assert len(graph.calls) == 1
    path, params, max_pages, max_items = graph.calls[0]
    assert path == "/users/hi@astra.lol/messages"
    assert params["$orderby"] == "receivedDateTime desc"
    assert max_pages == 1
    assert max_items == 25


async def test_list_mail_folders_preserves_root_route(mail_tools) -> None:
    tools, graph = mail_tools
    result = await tools["list_mail_folders"]()

    assert result == {"folders": []}
    assert graph.calls == [("/users/hi@astra.lol/mailFolders", {"$top": 100}, None, None)]


async def test_list_mail_folders_selects_well_known_parent(mail_tools) -> None:
    tools, graph = mail_tools
    result = await tools["list_mail_folders"](
        parent_id="Inbox",
        include_hidden=True,
        top=25,
        upn="other@example.com",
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
