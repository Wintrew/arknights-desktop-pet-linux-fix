"""Validate measured profile coordinates before generating Spine geometry."""

import json
from math import isfinite
from pathlib import Path
import re
from struct import unpack


def check(ok, field, reason):
    if not ok:
        raise ValueError(f"{field}: {reason}")


def array(items, n, field):
    check(isinstance(items, list) and len(items) == n, field, f"expected {n} entries")
    return items


def numbers(items, n, field, positive=False):
    for x in array(items, n, field):
        check(type(x) in (int, float) and isfinite(x) and (not positive or x > 0),
              field, "expected positive numbers" if positive else "expected finite numbers")
    return items


def identifier(name, field):
    check(isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name),
          field, "use 1-64 lowercase letters, digits, _ or -, starting with a letter or digit")
    check(not re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", name), field, "reserved file name")


def read_profile(path: Path, reply=False):
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(profile, dict), path, "expected a JSON object")
    required = {"id", "texture", "head", "outfit", "arms", "legs"}
    missing = required - profile.keys()
    check(not missing, path, f"missing {', '.join(sorted(missing))}")
    identifier(profile["id"], "id")
    defaults = dict(label=profile["id"], shoulder=32, arm=[47, 51], hair=[None, None],
                    spring=1, reply=reply, articulated_hair=False, extras=[],
                    sleeve_inset=[0, 0], tip_inset=[0, 0])
    unknown = profile.keys() - required - defaults.keys()
    check(not unknown, path, f"unknown fields {', '.join(sorted(unknown))}")
    s = {**defaults, **profile}
    check(isinstance(s["label"], str) and s["label"].strip(), "label", "expected display text")
    check(isinstance(s["texture"], str) and s["texture"], "texture", "expected PNG path")
    texture = path.parent / s["texture"]
    with texture.open("rb") as src:
        header = src.read(26)
    check(len(header) == 26 and header[:8] == b"\x89PNG\r\n\x1a\n"
          and header[12:16] == b"IHDR" and header[25] == 6, texture, "expected an RGBA PNG")
    width, height = unpack(">II", header[16:24])

    def piece(data, field, limb=False, inset=0):
        rect, pivot, scale, *mount = array(data, 3 if limb else 4, field)
        left, top, right, bottom = array(rect, 4, field)
        check(all(type(v) is int for v in rect) and 0 <= left < right <= width
              and 0 <= top < bottom <= height, field, f"invalid rectangle for {width}x{height}")
        check(0 <= inset < right-left, field, "inset must be smaller than the width")
        prev = top
        for point in array(pivot, 3, field) if limb else [pivot]:
            x, y = numbers(point, 2, field)
            check(left <= x < right and prev < y < bottom and type(y) is int,
                  field, "pivots must be inside the rectangle with increasing integer Y")
            prev = y
        if limb:
            numbers([scale], 1, field, positive=True)
        else:
            numbers(scale, 2, field, positive=True)
            numbers(mount[0], 2, field)

    for key in ("articulated_hair", "reply"):
        check(type(s[key]) is bool, key, "expected true or false")
    numbers([s["spring"]], 1, "spring")
    numbers([s["shoulder"]], 1, "shoulder", positive=True)
    numbers(s["arm"], 2, "arm", positive=True)
    for key in ("head", "outfit"):
        piece(s[key], key)
    for key in ("sleeve_inset", "tip_inset"):
        numbers(s[key], 2, key)
    for key in ("hair", "arms", "legs"):
        for i, part in enumerate(array(s[key], 2, key)):
            if key == "hair" and part is None:
                continue
            inset = {"hair": s["tip_inset"], "arms": s["sleeve_inset"], "legs": [0, 0]}
            piece(part, f"{key}[{i}]", key != "hair", inset[key][i])
    check(isinstance(s["extras"], list), "extras", "expected an array")
    names = set()
    for i, extra in enumerate(s["extras"]):
        field = f"extras[{i}]"
        check(isinstance(extra, dict), field, "expected an object")
        identifier(extra.get("name"), field)
        check(extra["name"] not in names, field, "duplicate accessory name")
        names.add(extra["name"])
        check(extra.get("parent") in ("F_Waist", "F_Chest", "F_Head"), field, "invalid parent")
        check(extra.get("after") in (None, "F_Chest", "F_Head"), field, "invalid draw layer")
        piece(extra.get("region"), field)
    return s, texture, (width, height)
