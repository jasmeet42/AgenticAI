"""Local authenticated MCP fixture used by integration tests."""

from __future__ import annotations

import socket
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
import uvicorn

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "agent-system"))
sys.path.insert(0, str(PROJECT_ROOT / "sunrise-hostel-manager-service" / "src"))

from config import Settings as AppSettings  # noqa: E402
from hostel_mcp.config import Settings as ServiceSettings  # noqa: E402
from hostel_mcp.repository import HostelRepository  # noqa: E402
from hostel_mcp.server import create_app  # noqa: E402

SECRET = "sunrise-hostel-test-secret-32-characters"
DATA_DIR = PROJECT_ROOT / "mock-data" / "hostel"


@dataclass
class RunningHostelService:
    settings: AppSettings
    repository: HostelRepository
    server: uvicorn.Server
    thread: threading.Thread

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.fixture
def hostel_service(tmp_path: Path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    repository = HostelRepository(
        DATA_DIR, clock=lambda: datetime(2026, 11, 29, 9, 0)
    )
    service_settings = ServiceSettings(
        jwt_secret=SECRET,
        data_dir=DATA_DIR,
        host="127.0.0.1",
        port=port,
    )
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(service_settings, repository),
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    app_settings = AppSettings(
        guest_id="G305",
        room="305",
        model_name="test-model",
        max_model_calls=5,
        max_tool_calls=1,
        max_specialist_calls=1,
        mcp_url=f"http://127.0.0.1:{port}/mcp",
        mcp_secret=SECRET,
        approval_tools=("request_booking_action", "place_kitchen_order"),
    )
    running = RunningHostelService(app_settings, repository, server, thread)
    try:
        yield running
    finally:
        running.stop()


@pytest.fixture
def data_dir() -> Path:
    return DATA_DIR