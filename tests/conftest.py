"""Headless bootstrap shared by every pytest module."""
import os
import tempfile

# Tests only need raster output. The built-in input method also keeps the
# system fcitx5 Qt6 plugin out of the process: its asynchronous D-Bus
# callbacks crash Qt 6.12 whenever the platform plugin is loaded. The session
# usually exports QT_IM_MODULE=fcitx, so this must override instead of default.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QT_IM_MODULE"] = "qt"

# Keep the real data directory out of the suite: installed role packs there
# would start a background import that disables the pickers under test.
_session = tempfile.mkdtemp(prefix="deskpet-tests-")
os.environ["XDG_DATA_HOME"] = os.path.join(_session, "data")
os.environ["XDG_CONFIG_HOME"] = os.path.join(_session, "config")
os.makedirs(os.environ["XDG_DATA_HOME"], exist_ok=True)
os.makedirs(os.environ["XDG_CONFIG_HOME"], exist_ok=True)
