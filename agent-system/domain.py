"""Trusted runtime context shared with the orchestrator and specialists."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class HostelContext:
	"""Identity supplied by the app; never accepted as a model-generated argument."""

	guest_id: str
	room: str
	trace: list[dict[str, Any]] = field(default_factory=list, repr=False, compare=False)
