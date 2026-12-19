# Stellaris Archipelago Setup Guide

## Required Software

- **Stellaris** (Steam, 4.6 target, non-Ironman) on **Windows** — the bridge DLL and named pipe are Windows-only
- **Archipelago** 0.5.0 or later — [download here](https://github.com/ArchipelagoMW/Archipelago/releases)
- **Python 3.10+** for the bridge client
- The **Stellaris Archipelago player package** (`stellaris-archipelago-<version>.zip`) from the project's releases page

## Step 1: Install the mod and bridge

Unzip the player package anywhere, open a terminal in that folder and run:

```powershell
python setup.py install
```

This installs the Python dependencies, verifies the complete static mod
under Windows Documents (including redirected Documents), and installs
the release DLL next to `stellaris.exe`. With the game and launcher
closed, back up any different installed `version.dll` before replacing
it explicitly with `python setup.py install-dll`. A Git checkout uses
the checked-in DLL after verifying its checksum unless a local Release
build exists. Rebuild an older local copy with `python setup.py build-dll`.

Check `python setup.py status` or open `python dashboard.py`. For the
default profile, enable Archipelago Multiworld in your active launcher
playset and use `-logall` in Steam so repeated log messages are visible.

For a separate profile, set `STELLARIS_USER_DIR` and `STELLARIS_GAME_DIR`
to existing absolute directories before running setup. Include
`mod/archipelago_multiworld.mod` in that profile's `dlc_load.json`
under `enabled_mods`. Keep other entries. The dashboard launches the
game directly with `-userdir` and `-logall` for this profile.

**Updating an existing campaign?** Back up the save and bridge state.
Keep the same profile, slot and seed. Skip steps 2 and 3 and let the
bridge regenerate local notifications before loading your save.

## Step 2: Build your YAML

Run `python dashboard.py`, open the **Tech Config** tab to choose which vanilla technologies to randomize (optional), then the **YAML Wizard** tab to set your goal, DLC and other options and download the `.yaml`. Send it, together with `stellaris.apworld`, to whoever hosts the multiworld.

## Step 3: Install the apworld (host)

Place `stellaris.apworld` in the Archipelago installation's `worlds/` directory (or `custom_worlds/` on newer versions), generate with the players' YAMLs and host the room as usual.

## Step 4: Start the bridge

```powershell
python setup.py play --server archipelago.gg:12345 --slot YourSlotName
```

(add `--password` if the room has one). On connect the bridge scouts the multiworld and generates the AP research techs for your seed into the mod. Wait for the line **DYNAMIC TECHS GENERATED**.

## Step 5: Play

1. Start (or restart) Stellaris with the mod enabled and begin a **new non-ironman game**, or load an existing save.
2. Accept the **Archipelago Connection** popup (it appears at game start, or at the next monthly tick for an existing save).
3. Play normally. Milestones are detected automatically; AP techs appear in your research pool with the Archipelago icon, named after the item they send.

Keep the bridge running. It waits for a fresh connection report or
monthly heartbeat. In Phase 1, leave the console closed and the game
focused. Avoid typing during delivery. Direct Phase 2 calls require a
compatible executable and may be unavailable even on 4.6.

Outgoing checks are repeated monthly. Incoming items are recorded after
pipe acceptance and can be lost or duplicated if interrupted. Verify
in-game results and keep your bridge state files. Do not replay uncertain
grants.

## In-Game Features

- **Milestone notifications** — an event popup confirms every check sent.
- **Item receipts** — an event popup shows what you got; progressive items immediately unlock their next tier.
- **EnergyLink** — if enabled in your YAML, the EnergyLink edicts deposit or withdraw energy credits from the shared multiworld pool.

## Troubleshooting

- **No connection popup:** check the installation, active playset, `dlc_load.json` after Play, and fresh logs in the selected profile. Disable Ironman.
- **Bridge says "waiting for Stellaris to report in":** load a save, accept the popup, unpause until the next month.
- **Bridge says "PIPE unavailable":** `version.dll` is missing from the game folder (`python setup.py status`), or the game runs with different privileges than the bridge. The DLL writes `archipelago_dll.log` next to `stellaris.exe`.
- **Wrong Stellaris folder detected:** set `STELLARIS_USER_DIR` / `STELLARIS_GAME_DIR` (see the project README).
- **Mod errors:** `python setup.py check-errors` lists AP-related lines from Stellaris' `error.log`.
