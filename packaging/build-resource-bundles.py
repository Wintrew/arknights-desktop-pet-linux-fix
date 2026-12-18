"""Wrap the original operator and room ZIPs for offline installation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]


def build(kind, directory, packages, version):
    target = directory / f"Arknights-{kind}-{version}.zip"
    if not packages:
        raise ValueError(f"No {kind} packages found")
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        staged = Path(temp) / target.name
        with ZipFile(staged, "x") as bundle:
            # Path ordering differs between Windows and POSIX for mixed-case theme IDs.
            for source, digest in sorted(packages.items(), key=lambda item: item[0].name.casefold()):
                data = source.read_bytes()
                if digest and sha256(data).hexdigest() != digest:
                    raise ValueError(f"Catalog mismatch for {source}")
                with ZipFile(source) as package:
                    if package.testzip() or not package.namelist():
                        raise ValueError(f"Invalid package {source}")
                # Preserve each ZIP byte-for-byte without recompressing it.
                entry = ZipInfo(source.name)
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                bundle.writestr(entry, data)
        staged.replace(target)
    print(target.name, len(packages), target.stat().st_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "bundles")
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    version = (ROOT / "packaging/VERSION").read_text(encoding="ascii").strip()
    operators = {p: None for p in (ROOT / "role-packs/v2").glob("*.zip")}
    catalog = json.loads((ROOT / "assets/rooms/catalog.json").read_bytes())
    rooms = {ROOT / "room-packs/v1" / (r["id"]+".zip"): r["sha256"] for r in catalog["themes"]}
    build("Operators", output, operators, version)
    build("Rooms", output, rooms, version)


if __name__ == "__main__":
    main()
