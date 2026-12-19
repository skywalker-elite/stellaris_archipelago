# Contributing

Thanks for your interest in improving Stellaris × Archipelago! Here's how the project is laid out and what kinds of changes go where.

## Repo Layout

The project has four layers, and most changes touch one of them:

| Layer | What it is | Where it lives |
|---|---|---|
| **apworld** | Archipelago world definition (items, locations, rules, options) | `apworld/stellaris/` |
| **client** | Python bridge between the AP server and the running game | `client/` |
| **DLL** | C++ proxy that injects console commands into Stellaris on Windows | `dll/` |
| **Stellaris mod** | Paradox script (events, scripted effects, technology, localisation) | `mod-install/archipelago_multiworld/` |

A change usually has to be made in 2–3 layers at once. For example, adding a new milestone location means touching `apworld/stellaris/locations.py`, then adding a sender to `mod-install/.../scripted_effects/ap_bridge_log.txt` and a detection block in `ap_check_detection.txt`. Adding a new item type means `apworld/stellaris/items.py` + `client/ap_bridge.py`'s `ITEM_EFFECT_MAP` + a new effect in `mod-install/.../scripted_effects/ap_item_effects.txt`.

## Coherence Rules

The four layers have to agree on ID and name boundaries:

- **Item IDs** in `apworld/stellaris/items.py` must match `ITEM_EFFECT_MAP` in `client/ap_bridge.py`, and every effect name in that map must be defined in `mod-install/.../scripted_effects/ap_item_effects.txt`.
- **Location IDs and names** in `apworld/stellaris/locations.py` must match the `AP_CHECK|<id>|<name>` lines in `mod-install/.../scripted_effects/ap_bridge_log.txt`. The name on both sides has to be byte-identical.
- **Tech-type locations** (the ones the bridge turns into AP-tech research entries) are listed in `TECH_LOCATION_IDS` in `client/ap_bridge.py`. Anything not in that set is treated as a milestone and detected by the static mod files.
- **Goal flags** (`ap_goal_0` through `ap_goal_4`) are pushed by the bridge based on `slot_data["goal"]`. The mod's `ap_check_victory_condition` keys off these, and every goal branch must call `ap_send_check_victory` so the Victory location is sent.
- **Catalog techs** live in `apworld/stellaris/data/tech_catalog.py`; `client/tech_catalog.py` must be a byte-identical mirror (apart from its header). Offsets are permanent — never renumber.
- **Resync**: `mod-install/.../scripted_effects/ap_resync.txt` is generated from the detection/sender tables. After editing `ap_check_detection.txt` or `ap_bridge_log.txt`, run `python scripts/check_coherence.py --write`.

When making a change, run the apworld's test suite *and* `python scripts/check_coherence.py` (also `python setup.py check`). The script verifies every one of the rules above without needing an Archipelago checkout, and CI runs it on every push.

## Testing

Run the client checks from the repository root with Python 3.12. The UI check
also needs Node.js and access to the dashboard's CDN.

```sh
python -m compileall -q client dashboard.py setup.py scripts apworld/stellaris tests
python -m unittest discover -s tests
python scripts/check_coherence.py
python scripts/check_dashboard_ui.py
```

Copy or symlink `apworld/stellaris` into `worlds/` in a configured Archipelago
checkout. From that checkout run `python -m unittest discover -s worlds/stellaris/test -t .`.

On Windows, close Stellaris and any bridge before the pipe host test. Run
the following from the repository root with MSVC, CMake and pywin32 installed.

```powershell
cmake -S dll -B dll/build-test -A x64 -DBUILD_TESTING=ON
cmake --build dll/build-test --config Release
cmake --build dll/build-test --config Debug --target version
ctest --test-dir dll/build-test -C Release --output-on-failure
python scripts/check_dll_pipe.py
```

### Windows game acceptance

Use only a disposable, non-Ironman campaign and local test server. Record
the game build, SHA-256 of `stellaris.exe` and `version.dll`, source commit,
launch method and DLL mode. Mark unavailable builds or checks as untested.
Host tests exercise dispatch with simulated callbacks. Confirm actual effects
in the game independently of pipe replies and counters.

1. Close the game, launcher and dashboard. Back up any game-folder `version.dll`.
   Set `STELLARIS_GAME_DIR` and `STELLARIS_USER_DIR` to absolute paths for
   the game and an empty existing test profile. Run `python setup.py install` and list only
   `mod/archipelago_multiworld.mod` in `dlc_load.json` under `enabled_mods`,
   then verify the descriptor and 16 static files with `python setup.py status`.
2. Install the Release DLL built above and verify its installed hash. The
   installer does not select `dll/build-test` automatically. Recheck the
   hash after any reinstall.
3. Run `python client/mock_ap_server.py --no-energy-link`. In a second
   terminal with the test profile selected, run
   `python client/ap_bridge.py --server ws://localhost:38281 --slot Stellaris`.
   Wait for `DYNAMIC TECHS GENERATED!` and verify six generated technologies.
4. Launch from the game directory with `"-userdir=<test profile>" -logall`.
   Verify fresh logs there, accept the popup and look for `AP_CONNECTED` or
   `AP_HEARTBEAT`. Check the DLL reports the same profile. Test paths with
   spaces and Unicode. Separately test a disposable default profile via Steam
   with `STELLARIS_USER_DIR` unset and a dedicated playset. Check
   `dlc_load.json` again after Play.
5. In the test campaign, run `effect give_technology = { tech = ap_slot_7472030 message = no }`.
   Advance to the next monthly tick. Verify the notification and the mock's
   `Enter a Wormhole (ID=7472030)` check. Run `event ap_slot_check.31` and
   `event ap_slot_check.9438` and inspect both popups. In a separate test seed
   including `tech_zro_launcher`, verify `event ap_slot_check.9598` for the
   highest current ID, 7481597. Check fresh `error.log` for invalid or missing
   events and descriptor errors.
6. In Phase 1, keep the console closed. Send `cache` several times from the
   mock, returning focus to the game after each. Verify each grant adds 500
   energy and 500 minerals with room below the caps. Check minimized or
   background delivery waits without stealing focus. Queue a second batch
   during delivery and check order. With the bridge stopped, submit a unique
   `log = "AP_PHASE1_PROBE"` effect via the pipe and find that exact marker
   in the fresh game log. Use a new marker for each run. If input is interrupted mid-sequence,
   verify delivery stops without automatic replay. Inspect the result before
   restarting.
7. Confirm Phase 2 is selected automatically when all three patterns are
   unique and both string probes pass. Check `mode=phase2 ready=1` and
   repeat the grants while minimized. Verify resource changes, an unchanged
   `submitted` count and no command file. After a fresh heartbeat, flush a
   unique log marker, then send three more in a batch without flushing or
   disconnecting. Verify each appears once in order. Missing or ambiguous
   targets should select Phase 1. Never force a match.
8. Close all processes. In a copy of the test profile, verify a missing
   static `common/` file fails verification and repair preserves generated
   files. Restore the original DLL setup.

## Pull Request Checklist

- [ ] All tests under `apworld/stellaris/test/` pass
- [ ] `python scripts/check_coherence.py` passes (no ID/name drift between layers)
- [ ] If you added or changed locations/items, the mod's senders/effects were updated to match
- [ ] If you added a goal type, the bridge sets the right `ap_goal_N` flag and the mod has a matching detection branch
- [ ] Paradox script files (`*.txt` in `mod-install/`) have balanced braces
- [ ] No hardcoded paths or personal info in committed files

## CI and Releases

Every push and pull request runs `.github/workflows/ci.yml`: the DLL is
compiled with MSVC (and checked for accidental dynamic CRT linkage), all
Python sources are syntax-checked, the cross-layer coherence script runs,
and the apworld test suite runs against a fresh Archipelago checkout.

To cut a release:

```sh
git tag v0.2.0
git push origin v0.2.0
```

`.github/workflows/release.yml` builds the DLL from source, packages
`stellaris.apworld` and the full player zip via
`scripts/make_release.py`, and attaches both to an auto-generated
GitHub release. You can dry-run the packaging locally with
`python scripts/make_release.py --version vX.Y.Z`.

The committed `dll/prebuilt/version.dll` is for people installing from
a git clone; refresh it manually after changing `dll/src/`. Release
zips always contain a freshly CI-built DLL regardless.

Use the reviewed CI build for that refresh and verify it against the
DLL checksum in `SHA256SUMS.txt`. The file also records the source commit
and checksums of both release packages. The installer currently blocks
the older prebuilt DLL in source checkouts. Test that a clean checkout
can install the refreshed binary when updating that safeguard.

## Reporting Issues

When opening an issue please include:

- Stellaris version
- DLC enabled
- Archipelago version
- Bridge log output (`bridge.log` in your Stellaris user directory)
- Last ~50 lines of `game.log` if the issue is in-game

## License

Contributions are accepted under the project's MIT License.
