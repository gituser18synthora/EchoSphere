"""Unit tests supply tool connections without reading MySQL metadata."""

import pytest

import shared.orchestration.tool_executor as tool_executor


@pytest.fixture(autouse=True)
def missing_tool_connections(monkeypatch, request):
    """Default to no connection; tests may replace this stub with a scoped monkeypatch.

    The opt-out exercises the actual loader with synthetic sessions only.
    """
    if request.node.get_closest_marker("real_tool_connection_loader"):
        return
    monkeypatch.setattr(
        tool_executor, "_load_connection_sync", lambda tenant_id, bot_id, tool: None,
    )
