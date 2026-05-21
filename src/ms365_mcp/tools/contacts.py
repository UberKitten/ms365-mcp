"""Contacts and contact folders."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from .._context import get_context
from .._util import normalize_search, slim
from ..models import EmailAddress, StrictModel

if TYPE_CHECKING:
    from fastmcp import FastMCP


class PhysicalAddress(StrictModel):
    """A physical address."""

    street: Annotated[str | None, Field(default=None)] = None
    city: Annotated[str | None, Field(default=None)] = None
    state: Annotated[str | None, Field(default=None)] = None
    postal_code: Annotated[str | None, Field(alias="postalCode", default=None)] = None
    country_or_region: Annotated[str | None, Field(alias="countryOrRegion", default=None)] = None


class ContactInput(StrictModel):
    """Inputs accepted when creating or updating a contact (Graph contact resource)."""

    given_name: Annotated[str | None, Field(alias="givenName", default=None)] = None
    surname: Annotated[str | None, Field(default=None)] = None
    middle_name: Annotated[str | None, Field(alias="middleName", default=None)] = None
    display_name: Annotated[str | None, Field(alias="displayName", default=None)] = None
    nick_name: Annotated[str | None, Field(alias="nickName", default=None)] = None
    title: Annotated[str | None, Field(default=None)] = None
    company_name: Annotated[str | None, Field(alias="companyName", default=None)] = None
    job_title: Annotated[str | None, Field(alias="jobTitle", default=None)] = None
    department: Annotated[str | None, Field(default=None)] = None
    email_addresses: Annotated[
        list[EmailAddress] | None,
        Field(alias="emailAddresses", default=None),
    ] = None
    business_phones: Annotated[list[str] | None, Field(alias="businessPhones", default=None)] = None
    mobile_phone: Annotated[str | None, Field(alias="mobilePhone", default=None)] = None
    home_phones: Annotated[list[str] | None, Field(alias="homePhones", default=None)] = None
    home_address: Annotated[PhysicalAddress | None, Field(alias="homeAddress", default=None)] = None
    business_address: Annotated[PhysicalAddress | None, Field(alias="businessAddress", default=None)] = None
    other_address: Annotated[PhysicalAddress | None, Field(alias="otherAddress", default=None)] = None
    birthday: Annotated[str | None, Field(default=None, description="ISO 8601 date.")] = None
    personal_notes: Annotated[str | None, Field(alias="personalNotes", default=None)] = None
    categories: Annotated[list[str] | None, Field(default=None)] = None


def _user_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}"


def _contacts_root(upn: str | None, folder_id: str | None) -> str:
    base = _user_root(upn)
    if folder_id is None:
        return f"{base}/contacts"
    return f"{base}/contactFolders/{folder_id}/contacts"


def register(mcp: FastMCP) -> None:
    """Register contact tools."""

    @mcp.tool
    async def list_contact_folders(
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List contact folders."""
        ctx = get_context()
        folders = await ctx.graph.collect(f"{_user_root(upn)}/contactFolders")
        return {"folders": [slim(f) for f in folders], "count": len(folders)}

    @mcp.tool
    async def list_contacts(
        folder_id: Annotated[str | None, Field(default=None)] = None,
        filter_: Annotated[str | None, Field(default=None, alias="filter")] = None,
        order_by: Annotated[str, Field(default="displayName")] = "displayName",
        top: Annotated[int, Field(default=50, ge=1, le=999)] = 50,
        max_pages: Annotated[int, Field(default=1, ge=1, le=20)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List contacts (optionally in a specific folder)."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {"$top": top, "$orderby": order_by}
        if filter_:
            params["$filter"] = filter_
        contacts = await ctx.graph.collect(
            _contacts_root(upn, folder_id),
            params=params,
            max_pages=max_pages,
            max_items=top * max_pages,
        )
        return {"contacts": [slim(c) for c in contacts], "count": len(contacts)}

    @mcp.tool
    async def search_contacts(
        query: Annotated[
            str,
            Field(
                description=(
                    "$search KQL string (matches name, email, company, etc.). Pass the bare term — "
                    "the server wraps it in the double-quotes Graph requires, and strips one outer "
                    "pair if you pre-quoted. Graph's search index is async: new/updated contacts "
                    "typically take ~30-60s to become findable via $search."
                ),
            ),
        ],
        top: Annotated[int, Field(default=25, ge=1, le=999)] = 25,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Search contacts via Graph ``$search``."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {"$search": normalize_search(query), "$top": top}
        contacts = await ctx.graph.collect(f"{_user_root(upn)}/contacts", params=params, max_items=top)
        return {"contacts": [slim(c) for c in contacts], "count": len(contacts)}

    @mcp.tool
    async def get_contact(
        contact_id: Annotated[str, Field(description="Contact id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Fetch a single contact by id."""
        ctx = get_context()
        return await ctx.graph.get(f"{_user_root(upn)}/contacts/{contact_id}")

    @mcp.tool
    async def create_contact(
        contact: Annotated[ContactInput, Field(description="Contact fields.")],
        folder_id: Annotated[str | None, Field(default=None, description="Folder id, or null for default.")] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a contact."""
        ctx = get_context()
        body = contact.model_dump(by_alias=True, exclude_none=True)
        return await ctx.graph.post(_contacts_root(upn, folder_id), json=body)

    @mcp.tool
    async def update_contact(
        contact_id: Annotated[str, Field(description="Contact id.")],
        contact: Annotated[ContactInput, Field(description="Partial fields to update.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Partially update a contact."""
        ctx = get_context()
        body = contact.model_dump(by_alias=True, exclude_none=True)
        if not body:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(f"{_user_root(upn)}/contacts/{contact_id}", json=body)

    @mcp.tool
    async def delete_contact(
        contact_id: Annotated[str, Field(description="Contact id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a contact."""
        ctx = get_context()
        await ctx.graph.delete(f"{_user_root(upn)}/contacts/{contact_id}")
        return {"status": "deleted", "contact_id": contact_id}
