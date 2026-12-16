"""Calendar tools: calendars, events, calendarView, availability, scheduling."""

from __future__ import annotations

from datetime import date, timedelta
import re
from typing import TYPE_CHECKING, Annotated, Any

from fastmcp.exceptions import ToolError
from pydantic import Field

from .._context import get_context
from .._util import slim
from ..models import (
    Attendee,
    DateTimeTimeZone,
    Importance,
    ItemBody,
    Location,
    PatternedRecurrence,
    Recipient,
    ShowAs,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP


def _user_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}"


def _calendar_root(upn: str | None, calendar_id: str | None) -> str:
    base = _user_root(upn)
    if calendar_id is None:
        return f"{base}/calendar"
    return f"{base}/calendars/{calendar_id}"


def _all_day_date(value: str, field: str) -> date:
    """Accept local midnight, including Graph's seven-digit zero fraction."""
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T00:00(?::00(?:\.0+)?)?)?", value):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            pass
    raise ToolError(f"All-day {field} must be a valid YYYY-MM-DD or local midnight (T00:00:00) without an offset.")


def _event_times(
    start: DateTimeTimeZone | None,
    end: DateTimeTimeZone | None,
    is_all_day: bool | None,
    *,
    creating: bool,
) -> dict[str, Any]:
    if is_all_day is not None and not creating and (start is None or end is None):
        raise ToolError("Supply both start and end when setting is_all_day on update. Omit the flag to keep the mode.")

    if is_all_day and start is not None:
        zone = start.time_zone
        if not zone.strip() or (end is not None and end.time_zone != zone):
            raise ToolError("All-day start and end must use the same time zone. In the CLI, set only --start-tz.")
        first = _all_day_date(start.date_time, "start")
        if end is None:
            if first == date.max:
                raise ToolError("All-day start must allow a next-day end before year 10000.")
            stop = first + timedelta(days=1)
        else:
            stop = _all_day_date(end.date_time, "end")
            if stop <= first:
                raise ToolError("All-day end is exclusive and must be after start. For one day, use the next date.")
        return {
            "isAllDay": True,
            "start": {"dateTime": f"{first}T00:00:00", "timeZone": zone},
            "end": {"dateTime": f"{stop}T00:00:00", "timeZone": zone},
        }

    if creating and end is None:
        raise ToolError("Timed events require end. For a single all-day event, set is_all_day=true.")
    times: dict[str, Any] = {}
    if is_all_day is False:
        times["isAllDay"] = False
    for field, value in (("start", start), ("end", end)):
        if value is not None:
            if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value.date_time):
                raise ToolError(f"Date-only {field} requires is_all_day=true (--is-all-day). Otherwise include a time.")
            times[field] = value.model_dump(by_alias=True)
    return times


def register(mcp: FastMCP) -> None:
    """Register calendar tools."""

    @mcp.tool
    async def list_calendars(
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List the user's calendars (default calendar plus any extra calendars they own)."""
        ctx = get_context()
        cals = await ctx.graph.collect(f"{_user_root(upn)}/calendars")
        return {"calendars": [slim(c) for c in cals]}

    @mcp.tool
    async def create_calendar(
        name: Annotated[str, Field(min_length=1, description="Calendar display name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create an additional calendar owned by the user."""
        ctx = get_context()
        return await ctx.graph.post(f"{_user_root(upn)}/calendars", json={"name": name})

    @mcp.tool
    async def list_events(
        calendar_id: Annotated[
            str | None,
            Field(default=None, description="Calendar id or null for the default calendar."),
        ] = None,
        filter_: Annotated[
            str | None,
            Field(
                default=None,
                alias="filter",
                description="OData $filter (e.g. \"contains(subject,'standup')\").",
            ),
        ] = None,
        order_by: Annotated[
            str,
            Field(default="start/dateTime desc"),
        ] = "start/dateTime desc",
        top: Annotated[int, Field(default=25, ge=1, le=999)] = 25,
        skip: Annotated[int | None, Field(default=None, ge=0)] = None,
        max_pages: Annotated[int, Field(default=1, ge=1, le=20)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List events from a calendar (no recurrence expansion — use list_calendar_view for that)."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {
            "$top": top,
            "$orderby": order_by,
        }
        if filter_ is not None:
            params["$filter"] = filter_
        if skip is not None:
            params["$skip"] = skip
        events = await ctx.graph.collect(
            f"{_calendar_root(upn, calendar_id)}/events",
            params=params,
            max_pages=max_pages,
            max_items=top * max_pages,
        )
        return {"events": [slim(e) for e in events], "count": len(events)}

    @mcp.tool
    async def get_event(
        event_id: Annotated[str, Field(description="Event id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Fetch a single event by id."""
        ctx = get_context()
        return await ctx.graph.get(f"{_user_root(upn)}/events/{event_id}")

    @mcp.tool
    async def list_calendar_view(
        start_datetime: Annotated[
            str,
            Field(description="ISO 8601 start of the window, e.g. 2026-05-20T00:00:00."),
        ],
        end_datetime: Annotated[
            str,
            Field(description="ISO 8601 end of the window, e.g. 2026-05-27T23:59:59."),
        ],
        calendar_id: Annotated[str | None, Field(default=None)] = None,
        time_zone: Annotated[
            str | None,
            Field(default=None, description="Prefer outlook.timezone header value. Default: UTC."),
        ] = None,
        top: Annotated[int, Field(default=100, ge=1, le=999)] = 100,
        max_pages: Annotated[int, Field(default=5, ge=1, le=20)] = 5,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Expand recurring events in a date range. This is the right endpoint for ``events between X and Y``."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {
            "startDateTime": start_datetime,
            "endDateTime": end_datetime,
            "$top": top,
        }
        headers = {"Prefer": f'outlook.timezone="{time_zone}"'} if time_zone else None
        events = await ctx.graph.collect(
            f"{_calendar_root(upn, calendar_id)}/calendarView",
            params=params,
            max_pages=max_pages,
            max_items=top * max_pages,
        )
        # collect() doesn't accept headers, so issue first-page check ourselves if header needed
        if headers is not None:
            # Re-fetch with header for tz-aware results.
            first = await ctx.graph.get(
                f"{_calendar_root(upn, calendar_id)}/calendarView",
                params=params,
                headers=headers,
            )
            if isinstance(first, dict):
                value_obj = first.get("value")
                if isinstance(value_obj, list):
                    events = [v for v in value_obj if isinstance(v, dict)]
        return {"events": [slim(e) for e in events], "count": len(events)}

    @mcp.tool
    async def create_event(
        subject: Annotated[str, Field(description="Subject / title of the event.")],
        start: Annotated[DateTimeTimeZone, Field(description="Local ISO date and time, or YYYY-MM-DD for all-day.")],
        end: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Required for timed events. All-day: exclusive; omit for one day."),
        ] = None,
        body: Annotated[ItemBody | None, Field(default=None)] = None,
        location: Annotated[Location | None, Field(default=None)] = None,
        attendees: Annotated[list[Attendee] | None, Field(default=None)] = None,
        is_online_meeting: Annotated[bool | None, Field(default=None)] = None,
        online_meeting_provider: Annotated[
            str | None,
            Field(default=None, description="e.g. 'teamsForBusiness'."),
        ] = None,
        recurrence: Annotated[PatternedRecurrence | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        show_as: Annotated[ShowAs | None, Field(default=None)] = None,
        reminder_minutes_before_start: Annotated[int | None, Field(default=None, ge=0)] = None,
        is_reminder_on: Annotated[bool | None, Field(default=None)] = None,
        allow_new_time_proposals: Annotated[bool | None, Field(default=None)] = None,
        calendar_id: Annotated[str | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
        is_all_day: Annotated[
            bool | None,
            Field(default=None, description="Create an all-day event instead of a timed one."),
        ] = None,
    ) -> dict[str, Any]:
        """Create a calendar event. Timed events require both start and end.

        For one day, use --is-all-day --start 2026-12-20. For multiple days,
        set --end to the first excluded date. Use dates or local midnight
        (T00:00:00) without an offset. Supply the same timeZone on each
        bound; in the CLI, --start-tz alone sets both with --is-all-day.
        """
        ctx = get_context()
        event_body = _event_times(start, end, is_all_day, creating=True)
        event_body["subject"] = subject
        if body is not None:
            event_body["body"] = body.model_dump(by_alias=True, exclude_none=True)
        if location is not None:
            event_body["location"] = location.model_dump(by_alias=True)
        if attendees:
            event_body["attendees"] = [a.model_dump(by_alias=True, exclude_none=True) for a in attendees]
        if is_online_meeting is not None:
            event_body["isOnlineMeeting"] = is_online_meeting
        if online_meeting_provider is not None:
            event_body["onlineMeetingProvider"] = online_meeting_provider
        if recurrence is not None:
            event_body["recurrence"] = recurrence.model_dump(by_alias=True, exclude_none=True)
        if categories is not None:
            event_body["categories"] = categories
        if importance is not None:
            event_body["importance"] = importance
        if show_as is not None:
            event_body["showAs"] = show_as
        if reminder_minutes_before_start is not None:
            event_body["reminderMinutesBeforeStart"] = reminder_minutes_before_start
        if is_reminder_on is not None:
            event_body["isReminderOn"] = is_reminder_on
        if allow_new_time_proposals is not None:
            event_body["allowNewTimeProposals"] = allow_new_time_proposals
        return await ctx.graph.post(f"{_calendar_root(upn, calendar_id)}/events", json=event_body)

    @mcp.tool
    async def update_event(
        event_id: Annotated[str, Field(description="Event id.")],
        subject: Annotated[str | None, Field(default=None)] = None,
        body: Annotated[ItemBody | None, Field(default=None)] = None,
        start: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Local ISO date and time, or YYYY-MM-DD for all-day."),
        ] = None,
        end: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Local ISO date and time, or exclusive end date for all-day."),
        ] = None,
        location: Annotated[Location | None, Field(default=None)] = None,
        attendees: Annotated[list[Attendee] | None, Field(default=None)] = None,
        recurrence: Annotated[PatternedRecurrence | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        show_as: Annotated[ShowAs | None, Field(default=None)] = None,
        reminder_minutes_before_start: Annotated[int | None, Field(default=None, ge=0)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
        is_all_day: Annotated[
            bool | None,
            Field(default=None, description="Set all-day or timed mode. Omit to keep the current mode."),
        ] = None,
    ) -> dict[str, Any]:
        """Partially update an event. Setting either mode requires start and end.

        For one day, use --is-all-day --start 2026-12-20 --end 2026-12-21.
        The end is exclusive. Use dates or local midnight (T00:00:00) without
        an offset. Supply the same timeZone on each bound; in the CLI,
        --start-tz alone sets both with --is-all-day. To switch to timed,
        use --no-is-all-day with two timestamps.
        """
        ctx = get_context()
        patch = _event_times(start, end, is_all_day, creating=False)
        if subject is not None:
            patch["subject"] = subject
        if body is not None:
            patch["body"] = body.model_dump(by_alias=True, exclude_none=True)
        if location is not None:
            patch["location"] = location.model_dump(by_alias=True)
        if attendees is not None:
            patch["attendees"] = [a.model_dump(by_alias=True, exclude_none=True) for a in attendees]
        if recurrence is not None:
            patch["recurrence"] = recurrence.model_dump(by_alias=True, exclude_none=True)
        if categories is not None:
            patch["categories"] = categories
        if importance is not None:
            patch["importance"] = importance
        if show_as is not None:
            patch["showAs"] = show_as
        if reminder_minutes_before_start is not None:
            patch["reminderMinutesBeforeStart"] = reminder_minutes_before_start
        if not patch:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(f"{_user_root(upn)}/events/{event_id}", json=patch)

    @mcp.tool
    async def delete_event(
        event_id: Annotated[str, Field(description="Event id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Cancel/delete a calendar event."""
        ctx = get_context()
        await ctx.graph.delete(f"{_user_root(upn)}/events/{event_id}")
        return {"status": "deleted", "event_id": event_id}

    @mcp.tool
    async def accept_event(
        event_id: Annotated[str, Field(description="Event id.")],
        comment: Annotated[str, Field(default="")] = "",
        send_response: Annotated[bool, Field(default=True)] = True,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Accept a meeting invitation."""
        ctx = get_context()
        await ctx.graph.post(
            f"{_user_root(upn)}/events/{event_id}/accept",
            json={"comment": comment, "sendResponse": send_response},
        )
        return {"status": "accepted", "event_id": event_id}

    @mcp.tool
    async def decline_event(
        event_id: Annotated[str, Field(description="Event id.")],
        comment: Annotated[str, Field(default="")] = "",
        send_response: Annotated[bool, Field(default=True)] = True,
        proposed_new_time: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Optional new time to propose with decline."),
        ] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Decline a meeting invitation, optionally proposing a new time."""
        ctx = get_context()
        body: dict[str, Any] = {"comment": comment, "sendResponse": send_response}
        if proposed_new_time is not None:
            body["proposedNewTime"] = {
                "start": proposed_new_time.model_dump(by_alias=True),
                "end": proposed_new_time.model_dump(by_alias=True),
            }
        await ctx.graph.post(f"{_user_root(upn)}/events/{event_id}/decline", json=body)
        return {"status": "declined", "event_id": event_id}

    @mcp.tool
    async def tentatively_accept_event(
        event_id: Annotated[str, Field(description="Event id.")],
        comment: Annotated[str, Field(default="")] = "",
        send_response: Annotated[bool, Field(default=True)] = True,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Tentatively accept a meeting invitation."""
        ctx = get_context()
        await ctx.graph.post(
            f"{_user_root(upn)}/events/{event_id}/tentativelyAccept",
            json={"comment": comment, "sendResponse": send_response},
        )
        return {"status": "tentative", "event_id": event_id}

    @mcp.tool
    async def get_schedule(
        schedules: Annotated[
            list[str],
            Field(description="UPNs/emails of users, rooms, or resources to check. Max 20."),
        ],
        start_datetime: Annotated[DateTimeTimeZone, Field(description="Window start.")],
        end_datetime: Annotated[DateTimeTimeZone, Field(description="Window end. Must be within 62 days of start.")],
        availability_view_interval: Annotated[
            int,
            Field(default=30, ge=5, le=1440, description="Minutes per slot in availabilityView string."),
        ] = 30,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Free/busy lookup for multiple users in a window. Supports app-only auth.

        Limits: up to 20 entities, window <= 62 days. The default user's calendar
        is used as the perspective (timezone) for the call.
        """
        ctx = get_context()
        body = {
            "schedules": schedules,
            "startTime": start_datetime.model_dump(by_alias=True),
            "endTime": end_datetime.model_dump(by_alias=True),
            "availabilityViewInterval": availability_view_interval,
        }
        return await ctx.graph.post(f"{_user_root(upn)}/calendar/getSchedule", json=body)

    @mcp.tool
    def find_meeting_times(
        attendees: Annotated[list[Recipient], Field(description="Required + optional attendees.")],  # ruff: ignore[unused-function-parameter]
        duration_minutes: Annotated[int, Field(default=30, ge=15, le=1440)] = 30,  # ruff: ignore[unused-function-parameter]
        upn: Annotated[str | None, Field(default=None)] = None,  # ruff: ignore[unused-function-parameter]
    ) -> dict[str, Any]:
        """⚠ NOT SUPPORTED IN APP-ONLY AUTH.

        ``findMeetingTimes`` only supports delegated permissions, never application
        permissions. This tool is a stub that returns an explanatory error so the
        caller doesn't get a confusing 403 from Graph. Use ``get_schedule`` instead
        and compute suggested times client-side.
        """
        return {
            "error": "findMeetingTimes is not supported with application permissions",
            "remediation": (
                "Use get_schedule to retrieve free/busy data for the attendees, then "
                "compute candidate meeting times client-side. findMeetingTimes only "
                "works with delegated (signed-in user) tokens."
            ),
            "doc": "https://learn.microsoft.com/graph/outlook-get-free-busy-schedule#how-does-getschedule-compare-with-findmeetingtimes",
        }
