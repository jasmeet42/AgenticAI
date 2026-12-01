"""Trusted application settings for the Sunrise Hostel Concierge."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MCP_URL = "http://127.0.0.1:9001/mcp"


@dataclass(frozen=True)
class Settings:
	guest_id: str
	room: str
	model_name: str
	max_model_calls: int
	max_tool_calls: int
	max_specialist_calls: int
	mcp_url: str
	mcp_secret: str
	approval_tools: tuple[str, ...]


def get_settings() -> Settings:
	"""Load identity and limits from the app environment, never from chat input."""
	load_dotenv(PROJECT_ROOT / ".env")
	approval_tools = tuple(
		name.strip()
		for name in os.getenv(
			"HOSTEL_APPROVAL_TOOLS", "request_booking_action,place_kitchen_order"
		).split(",")
		if name.strip()
	)
	return Settings(
		guest_id=os.getenv("HOSTEL_DEMO_GUEST_ID", "G305").strip(),
		room=os.getenv("HOSTEL_DEMO_ROOM", "305").strip(),
		model_name=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip(),
		max_model_calls=max(1, int(os.getenv("HOSTEL_MAX_MODEL_CALLS", "4"))),
		max_tool_calls=max(1, int(os.getenv("HOSTEL_MAX_TOOL_CALLS", "1"))),
		max_specialist_calls=max(1, int(os.getenv("HOSTEL_MAX_SPECIALIST_CALLS", "2"))),
		mcp_url=(os.getenv("HOSTEL_MCP_URL") or DEFAULT_MCP_URL).strip(),
		mcp_secret=os.getenv("HOSTEL_MCP_SECRET", "").strip(),
		approval_tools=approval_tools,
	)
