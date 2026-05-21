"""Outlook server-side inbox rules (``/mailFolders/inbox/messageRules``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from .._context import get_context
from .._util import slim
from ..models import (
    Importance,
    MessageActionFlag,
    Recipient,
    Sensitivity,
    StrictModel,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP


class SizeRange(StrictModel):
    """Size range in kilobytes."""

    minimum_size: Annotated[int, Field(alias="minimumSize", ge=0)]
    maximum_size: Annotated[int, Field(alias="maximumSize", ge=0)]


class MessageRulePredicates(StrictModel):
    """Conditions or exceptions for a message rule. All fields optional."""

    body_contains: Annotated[list[str] | None, Field(alias="bodyContains", default=None)] = None
    body_or_subject_contains: Annotated[
        list[str] | None,
        Field(alias="bodyOrSubjectContains", default=None),
    ] = None
    categories: Annotated[list[str] | None, Field(default=None)] = None
    from_addresses: Annotated[list[Recipient] | None, Field(alias="fromAddresses", default=None)] = None
    has_attachments: Annotated[bool | None, Field(alias="hasAttachments", default=None)] = None
    header_contains: Annotated[list[str] | None, Field(alias="headerContains", default=None)] = None
    importance: Annotated[Importance | None, Field(default=None)] = None
    is_approval_request: Annotated[bool | None, Field(alias="isApprovalRequest", default=None)] = None
    is_automatic_forward: Annotated[bool | None, Field(alias="isAutomaticForward", default=None)] = None
    is_automatic_reply: Annotated[bool | None, Field(alias="isAutomaticReply", default=None)] = None
    is_encrypted: Annotated[bool | None, Field(alias="isEncrypted", default=None)] = None
    is_meeting_request: Annotated[bool | None, Field(alias="isMeetingRequest", default=None)] = None
    is_meeting_response: Annotated[bool | None, Field(alias="isMeetingResponse", default=None)] = None
    is_non_delivery_report: Annotated[bool | None, Field(alias="isNonDeliveryReport", default=None)] = None
    is_permission_controlled: Annotated[bool | None, Field(alias="isPermissionControlled", default=None)] = None
    is_read_receipt: Annotated[bool | None, Field(alias="isReadReceipt", default=None)] = None
    is_signed: Annotated[bool | None, Field(alias="isSigned", default=None)] = None
    is_voicemail: Annotated[bool | None, Field(alias="isVoicemail", default=None)] = None
    message_action_flag: Annotated[MessageActionFlag | None, Field(alias="messageActionFlag", default=None)] = None
    not_sent_to_me: Annotated[bool | None, Field(alias="notSentToMe", default=None)] = None
    recipient_contains: Annotated[list[str] | None, Field(alias="recipientContains", default=None)] = None
    sender_contains: Annotated[list[str] | None, Field(alias="senderContains", default=None)] = None
    sensitivity: Annotated[Sensitivity | None, Field(default=None)] = None
    sent_cc_me: Annotated[bool | None, Field(alias="sentCcMe", default=None)] = None
    sent_only_to_me: Annotated[bool | None, Field(alias="sentOnlyToMe", default=None)] = None
    sent_to_addresses: Annotated[list[Recipient] | None, Field(alias="sentToAddresses", default=None)] = None
    sent_to_me: Annotated[bool | None, Field(alias="sentToMe", default=None)] = None
    sent_to_or_cc_me: Annotated[bool | None, Field(alias="sentToOrCcMe", default=None)] = None
    subject_contains: Annotated[list[str] | None, Field(alias="subjectContains", default=None)] = None
    within_size_range: Annotated[SizeRange | None, Field(alias="withinSizeRange", default=None)] = None


class MessageRuleActions(StrictModel):
    """Actions a message rule can perform."""

    assign_categories: Annotated[list[str] | None, Field(alias="assignCategories", default=None)] = None
    copy_to_folder: Annotated[str | None, Field(alias="copyToFolder", default=None)] = None
    delete: Annotated[bool | None, Field(default=None)] = None
    forward_as_attachment_to: Annotated[
        list[Recipient] | None,
        Field(alias="forwardAsAttachmentTo", default=None),
    ] = None
    forward_to: Annotated[list[Recipient] | None, Field(alias="forwardTo", default=None)] = None
    mark_as_read: Annotated[bool | None, Field(alias="markAsRead", default=None)] = None
    mark_importance: Annotated[Importance | None, Field(alias="markImportance", default=None)] = None
    move_to_folder: Annotated[str | None, Field(alias="moveToFolder", default=None)] = None
    permanent_delete: Annotated[bool | None, Field(alias="permanentDelete", default=None)] = None
    redirect_to: Annotated[list[Recipient] | None, Field(alias="redirectTo", default=None)] = None
    stop_processing_rules: Annotated[bool | None, Field(alias="stopProcessingRules", default=None)] = None


def _rules_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}/mailFolders/inbox/messageRules"


def register(mcp: FastMCP) -> None:
    """Register inbox-rule tools."""

    @mcp.tool
    async def list_inbox_rules(
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List all inbox rules in their server-side display order.

        Aliases for discovery: list mail rules, list email rules, list mail
        filters, list email filters, list Outlook automation rules, list
        server-side message rules, audit inbox rules. Graph verb: ``GET
        /users/{id}/mailFolders/inbox/messageRules``.
        """
        ctx = get_context()
        rules = await ctx.graph.collect(_rules_root(upn))
        rules.sort(key=lambda r: r.get("sequence", 0) if isinstance(r.get("sequence"), int) else 0)
        return {"rules": [slim(r) for r in rules], "count": len(rules)}

    @mcp.tool
    async def get_inbox_rule(
        rule_id: Annotated[str, Field(description="Rule id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Fetch a single inbox rule by id."""
        ctx = get_context()
        return await ctx.graph.get(f"{_rules_root(upn)}/{rule_id}")

    @mcp.tool
    async def create_inbox_rule(
        display_name: Annotated[str, Field(description="Rule display name.")],
        sequence: Annotated[
            int,
            Field(
                ge=1,
                description=(
                    "Requested position in the rule list (1 = highest priority). NOTE: Graph treats "
                    "this as advisory — it caps the assigned value at max(existing_sequences) + 1 "
                    "and may renumber to the next available slot if the requested sequence collides "
                    "with an existing rule. Position is best-effort; for exact ordering across "
                    "multiple rules, call reorder_inbox_rules after create. Inspect the returned "
                    "object's 'sequence' field to see what Graph actually assigned."
                ),
            ),
        ],
        conditions: Annotated[
            MessageRulePredicates | None,
            Field(default=None, description="Conditions that must match. All-null = no condition."),
        ] = None,
        actions: Annotated[
            MessageRuleActions | None,
            Field(default=None, description="Actions to perform when conditions match."),
        ] = None,
        exceptions: Annotated[
            MessageRulePredicates | None,
            Field(default=None, description="Conditions that, if matched, skip the rule."),
        ] = None,
        is_enabled: Annotated[bool, Field(default=True)] = True,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a new inbox rule (server-side Outlook mail rule / email filter / automation).

        Aliases for discovery: write inbox rule, add mail rule, create email
        rule, create email filter, add Outlook automation rule, set up
        server-side message rule. Graph verb: ``POST
        /users/{id}/mailFolders/inbox/messageRules``.
        """
        ctx = get_context()
        body: dict[str, Any] = {"displayName": display_name, "sequence": sequence, "isEnabled": is_enabled}
        if conditions is not None:
            body["conditions"] = conditions.model_dump(by_alias=True, exclude_none=True)
        if actions is not None:
            body["actions"] = actions.model_dump(by_alias=True, exclude_none=True)
        if exceptions is not None:
            body["exceptions"] = exceptions.model_dump(by_alias=True, exclude_none=True)
        return await ctx.graph.post(_rules_root(upn), json=body)

    @mcp.tool
    async def update_inbox_rule(
        rule_id: Annotated[str, Field(description="Rule id to update.")],
        display_name: Annotated[str | None, Field(default=None)] = None,
        sequence: Annotated[int | None, Field(default=None, ge=1)] = None,
        is_enabled: Annotated[bool | None, Field(default=None)] = None,
        conditions: Annotated[MessageRulePredicates | None, Field(default=None)] = None,
        actions: Annotated[MessageRuleActions | None, Field(default=None)] = None,
        exceptions: Annotated[MessageRulePredicates | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Partially update an inbox rule (edit mail rule / email filter / automation rule).

        Aliases for discovery: edit inbox rule, modify mail rule, change
        email rule, change email filter, edit Outlook automation. Graph
        verb: ``PATCH /users/{id}/mailFolders/inbox/messageRules/{rule-id}``.
        NOTE: like create, ``sequence`` is advisory — Graph may renumber to
        the next available slot.
        """
        ctx = get_context()
        patch: dict[str, Any] = {}
        if display_name is not None:
            patch["displayName"] = display_name
        if sequence is not None:
            patch["sequence"] = sequence
        if is_enabled is not None:
            patch["isEnabled"] = is_enabled
        if conditions is not None:
            patch["conditions"] = conditions.model_dump(by_alias=True, exclude_none=True)
        if actions is not None:
            patch["actions"] = actions.model_dump(by_alias=True, exclude_none=True)
        if exceptions is not None:
            patch["exceptions"] = exceptions.model_dump(by_alias=True, exclude_none=True)
        if not patch:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(f"{_rules_root(upn)}/{rule_id}", json=patch)

    @mcp.tool
    async def delete_inbox_rule(
        rule_id: Annotated[str, Field(description="Rule id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete an inbox rule (remove mail rule / email filter / automation rule).

        Aliases for discovery: remove inbox rule, delete mail rule, remove
        email filter, delete Outlook automation rule. Graph verb: ``DELETE
        /users/{id}/mailFolders/inbox/messageRules/{rule-id}``.
        """
        ctx = get_context()
        await ctx.graph.delete(f"{_rules_root(upn)}/{rule_id}")
        return {"status": "deleted", "rule_id": rule_id}

    @mcp.tool
    async def reorder_inbox_rules(
        rule_ids_in_order: Annotated[
            list[str],
            Field(description="Rule ids in the desired evaluation order (index 0 = highest priority)."),
        ],
        start_sequence: Annotated[int, Field(default=1, ge=1)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Reorder inbox rules by PATCHing each rule's ``sequence`` to its new position.

        Implemented via the Graph ``$batch`` endpoint for efficiency.
        """
        ctx = get_context()
        user = ctx.resolve_upn(upn)
        requests = [
            {
                "id": str(i),
                "method": "PATCH",
                "url": f"/users/{user}/mailFolders/inbox/messageRules/{rid}",
                "headers": {"Content-Type": "application/json"},
                "body": {"sequence": start_sequence + i},
            }
            for i, rid in enumerate(rule_ids_in_order)
        ]
        responses = await ctx.graph.batch(requests)
        results: list[dict[str, Any]] = []
        by_id = {r.get("id"): r for r in responses}
        for i, rid in enumerate(rule_ids_in_order):
            resp = by_id.get(str(i)) or {}
            status = resp.get("status")
            results.append(
                {
                    "rule_id": rid,
                    "new_sequence": start_sequence + i,
                    "status": status,
                    "ok": isinstance(status, int) and 200 <= status < 300,
                },
            )
        return {"results": results, "count": len(results)}
