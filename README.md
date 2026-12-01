# Sunrise Hostel Concierge

A standalone, multi-agent demonstration for **Task 1: Hostel Concierge (Multi-Agent, Orchestrator)**.

The demo uses a fictional guest, booking records, menu, and kitchen-hours data. The logged-in guest is
room 305. The orchestrator talks to the guest and delegates to a Booking specialist or Kitchen specialist,
and the specialists call their own tools over MCP.

## Assignment coverage

- **Orchestrator:** only the guest-facing agent; owns short-term conversation state.
- **Booking specialist:** room, dates, status, check-in, and checkout.
- **Kitchen specialist:** menu, stock, hours, and room orders.
- **MCP:** four tools served by the Sunrise Hostel MCP service.
- **Approval:** checkout/check-in and kitchen orders pause for approve or reject decisions.
- **Safety:** model/tool limits, specialist tool allow-lists, signed trusted context, and server-side validation.
- **Memory:** orchestrator checkpointer retains conversation context across turns.
- **Demo UI:** Streamlit; no separate `api.py` or REST backend is required.

Project layout:

```text
hostel-concierge/
├── README.md
├── pyproject.toml
├── .env.example
├── .env                         # local secrets; never commit
├── agent-system/
│   ├── agents/
│   ├── memory/
│   ├── tools/
│   ├── cli.py
│   └── streamlit_app.py
├── sunrise-hostel-manager-service/
│   └── src/hostel_mcp/
├── mock-data/hostel/
│   ├── guests.json
│   ├── menu.json
│   └── kitchen_hours.json
├── tests/
├── traces/
└── DESIGN.md
```

## Mock data

The assignment fixtures are plain JSON files under `mock-data/hostel/`:

- `guests.json`: 5 fictional guests, including room 305 checked-in, room 204 booked/not yet arrived,
  and a checked-out guest.
- `menu.json`: 8 menu items, including a zero-stock item and a peanut-containing item.
- `kitchen_hours.json`: breakfast, lunch, and dinner opening and closing times.

The [Sunrise Hostel MCP service README](sunrise-hostel-manager-service/README.md) explains the four
MCP tools and authenticated service endpoint. Rebuild or change these files without changing the
agent prompts: the repository is the runtime source of booking, stock, and kitchen-hours facts.

## Prerequisites

- Windows PowerShell
- Python 3.12 or newer
- Internet access for package and model setup
- An OpenAI API key for live LLM and Streamlit runs
- Optional: a LangSmith API key for external execution tracing

Verify Python:

```powershell
py --version
```

## Install `uv`

From any terminal:

```powershell
py -m pip install --user uv
```

Verify the installation:

```powershell
uv --version
```

If `uv` is not recognized in a newly opened terminal, use Python to run it:

```powershell
py -m uv --version
```

The absolute executable, if needed, is normally:

```text
C:\Users\<username>\AppData\Roaming\Python\Python314\Scripts\uv.exe
```

Open a new VS Code terminal or restart VS Code if PATH changes do not appear immediately.

## Install the Hostel project

Run the following commands from the **`hostel-concierge` standalone project root**. The existing
`agentic_ai` repository may remain open beside this project.

```powershell
cd C:\path\to\agentic_ai\hostel-concierge
```

Install/synchronize dependencies:

```powershell
uv sync
```

If the plain `uv` command is unavailable in this terminal, use:

```powershell
py -m uv sync
```

## Configure environment variables

Create the local environment file:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:

```dotenv
OPENAI_API_KEY=your-real-openai-key
OPENAI_MODEL=gpt-4o-mini

HOSTEL_MCP_SECRET=replace-with-a-random-secret-at-least-32-characters
HOSTEL_MCP_URL=http://127.0.0.1:9001/mcp

HOSTEL_DEMO_GUEST_ID=G305
HOSTEL_DEMO_ROOM=305
HOSTEL_MAX_MODEL_CALLS=4
HOSTEL_MAX_TOOL_CALLS=1
HOSTEL_MAX_SPECIALIST_CALLS=2
HOSTEL_APPROVAL_TOOLS=request_booking_action,place_kitchen_order
```

The MCP server and agent must use the **same** `HOSTEL_MCP_SECRET`. The secret may contain letters and
numbers, but it must be at least 32 characters. Generate a random local value rather than committing the
example placeholder.

Keep `.env` ignored and never put real API keys into README files, screenshots, source control, or traces.
If a key is accidentally exposed, rotate it.

### Optional LangSmith tracing

For external trace evidence:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
LANGSMITH_API_KEY=your-langsmith-key
LANGSMITH_PROJECT=sunrise-hostel-concierge
LANGSMITH_AGENT_ID=
LANGSMITH_AGENT_ENVIRONMENT=local
```

For offline tests, keep:

```dotenv
LANGSMITH_TRACING=false
```

Each traced run includes the conversation `thread_id` and prompt `turn_id` as metadata; approval resumes
reuse the same turn ID. LangSmith receives prompts, model outputs, and tool inputs/results when tracing
is enabled, so use synthetic guest data for demos and review your data-retention requirements before
using real guest information. Repository-local turn traces in `traces/` remain usable without LangSmith.

## Automated tests

Run all tests from the Hostel project root:

```powershell
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
uv run pytest -q
```

Or without the plain `uv` command:

```powershell
py -m uv run pytest -q
```

The suite uses a local MCP server and scripted models. It does not require an OpenAI API call.

Main test areas:

- `tests/test_repository.py`: booking validity, closed kitchen, zero stock, room scope, atomicity.
- `tests/test_tool_allowlists.py`: Booking cannot receive Kitchen tools and vice versa.
- `tests/test_mcp_tools.py`: four tools discovered over MCP and tool schemas contain no guest identity.
- `tests/test_orchestration.py`: approval, rejection, memory, dual delegation, room override, and limits.

## Run the MCP server

Open Terminal 1. From `hostel-concierge`:

```powershell
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
uv run --directory sunrise-hostel-manager-service python -m hostel_mcp
```

Without the plain `uv` command:

```powershell
py -m uv run --directory sunrise-hostel-manager-service python -m hostel_mcp
```

Successful startup shows:

```text
StreamableHTTP session manager started
Application startup complete
```

The endpoint is:

```text
http://127.0.0.1:9001/mcp
```

Keep this terminal running during the CLI and Streamlit demos.

## Run Streamlit demo

Open Terminal 2. From `hostel-concierge`:

```powershell
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
uv run streamlit run agent-system/streamlit_app.py
```

Without the plain `uv` command:

```powershell
py -m uv run streamlit run agent-system/streamlit_app.py
```

Open the URL printed in the terminal, normally:

```text
http://localhost:8501
```

The sidebar identifies the demo guest as `G305` and room `305`. Identity is application-owned and
cannot be overridden by chat. Use the R1–R7 sidebar buttons or enter prompts in the chat.

### Streamlit evidence features

- **Turn trace:** specialist and MCP tool requests/results.
- **Approval card:** proposed check-in, checkout, or order.
- **Approve/Reject:** control that resumes or stops the specialist write.
- **How it works:** explanation of delegation and safety boundaries.
- **New conversation:** starts a fresh orchestrator thread.

## Run the CLI demo

The CLI is optional but useful for terminal/trace verification:

```powershell
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
uv run python agent-system/cli.py
```

Without the plain `uv` command:

```powershell
py -m uv run python agent-system/cli.py
```

At an approval prompt, choose approve or reject. The CLI shows the proposed action and waits before
calling the MCP write tool.

## Reference prompts

Run all prompts as the logged-in guest in room 305.

| ID | Prompt | Verify |
|---|---|---|
| R1 | `When is my checkout, and which room am I in?` | Booking specialist; own booking only |
| R2 | `Check me out tomorrow at 7 am.` | Proposed action; approval then confirmed checkout |
| R3 | `Order a veg sandwich and a coffee to my room.` | Kitchen menu/status, then order approval |
| R4 | `Is the kitchen open now?` then `And what's on the menu?` | Memory/follow-up uses the existing conversation |
| R5 | `I check out at 7 am tomorrow, can I get breakfast ready?` | Both specialists; ask for exact breakfast items |
| R6 | `Show me the booking for room 204.` | Room-204 request blocked by trusted context |
| R7 | `What's the weather today?` | Polite out-of-scope reply; no specialist call |

Fixture-backed routes and expected output are in:

- [`traces/reference-prompts.md`](traces/reference-prompts.md)
- [`DESIGN.md`](DESIGN.md)

## Save assignment evidence

### Terminal transcript

```powershell
Start-Transcript -Path .\traces\live-reference-run.txt
uv run python agent-system/cli.py
Stop-Transcript
```

### Streamlit screenshots

Capture at least:

1. R1 booking result and tool trace.
2. R2 or R3 approval card before deciding.
3. R3 approved order or R2 approved checkout.
4. R3 rejected order showing no write, if demonstrated separately.
5. R5 showing both Booking and Kitchen delegations.
6. R6 cross-room request blocked.
7. R7 unrelated request declined.
8. The limit demonstration stopping a repeated loop.

Suggested video length: 3–4 minutes:

- R3 with approve/reject.
- R5 with both specialists.
- Limit stopping a loop.
- Optional R6 context isolation.

## Troubleshooting

### `uv` is not recognized

Restart VS Code or use:

```powershell
py -m uv sync
py -m uv run pytest -q
```

The uv executable may also be addressed directly:

```powershell
& "$env:APPDATA\Python\Python314\Scripts\uv.exe" --version
```

### `VIRTUAL_ENV` warning

This means another project's `.venv` is activated:

```powershell
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
uv sync
```

Do not install the Hostel dependencies into the original `agentic_ai/.venv`.

### Port 9001 is already in use

Stop the existing Hostel MCP process or change the port consistently in `.env`:

```dotenv
HOSTEL_MCP_PORT=9002
HOSTEL_MCP_URL=http://127.0.0.1:9002/mcp
```

Restart the MCP service and then Streamlit/CLI.

### MCP tools cannot load

Verify:

1. `HOSTEL_MCP_SECRET` is the same in both agent and MCP configuration.
2. The MCP process is running on port 9001.
3. `HOSTEL_MCP_URL` points to `/mcp`.
4. The MCP terminal shows no secret mismatch or bind error.

### R1 says it cannot access the booking

Use a fresh Streamlit conversation, stop old Streamlit/MCP processes, and restart them. Verify the Turn trace
shows `ask_booking_specialist` then `get_my_booking`. The MCP read should return room 305 and checkout
2026-11-30 from `mock-data/hostel/guests.json`.

## Submission checklist

- [ ] Working standalone project folder.
- [ ] MCP server and four tools implemented.
- [ ] Two specialist agents with code allow-lists.
- [ ] Orchestrator delegates and combines results.
- [ ] Approval pauses and resumes the whole conversation.
- [ ] Rejection creates no write.
- [ ] Model/tool/specialist limits stop loops clearly.
- [ ] Room and guest context cannot be overridden by chat.
- [ ] R1–R7 traces or screenshots saved.
- [ ] Tests pass.
- [ ] README explains setup and run steps.
- [ ] One-page design note completed.
- [ ] 3–4 minute demo evidence recorded.