"""The profile handshake must happen before the first write on every connection."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client"))

import ap_bridge
import pipe_client


class ProfileHandshakeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ap profile ")
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name) / "Étoile 星"
        self.profile.mkdir()
        with patch.dict(os.environ, STELLARIS_USER_DIR=str(self.profile)):
            self.bridge = ap_bridge.StellarisAPBridge("localhost", "Stellaris")
        self.pipe = Mock()
        self.pipe.status.return_value = {"ready": "1", "mode": "phase1"}
        self.pipe.send_command.return_value = f"PROFILE {self.profile}"

    def send(self):
        with (
            patch.object(ap_bridge.sys, "platform", "win32"),
            patch.object(pipe_client, "create_pipe_client", return_value=self.pipe),
        ):
            return self.bridge._send_batch_to_pipe(['log = "AP_PROBE"'])

    def test_missing_legacy_and_mismatched_profiles_do_not_receive_effects(self):
        for response in (None, "ERROR unknown command", "PROFILE relative",
                         f"PROFILE {self.profile.parent}"):
            with self.subTest(response=response):
                self.pipe.send_command.return_value = response
                self.assertFalse(self.send())
        self.pipe.send_effect.assert_not_called()
        self.pipe.flush_commands.assert_not_called()
        self.assertEqual(self.pipe.disconnect.call_count, 4)

    def test_blocked_console(self):
        self.pipe.status.return_value = {"ready": "0", "mode": "phase1"}
        self.assertFalse(self.send())
        self.pipe.send_effect.assert_not_called()

    def test_recheck_after_success_and_do_not_retry_deferred_flush(self):
        self.pipe.flush_commands.return_value = -1
        self.assertTrue(self.send())
        self.pipe.send_command.assert_called_once_with("PROFILE")
        self.pipe.send_command.return_value = f"PROFILE {self.profile.parent}"
        self.assertFalse(self.send())
        self.pipe.send_effect.assert_called_once()
        self.pipe.flush_commands.assert_called_once()

    def test_direct_calls_keep_original_effect(self):
        self.pipe.status.return_value = {"ready": "1", "mode": "phase2"}
        self.pipe.flush_commands.return_value = 1
        self.assertTrue(self.send())
        self.pipe.send_effect.assert_called_once_with('log = "AP_PROBE"')
