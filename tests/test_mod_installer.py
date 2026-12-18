"""Offline tests with disposable Stellaris profiles only."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from client import mod_installer as installer


def contents(directory):
    return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*") if p.is_file()}


class ModInstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.user = Path(temp.name).resolve() / "Test \u661f\u7a7a"
        self.user.mkdir()
        self.root = self.user / "mod"
        self.mod = self.root / installer.MOD_NAME
        self.outer = self.root / installer.DESCRIPTOR
        self.source = installer.MOD_SRC

    def install(self):
        return installer.install_mod(self.source, self.user)

    def test_manifest_matches_package_and_detects_missing_common_tree(self):
        package = self.source / installer.MOD_NAME
        self.assertEqual(set(installer.STATIC_FILES), {p.as_posix() for p in contents(package)})
        self.assertTrue(installer.verify_mod(self.user))
        self.assertFalse(self.root.exists())
        self.assertEqual(self.install(), 16)
        self.assertEqual(installer.verify_mod(self.user), [])
        self.assertIn(f'path = "{self.mod.as_posix()}"', self.outer.read_text(encoding="utf-8"))
        self.assertIn('supported_version = "v4.6.*"', (self.mod / "descriptor.mod").read_text())

        shutil.rmtree(self.mod / "common")
        self.assertEqual(len(contents(self.mod)), 6)
        errors = installer.verify_mod(self.user)
        self.assertEqual(len(errors), 10)
        self.assertTrue(all(error.startswith("common/") for error in errors))
        self.assertEqual(self.install(), 16)
        self.assertEqual(contents(self.mod), contents(package))

    def test_repair_preserves_generated_files_and_other_content(self):
        self.install()
        paths = (
            "common/technology/ap_dynamic_techs.txt",
            "common/scripted_effects/ap_dynamic_effects.txt",
            "common/on_actions/ap_dynamic_on_actions.txt",
            "events/ap_dynamic_events.txt",
            "localisation/english/ap_dynamic_l_english.yml",
            "gfx/interface/icons/technologies/ap_slot_7472030.dds",
            "custom.txt",
        )
        for path in paths:
            (self.mod / path).write_bytes(b"seed bytes\x00\xff")
        (self.root / "other.mod").write_bytes(b"other mod")
        (self.user / "dlc_load.json").write_bytes(b"{}")
        before = contents(self.user)
        target = self.mod / "events/ap_bridge_events.txt"
        target.write_bytes(b"x" * target.stat().st_size)
        self.assertIn("events/ap_bridge_events.txt", installer.verify_mod(self.user)[0])
        self.assertEqual(self.install(), 16 + len(paths))
        self.assertEqual(contents(self.user), before)

    def test_dashboard_generated_overrides_survive_repair(self):
        from client.tech_scanner import generate_overrides

        self.install()
        game = self.user.parent / "game"
        techs = game / "common" / "technology"
        techs.mkdir(parents=True)
        (techs / "test.txt").write_text("tech_example = { cost = 42 }\n", encoding="utf-8")
        generate_overrides({"tech_example": {"randomize": True}}, game, self.mod)
        override = self.mod / "common/technology/00_aaa_ap_tech_blocks.txt"
        custom = override.read_bytes()
        self.assertIn(b"ap_tech_blocked_tech_example", custom)
        self.assertEqual(installer.verify_mod(self.user), [])
        (self.mod / "events/ap_bridge_events.txt").unlink()
        self.install()
        self.assertEqual(override.read_bytes(), custom)
        override.write_bytes(custom.rstrip()[:-1])
        self.assertIn(override.name, installer.verify_mod(self.user)[0])

    def test_relative_and_launcher_written_paths(self):
        self.install()
        template = (self.source / installer.DESCRIPTOR).read_text(encoding="utf-8")
        for value in ("mod/archipelago_multiworld", self.mod.as_posix(), str(self.mod)):
            with self.subTest(value=value):
                text = template.replace('path = "mod/archipelago_multiworld"', f'path="{value}"')
                self.outer.write_text(text, encoding="utf-8-sig")
                self.assertEqual(installer.verify_mod(self.user), [])
                self.install()
                self.assertEqual(self.outer.read_text(encoding="utf-8-sig"), text)

    def test_invalid_descriptor_detected_and_repaired(self):
        self.install()
        valid = self.outer.read_bytes()
        for bad in (
            valid.replace(b"v4.6.*", b"4.*"),
            valid.replace(self.mod.as_posix().encode(), b"mod/other"),
            valid.replace(b"path", b"other"),
            valid + b'\npath = "mod/other"\n',
            b"\xff",
        ):
            with self.subTest(bad=bad):
                self.outer.write_bytes(bad)
                self.assertIn(installer.DESCRIPTOR, installer.verify_mod(self.user)[0])
                self.install()
                self.assertEqual(self.outer.read_bytes(), valid)

    def test_incomplete_source_never_replaces_existing_files(self):
        self.install()
        (self.mod / "descriptor.mod").write_bytes(b"old")
        before = contents(self.user)
        self.source = Path(shutil.copytree(self.source, self.user.parent / "pkg"))
        (self.source / installer.MOD_NAME / installer.STATIC_FILES[-1]).unlink()
        with self.assertRaises(OSError):
            self.install()
        self.assertEqual(contents(self.user), before)

    def test_replace_failure_rolls_back_updates_and_new_files(self):
        self.install()
        first, second, third = (self.mod / p for p in installer.STATIC_FILES[:3])
        first.write_bytes(b"old")
        second.unlink()
        third.write_bytes(b"old")
        before = contents(self.user)
        replace = Path.replace

        def fail_third(src, dest):
            if dest == third:
                raise PermissionError("locked")
            return replace(src, dest)

        with patch.object(Path, "replace", fail_third), self.assertRaisesRegex(OSError, "locked"):
            self.install()
        self.assertEqual(contents(self.user), before)

    def test_post_install_verification_failure_restores_descriptor_and_tree(self):
        self.install()
        self.outer.write_bytes(b"old")
        (self.mod / "descriptor.mod").write_bytes(b"old")
        before = contents(self.user)
        with patch.object(installer, "verify_mod", return_value=["corruption"]):
            with self.assertRaisesRegex(OSError, "corruption"):
                self.install()
        self.assertEqual(contents(self.user), before)

    def test_failed_rollback_keeps_recoverable_backups(self):
        self.install()
        first, second = (self.mod / p for p in installer.STATIC_FILES[:2])
        first.write_bytes(b"previous")
        second.write_bytes(b"locked")
        replace = Path.replace

        def fail_commit_and_restore(src, dest):
            if dest == second or (dest == first and src.name == first.name):
                raise PermissionError("locked")
            return replace(src, dest)

        with patch.object(Path, "replace", fail_commit_and_restore), self.assertLogs(installer.logger):
            with self.assertRaisesRegex(OSError, "Backups retained"):
                self.install()
        work, = self.root.glob(".ap-install-*")
        self.assertEqual((work / "backup" / first.relative_to(self.root)).read_bytes(), b"previous")
