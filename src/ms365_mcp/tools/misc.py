"""Miscellaneous user and mailbox tools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from .._context import get_context
from ..models import (
    AutoRepliesExternalAudience,
    CategoryColor,
    AutoRepliesStatus,
    DateTimeTimeZone,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP


def _user_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}"


def register(mcp: FastMCP) -> None:
    """Register misc tools."""

    @mcp.tool
    async def get_user_profile(
        upn: Annotated[str | None, Field(default=None)] = None,
        include_mailbox_settings: Annotated[bool, Field(default=True)] = True,
    ) -> dict[str, Any]:
        """Get the configured (or overridden) user's profile.

        Returns displayName, mail/userPrincipalName, jobTitle, etc. Optionally
        also fetches mailbox settings (timezone, working hours, automatic replies).
        """
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {
            "$select": "id,displayName,givenName,surname,mail,userPrincipalName,jobTitle,department,officeLocation,preferredLanguage,assignedLicenses,accountEnabled",
        }
        profile = await ctx.graph.get(_user_root(upn), params=params)
        if include_mailbox_settings:
            mbox = await ctx.graph.get(f"{_user_root(upn)}/mailboxSettings")
            if isinstance(profile, dict):
                profile["mailboxSettings"] = mbox
        return profile if isinstance(profile, dict) else {"raw": profile}

    @mcp.tool
    async def get_mailbox_settings(
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Read the user's mailbox settings."""
        ctx = get_context()
        return await ctx.graph.get(f"{_user_root(upn)}/mailboxSettings")

    @mcp.tool
    async def list_master_categories(
        top: Annotated[
            int,
            Field(default=100, ge=1, le=999, description="Graph page size; all pages are returned."),
        ] = 100,
        upn: Annotated[
            str | None,
            Field(default=None, description="Override the default user UPN."),
        ] = None,
    ) -> dict[str, Any]:
        """List every category in the user's Outlook master category list."""
        ctx = get_context()
        categories = await ctx.graph.collect(
            f"{_user_root(upn)}/outlook/masterCategories",
            params={"$top": top},
        )
        return {"categories": categories, "count": len(categories)}

    @mcp.tool
    async def create_master_category(
        display_name: Annotated[
            str,
            Field(min_length=1, description="Unique display name for the Outlook category."),
        ],
        color: Annotated[
            CategoryColor,
            Field(default="preset0", description="Outlook color preset (none or preset0 through preset24)."),
        ] = "preset0",
        upn: Annotated[
            str | None,
            Field(default=None, description="Override the default user UPN."),
        ] = None,
    ) -> dict[str, Any]:
        """Create a persistent category in the user's Outlook master category list."""
        ctx = get_context()
        return await ctx.graph.post(
            f"{_user_root(upn)}/outlook/masterCategories",
            json={"displayName": display_name, "color": color},
        )

    @mcp.tool
    async def set_automatic_replies(
        status: Annotated[AutoRepliesStatus, Field(description="disabled, alwaysEnabled, or scheduled.")],
        internal_reply_message: Annotated[
            str | None,
            Field(default=None, description="HTML or plain text reply for internal senders."),
        ] = None,
        external_reply_message: Annotated[
            str | None,
            Field(default=None, description="HTML or plain text reply for external senders."),
        ] = None,
        external_audience: Annotated[
            AutoRepliesExternalAudience | None,
            Field(default=None, description="none, contactsOnly, or all."),
        ] = None,
        scheduled_start: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Required when status=scheduled."),
        ] = None,
        scheduled_end: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, description="Required when status=scheduled."),
        ] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Configure automatic replies (Out of Office).

        Examples:
            * To turn off: ``set_automatic_replies(status="disabled")``
            * To enable on a schedule: pass ``scheduled_start`` + ``scheduled_end``.
        """
        ctx = get_context()
        auto: dict[str, Any] = {"status": status}
        if internal_reply_message is not None:
            auto["internalReplyMessage"] = internal_reply_message
        if external_reply_message is not None:
            auto["externalReplyMessage"] = external_reply_message
        if external_audience is not None:
            auto["externalAudience"] = external_audience
        if scheduled_start is not None:
            auto["scheduledStartDateTime"] = scheduled_start.model_dump(by_alias=True)
        if scheduled_end is not None:
            auto["scheduledEndDateTime"] = scheduled_end.model_dump(by_alias=True)
        return await ctx.graph.patch(
            f"{_user_root(upn)}/mailboxSettings",
            json={"automaticRepliesSetting": auto},
        )
