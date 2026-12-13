"""Encode a single-skin rig for the project's Spine 3.8 binary reader."""

from struct import pack


def draw_order(slots, offsets):
    """Resolve Spine offsets against setup indices, preserving all other slots."""
    order = [None] * len(slots)
    moved = set()
    last = -1
    for item in offsets:
        index = slots[item["slot"]]
        position = index + item["offset"]
        if index <= last or not 0 <= position < len(order) or order[position] is not None:
            raise ValueError(f"Invalid Spine draw order at {item['slot']}")
        last = index
        moved.add(index)
        order[position] = index
    remaining = iter(i for i in range(len(slots)) if i not in moved)
    return [next(remaining) if i is None else i for i in order]


def encode(skeleton: dict) -> bytes:
    """Serialize setup transforms, attachments, bone timelines and draw order."""
    data = bytearray()

    def uint(value):
        while value >= 128:
            data.append((value & 127) | 128)
            value >>= 7
        data.append(value)

    def string(value):
        if value is None:
            uint(0)
            return
        encoded = value.encode("utf-8")
        uint(len(encoded) + 1)
        data.extend(encoded)

    def transform(item):
        data.extend(pack(">5f", item.get("rotation", 0), item.get("x", 0), item.get("y", 0),
                         item.get("scaleX", 1), item.get("scaleY", 1)))

    def mesh(name, item):
        uvs, triangles, vertices = item["uvs"], item["triangles"], item["vertices"]
        count = len(uvs) // 2
        if count < 3 or len(uvs) % 2:
            raise ValueError(f"Invalid UV pairs in mesh {name}")
        if not triangles or len(triangles) % 3 or any(not 0 <= i < count for i in triangles):
            raise ValueError(f"Invalid triangles in mesh {name}")
        data.extend(b"\xff" * 4)
        uint(count)
        data.extend(pack(f">{len(uvs)}f", *uvs))
        uint(len(triangles))
        data.extend(pack(f">{len(triangles)}H", *triangles))

        # Spine JSON interleaves each bone index with its local x, y and weight.
        weighted = len(vertices) != len(uvs)
        data.append(weighted)
        if weighted:
            cursor = 0
            for _ in range(count):
                if cursor >= len(vertices):
                    raise ValueError(f"Missing vertex in mesh {name}")
                influences = vertices[cursor]
                cursor += 1
                if influences < 1 or cursor + 4 * influences > len(vertices):
                    raise ValueError(f"Invalid influence count in mesh {name}")
                uint(influences)
                for _ in range(influences):
                    bone, x, y, weight = vertices[cursor:cursor + 4]
                    cursor += 4
                    if not 0 <= bone < len(skeleton["bones"]):
                        raise ValueError(f"Invalid bone index {bone} in mesh {name}")
                    uint(bone)
                    data.extend(pack(">3f", x, y, weight))
            if cursor != len(vertices):
                raise ValueError(f"Extra vertex data in mesh {name}")
        else:
            data.extend(pack(f">{len(vertices)}f", *vertices))
        uint(item.get("hull", 0))
        uint(0)  # No editor edges.
        data.extend(pack(">2f", item["width"], item["height"]))

    header = skeleton.get("skeleton", {})
    string(header.get("hash"))
    string(header.get("spine", "3.8.99"))
    data.extend(pack(">4f", header.get("x", 0), header.get("y", 0),
                     header.get("width", 0), header.get("height", 0)))

    skin, = skeleton["skins"]
    if skin["name"] != "default" or not skin["attachments"]:
        raise ValueError("A nonempty default skin is required")
    attachments = skin["attachments"]
    # Spine stores mesh dimensions only in files with nonessential data enabled.
    has_mesh = any(item.get("type") == "mesh"
                   for group in attachments.values() for item in group.values())
    data.append(has_mesh)
    if has_mesh:
        data.extend(pack(">f", header.get("fps", 30)))
        string(header.get("images"))
        string(header.get("audio"))
    # Attachment and atlas names are one-based string references, with 0 for null.
    names = {}
    for regions in attachments.values():
        for name, region in regions.items():
            names.setdefault(name, len(names) + 1)
            if region.get("path"):
                names.setdefault(region["path"], len(names) + 1)
    uint(len(names))
    for name in names:
        string(name)

    bones = {}
    uint(len(skeleton["bones"]))
    for index, bone in enumerate(skeleton["bones"]):
        string(bone["name"])
        if index:
            uint(bones[bone["parent"]])
        bones[bone["name"]] = index
        transform(bone)
        data.extend(pack(">3f", 0, 0, bone.get("length", 0)))  # Shear X/Y, length.
        data.extend(bytes(2))  # Normal inheritance, no skin requirement.
        if has_mesh:
            data.extend(bytes(4))  # Default editor bone color.

    slots = {}
    uint(len(skeleton["slots"]))
    for index, slot in enumerate(skeleton["slots"]):
        slots[slot["name"]] = index
        string(slot["name"])
        uint(bones[slot["bone"]])
        data.extend(b"\xff" * 8)  # White tint, no dark tint.
        uint(names[slot["attachment"]] if slot.get("attachment") else 0)
        uint(0)  # Normal blending.

    data.extend(bytes(3))  # IK, transform and path constraint counts.
    uint(len(attachments))
    for slot, group in attachments.items():
        uint(slots[slot])
        uint(len(group))
        for name, item in group.items():
            kind = item.get("type", "region")
            if kind not in ("region", "mesh"):
                raise ValueError(f"Unsupported attachment type {kind}: {name}")
            uint(names[name])
            uint(0)  # Use attachment key as name.
            data.append(2 if kind == "mesh" else 0)
            uint(names.get(item.get("path"), 0))
            if kind == "mesh":
                mesh(name, item)
            else:
                transform(item)
                data.extend(pack(">2f", item["width"], item["height"]))
                data.extend(b"\xff" * 4)
    data.extend(bytes(2))  # No additional skins or event definitions.

    timeline_ids = {"rotate": 0, "translate": 1, "scale": 2}
    uint(len(skeleton["animations"]))
    for name, animation in skeleton["animations"].items():
        string(name)
        uint(0)  # Slot timelines.
        uint(len(animation["bones"]))
        for bone, timelines in animation["bones"].items():
            uint(bones[bone])
            uint(len(timelines))
            for kind, frames in timelines.items():
                if not frames:
                    raise ValueError(f"Empty timeline: {name}/{bone}/{kind}")
                data.append(timeline_ids[kind])
                uint(len(frames))
                for index, frame in enumerate(frames):
                    time = frame.get("time", 0)
                    if kind == "rotate":
                        data.extend(pack(">2f", time, frame.get("angle", 0)))
                    else:
                        default = 1 if kind == "scale" else 0
                        data.extend(pack(">3f", time, frame.get("x", default), frame.get("y", default)))
                    if index < len(frames) - 1:
                        data.append(0)  # Linear interpolation to the next key.
        data.extend(bytes(4))  # IK, transform, path and deform timelines.
        frames = animation.get("drawOrder", [])
        uint(len(frames))
        for frame in frames:
            offsets = frame.get("offsets", [])
            draw_order(slots, offsets)  # Check destinations before serializing.
            data.extend(pack(">f", frame.get("time", 0)))
            uint(len(offsets))
            for item in offsets:
                uint(slots[item["slot"]])
                # Spine reads negative offsets as two's-complement varints.
                uint(item["offset"] & 0xffffffff)
        uint(0)  # Event timeline.
    return bytes(data)
