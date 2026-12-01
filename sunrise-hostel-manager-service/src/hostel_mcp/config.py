"""Environment-backed configuration for the hostel MCP service."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATA_DIR = PROJECT_ROOT / "mock-data" / "hostel"


@dataclass(frozen=True)
class Settings:
    jwt_secret: str
    data_dir: Path = DEFAULT_DATA_DIR
    host: str = "127.0.0.1"
    port: int = 9001

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(PROJECT_ROOT / ".env")
        secret = os.getenv("HOSTEL_MCP_SECRET", "").strip()
        if len(secret) < 32:
            raise RuntimeError("Set HOSTEL_MCP_SECRET to at least 32 characters in .env.")
        return cls(
            jwt_secret=secret,
            data_dir=Path(os.getenv("HOSTEL_DATA_DIR", str(DEFAULT_DATA_DIR))).expanduser(),
            host=os.getenv("HOSTEL_MCP_HOST", "127.0.0.1").strip(),
            port=int(os.getenv("HOSTEL_MCP_PORT", "9001")),
        )