"""Settings, read once from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

FREE_API = "https://free-oxr.somark.ai/api/v1"


def _env(name: str) -> str | None:
    """An env var, or None when it is unset, empty, or a plugin placeholder that
    was never filled in (Claude Code passes ${user_config.KEY} through as-is when
    the user leaves an optional setting blank on some versions)."""
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("${"):
        return None
    return value


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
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
        mode = (_env("OXR_MODE") or "async").lower()
        if mode not in {"async", "sync"}:
            raise ValueError("OXR_MODE must be 'async' or 'sync'")

        cache = _env("OXR_CACHE_DIR") or Path.home() / ".cache" / "poneglyph"
        return cls(
            base_url=(_env("OXR_BASE_URL") or FREE_API).rstrip("/"),
            # The free API and a local OXR server accept any key.
            api_key=_env("OXR_API_KEY") or "dummy",
            mode=mode,
            timeout=_env_float("OXR_TIMEOUT", 600),
            poll_interval=_env_float("OXR_POLL_INTERVAL", 2),
            cache_dir=Path(cache).expanduser(),
        )
