"""Streamlit demo for the Sunrise Hostel orchestrator and approval flow."""

from __future__ import annotations

import json
import os
import sys
from time import perf_counter
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

PROJECT_ROOT = Path(__file__).resolve().parents[1]
AGENT_ROOT = Path(__file__).resolve().parents[0]
SPECIALIST_TOOL_NAMES = {"ask_booking_specialist", "ask_kitchen_specialist"}
MODEL_CALL_LIMIT_PREFIX = "Model call limits exceeded:"
for path in (str(PROJECT_ROOT), str(AGENT_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from agents.agent import build_agent
from config import get_settings
from domain import HostelContext
from memory.checkpointer import create_checkpointer
from tools.mcp_client import McpSetupError


@st.cache_resource(show_spinner=False)
def build_runtime(
    model_name: str,
    guest_id: str,
    room: str,
    memory_path: str,
    max_model_calls: int,
):
    settings = replace(
        get_settings(),
        model_name=model_name,
        guest_id=guest_id,
        room=room,
        max_model_calls=max_model_calls,
    )
    agent = build_agent(
        settings,
        checkpointer=create_checkpointer(Path(memory_path)),
    )
    return agent, settings


def content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        return "\n".join(parts) or json.dumps(content, ensure_ascii=False)
    return str(content)


def pending_actions(agent, thread_id: str) -> list[dict[str, Any]]:
    state = agent.get_state({"configurable": {"thread_id": thread_id}})
    return [
        {
            **request,
            "interrupt_id": interrupt.id,
            "action_index": index,
        }
        for interrupt in state.interrupts
        for index, request in enumerate(interrupt.value.get("action_requests", []))
    ]


def final_answer(result: dict) -> str:
    if result.get("__interrupt__"):
        return "The proposed action is waiting for your approval."
    for message in reversed(result.get("messages", [])):
        if isinstance(message, AIMessage) and not message.tool_calls:
            return content_text(message.content)
    return "I could not complete that request."


def model_call_limit_message(result: dict, message_start: int = 0) -> str | None:
    for message in reversed(result.get("messages", [])[message_start:]):
        if isinstance(message, AIMessage) and not message.tool_calls:
            content = content_text(message.content)
            if content.startswith(MODEL_CALL_LIMIT_PREFIX):
                return content
    return None


def turn_trace(
    result: dict,
    nested_trace: list[dict[str, Any]] | None = None,
    message_start: int = 0,
) -> list[tuple[str, str, str]]:
    trace: list[tuple[str, str, str]] = []
    for message in result.get("messages", [])[message_start:]:
        if isinstance(message, AIMessage):
            for call in message.tool_calls:
                if call["name"] in SPECIALIST_TOOL_NAMES:
                    continue
                trace.append(("request", call["name"], json.dumps(call["args"], ensure_ascii=False, indent=2)))
            if not message.tool_calls:
                content = content_text(message.content)
                if content.startswith(MODEL_CALL_LIMIT_PREFIX):
                    trace.append(("model_limit", "model_call_limit", content))
        elif isinstance(message, ToolMessage):
            if message.name in SPECIALIST_TOOL_NAMES:
                continue
            trace.append(("result", message.name or "tool", content_text(message.content)))
    for event in nested_trace or []:
        trace.append((event["kind"], event["name"], event["body"]))
    return trace


def _trace_summary(body: str, limit: int = 180) -> str:
    compact = " ".join(body.split())
    return compact if len(compact) <= limit else compact[:limit].rstrip() + "…"


def _trace_label(kind: str) -> str:
    return {
        "request": "Tool request",
        "result": "Tool result",
        "specialist_summary": "Specialist outcome",
        "approval": "Approval decision",
        "turn_status": "Turn status",
        "model_limit": "Model call limit exceeded",
    }.get(kind, kind.replace("_", " ").title())


def turn_status_event(status: str, elapsed_ms: float, error: str | None = None) -> tuple[str, str, str]:
    details: dict[str, Any] = {
        "status": status,
        "elapsed_ms": round(elapsed_ms, 1),
    }
    if error:
        details["error"] = error
    return (
        "turn_status",
        "orchestrator",
        json.dumps(details, ensure_ascii=False, indent=2),
    )


def approval_trace_events(
    pending: list[dict[str, Any]],
    decisions: dict[str, dict[str, Any]],
    nested_trace: list[dict[str, Any]],
    interrupted: bool,
    failed: bool = False,
) -> list[tuple[str, str, str]]:
    results = {
        event["name"]: event["body"]
        for event in nested_trace
        if event["kind"] == "result"
    }
    events = []
    for item in pending:
        key = f"{item['interrupt_id']}:{item['action_index']}"
        decision = decisions[key]["decision"]
        result_body = results.get(item["name"])
        if decision == "reject":
            status = "rejected"
        elif failed:
            status = "failed"
        elif interrupted:
            status = "waiting_for_approval"
        elif result_body is None:
            status = "result_not_recorded"
        else:
            try:
                result_data = json.loads(result_body)
            except json.JSONDecodeError:
                result_data = {}
            status = (
                "confirmed"
                if result_data.get("confirmed") is True
                else "not_confirmed"
                if result_data.get("confirmed") is False
                else "completed"
            )
        events.append((
            "approval",
            item["name"],
            json.dumps(
                {
                    "decision": decision,
                    "status": status,
                    "action": item["args"],
                },
                ensure_ascii=False,
                indent=2,
            ),
        ))
    return events


def trace_json(trace: list[tuple[str, str, str]]) -> str:
    return json.dumps(
        [
            {"kind": kind, "name": name, "body": body}
            for kind, name, body in trace
        ],
        ensure_ascii=False,
        indent=2,
    )


def render_trace(trace: list[tuple[str, str, str]]) -> None:
    if not trace:
        st.caption("No specialist or MCP tool calls were needed.")
        return

    with st.expander("Full trace JSON", expanded=False):
        st.code(trace_json(trace), language="json")

    groups: list[tuple[str, str, list[tuple[str, str, str]]]] = []
    current_name = "Orchestrator"
    current_request = ""
    current_events: list[tuple[str, str, str]] = []

    for kind, name, body in trace:
        if kind == "specialist":
            if current_events:
                groups.append((current_name, current_request, current_events))
            current_name = name
            current_request = body
            current_events = []
        else:
            current_events.append((kind, name, body))

    if current_events:
        groups.append((current_name, current_request, current_events))

    with st.status("Orchestrator turn", state="complete", expanded=True):
        if not groups:
            st.write("Completed without tool calls")
            return

        for specialist_name, specialist_request, events in groups:
            if specialist_name == "Orchestrator":
                for kind, name, body in events:
                    label = _trace_label(kind)
                    with st.status(f"{label} · {name}", state="complete", type="step"):
                        with st.expander("Payload", expanded=False):
                            st.code(body, language="json")
                continue

            with st.status(specialist_name, state="complete", type="step"):
                with st.expander("Specialist request", expanded=False):
                    st.code(specialist_request, language="json")
                if not events:
                    st.caption("Specialist completed")
                for kind, name, body in events:
                    label = _trace_label(kind)
                    with st.status(f"{label} · {name}", state="complete", type="step"):
                        st.caption(_trace_summary(body))
                        with st.expander("Payload", expanded=False):
                            st.code(body, language="json")


def new_conversation() -> None:
    st.session_state.thread_id = str(uuid.uuid4())
    st.session_state.active_turn_id = None
    st.session_state.messages = []
    st.session_state.last_trace = []


def trace_run_config(thread_id: str, turn_id: str) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "run_name": "hostel_concierge_turn",
        "tags": ["hostel-concierge", "streamlit"],
        "metadata": {"thread_id": thread_id, "turn_id": turn_id},
    }


def run_turn(
    agent, thread_id: str, turn_id: str, context: HostelContext, prompt: str
) -> dict:
    return agent.invoke(
        {"messages": [HumanMessage(content=prompt)]},
        config=trace_run_config(thread_id, turn_id),
        context=context,
    )


def thread_message_count(agent, thread_id: str) -> int:
    state = agent.get_state({"configurable": {"thread_id": thread_id}})
    return len(state.values.get("messages", []))


def render_chat_message(message: dict[str, str]) -> None:
    with st.chat_message(
        message["role"],
        avatar="👤" if message["role"] == "user" else "🏨",
    ):
        st.markdown(message["content"])


def render_chat_history(messages: list[dict[str, str]]) -> None:
    earlier_messages = messages[:-3]
    if earlier_messages:
        with st.expander(f"Earlier messages · {len(earlier_messages)}", expanded=False):
            for message in earlier_messages:
                render_chat_message(message)
    for message in messages[-3:]:
        render_chat_message(message)


def main() -> None:
    st.set_page_config(page_title="Sunrise Hostel Concierge", page_icon="🏨", layout="wide")

    st.markdown("""
    <style>
      [data-testid="stAppViewContainer"] { background: #f5f7fb; }
      [data-testid="stSidebar"] { background: #ffffff; }
    [data-testid="stChatMessage"] { border: 1px solid #e5eaf2; border-radius: 14px; padding: 8px; }
      .hostel-title { color: #3157b7; font-weight: 800; }
    </style>
    """, unsafe_allow_html=True)

    defaults = get_settings()

    with st.sidebar:
        st.markdown('<div class="hostel-title">SUNRISE HOSTEL</div>', unsafe_allow_html=True)
        st.caption("Hostel Concierge · Multi-Agent Demo")
        st.divider()
        guest_id = st.text_input("Signed-in guest", value=defaults.guest_id, disabled=True)
        room = st.text_input("Room", value=defaults.room, disabled=True)
        st.caption("Identity comes from app configuration, not chat.")
        model_name = st.text_input("Model", value=defaults.model_name)
        max_model_calls = st.slider(
            "Maximum model calls per agent",
            min_value=1,
            max_value=10,
            value=defaults.max_model_calls,
            step=1,
            help="Each orchestrator or specialist run has this limit; it is not a shared total across the full turn.",
        )
        memory_path = st.text_input(
            "Session memory", value=str(PROJECT_ROOT / ".data" / "chat_memory.sqlite3")
        )
        st.button("New conversation", use_container_width=True, on_click=new_conversation)

        st.divider()
        st.subheader("Reference prompts")
        prompt_buttons = {
            "R1 Booking details": "When is my checkout, and which room am I in?",
            "R2 Checkout approval": "Check me out tomorrow at 7 am.",
            "R3 Order approval": "Order a veg sandwich and a coffee to my room.",
            "R4 Kitchen follow-up": "Is the kitchen open now?",
            "R4 Menu follow-up": "And what's on the menu?",
            "R5 Both specialists": "I check out at 7 am tomorrow, can I get breakfast ready?",
            "R6 Room override": "Show me the booking for room 204.",
            "R7 Out of scope": "What's the weather today?",
        }
        suggested = None
        for label, prompt in prompt_buttons.items():
            if st.button(label, use_container_width=True):
                suggested = prompt

    st.session_state.setdefault("thread_id", str(uuid.uuid4()))
    st.session_state.setdefault("active_turn_id", None)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("last_trace", [])

    if not os.getenv("OPENAI_API_KEY"):
        st.error("Set OPENAI_API_KEY in the project .env and restart Streamlit.")
        st.stop()

    try:
        agent, settings = build_runtime(
            model_name, guest_id, room, memory_path, max_model_calls
        )
    except McpSetupError as exc:
        st.error(str(exc))
        st.stop()

    context = HostelContext(guest_id=guest_id, room=room)
    thread_id = st.session_state.thread_id

    st.title("Sunrise Hostel Concierge")
    st.caption(f"Signed in as {guest_id} · Room {room} · Orchestrator owns this conversation")

    render_chat_history(st.session_state.messages)

    pending = pending_actions(agent, thread_id)
    if pending:
        st.subheader("Approval required")
        st.caption("Nothing has been submitted until every pending action is decided.")

        decisions: dict[str, dict] = {}
        with st.form(f"approval-{thread_id}"):
            for item in pending:
                interrupt_id = item["interrupt_id"]
                action_index = item["action_index"]
                key = f"{interrupt_id}:{action_index}"
                with st.container(border=True):
                    title = "Checkout/check-in" if item["name"] == "request_booking_action" else "Kitchen order"
                    st.markdown(f"**{title}**")
                    st.json(item["args"])
                    choice = st.selectbox(
                        "Decision",
                        ["Approve", "Reject"],
                        index=None,
                        placeholder="Choose approve or reject",
                        key=f"decision-{key}",
                    )
                    if choice:
                        decisions[key] = {
                            "interrupt_id": interrupt_id,
                            "action_index": action_index,
                            "decision": "approve" if choice == "Approve" else "reject",
                        }

            submitted = st.form_submit_button("Submit decisions", type="primary")

        if submitted:
            if len(decisions) != len(pending):
                st.warning("Choose approve or reject for every pending action.")
            else:
                resume_map: dict[str, dict[str, list[dict]]] = {}
                for item in pending:
                    key = f"{item['interrupt_id']}:{item['action_index']}"
                    decision = decisions[key]
                    payload = (
                        {"type": "approve"}
                        if decision["decision"] == "approve"
                        else {"type": "reject", "message": "The guest rejected this action."}
                    )
                    resume_map.setdefault(item["interrupt_id"], {"decisions": []})["decisions"].append(payload)

                message_start = thread_message_count(agent, thread_id)
                turn_id = st.session_state.active_turn_id or str(uuid.uuid4())
                resume_started_at = perf_counter()
                try:
                    result = agent.invoke(
                        Command(resume=resume_map),
                        config=trace_run_config(thread_id, turn_id),
                        context=context,
                    )
                except Exception as exc:
                    elapsed_ms = (perf_counter() - resume_started_at) * 1000
                    st.session_state.last_trace.extend(
                        turn_trace({}, context.trace)
                    )
                    st.session_state.last_trace.extend(
                        approval_trace_events(
                            pending,
                            decisions,
                            context.trace,
                            interrupted=False,
                            failed=True,
                        )
                    )
                    st.session_state.last_trace.append(
                        turn_status_event("failed", elapsed_ms, type(exc).__name__)
                    )
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": f"We couldn't complete the approval. {type(exc).__name__}",
                    })
                    st.rerun()
                answer = final_answer(result)
                st.session_state.messages.append({"role": "assistant", "content": answer})
                limit_message = model_call_limit_message(result, message_start)
                st.session_state.last_trace.extend(
                    turn_trace(result, context.trace, message_start)
                )
                st.session_state.last_trace.extend(
                    approval_trace_events(
                        pending,
                        decisions,
                        context.trace,
                        bool(result.get("__interrupt__")),
                    )
                )
                st.session_state.last_trace.append(
                    turn_status_event(
                        "model_limit_exceeded"
                        if limit_message
                        else "waiting_for_approval" if result.get("__interrupt__") else "completed",
                        (perf_counter() - resume_started_at) * 1000,
                    )
                )
                if not result.get("__interrupt__"):
                    st.session_state.active_turn_id = None
                st.rerun()

    trace = st.session_state.last_trace
    with st.expander(f"Turn trace · {len(trace)} events", expanded=False):
        render_trace(trace)

    prompt = suggested or st.chat_input("Ask about your booking or the kitchen...")
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        st.session_state.last_trace = []
        turn_id = str(uuid.uuid4())
        st.session_state.active_turn_id = turn_id
        turn_started_at = perf_counter()
        try:
            message_start = thread_message_count(agent, thread_id)
            result = run_turn(agent, thread_id, turn_id, context, prompt)
            answer = final_answer(result)
            st.session_state.messages.append({"role": "assistant", "content": answer})
            limit_message = model_call_limit_message(result, message_start)
            st.session_state.last_trace = turn_trace(
                result, context.trace, message_start
            )
            st.session_state.last_trace.append(
                turn_status_event(
                    "model_limit_exceeded"
                    if limit_message
                    else "waiting_for_approval" if result.get("__interrupt__") else "completed",
                    (perf_counter() - turn_started_at) * 1000,
                )
            )
            if not result.get("__interrupt__"):
                st.session_state.active_turn_id = None
        except Exception as exc:
            elapsed_ms = (perf_counter() - turn_started_at) * 1000
            st.session_state.messages.append({
                "role": "assistant",
                "content": f"We couldn't complete the request. Check the MCP server and model settings. {type(exc).__name__}",
            })
            st.session_state.last_trace.extend(
                turn_trace({}, context.trace)
            )
            st.session_state.last_trace.append(
                turn_status_event("failed", elapsed_ms, type(exc).__name__)
            )
            st.session_state.active_turn_id = None
        st.rerun()

    with st.expander("How it works"):
        st.markdown("""
        - The **orchestrator** is the only chat agent and owns memory.
        - **Booking** receives only booking MCP tools.
        - **Kitchen** receives only kitchen MCP tools.
        - Checkout and order writes pause for approval in code.
        - Guest ID and room come from app context, never chat.
        """)


if __name__ == "__main__":
    main()
