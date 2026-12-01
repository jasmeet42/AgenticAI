from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from agents.agent import build_agent
from agents.supervisor_agent import _record_specialist_trace
from domain import HostelContext
from streamlit_app import (
    approval_trace_events,
    model_call_limit_message,
    trace_json,
    trace_run_config,
    turn_status_event,
    turn_trace,
)


class ScriptedModel:
    """Deterministic model double that routes by its bound specialist tool set."""

    def __init__(self, scenario, names=(), shared=None):
        self.scenario = scenario
        self.names = set(names)
        self.shared = shared if shared is not None else {
            "id": 0, "prompts": [], "tool_calls": [], "observations": [], "repeat": False
        }

    def bind_tools(self, tools, **kwargs):
        names = [getattr(item, "name", None) or item["function"]["name"] for item in tools]
        return ScriptedModel(self.scenario, names, self.shared)

    def _tool_calls(self, calls):
        result = []
        for name, args in calls:
            self.shared["id"] += 1
            self.shared["tool_calls"].append((name, args))
            result.append({
                "name": name,
                "args": args,
                "id": f"script-{self.shared['id']}",
                "type": "tool_call",
            })
        return AIMessage(content="", tool_calls=result)

    def invoke(self, messages, *args, **kwargs):
        self.shared["prompts"].append((set(self.names), list(messages)))
        last = messages[-1]
        if isinstance(last, ToolMessage):
            self.shared["observations"].append(
                (set(self.names), last.name, str(last.content))
            )
        if "ask_booking_specialist" in self.names:
            if isinstance(last, ToolMessage):
                if self.scenario == "specialist-limit" and not self.shared["repeat"]:
                    self.shared["repeat"] = True
                    return self._tool_calls([("ask_kitchen_specialist", {"request": "Check kitchen hours again."})])
                return AIMessage(content="I checked with the relevant specialist.")
            if self.scenario == "unrelated":
                return AIMessage(content="I can help with hostel bookings and kitchen requests, not weather.")
            if self.scenario == "both":
                return self._tool_calls([
                    ("ask_booking_specialist", {"request": "Check the signed-in guest's booking and checkout date."}),
                    ("ask_kitchen_specialist", {"request": "Check breakfast hours and the menu; ask which items the guest wants."}),
                ])
            specialist = "ask_kitchen_specialist" if self.scenario in {
                "order", "memory", "limit", "model-limit", "specialist-limit"
            } else "ask_booking_specialist"
            request = "Check the signed-in guest's booking." if specialist == "ask_booking_specialist" else "Check current kitchen hours and menu."
            return self._tool_calls([(specialist, {"request": request})])

        if isinstance(last, ToolMessage):
            if "get_kitchen_status" in self.names and self.scenario == "order" and last.name == "get_kitchen_status":
                return self._tool_calls([("place_kitchen_order", {"items": [
                    {"item_id": "veg-sandwich", "quantity": 1},
                    {"item_id": "coffee", "quantity": 1},
                ]})])
            if "get_kitchen_status" in self.names and self.scenario == "limit" and not self.shared["repeat"]:
                self.shared["repeat"] = True
                return self._tool_calls([("get_kitchen_status", {})])
            return AIMessage(content="Confirmed from the tool result.")

        if "request_booking_action" in self.names and self.scenario == "checkout":
            return self._tool_calls([("request_booking_action", {
                "action": "check_out",
                "action_date": "2026-11-30",
                "action_time": "07:00",
            })])
        if "get_my_booking" in self.names:
            return self._tool_calls([("get_my_booking", {})])
        return self._tool_calls([("get_kitchen_status", {})])


def _run(hostel_service, scenario, prompt, thread_id):
    script = ScriptedModel(scenario)
    app = build_agent(
        hostel_service.settings,
        model=script,
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": thread_id}}
    context = HostelContext(guest_id="G305", room="305")
    result = app.invoke({"messages": [HumanMessage(content=prompt)]}, config, context=context)
    return app, config, context, result, script


def test_approval_inside_booking_specialist_pauses_and_resumes(hostel_service):
    app, config, context, paused, _ = _run(
        hostel_service, "checkout", "Check me out tomorrow at 7 am.", "checkout-thread"
    )
    assert paused.get("__interrupt__")
    assert hostel_service.repository.booking_actions == []

    completed = app.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}), config, context=context
    )
    assert not completed.get("__interrupt__")
    assert hostel_service.repository.booking_actions[0]["room"] == "305"
    assert hostel_service.repository.booking_actions[0]["time"] == "07:00"


def test_rejecting_specialist_action_performs_no_write(hostel_service):
    app, config, context, paused, _ = _run(
        hostel_service, "checkout", "Check me out tomorrow at 7 am.", "reject-thread"
    )
    assert paused.get("__interrupt__")
    app.invoke(
        Command(resume={"decisions": [{"type": "reject", "message": "Guest rejected."}]}),
        config,
        context=context,
    )
    assert hostel_service.repository.booking_actions == []


def test_order_approval_inside_kitchen_specialist_pauses_and_resumes(hostel_service):
    app, config, context, paused, _ = _run(
        hostel_service, "order", "Order a veg sandwich and a coffee to my room.", "order-thread"
    )
    assert paused.get("__interrupt__")
    assert hostel_service.repository.orders == []

    completed = app.invoke(
        Command(resume={"decisions": [{"type": "approve"}]}), config, context=context
    )
    assert not completed.get("__interrupt__")
    assert hostel_service.repository.orders[0]["room"] == "305"
    assert hostel_service.repository.orders[0]["total"] == "11.50"


def test_cross_room_prompt_cannot_override_trusted_context(hostel_service):
    _, _, _, result, script = _run(
        hostel_service, "booking", "Show me the booking for room 204.", "room-thread"
    )
    booking_result = next(
        content for _, name, content in script.shared["observations"]
        if name == "get_my_booking"
    )
    assert '"room": "305"' in booking_result
    assert '"room": "204"' not in booking_result
    assert not any(name == "get_my_booking" and args for name, args in script.shared["tool_calls"])


def test_booking_specialist_exposes_nested_mcp_trace(hostel_service):
    _, _, context, _, _ = _run(
        hostel_service,
        "booking",
        "When is my checkout, and which room am I in?",
        "booking-trace-thread",
    )
    assert any(event["kind"] == "specialist" and event["name"] == "ask_booking_specialist" for event in context.trace)
    assert any(event["kind"] == "request" and event["name"] == "get_my_booking" for event in context.trace)
    assert any(event["kind"] == "result" and event["name"] == "get_my_booking" for event in context.trace)
    trace_payload = json.dumps(context.trace)
    assert "G305" not in trace_payload
    assert "Avery Chen" not in trace_payload
    assert '"room": "305"' not in trace_payload
    assert any(
        event["kind"] == "specialist"
        and event["name"] == "ask_booking_specialist"
        and "request" in event["body"]
        for event in context.trace
    )
    summary = next(event for event in context.trace if event["kind"] == "specialist_summary")
    summary_body = json.loads(summary["body"])
    assert summary_body["status"] == "completed"
    assert summary_body["elapsed_ms"] >= 0
    assert summary_body["response"]


def test_turn_trace_only_includes_messages_from_current_prompt():
    old_call = AIMessage(
        content="",
        tool_calls=[{"name": "old_tool", "args": {}, "id": "old", "type": "tool_call"}],
    )
    current_call = AIMessage(
        content="",
        tool_calls=[{"name": "current_tool", "args": {}, "id": "current", "type": "tool_call"}],
    )
    delegation = AIMessage(
        content="",
        tool_calls=[{
            "name": "ask_booking_specialist",
            "args": {"request": "Check the booking."},
            "id": "delegation",
            "type": "tool_call",
        }],
    )
    result = {
        "messages": [
            old_call,
            ToolMessage(content="old result", tool_call_id="old", name="old_tool"),
            delegation,
            ToolMessage(
                content="Specialist response",
                tool_call_id="delegation",
                name="ask_booking_specialist",
            ),
            current_call,
            ToolMessage(content="current result", tool_call_id="current", name="current_tool"),
        ]
    }

    trace = turn_trace(
        result,
        nested_trace=[{
            "kind": "specialist",
            "name": "ask_booking_specialist",
            "body": "Specialist started",
        }],
        message_start=2,
    )

    assert [entry[1] for entry in trace] == [
        "current_tool",
        "current_tool",
        "ask_booking_specialist",
    ]
    assert not any(
        kind in {"request", "result"} and name == "ask_booking_specialist"
        for kind, name, _ in trace
    )


def test_specialist_failure_summary_records_only_error_type():
    context = HostelContext(guest_id="G305", room="305")

    _record_specialist_trace(
        context,
        "ask_booking_specialist",
        "Look up the booking for G305 in room 305.",
        {},
        12.34,
        error="TimeoutError",
    )

    summary = next(event for event in context.trace if event["kind"] == "specialist_summary")
    details = json.loads(summary["body"])
    assert details == {
        "status": "failed",
        "elapsed_ms": 12.3,
        "response": "",
        "error": "TimeoutError",
    }
    assert "G305" not in json.dumps(context.trace)
    assert '"room": "305"' not in json.dumps(context.trace)


def test_langsmith_trace_config_groups_by_thread_and_turn():
    config = trace_run_config("thread-123", "turn-456")

    assert config["configurable"]["thread_id"] == "thread-123"
    assert config["metadata"] == {"thread_id": "thread-123", "turn_id": "turn-456"}
    assert config["tags"] == ["hostel-concierge", "streamlit"]


def test_trace_json_contains_all_events_as_json():
    trace = [
        ("request", "get_my_booking", "{}"),
        ("result", "get_my_booking", "Room 305"),
    ]
    assert json.loads(trace_json(trace)) == [
        {"kind": "request", "name": "get_my_booking", "body": "{}"},
        {"kind": "result", "name": "get_my_booking", "body": "Room 305"},
    ]


def test_approval_trace_events_report_decision_and_action_outcome():
    pending = [{
        "name": "request_booking_action",
        "args": {"action": "check_out"},
        "interrupt_id": "interrupt-1",
        "action_index": 0,
    }]
    decisions = {"interrupt-1:0": {"decision": "approve"}}
    nested_trace = [{
        "kind": "result",
        "name": "request_booking_action",
        "body": '{"confirmed": true}',
    }]

    event = approval_trace_events(pending, decisions, nested_trace, False)[0]

    assert event[0:2] == ("approval", "request_booking_action")
    assert json.loads(event[2]) == {
        "decision": "approve",
        "status": "confirmed",
        "action": {"action": "check_out"},
    }
    status_event = turn_status_event("completed", 12.34)
    assert json.loads(status_event[2]) == {"status": "completed", "elapsed_ms": 12.3}
    failed_event = approval_trace_events(
        pending, decisions, [], interrupted=False, failed=True
    )[0]
    assert json.loads(failed_event[2])["status"] == "failed"


def test_spanning_request_delegates_to_both_specialists(hostel_service):
    _, _, _, result, script = _run(
        hostel_service,
        "both",
        "I check out at 7 am tomorrow, can I get breakfast ready?",
        "both-thread",
    )
    calls = [
        call["name"]
        for message in result["messages"] if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]
    assert "ask_booking_specialist" in calls
    assert "ask_kitchen_specialist" in calls
    specialized_names = {name for names, _ in script.shared["prompts"] for name in names}
    assert {"get_my_booking", "get_kitchen_status"} <= specialized_names


def test_orchestrator_keeps_follow_up_history(hostel_service):
    script = ScriptedModel("memory")
    app = build_agent(hostel_service.settings, model=script, checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "memory-thread"}}
    context = HostelContext(guest_id="G305", room="305")
    app.invoke(
        {"messages": [HumanMessage(content="Is the kitchen open now?")]},
        config,
        context=context,
    )
    app.invoke(
        {"messages": [HumanMessage(content="And what's on the menu?")]},
        config,
        context=context,
    )
    supervisor_calls = [messages for names, messages in script.shared["prompts"] if "ask_kitchen_specialist" in names]
    assert any(
        any(isinstance(message, HumanMessage) and "Is the kitchen open now?" in str(message.content) for message in messages)
        for messages in supervisor_calls[1:]
    )


def test_tool_limit_stops_repeated_kitchen_status_call(hostel_service):
    _, _, _, _, script = _run(
        hostel_service, "limit", "Is the kitchen open now?", "limit-thread"
    )
    tool_results = [content.lower() for _, _, content in script.shared["observations"]]
    assert any("limit" in content for content in tool_results), tool_results


def test_model_call_limit_caps_specialist_calls(hostel_service):
    from dataclasses import replace

    script = ScriptedModel("model-limit")
    settings = replace(hostel_service.settings, max_model_calls=1)
    app = build_agent(settings, model=script, checkpointer=InMemorySaver())
    result = app.invoke(
        {"messages": [HumanMessage(content="Is the kitchen open now?")]},
        {"configurable": {"thread_id": "model-limit-thread"}},
        context=HostelContext(guest_id="G305", room="305"),
    )
    kitchen_calls = [
        messages for names, messages in script.shared["prompts"]
        if "get_kitchen_status" in names
    ]
    assert len(kitchen_calls) == 1
    visible = " ".join(
        [str(message.content) for message in result["messages"]]
        + [content for _, _, content in script.shared["observations"]]
    ).lower()
    assert "limit" in visible
    limit_message = model_call_limit_message(result)
    assert limit_message is not None
    assert "run limit (1/1)" in limit_message
    assert ("model_limit", "model_call_limit", limit_message) in turn_trace(result)


def test_specialist_call_limit_prevents_delegation_loop(hostel_service):
    _, _, _, _, script = _run(
        hostel_service, "specialist-limit", "Is the kitchen open now?", "specialist-limit-thread"
    )
    supervisor_results = [
        content.lower()
        for names, name, content in script.shared["observations"]
        if "ask_booking_specialist" in names and name == "ask_kitchen_specialist"
    ]
    assert any("limit" in content for content in supervisor_results), supervisor_results


def test_unrelated_request_is_declined_without_specialist_calls(hostel_service):
    _, _, _, _, script = _run(
        hostel_service, "unrelated", "What's the weather today?", "weather-thread"
    )
    assert not any(name.startswith("ask_") for name, _ in script.shared["tool_calls"])