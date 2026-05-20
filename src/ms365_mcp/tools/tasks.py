"""Microsoft To Do tasks: lists, tasks, checklist items."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import Field

from .._context import get_context
from .._util import slim
from ..models import (
    DateTimeTimeZone,
    ItemBody,
    PatternedRecurrence,
    TaskImportance,
    TaskStatus,
)

if TYPE_CHECKING:
    from fastmcp import FastMCP


def _todo_root(upn: str | None) -> str:
    return f"/users/{get_context().resolve_upn(upn)}/todo"


def register(mcp: FastMCP) -> None:
    """Register Microsoft To Do tools."""

    # --------------------------------------------------------------- lists
    @mcp.tool
    async def list_task_lists(
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List the user's To Do task lists."""
        ctx = get_context()
        lists = await ctx.graph.collect(f"{_todo_root(upn)}/lists")
        return {"lists": [slim(item) for item in lists], "count": len(lists)}

    @mcp.tool
    async def create_task_list(
        display_name: Annotated[str, Field(description="Display name for the list.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a new task list."""
        ctx = get_context()
        return await ctx.graph.post(f"{_todo_root(upn)}/lists", json={"displayName": display_name})

    @mcp.tool
    async def update_task_list(
        list_id: Annotated[str, Field(description="Task list id.")],
        display_name: Annotated[str, Field(description="New display name.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Rename a task list."""
        ctx = get_context()
        return await ctx.graph.patch(
            f"{_todo_root(upn)}/lists/{list_id}",
            json={"displayName": display_name},
        )

    @mcp.tool
    async def delete_task_list(
        list_id: Annotated[str, Field(description="Task list id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a task list."""
        ctx = get_context()
        await ctx.graph.delete(f"{_todo_root(upn)}/lists/{list_id}")
        return {"status": "deleted", "list_id": list_id}

    # ---------------------------------------------------------------- tasks
    @mcp.tool
    async def list_tasks(
        list_id: Annotated[str, Field(description="Task list id.")],
        filter_: Annotated[
            str | None,
            Field(default=None, alias="filter", description="OData $filter."),
        ] = None,
        order_by: Annotated[
            str | None,
            Field(default="createdDateTime desc"),
        ] = "createdDateTime desc",
        top: Annotated[int, Field(default=50, ge=1, le=999)] = 50,
        max_pages: Annotated[int, Field(default=1, ge=1, le=20)] = 1,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List tasks in a To Do list."""
        ctx = get_context()
        params: dict[str, str | int | bool | None] = {"$top": top}
        if filter_:
            params["$filter"] = filter_
        if order_by:
            params["$orderby"] = order_by
        tasks = await ctx.graph.collect(
            f"{_todo_root(upn)}/lists/{list_id}/tasks",
            params=params,
            max_pages=max_pages,
            max_items=top * max_pages,
        )
        return {"tasks": [slim(t) for t in tasks], "count": len(tasks)}

    @mcp.tool
    async def get_task(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Get a single task by id."""
        ctx = get_context()
        return await ctx.graph.get(f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}")

    @mcp.tool
    async def create_task(
        list_id: Annotated[str, Field(description="Task list id.")],
        title: Annotated[str, Field(description="Title of the task.")],
        body: Annotated[ItemBody | None, Field(default=None)] = None,
        importance: Annotated[TaskImportance | None, Field(default=None)] = None,
        status: Annotated[TaskStatus | None, Field(default=None)] = None,
        due_datetime: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, alias="dueDateTime"),
        ] = None,
        start_datetime: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, alias="startDateTime"),
        ] = None,
        reminder_datetime: Annotated[
            DateTimeTimeZone | None,
            Field(default=None, alias="reminderDateTime"),
        ] = None,
        is_reminder_on: Annotated[bool | None, Field(default=None)] = None,
        recurrence: Annotated[PatternedRecurrence | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Create a To Do task."""
        ctx = get_context()
        task: dict[str, Any] = {"title": title}
        if body is not None:
            task["body"] = body.model_dump(by_alias=True, exclude_none=True)
        if importance is not None:
            task["importance"] = importance
        if status is not None:
            task["status"] = status
        if due_datetime is not None:
            task["dueDateTime"] = due_datetime.model_dump(by_alias=True)
        if start_datetime is not None:
            task["startDateTime"] = start_datetime.model_dump(by_alias=True)
        if reminder_datetime is not None:
            task["reminderDateTime"] = reminder_datetime.model_dump(by_alias=True)
        if is_reminder_on is not None:
            task["isReminderOn"] = is_reminder_on
        if recurrence is not None:
            task["recurrence"] = recurrence.model_dump(by_alias=True, exclude_none=True)
        if categories is not None:
            task["categories"] = categories
        return await ctx.graph.post(f"{_todo_root(upn)}/lists/{list_id}/tasks", json=task)

    @mcp.tool
    async def update_task(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        title: Annotated[str | None, Field(default=None)] = None,
        body: Annotated[ItemBody | None, Field(default=None)] = None,
        importance: Annotated[TaskImportance | None, Field(default=None)] = None,
        status: Annotated[TaskStatus | None, Field(default=None)] = None,
        due_datetime: Annotated[DateTimeTimeZone | None, Field(default=None)] = None,
        reminder_datetime: Annotated[DateTimeTimeZone | None, Field(default=None)] = None,
        is_reminder_on: Annotated[bool | None, Field(default=None)] = None,
        categories: Annotated[list[str] | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Partially update a task."""
        ctx = get_context()
        patch: dict[str, Any] = {}
        if title is not None:
            patch["title"] = title
        if body is not None:
            patch["body"] = body.model_dump(by_alias=True, exclude_none=True)
        if importance is not None:
            patch["importance"] = importance
        if status is not None:
            patch["status"] = status
        if due_datetime is not None:
            patch["dueDateTime"] = due_datetime.model_dump(by_alias=True)
        if reminder_datetime is not None:
            patch["reminderDateTime"] = reminder_datetime.model_dump(by_alias=True)
        if is_reminder_on is not None:
            patch["isReminderOn"] = is_reminder_on
        if categories is not None:
            patch["categories"] = categories
        if not patch:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}", json=patch)

    @mcp.tool
    async def delete_task(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a task."""
        ctx = get_context()
        await ctx.graph.delete(f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}")
        return {"status": "deleted", "task_id": task_id}

    @mcp.tool
    async def complete_task(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Mark a task as completed (status=completed)."""
        ctx = get_context()
        # Graph sets completedDateTime automatically when status is set to completed.
        patch = {
            "status": "completed",
            "completedDateTime": {
                "dateTime": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
                "timeZone": "UTC",
            },
        }
        return await ctx.graph.patch(f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}", json=patch)

    # ----------------------------------------------------- checklist items
    @mcp.tool
    async def list_task_checklist_items(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """List checklist items on a task."""
        ctx = get_context()
        items = await ctx.graph.collect(f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}/checklistItems")
        return {"items": [slim(i) for i in items], "count": len(items)}

    @mcp.tool
    async def add_task_checklist_item(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        display_name: Annotated[str, Field(description="Checklist item text.")],
        is_checked: Annotated[bool, Field(default=False)] = False,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Add a checklist item to a task."""
        ctx = get_context()
        return await ctx.graph.post(
            f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}/checklistItems",
            json={"displayName": display_name, "isChecked": is_checked},
        )

    @mcp.tool
    async def update_task_checklist_item(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        checklist_item_id: Annotated[str, Field(description="Checklist item id.")],
        display_name: Annotated[str | None, Field(default=None)] = None,
        is_checked: Annotated[bool | None, Field(default=None)] = None,
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, Any]:
        """Update a checklist item (rename or check/uncheck)."""
        ctx = get_context()
        patch: dict[str, Any] = {}
        if display_name is not None:
            patch["displayName"] = display_name
        if is_checked is not None:
            patch["isChecked"] = is_checked
        if not patch:
            return {"status": "noop", "reason": "no fields supplied"}
        return await ctx.graph.patch(
            f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}/checklistItems/{checklist_item_id}",
            json=patch,
        )

    @mcp.tool
    async def delete_task_checklist_item(
        list_id: Annotated[str, Field(description="Task list id.")],
        task_id: Annotated[str, Field(description="Task id.")],
        checklist_item_id: Annotated[str, Field(description="Checklist item id.")],
        upn: Annotated[str | None, Field(default=None)] = None,
    ) -> dict[str, str]:
        """Delete a checklist item."""
        ctx = get_context()
        await ctx.graph.delete(
            f"{_todo_root(upn)}/lists/{list_id}/tasks/{task_id}/checklistItems/{checklist_item_id}",
        )
        return {"status": "deleted", "checklist_item_id": checklist_item_id}
