"""Manage this installation's login item for the current desktop user."""

import configparser
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import NamedTemporaryFile
from xml.parsers.expat import ExpatError

from deskpet import ROOT

APP_ID = "io.github.tangjiewei0336.arknights-desktop-pet"
AGENT_LABEL = APP_ID + ".login"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "ArknightsDesktopPet"


def _command():
    """生成登录后启动当前桌宠所需的可执行文件路径和参数。"""
    # Resolving a virtualenv's interpreter symlink would lose its site-packages.
    exe = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        if sys.platform == "darwin" and exe.parent.name == "MacOS" and exe.parents[2].suffix == ".app":
            return ["/usr/bin/open", str(exe.parents[2])]
        return [str(exe)]
    if sys.platform == "win32" and exe.with_name("pythonw.exe").is_file():
        exe = exe.with_name("pythonw.exe")
    return [str(exe), str(ROOT / "pet.py")]


def _entry_path():
    """返回 macOS 或 Linux 下该桌宠的登录项配置路径。"""
    if sys.platform == "darwin":
        return Path.home() / "Library/LaunchAgents" / (AGENT_LABEL + ".plist")
    if sys.platform.startswith("linux"):
        config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
        if not config.is_absolute():
            config = Path.home() / ".config"
        return config / "autostart" / (APP_ID + ".desktop")
    raise ValueError("当前系统不支持开机启动。")


def _desktop_arg(arg):
    """按桌面入口文件的转义规则引用单个 Exec 参数。"""
    # Exec quoting is parsed after the desktop-entry string escapes.
    quoted = "".join("\\" + c if c in '"`$\\' else c for c in arg)
    quoted = quoted.replace("\\", "\\\\").replace("%", "%%")
    return '"' + quoted.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t") + '"'


def _desktop_exec(command):
    """将启动命令编码为 Linux 桌面入口的 Exec 字段。"""
    # Some launchers validate the first token before expanding literal %%.
    # The Exec specification also excludes '=' in the executable path.
    if "%" in command[0] or "=" in command[0]:
        command = ["/bin/sh", "-c", 'exec "$0" "$@"', *command]
    return " ".join(_desktop_arg(arg) for arg in command)


def _write_entry(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(payload)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def install_menu_launcher(icon):
    """在当前 Linux 用户的应用菜单注册便携包及其图标。"""
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = Path.home() / ".local/share"
    launcher = data / "applications" / f"{APP_ID}.desktop"
    icon_field = str(icon).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    payload = ("[Desktop Entry]\nType=Application\nName=Arknights Desktop Pet\n"
               f"Name[zh_CN]=明日方舟桌宠\nExec={_desktop_exec(_command())}\nIcon={icon_field}\n"
               "Terminal=false\nCategories=Utility;\nStartupWMClass=ArknightsDesktopPet\n").encode("utf-8")
    _write_entry(launcher, payload)
    return launcher


def is_enabled():
    """查询当前可执行文件是否已写入系统的桌宠登录项。"""
    command = _command()
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, kind = winreg.QueryValueEx(key, RUN_VALUE)
            return kind == winreg.REG_SZ and value == subprocess.list2cmdline(command)
        data = _entry_path().read_bytes()
    except FileNotFoundError:
        return False
    if sys.platform == "darwin":
        try:
            entry = plistlib.loads(data)
        except (plistlib.InvalidFileException, ExpatError, ValueError):
            return False
        return (isinstance(entry, dict) and entry.get("Label") == AGENT_LABEL
                and entry.get("ProgramArguments") == command and entry.get("RunAtLoad") is True
                and not entry.get("Disabled", False))
    settings = configparser.ConfigParser(interpolation=None)
    try:
        settings.read_string(data.decode("utf-8"))
        entry = settings["Desktop Entry"]
        return (entry.get("Type") == "Application" and entry.get("Exec") == _desktop_exec(command)
                and not entry.getboolean("Hidden", False)
                and entry.getboolean("X-GNOME-Autostart-enabled", True))
    except (configparser.Error, UnicodeError, KeyError, ValueError):
        return False


def set_enabled(enabled):
    """安装或删除系统登录项，操作失败时将异常交给设置界面处理。"""
    command = _command()
    if sys.platform == "win32":
        import winreg
        if enabled:
            value = subprocess.list2cmdline(command)
            if len(value.encode("utf-16-le")) // 2 > 260:
                raise ValueError("Windows 登录启动命令最长为 260 个字符，请将桌宠移到较短的路径。")
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, value)
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass
    else:
        path = _entry_path()
        if not enabled:
            path.unlink(missing_ok=True)
            return False
        if sys.platform == "darwin":
            exe = Path(sys.executable).resolve()
            if getattr(sys, "frozen", False) and (
                "AppTranslocation" in exe.parts or
                (exe.is_relative_to("/Volumes") and os.statvfs(exe).f_flag & os.ST_RDONLY)
            ):
                raise ValueError("请先把桌宠拖入「应用程序」，从那里打开后再开启开机启动。")
            entry = {"Label": AGENT_LABEL, "ProgramArguments": command, "RunAtLoad": True,
                     "LimitLoadToSessionType": "Aqua"}
            if command[0] == "/usr/bin/open":
                entry["AssociatedBundleIdentifiers"] = [APP_ID]
            payload = plistlib.dumps(entry)
        else:
            payload = ("[Desktop Entry]\nType=Application\nName=Arknights Desktop Pet\n"
                       f"Name[zh_CN]=明日方舟桌宠\nTerminal=false\nExec={_desktop_exec(command)}\n").encode()
        _write_entry(path, payload)
    return is_enabled()
