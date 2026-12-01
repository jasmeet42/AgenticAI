"""Read hostel JSON fixtures and enforce booking and kitchen rules."""

from __future__ import annotations

import json
import threading
from datetime import datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Callable
from uuid import uuid4

from .domain import BookingAction, GuestBooking, OrderLine

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATA_DIR = PROJECT_ROOT / "mock-data" / "hostel"


class HostelServiceError(ValueError):
	"""A business-rule rejection that can be reported to the guest."""


class HostelRepository:
	def __init__(
		self,
		data_dir: Path | str = DEFAULT_DATA_DIR,
		*,
		clock: Callable[[], datetime] = datetime.now,
	) -> None:
		self.data_dir = Path(data_dir)
		self._clock = clock
		self._lock = threading.RLock()
		self._bookings = {
			guest["id"]: GuestBooking.model_validate(guest).model_dump(mode="json")
			for guest in self._read_json("guests.json")
		}
		self._menu = {item["id"]: item for item in self._read_json("menu.json")}
		self._hours = self._read_json("kitchen_hours.json")
		self._processed: dict[str, dict] = {}
		self._orders: list[dict] = []
		self._booking_actions: list[dict] = []

	def _read_json(self, filename: str):
		with (self.data_dir / filename).open(encoding="utf-8") as source:
			return json.load(source)

	def _booking_for(self, guest_id: str, room: str) -> dict:
		booking = self._bookings.get(guest_id)
		if booking is None or booking["room"] != str(room):
			raise HostelServiceError("No booking was found for this signed-in guest and room.")
		return booking

	def get_my_booking(self, guest_id: str, room: str) -> dict:
		with self._lock:
			return dict(self._booking_for(guest_id, room))

	def request_booking_action(
		self,
		guest_id: str,
		room: str,
		action: BookingAction,
		action_date: str,
		action_time: str,
		idempotency_key: str = "",
	) -> dict:
		with self._lock:
			if idempotency_key and idempotency_key in self._processed:
				return dict(self._processed[idempotency_key])
			booking = self._booking_for(guest_id, room)
			current_date = self._clock().date()
			try:
				requested_date = datetime.strptime(action_date, "%Y-%m-%d").date()
				requested_time = datetime.strptime(action_time, "%H:%M").time()
			except ValueError as exc:
				raise HostelServiceError("Use a valid date (YYYY-MM-DD) and time (HH:MM).") from exc

			if action == "check_in":
				if booking["status"] != "booked":
					raise HostelServiceError("Check-in is only available for a booked reservation.")
				if requested_date != datetime.fromisoformat(booking["check_in_date"]).date():
					raise HostelServiceError("The requested check-in date does not match the booking.")
				if current_date < requested_date:
					raise HostelServiceError("Check-in is not available before the booking's arrival date.")
			else:
				if booking["status"] != "checked-in":
					raise HostelServiceError("Checkout is only available for a checked-in guest.")
				if requested_date != datetime.fromisoformat(booking["checkout_date"]).date():
					raise HostelServiceError("The requested checkout date does not match the booking.")
				if requested_time >= time(11, 0):
					raise HostelServiceError("Checkout time must be before 11:00 AM.")

			result = {
				"confirmed": True,
				"guest_id": guest_id,
				"room": str(room),
				"action": action,
				"date": action_date,
				"time": action_time,
				"message": f"{action.replace('_', ' ').title()} request confirmed for room {room} on {action_date} at {action_time}.",
			}
			self._booking_actions.append(result)
			if idempotency_key:
				self._processed[idempotency_key] = result
			return dict(result)

	def _meal_status(self, now: datetime) -> dict[str, dict]:
		current_time = now.time()
		statuses = {}
		for meal, interval in self._hours.items():
			opens = datetime.strptime(interval["opens"], "%H:%M").time()
			closes = datetime.strptime(interval["closes"], "%H:%M").time()
			statuses[meal] = {
				"opens": interval["opens"],
				"closes": interval["closes"],
				"is_open": opens <= current_time < closes,
			}
		return statuses

	def get_kitchen_status(self) -> dict:
		with self._lock:
			now = self._clock()
			meals = self._meal_status(now)
			return {
				"checked_at": now.isoformat(timespec="minutes"),
				"is_open": any(meal["is_open"] for meal in meals.values()),
				"meals": meals,
				"menu": [dict(item) for item in self._menu.values()],
			}

	def place_order(
		self,
		guest_id: str,
		room: str,
		items: list[OrderLine],
		idempotency_key: str = "",
	) -> dict:
		with self._lock:
			if idempotency_key and idempotency_key in self._processed:
				return dict(self._processed[idempotency_key])
			self._booking_for(guest_id, room)
			now = self._clock()
			if not any(meal["is_open"] for meal in self._meal_status(now).values()):
				raise HostelServiceError("The kitchen is closed right now; no order was placed.")
			if not items:
				raise HostelServiceError("Add at least one menu item to the order.")

			requested: dict[str, int] = {}
			for line in items:
				requested[line.item_id] = requested.get(line.item_id, 0) + line.quantity
			for item_id, quantity in requested.items():
				item = self._menu.get(item_id)
				if item is None:
					raise HostelServiceError(f"Menu item '{item_id}' was not found.")
				if item["stock"] < quantity:
					raise HostelServiceError(
						f"{item['name']} is out of stock (available: {item['stock']}); no order was placed."
					)

			lines = []
			total = Decimal("0.00")
			for item_id, quantity in requested.items():
				item = self._menu[item_id]
				item["stock"] -= quantity
				line_total = Decimal(str(item["price"])) * quantity
				total += line_total
				lines.append({
					"item_id": item_id,
					"name": item["name"],
					"quantity": quantity,
					"unit_price": item["price"],
					"allergens": list(item["allergens"]),
					"line_total": str(line_total.quantize(Decimal("0.01"))),
				})
			order = {
				"order_id": str(uuid4()),
				"guest_id": guest_id,
				"room": str(room),
				"items": lines,
				"total": str(total.quantize(Decimal("0.01"))),
				"status": "placed",
				"placed_at": now.isoformat(timespec="minutes"),
			}
			self._orders.append(order)
			if idempotency_key:
				self._processed[idempotency_key] = order
			return dict(order)

	@property
	def orders(self) -> list[dict]:
		return [dict(order) for order in self._orders]

	@property
	def booking_actions(self) -> list[dict]:
		return [dict(action) for action in self._booking_actions]
