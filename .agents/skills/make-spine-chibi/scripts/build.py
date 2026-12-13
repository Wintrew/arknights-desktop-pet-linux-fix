"""Build one or two Spine 3.8 chibis from measured JSON profiles and unmodified RGBA sheets."""
import argparse
import json
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from fitting import read_profile
from motion import HIP, REST, SHIN, SOLE, THIGH, clip
from spine_binary import encode
from viewer import build_preview

def make_rig(directory, skin, texture, size):
    name = skin["id"]
    folder = directory / name
    folder.mkdir()
    width, height = size
    copyfile(texture, folder / (name+".png"))
    fitted = dict(skin, texture=name+".png")
    (folder / (name+".profile.json")).write_text(
        json.dumps(fitted, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    atlas = [name+".png", f"size: {width},{height}", "format: RGBA8888",
             "filter: Linear,Linear", "repeat: none"]
    bones = [dict(name="root")]
    parts = {}

    def bone(key, parent, x=0, y=0, length=0):
        bones.append(dict(name=key, parent=parent, x=x, y=y, length=length))

    def map_uv(key, rect):
        x0,y0,x1,y1 = rect
        if not (0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height):
            raise ValueError(f"{key} exceeds the {width}x{height} sheet")
        w,h = x1-x0,y1-y0
        atlas.extend([key, "  rotate: false", f"  xy: {x0}, {y0}",
                      f"  size: {w}, {h}", f"  orig: {w}, {h}",
                      "  offset: 0, 0", "  index: -1"])

    def region(key, rect, pivot, scale, offset=(0,0)):
        map_uv(key, rect)
        x0,y0,x1,y1 = rect
        sx, sy = scale
        parts[key] = dict(x=round(offset[0]+((x0+x1)*.5-pivot[0])*sx, 5),
                          y=round(offset[1]+(pivot[1]-(y0+y1)*.5)*sy, 5),
                          width=round((x1-x0)*sx,5), height=round((y1-y0)*sy,5))

    def ribbons(prefix, data, inset):
        rect, (ox,oy), (sx,sy), mount = data
        top = prefix+"Hair"
        bone(top, "F_Head", *mount)
        x0,y0,x1,y1 = rect
        total = (y1-oy)*sy
        if not skin["articulated_hair"]:
            region(top,*data[:3])
            bone(prefix+"Tip", top, 0, -total)
            return
        # Long twin tails get an extra joint. Keep the short drill tails rigid.
        mid = total*.49
        flow = prefix+"Flow"
        first = len(bones)-1
        bone(flow,top,0,-mid)
        bone(prefix+"Tip", flow,0,mid-total)
        map_uv(top,rect)
        rows = [y0, oy] + [oy+(y1-oy)*t for t in (.22,.345,.435,.52,.615,.73,.80)] + [y1]
        triangles, vertices, uvs = [], [], []
        for xx,indices in ((x0,rows),(x1,reversed(rows))):
            for yy in indices:
                # The last rows narrow to avoid sampling the adjacent sleeve.
                x = xx-inset if xx==x1 and yy>=rows[-2] else xx
                dx,dy = (x-ox)*sx, (oy-yy)*sy
                uvs.extend([(x-x0)/(x1-x0),(yy-y0)/(y1-y0)])
                t = min(1,max(0, .5+(-dy-mid)/(total*.48)))
                t = t*t*(3-2*t)
                weights = [(first,dy,1-t),(first+1,dy+mid,t)]
                vertices.append(sum(w>0 for _,_,w in weights))
                for index,local_y,w in weights:
                    if w>0:
                        vertices.extend([index,round(dx,5),round(local_y,5),round(w,7)])
        for i in range(len(rows)-1):
            j = 2*len(rows)-i-1
            triangles.extend([i,i+1,j, j,i+1,j-1])
        parts[top] = dict(type="mesh",width=x1-x0,height=y1-y0,uvs=uvs,
                          triangles=triangles,vertices=vertices,hull=len(rows)*2)

    def chain(prefix, names, data, lengths, arm, inset=0):
        """Bind each row of the atlas strip to one or two consecutive bones."""
        (x0,y0,x1,y1), pivots, sx = data
        indices = {b["name"]:i for i,b in enumerate(bones)}
        links = [indices[prefix+j] for j in names]
        bend, end = pivots[1][1], pivots[2][1]
        start = [0, lengths[0], lengths[0]+lengths[1]]
        # Only bend the upper portion of each boot, keeping the tread rigid.
        upper, lower, last_span = bend-pivots[0][1], end-bend, y1-end
        elbow_band = min(.37*upper, .38*lower)
        wrist_band = min(.14*lower, .4*last_span) if arm else min(.28*lower, .65*last_span)
        def smooth(value):
            u = min(1., max(0., .5+value/2))
            return u*u*(3-2*u)

        def vertex(x, y):
            segment = 0 if y < bend else 1 if y < end else 2
            ox, oy = pivots[segment]
            nx, ny = pivots[segment+1] if segment < 2 else (ox,y1)
            mix = (y-oy)/(ny-oy)
            # Correct the small lean painted into the setup pose.
            local_x = (x-ox-(nx-ox)*max(0,mix))*sx
            distance = start[segment] + lengths[segment]*mix
            b = smooth((y-bend)/elbow_band)
            c = smooth((y-end)/wrist_band)
            weights = [(i,w) for i,w in enumerate((1-b,b-c,c)) if w>0]
            result = [len(weights)]
            for i,w in weights:
                result.extend([links[i], round(local_x,5), round(start[i]-distance,5),round(w,7)])
            return result

        def strip(joint, rows):
            # Put the hull first in perimeter order, so Spine editors also
            # see a valid convex outline. V is measured from the top edge.
            key = prefix+joint
            top, bottom = rows[0], rows[-1]
            map_uv(key, (x0,top,x1,bottom))
            triangles, uvs, vertices = [], [], []
            for edge, steps in [(x0,rows),(x1,reversed(rows))]:
                for y in steps:
                    x = edge
                    if edge==x0 and y<=bend:
                        x += inset
                    uvs.extend([round((x-x0)/(x1-x0),7),round((y-top)/(bottom-top),7)])
                    vertices.extend(vertex(x,y))
            for i in range(len(rows)-1):
                j = 2*len(rows)-i-1
                triangles.extend([i,i+1,j, j,i+1,j-1])
            parts[key] = dict(type="mesh", width=x1-x0, height=bottom-top, uvs=uvs,
                              vertices=vertices, triangles=triangles, hull=2*len(rows))

        shoulder = [y0, pivots[0][1], bend-elbow_band, bend-elbow_band/2, bend]
        forearm = [bend, bend+elbow_band/2, bend+elbow_band, end-wrist_band,
                   end-wrist_band/2, end]
        last = [end,end+wrist_band/2,end+wrist_band,y1]
        if arm:
            # Keep the hand slot local to the actual palm for the native grip code.
            strip(names[0], shoulder)
            strip(names[1], forearm)
            strip(names[2], last)
        else:
            strip(names[2], shoulder[:-1]+forearm[:-1]+last)

    bone("F_Waist", "root", 0, REST)
    bone("F_Chest", "F_Waist", 0, 48)
    bone("F_Head", "F_Chest", *skin["head"][3])
    region("F_Chest", *skin["outfit"])
    region("F_Head", *skin["head"][:3])
    a,b = skin["arm"]
    for i, side in enumerate("LR"):
        p,sign = "F_"+side+"_", 2*i-1
        bone(p+"Leg", "F_Waist", sign*HIP, 0)
        bone(p+"Calf", p+"Leg", 0, -THIGH)
        bone(p+"Foot", p+"Calf", 0, -SHIN, 22)
        bone(p+"Arm", "F_Chest", sign*skin["shoulder"], 23)
        bone(p+"Forearm", p+"Arm", 0, -a)
        bone(p+"Hand", p+"Forearm", 0, -b)
        bone(p+"Finger", p+"Hand", 0, -18)
        if skin["hair"][i] is not None:
            ribbons(p,skin["hair"][i],skin["tip_inset"][i])
        chain(p, ("Leg","Calf","Foot"), skin["legs"][i], (THIGH,SHIN,SOLE), False)
        chain(p, ("Arm","Forearm","Hand"), skin["arms"][i], (a,b,22), True,
              skin["sleeve_inset"][i])

    order = ["F_R_Hair","F_L_Hair","F_R_Foot","F_L_Foot","F_R_Arm","F_Chest",
             "F_R_Forearm","F_R_Hand","F_L_Arm","F_Head","F_L_Forearm","F_L_Hand"]
    order = [key for key in order if key in parts]
    for extra in skin["extras"]:
        key = "extra_" + extra["name"]
        region_data = extra["region"]
        bone(key, extra["parent"], *region_data[3])
        region(key, *region_data[:3])
        order.insert(order.index(extra["after"])+1 if extra.get("after") else 0, key)
    slots = [dict(name=k, bone=k, attachment=k) for k in order]
    rig = {
        "skeleton":{"spine":"3.8.99","x":-190,"y":0,"width":380,"height":460,"fps":60},
        "bones":bones, "slots":slots,
        "skins":[{"name":"default","attachments":{k:{k:v} for k,v in parts.items()}}],
        "animations":{key:clip(key, skin) for key in ("Move","Relax","Dance")}
    }
    # Keep the whole far arm behind both legs and the coat throughout the
    # walk. Mirroring preserves this depth order. All other clips use setup.
    behind = order.index("F_R_Foot")
    far_arm = ("F_R_Arm", "F_R_Forearm", "F_R_Hand")
    rig["animations"]["Move"]["drawOrder"] = [{
        "time": 0,
        "offsets": [{"slot": key, "offset": behind+i-order.index(key)}
                    for i, key in enumerate(far_arm)]
    }]
    (folder / (name+".json")).write_text(json.dumps(rig,separators=(",",":")),encoding="utf-8")
    (folder / (name+".skel")).write_bytes(encode(rig))
    (folder / (name+".atlas")).write_text("\n".join(atlas)+"\n",encoding="ascii")
    print(name, len(bones), "bones,",len(slots),"slots")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profiles", type=Path, nargs="+", help="One or two JSON files, lead first")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    if len(args.profiles) > 2:
        parser.error("Use one or two profiles per pack")
    out = args.out.resolve()
    if out.exists():
        parser.error(f"Choose a new output folder, {out} already exists")
    try:
        items = [read_profile(p, reply=i == 1) for i, p in enumerate(args.profiles)]
        labels = {s["id"]: s["label"] for s, _, _ in items}
        if len(labels) != len(items):
            raise ValueError("Character IDs must be different")
        out.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out.parent) as tmp:
            pack = Path(tmp) / "pack"
            pack.mkdir()
            for item in items:
                make_rig(pack, *item)
            build_preview(pack, labels)
            pack.rename(out)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(out / "preview.html")


if __name__ == "__main__":
    main()
