"""Build independently distributable operator ZIPs for GitHub or manual installation."""

import argparse
from pathlib import Path
import sys
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from deskpet.animation.performances import PERFORMANCES
from deskpet.animation.role_assets import (
    PACK_REPOSITORY_PATH, PackError, build_role_pack, pack_filename, read_action_archive,
)
from deskpet.animation.roster import ROSTER


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / PACK_REPOSITORY_PATH,
                        help=f"destination directory (default: build/{PACK_REPOSITORY_PATH})")
    names = dict.fromkeys([*ROSTER, *(action.role for action in PERFORMANCES.values())])
    parser.add_argument("--role", action="append", choices=names, help="operator name; repeat to select several")
    args = parser.parse_args()
    try:
        args.output.mkdir(parents=True, exist_ok=True)
        for name in dict.fromkeys(args.role or names):
            if name in ROSTER:
                pack = build_role_pack(name, args.output)
                print(f"{name}  {pack.name}  {pack.stat().st_size / 1024 ** 2:.2f} MiB")
            for key, action in PERFORMANCES.items():
                if action.role != name:
                    continue
                source = ROOT / PACK_REPOSITORY_PATH / pack_filename(key)
                read_action_archive(source, key)
                pack = args.output / source.name
                if source.resolve() != pack.resolve():
                    copyfile(source, pack)
                print(f"{name}  {pack.name}  {pack.stat().st_size / 1024 ** 2:.2f} MiB")
    except (OSError, PackError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
