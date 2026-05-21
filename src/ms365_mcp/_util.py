"""Small internal helpers shared across tool modules."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

# Properties that appear in $orderby clauses. We only need the leading
# field name to compare against $filter — sub-selectors like
# "from/emailAddress/address" are extracted via _orderby_root.
_ORDERBY_TOKEN = re.compile(r"^\s*([A-Za-z][A-Za-z0-9/_]*)")


def quote(s: str) -> str:
    """Single-quote an OData literal (escape inner quotes)."""
    return "'" + s.replace("'", "''") + "'"


def normalize_search(value: str) -> str:
    """Wrap a KQL search term in the double-quotes Graph requires.

    Graph's ``$search`` syntax requires the value to be wrapped in double
    quotes (``$search="foo"``). Callers who paste a pre-quoted KQL string
    such as ``'"foo"'`` would otherwise get double-wrapping (``""foo""``)
    and a 400 from Graph with the cryptic error:

        "An identifier was expected at position 0."

    (Graph's KQL parser sees the leading ``""`` and bails before it ever
    gets to the actual term.) This helper strips one layer of matched
    outer double-quotes before re-wrapping, so both ``foo`` and ``"foo"``
    produce the same valid ``"foo"`` payload.

    Inner double-quotes (used for KQL phrase grouping like
    ``subject:"meeting notes"``) are left alone — only the outermost
    matched pair is stripped.
    """
    s = value.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        s = s[1:-1]
    return f'"{s}"'


def build_message_query(
    *,
    filter_: str | None,
    search: str | None,
    select: str | None,
    orderby: str | None,
    top: int | None,
    skip: int | None,
    count: bool = False,
) -> tuple[dict[str, str | int | bool | None], list[str]]:
    """Build a Graph query-param dict for /messages-like endpoints.

    Implements the documented restriction: when both ``$filter`` and ``$orderby``
    are specified on /messages, the orderby property must appear in the filter
    (otherwise Graph returns ``400 InefficientFilter``). If we detect a
    violation, we drop ``$orderby`` and append a warning to the returned list.

    ``$search`` is incompatible with ``$orderby`` and many filters — Graph
    silently ignores orderby in that case, so we drop it when search is set.

    Returns:
        ``(query_dict, warnings)``.
    """
    warnings: list[str] = []
    params: dict[str, str | int | bool | None] = {}

    if search is not None:
        params["$search"] = normalize_search(search)
        if orderby is not None:
            warnings.append(
                "Dropped $orderby because $search is set; Graph ignores orderby when $search is in use.",
            )
            orderby = None

    if filter_ is not None and orderby is not None:
        root = _orderby_root(orderby)
        if root and not _filter_mentions(filter_, root):
            msg = (
                f"Dropped $orderby ({orderby!r}) because $filter does not mention '{root}'."
                + " Graph requires the orderby property to appear in the filter when both are used"
                + " (otherwise returns 400 InefficientFilter)."
            )
            warnings.append(msg)
            orderby = None

    if filter_ is not None:
        params["$filter"] = filter_
    if orderby is not None:
        params["$orderby"] = orderby
    if select is not None:
        params["$select"] = select
    if top is not None:
        params["$top"] = top
    if skip is not None:
        params["$skip"] = skip
    if count:
        params["$count"] = "true"

    return params, warnings


def _orderby_root(orderby: str) -> str | None:
    """Extract the first property name from a $orderby clause."""
    match = _ORDERBY_TOKEN.match(orderby)
    return match.group(1) if match else None


def _filter_mentions(filter_: str, prop: str) -> bool:
    """Return True if ``filter_`` references ``prop`` (literal substring check).

    Good enough for the kinds of filters Astra & friends write by hand. Graph's
    own parser does the same prefix-match for `from/...` clauses.
    """
    return prop in filter_


def take_select(default_fields: Iterable[str], include_body: bool) -> str:
    """Build a $select string from default fields plus optional body."""
    fields = list(default_fields)
    if include_body and "body" not in fields:
        fields.append("body")
    return ",".join(fields)


def slim(item: dict[str, Any], drop: tuple[str, ...] = ("@odata.etag",)) -> dict[str, Any]:
    """Return a shallow copy of an item with noisy fields removed."""
    return {k: v for k, v in item.items() if k not in drop}
