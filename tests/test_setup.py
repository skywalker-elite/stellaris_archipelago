"""CLI checks use real installations under a temporary root and no live services."""

import importlib.util
import io
import json
import os
import sys
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

spec = importlib.util.spec_from_file_location("setup_cli", Path(__file__).resolve().parents[1] / "setup.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


class SetupTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.profile = root / "AP Profile \u661f"
        self.profile.mkdir()
        self.game = root / "Game"
        self.game.mkdir()
        (self.game / "stellaris.exe").touch()
        self.dll = self.game / "version.dll"
        package = root / "package"
        self.prebuilt = package / "dll/prebuilt/version.dll"
        self.prebuilt.parent.mkdir(parents=True)
        self.prebuilt.write_bytes(b"bundled")
        self.output = io.StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(redirect_stdout(self.output))
        stack.enter_context(patch.dict(os.environ, STELLARIS_USER_DIR=str(self.profile),
                                      STELLARIS_GAME_DIR=str(self.game)))
        stack.enter_context(patch.multiple(cli, PROJECT_DIR=package, DLL_DIR=package / "dll"))
        stack.enter_context(patch.object(cli, "_ensure_python_deps", return_value=True))
        self.running = stack.enter_context(patch.object(cli.game_setup, "launcher_running", return_value=False))
        for name in ("launch_options_status", "launcher_status", "set_launch_option", "enable_mod_in_launcher"):
            stack.enter_context(patch.object(cli.game_setup, name, side_effect=AssertionError(name)))

    def test_direct_install_and_status_report_separate_checks(self):
        cli.cmd_install()
        self.assertEqual(self.dll.read_bytes(), b"bundled")
        self.assertIn(f'"-userdir={self.profile.as_posix()}" -logall', self.output.getvalue())
        config = self.profile / "dlc_load.json"
        self.assertFalse(config.exists())
        self.assertIn("dlc_load.json", self.output.getvalue())
        config.write_text('{"enabled_mods":["mod/archipelago_multiworld.mod"]}', encoding="utf-8")
        cli.cmd_status()
        self.assertIn("static files and descriptor verified", self.output.getvalue())
        self.assertIn("mod listed", self.output.getvalue())
        (self.profile / "mod/archipelago_multiworld/common/on_actions/ap_on_actions.txt").unlink()
        cli.cmd_status()
        self.assertIn("incomplete or invalid", self.output.getvalue())
        self.assertIn("ap_on_actions.txt", self.output.getvalue())
        with self.assertRaisesRegex(ValueError, "ap_on_actions.txt"):
            cli.cmd_apply_config()

    def test_running_launcher_or_game_prevents_changes(self):
        self.running.return_value = True
        for cmd in (cli.cmd_install, cli.cmd_install_dll, cli.cmd_apply_config, cli.cmd_uninstall):
            with self.subTest(command=cmd.__name__), self.assertRaisesRegex(ValueError, "Close Stellaris"):
                cmd()
        self.assertFalse(self.dll.exists())
        self.assertFalse((self.profile / "mod").exists())

    def test_default_profile_distinguishes_enabled_playset_from_load_list(self):
        options = {"configured": True}
        playset = {"playset": "AP", "enabled": True}
        with patch.object(cli, "use_direct_launch", return_value=False), \
             patch.object(cli.game_setup, "launch_options_status", return_value=options), \
             patch.object(cli.game_setup, "launcher_status", return_value=playset):
            cli.cmd_install()
            cli.cmd_status()
        self.assertIn("'AP', mod enabled", self.output.getvalue())
        self.assertIn("dlc_load.json", self.output.getvalue())
        self.assertNotIn("mod listed", self.output.getvalue())

    def test_invalid_game_override_stops_before_install(self):
        (self.game / "stellaris.exe").unlink()
        with self.assertRaisesRegex(ValueError, "STELLARIS_GAME_DIR"):
            cli.cmd_install()
        self.assertFalse((self.profile / "mod").exists())

    def test_only_explicit_install_can_replace_a_different_dll_with_prebuilt(self):
        self.dll.write_bytes(b"custom")
        cli.cmd_install()
        self.assertEqual(self.dll.read_bytes(), b"custom")
        self.assertIn("install-dll", self.output.getvalue())
        cli.cmd_install_dll()
        self.assertEqual(self.dll.read_bytes(), b"bundled")

    def test_clean_checkout_installs_verified_prebuilt_without_build_tools(self):
        # CI may already have a local build. Copy only the tracked pair.
        (cli.DLL_DIR / "src").mkdir()
        tracked = Path(__file__).resolve().parents[1] / "dll/prebuilt/version.dll"
        checksum = self.prebuilt.with_suffix(".dll.sha256")
        self.prebuilt.write_bytes(tracked.read_bytes())
        checksum.write_bytes(tracked.with_suffix(".dll.sha256").read_bytes())
        cli.cmd_install()
        self.assertEqual(self.dll.read_bytes(), tracked.read_bytes())
        cli.cmd_status()
        self.assertIn("(prebuilt)", self.output.getvalue())
        self.assertNotIn("build-dll", self.output.getvalue())

        # An explicit replacement must also refuse an unverified binary.
        changed = bytearray(tracked.read_bytes())
        changed[-1] ^= 1
        self.prebuilt.write_bytes(changed)
        with self.assertRaises(SystemExit):
            cli.cmd_install_dll()
        self.assertEqual(self.dll.read_bytes(), tracked.read_bytes())

    def test_source_install_requires_matching_build(self):
        (cli.DLL_DIR / "src").mkdir()
        cli.cmd_install()
        self.assertFalse(self.dll.exists())
        self.assertIn("build-dll", self.output.getvalue())
        with self.assertRaises(SystemExit):
            cli.cmd_install_dll()
        self.assertFalse(self.dll.exists())
        built = cli.DLL_DIR / "build/Release/version.dll"
        built.parent.mkdir(parents=True)
        built.write_bytes(b"local build")
        cli.cmd_install()
        self.assertEqual(self.dll.read_bytes(), b"local build")
        built.write_bytes(b"another build")
        cli.cmd_install()
        self.assertEqual(self.dll.read_bytes(), b"local build")
        cli.cmd_install_dll()
        self.assertEqual(self.dll.read_bytes(), b"another build")

    def test_release_apworld_container_manifest(self):
        from scripts.make_release import make_apworld

        with ZipFile(make_apworld(self.prebuilt.parent)) as archive:
            manifest = json.loads(archive.read("stellaris/archipelago.json"))
        self.assertEqual(manifest["game"], "Stellaris")
        # Match Archipelago's APWorldContainer format, independently of world_version.
        self.assertEqual(manifest["compatible_version"], 7)
        self.assertEqual(manifest["version"], 7)

    def test_release_packaging_requires_a_build(self):
        from scripts import make_release

        with (
            patch.object(make_release, "REPO", cli.PROJECT_DIR),
            patch.object(make_release, "make_apworld"),
            patch.object(make_release, "make_full_package") as package,
            patch.object(sys, "argv", ["make_release.py"]),
        ):
            with self.assertRaisesRegex(SystemExit, "build-dll"):
                make_release.main()
            sys.argv[1:] = ["--dll", str(self.prebuilt)]
            with self.assertRaisesRegex(SystemExit, "prebuilt"):
                make_release.main()
            package.assert_not_called()
            built = cli.DLL_DIR / "build/Release/version.dll"
            built.parent.mkdir(parents=True)
            built.write_bytes(b"local build")
            for args in ([], ["--dll", str(built)]):
                sys.argv[1:] = args
                make_release.main()
                self.assertEqual(package.call_args.args[-1], built)

    def test_generation_failure_stops_mock_instructions(self):
        generator = Mock()
        generator.generate_mod_files.return_value = None
        with patch.dict(sys.modules, slot_generator=generator), self.assertRaisesRegex(ValueError, "generation"):
            cli.cmd_mock()
        self.assertNotIn("Start the mock server", self.output.getvalue())

    def test_play_pins_selected_profile_for_bridge_and_propagates_failure(self):
        with patch.object(cli.subprocess, "run") as run, self.assertRaises(SystemExit) as failure:
            run.return_value.returncode = 1
            cli.cmd_play("localhost:38281", "Stellaris")
        self.assertEqual(failure.exception.code, 1)
        self.assertEqual(run.call_args.kwargs["env"]["STELLARIS_USER_DIR"], str(self.profile))
        self.assertEqual(run.call_args.kwargs["cwd"], cli.CLIENT_DIR)

    def test_pipe_probe_refuses_mismatched_profile_and_disconnects(self):
        import pipe_client
        pipe = Mock()
        pipe.status.return_value = {"mode": "phase1", "ready": "1"}
        pipe.send_command.return_value = f"PROFILE {self.game}"
        with patch.object(pipe_client, "create_pipe_client", return_value=pipe), \
             patch.object(cli.sys, "platform", "win32"):
            with self.assertRaisesRegex(ValueError, "does not match"):
                cli.cmd_test()
        pipe.send_command.assert_called_once_with("PROFILE")
        pipe.send_effect.assert_not_called()
        pipe.flush_commands.assert_not_called()
        pipe.disconnect.assert_called_once_with()
