# Sunrise Hostel MCP Service

The authenticated streamable-HTTP MCP server exposes four tools: `get_my_booking`,
`request_booking_action`, `get_kitchen_status`, and `place_kitchen_order`.

Run from the standalone project root after `uv sync` and setting `HOSTEL_MCP_SECRET`
in `.env`:

```powershell
uv run --directory sunrise-hostel-manager-service python -m hostel_mcp
```

The default endpoint is `http://127.0.0.1:9001/mcp`. Guest ID and room are read
from the signed app token, never from tool arguments.
