import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from deskpet.desktop.single_instance import acquire_instance


class SingleInstanceTest(unittest.TestCase):
    def test_live_process_excludes_another_and_crash_releases_lock(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            child = subprocess.Popen(
                [sys.executable, "-c",
                 "from pathlib import Path\nfrom deskpet.desktop.single_instance import acquire_instance\n"
                 "import sys\nlock = acquire_instance(Path(sys.argv[1]))\n"
                 "print(bool(lock), flush=True)\nsys.stdin.read()",
                 temp], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(), "True")
                self.assertIsNone(acquire_instance(directory))
            finally:
                child.kill()
                child.communicate(timeout=10)
            for _ in range(2):
                lock = acquire_instance(directory)
                self.assertIsNotNone(lock)
                lock.close()
