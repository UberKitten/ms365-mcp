"""Smoke test — package imports and exposes a version."""

from __future__ import annotations


def test_import_package() -> None:
    """The package imports cleanly."""
    import ms365_mcp

    assert ms365_mcp.__version__


def test_version_is_semver_ish() -> None:
    """Version is a non-empty dotted string."""
    import ms365_mcp

    parts = ms365_mcp.__version__.split(".")
    assert len(parts) >= 2
    assert all(p for p in parts)
