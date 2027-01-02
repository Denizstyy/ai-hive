"""Keep the Firefox connector in a folder that Firefox can really read."""
import filecmp
import json
import shutil
import time

from .paths import EXTENSION_ID, ROOT, extension_dir, state_dir, write_private

FILES = ("manifest.json", "background.js", "content.js")
TOKEN_NAME = "bridge-token.json"


def is_connector(folder):
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        return manifest["browser_specific_settings"]["gecko"]["id"] == EXTENSION_ID
    except (OSError, ValueError, KeyError, TypeError):
        return False


def sync(target=None):
    """Copy the connector to the visible folder. Returns (path, changed).

    A folder that holds something else is never overwritten, and a connector
    copy that differs is backed up before it is replaced.
    """
    source = ROOT / "firefox"
    target = target or extension_dir()
    if target.exists():
        if not target.is_dir() or (any(target.iterdir()) and not is_connector(target)):
            raise RuntimeError(f"{target} başka dosyalar içeriyor; eklenti oraya kopyalanmadı.")
    _, mismatch, errors = (filecmp.cmpfiles(source, target, FILES, shallow=False)
                           if target.is_dir() else ([], [], list(FILES)))
    if not mismatch and not errors:
        return target, False
    if target.is_dir() and any(target.iterdir()):
        backup = state_dir() / "extension-backup" / time.strftime("%Y%m%d-%H%M%S")
        shutil.copytree(target, backup, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(TOKEN_NAME))
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        write_private(target / name, (source / name).read_text(encoding="utf-8"))
    return target, True


def publish_token(token):
    """Put the token next to each connector copy that belongs to this user."""
    for folder in (ROOT / "firefox", extension_dir()):
        if is_connector(folder):
            try:
                write_private(folder / TOKEN_NAME, json.dumps({"token": token}))
            except OSError:
                pass
