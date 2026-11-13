"""Narrow write tools; agent messages are always text from the agent role."""

from __future__ import annotations

from typing import cast

from pydantic import BaseModel

from app.domain.tool_context import ToolRunContext
from app.services.agent_tool_service import AgentToolServices
from app.tools.read_tools import AgentTool, ToolOutput
from app.tools.results import PostedMessageData, PostTicketMessageInput, ToolSuccess


def build_write_tools(
    context: ToolRunContext, services: AgentToolServices
) -> dict[str, AgentTool]:
    """Bind the one approved agent write; card fields are deliberately absent."""
    return {
        "post_ticket_message": AgentTool(
            "post_ticket_message",
            "Save a plain-text agent message on the current ticket.",
            PostTicketMessageInput,
            lambda arguments: _post_message(services, context, arguments),
            read_only=False,
        )
    }


def _post_message(
    services: AgentToolServices, context: ToolRunContext, arguments: BaseModel
) -> ToolOutput:
    body = cast(PostTicketMessageInput, arguments).body
    message = services.post_ticket_message(context, body)
    return ToolSuccess[PostedMessageData](
        data=PostedMessageData(body=message.body, created_at=message.created_at)
    )
