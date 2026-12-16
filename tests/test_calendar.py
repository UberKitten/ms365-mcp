"""Focused contracts for calendar tools."""

from __future__ import annotations

from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools.function_tool import FunctionTool
import pytest

from ms365_mcp.models import DateTimeTimeZone
from ms365_mcp.tools import calendar


class _RecordingGraph:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def post(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((path, json))
        return {"id": "calendar-id", **json}

    async def patch(self, path: str, *, json: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((path, json))
        return {"id": "event-id", **json}


class _Context:
    def __init__(self, graph: _RecordingGraph) -> None:
        self.graph = graph

    def resolve_upn(self, upn: str | None) -> str:
        return upn or "hi@astra.lol"


@pytest.fixture
async def events(monkeypatch):
    app = FastMCP(name="test-calendar")
    calendar.register(app)
    tools = {tool.name: tool.fn for tool in await app.list_tools() if isinstance(tool, FunctionTool)}
    graph = _RecordingGraph()
    monkeypatch.setattr(calendar, "get_context", lambda: _Context(graph))
    return tools, graph


async def test_create_calendar_posts_name_to_user_calendars(events) -> None:
    tools, graph = events
    result = await tools["create_calendar"]("Marshall Pool")

    assert result == {"id": "calendar-id", "name": "Marshall Pool"}
    assert graph.calls == [("/users/hi@astra.lol/calendars", {"name": "Marshall Pool"})]


async def test_create_event_can_disable_reminders(events) -> None:
    tools, graph = events
    start = DateTimeTimeZone.model_validate({"dateTime": "2026-08-24T06:00:00", "timeZone": "America/Los_Angeles"})
    end = DateTimeTimeZone.model_validate({"dateTime": "2026-08-24T20:00:00", "timeZone": "America/Los_Angeles"})

    await tools["create_event"]("MCC Hours", start, end, show_as="free", is_reminder_on=False)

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


def _when(value: str, zone: str = "UTC") -> DateTimeTimeZone:
    return DateTimeTimeZone.model_validate({"dateTime": value, "timeZone": zone})


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2028-02-28", "2028-02-29"),
        ("2026-12-31T00:00:00", "2027-01-01"),
        ("2026-03-08T00:00:00.0000000", "2026-03-09"),
    ],
)
async def test_one_day_uses_next_local_midnight(events, start, end):
    tools, graph = events
    zone = "Pacific Standard Time"
    await tools["create_event"](
        "Holiday", _when(start, zone), is_all_day=True, calendar_id="other", is_reminder_on=False
    )
    assert graph.calls == [
        (
            "/users/hi@astra.lol/calendars/other/events",
            {
                "subject": "Holiday",
                "isAllDay": True,
                "isReminderOn": False,
                "start": {"dateTime": start[:10] + "T00:00:00", "timeZone": zone},
                "end": {"dateTime": end + "T00:00:00", "timeZone": zone},
            },
        )
    ]


@pytest.mark.parametrize("tool", ["create_event", "update_event"])
@pytest.mark.parametrize(
    ("start", "end", "error"),
    [
        ("2026-02-29", "2026-03-01", "valid YYYY-MM-DD"),
        ("2026-12-20T12:00:00", "2026-12-22", "midnight"),
        ("2026-12-20", "2026-12-21T00:00:00.0000001", "midnight"),
        ("2026-12-20", "2026-12-21T00:00:00Z", "without an offset"),
        ("2026-12-20T00:00:00-08:00", "2026-12-21", "without an offset"),
        ("2026-12-20", "2026-12-20T00:00:00", "exclusive"),
        ("2026-12-20", "2026-12-19", "after start"),
    ],
)
async def test_reject_invalid_all_day_range(events, tool, start, end, error):
    tools, graph = events
    with pytest.raises(ToolError, match=error):
        await tools[tool]("event", start=_when(start), end=_when(end), is_all_day=True)
    assert not graph.calls


async def test_missing_end_depends_on_mode_and_operation(events):
    tools, graph = events
    for flag in (None, False):
        with pytest.raises(ToolError, match="require end"):
            await tools["create_event"]("Meeting", _when("2026-12-20T10:00:00"), is_all_day=flag)
    with pytest.raises(ToolError, match="next-day"):
        await tools["create_event"]("Holiday", _when("9999-12-31"), is_all_day=True)
    for flag in (True, False):
        for bounds in ({}, {"start": _when("2026-12-20")}, {"end": _when("2026-12-21")}):
            with pytest.raises(ToolError, match="both start and end"):
                await tools["update_event"]("event", is_all_day=flag, **bounds)
    assert not graph.calls


async def test_update_without_mode_does_not_replace_other_fields(events):
    tools, graph = events
    await tools["update_event"]("event", end=_when("2026-12-21T00:00:00"))
    await tools["update_event"]("event", subject="New title")
    assert (await tools["update_event"]("event"))["status"] == "noop"
    assert graph.calls == [
        ("/users/hi@astra.lol/events/event", {"end": {"dateTime": "2026-12-21T00:00:00", "timeZone": "UTC"}}),
        ("/users/hi@astra.lol/events/event", {"subject": "New title"}),
    ]
