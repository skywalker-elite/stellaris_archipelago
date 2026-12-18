"""Exercise both launch paths without running Steam or Stellaris."""

import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))

import game_setup as setup


class GameSetupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name) / "Galaxy #1 \u661f"
        self.profile.mkdir()
        self.config = self.profile / "dlc_load.json"
        self.game = Path(temp.name) / "Base Game"
        self.game.mkdir()
        self.mock(setup, "sys", platform="win32")
        self.running = self.mock(setup, "is_running", return_value=False)
        self.steam = self.mock(setup.os, "startfile", create=True)
        self.direct = self.mock(setup.subprocess, "Popen")
        self.find_game = self.mock(setup.ap_paths, "find_stellaris_game_dir", return_value=self.game)
        self.mode = self.mock(setup.ap_paths, "use_direct_launch", return_value=True)
        self.verify = self.mock(setup.mod_installer, "verify_mod", return_value=[])
        self.paths = self.mock(setup, "steam_localconfig_paths", return_value=[])

    def mock(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_explicit_profile_is_a_single_argument_and_never_edits_config(self):
        mods = ["mod/other.mod", setup.MOD_REGISTRY_ID.replace("/", "\\")]
        self.config.write_text(json.dumps({"enabled_mods": mods}), encoding="utf-8-sig")
        before = self.config.read_bytes()
        self.assertEqual(setup.launch_stellaris(self.profile), {"success": True, "direct": True})
        self.verify.assert_called_once_with(self.profile)
        self.find_game.assert_called_once_with(require="exe")
        self.direct.assert_called_once_with(
            [str(self.game / "stellaris.exe"), "-userdir=" + self.profile.as_posix(), "-logall"],
            cwd=self.game,
        )
        self.paths.assert_not_called()
        self.steam.assert_not_called()
        self.assertEqual(self.config.read_bytes(), before)

    def test_invalid_load_list_prevents_direct_launch(self):
        for raw in (None, "{", "[]", "{}", '{"enabled_mods":"mod/archipelago_multiworld.mod"}',
                    '{"enabled_mods":["mod/other.mod"]}', '{"enabled_mods":[null]}'):
            with self.subTest(raw=raw):
                if raw is not None:
                    self.config.write_text(raw, encoding="utf-8")
                r = setup.launch_stellaris(self.profile)
                self.assertFalse(r["success"])
                self.assertIn("dlc_load.json", r["error"])
        self.direct.assert_not_called()
        self.steam.assert_not_called()

    def test_direct_launch_failure_never_falls_back_to_steam(self):
        self.config.write_text(json.dumps({"enabled_mods": [setup.MOD_REGISTRY_ID]}), encoding="utf-8")
        self.find_game.return_value = None
        self.assertIn("STELLARIS_GAME_DIR", setup.launch_stellaris(self.profile)["error"])
        self.direct.assert_not_called()
        self.find_game.return_value = self.game
        self.direct.side_effect = PermissionError("access denied")
        self.assertIn("access denied", setup.launch_stellaris(self.profile)["error"])
        self.steam.assert_not_called()

    def test_normal_launch_allows_launcher_to_write_load_list(self):
        self.mode.return_value = False
        self.assertEqual(setup.launch_stellaris(self.profile), {"success": True, "direct": False})
        self.steam.assert_called_once_with("steam://run/281990")
        self.direct.assert_not_called()
        self.find_game.assert_not_called()

    def test_incomplete_install_and_second_instance_block_both_modes(self):
        for direct in (True, False):
            self.mode.return_value = direct
            self.verify.return_value = ["missing common/"]
            self.assertIn("missing common/", setup.launch_stellaris(self.profile)["error"])
            self.verify.return_value = []
            self.running.return_value = True
            self.assertIn("Close Stellaris", setup.launch_stellaris(self.profile)["error"])
        self.direct.assert_not_called()
        self.steam.assert_not_called()

    def test_steam_profile_conflict_blocks_edit_and_launch(self):
        self.mode.return_value = False
        cfg = self.profile / "localconfig.vdf"
        self.paths.return_value = [cfg]
        for opts in (r'-userdir=\"X:/Game Profile\" -logall', r'-logall -userdir X:/Profile'):
            raw = ('"apps" { "281990" { "LaunchOptions" "' + opts + '" } }').encode()
            cfg.write_bytes(raw)
            self.assertFalse(setup.set_launch_option()["success"])
            self.assertEqual(cfg.read_bytes(), raw)
            self.assertIn("-userdir", setup.launch_stellaris(self.profile)["error"])
        self.steam.assert_not_called()
        self.direct.assert_not_called()

    def test_simple_steam_options_preserve_existing_spacing(self):
        cfg = self.profile / "localconfig.vdf"
        raw = b'"apps" { "281990" { "LaunchOptions" "-foo  -bar" } }'
        cfg.write_bytes(raw)
        for _ in range(2):
            self.assertTrue(setup.set_launch_option(cfg)["success"])
            self.assertEqual(cfg.read_bytes(), raw.replace(b"-bar", b"-bar -logall"))

    def test_only_the_single_active_playset_can_be_changed(self):
        mod = self.profile / "mod" / "archipelago_multiworld"
        mod.mkdir(parents=True)
        (mod / "descriptor.mod").touch()
        with closing(sqlite3.connect(self.profile / "launcher-v2.sqlite")) as con:
            con.executescript("""
                CREATE TABLE mods (id, gameRegistryId, displayName, dirPath, status, source);
                CREATE TABLE playsets (id, name, isActive, isRemoved);
                CREATE TABLE playsets_mods (playsetId, modId, enabled, position);
                INSERT INTO playsets VALUES (1, 'AP', 0, 0), (2, 'Other', 0, 0), (3, 'Old', 1, 1);
                INSERT INTO playsets_mods VALUES (2, 'other', 1, 0);
            """)
            for active in (0, 1):
                con.execute("UPDATE playsets SET isActive=? WHERE isRemoved=0", (active,))
                con.commit()
                self.assertIn("exactly one", setup.launcher_status(self.profile)["error"])
                self.assertFalse(setup.enable_mod_in_launcher(self.profile)["success"])
                self.assertEqual(con.execute("SELECT * FROM mods").fetchall(), [])
            con.execute("UPDATE playsets SET isActive=0 WHERE id=2")
            con.commit()
            self.assertTrue(setup.enable_mod_in_launcher(self.profile)["success"])
            self.assertTrue(setup.launcher_status(self.profile)["enabled"])
            self.assertEqual(con.execute("SELECT * FROM playsets_mods WHERE playsetId != 1").fetchall(),
                             [(2, "other", 1, 0)])
