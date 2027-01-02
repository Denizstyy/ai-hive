"""Processes, installation, update, connector files and the window.

Everything runs in a temporary home folder and on a free port.
"""
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import updater  # noqa: E402
from hive.sites import SITES  # noqa: E402

VERSION = (ROOT / "VERSION").read_text().strip()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class SystemCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.port = free_port()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("XDG_")}
        self.env.update(HOME=str(self.home), AI_HIVE_PORT=str(self.port), AI_HIVE_PYTHON=sys.executable,
                        AI_HIVE_ALLOW_ROOT="1")
        self.addCleanup(self.bridge, "stop")
        self.installed = self.home / ".local/share/ai-hive"

    def run_command(self, *command, **options):
        return subprocess.run([str(part) for part in command], capture_output=True, text=True, timeout=60,
                              env={**self.env, **options.pop("env", {})}, **options)

    def bridge(self, action, root=ROOT):
        return self.run_command(sys.executable, root / "hive/lifecycle.py", action)

    def pid(self):
        match = re.search(r"PID (\d+)", self.bridge("status").stdout)
        return int(match[1]) if match else None


class LifecycleTests(SystemCase):
    def test_start_restart_stop(self):
        self.assertIn("başlatıldı", self.bridge("start").stdout)
        first = self.pid()
        self.assertIn("zaten çalışıyor", self.bridge("start").stdout)
        self.assertEqual(self.pid(), first)
        pid_path = self.home / ".local/state/ai-hive/ai-hive-bridge.pid"
        self.assertEqual(int(pid_path.read_text()), first)
        self.assertEqual(self.bridge("restart").returncode, 0)
        self.assertNotEqual(self.pid(), first)
        self.assertEqual(self.bridge("stop").returncode, 0)
        self.assertIsNone(self.pid())
        self.assertFalse(pid_path.exists())

    def test_simultaneous_starts_make_one_bridge(self):
        command = [sys.executable, str(ROOT / "hive/lifecycle.py"), "start"]
        runs = [subprocess.Popen(command, env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(4)]
        output = [run.communicate(timeout=30)[0] for run in runs]
        self.assertEqual(sum("başlatıldı" in text for text in output), 1, output)
        self.assertEqual([run.returncode for run in runs], [0] * 4)

    def test_second_server_process_gives_up(self):
        self.bridge("start")
        result = self.run_command(sys.executable, ROOT / "bridge/server.py")
        self.assertEqual(result.returncode, 3)

    def test_older_bridge_without_pid_file_is_replaced(self):
        old = self.home / "old"
        shutil.copytree(ROOT, old, ignore=shutil.ignore_patterns(".git"))
        (old / "VERSION").write_text("1.8.1\n")
        self.bridge("start", old)
        (self.home / ".local/state/ai-hive/ai-hive-bridge.pid").unlink()
        self.assertIn("başlatıldı", self.bridge("start").stdout)
        self.assertIn(f"Bridge {VERSION} ", self.bridge("status").stdout)

    def test_stale_pid_file_kills_nobody(self):
        sleeper = subprocess.Popen(["sleep", "30"])
        self.addCleanup(sleeper.wait)
        self.addCleanup(sleeper.kill)
        state = self.home / ".local/state/ai-hive"
        state.mkdir(parents=True)
        (state / "ai-hive-bridge.pid").write_text(str(sleeper.pid))
        self.bridge("start")
        self.bridge("stop")
        self.assertIsNone(sleeper.poll())

    def test_foreign_program_on_the_port_is_left_alone(self):
        other = subprocess.Popen([sys.executable, "-m", "http.server", str(self.port), "--bind", "127.0.0.1"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.home)
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        for _ in range(50):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", self.port)) == 0:
                    break
            time.sleep(0.1)
        result = self.bridge("start")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"PID {other.pid}", result.stderr)
        self.assertIsNone(other.poll())


class InstallTests(SystemCase):
    def install(self, source=ROOT, **env):
        return self.run_command("bash", ROOT / "install.sh", env={"AI_HIVE_SOURCE": str(source), **env})

    def changed_source(self, version, **files):
        source = self.home / f"source-{version}"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        (source / "VERSION").write_text(version + "\n")
        for name, text in files.items():
            (source / name.replace("__", "/")).with_suffix(".py").write_text(text)
        return source

    def test_install_reinstall_and_uninstall(self):
        for _ in range(2):
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"AI HIVE {VERSION} kuruldu", result.stdout)
        self.assertIsNotNone(self.pid())
        entry = (self.home / ".local/share/applications/ai-hive.desktop").read_text()
        self.assertIn(f'Exec="{self.home}/.local/bin/ai-hive"', entry)
        self.assertTrue((self.home / ".local/share/icons/hicolor/512x512/apps/ai-hive.png").is_file())
        launcher = self.home / ".local/bin/ai-hive"
        self.assertEqual(self.run_command(launcher, "--version").stdout.strip(), VERSION)
        connector = self.home / "AI-HIVE-Firefox"
        self.assertEqual(sorted(p.name for p in connector.iterdir()),
                         ["background.js", "bridge-token.json", "content.js", "manifest.json"])
        (connector / "mine.txt").write_text("x")
        result = self.run_command(launcher, "uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.pid())
        self.assertFalse(self.installed.exists() or launcher.exists())
        self.assertEqual([p.name for p in connector.iterdir()], ["mine.txt"])
        self.assertTrue((self.home / ".local/state/ai-hive/settings.json").exists()
                        or (self.home / ".local/state/ai-hive/bridge-secret.json").exists())

    def test_missing_tkinter_changes_nothing(self):
        fake = self.home / "python"
        fake.write_text(f'#!/bin/bash\n[[ "$*" == *"import tkinter"* ]] && exit 1\nexec "{sys.executable}" "$@"\n')
        fake.chmod(0o755)
        result = self.install(AI_HIVE_PYTHON=str(fake))
        self.assertEqual(result.returncode, 1)
        self.assertIn("sudo apt install python3-tk", result.stderr)
        self.assertFalse(self.installed.exists())

    def test_broken_versions_leave_the_old_one_working(self):
        self.assertEqual(self.install().returncode, 0)
        secret = self.home / ".local/state/ai-hive/bridge-secret.json"
        before = secret.read_text()
        for version, files in (("9.0.0", {"desktop": "def broken(:\n"}),
                               ("9.0.1", {"bridge__server": "raise SystemExit(1)\n"})):
            result = self.install(self.changed_source(version, **files))
            self.assertEqual(result.returncode, 1, version)
            self.assertIn("HATA", result.stderr)
            self.assertEqual((self.installed / "VERSION").read_text().strip(), VERSION)
            self.assertIn(f"Bridge {VERSION} ", self.bridge("status").stdout)
        self.assertEqual(secret.read_text(), before)

    def test_update_keeps_user_data(self):
        self.install()
        secret = self.home / ".local/state/ai-hive/bridge-secret.json"
        before = secret.read_text()
        self.assertEqual(self.install(self.changed_source("9.9.9")).returncode, 0)
        self.assertEqual((self.installed / "VERSION").read_text().strip(), "9.9.9")
        self.assertEqual(secret.read_text(), before)

    def test_interrupted_swap_is_repaired(self):
        self.install()
        self.installed.rename(self.installed.with_name("ai-hive.previous"))
        broken = self.changed_source("9.0.0", desktop="def broken(:\n")
        self.assertEqual(self.install(broken).returncode, 1)
        self.assertEqual((self.installed / "VERSION").read_text().strip(), VERSION)

    def test_foreign_connector_folder_is_not_touched(self):
        folder = self.home / "AI-HIVE-Firefox"
        folder.mkdir()
        (folder / "notes.txt").write_text("mine")
        result = self.install()
        self.assertEqual(result.returncode, 0)
        self.assertIn("UYARI", result.stderr)
        self.assertEqual([p.name for p in folder.iterdir()], ["notes.txt"])

    def test_old_connector_copy_is_updated_and_backed_up(self):
        folder = self.home / "AI-HIVE-Firefox"
        shutil.copytree(ROOT / "firefox", folder)
        (folder / "content.js").write_text("// 1.8.0")
        self.install()
        self.assertEqual((folder / "content.js").read_text(), (ROOT / "firefox/content.js").read_text())
        backups = list((self.home / ".local/state/ai-hive/extension-backup").glob("*/content.js"))
        self.assertEqual([p.read_text() for p in backups], ["// 1.8.0"])


class ArchiveTests(unittest.TestCase):
    def archive(self, name, kind=tarfile.REGTYPE):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
            member = tarfile.TarInfo(name)
            member.type, member.linkname = kind, "/etc/passwd"
            bundle.addfile(member)
        return buffer.getvalue()

    def test_dangerous_members_are_rejected(self):
        for archive in (self.archive("../evil"), self.archive("/evil"), self.archive("a/link", tarfile.SYMTYPE)):
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(RuntimeError):
                updater.extract(archive, folder)


class ConsistencyTests(unittest.TestCase):
    def test_versions_match(self):
        manifest = json.loads((ROOT / "firefox/manifest.json").read_text())
        self.assertEqual(manifest["version"], VERSION)
        self.assertIn(VERSION, (ROOT / "README.md").read_text())

    def test_manifest_files_exist(self):
        manifest = json.loads((ROOT / "firefox/manifest.json").read_text())
        names = manifest["background"]["scripts"] + manifest["content_scripts"][0]["js"]
        self.assertTrue(all((ROOT / "firefox" / name).is_file() for name in names))
        pages = " ".join(manifest["content_scripts"][0]["matches"])
        connector = (ROOT / "firefox/content.js").read_text()
        for site, (address, _, _) in SITES.items():
            host = address.split("/")[2]
            self.assertIn(f"https://{host}/*", pages)
            self.assertIn(f'"{host.removeprefix("www.")}": "{site}"', connector)
        # Firefox ignores host permissions that name a port.
        self.assertIn("http://127.0.0.1/*", manifest["permissions"])

    def test_failed_window_calls_are_not_used_again(self):
        source = (ROOT / "desktop.py").read_text()
        self.assertNotRegex(source, r"""tk\.call\(['"]wm['"],\s*['"]class|\.wm_class\(""")


@unittest.skipUnless(os.environ.get("DISPLAY"), "a display is needed (use xvfb-run)")
class WindowTests(SystemCase):
    def test_self_test_passes(self):
        result = self.run_command("bash", ROOT / "run.sh", "--test")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_project_page_follows_the_team(self):
        script = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/bridge"]
import desktop, server
hub, root = server.Hub(), desktop.create_root()
app = desktop.HiveApp(root, manage_bridge=False)
app.bridge_busy = True      # no bridge is running: keep what the test shows
def show():
    app._received(hub.status())
    root.update()
for aid, site in zip("abcd", ("ChatGPT", "Claude", "Kimi", "Grok")):
    hub.register({"id": aid, "site": site})
app.show_page("project"); show()
assert app.team == {"planner": ["a"], "designer": [], "coder": ["b"]}, app.team
app.assign("designer", "c"); app.assign("coder", "d")
hub.start_project({"goal": "x", **app.team}); show()
assert app.project_run.winfo_manager() and not app.project_setup.winfo_manager()
turn = hub.poll("a")["messages"][0]["turn_id"]
hub.response({"id": "a", "site": "ChatGPT", "text": "BÖLÜM 1: Bir", "turn_id": turn}); show()
assert "Kimi" in app.project_info["text"] and "1. Bir" in str([w["text"] for w in app.section_bar.winfo_children() if w.winfo_class() == "Label"])
hub.control_project({"action": "stop"}); show(); app.new_project()
assert app.project_setup.winfo_manager()
"""
        result = self.run_command(sys.executable, "-c", script, str(ROOT))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_open_second_start_and_close(self):
        app = subprocess.Popen(["bash", str(ROOT / "run.sh")], env=self.env)
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        for _ in range(60):
            if self.pid():
                break
            time.sleep(0.2)
        self.assertIsNotNone(self.pid())
        second = self.run_command("bash", ROOT / "run.sh")
        self.assertEqual(second.returncode, 0)
        self.assertIn("zaten açık", second.stdout)
        time.sleep(1)
        app.send_signal(signal.SIGTERM)
        self.assertEqual(app.wait(timeout=15), 0)
        self.assertIsNone(self.pid(), "the app stops the bridge that it started")
        self.assertNotIn("Traceback", (self.home / ".cache/ai-hive/app.log").read_text())


if __name__ == "__main__":
    unittest.main()
