"""Focused contracts for miscellaneous mailbox tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest

from ms365_mcp.graph import GraphError
from ms365_mcp.tools import misc


class _CapturingMCP:
    def __init__(self) -> None:
        self.tools: dict[str, Callable[..., Any]] = {}

    def tool(self, function: Callable[..., Any]) -> Callable[..., Any]:
        self.tools[function.__name__] = function
        return function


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
        raise GraphError("Graph GET failed", status_code=503)


class _Context:
    def __init__(self, graph: _RecordingGraph) -> None:
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        return upn or "hi@astra.lol"


def _registered_tools() -> tuple[_CapturingMCP, _RecordingGraph]:
    mcp = _CapturingMCP()
    misc.register(mcp)  # type: ignore[arg-type]
    return mcp, _RecordingGraph()


def test_list_master_categories_uses_all_page_collection(monkeypatch) -> None:
    mcp, graph = _registered_tools()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    result = asyncio.run(
        mcp.tools["list_master_categories"](
            top=25,
            upn="other@example.com",
        )
    )

    assert result == {
        "categories": [
            {"id": "category-1", "displayName": "Sort → Orders", "color": "preset0"},
            {"id": "category-2", "displayName": "Sort → Receipts", "color": "preset7"},
        ],
        "count": 2,
    }
    assert graph.collect_calls == [
        ("/users/other@example.com/outlook/masterCategories", {"$top": 25})
    ]


def test_create_master_category_posts_name_and_color(monkeypatch) -> None:
    mcp, graph = _registered_tools()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    result = asyncio.run(
        mcp.tools["create_master_category"](
            "Sort → Notices",
            color="preset24",
        )
    )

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


def test_list_master_categories_propagates_graph_errors(monkeypatch) -> None:
    mcp = _CapturingMCP()
    misc.register(mcp)  # type: ignore[arg-type]
    graph = _FailingGraph()
    monkeypatch.setattr(misc, "get_context", lambda: _Context(graph))

    with pytest.raises(GraphError, match="Graph GET failed") as raised:
        asyncio.run(mcp.tools["list_master_categories"]())

    assert raised.value.status_code == 503
