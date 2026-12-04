import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from deskpet.desktop import autostart


class LoginItemTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.patch(patch.object(Path, "home", return_value=self.root))
        self.patch(patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "配置")}))
        self.patch(patch.object(sys, "frozen", True, create=True))
        self.bundle = self.root / "明日方舟 Pet.app"
        self.exe = self.bundle / "Contents/MacOS/ArknightsDesktopPet"
        self.patch(patch.object(sys, "executable", str(self.exe)))

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_bundle_launches_through_finder_next_login(self):
        self.patch(patch.object(sys, "platform", "darwin"))
        path = self.root / "Library/LaunchAgents" / (autostart.AGENT_LABEL + ".plist")
        self.assertFalse(autostart.is_enabled())
        self.assertFalse(path.parent.exists())
        self.assertTrue(autostart.set_enabled(True))
        data = path.read_bytes()
        self.assertTrue(autostart.set_enabled(True))
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(plistlib.loads(data)["ProgramArguments"], ["/usr/bin/open", str(self.bundle)])
        path.write_bytes(plistlib.dumps({**plistlib.loads(data), "Disabled": True}))
        self.assertFalse(autostart.is_enabled())
        self.assertFalse(autostart.set_enabled(False))
        self.assertFalse(autostart.set_enabled(False))
        self.assertFalse(path.exists())

    def test_translocated_mac_app_can_remove_but_cannot_register(self):
        self.patch(patch.object(sys, "platform", "darwin"))
        self.assertTrue(autostart.set_enabled(True))
        self.patch(patch.object(sys, "executable", str(self.root / "AppTranslocation" / self.exe.name)))
        with self.assertRaisesRegex(ValueError, "应用程序"):
            autostart.set_enabled(True)
        self.assertFalse(autostart.set_enabled(False))

    def test_source_preserves_venv_interpreter(self):
        self.patch(patch.object(sys, "platform", "linux"))
        self.patch(patch.object(sys, "frozen", False))
        exe = self.root / "venv/bin/python"
        exe.parent.mkdir(parents=True)
        # Virtualenvs commonly symlink to a system interpreter.
        if os.name != "nt":
            exe.symlink_to(self.root / "system-python")
        self.patch(patch.object(sys, "executable", str(exe)))
        self.assertEqual(autostart._command(), [str(exe), str(Path(__file__).resolve().parents[1] / "pet.py")])

    def test_xdg_entry_can_be_disabled_or_retargeted(self):
        self.patch(patch.object(sys, "platform", "linux"))
        path = self.root / "配置/autostart" / (autostart.APP_ID + ".desktop")
        self.assertFalse(autostart.is_enabled())
        self.assertTrue(autostart.set_enabled(True))
        self.assertIn("Terminal=false\n", path.read_text(encoding="utf-8"))
        with path.open("a", encoding="utf-8") as f:
            f.write("Hidden=true\n")
        self.assertFalse(autostart.is_enabled())
        self.assertTrue(autostart.set_enabled(True))
        new_exe = str(self.root / "new location/pet")
        self.patch(patch.object(sys, "executable", new_exe))
        self.assertFalse(autostart.is_enabled())
        self.assertTrue(autostart.set_enabled(True))
        self.assertIn("Exec=" + autostart._desktop_exec([new_exe]), path.read_text(encoding="utf-8").splitlines())
        path.write_text("bad desktop entry", encoding="utf-8")
        self.assertFalse(autostart.is_enabled())
        self.assertFalse(autostart.set_enabled(False))
        self.assertFalse(autostart.is_enabled())

    def test_failed_write_preserves_previous_entry(self):
        self.patch(patch.object(sys, "platform", "linux"))
        self.assertTrue(autostart.set_enabled(True))
        path = autostart._entry_path()
        original = path.read_bytes()
        self.patch(patch.object(sys, "executable", str(self.root / "new/pet")))
        with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            autostart.set_enabled(True)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_windows_run_entry_only_changes_named_value(self):
        self.patch(patch.object(sys, "platform", "win32"))
        registry = MagicMock()
        self.patch(patch.dict(sys.modules, {"winreg": registry}))
        values = {"OtherApplication": "keep"}
        def query(key, name):
            if name not in values:
                raise FileNotFoundError
            return values[name], registry.REG_SZ
        def delete(key, name):
            if name not in values:
                raise FileNotFoundError
            del values[name]
        registry.QueryValueEx.side_effect = query
        registry.SetValueEx.side_effect = lambda key, name, zero, kind, value: values.update({name: value})
        registry.DeleteValue.side_effect = delete
        self.assertFalse(autostart.is_enabled())
        self.assertTrue(autostart.set_enabled(True))
        registry.CreateKeyEx.assert_called_once_with(registry.HKEY_CURRENT_USER, autostart.RUN_KEY,
                                                      0, registry.KEY_SET_VALUE)
        self.assertEqual(values[autostart.RUN_VALUE], subprocess.list2cmdline([str(self.exe)]))
        self.assertTrue(autostart.set_enabled(True))
        self.assertFalse(autostart.set_enabled(False))
        self.assertFalse(autostart.set_enabled(False))
        self.assertEqual(values, {"OtherApplication": "keep"})

    @unittest.skipUnless(os.name == "nt", "needs the Windows registry")
    def test_real_windows_registration_in_isolated_key(self):
        import uuid
        import winreg

        name = "Software\\ArknightsDesktopPet-Test-" + str(uuid.uuid4())
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, name):
            pass
        self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, name)
        with patch.object(autostart, "RUN_KEY", name):
            self.assertTrue(autostart.set_enabled(True))
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, name) as key:
                value, kind = winreg.QueryValueEx(key, autostart.RUN_VALUE)
            self.assertEqual(kind, winreg.REG_SZ)
            self.assertEqual(value, subprocess.list2cmdline([str(self.exe)]))
            self.assertFalse(autostart.set_enabled(False))
            self.assertFalse(autostart.is_enabled())

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("gio"), "needs Linux GIO")
    def test_gio_launches_literal_path_and_arguments(self):
        # Exercise the desktop parser's string, Exec-quoting and field-code layers.
        for special in ('空 格 %f= "`$\\', 'plain "quotes" $HOME', "line\nbreak"):
            with self.subTest(special=special):
                binary = self.root / ("test-" + special)
                output = self.root / "received"
                binary.write_text('#!/bin/sh\nprintf "%s" "$1" > "$2"\n')
                binary.chmod(0o755)
                with patch.object(autostart, "_command", return_value=[str(binary), special, str(output)]):
                    self.assertTrue(autostart.set_enabled(True))
                subprocess.run(["gio", "launch", str(autostart._entry_path())], check=True, timeout=10)
                for _ in range(50):
                    if output.exists():
                        break
                    time.sleep(.04)
                self.assertEqual(output.read_text(), special)
                output.unlink()


if __name__ == "__main__":
    unittest.main()
