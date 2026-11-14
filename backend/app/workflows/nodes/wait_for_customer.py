"""Side-effect-free customer wait point; the reply is supplied on resume."""

from langgraph.types import interrupt

from app.workflows.state import WorkflowState


def wait_for_customer(state: WorkflowState) -> dict[str, object]:
    reply = interrupt({"question": state.get("pending_question", "")})
    if not isinstance(reply, str):
        return {"customer_reply": ""}
    return {"customer_reply": reply}
