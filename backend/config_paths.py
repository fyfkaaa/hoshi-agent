from __future__ import annotations

import os
import shutil
import sys
import threading
from pathlib import Path

_MIGRATION_LOCK = threading.Lock()

def config_dir() -> Path:
    override = os.environ.get("HOSHI_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "hoshi-agent"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "hoshi-agent"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config").expanduser()
    return base / "hoshi-agent"


def data_dir() -> Path:
    override = os.environ.get("HOSHI_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "hoshi-agent"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "hoshi-agent"
    base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share").expanduser()
    return base / "hoshi-agent"


def config_file(name: str, legacy_name: str | None = None) -> Path:
    target = config_dir() / name
    with _MIGRATION_LOCK:
        if target.exists() or not legacy_name:
            return target

        old_root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share").expanduser()
        legacy = old_root / "hoshi" / legacy_name
        if not legacy.is_file():
            return target

        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".migrating")
        try:
            shutil.copy2(legacy, temporary)
            os.chmod(temporary, 0o600)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return target


def legacy_data_dir() -> Path:
    root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share").expanduser()
    return root / "hoshi"
