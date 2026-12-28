"""Keep the offscreen musician windows isolated from the live desktop tests."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class EnsembleStageTest(unittest.TestCase):
    def test_musicians(self):
        result = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-m", "unittest", "discover",
             "-s", "tests", "-p", "ensemble_stage_smoke.py", "-v"],
            cwd=Path(__file__).resolve().parents[1],
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1"),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
            errors="replace", timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout)
