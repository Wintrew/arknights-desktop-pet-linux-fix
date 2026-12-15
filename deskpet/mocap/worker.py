"""Optional MediaPipe process. Emit device names and pose values, never images."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import sys
from threading import Event, Thread
import time


def _visible(point):
    return _inside(point) and (point.visibility is None or point.visibility >= .5) and (
        point.presence is None or point.presence >= .5)


def _inside(point):
    # A high visibility score does not guarantee an in-frame landmark.
    return 0. <= point.x <= 1. and 0. <= point.y <= 1.


def _gesture(points):
    """Separate upright and horizontal open fingers from a closed hand."""
    wrist = points[0]
    extended = []
    for i in (8, 12, 16, 20):
        base, middle, tip = points[i-3], points[i-2], points[i]
        # A foreshortened but straight finger can have a small wrist-to-tip
        # distance. Check the two segments in 3D before accepting it.
        a = tuple(m-b for m, b in zip(middle, base))
        b = tuple(t-m for t, m in zip(tip, middle))
        if (sum(x*y for x, y in zip(a, b)) > .55*math.hypot(*a)*math.hypot(*b)
                and math.dist(wrist, tip) > 1.10*math.dist(wrist, middle)):
            extended.append(tuple(t-b for t, b in zip(tip, base)))
    if len(extended) < 3:
        return ""
    # Measure from the knuckles. A bent wrist can be upright while the
    # fingers are pointing out towards the camera to pat a head.
    x, y, z = map(sum, zip(*extended))
    horizontal = math.hypot(x, z)
    if -y > horizontal:
        return "open"
    if abs(y) < .9 * horizontal:
        return "down"
    return ""


class ShoulderTrack:
    """Short-lived, per-stream geometry keyed by anatomical pose landmark IDs."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.source = self.stamp = self.last_pair = None
        self.sides = ()
        self.span = self.lean = 0.
        self.wrists = {}
        self.palm_offsets = {}

    def update(self, now, pose, xy, width, height, mirror):
        shoulders = {i: xy(pose[i]) for i in (11, 12) if pose and _visible(pose[i])}
        source = (width, height, mirror)
        if not shoulders or source != self.source or not 0. < now-self.stamp <= .35:
            self.reset()
        if len(shoulders) == 2:
            sides = tuple(sorted(shoulders, key=lambda i: shoulders[i][0]))
            a, b = (shoulders[i] for i in sides)
            span = math.dist(a, b)
            if span < .09 * width:
                self.reset()
                return {}
            # Filter scale only. Using the current shoulder positions keeps a
            # lateral shift of the whole person out of both arm movements.
            if sides == self.sides and .6*self.span <= span <= 1.6*self.span:
                span = self.span + (span-self.span)*(1.-math.exp(-10.*(now-self.last_pair)))
            else:
                self.wrists.clear()
                self.palm_offsets.clear()
            self.span, self.lean = span, _slope(a, b)
            self.sides, self.last_pair = sides, now
        elif self.last_pair is None or now-self.last_pair > 1.:
            self.reset()
            return {}
        self.source, self.stamp = source, now
        return shoulders

    def match(self, pose, shoulders, hands, xy, nose):
        # Keep a distinct anatomical identity even when a hand passes the
        # midpoint between the shoulders, or the detector reorders its hands.
        wrists = {i: xy(pose[i+4]) for i in self.sides if _inside(pose[i+4])}
        scores, anchors = {}, {}
        for j, hand in enumerate(hands):
            root = xy(hand[0])
            near = nose is not None and math.dist(root, nose) < .52*self.span
            # Do not use a collapsed or edge-on landmark cluster to infer a
            # side from shoulder proximity alone.
            spread = math.dist(xy(hand[5]), xy(hand[17])) / self.span
            for i in shoulders:
                relative = tuple((p-s)/self.span for p, s in zip(root, shoulders[i]))
                distance = math.dist(root, wrists[i])/self.span if i in wrists else math.inf
                last = self.wrists.get(i)
                delta = math.dist(last[1], relative) if last and self.stamp-last[0] <= .25 else math.inf
                if distance < (.32 if near else .48) and _visible(pose[i+4]):
                    score = distance
                elif distance <= .18 and delta <= .3:
                    # A weak body wrist alone cannot keep renewing its history.
                    scores[i, j] = distance
                    continue
                elif (near or spread >= .035) and delta < .25:
                    score = .18 + delta
                elif near and math.hypot(*relative) < 1.15:
                    # When leaning, the nose can lie well to one side of the
                    # shoulder midpoint. A wrist beside it may still be on
                    # the opposite half of the frame from its own shoulder.
                    sign = 1 if i == self.sides[1] else -1
                    side = sign*(root[0]-nose[0])/self.span
                    if side < .065 and (not _visible(pose[i+4]) or distance > .65):
                        continue
                    score = .65 + .2*min(1., distance) - max(-.2, min(.2, side))
                elif spread >= .035 and len(shoulders) == 2 and math.hypot(*relative) < 1.25:
                    # Both pose wrists can disappear while the hand detector
                    # still sees two well separated palms.
                    score = 1.1 + math.hypot(*relative)
                else:
                    continue
                scores[i, j] = score
                anchors[i, j] = relative

        matches, ambiguous = {}, set()
        for (i, j), score in scores.items():
            # Require a unique nearest candidate in both directions. Include
            # weak pose wrists when checking for a possible wrist crossing.
            other = self.sides[1] if i == self.sides[0] else self.sides[0]
            overlap = any(k != j and math.dist(xy(hand[0]), xy(hands[j][0])) < .08*self.span
                          for k, hand in enumerate(hands))
            collision = (other in wrists and i in wrists
                         and (_visible(pose[i+4]) or _visible(pose[other+4]))
                         and math.dist(wrists[i], wrists[other]) < .08*self.span
                         and math.dist(wrists[i], xy(hands[j][0])) < .48*self.span)
            if overlap or collision or any(d < score+.08 for (a, b), d in scores.items() if (a == i) != (b == j)):
                ambiguous.add(i)
                continue
            if (i, j) in anchors:
                self.wrists[i] = self.stamp, anchors[i, j]
            matches[i] = hands[j]
        return matches, ambiguous - matches.keys()

    def palm_from_wrist(self, i, wrist):
        # Preserve the palm-centre reference through brief hand-detector
        # dropouts, then progressively return to the measured pose wrist.
        if i not in self.palm_offsets:
            return wrist
        stamp, offset = self.palm_offsets[i]
        age = self.stamp-stamp
        weight = max(0., min(1., (.35-age)/.20))
        return tuple(p + weight*d*self.span for p, d in zip(wrist, offset))


def _hands(out, pose, hands, xy, width, height, tracker, shoulders, nose):
    out["lean"] = tracker.lean
    arm = 1.5*tracker.span
    base = (0, 5, 9, 13, 17)
    seen = len(hands)
    hands = [hand for hand in hands if len(hand) >= 21 and all(_visible(hand[j]) for j in base)]
    assigned, ambiguous = tracker.match(pose, shoulders, hands, xy, nose)
    for i, name in zip(tracker.sides, ("left", "right")):
        if i not in shoulders:
            continue
        sx, sy = shoulders[i]
        view = dict(left=sx/arm, right=(width-sx)/arm, top=sy/arm)
        elbow = pose[i+2]
        if _visible(elbow):
            ex, ey = xy(elbow)
            view["elbow"] = ((ex-sx)/arm, (ey-sy)/arm)
        out[name + "_view"] = view
        wrist = palm = None
        gesture = ""
        if i in assigned:
            hand = assigned[i]
            wrist = xy(hand[0])
            points = [(*xy(p), p.z*width) for p in hand]
            palm = tuple(sum(points[j][axis] for j in base)/5 for axis in range(2))
            # Compensate small differences between the two wrist detectors
            # as well as the natural displacement from wrist to palm centre.
            reference = xy(pose[i+4]) if _visible(pose[i+4]) else wrist
            if math.dist(reference, wrist) > .25*tracker.span:
                reference = wrist
            offset = tuple((p-w)/tracker.span for p, w in zip(palm, reference))
            tracker.palm_offsets[i] = tracker.stamp, offset
            if all(_visible(hand[j]) for j in (6, 8, 10, 12, 14, 16, 18, 20)):
                gesture = _gesture(points)
        elif _visible(pose[i+4]):
            marker = pose[i+4]
            palm = tracker.palm_from_wrist(i, xy(marker))
            if (i not in ambiguous and seen == len(assigned)
                    and all(v is None or v >= .8 for v in (marker.visibility, marker.presence))):
                wrist = xy(marker)
        if palm:
            x, y = ((a-b)/arm for a, b in zip(palm, shoulders[i]))
            out[name] = dict(x=x, y=y, gesture=gesture)
            if nose is not None and wrist is not None:
                out[name]["nose_distance"] = math.dist(wrist, nose)/tracker.span


def _slope(a, b):
    return math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))


def _outline(pose, hands, aspect, mirror):
    """Keep raw visible points even when there is no usable shoulder pair."""
    def point(p):
        if p is not None and _visible(p):
            return (1.-p.x if mirror else p.x), p.y
        return None

    body = [None] * 25
    if pose:
        for i in (0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24):
            if i < len(pose):
                body[i] = point(pose[i])
    fingers = [[point(hand[i]) if i < len(hand) else None for i in range(21)] for hand in hands[:2]]
    return dict(aspect=aspect, body=body, hands=fingers)


def motion_frame(timestamp, width, height, pose_result, face_result, hand_result, mirror, tracker=None):
    """Convert model observations to screen-space controls, in degrees and arm lengths."""
    def xy(p):
        return (1.-p.x if mirror else p.x)*width, p.y*height

    pose = pose_result.pose_landmarks[0] if pose_result.pose_landmarks else None
    face = face_result.face_landmarks[0] if face_result.face_landmarks else None
    if tracker is None:
        tracker = ShoulderTrack()
    shoulders = tracker.update(timestamp, pose, xy, width, height, mirror)
    out = dict(timestamp=timestamp, tracked=face is not None or bool(shoulders),
               outline=_outline(pose, hand_result.hand_landmarks, width/height, mirror))
    if shoulders:
        tip = face[1] if face and _visible(face[1]) else pose[0]
        nose = xy(tip) if _visible(tip) else None
        _hands(out, pose, hand_result.hand_landmarks, xy, width, height, tracker, shoulders, nose)
    if face:
        eyes = (face[33], face[263])
    elif shoulders and _visible(pose[2]) and _visible(pose[5]):
        eyes = (pose[2], pose[5])
    else:
        eyes = ()
    if eyes:
        out["tilt"] = _slope(*sorted(map(xy, eyes))) - out.get("lean", 0.)
    if face_result.facial_transformation_matrixes:
        matrix = face_result.facial_transformation_matrixes[0]
        out["nod"] = math.degrees(math.atan2(-matrix[1][2], matrix[2][2]))
    if face_result.face_blendshapes:
        scores = {item.category_name: item.score for item in face_result.face_blendshapes[0]}
        for key, prefix in (("blink", "eyeBlink"), ("smile", "mouthSmile")):
            out[key] = (scores.get(prefix+"Left", 0.) + scores.get(prefix+"Right", 0.))/2
        out["mouth"] = min(1., 1.8 * scores.get("jawOpen", 0.))
    return out


def _models(mp, folder, stack):
    vision = mp.tasks.vision

    def options(name):
        # Buffer loading also works on Windows paths containing Chinese characters.
        return dict(base_options=mp.tasks.BaseOptions(model_asset_buffer=(folder / (name + ".task")).read_bytes()),
                    running_mode=vision.RunningMode.VIDEO)

    return (
        stack.enter_context(vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(**options("pose_landmarker_lite")))),
        stack.enter_context(vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(**options("face_landmarker"), output_face_blendshapes=True,
                                         output_facial_transformation_matrixes=True))),
        stack.enter_context(vision.HandLandmarker.create_from_options(
            vision.HandLandmarkerOptions(**options("hand_landmarker"), num_hands=2))),
    )


def _infer(mp, models, pool, rgb, timestamp, mirror, tracker=None):
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    jobs = [pool.submit(m.detect_for_video, image, int(timestamp*1000)) for m in models]
    return motion_frame(timestamp, image.width, image.height, *(job.result() for job in jobs), mirror, tracker)


def _emit(data):
    print(json.dumps(data, allow_nan=False), flush=True)


def _wait_for_stop(done):
    try:
        fd = sys.stdin.fileno()
        if os.name == "nt":
            # A pending synchronous read can block DLL initialization on
            # Windows. Poll the pipe for EOF without ever holding a read.
            import ctypes
            import msvcrt

            handle = ctypes.c_void_p(msvcrt.get_osfhandle(fd))
            available = ctypes.c_ulong()
            peek = ctypes.windll.kernel32.PeekNamedPipe
            while peek(handle, None, 0, None, ctypes.byref(available), None) and not available.value:
                if done.wait(.05):
                    break
        else:
            os.read(fd, 1)
    finally:
        done.set()


def _backend_devices(cv2, backend):
    """Read the registry without starting any camera streams."""
    try:
        devices = cv2.videoio_registry.enumerateDevices(backend)
    except (cv2.error, UnicodeError):
        # A missing or unavailable backend should not hide devices on the other.
        return []
    return [dict(index=device.cam_idx, backend=backend, name=device.cam_name.strip())
            for device in devices
            if device.cam_idx >= 0 and device.cam_name.strip() and "\0" not in device.cam_name]


def _list_cameras(cv2):
    cameras = _backend_devices(cv2, cv2.CAP_MSMF)
    # Match one DirectShow occurrence per Media Foundation occurrence. Two
    # identical USB cameras may share a display name but need separate entries.
    unmatched = Counter(camera["name"].casefold() for camera in cameras)
    for camera in _backend_devices(cv2, cv2.CAP_DSHOW):
        key = camera["name"].casefold()
        if unmatched[key]:
            unmatched[key] -= 1
        else:
            cameras.append(camera)
    return cameras


def _track(cv2, mp, models, pool, args, done):
    if done.is_set():
        return
    backend = getattr(args, "backend", None)
    if backend is None:
        stream = cv2.VideoCapture(args.camera)
    else:
        selected = dict(index=args.camera, backend=backend, name=args.camera_name)
        if (backend not in (cv2.CAP_MSMF, cv2.CAP_DSHOW)
                or selected not in _backend_devices(cv2, backend)):
            _emit({"error": "所选摄像头已断开或设备顺序已变化，请点「刷新」后重新选择摄像头。"})
            return
        if done.is_set():
            return
        stream = cv2.VideoCapture(args.camera, backend)
    try:
        if not stream.isOpened():
            _emit({"error": "无法打开摄像头，请检查连接、系统权限及其他应用占用。"})
            return
        stream.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        stream.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        stream.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        tracker = ShoulderTrack()
        previous = 0.
        while not done.is_set():
            ok, bgr = stream.read()
            if not ok:
                _emit({"error": "无法读取摄像头，请检查连接并重新开启动捕。"})
                return
            timestamp = time.monotonic()
            if timestamp - previous < .03:
                continue
            previous = timestamp
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            _emit(_infer(mp, models, pool, rgb, timestamp, not args.no_mirror, tracker))
    finally:
        stream.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--no-mirror", action="store_true")
    parser.add_argument("--backend", type=int)
    parser.add_argument("--camera-name")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list-cameras", action="store_true", help="List device names without opening a camera.")
    mode.add_argument("--camera", type=int)
    mode.add_argument("--check", action="store_true", help="Run a blank frame, without opening a camera.")
    args = parser.parse_args()
    if not args.list_cameras and args.models is None:
        parser.error("--models is required for --camera and --check")
    if args.backend is not None or args.camera_name is not None:
        if args.camera is None or args.backend is None or not args.camera_name:
            parser.error("--backend and --camera-name must be supplied together with --camera")
    done = Event()
    if sys.platform == "win32":
        os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")
    # Exercise the same startup/stop channel during the camera-free build check.
    if args.camera is not None or args.check:
        Thread(target=_wait_for_stop, args=(done,), daemon=True).start()
    try:
        import cv2

        if args.list_cameras:
            _emit({"cameras": _list_cameras(cv2)})
            return

        import mediapipe as mp
        import numpy as np

        with ExitStack() as stack:
            models = _models(mp, args.models, stack)
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=3))
            if args.check:
                _emit(_infer(mp, models, pool, np.zeros((480, 640, 3), dtype=np.uint8), time.monotonic(), True))
            else:
                _track(cv2, mp, models, pool, args, done)
    except BrokenPipeError:
        return
    except Exception:
        if args.check:
            raise
        _emit({"error": "无法运行本地动捕，请检查摄像头或重新安装动捕组件。"})
        return 1


if __name__ == "__main__":
    sys.exit(main())
