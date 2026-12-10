"""Settings, read once from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

FREE_API = "https://free-oxr.somark.ai/api/v1"


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None


@dataclass(frozen=True)
class Settings:
    base_url: str
    api_key: str
    mode: str  # "async" polls the task, "sync" waits on one long request
    timeout: float
    poll_interval: float
    cache_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        mode = os.environ.get("OXR_MODE", "async").lower()
        if mode not in {"async", "sync"}:
            raise ValueError("OXR_MODE must be 'async' or 'sync'")

        cache = os.environ.get("OXR_CACHE_DIR") or Path.home() / ".cache" / "oxr-mcp"
        return cls(
            base_url=os.environ.get("OXR_BASE_URL", FREE_API).rstrip("/"),
            # The free API and a local OXR server accept any key.
            api_key=os.environ.get("OXR_API_KEY", "dummy"),
            mode=mode,
            timeout=_env_float("OXR_TIMEOUT", 600),
            poll_interval=_env_float("OXR_POLL_INTERVAL", 2),
            cache_dir=Path(cache).expanduser(),
        )
