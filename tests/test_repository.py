from datetime import datetime

import pytest

from hostel_mcp.domain import OrderLine
from hostel_mcp.repository import HostelRepository, HostelServiceError


def repo(data_dir, hour=9):
    return HostelRepository(
        data_dir, clock=lambda: datetime(2026, 11, 29, hour, 0)
    )


def test_guest_can_only_read_own_booking(data_dir):
    booking = repo(data_dir).get_my_booking("G305", "305")
    assert booking["room"] == "305"
    assert booking["checkout_date"] == "2026-11-30"

    with pytest.raises(HostelServiceError, match="No booking was found"):
        repo(data_dir).get_my_booking("G305", "204")


def test_booking_actions_must_fit_status_dates_and_time(data_dir):
    repository = repo(data_dir)
    checkout = repository.request_booking_action(
        "G305", "305", "check_out", "2026-11-30", "07:00"
    )
    assert checkout["confirmed"]

    with pytest.raises(HostelServiceError, match="not available before"):
        repository.request_booking_action(
            "G204", "204", "check_in", "2026-11-30", "15:00"
        )
    with pytest.raises(HostelServiceError, match="before 11:00"):
        repository.request_booking_action(
            "G305", "305", "check_out", "2026-11-30", "11:00"
        )


def test_closed_kitchen_and_zero_stock_are_clear_errors(data_dir):
    closed = repo(data_dir, hour=11)
    assert not closed.get_kitchen_status()["is_open"]
    with pytest.raises(HostelServiceError, match="kitchen is closed"):
        closed.place_order("G305", "305", [OrderLine(item_id="coffee", quantity=1)])

    opened = repo(data_dir)
    with pytest.raises(HostelServiceError, match="out of stock"):
        opened.place_order("G305", "305", [OrderLine(item_id="tomato-soup", quantity=1)])


def test_order_validation_is_atomic_and_scoped_to_trusted_room(data_dir):
    repository = repo(data_dir)
    with pytest.raises(HostelServiceError, match="out of stock"):
        repository.place_order(
            "G305",
            "305",
            [
                OrderLine(item_id="veg-sandwich", quantity=1),
                OrderLine(item_id="tomato-soup", quantity=1),
            ],
        )
    assert repository.get_kitchen_status()["menu"][0]["stock"] == 12

    order = repository.place_order(
        "G305",
        "305",
        [OrderLine(item_id="veg-sandwich", quantity=1), OrderLine(item_id="coffee", quantity=1)],
    )
    assert order["room"] == "305"
    assert order["total"] == "11.50"


def test_idempotency_key_does_not_duplicate_a_write(data_dir):
    repository = repo(data_dir)
    first = repository.place_order(
        "G305", "305", [OrderLine(item_id="coffee", quantity=1)], "call-1"
    )
    second = repository.place_order(
        "G305", "305", [OrderLine(item_id="coffee", quantity=1)], "call-1"
    )
    assert first == second
    assert len(repository.orders) == 1