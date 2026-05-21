"""Tests that inbox-rule tool descriptions expose the Graph CRUD verbs.

Natural-language aliases ("mail rule", "email filter") cover one half of
discoverability; the other half is the explicit Graph HTTP verb. During
functional testing, queries like "POST mailFolders messageRules" surfaced
the right tool when natural-language phrasing didn't, so we keep the Graph
verb in each rule tool's description and assert it stays there.
"""

from __future__ import annotations

from fastmcp import FastMCP
import pytest

from ms365_mcp.tools.rules import register


@pytest.fixture
def rule_tool_descriptions() -> dict[str, str]:
    """Register the rule tools against a throwaway FastMCP and return name → description."""
    mcp = FastMCP(name="test")
    register(mcp)
    import asyncio

    tools = asyncio.run(mcp.list_tools())
    return {t.name: (t.description or "") for t in tools}


@pytest.mark.parametrize(
    ("tool_name", "expected_verb"),
    [
        ("list_inbox_rules", "GET"),
        ("create_inbox_rule", "POST"),
        ("update_inbox_rule", "PATCH"),
        ("delete_inbox_rule", "DELETE"),
    ],
)
def test_rule_tool_description_includes_graph_verb(
    rule_tool_descriptions: dict[str, str],
    tool_name: str,
    expected_verb: str,
) -> None:
    desc = rule_tool_descriptions[tool_name]
    assert expected_verb in desc, f"{tool_name} description missing {expected_verb} verb"
    assert "messageRules" in desc, f"{tool_name} description missing 'messageRules' path segment"


def test_rule_tool_descriptions_include_natural_language_aliases(
    rule_tool_descriptions: dict[str, str],
) -> None:
    # Sanity: the natural-language aliases shipped in 5f89b47 are still there
    # alongside the Graph verbs (we want both, not one or the other).
    for name in ("list_inbox_rules", "create_inbox_rule", "update_inbox_rule", "delete_inbox_rule"):
        assert "Aliases for discovery" in rule_tool_descriptions[name], (
            f"{name} lost its natural-language alias section"
        )
