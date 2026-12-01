"""Register four authenticated Sunrise Hostel tools over streamable HTTP MCP."""

from __future__ import annotations

from typing import Annotated

import jwt
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Settings
from .domain import BookingAction, Meal, OrderLine
from .repository import HostelRepository

READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(
	readOnlyHint=False,
	destructiveHint=False,
	idempotentHint=True,
	openWorldHint=False,
)


def _token_claims(token: str, secret: str) -> dict:
	try:
		return jwt.decode(token, secret, algorithms=["HS256"])
	except jwt.InvalidTokenError as exc:
		raise ValueError("Invalid hostel session token.") from exc


def create_server(
	settings: Settings, repository: HostelRepository | None = None
) -> FastMCP:
	repository = repository or HostelRepository(settings.data_dir)
	mcp = FastMCP(
		"sunrise-hostel-manager",
		host=settings.host,
		port=settings.port,
		stateless_http=True,
		json_response=True,
	)

	def request_headers(ctx: Context) -> dict[str, str]:
		request = ctx.request_context.request
		if request is None:
			raise ValueError("This server only accepts HTTP requests.")
		return dict(request.headers)

	def guest_context(ctx: Context) -> tuple[str, str, str]:
		headers = request_headers(ctx)
		authorization = headers.get("authorization", "")
		scheme, _, token = authorization.partition(" ")
		if scheme.casefold() != "bearer" or not token:
			raise ValueError("A signed-in guest session is required.")
		claims = _token_claims(token, settings.jwt_secret)
		guest_id = claims.get("sub", "")
		room = str(claims.get("room", ""))
		if not guest_id or guest_id == "hostel-agent" or not room:
			raise ValueError("A signed-in guest session is required for this tool.")
		return guest_id, room, headers.get("idempotency-key", "")

	@mcp.tool(annotations=READ_ONLY)
	def get_my_booking(ctx: Context) -> dict:
		"""Show the signed-in guest's own room, booking dates, and status."""
		guest_id, room, _ = guest_context(ctx)
		return repository.get_my_booking(guest_id, room)

	@mcp.tool(annotations=WRITE)
	def request_booking_action(
		action: BookingAction,
		action_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")],
		action_time: Annotated[str, Field(pattern=r"^\d{2}:\d{2}$")],
		ctx: Context,
	) -> dict:
		"""Request check-in or checkout for the signed-in guest; app approval is required before execution."""
		guest_id, room, idempotency_key = guest_context(ctx)
		return repository.request_booking_action(
			guest_id, room, action, action_date, action_time, idempotency_key
		)

	@mcp.tool(annotations=READ_ONLY)
	def get_kitchen_status(ctx: Context, meal: Meal | None = None) -> dict:
		"""Show the menu, stock, allergens, meal hours, and whether the kitchen is open now."""
		guest_context(ctx)
		result = repository.get_kitchen_status()
		if meal is not None:
			result["requested_meal"] = meal
			result["requested_meal_status"] = result["meals"][meal]
		return result

	@mcp.tool(annotations=WRITE)
	def place_kitchen_order(
		items: Annotated[list[OrderLine], Field(min_length=1, max_length=10)],
		ctx: Context,
	) -> dict:
		"""Place an order for the signed-in guest's room; app approval is required before execution."""
		guest_id, room, idempotency_key = guest_context(ctx)
		return repository.place_order(guest_id, room, items, idempotency_key)

	return mcp


class JwtAuthMiddleware:
	"""Reject requests without a valid signed app session before MCP dispatch."""

	def __init__(self, app: ASGIApp, secret: str) -> None:
		self.app = app
		self.secret = secret

	async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
		if scope["type"] == "http":
			headers = {key.decode().lower(): value.decode() for key, value in scope["headers"]}
			scheme, _, token = headers.get("authorization", "").partition(" ")
			try:
				if scheme.casefold() != "bearer" or not token:
					raise ValueError("Missing bearer token.")
				_token_claims(token, self.secret)
			except ValueError as exc:
				response = JSONResponse(
					{"error": str(exc)},
					status_code=401,
					headers={"WWW-Authenticate": "Bearer"},
				)
				await response(scope, receive, send)
				return
		await self.app(scope, receive, send)


def create_app(
	settings: Settings, repository: HostelRepository | None = None
) -> ASGIApp:
	return JwtAuthMiddleware(
		create_server(settings, repository).streamable_http_app(), settings.jwt_secret
	)
