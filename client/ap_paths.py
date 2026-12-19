"""Shared Stellaris directory detection.

Single source of truth for locating the Stellaris user directory
(Documents/Paradox Interactive/Stellaris) and the game install.
Used by ap_bridge.py, tech_scanner.py, setup.py, and dashboard.py —
previously each had its own copy with subtly different candidate
lists and preferences, which could silently pick a directory the
game never writes to (dead log tailer, mod installed where the
launcher never looks).

Overrides for unusual setups:
    STELLARIS_USER_DIR  — full path to the Stellaris user directory
    STELLARIS_GAME_DIR  — full path to the game install directory
"""

import hashlib
import logging
import os
import sys
from pathlib import Path
from typing import List, Optional
from uuid import UUID

logger = logging.getLogger("APPaths")

_PROFILE = Path("Paradox Interactive") / "Stellaris"


def _windows_documents() -> Optional[Path]:
    """Use the same redirected Known Folder as the DLL, even before pip setup."""
    if sys.platform != "win32":
        return None
    import ctypes
    folder_id = UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7")  # FOLDERID_Documents
    docs = ctypes.c_wchar_p()
    try:
        # OleDLL checks the HRESULT and raises OSError on failure.
        get_path = ctypes.oledll.shell32["SHGetKnownFolderPath"]
        get_path.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                             ctypes.POINTER(ctypes.c_wchar_p))
        get_path(folder_id.bytes_le, 0, None, ctypes.byref(docs))
        return Path(docs.value) if docs.value else None
    except OSError as exc:
        logger.warning("Cannot resolve Windows Documents: %s", exc)
        return None
    finally:
        if docs:
            free = ctypes.windll.ole32["CoTaskMemFree"]
            free.argtypes = (ctypes.c_void_p,)
            free.restype = None
            free(docs)


def _explicit_dir(name: str) -> Optional[Path]:
    if name not in os.environ:
        return None
    path = Path(os.environ[name])
    if not path.is_absolute() or not path.is_dir():
        raise ValueError(f"{name} must be an absolute path to an existing directory: "
                         f"{os.environ[name]!r}")
    return path


def use_direct_launch(user_dir: Path) -> bool:
    """Steam launch cannot be assumed to inherit the bridge's profile."""
    if "STELLARIS_USER_DIR" in os.environ:
        return True
    if sys.platform != "win32":
        return False
    docs = _windows_documents()
    return docs is None or user_dir != docs / _PROFILE


def _user_dir_candidates() -> List[Path]:
    home = Path.home()
    return [
        home / "Documents" / _PROFILE,
        home / "OneDrive" / "Documents" / _PROFILE,
    ]


def _activity_score(p: Path):
    """How likely is this to be the directory the game actually uses?

    Ranked by hard evidence: a game.log the game has written beats a
    settings file, which beats merely existing. Ties break on mtime so
    two dirs with logs resolve to the most recently played one.
    """
    log = p / "logs" / "game.log"
    if log.exists():
        return (2, log.stat().st_mtime)
    for settings_name in ("pdx_settings.txt", "settings.txt"):
        s = p / settings_name
        if s.exists():
            return (1, s.stat().st_mtime)
    return (0, 0.0)


def find_stellaris_user_dir(fallback: bool = False) -> Optional[Path]:
    """Locate the Stellaris user directory.

    Prefer an explicit override, then the game's Windows Known Folder.
    Use recent game activity only to choose between legacy fallbacks.

    fallback=True returns the first candidate path even if nothing
    exists yet (callers that need somewhere to write state).
    """
    explicit = _explicit_dir("STELLARIS_USER_DIR")
    if explicit is not None:
        return explicit

    docs = _windows_documents()
    if docs and (docs / _PROFILE).is_dir():
        return docs / _PROFILE

    legacy = _user_dir_candidates()
    candidates = [p for p in legacy if p.is_dir()]
    if not candidates:
        if not fallback:
            return None
        return docs / _PROFILE if docs else legacy[0]
    if len(candidates) == 1:
        return candidates[0]

    best = max(candidates, key=_activity_score)
    others = [str(c) for c in candidates if c != best]
    logger.info(
        f"Multiple Stellaris user dirs found; using {best} "
        f"(most recent game activity). Ignoring: {', '.join(others)}. "
        "Set STELLARIS_USER_DIR to override."
    )
    return best


def _steam_library_dirs() -> List[Path]:
    """Every Steam library on this machine, discovered via the registry.

    Reads Steam's install path from the registry, then parses
    steamapps/libraryfolders.vdf for additional libraries — this finds
    installs on any drive without hardcoding paths.
    """
    libraries: List[Path] = []
    steam_root: Optional[Path] = None
    try:
        import winreg
        for hive, key in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
        ):
            try:
                with winreg.OpenKey(hive, key) as k:
                    value_name = "SteamPath" if hive == winreg.HKEY_CURRENT_USER else "InstallPath"
                    path, _ = winreg.QueryValueEx(k, value_name)
                    if path and Path(path).exists():
                        steam_root = Path(path)
                        break
            except OSError:
                continue
    except ImportError:
        pass  # non-Windows

    if steam_root:
        libraries.append(steam_root)
        vdf = steam_root / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            try:
                import re
                text = vdf.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    p = Path(m.group(1).replace("\\\\", "\\"))
                    if p.exists() and p not in libraries:
                        libraries.append(p)
            except Exception as e:
                logger.debug(f"Could not parse libraryfolders.vdf: {e}")
    return libraries


def _game_dir_candidates() -> List[Path]:
    home = Path.home()
    # Registry-discovered Steam libraries first (authoritative), then the
    # historical hardcoded fallbacks for non-standard setups.
    candidates = [
        lib / "steamapps" / "common" / "Stellaris"
        for lib in _steam_library_dirs()
    ]
    candidates += [
        Path("C:/Program Files (x86)/Steam/steamapps/common/Stellaris"),
        Path("C:/Program Files/Steam/steamapps/common/Stellaris"),
        Path("C:/SteamLibrary/steamapps/common/Stellaris"),
        Path("D:/SteamLibrary/steamapps/common/Stellaris"),
        Path("D:/Steam/steamapps/common/Stellaris"),
        Path("E:/SteamLibrary/steamapps/common/Stellaris"),
        home / "Steam" / "steamapps" / "common" / "Stellaris",
        home / ".steam" / "steam" / "steamapps" / "common" / "Stellaris",
    ]
    # De-dup, preserving order.
    seen = set()
    unique = []
    for c in candidates:
        key = str(c).lower()
        if key not in seen:
            seen.add(key)
            unique.append(c)
    return unique


def find_stellaris_game_dir(require: str = "any") -> Optional[Path]:
    """Locate the Stellaris game install.

    require:
        "exe"  — must contain stellaris.exe (DLL install)
        "data" — must contain common/technology (tech scanning)
        "any"  — either marker is enough
    """
    def ok(p: Path) -> bool:
        if not p.is_dir():
            return False
        has_exe = (p / "stellaris.exe").is_file()
        has_data = (p / "common" / "technology").is_dir()
        if require == "exe":
            return has_exe
        if require == "data":
            return has_data
        return has_exe or has_data

    p = _explicit_dir("STELLARIS_GAME_DIR")
    if p is not None:
        if ok(p):
            return p
        marker = {"exe": "stellaris.exe", "data": "common/technology"}.get(
            require, "stellaris.exe or common/technology")
        raise ValueError(f"STELLARIS_GAME_DIR is missing {marker}: {p}")

    for p in _game_dir_candidates():
        if ok(p):
            return p
    return None


def find_bridge_dll(repo_root: Path):
    """Prefer a local Release build, then a usable bundled DLL.

    Return (path, "built" or "prebuilt"), or (None, None) if unavailable.
    """
    built = repo_root / "dll" / "build" / "Release" / "version.dll"
    prebuilt = repo_root / "dll" / "prebuilt" / "version.dll"
    if built.is_file():
        return built, "built"
    if not prebuilt.is_file():
        return None, None

    # Player ZIPs contain their own CI build. Only a source checkout
    # ships the checksum for the DLL committed alongside the sources.
    if (repo_root / "dll" / "src").is_dir():
        try:
            expected = prebuilt.with_suffix(".dll.sha256").read_text(encoding="ascii").strip()
            if hashlib.sha256(prebuilt.read_bytes()).hexdigest() != expected.lower():
                return None, None
        except (OSError, UnicodeError):
            return None, None
    return prebuilt, "prebuilt"
