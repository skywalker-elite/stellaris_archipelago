"""Observe one dashboard launch without writing to the game profile."""

import os
import re
import threading
from pathlib import Path

from game_setup import load_status
from mod_installer import descriptor_error


class LaunchMonitor:
    """Separate launcher intent, fresh log output, and an active save.

    Take the baseline before starting the game. A previous campaign's
    AP_CONNECTED in an unchanged or appended-to log proves nothing.
    """

    _report = re.compile(rb"(?<!\w)AP_(?:CONNECTED|HEARTBEAT)\b")

    def __init__(self, user_dir: Path):
        self.user_dir = user_dir
        self.log = user_dir / "logs" / "game.log"
        self._lock = threading.Lock()
        self._reset()
        try:
            st = self.log.stat()
        except FileNotFoundError:
            return
        self._identity = self._file_id(st)
        self._offset = st.st_size

    def _reset(self):
        self._identity = None
        self._offset = 0
        self._fresh = self._initialized = False

    @staticmethod
    def _file_id(st):
        return st.st_dev, st.st_ino, getattr(st, "st_birthtime_ns", None)

    def _poll(self):
        try:
            with self.log.open("rb") as stream:
                st = os.fstat(stream.fileno())
                identity = self._file_id(st)
                if identity != self._identity or st.st_size < self._offset:
                    self._reset()
                    self._identity = identity
                if st.st_size > self._offset:
                    self._fresh = True
                    stream.seek(self._offset)
                    for line in stream:
                        if not line.endswith(b"\n"):
                            break
                        self._offset += len(line)
                        if self._report.search(line):
                            self._initialized = True
        except FileNotFoundError:
            self._reset()

    def status(self) -> dict:
        with self._lock:
            load = load_status(self.user_dir)
            problem = descriptor_error(self.user_dir)
            try:
                self._poll()
            except OSError as exc:
                return {"error": f"Cannot check game.log: {exc}"}
            return {
                "selected": load["enabled"],
                "error": problem or load.get("error"),
                "fresh": self._fresh,
                "initialized": self._initialized,
            }
