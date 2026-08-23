"""Focused contracts for calendar tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from ms365_mcp.models import DateTimeTimeZone
from ms365_mcp.tools import calendar


class _CapturingMCP:
    def __init__(self) -> None:
        self.tools: dict[str, Callable[..., Any]] = {}

    def tool(self, function: Callable[..., Any]) -> Callable[..., Any]:
        self.tools[function.__name__] = function
        return function


class _RecordingGraph:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def post(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((path, json))
        return {"id": "calendar-id", **json}


class _Context:
    def __init__(self, graph: _RecordingGraph) -> None:
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        return upn or "hi@astra.lol"


def test_create_calendar_posts_name_to_user_calendars(monkeypatch) -> None:
    mcp = _CapturingMCP()
    calendar.register(mcp)  # type: ignore[arg-type]
    graph = _RecordingGraph()
    monkeypatch.setattr(calendar, "get_context", lambda: _Context(graph))

    result = asyncio.run(mcp.tools["create_calendar"]("Marshall Pool"))

    assert result == {"id": "calendar-id", "name": "Marshall Pool"}
    assert graph.calls == [("/users/hi@astra.lol/calendars", {"name": "Marshall Pool"})]


def test_create_event_can_disable_reminders(monkeypatch) -> None:
    mcp = _CapturingMCP()
    calendar.register(mcp)  # type: ignore[arg-type]
    graph = _RecordingGraph()
    monkeypatch.setattr(calendar, "get_context", lambda: _Context(graph))
    start = DateTimeTimeZone.model_validate(
        {"dateTime": "2026-08-24T06:00:00", "timeZone": "America/Los_Angeles"}
    )
    end = DateTimeTimeZone.model_validate(
        {"dateTime": "2026-08-24T20:00:00", "timeZone": "America/Los_Angeles"}
    )

    asyncio.run(
        mcp.tools["create_event"](
            "MCC Hours",
            start,
            end,
            show_as="free",
            is_reminder_on=False,
        )
    )

    assert graph.calls == [
        (
            "/users/hi@astra.lol/calendar/events",
            {
                "subject": "MCC Hours",
                "start": {
                    "dateTime": "2026-08-24T06:00:00",
                    "timeZone": "America/Los_Angeles",
                },
                "end": {
                    "dateTime": "2026-08-24T20:00:00",
                    "timeZone": "America/Los_Angeles",
                },
                "showAs": "free",
                "isReminderOn": False,
            },
        )
    ]
