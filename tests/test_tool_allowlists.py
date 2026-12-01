import pytest
from langchain_core.tools import StructuredTool

from agents.booking_agent import BOOKING_TOOL_NAMES, build_booking_agent
from agents.kitchen_agent import KITCHEN_TOOL_NAMES, build_kitchen_agent
from agents.agent import select_tools


def tool(name):
    return StructuredTool.from_function(lambda: "ok", name=name, description=name)


def settings():
    from config import Settings

    return Settings(
        guest_id="G305",
        room="305",
        model_name="test",
        max_model_calls=4,
        max_tool_calls=1,
        max_specialist_calls=1,
        mcp_url="http://localhost/mcp",
        mcp_secret="x" * 32,
        approval_tools=("request_booking_action", "place_kitchen_order"),
    )


def test_specialists_receive_only_their_own_tools():
    tools = [tool(name) for name in (*BOOKING_TOOL_NAMES, *KITCHEN_TOOL_NAMES)]
    booking = select_tools(tools, BOOKING_TOOL_NAMES)
    kitchen = select_tools(tools, KITCHEN_TOOL_NAMES)
    assert {item.name for item in booking} == set(BOOKING_TOOL_NAMES)
    assert {item.name for item in kitchen} == set(KITCHEN_TOOL_NAMES)


def test_booking_rejects_a_kitchen_tool():
    with pytest.raises(ValueError, match="Booking specialist cannot use"):
        build_booking_agent(
            object(),
            [tool("get_my_booking"), tool("place_kitchen_order")],
            settings(),
            "2026-11-29",
        )


def test_kitchen_rejects_a_booking_tool():
    with pytest.raises(ValueError, match="Kitchen specialist cannot use"):
        build_kitchen_agent(
            object(),
            [tool("get_kitchen_status"), tool("get_my_booking")],
            settings(),
            "2026-11-29",
        )