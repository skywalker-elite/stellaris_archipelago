"""Stellaris x Archipelago — Setup & Run

One script to install, build, test, and play.

Quick start (release package includes the matching DLL, source checkouts
need python setup.py build-dll first):
    python setup.py install         Install everything: deps, mod, DLL
    python setup.py play --server HOST:PORT --slot YourName

Other commands:
    python setup.py build-dll       Rebuild the DLL from source (requires MSVC)
    python setup.py install-dll     Copy the DLL to the Stellaris game folder
    python setup.py check-errors    Check error.log for mod issues
    python setup.py test            Send test items via DLL pipe
    python setup.py mock            Start mock AP server + bridge
    python setup.py status          Show what's installed and working
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
PROJECT_DIR = SCRIPT_DIR  # setup.py is at root
MOD_SRC = PROJECT_DIR / "mod-install"
CLIENT_DIR = PROJECT_DIR / "client"
DLL_DIR = PROJECT_DIR / "dll"

# Shared path detection + installer (single source of truth in client/)
sys.path.insert(0, str(CLIENT_DIR))
from ap_paths import find_stellaris_game_dir as _find_game_dir  # noqa: E402
from ap_paths import find_stellaris_user_dir as _find_user_dir  # noqa: E402
from ap_paths import use_direct_launch  # noqa: E402
from mod_installer import install_mod, verify_mod  # noqa: E402
import game_setup  # noqa: E402


def find_stellaris_user_dir() -> Path:
    p = _find_user_dir()
    if p:
        return p
    raise ValueError("Stellaris user directory not found. Start Stellaris once or set "
                     "STELLARIS_USER_DIR to an existing absolute profile path.")


def _require_closed():
    if game_setup.launcher_running():
        raise ValueError("Close Stellaris and the Paradox launcher before changing files.")


def _require_mod(stellaris: Path):
    problems = verify_mod(stellaris)
    if problems:
        raise ValueError("Run python setup.py install to repair the mod. " + "; ".join(problems))


def find_stellaris_game_dir() -> Path:
    return _find_game_dir(require="exe")


def _ensure_python_deps() -> bool:
    """Install missing Python dependencies via pip. Returns True if all
    dependencies are present afterwards."""
    missing = []
    try:
        import websocket  # noqa: F401
    except ImportError:
        try:
            import websockets  # noqa: F401
        except ImportError:
            missing.append("websocket-client")
    if sys.platform == "win32":
        try:
            import win32file  # noqa: F401
        except ImportError:
            missing.append("pywin32")
    # Only the local mock server needs this one; it's tiny, so install it
    # up front rather than failing the first time someone clicks Start Mock.
    try:
        import websockets  # noqa: F401
    except ImportError:
        missing.append("websockets")

    if not missing:
        print("  Python deps: all installed")
        return True

    print(f"  Python deps: installing {', '.join(missing)} ...")
    r = subprocess.run([sys.executable, "-m", "pip", "install", *missing])
    if r.returncode != 0:
        print(f"  Python deps: pip failed — install manually: "
              f"pip install {' '.join(missing)}")
        return False
    print("  Python deps: installed")
    return True


def _install_dll_step(*, explicit: bool = False) -> bool:
    """Copy the bridge DLL next to stellaris.exe. Prefers a fresh local
    build, falls back to the prebuilt binary shipped in dll/prebuilt/.
    Returns True if the DLL is in place."""
    from ap_paths import find_bridge_dll
    game_dir = find_stellaris_game_dir()
    if not game_dir:
        print("  DLL: Stellaris game directory (with stellaris.exe) not found.")
        print("       Set STELLARIS_GAME_DIR to the folder containing stellaris.exe.")
        return False

    dll, source = find_bridge_dll(PROJECT_DIR)
    if not dll:
        print("  DLL: no binary found (dll/prebuilt/version.dll missing and none built)")
        print("       Run: python setup.py build-dll")
        return False

    dest = game_dir / "version.dll"
    try:
        if source == "prebuilt" and (DLL_DIR / "src").is_dir():
            print("  Source checkout: run python setup.py build-dll for the matching "
                  "profile protocol. The checked-in prebuilt DLL predates it.")
            if not explicit:
                print("  DLL: leaving the game directory unchanged.")
                return False
        if dest.exists():
            if dest.read_bytes() == dll.read_bytes():
                print(f"  DLL: already up to date at {dest}")
                return True
            if source == "prebuilt" and not explicit:
                print(f"  DLL: keeping the different version.dll at {dest}. Back it up and run "
                      "python setup.py install-dll only if you intend to replace it.")
                return False
        shutil.copy2(dll, dest)
        print(f"  DLL: installed ({source}) -> {dest}")
        return True
    except PermissionError:
        print(f"  DLL: cannot write {dest} — close Stellaris and re-run")
        return False


def cmd_install():
    """One-shot install: Python deps, mod files, and the bridge DLL."""
    stellaris = find_stellaris_user_dir()
    _require_closed()
    if "STELLARIS_GAME_DIR" in os.environ:
        find_stellaris_game_dir()  # Fail on an invalid override before writing anything.
    mod_dir = stellaris / "mod" / "archipelago_multiworld"

    print("=== Stellaris x Archipelago install ===\n")

    deps_ok = _ensure_python_deps()

    print(f"  Mod: installing to {mod_dir}")
    # Copies static mod files, keeping any generated ap_dynamic_* content
    # so a reinstall mid-campaign doesn't wipe the AP techs.
    file_count = install_mod(MOD_SRC, stellaris)
    print(f"  Mod: {file_count} files (generated AP techs preserved)")

    dll_ok = _install_dll_step()

    steps = []
    if not deps_ok:
        steps.append("Install Python deps: pip install -r requirements.txt")
    if not dll_ok:
        steps.append("Verify the DLL before playing (see above)")

    if use_direct_launch(stellaris):
        print("  Direct launch: leaving Steam and launcher playsets unchanged.")
        load = game_setup.load_status(stellaris)
        if not load["enabled"]:
            steps.append(f"{load['error']} The enabled_mods list must include {game_setup.MOD_REGISTRY_ID}.")
        print(f'  Launch arguments after generation: "-userdir={stellaris.as_posix()}" -logall')
    else:
        lo = game_setup.launch_options_status()
        if lo.get("configured"):
            print("  Steam:     -logall launch option already set")
        elif lo.get("error"):
            steps.append(lo["error"])
        else:
            r = game_setup.set_launch_option()
            if r["success"]:
                print("  Steam:     -logall launch option set")
            else:
                steps.append(f"{r['error']} {game_setup.MANUAL_LAUNCH_OPTION_STEPS}")
        ls = game_setup.launcher_status(stellaris)
        if ls.get("enabled"):
            print(f"  Launcher:  mod enabled in playset '{ls.get('playset')}'")
        else:
            r = game_setup.enable_mod_in_launcher(stellaris)
            if r["success"]:
                print(f"  Launcher:  mod enabled in playset '{r['playset']}'")
            else:
                steps.append(f"{r['error']} {game_setup.MANUAL_ENABLE_MOD_STEPS}")

    print("\n=== Next steps ===")
    steps.append("Play: python setup.py play --server HOST:PORT --slot YourName")
    for i, step in enumerate(steps, 1):
        print(f"  {i}. {step}")
    print("\n(Or double-click 'Stellaris Archipelago.bat' for a point-and-click UI.)")
    return stellaris


def cmd_build_dll():
    """Build the DLL with CMake + MSVC."""
    if sys.platform != "win32":
        print("DLL build requires Windows + MSVC"); return

    build_dir = DLL_DIR / "build"
    build_dir.mkdir(exist_ok=True)

    print("Configuring with CMake...")
    r = subprocess.run(
        ["cmake", "..", "-A", "x64"],
        cwd=build_dir, capture_output=True, text=True
    )
    if r.returncode != 0:
        raise SystemExit(f"CMake configure failed:\n{r.stdout}\n{r.stderr}")

    print("Building...")
    r = subprocess.run(
        ["cmake", "--build", ".", "--config", "Release"],
        cwd=build_dir, capture_output=True, text=True
    )
    if r.returncode != 0:
        raise SystemExit(f"Build failed:\n{r.stdout}\n{r.stderr}")

    dll_path = build_dir / "Release" / "version.dll"
    if dll_path.exists():
        print(f"  Built: {dll_path} ({dll_path.stat().st_size} bytes)")
        print(f"  Run: python setup.py install-dll")
    else:
        raise SystemExit(f"Build output not found at {dll_path}")


def cmd_install_dll():
    """Copy the bridge DLL to the Stellaris game folder.

    Prefers a fresh local build (dll/build/Release), falls back to the
    prebuilt binary in dll/prebuilt/ so no compiler is required.
    """
    _require_closed()
    if not _install_dll_step(explicit=True):
        raise SystemExit(1)


def cmd_configure(game_dir=None):
    """Scan techs and open the dashboard configurator."""
    # Step 1: scan if no config exists
    stellaris = find_stellaris_user_dir()
    config_path = stellaris / "ap_tech_config.json"

    if not config_path.exists():
        print("No config found. Scanning game files first...")
        sys.path.insert(0, str(CLIENT_DIR))
        from tech_scanner import cmd_scan
        cmd_scan(game_dir)

    if config_path.exists():
        print(f"\nConfig: {config_path}")
    else:
        print("Could not create config. Run: python client/tech_scanner.py scan --game-dir <path>")
        return

    # Step 2: launch dashboard
    print(f"\nLaunching dashboard for tech configuration...")
    print(f"  Go to the 'Tech Config' tab to toggle techs on/off")
    print(f"  Then click 'Apply & Save' to generate mod overrides")
    import subprocess
    subprocess.Popen([sys.executable, str(PROJECT_DIR / "dashboard.py")])


def cmd_apply_config(game_dir=None):
    """Apply tech config to regenerate mod overrides."""
    _require_closed()
    _require_mod(find_stellaris_user_dir())
    sys.path.insert(0, str(CLIENT_DIR))
    from tech_scanner import cmd_apply
    cmd_apply(game_dir)


def cmd_check_errors():
    """Show mod loading errors from error.log."""
    stellaris = find_stellaris_user_dir()
    error_log = stellaris / "logs" / "error.log"
    if not error_log.exists():
        print("error.log not found. Start a game first."); return

    with open(error_log, "r", encoding="utf-8", errors="replace") as f:
        errors = [l.strip() for l in f if "ap_" in l.lower() or "archipelago" in l.lower()]

    if errors:
        print(f"Found {len(errors)} AP-related error(s):\n")
        for err in errors:
            print(f"  {err}")
    else:
        print("No AP-related errors found in error.log!")


def cmd_test():
    """Send test items via the DLL pipe."""
    if sys.platform != "win32":
        print("Pipe test requires Windows"); return

    sys.path.insert(0, str(CLIENT_DIR))
    from pipe_client import create_pipe_client, delivery_error

    stellaris = find_stellaris_user_dir()
    p = create_pipe_client()
    if not p.connect():
        raise ValueError(p.last_error or "Could not connect to DLL pipe. Is Stellaris running with the DLL?")

    try:
        status = p.status() or {}
        print(f"DLL status: {' '.join(f'{k}={v}' for k, v in status.items()) or 'unknown'}")
        error = delivery_error(p, status, stellaris)
        if error:
            raise ValueError(error)
        if status.get("mode") == "phase1":
            print("  SendInput fallback. Keep Stellaris focused with the console closed.")
        tests = [
            ("Energy +1000", "add_resource = { energy = 1000 }"),
            ("Minerals +500", "add_resource = { minerals = 500 }"),
            ("Progressive Ship Class", "ap_grant_progressive_ship_class = yes"),
        ]
        for name, effect in tests:
            if not p.send_effect(effect):
                raise ValueError(f"Pipe failed during {name}. Check in-game before retrying.")
            print(f"  Queued {name}")
        flushed = p.flush_commands()
        print(f"\nFLUSH returned {flushed}. Check the effects in-game before retrying.")
    finally:
        p.disconnect()


def cmd_mock():
    """Start mock AP server + bridge for local testing."""
    sys.path.insert(0, str(CLIENT_DIR))

    # Install mod first
    stellaris = cmd_install()
    _require_mod(stellaris)

    # Generate test AP techs
    print("\nGenerating test AP techs for mock session...")
    from slot_generator import generate_mod_files
    mod_dir = stellaris / "mod" / "archipelago_multiworld"

    # Catalog Research-X IDs: 7_481_000 + offset (see tech_catalog.py)
    test_slots = [
        {"location_id": 7472000, "location_name": "Survey 5 Systems",
         "item_name": "Mothwing Cloak", "player_name": "Alice",
         "game": "Hollow Knight", "classification": "progression",
         "is_own_item": False, "location_type": "milestone"},
        {"location_id": 7481437, "location_name": "Research Robotic Workers",
         "item_name": "Mantis Claw", "player_name": "Alice",
         "game": "Hollow Knight", "classification": "progression",
         "is_own_item": False, "location_type": "tech"},
        {"location_id": 7481170, "location_name": "Research Droids",
         "item_name": "Crystal Heart", "player_name": "Alice",
         "game": "Hollow Knight", "classification": "progression",
         "is_own_item": False, "location_type": "tech"},
        {"location_id": 7472030, "location_name": "Enter a Wormhole",
         "item_name": "Hermes Boots", "player_name": "Bob",
         "game": "Terraria", "classification": "useful",
         "is_own_item": False, "location_type": "tech"},
        {"location_id": 7472200, "location_name": "Colonize 1 Planet",
         "item_name": "Progressive Ship Class", "player_name": "You",
         "game": "Stellaris", "classification": "progression",
         "is_own_item": True, "location_type": "milestone"},
    ]
    if generate_mod_files(test_slots, mod_dir) is None:
        raise ValueError("Mock tech generation failed. Check the errors above before launching.")

    print("\n1. Start the mock server:")
    print("   python client/mock_ap_server.py")
    print("2. In another terminal with the same profile settings, run:")
    print("   python client/ap_bridge.py --server localhost:38281 --slot Stellaris")
    print("3. Wait for DYNAMIC TECHS GENERATED, then launch Stellaris using the settings above.")
    print("   Start a disposable game and accept the connection popup.")
    print(f"4. In the mock server, type: ship / cache / trap")


def cmd_play(server: str, slot: str, password: str = ""):
    """Connect to a real AP server."""
    sys.path.insert(0, str(CLIENT_DIR))

    # Install mod
    stellaris = cmd_install()
    _require_mod(stellaris)

    print(f"\nConnecting to {server} as '{slot}'...")
    print(f"The bridge will auto-generate AP techs on connect.")
    print(f"After it says 'DYNAMIC TECHS GENERATED', launch Stellaris as above and load")
    print(f"your save. Items are delivered once the mod reports in (next monthly tick).\n")

    # Pin the selected profile even if activity-based discovery changes.
    result = subprocess.run([
        sys.executable, "ap_bridge.py",
        "--server", server,
        "--slot", slot,
        "--password", password,
    ], cwd=CLIENT_DIR, env={**os.environ, "STELLARIS_USER_DIR": str(stellaris)})
    if result.returncode:
        raise SystemExit(result.returncode)


def cmd_uninstall():
    """Remove all installed files."""
    _require_closed()
    stellaris = find_stellaris_user_dir()
    game_dir = find_stellaris_game_dir()

    mod_dir = stellaris / "mod" / "archipelago_multiworld"
    mod_file = stellaris / "mod" / "archipelago_multiworld.mod"

    if mod_dir.exists():
        shutil.rmtree(mod_dir)
        print(f"  Removed: {mod_dir}")
    if mod_file.exists():
        mod_file.unlink()
        print(f"  Removed: {mod_file}")

    leftovers = [stellaris / n for n in
                 ["ap_tech_config.json", "ap_tech_data.py", "ap_tech_selection.json",
                  "ap_bridge_commands.txt"]]
    leftovers += sorted(stellaris.glob("ap_bridge_state*.json*"))
    for f in leftovers:
        if f.exists():
            f.unlink()
            print(f"  Removed: {f.name}")

    if game_dir:
        dll = game_dir / "version.dll"
        log_f = game_dir / "archipelago_dll.log"
        if dll.exists():
            try:
                dll.unlink()
                print(f"  Removed: {dll}")
            except PermissionError:
                print(f"  Cannot delete {dll} - close Stellaris first")
        if log_f.exists():
            log_f.unlink()
            print(f"  Removed: {log_f}")

    print("\nUninstall complete.")


def cmd_status():
    """Show what's installed and working."""
    print("=== Stellaris AP Status ===\n")

    # User dir
    stellaris = find_stellaris_user_dir()
    print(f"  User dir:  {stellaris}")

    # Mod installed?
    mod_dir = stellaris / "mod" / "archipelago_multiworld"
    problems = verify_mod(stellaris)
    if problems:
        print("  Mod:       incomplete or invalid" if mod_dir.exists() else "  Mod:       NOT installed")
        if mod_dir.exists():
            for problem in problems:
                print(f"    {problem}")
        print("  Repair:    close Stellaris and the launcher, then run python setup.py install")
    else:
        print("  Mod:       static files and descriptor verified")

    if use_direct_launch(stellaris):
        print(f'  Launch:    direct with "-userdir={stellaris.as_posix()}" -logall')
    else:
        options = game_setup.launch_options_status()
        steam = "-logall configured" if options["configured"] else "check -logall launch option"
        print(f"  Steam:     {options.get('error', steam)}")
        launcher = game_setup.launcher_status(stellaris)
        playset = f"{launcher['playset']!r}, mod {'enabled' if launcher['enabled'] else 'disabled'}"
        print(f"  Playset:   {launcher.get('error') or launcher.get('note') or playset}")
    load = game_setup.load_status(stellaris)
    print(f"  dlc_load:  {'mod listed' if load['enabled'] else load['error']}")
    print("  In-game:   confirm a fresh AP_CONNECTED or AP_HEARTBEAT in game.log.")

    # Dynamic techs?
    dyn = mod_dir / "common" / "technology" / "ap_dynamic_techs.txt"
    if dyn.exists():
        import re
        with open(dyn, encoding="utf-8-sig", errors="replace") as f:
            count = len(re.findall(r'^ap_slot_\d+', f.read(), re.MULTILINE))
        print(f"  AP techs:  {count} generated")
    else:
        print(f"  AP techs:  none (connect to AP server to generate)")

    # DLL?
    game_dir = find_stellaris_game_dir()
    if game_dir:
        print(f"  Game dir:  {game_dir}")
        dll = game_dir / "version.dll"
        if dll.exists():
            print(f"  DLL:       installed ({dll.stat().st_size} bytes)")
        else:
            print(f"  DLL:       NOT installed")
    else:
        print(f"  Game dir:  not found automatically")

    # DLL source (local build or shipped prebuilt)?
    from ap_paths import find_bridge_dll
    dll_src, source = find_bridge_dll(PROJECT_DIR)
    if dll_src:
        print(f"  DLL source: {dll_src} ({source})")
        if source == "prebuilt" and (DLL_DIR / "src").is_dir():
            print("  Source checkout: run python setup.py build-dll for the matching profile protocol.")
        if game_dir and dll.is_file() and dll.read_bytes() != dll_src.read_bytes():
            print("  Note: installed DLL differs from this build. Check the running DLL before playing.")
    else:
        print(f"  DLL source: none (dll/prebuilt/version.dll missing and none built)")

    # Python deps
    deps = {"websocket-client": "websocket", "websockets": "websockets", "pywin32": "win32api"}
    for name, mod in deps.items():
        try:
            __import__(mod)
            print(f"  {name}: installed")
        except ImportError:
            print(f"  {name}: NOT installed")

    # State files (one per seed+slot the bridge has joined)
    import json
    states = sorted(stellaris.glob("ap_bridge_state*.json"))
    if states:
        for state in states:
            try:
                data = json.loads(state.read_text())
                print(f"  AP state:  {state.name}: {len(data.get('sent_checks', []))} checks, "
                      f"{len(data.get('processed_indices', []))} items")
            except Exception as e:
                print(f"  AP state:  {state.name}: unreadable ({e})")
    else:
        print(f"  AP state:  no saved state")

    # Is the game currently writing a log the bridge can tail?
    game_log = stellaris / "logs" / "game.log"
    if game_log.exists():
        age = time.time() - game_log.stat().st_mtime
        print(f"  game.log:  {game_log.stat().st_size:,} bytes, last written {int(age)}s ago")
    else:
        print(f"  game.log:  not found (start Stellaris once with -logall)")

    # Error log
    error_log = stellaris / "logs" / "error.log"
    if error_log.exists():
        with open(error_log, "r", encoding="utf-8", errors="replace") as f:
            ap_errors = sum(1 for l in f if "ap_" in l.lower() or "archipelago" in l.lower())
        print(f"  Errors:    {ap_errors} AP-related in error.log")


def main():
    parser = argparse.ArgumentParser(
        description="Stellaris x Archipelago — Setup & Run",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  install         Install the Stellaris mod
  build-dll       Build the DLL (requires CMake + MSVC)
  install-dll     Copy built DLL to Stellaris game folder
  configure       Scan techs and open the configurator UI
  apply-config    Regenerate mod files from tech config
  check-errors    Check error.log for mod issues
  test            Send test items via DLL pipe
  mock            Set up for local testing with mock server
  play            Connect to a real AP server (--server HOST:PORT --slot NAME)
  status          Show installation status
  uninstall       Remove all installed files
  check           Verify apworld/client/mod ID and name coherence (developers)
        """
    )
    parser.add_argument("command",
        choices=["install", "build-dll", "install-dll", "configure", "apply-config",
                 "check-errors", "test", "mock", "play", "status", "uninstall", "check"])
    parser.add_argument("--server", default=None, help="AP server address (host:port)")
    parser.add_argument("--slot", default=None, help="Slot name")
    parser.add_argument("--password", default="", help="Room password")
    parser.add_argument("--game-dir", type=Path, default=None, help="Stellaris game directory (for tech scanning)")
    args = parser.parse_args()

    if args.command == "play":
        # Silently connecting to localhost with slot "Stellaris" is the
        # most confusing possible failure for a real session — insist.
        if not args.server or not args.slot:
            parser.error("play requires --server HOST:PORT and --slot YourSlotName")

    if args.command == "install":
        cmd_install()
    elif args.command == "build-dll":
        cmd_build_dll()
    elif args.command == "install-dll":
        cmd_install_dll()
    elif args.command == "configure":
        cmd_configure(args.game_dir)
    elif args.command == "apply-config":
        cmd_apply_config(args.game_dir)
    elif args.command == "check-errors":
        cmd_check_errors()
    elif args.command == "test":
        cmd_test()
    elif args.command == "mock":
        cmd_mock()
    elif args.command == "play":
        cmd_play(args.server, args.slot, args.password)
    elif args.command == "status":
        cmd_status()
    elif args.command == "uninstall":
        cmd_uninstall()
    elif args.command == "check":
        r = subprocess.run([sys.executable, str(PROJECT_DIR / "scripts" / "check_coherence.py")])
        sys.exit(r.returncode)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Setup failed: {exc}")
