from poneglyph.config import FREE_API, Settings


def test_blank_and_unfilled_plugin_settings_fall_back_to_defaults(monkeypatch, tmp_path):
    # Claude Code fills ${user_config.KEY}; an unset optional value can arrive empty or as-is.
    monkeypatch.setenv("OXR_BASE_URL", "${user_config.oxr_base_url}")
    monkeypatch.setenv("OXR_API_KEY", "")
    monkeypatch.setenv("OXR_CACHE_DIR", str(tmp_path))
    s = Settings.from_env()
    assert s.base_url == FREE_API and s.api_key == "dummy" and s.cache_dir == tmp_path


def test_plugin_settings_are_used_when_filled(monkeypatch):
    monkeypatch.setenv("OXR_BASE_URL", "http://localhost:8000/v1/")
    monkeypatch.setenv("OXR_API_KEY", "secret-key")
    s = Settings.from_env()
    assert s.base_url == "http://localhost:8000/v1" and s.api_key == "secret-key"
