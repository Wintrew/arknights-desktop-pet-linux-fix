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
    cheer_pitch: float = 0.  # Raise or lower the forward hand in degrees.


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
    head: str = ""
    waist: str = ""
    elbows: tuple[str, str] = ("", "")
    ankles: tuple[str, str] = ("", "")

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
    "贝洛内（德米特里）": Character(
        "build_char_4037_demetr",
        Gait(2, .1667, 139.8, 3.5,
             Sole(25.69, 23.37, 6.37, -89.17), Sole(8.83, 27.12, 15.38, -91.08)),
        limb("L", palm="Palm_1"),
        limb("R", wrist="Hand_1", palm="Hand_1"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=34., sway=.90, dip=.95, jump=.95, arm_open=4.),
    ),
    "逻各斯": Character(
        "build_char_4133_logos",
        Gait(1, .75, 123.5, .25,
             Sole(-6.1, 21.4, -15.8, -32.05), Sole(15.6, 22.8, -16.4, -30.96)),
        limb("L", palm="Fist"),
        limb("R", palm="Fist"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=25., sway=.85, dip=.92, jump=.90, arm_open=-3.),
    ),
    "缄默德克萨斯": Character(
        "build_char_1028_texas2",
        Gait(1, .76, 220.5, .25,
             Sole(-11., 32.5, 11.2, -92.48), Sole(26.5, 36.7, 20.1, -88.59)),
        ("F_Hand_L_II_A", "F_Hand_L_II_E", "F_Foot_L", "F_Thigh_L", "F_Calf_L"),
        ("F_R_Hand_II_F", "F_R_Hand_II_F", "F_Foot_R", "F_Thigh_R", "F_Calf_R"),
        head="F_Hand",
        elbows=("F_Forearm_L", "F_Forearm_R"),
        ankles=("F_Foot_L", "F_Foot_R"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=27., sway=.90, dip=.95, jump=1., arm_open=3., ready_dip=6.),
    ),
    "Mon3tr": Character(
        "build_char_4179_monstr",
        Gait(1, .7396, 268.4, .5,
             Sole(-9.66, 21.54, -15.91, -32.61), Sole(5.82, 21.45, -17.72, -34.69)),
        # The base skin has one articulated hand; the other sleeve has no wrist.
        ("F_R_Hand_Plam", "F_New_SleeveR_C", "F_L_Foot", "F_L_Thigh", "F_L_Shank"),
        ("F_R_Hand_Plam", "F_New_SleeveR_C", "F_R_Foot", "F_R_Thigh", "F_R_Shank"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=31., sway=.78, dip=.87, jump=.90, arm_open=2.),
    ),
    "异客": Character(
        "build_char_472_pasngr",
        Gait(8, .667, 175., -.9,
             Sole(6.6, 22.59, 7.92, -93.29), Sole(7.4, 24.04, 3.93, -90.08)),
        limb("L", palm="Hand_A_a"),
        limb("R", wrist="Hand_A_b", palm="Hand_A_a"),
        head="F_Head_a",
        waist="F_Waist_b",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=26., sway=.84, dip=.92, jump=.90, arm_open=2.),
    ),
    "维什戴尔": Character(
        "build_char_1035_wisdel",
        Gait(6, .6875, 205.75, .75,
             Sole(-18.86, 26.9, 7.76, -88.49), Sole(-2.98, 22.31, 9.66, -88.3)),
        limb("L", shoe="Foot_01", thigh="Leg_01", shin="Calf_01_01"),
        limb("R", "Hand_01", "Hand_01", "Foot_01", "Leg_01", "Calf_01"),
        head="F_Head_02",
        waist="F_Waist_01",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=34., sway=.95, dip=.98, jump=1.05, arm_open=5.),
    ),
    "左乐": Character(
        "build_char_4121_zuole",
        Gait(2, .7708, 191.7, 1.,
             Sole(.98, 27.69, -9.19, -59.67), Sole(10.65, 23.45, -7.75, -57.67)),
        limb("L", wrist="B_Hand", palm="B_Hand"),
        ("F_L_Hand", "F_R_A_Hand", "F_R_Foot", "F_R_Leg", "F_R_Calf"),
        head="F_Face",
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=29., sway=.87, dip=.95, jump=.94, arm_open=1.),
    ),
    "电弧": Character(
        "build_char_4195_radian",
        Gait(3, .75, 142.1, -1.25,
             Sole(-19.53, 28.78, -7.54, -89.04), Sole(10.84, 25.27, 14.43, -88.66)),
        limb("L", "Hand_I", "Hand_I", "Foot_I", "Leg_I", "Calf_I"),
        limb("R", "Hand_I", "Hand_II", "Foot_I", "Leg_I", "Calf_I"),
        head="F_Head_I",
        waist="F_Waist_I_Y",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=30., sway=.88, dip=.96, jump=.96, arm_open=2., ready_dip=6., cheer_pitch=3.),
    ),
    "纯烬艾雅法拉": Character(
        "build_char_1016_agoat2",
        Gait(1, .6667, 167.3, .75,
             Sole(-21.87, 33.71, -10.64, -91.26), Sole(-3.96, 33.09, -5.65, -90.09)),
        limb("L", palm="Handclose", shoe="Shoe", thigh="Thigh", shin="Leg"),
        limb("R", palm="Hand_F", shoe="Shoe", thigh="Thigh", shin="Leg"),
        head="F_Face",
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=26., sway=.83, dip=.90, jump=.90, arm_open=0.),
    ),
}

# The whale maid wears project-drawn parts on the existing two-arm motion rig.
ROSTER["大肥鱼"] = replace(ROSTER["塞雷娅"], asset="dafeiyu", motion_asset=ROSTER["塞雷娅"].asset)
