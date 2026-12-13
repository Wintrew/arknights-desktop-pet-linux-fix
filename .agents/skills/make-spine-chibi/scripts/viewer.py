"""Build an offline viewer for one or two Spine 3.8 rigs with regions and weighted meshes."""

import base64
import json
import re
from html import escape
from pathlib import Path

from motion import BPM
from spine_binary import draw_order


def _regions(atlas: Path) -> dict:
    entries = {}
    for line in atlas.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        key, sep, value = line.strip().partition(":")
        if not sep:
            entry = entries[key] = {}
        elif key in ("xy", "size"):
            entry[key] = [int(n) for n in value.split(",")]
        elif key == "rotate" and value.strip().lower() not in ("false", "0"):
            raise ValueError(f"{atlas} 包含旋转过的图集区域")
    return {name: item["xy"] + item["size"] for name, item in entries.items() if "xy" in item}


def _load_rig(directory: Path, name: str) -> dict:
    base = directory / name / name
    rig = json.loads(base.with_suffix(".json").read_text(encoding="utf-8-sig"))
    regions = _regions(base.with_suffix(".atlas"))
    skin = next(s for s in rig["skins"] if s["name"] == "default")
    parts = []
    slots = {slot["name"]: i for i, slot in enumerate(rig["slots"])}
    part_index = {}
    for i, slot in enumerate(rig["slots"]):
        key = slot.get("attachment")
        if not key:
            continue
        attachment = skin["attachments"][slot["name"]][key]
        region = attachment.get("path") or attachment.get("name") or key
        part_index[i] = len(parts)
        parts.append({**attachment, "bone": slot["bone"], "crop": regions[region]})

    clips = {}
    for action in ("Move", "Relax", "Dance"):
        animation = rig["animations"][action]
        tracks = animation.get("bones", {})
        orders = []
        for frame in animation.get("drawOrder", []):
            indices = draw_order(slots, frame.get("offsets", []))
            orders.append({"time": frame.get("time", 0),
                           "indices": [part_index[i] for i in indices if i in part_index]})
        duration = max(
            (frames[-1].get("time", 0) for track in tracks.values()
             for frames in track.values() if frames),
            default=0,
        )
        if orders:
            duration = max(duration, orders[-1]["time"])
        clips[action] = {"tracks": tracks, "duration": duration, "orders": orders}
    texture = base64.b64encode(base.with_suffix(".png").read_bytes()).decode("ascii")
    return {"id": name, "bones": rig["bones"], "parts": parts, "clips": clips, "png": texture}


def build_preview(directory: Path, labels: dict[str, str]) -> None:
    """Embed the rigs and textures in preview.html, preserving display order."""
    if len(labels) not in (1, 2):
        raise ValueError("请提供一个或两个角色")
    if any(not re.fullmatch(r"[a-z0-9_-]+", key) for key in labels):
        raise ValueError("角色 ID 只能包含小写字母、数字、下划线和短横线")

    rigs = [_load_rig(directory, key) for key in labels]
    names = {key: escape(label or key) for key, label in labels.items()}
    if len(names) == 1:
        name = next(iter(names.values()))
        cast = f'<span class="actor" title="{name}"><span>{name}</span></span>'
    else:
        cast = '<button data-value="" aria-pressed="true">双人</button>'
        for key, name in names.items():
            cast += (f'<button data-value="{key}" aria-pressed="false" class="actor" '
                     f'title="{name}"><span>{name}</span></button>')

    # Substitute once so a label cannot introduce another placeholder.
    values = {
        "TITLE": " × ".join(names.values()),
        "COUNT": str(len(rigs)),
        "CAST": cast,
        "BPM": str(BPM),
        "RIGS": json.dumps(rigs, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"),
    }
    page = re.sub(r"__(TITLE|COUNT|CAST|BPM|RIGS)__", lambda m: values[m[1]], HTML)
    (directory / "preview.html").write_text(page, encoding="utf-8")


HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 侧身动作预览</title>
<style>
  * { box-sizing: border-box; }
  :root { color: #192d3b; font: 14px/1.4 "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif; }
  body {
    margin: 0; min-height: 100vh; min-height: 100dvh; display: grid; place-items: center;
    background: #edf1f5; padding: clamp(8px, 2vw, 24px);
  }
  main {
    width: min(100%, 1000px); min-width: 0; border-radius: 22px; overflow: hidden;
    background: white; box-shadow: 0 14px 56px #20334314, 0 0 0 1px #20334310;
  }
  header, .tools, footer, .transport, .group, button, label, h1, #beat {
    display: flex; align-items: center;
  }
  header, .tools, footer, .transport { justify-content: space-between; padding-inline: 24px; gap: 12px; }
  header { padding-block: 15px; }
  h1, #cast > button:first-child { flex: none; }
  h1 { font-size: 18px; font-weight: 650; margin: 0; gap: 12px; }
  h1::before {
    content: ""; width: 6px; height: 20px; background: #11b6ae; border-radius: 3px;
    box-shadow: 8px 0 #ed7087; transform: skew(-13deg); margin-right: 7px;
  }
  button, label, input { cursor: pointer; user-select: none; touch-action: manipulation; }
  button, label { font: inherit; white-space: nowrap; }
  button { color: #45596b; background: none; border: none; padding: 8px 17px; border-radius: 8px; justify-content: center; gap: 6px; }
  button:hover { color: #006c72; }
  button:focus-visible, input:focus-visible { outline: 3px solid #0caba8; outline-offset: 2px; }
  .group { padding: 3px; border-radius: 11px; background: #eff3f6; }
  .group [aria-pressed="true"] { color: #152d3c; background: white; box-shadow: 0 1px 4px #19334422; font-weight: 600; }
  #cast, #cast .actor { min-width: 0; }
  #cast .actor { display: flex; align-items: center; gap: 6px; }
  #cast > button.actor { min-width: 7.5em; }
  #cast > span { padding: 6px 10px; }
  #cast .actor span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .actor::before { content: ""; flex: none; width: 7px; height: 7px; border-radius: 50%; background: #0ca9a3; }
  .actor + .actor::before { background: #dc506e; }
  .stage {
    border-block: 1px solid #e3e9ed;
    background: radial-gradient(ellipse at 24% 70%, #d8faf65e, transparent 56%),
                radial-gradient(ellipse at 76% 70%, #ffe2e866, transparent 56%), #fafbfd;
  }
  .tools { height: 49px; font-size: 13px; color: #465d6c; }
  #beat, .transport { font-variant-numeric: tabular-nums; }
  #beat { gap: 12px; }
  #beat b { color: #127972; font-size: 13px; }
  #count { border-left: 1px solid #cbd9df; padding-left: 12px; }
  label { gap: 8px; }
  #bones {
    appearance: none; margin: 0; width: 31px; height: 18px; background: #b4c2cb;
    border-radius: 12px; padding: 3px;
  }
  #bones::before { content: ""; display: block; width: 12px; height: 12px; border-radius: 50%; background: white; }
  #bones:checked { background: #098981; }
  #bones:checked::before { transform: translateX(13px); }
  canvas { display: block; width: 100%; height: clamp(270px, 100vh - 292px, 615px); height: clamp(270px, 100dvh - 292px, 615px); }
  .transport { padding-block: 17px; gap: 20px; }
  #play { background: #193643; color: white; min-width: 90px; height: 40px; gap: 10px; }
  #play:hover { background: #215162; }
  #play::before { content: ""; width: 4px; height: 12px; border-inline: 3px solid currentColor; }
  #play.paused::before { width: 0; height: 0; border: 6px solid transparent; border-left: 10px solid currentColor; border-right: none; }
  .timeline { position: relative; flex: 1; min-width: 0; height: 36px; --progress: 0%; }
  #rail {
    position: absolute; inset: 16px 7px; border-radius: 3px;
    background: linear-gradient(to right, #0b9389 var(--progress), #d4dee4 var(--progress));
  }
  #rail i { position: absolute; top: -7px; width: 1px; height: 18px; background: #a0b2be; }
  #rail i.active { background: #057970; width: 2px; }
  #time {
    appearance: none; position: absolute; inset: 0; background: transparent; margin: 0; width: 100%;
    height: 100%; touch-action: none; cursor: ew-resize; color: #16877e;
  }
  #time::-webkit-slider-thumb {
    appearance: none; width: 14px; height: 14px; border: 2px solid white; border-radius: 50%;
    background: currentColor; box-shadow: 0 0 0 1px #0b9389, 0 2px 4px #19364333;
  }
  #time::-moz-range-thumb { width: 10px; height: 10px; border: 2px solid white; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 1px #0b9389; }
  #time::-moz-range-track { background: transparent; }
  #clock { font-size: 13px; color: #506372; white-space: nowrap; }
  footer { padding-bottom: 20px; }
  #actions [aria-pressed="true"] { color: #026b66; }
  @media (max-width: 660px) {
    header, .tools, footer, .transport { padding-inline: 14px; gap: 10px; }
    button { padding-inline: 12px; }
    h1 { font-size: 16px; }
    canvas { height: clamp(235px, min(100dvh - 285px, 116vw), 530px); }
    main[data-count="2"] canvas { height: clamp(200px, min(100dvh - 285px, 74vw), 485px); }
    #play { min-width: 74px; }
  }
  @media (max-width: 530px) {
    main { border-radius: 16px; }
    header { padding-block: 12px; flex-wrap: wrap; }
    #cast { max-width: 100%; }
    #cast > button.actor { flex: 1 1 0; min-width: 0; }
    #cast:has(button) { width: 100%; }
    header button { padding-inline: 10px; }
    footer { flex-wrap: wrap; padding-bottom: 14px; }
    #actions { width: 100%; }
    #actions button { flex: 1; }
    .transport { padding-block: 12px; }
    #clock { font-size: 12px; }
  }
  @media (max-width: 380px) {
    header, .tools, footer, .transport { padding-inline: 10px; gap: 6px; }
    h1 { font-size: 14px; }
    h1::before { display: none; }
    button { padding-inline: 9px; font-size: 13px; }
    header button { padding-inline: 7px; }
    #beat { gap: 7px; }
    #count { padding-left: 7px; }
  }
</style>
</head>
<body>
<main data-count="__COUNT__">
  <header>
    <h1>侧身动作预览</h1>
    <div class="group" id="cast" role="group" aria-label="角色">__CAST__</div>
  </header>
  <section class="stage" aria-label="动作展示">
    <div class="tools">
      <div id="beat"><b>__BPM__ BPM</b><span id="count"></span></div>
      <label>显示骨骼<input id="bones" type="checkbox" role="switch"></label>
    </div>
    <canvas aria-label="侧身骨骼动画"></canvas>
  </section>
  <div class="transport">
    <button id="play">暂停</button>
    <div class="timeline">
      <div id="rail" aria-hidden="true"></div>
      <input id="time" type="range" min="0" step="0.001" value="0" aria-label="动画时间轴">
    </div>
    <span id="clock"></span>
  </div>
  <footer>
    <div class="group" id="actions" role="group" aria-label="动作">
      <button data-value="Move" aria-pressed="true">行走</button>
      <button data-value="Relax" aria-pressed="false">待机</button>
      <button data-value="Dance" aria-pressed="false">舞蹈</button>
    </div>
    <div class="group" id="speed" role="group" aria-label="播放速度">
      <button data-value="0.5" aria-pressed="false">0.5×</button>
      <button data-value="1" aria-pressed="true">1×</button>
    </div>
    <div class="group" id="facing" role="group" aria-label="朝向">
      <button data-value="-1" aria-pressed="false">← 朝左</button>
      <button data-value="1" aria-pressed="true">朝右 →</button>
    </div>
  </footer>
</main>
<script>
"use strict";
const rigs = __RIGS__;
const $ = id => document.getElementById(id);
const canvas = document.querySelector("canvas");
const ctx = canvas.getContext("2d");
const beatLength = 60 / __BPM__;
let selected = rigs, action = "Move", speed = 1, facing = 1;
let elapsed = 0, duration = 0, previous = null, pending = 0, activeBeat = -1;
let playing = true, seeking = false, ready = false;

function sample(keys, time, property, fallback = 0) {
  if (!keys?.length || time < (keys[0].time ?? 0)) return fallback;
  let lo = 0, hi = keys.length;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (keys[mid].time <= time) lo = mid;
    else hi = mid;
  }
  const a = keys[lo], b = keys[hi], start = a.time ?? 0;
  const first = a[property] ?? fallback;
  if (!b || a.curve === "stepped") return first;
  let delta = (b[property] ?? fallback) - first;
  if (property === "angle") delta -= Math.round(delta / 360) * 360;
  return first + delta * (time - start) / (b.time - start);
}

function poseAt(rig, t, view) {
  const {tracks} = rig.clips[action];
  const pose = Object.create(null);
  for (const bone of rig.bones) {
    const keys = tracks[bone.name] ?? {};
    const x = (bone.x ?? 0) + sample(keys.translate, t, "x");
    const y = (bone.y ?? 0) + sample(keys.translate, t, "y");
    const rotation = (bone.rotation ?? 0) + sample(keys.rotate, t, "angle");
    const sx = (bone.scaleX ?? 1) * sample(keys.scale, t, "x", 1);
    const sy = (bone.scaleY ?? 1) * sample(keys.scale, t, "y", 1);
    const parent = pose[bone.parent] ?? view;
    pose[bone.name] = parent.translate(x, y).rotateSelf(rotation).scaleSelf(sx, sy);
  }
  return pose;
}

// Spine 3.8 packs one influence count followed by (bone index, x, y, weight)
// tuples for each mesh vertex. Indices address the setup bone array, not slots.
function meshPoints(rig, part, pose) {
  const {vertices, points} = part;
  if (vertices.length === points.length) {
    // An unweighted mesh stores plain pairs in the slot bone's coordinates.
    const m = pose[part.bone];
    for (let i = 0; i < points.length; i += 2) {
      const lx = vertices[i], ly = vertices[i + 1];
      points[i] = m.a * lx + m.c * ly + m.e;
      points[i + 1] = m.b * lx + m.d * ly + m.f;
    }
    return points;
  }
  let cursor = 0;
  for (let i = 0; i < points.length; i += 2) {
    let x = 0, y = 0;
    const count = vertices[cursor++];
    for (let j = 0; j < count; j++) {
      const m = pose[rig.bones[vertices[cursor++]].name];
      const lx = vertices[cursor++], ly = vertices[cursor++], weight = vertices[cursor++];
      x += (m.a * lx + m.c * ly + m.e) * weight;
      y += (m.b * lx + m.d * ly + m.f) * weight;
    }
    points[i] = x;
    points[i + 1] = y;
  }
  return points;
}

function prepareMeshes(rig) {
  const meshes = rig.parts.filter(part => part.type === "mesh");
  if (!meshes.length) return;
  const source = document.createElement("canvas");
  source.width = rig.image.naturalWidth;
  source.height = rig.image.naturalHeight;
  const reader = source.getContext("2d", {willReadFrequently: true});
  reader.drawImage(rig.image, 0, 0);
  for (const part of meshes) {
    part.points = new Float64Array(part.uvs.length);
    part.texture = reader.getImageData(...part.crop);
  }
}

// Rasterize each mesh into one transparent layer. Independently antialiased
// Canvas clips would leave hairlines along edges shared by two triangles.
const layer = document.createElement("canvas");
const layerCtx = layer.getContext("2d");
let pixels;

function drawMesh(rig, part, pose) {
  const xy = meshPoints(rig, part, pose);
  const {triangles, uvs, texture} = part;
  const {width: tw, height: th, data: src} = texture;
  let left = canvas.width, right = 0, top = canvas.height, bottom = 0;
  for (let i = 0; i < xy.length; i += 2) {
    left = Math.min(left, xy[i]);
    right = Math.max(right, xy[i]);
    top = Math.min(top, xy[i + 1]);
    bottom = Math.max(bottom, xy[i + 1]);
  }
  const ox = Math.max(0, Math.floor(left)), oy = Math.max(0, Math.floor(top));
  const width = Math.min(canvas.width, Math.ceil(right)) - ox;
  const height = Math.min(canvas.height, Math.ceil(bottom)) - oy;
  if (width <= 0 || height <= 0) return;
  if (!pixels || width > pixels.width || height > pixels.height) {
    layer.width = Math.max(layer.width, Math.ceil(width / 64) * 64);
    layer.height = Math.max(layer.height, Math.ceil(height / 64) * 64);
    pixels = layerCtx.createImageData(layer.width, layer.height);
  }
  const dst = pixels.data, stride = pixels.width;
  dst.fill(0, 0, height * stride * 4);
  for (let i = 0; i < triangles.length; i += 3) {
    const a = 2 * triangles[i], b = 2 * triangles[i + 1], c = 2 * triangles[i + 2];
    const ax = xy[a] - ox, ay = xy[a + 1] - oy;
    const bx = xy[b] - xy[a], by = xy[b + 1] - xy[a + 1];
    const cx = xy[c] - xy[a], cy = xy[c + 1] - xy[a + 1];
    const det = bx * cy - by * cx;
    if (Math.abs(det) < 1e-8) continue;
    const x0 = Math.max(0, Math.floor(ax + Math.min(0, bx, cx)));
    const y0 = Math.max(0, Math.floor(ay + Math.min(0, by, cy)));
    const x1 = Math.min(width, Math.ceil(ax + Math.max(0, bx, cx)));
    const y1 = Math.min(height, Math.ceil(ay + Math.max(0, by, cy)));
    const du = uvs[b] - uvs[a], dv = uvs[b + 1] - uvs[a + 1];
    const eu = uvs[c] - uvs[a], ev = uvs[c + 1] - uvs[a + 1];
    for (let y = y0; y < y1; y++) {
      const dy = y + .5 - ay;
      for (let x = x0; x < x1; x++) {
        const dx = x + .5 - ax;
        const s = (dx * cy - dy * cx) / det, t = (dy * bx - dx * by) / det;
        if (s < -1e-8 || t < -1e-8 || s + t > 1 + 1e-8) continue;
        // Pixel centers and all four bilinear taps stay inside this atlas crop.
        const u = Math.max(0, Math.min(tw - 1, (uvs[a] + du * s + eu * t) * tw - .5));
        const v = Math.max(0, Math.min(th - 1, (uvs[a + 1] + dv * s + ev * t) * th - .5));
        const ix = Math.floor(u), iy = Math.floor(v), fx = u - ix, fy = v - iy;
        const p = (iy * tw + ix) * 4, q = ix + 1 < tw ? p + 4 : p;
        const step = iy + 1 < th ? tw * 4 : 0;
        const w0 = (1 - fx) * (1 - fy) * src[p + 3], w1 = fx * (1 - fy) * src[q + 3];
        const w2 = (1 - fx) * fy * src[p + step + 3], w3 = fx * fy * src[q + step + 3];
        const alpha = w0 + w1 + w2 + w3;
        if (alpha < .5) continue;
        const d = (y * stride + x) * 4;
        const under = dst[d + 3] * (1 - alpha / 255);
        for (let k = 0; k < 3; k++) {
          dst[d + k] = (src[p + k] * w0 + src[q + k] * w1 + src[p + step + k] * w2
            + src[q + step + k] * w3 + dst[d + k] * under) / (alpha + under);
        }
        dst[d + 3] = alpha + under;
      }
    }
  }
  layerCtx.putImageData(pixels, 0, 0, 0, 0, width, height);
  ctx.resetTransform();
  ctx.drawImage(layer, 0, 0, width, height, ox, oy, width, height);
}

// Keep framing fixed throughout each loop, including long hair and lifted feet.
function bounds(rig) {
  const clip = rig.clips[action];
  if (clip.box) return clip.box;
  let left = 0, right = 0, top = 0, bottom = 0;
  const samples = Math.max(24, Math.ceil(clip.duration * 60));
  for (let i = 0; i <= samples; i++) {
    const pose = poseAt(rig, i * clip.duration / samples, new DOMMatrix());
    for (const part of rig.parts) {
      if (part.type === "mesh") {
        const xy = meshPoints(rig, part, pose);
        for (let j = 0; j < xy.length; j += 2) {
          left = Math.min(left, xy[j]);
          right = Math.max(right, xy[j]);
          top = Math.max(top, xy[j + 1]);
          bottom = Math.min(bottom, xy[j + 1]);
        }
        continue;
      }
      const m = pose[part.bone].multiply(part.local);
      const dx = (Math.abs(m.a) * part.width + Math.abs(m.c) * part.height) / 2;
      const dy = (Math.abs(m.b) * part.width + Math.abs(m.d) * part.height) / 2;
      left = Math.min(left, m.e - dx);
      right = Math.max(right, m.e + dx);
      top = Math.max(top, m.f + dy);
      bottom = Math.min(bottom, m.f - dy);
    }
  }
  return clip.box = {center: (left + right) / 2, width: right - left, top, bottom};
}

function drawBones(rig, pose, ratio) {
  ctx.resetTransform();
  ctx.lineCap = "round";
  ctx.beginPath();
  for (const bone of rig.bones) {
    const joint = pose[bone.name], parent = pose[bone.parent];
    if (parent && bone.parent !== "root") {
      ctx.moveTo(parent.e, parent.f);
      ctx.lineTo(joint.e, joint.f);
    }
    if (bone.length) {
      ctx.moveTo(joint.e, joint.f);
      ctx.lineTo(joint.e + joint.a * bone.length, joint.f + joint.b * bone.length);
    }
  }
  ctx.strokeStyle = "#13293dcc";
  ctx.lineWidth = 4 * ratio;
  ctx.stroke();
  ctx.strokeStyle = "#81f8e6";
  ctx.lineWidth = 1.8 * ratio;
  ctx.stroke();
  ctx.lineWidth = 1.4 * ratio;
  ctx.strokeStyle = "#152a3e";
  ctx.fillStyle = "#ffe297";
  for (const joint of Object.values(pose)) {
    ctx.beginPath();
    ctx.arc(joint.e, joint.f, 3.2 * ratio, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
}

function render() {
  const ratio = window.devicePixelRatio || 1;
  const w = Math.round(canvas.clientWidth * ratio), h = Math.round(canvas.clientHeight * ratio);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  const boxes = selected.map(bounds);
  const top = Math.max(...boxes.map(box => box.top));
  const bottom = Math.min(...boxes.map(box => box.bottom));
  const column = Math.max(350, ...boxes.map(box => box.width + 22));
  const scale = Math.min(w * .95 / (column * selected.length), h * .92 / (top - bottom + 20));
  // The guide and both skeleton origins share exactly the same y = 0.
  const floor = h / 2 + (top + bottom - 20) * scale / 2;
  ctx.resetTransform();
  ctx.clearRect(0, 0, w, h);
  ctx.imageSmoothingQuality = "high";
  ctx.fillStyle = "#c3d0dc99";
  ctx.fillRect(w * .06, floor, w * .88, ratio);
  selected.forEach((rig, i) => {
    const center = w / 2 + (i - (selected.length - 1) / 2) * column * scale;
    const x = center - boxes[i].center * scale * facing;
    const view = new DOMMatrix().translate(x, floor).scale(scale * facing, -scale);
    const length = rig.clips[action].duration;
    // Keep both walks in phase even if the clips have different loop lengths.
    const t = duration ? elapsed / duration * length : 0;
    const pose = poseAt(rig, t, view);
    ctx.resetTransform();
    ctx.fillStyle = "#516b8321";
    ctx.beginPath();
    ctx.ellipse(x, floor, 73 * scale, 7 * scale, 0, 0, Math.PI * 2);
    ctx.fill();
    let ordered = rig.parts;
    for (const frame of rig.clips[action].orders) {
      if (frame.time > t) break;
      ordered = frame.parts;
    }
    for (const part of ordered) {
      if (part.type === "mesh") {
        drawMesh(rig, part, pose);
        continue;
      }
      ctx.setTransform(pose[part.bone].multiply(part.local));
      ctx.drawImage(rig.image, ...part.crop, -part.width / 2, -part.height / 2, part.width, part.height);
    }
    if ($("bones").checked) drawBones(rig, pose, ratio);
  });
}

function setTimeline() {
  const phase = duration ? elapsed / duration : 0;
  duration = Math.max(...selected.map(rig => rig.clips[action].duration));
  elapsed = phase * duration;
  $("time").max = duration;
  $("rail").replaceChildren();
  $("beat").style.visibility = action === "Dance" ? "visible" : "hidden";
  activeBeat = -1;
  if (action === "Dance") {
    const count = Math.ceil((duration - .001) / beatLength);
    for (let i = 0; i < count; i++) {
      const tick = document.createElement("i");
      tick.style.left = (100 * i * beatLength / duration) + "%";
      $("rail").append(tick);
    }
  }
}

function showTime() {
  if (!seeking) $("time").value = elapsed;
  $("rail").style.setProperty("--progress", (duration ? elapsed / duration * 100 : 0) + "%");
  $("clock").textContent = elapsed.toFixed(2) + " / " + duration.toFixed(2) + " 秒";
  const ticks = $("rail").children;
  const beat = Math.min(ticks.length - 1, Math.floor(elapsed / beatLength));
  if (beat !== activeBeat) {
    ticks[activeBeat]?.classList.remove("active");
    ticks[beat].classList.add("active");
    $("count").textContent = "第 " + (beat + 1) + " / " + ticks.length + " 拍";
    activeBeat = beat;
  }
}

function frame(now) {
  pending = 0;
  const running = playing && !seeking && duration > 0;
  if (running && previous !== null) elapsed = (elapsed + (now - previous) * speed / 1000) % duration;
  previous = running ? now : null;
  render();
  showTime();
  if (running) refresh();
}

function refresh() {
  if (ready && !pending) pending = requestAnimationFrame(frame);
}

function choose(id, apply) {
  const group = $(id);
  group.addEventListener("click", event => {
    const selected = event.target.closest("button");
    if (!selected || selected.getAttribute("aria-pressed") === "true") return;
    for (const button of group.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button === selected));
    }
    apply(selected.dataset.value);
    refresh();
  });
}
choose("cast", value => {
  selected = value ? rigs.filter(rig => rig.id === value) : rigs;
  document.querySelector("main").dataset.count = selected.length;
  setTimeline();
});
choose("actions", value => {
  action = value;
  elapsed = 0;
  previous = null;
  setTimeline();
});
choose("speed", value => { speed = Number(value); });
choose("facing", value => { facing = Number(value); });
$("play").addEventListener("click", () => {
  playing = !playing;
  previous = null;
  $("play").textContent = playing ? "暂停" : "播放";
  $("play").classList.toggle("paused", !playing);
  refresh();
});
$("time").addEventListener("pointerdown", event => {
  seeking = true;
  $("time").setPointerCapture(event.pointerId);
});
$("time").addEventListener("input", event => {
  elapsed = Number(event.target.value);
  previous = null;
  refresh();
});
$("time").addEventListener("lostpointercapture", () => {
  seeking = false;
  previous = null;
  refresh();
});
$("bones").addEventListener("change", refresh);
window.addEventListener("resize", refresh);
document.addEventListener("visibilitychange", () => { previous = null; });

setTimeline();
Promise.all(rigs.map(rig => {
  for (const clip of Object.values(rig.clips)) {
    for (const frame of clip.orders) frame.parts = frame.indices.map(i => rig.parts[i]);
  }
  // Spine is y-up, whereas each texture rectangle runs from top to bottom.
  for (const part of rig.parts) {
    if (part.type === "mesh") continue;
    part.width ??= part.crop[2];
    part.height ??= part.crop[3];
    part.local = new DOMMatrix().translate(part.x ?? 0, part.y ?? 0)
      .rotateSelf(part.rotation ?? 0).scaleSelf(part.scaleX ?? 1, -(part.scaleY ?? 1));
  }
  rig.image = new Image();
  rig.image.src = "data:image/png;base64," + rig.png;
  delete rig.png;
  return rig.image.decode().then(() => prepareMeshes(rig));
})).then(() => {
  ready = true;
  refresh();
}).catch(() => { document.querySelector(".stage").textContent = "角色贴图加载失败，请重新生成预览。"; });
</script>
</body>
</html>
"""
