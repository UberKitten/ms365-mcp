"""Tests for the OData query-building helpers."""

from __future__ import annotations

from ms365_mcp._util import build_message_query, quote


def test_filter_orderby_compatible_both_kept() -> None:
    params, warnings = build_message_query(
        filter_="from/emailAddress/address eq 'a@b.com'",
        search=None,
        select=None,
        orderby="receivedDateTime desc",
        top=10,
        skip=None,
    )
    # The orderby property (receivedDateTime) is NOT in the filter (from/...),
    # so we expect orderby to be dropped with a warning.
    assert "$orderby" not in params
    assert any("Dropped $orderby" in w for w in warnings)


def test_filter_orderby_aligned_kept() -> None:
    params, warnings = build_message_query(
        filter_="from/emailAddress/address eq 'a@b.com'",
        search=None,
        select=None,
        orderby="from/emailAddress/address",
        top=10,
        skip=None,
    )
    assert params["$orderby"] == "from/emailAddress/address"
    assert warnings == []


def test_search_drops_orderby() -> None:
    params, warnings = build_message_query(
        filter_=None,
        search="hello",
        select=None,
        orderby="receivedDateTime desc",
        top=10,
        skip=None,
    )
    assert "$orderby" not in params
    assert params["$search"] == '"hello"'
    assert any("$search" in w for w in warnings)


def test_no_filter_keeps_orderby() -> None:
    params, warnings = build_message_query(
        filter_=None,
        search=None,
        select=None,
        orderby="receivedDateTime desc",
        top=25,
        skip=None,
    )
    assert params["$orderby"] == "receivedDateTime desc"
    assert params["$top"] == 25
    assert warnings == []


def test_quote_escapes_single_quotes() -> None:
    assert quote("d'angelo@example.com") == "'d''angelo@example.com'"
    assert quote("plain@example.com") == "'plain@example.com'"
