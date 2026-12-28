"""Run the rehearsal event loop separately from the other native desktop fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class RehearsalBridgeTest(unittest.TestCase):
    def test_offscreen_player_and_pet(self):
        # QTest.qWait pumps the whole process. Other desktop tests manually step
        # their timers, and may leave deferred events for already released rigs.
        result = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-m", "unittest", "discover",
             "-s", "tests", "-p", "rehearsal_bridge_smoke.py", "-v"],
            cwd=Path(__file__).resolve().parents[1],
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
            errors="replace", timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout)
