"""Discover MCP tools and sign each call with trusted guest context."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from typing import Any, cast

import httpx
import jwt
from langchain.tools import ToolRuntime
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.interceptors import MCPToolCallRequest, ToolCallInterceptor
from mcp.types import CallToolResult, TextContent

from domain import HostelContext

SERVICE_SUBJECT = "hostel-agent"
WRITE_TOOLS = {"request_booking_action", "place_kitchen_order"}


class McpSetupError(RuntimeError):
	"""The hostel MCP server is unavailable or not configured."""


def _token(secret: str, guest_id: str, room: str = "") -> str:
	return jwt.encode(
		{"sub": guest_id, "room": room, "exp": int(time.time()) + 60},
		secret,
		algorithm="HS256",
	)


def _guest_interceptor(secret: str) -> ToolCallInterceptor:
	async def interceptor(request: MCPToolCallRequest, handler):
		runtime = cast("ToolRuntime[HostelContext] | None", request.runtime)
		if runtime is None:
			raise RuntimeError("Hostel MCP tools require trusted application context.")
		context = runtime.context
		headers = {
			"Authorization": f"Bearer {_token(secret, context.guest_id, context.room)}"
		}
		if request.name in WRITE_TOOLS:
			headers["Idempotency-Key"] = f"{request.name}:{runtime.tool_call_id}"
		try:
			return await handler(request.override(headers=headers))
		except Exception as exc:
			message = f"Hostel service unavailable: {type(exc).__name__}: {exc}".splitlines()[0]
			return CallToolResult(isError=True, content=[TextContent(type="text", text=message)])

	return interceptor


def _allow_sync_calls(tool: BaseTool) -> BaseTool:
	"""Bridge MCP adapter tools to the synchronous CLI and graph invoke API."""
	if not isinstance(tool, StructuredTool) or tool.func or not tool.coroutine:
		return tool
	call = tool.coroutine

	def run(runtime: ToolRuntime, **arguments: Any) -> Any:
		return asyncio.run(call(runtime=runtime, **arguments))

	tool.func = run
	return tool


def load_hostel_tools(url: str, secret: str) -> list[BaseTool]:
	if len(secret) < 32:
		raise McpSetupError("HOSTEL_MCP_SECRET must contain at least 32 characters.")
	client = MultiServerMCPClient(
		{
			"hostel": {
				"transport": "streamable_http",
				"url": url,
				"headers": {
					"Authorization": f"Bearer {_token(secret, SERVICE_SUBJECT)}"
				},
			}
		},
		tool_interceptors=[_guest_interceptor(secret)],
	)
	try:
		return [_allow_sync_calls(tool) for tool in asyncio.run(client.get_tools())]
	except Exception as exc:
		raise McpSetupError(
			f"Cannot load tools from the hostel MCP server at {url}: {type(exc).__name__}: {exc}"
		) from exc
