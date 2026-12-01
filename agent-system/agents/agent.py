"""Build the complete orchestrator and its two MCP-backed specialists."""

from __future__ import annotations

from datetime import date

from langchain.agents.middleware import ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_openai import ChatOpenAI
from langchain_core.tools import BaseTool

from agents.booking_agent import BOOKING_TOOL_NAMES, build_booking_agent
from agents.kitchen_agent import KITCHEN_TOOL_NAMES, build_kitchen_agent
from agents.supervisor_agent import build_supervisor_agent
from config import Settings
from tools.mcp_client import load_hostel_tools

SPECIALIST_TOOL_NAMES = {
	"ask_booking_specialist",
	"ask_kitchen_specialist",
}
ALL_TOOL_NAMES = set(BOOKING_TOOL_NAMES) | set(KITCHEN_TOOL_NAMES)


def select_tools(tools: list[BaseTool], names: tuple[str, ...]) -> list[BaseTool]:
	by_name = {tool.name: tool for tool in tools}
	missing = set(names) - by_name.keys()
	if missing:
		raise ValueError(f"Hostel MCP server is missing tools: {sorted(missing)}")
	return [by_name[name] for name in names]


def build_agent(settings: Settings, *, model=None, checkpointer=None):
	"""Construct the orchestrator graph; model injection keeps tests offline."""
	unknown_approvals = set(settings.approval_tools) - {
		"request_booking_action",
		"place_kitchen_order",
	}
	if unknown_approvals:
		raise ValueError(f"Unknown approval tools: {sorted(unknown_approvals)}")
	tools = load_hostel_tools(settings.mcp_url, settings.mcp_secret)
	chat_model = model or ChatOpenAI(model=settings.model_name, temperature=0)
	today = date.today().isoformat()
	booking = build_booking_agent(
		chat_model, select_tools(tools, BOOKING_TOOL_NAMES), settings, today
	)
	kitchen = build_kitchen_agent(
		chat_model, select_tools(tools, KITCHEN_TOOL_NAMES), settings, today
	)
	middleware = [
		ModelCallLimitMiddleware(run_limit=settings.max_model_calls, exit_behavior="end"),
		ToolCallLimitMiddleware(
			tool_name="ask_booking_specialist",
			run_limit=settings.max_specialist_calls,
			exit_behavior="continue",
		),
		ToolCallLimitMiddleware(
			tool_name="ask_kitchen_specialist",
			run_limit=settings.max_specialist_calls,
			exit_behavior="continue",
		),
	]
	return build_supervisor_agent(
		chat_model,
		booking_agent=booking,
		kitchen_agent=kitchen,
		middleware=middleware,
		checkpointer=checkpointer,
	)
