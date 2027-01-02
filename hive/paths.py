"""Locations and the single source of truth for the version number.

User data lives outside the installation directory, so installing, updating
or rolling back the application never touches it.
"""
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
PORT = int(os.environ.get("AI_HIVE_PORT", "8765"))
BASE_URL = f"http://{HOST}:{PORT}"
EXTENSION_ID = "aihive-connector@local.ai"
REPO = os.environ.get("AI_HIVE_REPO", "Denizstyy/ai-hive")
BRANCH = os.environ.get("AI_HIVE_BRANCH", "main")


def _read_version():
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


VERSION = _read_version()


def _xdg(variable, default):
    value = os.environ.get(variable, "")
    return Path(value) if os.path.isabs(value) else Path.home() / default


def install_dir():
    return _xdg("XDG_DATA_HOME", ".local/share") / "ai-hive"


def state_dir():
    path = _xdg("XDG_STATE_HOME", ".local/state") / "ai-hive"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def cache_dir():
    path = _xdg("XDG_CACHE_HOME", ".cache") / "ai-hive"
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def runtime_dir():
    """Per-user runtime directory; never the world-writable /tmp."""
    value = os.environ.get("XDG_RUNTIME_DIR", "")
    return Path(value) if value and os.path.isdir(value) else state_dir()


def pid_file():
    return runtime_dir() / "ai-hive-bridge.pid"


def bridge_log():
    return cache_dir() / "bridge.log"


def extension_dir():
    """A visible folder: the Firefox snap cannot read hidden home folders."""
    value = os.environ.get("AI_HIVE_EXTENSION_DIR", "")
    return Path(value) if value else Path.home() / "AI-HIVE-Firefox"


def write_private(path, text):
    """Atomically write a file that only the current user can read."""
    path = Path(path)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def version_key(value):
    try:
        return tuple(int(part) for part in str(value).strip().split("."))
    except ValueError:
        return (0,)
