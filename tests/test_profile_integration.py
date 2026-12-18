"""Exercise the dashboard and bridge against a disposable Stellaris profile."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "client"))

import dashboard
import game_setup
from ap_bridge import StellarisAPBridge
from launch_monitor import LaunchMonitor
from mod_installer import install_mod


class ProfileIntegrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name) / "星 系"
        self.log = self.profile / "logs" / "game.log"
        self.log.parent.mkdir(parents=True)
        self.selection = self.profile / "dlc_load.json"
        env = patch.dict(os.environ, STELLARIS_USER_DIR=str(self.profile))
        env.start()
        self.addCleanup(env.stop)

    def select_mod(self):
        self.selection.write_text(
            json.dumps({"enabled_mods": [game_setup.MOD_REGISTRY_ID]}), encoding="utf-8")

    def test_observe_launch_in_stages(self):
        self.log.write_bytes(b"old AP_CONNECTED\n")
        monitor = LaunchMonitor(self.profile)
        self.assertFalse(monitor.status()["selected"])
        self.select_mod()
        old = monitor.status()
        self.assertTrue(old["selected"])
        self.assertFalse(old["fresh"])
        self.assertFalse(old["initialized"])
        with self.log.open("ab") as out:
            out.write(b"MAP_HEARTBEAT\nAP_CONNECTED_OLD\nAP_HEART")
        fresh = monitor.status()
        self.assertTrue(fresh["fresh"])
        self.assertFalse(fresh["initialized"])
        with self.log.open("ab") as out:
            out.write(b"BEAT\n")
        self.assertTrue(monitor.status()["initialized"])
        self.log.write_bytes(b"startup\n")
        self.assertFalse(monitor.status()["initialized"])
        self.log.unlink()
        self.assertFalse(monitor.status()["fresh"])
        self.log.write_bytes(b"new AP_CONNECTED\n")
        self.assertTrue(monitor.status()["initialized"])

    def test_generation_refuses_incomplete_install_before_touching_seed(self):
        install_mod(ROOT / "mod-install", self.profile)
        bridge = StellarisAPBridge("localhost", "Stellaris")
        self.assertEqual(bridge.stellaris_dir, self.profile)
        self.assertEqual(bridge.log_path, self.log)
        previous = bridge.mod_dir / "events" / "ap_dynamic_events.txt"
        previous.write_bytes(b"previous seed")
        (bridge.mod_dir / "common" / "on_actions" / "ap_on_actions.txt").unlink()
        with self.assertLogs(level="ERROR"):
            bridge._generate_dynamic_techs([])
        self.assertFalse(bridge.running)
        self.assertEqual(previous.read_bytes(), b"previous seed")

    def test_direct_setup_does_not_edit_steam_or_launcher(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler._json_response = Mock()
        self.select_mod()
        with (
            patch.object(game_setup, "launcher_running", return_value=False),
            patch.object(game_setup, "install_python_deps", return_value={"success": True}),
            patch.object(handler, "_install_dll", return_value={"success": True}),
            patch.object(game_setup, "set_launch_option") as steam,
            patch.object(game_setup, "enable_mod_in_launcher") as launcher,
        ):
            handler._api_setup_all()
        self.assertTrue(handler._json_response.call_args.args[0]["success"])
        steam.assert_not_called()
        launcher.assert_not_called()

    def test_launch_waits_for_managed_bridge_generation(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler.path = "/api/launch-game"
        handler._json_response = Mock()
        with (
            patch.object(handler, "_bridge_running", return_value=True),
            patch.object(game_setup, "launch_stellaris") as launch,
        ):
            handler.do_POST()
        launch.assert_not_called()
        self.assertEqual(handler._json_response.call_args.args[1], 409)

    def test_setup_does_not_replace_a_custom_build_with_a_prebuilt(self):
        installed = self.profile / "version.dll"
        installed.write_bytes(b"custom build")
        candidate = self.profile / "candidate.dll"
        candidate.write_bytes(b"prebuilt")
        handler = object.__new__(dashboard.DashboardHandler)
        with (
            patch.object(dashboard, "find_bridge_dll", return_value=(candidate, "prebuilt")),
            patch.object(dashboard, "_find_game_dir", return_value=self.profile),
        ):
            self.assertFalse(handler._install_dll(automatic=True)["success"])
            self.assertEqual(installed.read_bytes(), b"custom build")

    def test_check_reports_original_location_id(self):
        bridge = StellarisAPBridge("localhost", "Stellaris")
        bridge.ws = Mock()
        bridge._handle_log_line("AP_CHECK|7472030|Enter a Wormhole")
        packet = json.loads(bridge.ws.send.call_args.args[0])[0]
        self.assertEqual(packet, {"cmd": "LocationChecks", "locations": [7472030]})
