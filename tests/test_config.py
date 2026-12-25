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


def test_plugin_option_names_win_over_inherited_shell_variables(monkeypatch):
    # Claude Code passes plugin settings as CLAUDE_PLUGIN_OPTION_<KEY>; a plain
    # OXR_BASE_URL may just be inherited from the user's shell.
    monkeypatch.setenv("OXR_BASE_URL", "http://from-the-shell:8000/v1")
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_OXR_BASE_URL", "http://from-the-plugin:8000/v1")
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_OXR_API_KEY", "plugin-key")
    monkeypatch.delenv("SOMARK_API_KEY", raising=False)
    monkeypatch.delenv("CLAUDE_PLUGIN_OPTION_SOMARK_API_KEY", raising=False)
    s = Settings.from_env()
    assert s.base_url == "http://from-the-plugin:8000/v1" and s.api_key == "plugin-key"


def test_unset_plugin_options_fall_back_to_defaults(monkeypatch):
    for key in ("OXR_BASE_URL", "OXR_API_KEY", "SOMARK_API_KEY"):
        monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv(f"CLAUDE_PLUGIN_OPTION_{key}", "")  # blank setting
    s = Settings.from_env()
    assert s.base_url == FREE_API and s.api_key == "dummy"


def test_somark_key_as_plugin_option(monkeypatch):
    monkeypatch.delenv("SOMARK_API_KEY", raising=False)
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_SOMARK_API_KEY", "sk-plugin")
    s = Settings.from_env()
    assert s.backend.kind == "somark" and s.api_key == "sk-plugin"
