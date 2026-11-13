"""Explicit per-agent tool allowlists assembled by workflow code."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from app.domain.tool_context import ToolRunContext
from app.services.agent_tool_service import AgentToolServices
from app.tools.read_tools import AgentTool, build_read_tools
from app.tools.write_tools import build_write_tools

READ_TOOL_NAMES: Final[tuple[str, ...]] = (
    "get_order",
    "get_return_status",
    "get_payment_status",
    "get_refund_status",
    "search_policy",
    "get_ticket",
    "get_ticket_messages",
)
AGENT_TOOL_ALLOWLISTS: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType({
    "single_agent_baseline": (*READ_TOOL_NAMES, "post_ticket_message"),
    "investigation": READ_TOOL_NAMES,
    "policy": ("search_policy",),
    "resolution": (),
})


class UnknownAgentToolsetError(ValueError):
    """The requested agent has no declared allowlist."""


def build_agent_tools(
    agent_name: str,
    context: ToolRunContext,
    services: AgentToolServices,
) -> tuple[AgentTool, ...]:
    """Give workflow code only the immutable tool objects approved for this agent."""
    try:
        allowed_names = AGENT_TOOL_ALLOWLISTS[agent_name]
    except KeyError as error:
        raise UnknownAgentToolsetError from error

    available = build_read_tools(context, services) | build_write_tools(context, services)
    return tuple(available[name] for name in allowed_names)
