"""Directory discovery must never redirect an explicit profile silently."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from client import ap_paths


class ProfileTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name)
        self.docs = self.home / "Cloud Drive" / "資料"
        self.normal = self.docs / "Paradox Interactive" / "Stellaris"
        for change in (
            patch.dict(os.environ),
            patch.object(Path, "home", return_value=self.home),
            patch.object(ap_paths, "_windows_documents", return_value=self.docs),
            patch.object(ap_paths.sys, "platform", "win32"),
        ):
            change.start()
            self.addCleanup(change.stop)
        os.environ.pop("STELLARIS_USER_DIR", None)
        os.environ.pop("STELLARIS_GAME_DIR", None)

    def test_known_folder_wins_even_with_a_newer_legacy_log(self):
        self.normal.mkdir(parents=True)
        legacy = self.home / "Documents" / "Paradox Interactive" / "Stellaris"
        (legacy / "logs").mkdir(parents=True)
        (legacy / "logs" / "game.log").touch()
        self.assertEqual(ap_paths.find_stellaris_user_dir(), self.normal)
        self.assertFalse(ap_paths.use_direct_launch(self.normal))

    def test_explicit_profile_wins_and_forces_direct_launch(self):
        self.normal.mkdir(parents=True)
        custom = self.home / "Isolated 星"
        custom.mkdir()
        for path in (self.normal, custom):
            os.environ["STELLARIS_USER_DIR"] = str(path)
            self.assertEqual(ap_paths.find_stellaris_user_dir(), path)
            self.assertTrue(ap_paths.use_direct_launch(path))

    def test_invalid_explicit_profile_never_falls_back(self):
        self.normal.mkdir(parents=True)
        file = self.home / "profile.txt"
        file.touch()
        for bad in ("", ".", str(file), str(self.home / "missing")):
            with self.subTest(path=bad):
                os.environ["STELLARIS_USER_DIR"] = bad
                with self.assertRaisesRegex(ValueError, "STELLARIS_USER_DIR"):
                    ap_paths.find_stellaris_user_dir(fallback=True)

    def test_fallback_only_when_requested(self):
        self.assertIsNone(ap_paths.find_stellaris_user_dir())
        self.assertEqual(ap_paths.find_stellaris_user_dir(fallback=True), self.normal)
        self.assertFalse(self.normal.exists())

    def test_legacy_detection_and_non_windows(self):
        local, cloud = ap_paths._user_dir_candidates()
        local.mkdir(parents=True)
        self.assertEqual(ap_paths.find_stellaris_user_dir(), local)
        self.assertTrue(ap_paths.use_direct_launch(local))
        (cloud / "logs").mkdir(parents=True)
        (cloud / "logs" / "game.log").touch()
        with patch.object(ap_paths, "_windows_documents", return_value=None), \
                patch.object(ap_paths.sys, "platform", "linux"):
            self.assertEqual(ap_paths.find_stellaris_user_dir(), cloud)
            self.assertFalse(ap_paths.use_direct_launch(cloud))

    @patch.object(ap_paths, "_game_dir_candidates")
    def test_explicit_game_install_must_contain_requested_marker(self, discover):
        for bad in ("", ".", str(self.home / "missing"), str(self.home)):
            os.environ["STELLARIS_GAME_DIR"] = bad
            with self.assertRaisesRegex(ValueError, "STELLARIS_GAME_DIR"):
                ap_paths.find_stellaris_game_dir()
        (self.home / "stellaris.exe").touch()
        self.assertEqual(ap_paths.find_stellaris_game_dir("exe"), self.home)
        with self.assertRaisesRegex(ValueError, "common/technology"):
            ap_paths.find_stellaris_game_dir("data")
        (self.home / "common" / "technology").mkdir(parents=True)
        self.assertEqual(ap_paths.find_stellaris_game_dir("data"), self.home)
        discover.assert_not_called()
