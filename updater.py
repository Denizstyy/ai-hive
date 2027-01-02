#!/usr/bin/env python3
"""Install, update and remove AI HIVE.

    python3 updater.py                 update from GitHub if there is a newer version
    python3 updater.py --check         only report the versions
    python3 updater.py --install DIR   install the source tree in DIR

A new version is prepared and checked in a separate folder and then swapped in
with a rename. If anything fails, the version that was working stays or returns.
"""
import contextlib
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hive.paths import BRANCH, REPO, install_dir, runtime_dir, version_key  # noqa: E402

VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/VERSION"
ARCHIVE_URL = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.tar.gz"
REQUIRED = ("VERSION", "desktop.py", "updater.py", "run.sh", "bridge/server.py", "hive/paths.py",
            "hive/lifecycle.py", "hive/extension.py", "firefox/manifest.json", "assets/icon.png",
            "linux/ai-hive.desktop")
MAX_ARCHIVE = 50_000_000


def fetch(url, timeout=25):
    request = urllib.request.Request(url, headers={"User-Agent": "AI-HIVE-Updater"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE:
        raise RuntimeError("İndirilen dosya beklenenden büyük")
    return data


def latest_version():
    value = fetch(VERSION_URL, 12).decode("utf-8", "replace").strip()
    if not re.fullmatch(r"\d+(\.\d+){1,3}", value):
        raise RuntimeError("GitHub geçerli bir sürüm numarası döndürmedi")
    return value


def read_version(folder):
    try:
        return (Path(folder) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def extract(archive, destination):
    """Unpack a release archive, refusing links and paths that leave the folder."""
    base = os.path.realpath(destination)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
        members = bundle.getmembers()
        for member in members:
            target = os.path.realpath(os.path.join(base, member.name))
            if not target.startswith(base + os.sep) or not (member.isfile() or member.isdir()):
                raise RuntimeError("Güvensiz arşiv içeriği reddedildi")
        options = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        bundle.extractall(base, members, **options)
    folders = [entry for entry in Path(base).iterdir() if entry.is_dir()]
    if len(folders) != 1:
        raise RuntimeError("Beklenmeyen arşiv yapısı")
    return folders[0]


def validate(folder):
    """Check a complete source tree before it may replace a working version."""
    folder = Path(folder)
    missing = [name for name in REQUIRED if not (folder / name).is_file()]
    if missing:
        raise RuntimeError("Eksik dosyalar: " + ", ".join(missing))
    for path in folder.rglob("*.py"):
        try:
            compile(path.read_bytes(), str(path.relative_to(folder)), "exec")
        except (SyntaxError, ValueError) as error:
            raise RuntimeError(f"Bozuk dosya: {path.relative_to(folder)}") from error
    json.loads((folder / "firefox/manifest.json").read_text(encoding="utf-8"))


def run_lifecycle(folder, action):
    result = subprocess.run([sys.executable, str(Path(folder) / "hive/lifecycle.py"), action],
                            capture_output=True, text=True, timeout=40, cwd=str(Path.home()))
    if result.returncode:
        raise RuntimeError(result.stderr.strip().removeprefix("HATA: ") or f"Bridge: {action} başarısız")


def integrate(folder):
    """Launcher, application menu entry, icons and the connector folder."""
    home, data = Path.home(), install_dir().parent
    launcher = home / ".local/bin/ai-hive"
    launcher.parent.mkdir(parents=True, exist_ok=True)
    launcher.write_text(f'#!/usr/bin/env bash\nexec "{folder}/run.sh" "$@"\n', encoding="utf-8")
    launcher.chmod(0o755)
    icons = data / "icons/hicolor"
    for source, target in (("assets/icon.png", "512x512/apps/ai-hive.png"),
                           ("assets/logo.svg", "scalable/apps/ai-hive.svg")):
        (icons / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(folder) / source, icons / target)
    entry = (Path(folder) / "linux/ai-hive.desktop").read_text(encoding="utf-8")
    applications = data / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    (applications / "ai-hive.desktop").write_text(
        entry.replace("Exec=ai-hive", f'Exec="{launcher}"'), encoding="utf-8")
    for command in (["gtk-update-icon-cache", "-q", "-t", "-f", str(icons)],
                    ["update-desktop-database", "-q", str(applications)]):
        if shutil.which(command[0]):
            subprocess.run(command, capture_output=True, timeout=30, check=False)
    result = subprocess.run(
        [sys.executable, "-c", "from hive import extension; print(extension.sync()[0])"],
        cwd=folder, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        message = (result.stderr.strip().splitlines() or ["Eklenti kopyalanamadı"])[-1]
        print("UYARI: " + message.removeprefix("RuntimeError: "), file=sys.stderr)


@contextlib.contextmanager
def _single_run():
    with open(runtime_dir() / "ai-hive-update.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Başka bir kurulum veya güncelleme sürüyor") from None
        yield


def install_tree(source):
    """Replace the installed version with `source`, or leave everything as it was."""
    target = install_dir()
    staged, previous = (target.with_name(target.name + suffix) for suffix in (".new", ".previous"))
    target.parent.mkdir(parents=True, exist_ok=True)
    with _single_run():
        if not target.exists() and previous.exists():
            previous.rename(target)        # an earlier run was cut off between the renames
        shutil.rmtree(staged, ignore_errors=True)
        try:
            shutil.copytree(source, staged, ignore=shutil.ignore_patterns(
                ".git", "__pycache__", "bridge-token.json"))
            validate(staged)
            for script in ("run.sh", "start-web.sh", "uninstall.sh", "install.sh"):
                if (staged / script).is_file():
                    (staged / script).chmod(0o755)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
        had_previous = target.exists()
        if had_previous:
            shutil.rmtree(previous, ignore_errors=True)
            target.rename(previous)
        try:
            staged.rename(target)
            integrate(target)
            run_lifecycle(target, "restart")
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            if had_previous:
                shutil.rmtree(target, ignore_errors=True)
                previous.rename(target)
                if (target / "hive/lifecycle.py").is_file():
                    with contextlib.suppress(Exception):
                        run_lifecycle(target, "restart")
            raise
    return read_version(target)


def update():
    current, latest = read_version(install_dir()), latest_version()
    if version_key(latest) <= version_key(current):
        return {"updated": False, "current": current, "latest": latest}
    with tempfile.TemporaryDirectory(prefix="ai-hive-update-") as folder:
        source = extract(fetch(ARCHIVE_URL, 90), folder)
        if read_version(source) != latest:
            raise RuntimeError("GitHub henüz yeni sürümü dağıtmadı; birkaç dakika sonra yeniden dene")
        install_tree(source)
    return {"updated": True, "previous": current, "latest": latest}


def main(arguments):
    try:
        if arguments[:1] == ["--install"] and len(arguments) == 2:
            result = {"updated": True, "latest": install_tree(arguments[1])}
        elif arguments == ["--check"]:
            current, latest = read_version(install_dir()), latest_version()
            result = {"current": current, "latest": latest,
                      "available": version_key(latest) > version_key(current)}
        elif not arguments:
            result = update()
        else:
            print(__doc__.strip(), file=sys.stderr)
            return 2
    except Exception as error:
        print(json.dumps({"updated": False, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
