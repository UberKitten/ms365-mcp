"""Mail tools: messages, folders, attachments, send/reply/forward, bulk ops."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from .._context import get_context
from .._util import build_message_query, quote, slim, take_select
from ..models import (
    FileAttachmentInput,
    Importance,
    InternetMessageHeader,
    ItemBody,
    Recipient,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP


_DEFAULT_MESSAGE_FIELDS = (
    "id",
    "subject",
    "from",
    "toRecipients",
    "ccRecipients",
    "receivedDateTime",
    "sentDateTime",
    "isRead",
    "isDraft",
    "hasAttachments",
    "importance",
    "categories",
    "conversationId",
    "internetMessageId",
    "webLink",
    "parentFolderId",
)

_WELL_KNOWN_FOLDERS = frozenset(
    {
        "archive",
        "clutter",
        "conflicts",
        "conversationhistory",
        "deleteditems",
        "drafts",
        "inbox",
        "junkemail",
        "localfailures",
        "msgfolderroot",
        "outbox",
        "recoverableitemsdeletions",
        "scheduled",
        "searchfolders",
        "sentitems",
        "serverfailures",
        "syncissues",
    },
)


def _user_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}"


def _folder_segment(folder_id: str | None) -> str:
    """Return the path segment for an optional folder id.

    Accepts either a Graph folder id or a well-known name (``inbox``, ``drafts``,
    etc). Returns an empty string when no folder is given (caller uses the
    user-level /messages endpoint).
    """
    if folder_id is None:
        return ""
    if folder_id.lower() in _WELL_KNOWN_FOLDERS:
        return f"/mailFolders/{folder_id.lower()}"
    return f"/mailFolders/{folder_id}"


def register(mcp: FastMCP) -> None:
    """Register mail tools on the FastMCP instance."""

    # -------------------------------------------------------------- folders
    @mcp.tool
    async def list_mail_folders(
        upn: Annotated[str | None, Field(default=None, description="Override the default user UPN.")] = None,
        parent_id: Annotated[
            str | None,
            Field(
                default=None,
                description=(
                    "Parent folder id or well-known name (inbox, sentitems, drafts, ...). "
                    "Omit to list root mail folders."
                ),
            ),
        ] = None,
        include_hidden: Annotated[bool, Field(default=False)] = False,
        top: Annotated[
            int,
            Field(default=100, ge=1, le=999, description="Graph page size; all pages are returned."),
        ] = 100,
    ) -> dict[str, Any]:
        """List root mail folders, or the immediate children of a selected parent.

        Follows every ``@odata.nextLink`` page returned by Graph.
        """
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {"$top": top}
        if include_hidden:
            params["includeHiddenFolders"] = "true"
        path = f"{_user_root(upn)}/mailFolders"
        if parent_id is not None:
            path = f"{_user_root(upn)}{_folder_segment(parent_id)}/childFolders"
        folders = await ctx.graph.collect(path, params=params)
        return {"folders": [slim(f) for f in folders]}

    @mcp.tool
    async def get_mail_folder(
        folder_id: Annotated[str, Field(description="Folder id or well-known name (inbox, sentitems, drafts, ...).")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Get a single mail folder by id or well-known name."""
        ctx = get_context()
        return await ctx.graph.get(f"{_user_root(upn)}{_folder_segment(folder_id)}")

    @mcp.tool
    async def create_mail_folder(
        display_name: Annotated[str, Field(description="Display name for the new folder.")],
        parent_id: Annotated[
            str | None,
            Field(default=None, description="Parent folder id or well-known name. Root if absent."),
        ] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a mail folder under root or a parent folder."""
        ctx = get_context()
        if parent_id is None:
            path = f"{_user_root(upn)}/mailFolders"
        else:
            path = f"{_user_root(upn)}{_folder_segment(parent_id)}/childFolders"
        return await ctx.graph.post(path, json={"displayName": display_name})

    @mcp.tool
    async def rename_mail_folder(
        folder_id: Annotated[str, Field(description="Folder id to rename.")],
        display_name: Annotated[str, Field(description="New display name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Rename a mail folder."""
        ctx = get_context()
        return await ctx.graph.patch(
            f"{_user_root(upn)}/mailFolders/{folder_id}",
            json={"displayName": display_name},
        )

    @mcp.tool
    async def move_mail_folder(
        folder_id: Annotated[str, Field(description="Folder id to move.")],
        destination_id: Annotated[str, Field(description="New parent folder id or well-known name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Move a mail folder under a new parent."""
        ctx = get_context()
        return await ctx.graph.post(
            f"{_user_root(upn)}/mailFolders/{folder_id}/move",
            json={"destinationId": destination_id},
        )

    @mcp.tool
    async def delete_mail_folder(
        folder_id: Annotated[str, Field(description="Folder id to delete.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a mail folder."""
        ctx = get_context()
        await ctx.graph.delete(f"{_user_root(upn)}/mailFolders/{folder_id}")
        return {"status": "deleted", "folder_id": folder_id}

    # -------------------------------------------------------------- listing
    @mcp.tool
    async def list_messages(
        folder_id: Annotated[
            str | None,
            Field(default="inbox", description="Folder id, well-known name, or null for user root."),
        ] = "inbox",
        filter_: Annotated[
            str | None,
            Field(
                default=None,
                alias="filter",
                description=(
                    'OData $filter expression, e.g. "isRead eq false" or '
                    "\"from/emailAddress/address eq 'a@b.com'\". When combined with order_by, "
                    "Graph requires the order_by property to appear in the filter — if not, "
                    "we drop order_by and add a warning."
                ),
            ),
        ] = None,
        search: Annotated[
            str | None,
            Field(
                default=None,
                description=(
                    "$search KQL string. Pass the bare term ('foo' or 'from:noreply') — the server "
                    "wraps it in the double-quotes Graph requires, and strips one outer pair if you "
                    "pre-quoted. Compatibility: $search and $orderby together cause Graph to ignore "
                    "$orderby silently (results come back in relevance order), so we drop $orderby "
                    "and warn. $search and $filter can be combined, but most filter operators are "
                    "restricted in that mode — stick to simple equality predicates. Graph's search "
                    "index is async: messages typically take ~30-60s after delivery to become "
                    "findable via $search; fall back to $filter+$orderby for immediate-after-send "
                    "lookups."
                ),
            ),
        ] = None,
        order_by: Annotated[
            str | None,
            Field(default="receivedDateTime desc", description="OData $orderby."),
        ] = "receivedDateTime desc",
        top: Annotated[int, Field(default=25, ge=1, le=999)] = 25,
        skip: Annotated[int | None, Field(default=None, ge=0)] = None,
        include_body: Annotated[bool, Field(default=False)] = False,
        max_pages: Annotated[int, Field(default=1, ge=1, le=20)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List messages, paginated. Returns at most ``top * max_pages`` messages."""
        ctx = get_context()
        params, warnings = build_message_query(
            filter_=filter_,
            search=search,
            select=take_select(_DEFAULT_MESSAGE_FIELDS, include_body=include_body),
            orderby=order_by,
            top=top,
            skip=skip,
        )
        path = f"{_user_root(upn)}{_folder_segment(folder_id)}/messages"
        items = await ctx.graph.collect(path, params=params, max_pages=max_pages, max_items=top * max_pages)
        return {"messages": [slim(m) for m in items], "warnings": warnings, "count": len(items)}

    @mcp.tool
    async def get_message(
        message_id: Annotated[str, Field(description="Message id.")],
        include_body: Annotated[bool, Field(default=True)] = True,
        include_attachments_metadata: Annotated[bool, Field(default=False)] = False,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Fetch a single message by id."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {}
        if not include_body:
            params["$select"] = ",".join(_DEFAULT_MESSAGE_FIELDS)
        msg = await ctx.graph.get(f"{_user_root(upn)}/messages/{message_id}", params=params or None)
        if include_attachments_metadata and isinstance(msg, dict) and msg.get("hasAttachments"):
            atts = await ctx.graph.collect(
                f"{_user_root(upn)}/messages/{message_id}/attachments",
                params={"$select": "id,name,contentType,size,isInline"},
            )
            msg["_attachments"] = [slim(a) for a in atts]
        return msg if isinstance(msg, dict) else {"raw": msg}

    @mcp.tool
    async def get_message_raw(
        message_id: Annotated[str, Field(description="Message id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Fetch the raw RFC 5322 source of a message via ``/$value``.

        Returns the raw MIME content as a UTF-8 string under the ``mime`` field.
        Binary parts inside MIME are still base64-encoded by their MIME headers,
        so the string is safe to round-trip.
        """
        ctx = get_context()
        raw = await ctx.graph.request(
            "GET",
            f"{_user_root(upn)}/messages/{message_id}/$value",
            expect_json=False,
        )
        if isinstance(raw, bytes):
            return {"mime": raw.decode("utf-8", errors="replace"), "byte_length": len(raw)}
        return {"mime": str(raw)}

    # -------------------------------------------------------------- mutation
    @mcp.tool
    async def update_message(
        message_id: Annotated[str, Field(description="Message id.")],
        is_read: Annotated[bool | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Partially update a message (isRead, categories, importance)."""
        ctx = get_context()
        body: dict[str, Any] = {}
        if is_read is not None:
            body["isRead"] = is_read
        if categories is not None:
            body["categories"] = categories
        if importance is not None:
            body["importance"] = importance
        if not body:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(f"{_user_root(upn)}/messages/{message_id}", json=body)

    @mcp.tool
    async def mark_read(
        message_id: Annotated[str, Field(description="Message id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Convenience: mark a single message as read."""
        return await update_message(message_id=message_id, is_read=True, upn=upn)

    @mcp.tool
    async def mark_unread(
        message_id: Annotated[str, Field(description="Message id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Convenience: mark a single message as unread."""
        return await update_message(message_id=message_id, is_read=False, upn=upn)

    @mcp.tool
    async def delete_message(
        message_id: Annotated[str, Field(description="Message id.")],
        permanent: Annotated[
            bool,
            Field(default=False, description="If true, call permanentDelete (no recovery). Default soft-deletes."),
        ] = False,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a message (soft to Deleted Items by default, hard via permanentDelete)."""
        ctx = get_context()
        if permanent:
            await ctx.graph.post(f"{_user_root(upn)}/messages/{message_id}/permanentDelete")
            return {"status": "permanently_deleted", "message_id": message_id}
        await ctx.graph.delete(f"{_user_root(upn)}/messages/{message_id}")
        return {"status": "deleted", "message_id": message_id}

    @mcp.tool
    async def move_message(
        message_id: Annotated[str, Field(description="Message id.")],
        destination_id: Annotated[str, Field(description="Folder id or well-known name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Move a message to another folder. Returns the new message resource."""
        ctx = get_context()
        return await ctx.graph.post(
            f"{_user_root(upn)}/messages/{message_id}/move",
            json={"destinationId": destination_id},
        )

    @mcp.tool
    async def copy_message(
        message_id: Annotated[str, Field(description="Message id.")],
        destination_id: Annotated[str, Field(description="Folder id or well-known name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Copy a message to another folder. Returns the new (copied) message resource."""
        ctx = get_context()
        return await ctx.graph.post(
            f"{_user_root(upn)}/messages/{message_id}/copy",
            json={"destinationId": destination_id},
        )

    # ------------------------------------------------------- send / reply
    @mcp.tool
    async def send_mail(
        subject: Annotated[str, Field(description="Subject line.")],
        body: Annotated[ItemBody, Field(description="Body content + contentType (text/html).")],
        to: Annotated[list[Recipient], Field(description="To recipients.")],
        cc: Annotated[list[Recipient] | None, Field(default=None)] = None,
        bcc: Annotated[list[Recipient] | None, Field(default=None)] = None,
        reply_to: Annotated[list[Recipient] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        attachments: Annotated[list[FileAttachmentInput] | None, Field(default=None)] = None,
        headers: Annotated[list[InternetMessageHeader] | None, Field(default=None)] = None,
        save_to_sent_items: Annotated[bool, Field(default=True)] = True,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Send a new mail. Returns ``{"status": "sent"}`` on success (Graph returns 202)."""
        ctx = get_context()
        message: dict[str, Any] = {
            "subject": subject,
            "body": body.model_dump(by_alias=True, exclude_none=True),
            "toRecipients": [r.model_dump(by_alias=True, exclude_none=True) for r in to],
        }
        if cc:
            message["ccRecipients"] = [r.model_dump(by_alias=True, exclude_none=True) for r in cc]
        if bcc:
            message["bccRecipients"] = [r.model_dump(by_alias=True, exclude_none=True) for r in bcc]
        if reply_to:
            message["replyTo"] = [r.model_dump(by_alias=True, exclude_none=True) for r in reply_to]
        if importance is not None:
            message["importance"] = importance
        if attachments:
            message["attachments"] = [
                {
                    "@odata.type": "#microsoft.graph.fileAttachment",
                    "name": a.name,
                    "contentBytes": a.content_bytes,
                    **({"contentType": a.content_type} if a.content_type else {}),
                }
                for a in attachments
            ]
        if headers:
            message["internetMessageHeaders"] = [h.model_dump(by_alias=True) for h in headers]

        await ctx.graph.post(
            f"{_user_root(upn)}/sendMail",
            json={"message": message, "saveToSentItems": save_to_sent_items},
        )
        return {"status": "sent"}

    @mcp.tool
    async def create_draft(
        subject: Annotated[str, Field(description="Subject line.")],
        body: Annotated[ItemBody, Field()],
        to: Annotated[list[Recipient] | None, Field(default=None)] = None,
        cc: Annotated[list[Recipient] | None, Field(default=None)] = None,
        bcc: Annotated[list[Recipient] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a draft message in the Drafts folder. Returns the created message."""
        ctx = get_context()
        draft: dict[str, Any] = {
            "subject": subject,
            "body": body.model_dump(by_alias=True, exclude_none=True),
        }
        if to:
            draft["toRecipients"] = [r.model_dump(by_alias=True, exclude_none=True) for r in to]
        if cc:
            draft["ccRecipients"] = [r.model_dump(by_alias=True, exclude_none=True) for r in cc]
        if bcc:
            draft["bccRecipients"] = [r.model_dump(by_alias=True, exclude_none=True) for r in bcc]
        if importance is not None:
            draft["importance"] = importance
        return await ctx.graph.post(f"{_user_root(upn)}/messages", json=draft)

    @mcp.tool
    async def send_draft(
        message_id: Annotated[str, Field(description="Draft message id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Send an existing draft."""
        ctx = get_context()
        await ctx.graph.post(f"{_user_root(upn)}/messages/{message_id}/send")
        return {"status": "sent", "message_id": message_id}

    @mcp.tool
    async def reply_mail(
        message_id: Annotated[str, Field(description="Message id being replied to.")],
        comment: Annotated[str, Field(default="", description="Reply text prepended above the original.")] = "",
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Reply to the sender of a message (no attachments, no recipient override)."""
        ctx = get_context()
        await ctx.graph.post(f"{_user_root(upn)}/messages/{message_id}/reply", json={"comment": comment})
        return {"status": "sent", "message_id": message_id}

    @mcp.tool
    async def reply_all_mail(
        message_id: Annotated[str, Field(description="Message id being replied to.")],
        comment: Annotated[str, Field(default="")] = "",
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Reply-all to a message."""
        ctx = get_context()
        await ctx.graph.post(f"{_user_root(upn)}/messages/{message_id}/replyAll", json={"comment": comment})
        return {"status": "sent", "message_id": message_id}

    @mcp.tool
    async def forward_mail(
        message_id: Annotated[str, Field(description="Message id to forward.")],
        to: Annotated[list[Recipient], Field(description="Recipients of the forward.")],
        comment: Annotated[str, Field(default="")] = "",
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Forward a message to new recipients."""
        ctx = get_context()
        await ctx.graph.post(
            f"{_user_root(upn)}/messages/{message_id}/forward",
            json={
                "comment": comment,
                "toRecipients": [r.model_dump(by_alias=True, exclude_none=True) for r in to],
            },
        )
        return {"status": "sent", "message_id": message_id}

    # ------------------------------------------------------- attachments
    @mcp.tool
    async def list_attachments(
        message_id: Annotated[str, Field(description="Message id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List attachments for a message (metadata only — no content bytes)."""
        ctx = get_context()
        atts = await ctx.graph.collect(
            f"{_user_root(upn)}/messages/{message_id}/attachments",
            params={"$select": "id,name,contentType,size,isInline"},
        )
        return {"attachments": [slim(a) for a in atts]}

    @mcp.tool
    async def get_attachment(
        message_id: Annotated[str, Field(description="Message id.")],
        attachment_id: Annotated[str, Field(description="Attachment id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Get attachment metadata plus, for fileAttachment, the base64 ``contentBytes``."""
        ctx = get_context()
        return await ctx.graph.get(f"{_user_root(upn)}/messages/{message_id}/attachments/{attachment_id}")

    # -------------------------------------------------------------- bulk
    @mcp.tool
    async def bulk_move_messages(
        message_ids: Annotated[list[str], Field(description="List of message ids to move.")],
        destination_id: Annotated[str, Field(description="Target folder id or well-known name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Move many messages to a single folder using the Graph $batch endpoint.

        Returns per-message statuses. The batch is split into chunks of 20.
        """
        ctx = get_context()
        user = ctx.resolve_upn(upn)
        requests = [
            {
                "id": str(i),
                "method": "POST",
                "url": f"/users/{user}/messages/{mid}/move",
                "headers": {"Content-Type": "application/json"},
                "body": {"destinationId": destination_id},
            }
            for i, mid in enumerate(message_ids)
        ]
        responses = await ctx.graph.batch(requests)
        results = _summarise_batch(responses, message_ids)
        return {"results": results, "count": len(results), "destination_id": destination_id}

    @mcp.tool
    async def bulk_delete_messages(
        message_ids: Annotated[list[str], Field(description="List of message ids to delete.")],
        permanent: Annotated[bool, Field(default=False)] = False,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Delete many messages via $batch. ``permanent=True`` uses the permanentDelete action."""
        ctx = get_context()
        user = ctx.resolve_upn(upn)
        if permanent:
            requests = [
                {
                    "id": str(i),
                    "method": "POST",
                    "url": f"/users/{user}/messages/{mid}/permanentDelete",
                }
                for i, mid in enumerate(message_ids)
            ]
        else:
            requests = [
                {
                    "id": str(i),
                    "method": "DELETE",
                    "url": f"/users/{user}/messages/{mid}",
                }
                for i, mid in enumerate(message_ids)
            ]
        responses = await ctx.graph.batch(requests)
        results = _summarise_batch(responses, message_ids)
        return {"results": results, "count": len(results), "permanent": permanent}

    @mcp.tool
    async def bulk_update_messages(
        message_ids: Annotated[list[str], Field(description="List of message ids to update.")],
        is_read: Annotated[bool | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        importance: Annotated[Importance | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Apply the same partial update to many messages via $batch."""
        ctx = get_context()
        user = ctx.resolve_upn(upn)
        patch: dict[str, Any] = {}
        if is_read is not None:
            patch["isRead"] = is_read
        if categories is not None:
            patch["categories"] = categories
        if importance is not None:
            patch["importance"] = importance
        if not patch:
            return {"status": "noop", "reason": "no fields supplied"}
        requests = [
            {
                "id": str(i),
                "method": "PATCH",
                "url": f"/users/{user}/messages/{mid}",
                "headers": {"Content-Type": "application/json"},
                "body": patch,
            }
            for i, mid in enumerate(message_ids)
        ]
        responses = await ctx.graph.batch(requests)
        return {
            "results": _summarise_batch(responses, message_ids),
            "patch": patch,
            "count": len(message_ids),
        }

    # ------------------------------------------------------------ search helper
    @mcp.tool
    async def find_messages_from(
        sender_address: Annotated[str, Field(description="Exact sender email address to filter by.")],
        folder_id: Annotated[str | None, Field(default=None)] = None,
        top: Annotated[int, Field(default=50, ge=1, le=999)] = 50,
        max_pages: Annotated[int, Field(default=1, ge=1, le=20)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Find messages sent by a specific address. Drops ``$orderby`` because of the filter+orderby restriction."""
        ctx = get_context()
        filter_expr = f"from/emailAddress/address eq {quote(sender_address)}"
        params, warnings = build_message_query(
            filter_=filter_expr,
            search=None,
            select=",".join(_DEFAULT_MESSAGE_FIELDS),
            orderby=None,
            top=top,
            skip=None,
        )
        path = f"{_user_root(upn)}{_folder_segment(folder_id)}/messages"
        items = await ctx.graph.collect(path, params=params, max_pages=max_pages, max_items=top * max_pages)
        return {"messages": [slim(m) for m in items], "warnings": warnings, "count": len(items)}


def _summarise_batch(responses: list[dict[str, Any]], ids: list[str]) -> list[dict[str, Any]]:
    """Map each batch response back onto its input id."""
    by_id = {r.get("id"): r for r in responses}
    out: list[dict[str, Any]] = []
    for i, mid in enumerate(ids):
        resp = by_id.get(str(i)) or {}
        status = resp.get("status")
        entry: dict[str, Any] = {
            "message_id": mid,
            "status": status,
            "ok": isinstance(status, int) and 200 <= status < 300,
        }
        body = resp.get("body")
        if isinstance(body, dict) and "error" in body:
            entry["error"] = body["error"]
        out.append(entry)
    return out
