"""Settings, read once from environment variables."""

import os
from dataclasses import dataclass
from pathlib import Path

from .backends import FREE_API, Backend, pick  # noqa: F401  (FREE_API re-exported)


def _env(name: str) -> str | None:
    """An env var, or None when it is unset, empty, or a plugin placeholder that
    was never filled in (Claude Code passes ${user_config.KEY} through as-is when
    the user leaves an optional setting blank on some versions)."""
    value = os.environ.get(name, "").strip()
    if not value or value.startswith("${"):
        return None
    return value


def _setting(name: str, option: str) -> str | None:
    """A user setting. As a Claude plugin the value arrives as
    CLAUDE_PLUGIN_OPTION_<KEY> (the name Anthropic's directory accepts), and it
    wins over the plain variable, which may simply be inherited from the shell.
    Run standalone, the plain variable (OXR_BASE_URL and so on) is used."""
    return _env(f"CLAUDE_PLUGIN_OPTION_{option}") or _env(name)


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
    backend: Backend
    base_url: str
    api_key: str
    mode: str  # "async" polls the task, "sync" waits on one long request
    timeout: float
    poll_interval: float
    cache_dir: Path
    wait: float = 60.0  # how long one parse_document call waits before returning "pending"

    @classmethod
    def from_env(cls) -> "Settings":
        mode = (_env("OXR_MODE") or "async").lower()
        if mode not in {"async", "sync"}:
            raise ValueError("OXR_MODE must be 'async' or 'sync'")

        cache = _env("OXR_CACHE_DIR") or Path.home() / ".cache" / "poneglyph"
        somark_key = _setting("SOMARK_API_KEY", "SOMARK_API_KEY")
        backend, base_url = pick(_setting("OXR_BASE_URL", "OXR_BASE_URL"), somark_key, _env("SOMARK_BASE_URL"))
        return cls(
            backend=backend,
            base_url=base_url.rstrip("/"),
            # The free API and a local OXR server accept any key.
            api_key=somark_key or _setting("OXR_API_KEY", "OXR_API_KEY") or "dummy",
            mode=mode,
            timeout=_env_float("OXR_TIMEOUT", 600),
            # an explicit OXR_POLL_INTERVAL wins; otherwise respect the backend's minimum
            poll_interval=_env_float("OXR_POLL_INTERVAL", max(2, backend.min_poll_interval)),
            cache_dir=Path(cache).expanduser(),
            wait=_env_float("OXR_WAIT", 60),
        )
