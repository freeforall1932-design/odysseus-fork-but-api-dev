"""Port-default consistency across the repo.

Native installs bind 7011 everywhere; Docker ships the app on internal 7000 and
publishes APP_PORT (default 7011) on the host. Two drifts caused real bugs:

* The OAuth redirect fallback (`src/mcp_oauth.py`) pointed at 7000, so a fresh
  native install produced an OAuth callback URL nothing answered on.
* Docs and launchers told users to open 7000, which macOS AirPlay holds and
  which is not the native bind either.

These checks pin every place that names the default without starting the app.
Any change to the native default port must update all of them together.
"""
from pathlib import Path
import re

REPO_ROOT = Path(__file__).resolve().parents[1]


def _read(rel):
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_app_cli_default_is_7011():
    assert 'os.getenv("APP_PORT", "7011")' in _read("src/app_cli.py")


def test_launcher_default_is_7011():
    assert 'int(os.getenv("APP_PORT", "7011"))' in _read("launcher.py")


def test_mcp_oauth_fallback_is_7011():
    assert "7011" in _read("src/mcp_oauth.py")
    assert "'7000'" not in _read("src/mcp_oauth.py")


def test_companion_pairing_default_is_7011():
    text = _read("companion/pairing.py")
    assert 'int(os.environ.get("APP_PORT", "7011"))' in text
    assert "return 7011" in text


def test_docker_compose_publishes_and_passes_7011():
    text = _read("docker-compose.yml")
    assert "${APP_PORT:-7011}:7000" in text          # host publish mapping
    assert "APP_PORT=${APP_PORT:-7011}" in text      # passthrough for browser-facing URLs


def test_windows_launcher_default_is_7011():
    assert "[int]$Port = 7011," in _read("launch-windows.ps1")


def test_env_example_documents_7011():
    assert "# APP_PORT=7011" in _read(".env.example")


def test_native_docs_use_the_one_command_path():
    setup = _read("website/setup.md")
    assert "./install.sh" in setup                      # the beginner path exists
    contributing = _read("CONTRIBUTING.md")
    assert "python app.py" in contributing
    assert "port 7000" not in contributing              # stale native hint is gone


def test_no_native_doc_points_at_7000():
    allow = ("container", "airplay", "7860", "launch-windows", "hardcode")
    for rel in ("website/setup.md", "README.md", "CONTRIBUTING.md"):
        text = _read(rel)
        # Judge paragraphs, not wrapped lines: doc facts about AirPlay/Docker
        # span multiple lines.
        for paragraph in text.split("\n\n"):
            if "7000" not in paragraph:
                continue
            lowered = paragraph.lower()
            assert any(token in lowered for token in allow), (
                f"{rel}: stale 7000 reference: {paragraph.strip()[:200]}"
            )


def test_sw_cache_name_bumped():
    match = re.search(r"CACHE_NAME = 'odysseus-v(\d+)-", _read("static/sw.js"))
    assert match, "CACHE_NAME missing or malformed"
    assert int(match.group(1)) >= 1228
