from agents.agent import ALL_TOOL_NAMES
from tools.mcp_client import load_hostel_tools


def test_specialists_discover_exactly_four_tools_from_mcp(hostel_service):
    tools = load_hostel_tools(
        hostel_service.settings.mcp_url, hostel_service.settings.mcp_secret
    )
    assert {tool.name for tool in tools} == ALL_TOOL_NAMES
    for tool in tools:
        assert not {"guest_id", "room"} & set(tool.args)


def test_service_rejects_requests_without_a_signed_session(hostel_service):
    import httpx

    response = httpx.get(hostel_service.settings.mcp_url)
    assert response.status_code == 401