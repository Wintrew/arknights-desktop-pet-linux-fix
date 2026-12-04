"""Default skins and their Spine joint/slot bindings, in menu order."""
from dataclasses import dataclass, replace
from typing import NamedTuple


class Sole(NamedTuple):
    midstance_x: float
    local_x: float
    local_y: float
    level_pitch: float


class Gait(NamedTuple):
    cycles: int
    left_midstance: float
    stride: float
    floor: float
    left: Sole
    right: Sole
    keep_authored_pose: bool = False


class DanceStyle(NamedTuple):
    # Distances use Amiya's model units so visible amplitudes scale equally
    # across the differently sized source rigs. arm_open is in degrees.
    stance: float = 18.
    sway: float = 1.
    dip: float = 1.
    jump: float = 1.
    arm_open: float = 0.
    smile: float = 1.
    bounce: float = 0.
    ready_dip: float = 0.  # Extra knee flexion for planted-foot phrases.


@dataclass(frozen=True)
class Character:
    asset: str
    gait: Gait
    # Per side: wrist bone, palm slot, shoe slot, thigh bone, shin bone.
    left: tuple = ()
    right: tuple = ()
    walk: str = "Move"
    idle: str = "Relax"
    dance: DanceStyle = DanceStyle()
    foreground_dance_arm: bool = False

    motion_asset: str = ""

    @property
    def hand_sides(self):
        return (0,) if self.left and self.left[0] == self.right[0] else (0, 1)


def limb(side, wrist="Hand", palm="Hand", shoe="Foot", thigh="Leg", shin="Calf"):
    return tuple(f"F_{side}_{name}" for name in (wrist, palm, shoe, thigh, shin))


# Calibrated from the opaque tread in each default skin. Distances are in
# Spine model units, phase is a fraction of one stride, pitch is in degrees.
ROSTER = {
    "阿米娅": Character(
        "build_char_002_amiya",
        Gait(1, 0.5, 184.0, 3.5,
             Sole(11.667, 25.819, -12.452, -52.244), Sole(-5.75, 28.689, -11.635, -61.577)),
        foreground_dance_arm=True,
    ),
    "缪尔赛思": Character(
        "build_char_249_mlyss",
        Gait(1, 0.742, 143.673, 4.511,
             Sole(3.526, 8.3, -13.49, -0.5), Sole(4.901, 11.98, -12.49, -0.56)),
        ("F_Hand_L", "F_Hand_L_Close", "F_Shoes_L_02", "F_Leg_L", "F_Calf_L"),
        ("F_Hand_R", "F_Hand_R_Close_01", "F_Shoes_R_02", "F_Leg_R", "F_Calf_R"),
        dance=DanceStyle(stance=41., sway=.76, dip=.78, jump=.84, arm_open=7., smile=.58),
    ),
    "塞雷娅": Character(
        "build_char_202_demkni",
        Gait(1, 0.266, 189.306, 12.229,
             Sole(1.791, 32.253, 3.616, -84.277), Sole(-8.114, 35.73, 1.071, -88.208)),
        limb("L"),
        limb("R"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=37., sway=.76, dip=1.02, jump=.85, arm_open=-8., smile=.72),
    ),
    "淬羽赫默": Character(
        "build_char_1031_slent2",
        Gait(1, 0.812, 150.177, 1.61,
             Sole(-12.5, 17.84, -13.426, -33.521), Sole(-7.75, 16.436, -14.93, -32.797)),
        limb("L", "O_Hand_E", "O_Hand_E", "Foot_C"),
        limb("R", "C_Hand_A", "C_Hand_A", "Foot_C"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=36., sway=.82, dip=.90, jump=.88, arm_open=-7., smile=.72),
    ),
    "新约能天使": Character(
        "build_char_1041_angel2",
        # Fit travel to the two brief flat-foot intervals in the original skip.
        Gait(1, 0.16, 279.3, -1.0,
             Sole(4.2, 30.244, 8.504, -89.269), Sole(2.6, 29.165, 0.564, -90.483),
             keep_authored_pose=True),
        limb("L", palm="Palm_1", shoe="Foot_A"),
        limb("R", palm="Palm_1", shoe="Foot_A"),
        dance=DanceStyle(stance=33., sway=1.04, dip=.95, jump=1.05, arm_open=5., smile=.82, bounce=11.),
    ),
    "霍尔海雅": Character(
        "build_char_4027_heyak",
        Gait(2, 0.193, 151.826, 5.696,
             Sole(-3.459, 32.259, -14.864, -30.246), Sole(13.215, 32.53, -13.839, -22.018)),
        limb("L", thigh="Thigh", shin="Leg"),
        limb("R", thigh="Thigh", shin="Leg"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=24., sway=.92, dip=.86, jump=.90, arm_open=-9., smile=.74),
    ),
    "塔露拉（友方）": Character(
        "build_char_4247_oxi",
        Gait(1, .75, 225.153, 1.,
             Sole(4.697, 23.538, -9.682, -45.), Sole(10.933, 20.236, -12.275, -32.2)),
        # The recruitable guard has a single hand. Both leg bindings reference
        # that wrist so the shared pose code can resolve either side safely.
        ("F_Hand_R_Close", "F_Hand_R_Open_6", "F_Shoes_L_2", "F_Leg_L", "F_Calf_L"),
        ("F_Hand_R_Close", "F_Hand_R_Open_6", "F_Shoes_R_2", "F_Leg_R", "F_Calf_R"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=32., sway=.84, dip=.90, jump=.90, arm_open=2., smile=.74, ready_dip=9.),
    ),
    "万顷": Character(
        "build_char_4119_wanqin",
        Gait(1, .25, 106.124, .977,
             Sole(30.090, 29.664, -.800, -89.980), Sole(3.233, 27.803, 3.765, -90.550)),
        limb("L", palm="Palm_1"),
        limb("R", palm="Palm_1"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=24., sway=.87, dip=.90, jump=.92, arm_open=-4., smile=.80),
    ),
    "复奏": Character(
        "build_char_4031_liesel",
        Gait(1, .8125, 142.865, .272,
             Sole(-12.253, 22.589, -5.903, -39.351), Sole(10.441, 21.929, -6.493, -41.328)),
        ("F_L_C_Hand", "F_L_C_Hand", "F_L_Foot", "F_L_Leg_A", "F_L_Leg_B"),
        ("F_R_C_Hand_B", "F_R_C_Hand_B", "F_R_Foot", "F_R_Leg_C", "F_R_Leg_D"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=28., sway=.88, dip=1., jump=.94, arm_open=-4., smile=.80),
    ),
}

# The whale maid wears project-drawn parts on the existing two-arm motion rig.
ROSTER["大肥鱼"] = replace(ROSTER["塞雷娅"], asset="dafeiyu", motion_asset=ROSTER["塞雷娅"].asset)
