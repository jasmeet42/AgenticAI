"""Interactive CLI; guest identity comes from trusted app configuration."""

from __future__ import annotations

import json
import os
import uuid

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from agents.agent import build_agent
from config import PROJECT_ROOT, get_settings
from domain import HostelContext
from memory.checkpointer import create_checkpointer
from tools.mcp_client import McpSetupError


def _text(content: object) -> str:
	if isinstance(content, str):
		return content
	if isinstance(content, list):
		return "\n".join(
			str(block["text"])
			for block in content
			if isinstance(block, dict) and block.get("type") == "text"
		)
	return str(content)


def _print_turn(result: dict) -> None:
	for message in result.get("messages", []):
		if isinstance(message, AIMessage) and message.tool_calls:
			for call in message.tool_calls:
				print(f"\n[tool request: {call['name']}] {json.dumps(call['args'], ensure_ascii=False)}")
		elif isinstance(message, ToolMessage):
			print(f"[tool result: {message.name}] {_text(message.content)}")


def _pending_actions(app, config: dict) -> list[tuple[str, int, dict]]:
	state = app.get_state(config)
	return [
		(interrupt.id, index, request)
		for interrupt in state.interrupts
		for index, request in enumerate(interrupt.value.get("action_requests", []))
	]


def _get_approval_decisions(app, config: dict) -> dict:
	resume: dict[str, dict[str, list[dict]]] = {}
	for interrupt_id, _, request in _pending_actions(app, config):
		print(f"\nApproval required: {request['name']}")
		print(json.dumps(request["args"], indent=2, ensure_ascii=False))
		while True:
			choice = input("Approve or reject [a/r]: ").strip().casefold()
			if choice in {"a", "approve"}:
				decision = {"type": "approve"}
				break
			if choice in {"r", "reject"}:
				decision = {"type": "reject", "message": "The guest rejected this action."}
				break
		resume.setdefault(interrupt_id, {"decisions": []})["decisions"].append(decision)
	return resume


def run_chat() -> None:
	settings = get_settings()
	if not os.getenv("OPENAI_API_KEY"):
		print("OPENAI_API_KEY is not set. Add it to the project .env before starting.")
		return
	try:
		app = build_agent(
			settings,
			checkpointer=create_checkpointer(PROJECT_ROOT / ".data" / "chat.sqlite3"),
		)
	except McpSetupError as exc:
		print(str(exc))
		return

	context = HostelContext(guest_id=settings.guest_id, room=settings.room)
	thread_id = str(uuid.uuid4())
	config = {"configurable": {"thread_id": thread_id}}
	print(f"Sunrise Hostel Concierge | Signed in: {settings.guest_id} | Room {settings.room}")
	print("Ask about your booking or the kitchen. Use /exit to end this session.")

	while True:
		try:
			text = input("\nYou: ").strip()
		except (EOFError, KeyboardInterrupt):
			print("\nGoodbye.")
			return
		if text.casefold() in {"/exit", "exit", "quit"}:
			return
		if not text:
			continue
		try:
			result = app.invoke(
				{"messages": [HumanMessage(content=text)]}, config=config, context=context
			)
			_print_turn(result)
			while result.get("__interrupt__"):
				result = app.invoke(
					Command(resume=_get_approval_decisions(app, config)),
					config=config,
					context=context,
				)
				_print_turn(result)
			last_ai = next(
				(message for message in reversed(result.get("messages", []))
				 if isinstance(message, AIMessage) and not message.tool_calls),
				None,
			)
			print(f"\nConcierge: {_text(last_ai.content) if last_ai else 'I could not complete that request.'}")
		except Exception as exc:
			print(f"Request failed: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
	run_chat()
