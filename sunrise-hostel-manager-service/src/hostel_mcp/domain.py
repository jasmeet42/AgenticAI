"""Typed domain contracts for hostel guests, bookings, and kitchen orders."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BookingStatus = Literal["booked", "checked-in", "checked-out"]
BookingAction = Literal["check_in", "check_out"]
Meal = Literal["breakfast", "lunch", "dinner"]


class GuestBooking(BaseModel):
	model_config = ConfigDict(extra="forbid")

	id: str
	name: str
	room: str
	check_in_date: date
	checkout_date: date
	status: BookingStatus


class OrderLine(BaseModel):
	model_config = ConfigDict(extra="forbid")

	item_id: str
	quantity: int = Field(ge=1, le=20)
