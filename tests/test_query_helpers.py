"""Tests for the OData query-building helpers."""

from __future__ import annotations

from ms365_mcp._util import build_message_query, normalize_search, quote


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


def test_normalize_search_wraps_bare() -> None:
    assert normalize_search("foo") == '"foo"'
    assert normalize_search("from:noreply") == '"from:noreply"'


def test_normalize_search_strips_prequoted() -> None:
    # Caller pre-wrapped — must not double-wrap into ""foo"" (Graph 400).
    assert normalize_search('"foo"') == '"foo"'
    assert normalize_search('"from:noreply"') == '"from:noreply"'


def test_normalize_search_strips_surrounding_whitespace_then_quotes() -> None:
    assert normalize_search('  "foo"  ') == '"foo"'


def test_normalize_search_preserves_inner_quotes() -> None:
    # KQL phrase grouping with inner quotes must survive the strip.
    assert normalize_search('subject:"meeting notes"') == '"subject:"meeting notes""'


def test_normalize_search_handles_lone_quote() -> None:
    # Only an opening quote — no matched pair, leave as-is.
    assert normalize_search('"foo') == '""foo"'


def test_normalize_search_docstring_mentions_cryptic_graph_error() -> None:
    # The cryptic Graph error ("An identifier was expected at position 0.")
    # is what callers actually see when they paste a pre-quoted KQL string
    # without this helper. Keep it in the docstring so future grep'ers find
    # this function as the fix.
    assert normalize_search.__doc__ is not None
    assert "An identifier was expected at position 0." in normalize_search.__doc__
