#!/usr/bin/env python3
"""Start, stop and inspect the local bridge.

Usage: python3 hive/lifecycle.py start|stop|restart|status
"""
import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hive.paths import BASE_URL, HOST, PORT, ROOT, VERSION, bridge_log, runtime_dir  # noqa: E402

SERVER = ROOT / "bridge" / "server.py"
LOG_LIMIT = 1_000_000
# Loopback requests must never go through a configured HTTP proxy.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BridgeError(RuntimeError):
    """A problem whose message can be shown to the user as it is."""


def probe(timeout=1.0):
    """Return the bridge's status document, or None when no bridge answers."""
    try:
        with _opener.open(BASE_URL + "/api/status?since=-1", timeout=timeout) as response:
            data = json.load(response)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return data if isinstance(data, dict) and "version" in data and "agents" in data else None


def _cmdline(pid):
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return []
    return [part.decode(errors="replace") for part in raw.split(b"\0") if part]


def alive(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


def listener_inode():
    """Socket inode of whatever listens on our port, or None."""
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            address, port = fields[1].rsplit(":", 1)
            if fields[3] == "0A" and int(port, 16) == PORT and \
                    address in ("0100007F", "00000000", "0" * 32, "0000000000000000FFFF00000100007F"):
                return fields[9]
    return None


def listener_pid():
    """PID that owns the listening socket (None if free or another user's)."""
    inode = listener_inode()
    if inode is None:
        return None
    wanted = f"socket:[{inode}]"
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            for descriptor in (entry / "fd").iterdir():
                if os.readlink(descriptor) == wanted:
                    return int(entry.name)
        except OSError:
            continue
    return None


def _is_bridge(pid):
    """True only for an AI HIVE bridge, from this or an older installation."""
    for part in _cmdline(pid)[1:]:
        if part.endswith("bridge/server.py"):
            script = Path(part)
            return probe() is not None or (script.parent.parent / "desktop.py").is_file()
    return False


@contextlib.contextmanager
def _exclusive():
    with open(runtime_dir() / "ai-hive-lifecycle.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _wait(condition, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return bool(condition())


def _stop():
    if listener_inode() is None:
        return False
    pid = listener_pid()
    if pid is None:
        raise BridgeError(f"{PORT} portunu başka bir kullanıcının süreci kullanıyor.")
    if not _is_bridge(pid):
        name = " ".join(_cmdline(pid))[:120] or "bilinmeyen süreç"
        raise BridgeError(
            f"{PORT} portunu AI HIVE olmayan bir program kullanıyor (PID {pid}: {name}). "
            "O programı kapatıp yeniden dene.")
    for number, seconds in ((signal.SIGTERM, 4), (signal.SIGKILL, 2)):
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, number)
        if _wait(lambda: not alive(pid), seconds):
            return True
    raise BridgeError(f"Eski Bridge süreci (PID {pid}) durdurulamadı.")


def _start():
    log_path = bridge_log()
    with contextlib.suppress(OSError):
        if log_path.stat().st_size > LOG_LIMIT:
            os.replace(log_path, log_path.with_suffix(".log.1"))
    with open(log_path, "ab") as log:
        os.chmod(log_path, 0o600)
        process = subprocess.Popen(
            [sys.executable, str(SERVER)], cwd=str(Path.home()), stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, start_new_session=True,
            env={**os.environ, "PYTHONUNBUFFERED": "1"})

    def ready():
        status = probe(0.5)
        return status is not None and status["version"] == VERSION

    if _wait(lambda: ready() or process.poll() is not None, 12) and process.poll() is None:
        return process.pid
    if process.poll() is None:
        process.terminate()
    raise BridgeError(f"Bridge başlatılamadı. Ayrıntı için log dosyasına bak: {log_path}")


def ensure():
    """Make sure exactly one current bridge runs. Returns True if it started one."""
    with _exclusive():
        status = probe()
        if status is not None and status["version"] == VERSION:
            return False
        _stop()
        _start()
        return True


def stop():
    with _exclusive():
        return _stop()


def restart():
    with _exclusive():
        _stop()
        return _start()


def main(argv):
    action = argv[0] if len(argv) == 1 else ""
    try:
        if action == "start":
            started = ensure()
            print(f"AI HIVE Bridge {VERSION} " + ("başlatıldı." if started else "zaten çalışıyor."))
        elif action == "stop":
            print("AI HIVE Bridge durduruldu." if stop() else "AI HIVE Bridge zaten kapalı.")
        elif action == "restart":
            print(f"AI HIVE Bridge {VERSION} yeniden başlatıldı (PID {restart()}).")
        elif action == "status":
            status = probe()
            if status is None:
                print(f"AI HIVE Bridge çalışmıyor ({HOST}:{PORT}).")
                return 1
            print(f"AI HIVE Bridge {status['version']} çalışıyor (PID {listener_pid()}), "
                  f"{len(status['agents'])} AI oturumu.")
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except BridgeError as error:
        print(f"HATA: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
