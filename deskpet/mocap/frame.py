"""Small, camera-independent frames shared by the tracker and the stage."""

from dataclasses import dataclass
import math


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("动捕数据需要有限数值")
    return float(value)


@dataclass(frozen=True)
class HandPose:
    """Screen-space offset from this shoulder in arm lengths, +x right, +y down."""

    x: float
    y: float
    gesture: str = ""
    estimated: bool = False
    # Measured wrist-to-nose separation in shoulder widths, independent of
    # palm orientation, camera mirroring and any later reach compensation.
    nose_distance: float | None = None

    @classmethod
    def from_dict(cls, data):
        if data is None:
            return None
        if not isinstance(data, dict) or data.get("gesture", "") not in ("", "open", "down"):
            raise ValueError("无法识别手势")
        estimated = data.get("estimated", False)
        if type(estimated) is not bool:
            raise ValueError("无法识别手部追踪状态")
        distance = data.get("nose_distance")
        if distance is not None:
            distance = _number(distance)
            if distance < 0.:
                raise ValueError("腕鼻距离不能为负数")
        return cls(_number(data.get("x")), _number(data.get("y")),
                   "" if estimated else data.get("gesture", ""), estimated,
                   None if estimated else distance)


@dataclass(frozen=True)
class ArmView:
    """Distances to the frame edges and elbow offset relative to this shoulder, in arm lengths."""

    left: float
    right: float
    top: float
    elbow: tuple[float, float] | None = None

    @classmethod
    def from_dict(cls, data):
        if data is None:
            return None
        if not isinstance(data, dict):
            raise ValueError("无法识别手臂取景范围")
        limits = tuple(_number(data.get(key)) for key in ("left", "right", "top"))
        if min(limits) < 0.:
            raise ValueError("肩部在画面外")
        elbow = data.get("elbow")
        if elbow is not None:
            if not isinstance(elbow, (tuple, list)) or len(elbow) != 2:
                raise ValueError("无法识别肘部位置")
            elbow = tuple(map(_number, elbow))
        return cls(*limits, elbow)


@dataclass(frozen=True)
class BodyOutline:
    """Visible 2D landmarks in the mirrored preview, independent of rig tracking."""

    aspect: float
    body: tuple
    hands: tuple

    @staticmethod
    def _point(value):
        if value is None:
            return None
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise ValueError("无法识别描线坐标")
        x, y = map(_number, value)
        if not (0. <= x <= 1. and 0. <= y <= 1.):
            raise ValueError("描线坐标超出画面")
        return x, y

    @classmethod
    def from_dict(cls, data):
        if data is None:
            return None
        if not isinstance(data, dict):
            raise ValueError("无法识别人体描线")
        aspect = _number(data.get("aspect"))
        body, hands = data.get("body"), data.get("hands")
        if aspect <= 0. or not isinstance(body, (list, tuple)) or len(body) != 25:
            raise ValueError("无法识别取景比例或身体关键点")
        if any(body[i] is not None for i in (1, 3, 4, 6, 9, 10, 17, 18, 19, 20, 21, 22)):
            raise ValueError("多余的身体关键点")
        if (not isinstance(hands, (list, tuple)) or len(hands) > 2
                or any(not isinstance(hand, (list, tuple)) or len(hand) != 21 for hand in hands)):
            raise ValueError("无法识别手部关键点")
        return cls(aspect, tuple(map(cls._point, body)), tuple(tuple(map(cls._point, hand)) for hand in hands))


@dataclass(frozen=True)
class MotionFrame:
    """Timestamp in seconds. Angles are degrees, expressions are 0..1.

    Mirroring happens at capture. Left and right refer to the output image,
    including when hands cross. Positive nod means chin down.
    """

    timestamp: float
    tilt: float = 0.
    lean: float = 0.
    nod: float = 0.
    blink: float = 0.
    smile: float = 0.
    mouth: float = 0.
    left: HandPose | None = None
    right: HandPose | None = None
    tracked: bool = True
    left_view: ArmView | None = None
    right_view: ArmView | None = None
    outline: BodyOutline | None = None

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or type(data.get("tracked", True)) is not bool:
            raise ValueError("无法识别动捕帧")
        return cls(
            _number(data.get("timestamp")),
            *(_number(data.get(key, 0.)) for key in ("tilt", "lean", "nod", "blink", "smile", "mouth")),
            left=HandPose.from_dict(data.get("left")),
            right=HandPose.from_dict(data.get("right")),
            tracked=data.get("tracked", True),
            left_view=ArmView.from_dict(data.get("left_view")),
            right_view=ArmView.from_dict(data.get("right_view")),
            outline=BodyOutline.from_dict(data.get("outline")),
        )


def demo_frame(elapsed: float, paired: bool = False) -> MotionFrame:
    """Exercise the same mapping and gesture detection as live input, without a camera."""
    t = elapsed % (10. if paired else 6.)

    def window(start, stop, edge=.36):
        p = max(0., min(1., (t-start)/edge, (stop-t)/edge))
        return p*p*(3.-2.*p)

    wave = window(.25, 2.65)
    left = HandPose(-.35, .76)
    right = HandPose(.32+.38*wave+.22*wave*math.sin(12.*t), .8-1.31*wave, "open" if wave > .7 else "")
    if paired:
        clap, pat = window(3.8, 5.85), window(6.1, 9.65)
        if clap or pat:
            amount = clap+pat
            x = .3+.51*amount+.1*pat*math.sin(9.*t)
            right = HandPose(x, .8-1.14*clap-1.29*pat, "open" if clap > .7 else "down" if pat > .7 else "")
    else:
        cheer = window(3.1, 5.65)
        left = HandPose(-.35-.33*cheer, .76-1.42*cheer)
        if cheer:
            right = HandPose(.32+.36*cheer, .8-1.25*cheer)
    return MotionFrame(
        timestamp=elapsed, tilt=9.*math.sin(math.tau*t/3.), lean=4.*math.sin(2.*math.tau*t/(10. if paired else 6.)),
        nod=6.*math.sin(math.pi*t), blink=window(2.1, 2.29, .07)+window(5., 5.2, .07),
        smile=.65+.3*math.sin(math.pi*t), mouth=.75*abs(math.sin(14.*t))*window(.35, 2.9),
        left=left, right=right,
    )
