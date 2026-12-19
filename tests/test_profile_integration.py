"""Exercise the dashboard and bridge against a disposable Stellaris profile."""

import hashlib
import io
import json
import os
import sys
import tempfile
import threading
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

    def test_launch_detects_descriptor_rewritten_after_play(self):
        install_mod(ROOT / "mod-install", self.profile)
        self.select_mod()
        monitor = LaunchMonitor(self.profile)
        self.assertFalse(monitor.status()["error"])
        path = self.profile / game_setup.MOD_REGISTRY_ID
        path.write_text(path.read_text(encoding="utf-8").replace(
            "mod/archipelago_multiworld", "mod/another"),
            encoding="utf-8")
        self.assertIn("path should point", monitor.status()["error"])

    def test_generator_failure_exits_unsuccessfully(self):
        install_mod(ROOT / "mod-install", self.profile)
        bridge = StellarisAPBridge("localhost", "Stellaris")
        with self.assertLogs(level="ERROR"), patch("slot_generator.generate_mod_files", return_value=None):
            bridge._generate_dynamic_techs([])
        self.assertFalse(bridge.running)
        with self.assertRaises(SystemExit) as result:
            bridge.run()
        self.assertEqual(result.exception.code, 1)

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
        bridge = Mock()
        with (
            patch.dict(dashboard._processes, bridge=bridge),
            patch.dict(dashboard._process_logs, bridge=[]),
            patch.object(dashboard, "_generated", threading.Event()),
            patch.object(game_setup, "launch_stellaris", return_value={"success": False}) as launch,
        ):
            bridge.stdout = io.StringIO("[INFO] [chat] DYNAMIC TECHS GENERATED!\n")
            dashboard._read_process_output("bridge", bridge)
            for exit_code in (None, 0, 1):
                bridge.poll.return_value = exit_code
                handler.do_POST()
                launch.assert_not_called()
                self.assertEqual(handler._json_response.call_args.args[1], 409)
            bridge.poll.return_value = None
            bridge.stdout = io.StringIO("[INFO] DYNAMIC TECHS GENERATED!\n")
            dashboard._read_process_output("bridge", bridge)
            handler.do_POST()
            launch.assert_called_once_with(self.profile)

    def test_apply_requires_a_complete_inactive_installation(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler._json_response = Mock()
        with (
            patch.object(game_setup, "launcher_running", return_value=False) as running,
            patch.object(dashboard, "_find_game_dir", return_value=self.profile),
        ):
            handler._api_apply_config("{}")
            self.assertIn("Repair", handler._json_response.call_args.args[0]["error"])
            install_mod(ROOT / "mod-install", self.profile)
            running.return_value = True
            handler._api_apply_config("{}")
            self.assertIn("Close", handler._json_response.call_args.args[0]["error"])
        self.assertFalse((self.profile / "ap_tech_config.json").exists())

    def test_dashboard_checkout_verifies_prebuilt_and_prefers_local_build(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler._json_response = Mock()
        package = self.profile / "package"
        (package / "dll/src").mkdir(parents=True)
        candidate = package / "dll/prebuilt/version.dll"
        candidate.parent.mkdir()
        candidate.write_bytes(b"current")
        checksum = candidate.with_suffix(".dll.sha256")
        checksum.write_text(hashlib.sha256(candidate.read_bytes()).hexdigest() + "\n")
        installed = self.profile / "version.dll"
        with (
            patch.multiple(dashboard, SCRIPT_DIR=package, DLL_DIR=package / "dll"),
            patch.object(dashboard, "_find_game_dir", return_value=self.profile),
        ):
            self.assertTrue(handler._install_dll(automatic=True)["success"])
            self.assertEqual(installed.read_bytes(), candidate.read_bytes())
            handler._api_status()
            self.assertTrue(handler._json_response.call_args.args[0]["dll_installed"])
            built = package / "dll/build/Release/version.dll"
            built.parent.mkdir(parents=True)
            built.write_bytes(b"local")
            self.assertEqual(handler._install_dll()["source"], "built")
            self.assertEqual(installed.read_bytes(), b"local")
            built.unlink()
            for bad in (b"", b"\xff", b"0" * 64):
                with self.subTest(checksum=bad):
                    checksum.write_bytes(bad)
                    self.assertFalse(handler._install_dll()["success"])
                    handler._api_status()
                    self.assertFalse(handler._json_response.call_args.args[0]["dll_available"])
                    self.assertEqual(installed.read_bytes(), b"local")

    def test_source_checkout_rejects_legacy_prebuilt_even_if_installed(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler._json_response = Mock()
        package = self.profile / "package"
        (package / "dll/src").mkdir(parents=True)
        candidate = package / "dll/prebuilt/version.dll"
        candidate.parent.mkdir()
        candidate.write_bytes(b"legacy")
        installed = self.profile / "version.dll"
        with (
            patch.multiple(dashboard, SCRIPT_DIR=package, DLL_DIR=package / "dll"),
            patch.object(dashboard, "_find_game_dir", return_value=self.profile),
        ):
            self.assertFalse(handler._install_dll()["success"])
            self.assertFalse(installed.exists())
            installed.write_bytes(candidate.read_bytes())
            self.assertFalse(handler._install_dll(automatic=True)["success"])
            handler._api_status()
            status = handler._json_response.call_args.args[0]
            self.assertFalse(status["dll_installed"])
            self.assertIn("Build", status["dll_problem"])
            built = package / "dll/build/Release/version.dll"
            built.parent.mkdir(parents=True)
            built.write_bytes(b"current")
            self.assertFalse(handler._install_dll(automatic=True)["success"])
            self.assertEqual(installed.read_bytes(), b"legacy")
            self.assertTrue(handler._install_dll()["success"])
            handler._api_status()
            self.assertTrue(handler._json_response.call_args.args[0]["dll_installed"])

    def test_setup_does_not_replace_a_custom_build_with_a_prebuilt(self):
        installed = self.profile / "version.dll"
        installed.write_bytes(b"custom build")
        candidate = self.profile / "candidate.dll"
        candidate.write_bytes(b"prebuilt")
        handler = object.__new__(dashboard.DashboardHandler)
        with (
            patch.object(dashboard, "DLL_DIR", self.profile / "package/dll"),
            patch.object(dashboard, "find_bridge_dll", return_value=(candidate, "prebuilt")),
            patch.object(dashboard, "_find_game_dir", return_value=self.profile),
        ):
            self.assertFalse(handler._install_dll(automatic=True)["success"])
            self.assertEqual(installed.read_bytes(), b"custom build")
            self.assertTrue(handler._install_dll()["success"])
            self.assertEqual(installed.read_bytes(), b"prebuilt")

    def test_check_reports_original_location_id(self):
        bridge = StellarisAPBridge("localhost", "Stellaris")
        bridge.ws = Mock()
        bridge._handle_log_line("AP_CHECK|7472030|Enter a Wormhole")
        for line in ("MAP_CONNECTED", "AP_CONNECTED_OLD", "AP_DEBUG|tech_researched"):
            bridge._handle_log_line(line)
        self.assertFalse(bridge._game_active.is_set())
        for line in ("AP_CONNECTED", "AP_HEARTBEAT"):
            bridge._handle_log_line(line)
            self.assertTrue(bridge._game_active.is_set())
            bridge._on_game_log_reset()
            self.assertFalse(bridge._game_active.is_set())
        packet = json.loads(bridge.ws.send.call_args.args[0])[0]
        self.assertEqual(packet, {"cmd": "LocationChecks", "locations": [7472030]})
