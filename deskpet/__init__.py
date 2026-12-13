from pathlib import Path

# Assets and the native library share the same layout in source and frozen builds.
ROOT = Path(__file__).resolve().parent.parent
APP_ICON = ROOT / "packaging" / "Amiya.png"
SUPPORT_GROUP = "978533157"
