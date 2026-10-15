"""Shared Pydantic v2 models for tool inputs and Graph payload fragments.

These models are reused across multiple tools. Tool-specific input models live
inside the tool modules themselves where they're only used once.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Importance = Literal["low", "normal", "high"]
Sensitivity = Literal["normal", "personal", "private", "confidential"]
BodyContentType = Literal["text", "html"]
AttendeeType = Literal["required", "optional", "resource"]
ShowAs = Literal["free", "tentative", "busy", "oof", "workingElsewhere", "unknown"]
RecurrencePatternType = Literal[
    "daily",
    "weekly",
    "absoluteMonthly",
    "relativeMonthly",
    "absoluteYearly",
    "relativeYearly",
]
RecurrenceRangeType = Literal["endDate", "noEnd", "numbered"]
DayOfWeek = Literal[
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
]
WeekIndex = Literal["first", "second", "third", "fourth", "last"]
MessageActionFlag = Literal[
    "any",
    "call",
    "doNotForward",
    "followUp",
    "fyi",
    "forward",
    "noResponseNecessary",
    "read",
    "reply",
    "replyToAll",
    "review",
]
TaskImportance = Literal["low", "normal", "high"]
TaskStatus = Literal["notStarted", "inProgress", "completed", "waitingOnOthers", "deferred"]
AutoRepliesStatus = Literal["disabled", "alwaysEnabled", "scheduled"]
AutoRepliesExternalAudience = Literal["none", "contactsOnly", "all"]
CategoryColor = Literal[
    "none",
    "preset0",
    "preset1",
    "preset2",
    "preset3",
    "preset4",
    "preset5",
    "preset6",
    "preset7",
    "preset8",
    "preset9",
    "preset10",
    "preset11",
    "preset12",
    "preset13",
    "preset14",
    "preset15",
    "preset16",
    "preset17",
    "preset18",
    "preset19",
    "preset20",
    "preset21",
    "preset22",
    "preset23",
    "preset24",
]




class StrictModel(BaseModel):
    """Pydantic base that forbids unknown fields — catches schema typos early."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# --------------------------------------------------------------------- common
class EmailAddress(StrictModel):
    """Email address with optional display name."""

    address: Annotated[str, Field(description="Email address, e.g. someone@example.com.")]
    name: Annotated[str | None, Field(default=None, description="Optional display name.")]


class Recipient(StrictModel):
    """Recipient envelope used in to/cc/bcc and similar collections."""

    email_address: Annotated[EmailAddress, Field(alias="emailAddress")]


class DateTimeTimeZone(StrictModel):
    """Graph's dateTimeTimeZone shape: ``{"dateTime": "...", "timeZone": "..."}``."""

    date_time: Annotated[
        str,
        Field(alias="dateTime", description="ISO 8601 datetime without offset, e.g. 2026-05-20T14:00:00."),
    ]
    time_zone: Annotated[
        str,
        Field(alias="timeZone", description="IANA or Windows time-zone name. Pacific Standard Time, UTC, etc."),
    ]


class ItemBody(StrictModel):
    """Body of a message, event, or task."""

    content: Annotated[str, Field(description="Body content as text or HTML.")]
    content_type: Annotated[
        BodyContentType,
        Field(alias="contentType", default="text"),
    ] = "text"


# ---------------------------------------------------------------------- events
class Attendee(StrictModel):
    """Calendar event attendee."""

    email_address: Annotated[EmailAddress, Field(alias="emailAddress")]
    type: Annotated[AttendeeType, Field(default="required")] = "required"


class Location(StrictModel):
    """Event location."""

    display_name: Annotated[str, Field(alias="displayName")]


class RecurrencePattern(StrictModel):
    """Recurrence pattern (frequency)."""

    type: RecurrencePatternType
    interval: Annotated[int, Field(default=1, ge=1)] = 1
    days_of_week: Annotated[
        list[DayOfWeek] | None,
        Field(alias="daysOfWeek", default=None),
    ] = None
    first_day_of_week: Annotated[DayOfWeek | None, Field(alias="firstDayOfWeek", default=None)] = None
    day_of_month: Annotated[int | None, Field(alias="dayOfMonth", default=None, ge=1, le=31)] = None
    month: Annotated[int | None, Field(default=None, ge=1, le=12)] = None
    index: Annotated[WeekIndex | None, Field(default=None)] = None


class RecurrenceRange(StrictModel):
    """Recurrence range (how long it lasts)."""

    type: RecurrenceRangeType
    start_date: Annotated[str, Field(alias="startDate", description="ISO date, e.g. 2026-05-20.")]
    end_date: Annotated[str | None, Field(alias="endDate", default=None)] = None
    number_of_occurrences: Annotated[int | None, Field(alias="numberOfOccurrences", default=None, ge=1)] = None
    recurrence_time_zone: Annotated[str | None, Field(alias="recurrenceTimeZone", default=None)] = None


class PatternedRecurrence(StrictModel):
    """The full recurrence object: pattern + range."""

    pattern: RecurrencePattern
    range: RecurrenceRange


# ----------------------------------------------------------------- attachments
class FileAttachmentInput(StrictModel):
    """A file attachment to be uploaded inline (base64 contentBytes).

    For attachments larger than ~3 MB use the upload-session endpoint
    separately — that's outside the scope of v1.
    """

    name: Annotated[str, Field(description="Filename including extension.")]
    content_bytes: Annotated[
        str,
        Field(alias="contentBytes", description="Base64-encoded file content."),
    ]
    content_type: Annotated[
        str | None,
        Field(alias="contentType", default=None, description="MIME type. Defaults to application/octet-stream."),
    ] = None


# ----------------------------------------------------------- internet headers
class InternetMessageHeader(StrictModel):
    """Custom Internet-style message header (X-* names recommended)."""

    name: str
    value: str


# ----------------------------------------------------------- date helpers
def coerce_datetime(value: str | datetime) -> str:
    """Coerce a datetime or ISO string to ISO 8601 without offset (Graph DateTimeTimeZone friendly)."""
    if isinstance(value, datetime):
        # Drop tzinfo — Graph wants the wall time + a separate time-zone field.
        return value.replace(tzinfo=None).isoformat(timespec="seconds")
    # Trust caller's ISO string; strip a trailing Z if present.
    return value.rstrip("Z")
