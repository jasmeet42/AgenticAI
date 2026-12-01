# Design Note

## 1. Why an orchestrator and two specialists?

The orchestrator owns the guest conversation and delegates through `specialist_as_tool` in
`supervisor_agent.py`. Booking handles stays; Kitchen handles menu, hours, and orders; cross-domain
requests can call both. One agent with `get_my_booking`, `request_booking_action`,
`get_kitchen_status`, and `place_kitchen_order` could work, but separate specialists narrow
responsibilities and permissions, making them easier to test. The cost is extra model calls.

## 2. Approval and tool access

The system prompt guides routing and approval, but a model can ignore it. The application enforces
the important boundaries in code.

**Tool access.** `agent.py` passes each specialist its named allow-list:

```python
booking = build_booking_agent(
	chat_model, select_tools(tools, BOOKING_TOOL_NAMES), settings, today
)
kitchen = build_kitchen_agent(
	chat_model, select_tools(tools, KITCHEN_TOOL_NAMES), settings, today
)
```

Each specialist also rejects tools outside its list; the orchestrator gets only the two delegation
tools.

**Approval.** The specialist builders configure `HumanInTheLoopMiddleware` for enabled writes. For
checkout, the allowed decisions are explicit (`booking_agent.py`):

```python
approval["request_booking_action"] = {
	"allowed_decisions": ["approve", "reject"],
	"description": "Review the proposed check-in or checkout request.",
}
```

That mapping is passed to `HumanInTheLoopMiddleware(interrupt_on=approval)`, which pauses the write
until the user approves or rejects it.

**Identity.** The app, not the model, supplies guest and room. The MCP client signs that context
(`tools/mcp_client.py`):

```python
headers = {
	"Authorization": f"Bearer {_token(secret, context.guest_id, context.room)}"
}
```

The server verifies the token and derives identity from it; the repository checks booking status,
dates, stock, and room scope. These checks hold even if the model ignores its prompt.

## 3. Testing hard cases

Scripted models and a local MCP service make tests deterministic.

**Tool boundaries.** `test_tool_allowlists.py` checks exclusive tool sets and rejects a mismatched
tool; `test_mcp_tools.py` checks discovery and unsigned requests:

```python
booking = select_tools(tools, BOOKING_TOOL_NAMES)
assert {item.name for item in booking} == set(BOOKING_TOOL_NAMES)
```

**Approval and trusted scope.** Orchestration tests confirm a write pauses before execution and a
rejection performs no write:

```python
assert paused.get("__interrupt__")
assert hostel_service.repository.booking_actions == []
```

They also try a room override, route a request to both specialists, preserve follow-up history, and
exercise model/tool/specialist call limits. For example, a scripted model repeats the kitchen call
and the test checks the limit result:

```python
assert any("limit" in content for content in tool_results)
```

Repository tests cover guest/room scope, booking status/date/time, closed hours, stock, atomic orders,
and idempotency.