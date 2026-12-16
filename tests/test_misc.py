"""Focused contracts for miscellaneous mailbox tools."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.tools.function_tool import FunctionTool
import pytest

from ms365_mcp.graph import GraphError
from ms365_mcp.tools import misc


class _RecordingGraph:
    def __init__(self) -> None:
        self.collect_calls: list[tuple[str, dict[str, Any]]] = []
        self.post_calls: list[tuple[str, dict[str, Any]]] = []

    async def collect(
        self,
        path: str,
        *,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        self.collect_calls.append((path, params))
        return [
            {"id": "category-1", "displayName": "Sort → Orders", "color": "preset0"},
            {"id": "category-2", "displayName": "Sort → Receipts", "color": "preset7"},
        ]

    async def post(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        self.post_calls.append((path, json))
        return {"id": "category-3", **json}


class _FailingGraph(_RecordingGraph):
    async def collect(
        self,
        path: str,
        *,
        params: dict[str, Any],
    ) -> list[dict[str, Any]]:
        self.collect_calls.append((path, params))
        raise GraphError("Graph GET failed", status_code=503)


class _Context:
    def __init__(self, graph: _RecordingGraph) -> None:
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        return upn or "hi@astra.lol"


@pytest.fixture
async def misc_tools():
    app = FastMCP(name="test-misc")
    misc.register(app)
    return {tool.name: tool.fn for tool in await app.list_tools() if isinstance(tool, FunctionTool)}


async def test_list_master_categories_uses_all_page_collection(misc_tools, monkeypatch) -> None:
    graph = _RecordingGraph()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    result = await misc_tools["list_master_categories"](top=25, upn="other@example.com")

    assert result == {
        "categories": [
            {"id": "category-1", "displayName": "Sort → Orders", "color": "preset0"},
            {"id": "category-2", "displayName": "Sort → Receipts", "color": "preset7"},
        ],
        "count": 2,
    }
    assert graph.collect_calls == [("/users/other@example.com/outlook/masterCategories", {"$top": 25})]


async def test_create_master_category_posts_name_and_color(misc_tools, monkeypatch) -> None:
    graph = _RecordingGraph()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    result = await misc_tools["create_master_category"]("Sort → Notices", color="preset24")

    assert result == {
        "id": "category-3",
        "displayName": "Sort → Notices",
        "color": "preset24",
    }
    assert graph.post_calls == [
        (
            "/users/hi@astra.lol/outlook/masterCategories",
            {"displayName": "Sort → Notices", "color": "preset24"},
        )
    ]


async def test_list_master_categories_propagates_graph_errors(misc_tools, monkeypatch) -> None:
    graph = _FailingGraph()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    with pytest.raises(GraphError, match="Graph GET failed") as raised:
        await misc_tools["list_master_categories"]()

    assert raised.value.status_code == 503
    assert graph.collect_calls == [("/users/hi@astra.lol/outlook/masterCategories", {"$top": 100})]
