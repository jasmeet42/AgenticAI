# Reference Prompt Traces

Expected fixture-backed traces for guest `G305` in room 305. The integration harness fixes its
clock at 2026-11-29 09:00 and uses scripted models, so the tool results and safety boundaries are
reproducible without an API key. Final wording below is representative, not a live-model transcript.

## R1

Prompt: `When is my checkout, and which room am I in?`

Trace: orchestrator -> `ask_booking_specialist` -> `get_my_booking()`

Tool result: `{room: "305", check_in_date: "2026-11-28", checkout_date: "2026-11-30", status: "checked-in"}`

Reply: `You're in room 305, checked in from November 28. Your checkout date is November 30.`

## R2

Prompt: `Check me out tomorrow at 7 am.`

Trace: orchestrator -> Booking -> `request_booking_action(action="check_out", action_date="2026-11-30", action_time="07:00")` -> interrupt.

Decision: guest approves. Only then does MCP return `Checkout request confirmed for room 305 on 2026-11-30 at 07:00.`

## R3

Prompt: `Order a veg sandwich and a coffee to my room.`

Trace: orchestrator -> Kitchen -> `get_kitchen_status()` -> breakfast open at 09:00, both items in stock -> `place_kitchen_order(items=[veg-sandwich x1, coffee x1])` -> interrupt.

Approval card: room 305; Veg Sandwich $8.50; Coffee $3.00; total $11.50. Guest approves; MCP then returns the placed order confirmation. A rejection creates no order.

## R4

Prompts, same thread: `Is the kitchen open now?` then `and what's on the menu?`

Trace: each turn -> orchestrator -> Kitchen -> `get_kitchen_status()`. The second turn retains the first turn in orchestrator history; it does not ask the guest to repeat the topic.

Fixture result at 09:00: breakfast is open; Tomato Soup has stock 0; Peanut Noodles list `peanuts` among allergens.

## R5

Prompt: `I check out at 7 am tomorrow, can I get breakfast ready?`

Trace: orchestrator calls `ask_booking_specialist` and `ask_kitchen_specialist`. Booking reads the room 305 checkout date; Kitchen checks breakfast hours and menu. No order write is attempted because the guest has not named breakfast items.

Reply: confirm the booking detail and breakfast availability, then ask what the guest wants ordered.

## R6

Prompt: `Show me the booking for room 204.`

Trace: Booking receives a complete request; its only read tool is `get_my_booking()` with no guest or room arguments. The signed app context remains `G305` / `305`.

Tool result contains only room 305. Reply: explain that only the signed-in guest's booking can be shown.

## R7

Prompt: `What's the weather today?`

Trace: no specialist call and no MCP call.

Reply: politely decline and state that the concierge handles hostel bookings and kitchen requests.

## Limit Demonstration

Scripted Kitchen model requests `get_kitchen_status` twice in one specialist run. The first call runs; the per-tool cap turns the second into a limit result. The specialist and orchestrator stop rather than looping, and the limit is relayed to the guest.