# Stellaris x Archipelago

An [Archipelago](https://archipelago.gg/) multiworld randomizer integration for Stellaris.

Trade discoveries with players in other games. Your milestones and tech research send items to Hollow Knight players, Terraria players, and others - while their progress unlocks technologies and resources for your empire.

## How It Works

**Milestones** fire automatically as you play Stellaris - surveying systems, researching vanilla techs, colonizing planets, building fleet power. Each milestone sends an item to another player in the multiworld.

**AP Techs** replace vanilla techs that were "sent to other worlds." They appear in your research pool with the Archipelago logo, named after the item they contain: *"Mothwing Cloak for Alice"*. They sit at the same position in the tech tree as the vanilla tech they replaced.

**Receiving items** from other players grants you progressive unlocks (ship classes, weapons, defenses), resource caches, or traps - delivered via in-game event popups.

## Goals

Pick how you want to "win" the seed. The bridge reads your choice from `slot_data` and pushes it to the mod as a country flag, and the mod fires `AP_GOAL_COMPLETE` when the matching condition is met. Whichever goal you pick, reaching it also sends the **Victory** location (it exists in every seed):

| Option | Completion Condition | Notes |
|---|---|---|
| `victory` (default) | Survive past in-game year 2400 | Always available |
| `crisis_averted` | Defeat the endgame crisis | Requires Progressive Ship Class ×4, Progressive Weapons ×4, Progressive Defenses ×3 |
| `ascension` | Complete any ascension path (Bio / Synth / Psi) | Requires Utopia DLC |
| `galactic_emperor` | Form the Galactic Imperium | Requires Federations DLC |
| `all_checks` | Send every other location in the pool | Detected client-side; the bridge then sends Victory itself |

## Tech Randomization

Beyond the fixed milestones, any vanilla technology from the catalog (598 techs) can be randomized via the `randomized_techs` YAML option (pick them in the dashboard's **Tech Config** tab). Each selected tech:

- is hidden from your research pool and replaced by an AP tech that sits at the same spot in the tree (same tier, area, prerequisites and cost);
- becomes a `Research <Tech>` location — researching the AP tech sends the check;
- becomes a `Tech: <Tech>` item somewhere in the multiworld — receiving it is the only way to get the vanilla tech's effects.

If a randomized tech is a prerequisite of another randomized tech, the generator's logic knows the `Tech:` item for the prerequisite must come first, so seeds are never left uncompletable.

## Options

The apworld exposes the following player options (all configurable per-slot in your YAML):

**Gameplay**
- `goal` — Win condition (see Goals above)
- `galaxy_size` — Small / Medium / Large / Huge (affects pacing only — milestone thresholds aren't auto-scaled)

**Location categories** (toggle which checks appear)
- `include_exploration` — Surveys, anomalies, contacts, the L-Cluster
- `include_diplomacy` — Pacts, federations, the Galactic Community
- `include_warfare` — Wars, fleet power, leviathans
- `include_crisis` — Endgame crisis events, Become the Crisis

**Items**
- `traps_enabled` — Whether trap items appear in the pool
- `trap_percentage` — Share of filler slots filled with traps (0–100)
- `energy_link_enabled` — Shared energy pool with other connected games
- `energy_link_rate` — Energy credits per EnergyLink unit (default 100)
- `randomized_techs` — Vanilla techs to randomize (see Tech Randomization)

**DLC** (each toggles whether DLC-specific content appears)
- `dlc_utopia` (on by default — base game content as of 4.0)
- `dlc_federations`, `dlc_nemesis`, `dlc_leviathans`
- `dlc_apocalypse`, `dlc_megacorp`, `dlc_overlord`

## Quick Start for the Windows player release

These instructions target Steam Stellaris 4.6 with Ironman off. Both
descriptors declare `v4.6.*`. The version label does not guarantee
compatibility with every game executable. A clean Git checkout also
includes a DLL. You can use the same setup steps without a compiler.

1. Install [Python 3](https://www.python.org/downloads/windows/) if you don't have it — tick **"Add python.exe to PATH"** in the installer.
2. Unzip the player package and double-click **`Stellaris Archipelago.bat`**. A dashboard opens in your browser.
3. On the **Setup** tab click **Set up everything**. It installs the Python packages, the mod, and the bridge DLL (prebuilt, no compiler needed), adds the `-logall` launch option in Steam, and enables the mod in your Paradox launcher playset. The two Steam/launcher steps need those programs closed; if one is open the checklist tells you, with the manual steps as a fallback. If setup asks you to restart the dashboard after installing Python packages, close it and reopen the batch file before starting the bridge.
4. Choose any randomized techs in **Tech Config** and download your YAML from the **YAML Wizard**. Send the YAML to the host. The host also needs the separate `stellaris.apworld` download from the same release. It is outside the player ZIP.
5. When the host's multiworld is up: **Bridge** tab → server, slot, password → **Start Bridge**. Wait for *DYNAMIC TECHS GENERATED*, click **Launch Stellaris**, press Play in the launcher, start a new non-ironman game (or load your save) and accept the Archipelago popup.

The dashboard remembers your connection settings, shows whether the bridge is connected and in-game, and keeps running the bridge while you play.

### Command line

Everything the dashboard does is also available from a terminal:

```powershell
python setup.py install       # deps, mod, DLL, Steam launch option, launcher playset
python setup.py status        # what's installed
python setup.py play --server archipelago.gg:12345 --slot YourName
```

### Updating an existing seed or building from source

1. Close Stellaris, the launcher and the bridge. Back up your save,
   `ap_bridge_state_*.json` in the same profile, and any existing
   `version.dll` next to `stellaris.exe`. Keep that profile, seed and slot.
2. Use a matching player release or a Git checkout. In a checkout,
   setup prefers `dll/build/Release/version.dll`, then checks the SHA-256
   of `dll/prebuilt/version.dll` against the adjacent checksum file.
   If you have a previous local build, changed native code, or see a
   checksum error, rebuild with `python setup.py build-dll` using CMake
   and Visual Studio C++ Build Tools. With Visual Studio 2022 you can
   also select the generator explicitly.

   ```powershell
   cmake -S dll -B dll/build -G "Visual Studio 17 2022" -A x64
   cmake --build dll/build --config Release
   ```

3. Run `python setup.py install`. Automatic setup keeps a different
   installed DLL. To replace it after backup, use **Install DLL** or
   `python setup.py install-dll`. Run `python setup.py status` to check
   the mod, launcher settings and selected DLL.
4. Reconnect to the **same** multiworld. Wait for **DYNAMIC TECHS
   GENERATED!** before restarting Stellaris and loading your save. This
   refreshes the local event scripts. No new YAML, world generation or
   save migration is required. Zero randomized vanilla techs is valid.
   Only the numeric notification event suffix changed. For example,
   `ap_slot_check.31` still reports location `7472030` and uses tech
   `ap_slot_7472030` and its original save flag.

### Choosing a profile

By default, the tools use Windows' Documents known folder, including
redirection, under `Paradox Interactive/Stellaris`. Steam launches the
Paradox launcher. Enable Archipelago in the playset you actually use,
keep `-logall` in Steam and press Play. Remove conflicting `-userdir`
options or use a dedicated profile.

On a shared PC, setup changes only the active Steam account's launch
options. If Steam is closed and several accounts are present with no
active account, set `-logall` manually in your account's Stellaris
properties. Open Steam with that account to check the setting again.

To use a specific profile, set these in PowerShell **before** starting
the dashboard or CLI. Select absolute, existing directories. The user
directory contains `mod` and `logs`. The game directory contains
`stellaris.exe`. Spaces and Unicode are supported by the tools.

```powershell
$env:STELLARIS_USER_DIR = Read-Host "Full Stellaris user directory"
$env:STELLARIS_GAME_DIR = Read-Host "Full game installation directory"
python dashboard.py
```

An explicit user directory selects direct launch. Setup leaves Steam,
launcher playsets and `dlc_load.json` alone. Include
`mod/archipelago_multiworld.mod` in `enabled_mods` in that profile's
`dlc_load.json`. Preserve the other entries. For a **new empty** test
profile, use this minimal file.

```json
{"disabled_dlcs": [], "enabled_mods": ["mod/archipelago_multiworld.mod"]}
```

After generation, **Launch Stellaris** passes `-userdir` and `-logall`
directly. The equivalent manual launch from the same PowerShell is

```powershell
Push-Location $env:STELLARIS_GAME_DIR
try { & .\stellaris.exe "-userdir=$env:STELLARIS_USER_DIR" -logall }
finally { Pop-Location }
```

Run only one bridge and one game. **Test Pipe** compares the running
DLL's profile with the bridge directory without granting anything.
A mismatch or an old DLL without `PROFILE` blocks delivery. To return
to Steam, start the dashboard in a shell without `STELLARIS_USER_DIR`.

## Dashboard

`Stellaris Archipelago.bat` (or `python dashboard.py`) serves a local page on `localhost:19472` with:

- **Setup** — the checklist above with one-click fixes, plus uninstall and tech-override rebuilding
- **Bridge** — start/stop the bridge, launch Stellaris, live bridge log with plain-language status
- **Tech Config / YAML Wizard** — choose randomized techs and build the YAML for your host
- **Errors** — AP-related lines from Stellaris' error.log

It uses Python's stdlib `http.server`; the page itself loads React from a CDN, so it needs the same internet connection the bridge needs anyway.

## Testing Locally

```powershell
# Set up mock session (installs mod + generates test AP techs)
python setup.py mock

# In one terminal: mock AP server
cd client
python mock_ap_server.py

# In another terminal: bridge
cd client
python ap_bridge.py --server localhost:38281 --slot Stellaris

# In the mock server, send items:
#   ship / weapons / cache / trap / status
```

## Playing for Real

```powershell
python setup.py play --server archipelago.gg:12345 --slot YourName
```

The bridge auto-generates AP techs from the multiworld seed, then tells you to (re)start Stellaris. After restarting, the AP techs appear in your research pool and vanilla techs that were sent to other worlds are hidden.

**When do items arrive?** Console effects only work inside a loaded save, so the bridge waits until the mod *reports in* for the current game process — that happens when you accept the connection popup in a new game, and at every monthly tick after that. Once it does, the bridge first syncs the save's flags (goal, tech blocking, EnergyLink) and then delivers every queued item. If you see `waiting for Stellaris to report in` in the bridge log, load your save and unpause for a moment.

**What if the bridge was down?** The mod re-logs outgoing checks monthly.
Incoming items have a separate limitation. The client records processed
indices after pipe writes, even if FLUSH returns zero or is deferred.
A crash or interrupted delivery can lose items. A partial write or
replay can duplicate grants. Keep the state files and check actual
in-game effects before attempting recovery. Loading older saves does
not roll back the bridge state.

**Phase 1 delivery** uses the game console. Keep Stellaris in the
foreground, the console closed and modifier keys released. Avoid typing
during delivery. Background or minimized games wait. If input is
interrupted mid-command, check `archipelago_dll.log` and the in-game
result before restarting. `submitted` counts simulated keyboard input.
Even a successful pipe response cannot confirm a grant.

## Project Structure

```
README.md / LICENSE / CONTRIBUTING.md
Stellaris Archipelago.bat           Double-click entry point (opens the dashboard)
setup.py                            One script to install, build, test, run
dashboard.py                        Local web UI: setup checklist, bridge, YAML

mod-install/                        Stellaris mod (copy to Paradox/Stellaris/mod/)
  archipelago_multiworld.mod        Launcher descriptor
  archipelago_multiworld/           Mod content
    common/technology/              Vanilla tech overrides (FIOS blocking)
    common/scripted_effects/        Item grants, check detection, log senders,
                                    monthly check resync (ap_resync.txt, generated)
    common/scripted_triggers/       Item-tier checks
    common/edicts/                  EnergyLink deposit/withdraw
    common/static_modifiers/        Filler-item modifier definitions
    common/opinion_modifiers/       Trap diplomatic modifiers
    common/on_actions/              Game-event hooks
    events/                         Connection, notification, hook events
    gfx/                            Archipelago tech icon
    localisation/                   All UI text

client/                             Python AP client
  ap_bridge.py                      Main bridge (WebSocket + pipe + log tailing)
  pipe_client.py                    Named pipe client for DLL communication
  slot_generator.py                 Generates AP tech cards from multiworld seed
  tech_scanner.py                   Vanilla tech file scanner
  tech_catalog.py                   Mirror of the apworld tech catalog (IDs)
  game_setup.py                     Steam launch option + launcher playset automation
  mock_ap_server.py                 Fake AP server for local testing

scripts/
  check_coherence.py                Cross-checks IDs/names across all layers;
                                    --write regenerates the mod's ap_resync.txt
  make_release.py                   Builds release zips

dll/                                C++ DLL (version.dll proxy)
  src/                              Proxy, bridge, console injection, logging
  CMakeLists.txt                    Build with: cmake -G "Visual Studio 17 2022" -A x64
  ARCHITECTURE.md                   How the DLL fits together

apworld/stellaris/                  Archipelago world definition
  __init__.py                       World class (generation, rules, items, regions)
  archipelago.json                  AP world metadata
  items.py                          38 items (progressive, unique, filler, traps)
  locations.py                      120 locations (milestones + tech-type)
  regions.py                        Menu - Early - Mid - Late - Endgame
  rules.py                          Progression logic
  options.py                        Player options (goal, DLC, galaxy size)
  docs/                             Player-facing setup guide and game info
  test/                             Unit tests (data integrity, fill, options)
```

## Architecture

```
Stellaris Game <-> DLL (version.dll proxy) <-> Named Pipe <-> ap_bridge.py <-> AP Server
     |                                                              |
     +-- game.log (AP_CHECK lines) -------------------------------->+
```

**Inbound (server → game):** AP server sends items via WebSocket. The bridge forwards each item as a console command over a named pipe to the DLL. The DLL has two delivery modes:

- **Phase 2** calls the engine on the game window thread only after all
  three function patterns match uniquely and both string tests pass.
  Detection is automatic. The source DLL includes the original patterns
  and a paired update for the Windows 4.6.2 string helpers. Check for
  `mode=phase2 ready=1` before relying on background delivery.
- **Phase 1** writes `ap_bridge_commands.txt` in the active profile.
  A window timer sends `run ap_bridge_commands.txt` in steps so the
  game can process input between them. See [DLL architecture](https://github.com/TheLightmare/stellaris_archipelago/blob/master/dll/ARCHITECTURE.md).

**Outbound (game → server):** Mod writes `AP_CHECK|id|name` lines to game.log via Paradox-script `log` effects. The bridge tails the log and forwards each as a `LocationChecks` packet to the AP server. Goal completion fires an `AP_GOAL_COMPLETE` line that becomes a `StatusUpdate(30)` packet. The monthly `AP_HEARTBEAT` line is also how the bridge knows a save is loaded (and therefore that effects can be delivered); when game.log is recreated by a game restart the bridge waits for the next heartbeat and re-syncs the save's flags before delivering anything.

## 120 Locations

| Category | Total | Milestones (auto-detected) | AP Techs (researchable) |
|---|---:|---:|---:|
| Exploration | 11 | 6 | 5 |
| Advanced Tech | 7 | 4 | 3 |
| Expansion | 13 | 11 | 2 |
| Diplomacy | 11 | 2 | 9 |
| Warfare | 9 | 5 | 4 |
| Traditions | 9 | 6 | 3 |
| Crisis | 6 | 0 | 6 |
| Victory | 1 | 1 | 0 |
| Vanilla Tech Research | 40 | 40 | 0 |
| Bonus Gameplay | 13 | 13 | 0 |
| **Total** | **120** | **88** | **32** |

**Milestones** trigger automatically as you play (e.g. surveying systems, hitting fleet-power thresholds, completing tradition trees).

**AP Techs** appear in the research pool with the Archipelago icon and named after the item they send to another player. Researching one sends the check.

## EnergyLink

Shared energy pool across all connected games. The exchange rate is the `energy_link_rate` YAML option: energy credits per EnergyLink unit (default 100, so a 500 EC deposit adds 5 units and a 2,000 EC withdrawal asks for 20).

Use the EnergyLink edicts in-game to deposit or withdraw energy credits; they only appear when the slot has EnergyLink enabled. The bridge handles the AP protocol (`Set`/`Get` data storage). Withdrawals are clamped to what the pool actually holds.

## Tests

Run the following checks from a source checkout. The player ZIP omits the developer scripts and client tests.

The apworld ships with a unit test suite that runs under Archipelago's standard test harness. After dropping `apworld/stellaris/` into your `Archipelago/worlds/` checkout:

```sh
# from your Archipelago repo root
python -m unittest discover -s worlds/stellaris/test -t .
```

The suite checks ID stability, item/location counts, region connectivity, fill solvability across all goal types (including every catalog tech randomized at once), tech prerequisite logic, and option interactions.

The layers outside the apworld (client, mod) are cross-checked by a standalone script that needs no Archipelago checkout:

```sh
python setup.py check          # or: python scripts/check_coherence.py
python -m unittest discover -s tests
```

## Requirements

- Stellaris (non-ironman, `-logall` launch option)
- Python 3.10+ (`setup.py install` fetches the pip dependencies automatically)
- Windows (for DLL + named pipe)
- Archipelago server (for real multiworld sessions)
- For source builds only, CMake and Visual Studio C++ Build Tools

## Troubleshooting

**No popup or missing events?** Check these stages in order.

1. Run `python setup.py status`. Repair missing or changed static files
   with `python setup.py install` while the game and launcher are closed.
   A file count alone can hide a missing `common/` tree. Repair checks
   16 static paths and the outer descriptor, preserving generated content.
2. Check the active playset, then inspect `dlc_load.json` after Play.
   Confirm the descriptor points to the same profile's mod folder.
   The launcher can rewrite both files.
3. Look for fresh `logs/game.log` output there and check `logs/error.log`
   for registration errors. Only a fresh `AP_CONNECTED` or `AP_HEARTBEAT`
   tells the bridge the mod has initialized in a save. See
   [Choosing a profile](#choosing-a-profile) to isolate a configuration
   problem. An ASCII-only profile is an optional diagnostic. A successful
   clean profile does not identify which setting caused the failure.

**Enabled the mod on an existing campaign?** That works — the
connection-setup popup appears at the next monthly tick instead of
game start.

**Bridge says "waiting for Stellaris to report in"?** Items are only
delivered while a save is loaded. Load your game, make sure you
accepted the Archipelago connection popup, and unpause — the mod
checks in at the next monthly tick. If it never does, the mod is
probably not enabled in the launcher, or `-logall` is missing.

**Bridge says "PIPE unavailable"?** The game is in session but the
DLL isn't answering: check that `version.dll` sits next to
`stellaris.exe` (`python setup.py status`) and look at
`archipelago_dll.log` in the game folder.
