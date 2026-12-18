"""Default skins and their Spine joint/slot bindings, in menu order."""
from dataclasses import dataclass, replace
from typing import NamedTuple


class Sole(NamedTuple):
    """标定一只脚在承重相位的横向位置、局部接触点和着地角度。"""

    midstance_x: float
    local_x: float
    local_y: float
    level_pitch: float


class Gait(NamedTuple):
    """保存走路周期、步幅、支撑相位及双脚接地所需的标定数据。"""

    cycles: int
    left_midstance: float
    stride: float
    floor: float
    left: Sole
    right: Sole
    keep_authored_pose: bool = False
    playback_rate: float = 1.


class DanceStyle(NamedTuple):
    """描述一个角色的站距、肢体活动幅度及舞蹈表情强度。"""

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
    """将角色的资源、Spine 轨道和关节名称映射到通用动画接口。"""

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
    drag_tail_turn: float = -65.
    walk_broom: bool = False
    chair_only: bool = False

    @property
    def hand_sides(self):
        """返回角色实际可用的手臂侧别。"""
        return (0,) if self.left and self.left[0] == self.right[0] else (0, 1)


def limb(side, wrist="Hand", palm="Hand", shoe="Foot", thigh="Leg", shin="Calf"):
    """根据方向与骨骼后缀构造角色手脚所需的骨骼名称。"""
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
        # The travel case, belt and tail attach directly to the pelvis.
        waist="F_Hip",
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
        # The two authored steps have different lengths. Follow the shorter
        # stride so the planted boot does not hit the IK reach limit at toe-off.
        Gait(6, .724, 170., 1.5,
             Sole(-25.25, 26.9, 7.76, -88.49), Sole(-11.37, 22.31, 9.66, -88.3)),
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
    "旅骨": Character(
        "build_char_4232_hbound",
        Gait(1, .8073, 151., -.5,
             Sole(-28., 22.94, -21.73, -43.09), Sole(-1.74, 22.84, -24.44, -39.06)),
        limb("L"),
        limb("R", palm="Hand_2"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=30., sway=.85, dip=.95, jump=.92, arm_open=2.),
    ),
    "丰川祥子": Character(
        "build_char_4182_oblvns",
        Gait(2, .8333, 108., .25,
             Sole(-10.75, 26.79, -4.31, -68.37), Sole(-5., 22.11, -11.09, -56.84)),
        limb("L", palm="Hand_Deco", shoe="Shoe"),
        limb("R", wrist="Hand_Deco", palm="Hand_Deco", shoe="Shoe"),
        elbows=("F_L_Forearm", "F_R_Forearm"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=27., sway=.8, dip=.96, jump=.92, arm_open=-4.),
    ),
    "刻俄柏": Character(
        "build_char_2013_cerber",
        Gait(1, .24, 269., 8.75,
             Sole(17.3, 26.6, -20.4, -39.64), Sole(-7.2, 25.25, -19.06, -39.17)),
        limb("L", wrist="FingerA"),
        limb("R"),
        elbows=("F_L_Forearm", "F_R_Forerm"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=32., sway=.91, dip=.92, jump=1., arm_open=3., smile=.84),
    ),
    "赫拉格": Character(
        "build_char_188_helage",
        # The leading and trailing steps in Move cover different distances.
        Gait(1, .73, 230., 6.25,
             Sole(5., 34.5, 17., -90.), Sole(38.5, 34.5, 17., -89.9)),
        limb("L", thigh="Thigh"),
        limb("R", palm="Palm", thigh="Thigh"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=33., sway=.77, dip=.94, jump=.82, arm_open=-5., smile=.65, ready_dip=8.5),
    ),
    "予愿安洁莉娜": Character(
        "build_char_1015_aglna2",
        # The authored Move is a low glide, with neither foot planted.
        Gait(1, .5, 110., 9.,
             Sole(-30.15, 37.45, 13.24, -117.61), Sole(18.22, 40.18, 16.47, -61.44),
             keep_authored_pose=True),
        ("F_L_C_Hand_A", "F_R_C_Hand_B", "F_L_Leg_C", "F_L_Leg_B", "F_L_Leg_D"),
        ("F_R_C_Hand_B", "F_L_O_Hand_E2", "F_R_Leg_B", "F_R_Leg_A", "F_R_Leg_C"),
        head="F_Head_A",
        waist="F_Hip",
        walk_broom=True,
        foreground_dance_arm=True,
        dance=DanceStyle(stance=30., sway=.88, dip=.92, jump=1.04, arm_open=5.),
    ),
    "莫菲丝": Character(
        "build_char_4152_morphs",
        Gait(1, .75, 229., .5,
             Sole(3.77, 18.45, -14.33, -35.54), Sole(12.64, 21.72, -14.10, -31.09)),
        ("F_Hand_L", "F_L_Hand", "F_L_Foot", "F_Leg_L", "F_Calf_L"),
        ("F_Hand_R", "F_R_Hand_B", "F_R_Foot", "F_Leg_R", "F_Calf_R"),
        waist="F_Body",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=30., sway=.83, dip=.95, jump=.94, arm_open=-3.),
    ),
    "水灯心": Character(
        "build_char_4177_brigid",
        Gait(1, .75, 165., .75,
             Sole(-14.839, 20.516, -11.556, -24.051), Sole(27.951, 24.016, -9.362, -22.72)),
        ("F_L_HanHold", "F_L_HanHold", "F_L_Foot", "F_L_Leg_1", "F_L_Leg_3"),
        ("F_R_HandHold", "F_R_HandHold", "F_R_Foot", "F_R_Leg_1", "F_R_Leg_3"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=32., sway=.87, dip=.91, jump=.92, arm_open=2., smile=.86, ready_dip=5.),
    ),
    "余": Character(
        "build_char_2026_yu",
        Gait(2, .75, 258., 1.25,
             Sole(-12.41, 8.99, -9.96, 0.), Sole(12.59, 20.255, -13.56, 0.)),
        ("F_Hand_L", "F_Hand_L_Close", "F_Shoes_L", "F_Leg_L", "F_Calf_L"),
        ("F_Hand_R", "F_Hand_R_Close_1", "F_Shoes_R", "F_Leg_R", "F_Calf_R"),
        foreground_dance_arm=True,
        drag_tail_turn=90.,  # Follow the opposite curl on the long segmented tail.
        dance=DanceStyle(stance=33., sway=.83, dip=.95, jump=.86, arm_open=-4., smile=.74, ready_dip=5.),
    ),
    "提丰": Character(
        "build_char_2012_typhon",
        Gait(2, .75, 132., 2.,
             Sole(-3.002, 31.011, 10.89, -90.058), Sole(24.462, 33.603, 22.758, -91.218)),
        ("F_L_C_Hand_01", "F_L_C_Hand_01", "F_L_Foot_01", "F_L_Leg_01", "F_L_Calf_01"),
        ("F_R_C_Hand_1", "C_C_Hand_01", "F_R_Foot_01", "F_R_Leg_01", "F_R_Calf_01"),
        head="F_Head_02", waist="F_Waist_01",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=34., sway=.85, dip=.92, jump=.90, arm_open=2., smile=.78),
    ),
    "莫斯提马": Character(
        "build_char_213_mostma",
        Gait(1, .2667, 260., 4.5,
             Sole(12.902, 33.084, -11.947, -28.947), Sole(-3.225, 26.482, -15.745, -41.03)),
        limb("L", palm="HandSP"),
        limb("R"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=30., sway=.84, dip=.93, jump=.92, arm_open=-2., smile=.76),
    ),
    "星极": Character(
        "build_char_274_astesi",
        Gait(1, .3292, 175., 2.5,
             Sole(1.973, 28.718, 6.41, -78.339), Sole(-2.342, 29.13, 25.125, -86.892)),
        limb("L"),
        limb("R", palm="Hand_B"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=29., sway=.88, dip=.92, jump=.94, arm_open=2., smile=.82),
    ),
    "圣约送葬人": Character(
        "build_char_1032_excu2",
        Gait(2, 0.75, 212., 0.,
             Sole(-7.266, 30.371, -11.623, -60.856), Sole(6.4, 28.952, -13.823, -51.437)),
        limb("L"),
        limb("R", "C_Hand", "C_Hand"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=34., sway=.82, dip=.91, jump=.89, arm_open=-3., smile=.62),
    ),
    "蕾缪安": Character(
        "build_char_4193_lemuen",
        # Move turns the wheels twice. Use their projected diameter (110
        # units) for travel and leave the tucked legs on the footrest.
        Gait(2, .25, 345.58, -2.25,
             Sole(50.66, 51.92, -9.9, -68.3), Sole(80.89, 52.33, -23.4, -55.86),
             keep_authored_pose=True),
        limb("L"),
        ("F_R_Hand", "F_L_Hand2", "F_R_Foot", "F_R_Leg", "F_R_Calf"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=18., sway=.6, dip=.8, jump=.83, arm_open=5., smile=.83),
    ),
    "尤里卡": Character(
        "build_char_4091_ulika",
        # The streamer moves on her own chair. The visible right glove in
        # both Move and Relax is attached to the second left-labelled wrist.
        Gait(7, 0., 150., -2.37, Sole(0., 0., 0., 0.), Sole(0., 0., 0., 0.),
             keep_authored_pose=True),
        ("F_L_Hand_01", "F_L_Hand_01", "F_S_L_Claf_01", "F_S_L_Leg_01", "F_S_L_Claf_01"),
        ("F_L_Hand_1", "F_L_Hand_1", "F_S_R_Claf_01", "F_S_R_Leg_01", "F_S_R_Claf_01"),
        ankles=("F_S_L_Claf_1", "F_S_R_Claf_1"),
        head="F_Head_01", waist="F_Chest_01", chair_only=True,
    ),
    "玛恩纳": Character(
        "build_char_4064_mlynar",
        Gait(2, 0.75, 199., .5,
             Sole(1.8, 27.789, -9.807, -59.919), Sole(9., 26.472, -8.367, -52.91)),
        limb("L"),
        limb("R", thigh="leg"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=32., sway=.76, dip=.86, jump=.82, arm_open=-5., smile=.6),
    ),
    "棘刺": Character(
        "build_char_293_thorns",
        Gait(2, 0.25, 158., .75,
             Sole(26., 27.78, 8.342, -90.599), Sole(-5.355, 30.223, 6.631, -89.629)),
        limb("L", "Hand_A", "Hand_A"),
        limb("R"),
        waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=31., sway=.82, dip=.96, jump=.91, arm_open=-2., smile=.7, ready_dip=5.),
    ),
    "烛煌": Character(
        "build_char_1040_blaze2",
        Gait(1, 0.83, 176.17, -0.29,
             Sole(-10.194, 32.284, -16.018, -48.781), Sole(14.83, 35.94, -11.434, -47.696)),
        limb("L", thigh="Thigh", shin="Leg"),
        limb("R", palm="Hand_A", thigh="Thigh", shin="Leg"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=35., sway=.93, dip=1., jump=1.03, arm_open=4., smile=.9),
    ),
    "妮芙": Character(
        "build_char_4146_nymph",
        Gait(2, 0.75, 120.1, 0.17,
             Sole(-6.637, 21.874, -12.961, -34.715), Sole(3.758, 23.699, -14.823, -33.356)),
        limb("L", "HandHold", "HandHold", "Foot", "Leg_1", "Leg_3"),
        limb("R", "HandHold", "HandHold", "Foot", "Leg_1", "Leg_3"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=28., sway=.87, dip=.88, jump=.94, arm_open=1., smile=.85),
    ),
    "伊芙利特": Character(
        "build_char_134_ifrit",
        Gait(2, 0.25, 286., -.25,
             Sole(9.465, 9.907, -15.438, -23.287), Sole(-14.669, 12.681, -13.527, -25.149)),
        limb("L", "palm", "palm", "shoes", "thigh", "shin"),
        limb("R", "hand", "hand", "shoes", "thigh", "shin"),
        head="F_head", waist="F_hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=33., sway=.96, dip=.97, jump=1.06, arm_open=5., smile=.94),
    ),
    "荒芜拉普兰德": Character(
        "build_char_1038_whitw2",
        Gait(2, 0.95, 68.22, .25,
             Sole(-25., 22.532, -7.625, -55.386), Sole(-13.2, 26.002, -9.394, -58.07),
             playback_rate=2.),  # Two short strides over a four-second clip.
        limb("L", palm="Hand_A"),
        limb("R"),
        head="F_Neck", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=35., sway=.96, dip=.99, jump=1.04, arm_open=4., smile=.96),
    ),
    "凯尔希": Character(
        "build_char_003_kalts",
        Gait(3, 0.75, 186., -.75,
             Sole(-25.051, 44.439, 5.27, -93.48), Sole(22.8, 39.052, 25.844, -98.601)),
        ("F_Palm_L", "F_Palm_L", "F_Foot_L", "F_Thigh_L", "F_Calf_L"),
        ("F_Hand_R", "F_Hand_R", "F_Foot_R", "F_Thigh_R", "F_Calf_R"),
        elbows=("F_Forearmn_L", "F_Forearm_R"), waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=27., sway=.76, dip=.86, jump=.82, arm_open=-4., smile=.59),
    ),
    "酒神": Character(
        "build_char_1042_phatm2",
        Gait(1, 0.159, 164., -.25,
             Sole(-12.762, 29.467, -15.136, -46.698), Sole(17., 26.824, -12.759, -38.83)),
        limb("L", thigh="Thigh", shin="Leg"),
        limb("R", palm="Hand_B", thigh="Thigh", shin="Leg"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=32., sway=.91, dip=.95, jump=.99, arm_open=3., smile=.77),
    ),
    "锏": Character(
        "build_char_4116_blkkgt",
        Gait(1, 0.75, 202.18, 0.02,
             Sole(-10.375, 33.783, -13.332, -49.674), Sole(13.715, 35.649, -11.031, -42.636)),
        limb("L", palm="Handclose", thigh="Thigh", shin="Leg"),
        limb("R", palm="Hand_B", thigh="Thigh", shin="Leg"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=36., sway=.81, dip=.92, jump=.88, arm_open=-4., smile=.66),
    ),
    "白金": Character(
        "build_char_204_platnm",
        Gait(1, 0.75, 257., .5,
             Sole(-29.5, 25.7, -4.645, -79.268), Sole(-16., 26.57, -2.712, -75.364)),
        ("F_L_shouzhi7", "F_L_shouzhi7", "F_xie", "F_datui", "F_xiaotui"),
        ("F_R_shouzh7", "F_R_shouzh7", "F_R_xie", "F_R_datui", "F_R_xiaotui"),
        head="F_tou", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=26., sway=.86, dip=.92, jump=.94, arm_open=1., smile=.79, ready_dip=5.),
    ),
    "望": Character(
        "build_char_2027_wang",
        Gait(3, 0.75, 133.18, -1.4,
             Sole(-13.819, 17.147, -11.591, -17.599), Sole(11.442, 16.526, -11.485, -17.358)),
        limb("L", "HandHold", "HandHold", "Foot", "Leg_A", "Leg_B"),
        limb("R", "HandHold", "Hand", "Foot", "Leg_A", "Leg_B"),
        head="F_Face", waist="F_Hip",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=36., sway=.78, dip=.89, jump=.86, arm_open=-4., smile=.71),
    ),
    "可露希尔": Character(
        "build_char_4228_closur",
        Gait(6, 0.75, 219., 0.,
             Sole(-5.143, 28.997, 12.763, -89.79), Sole(10.261, 28.064, 6.789, -87.002)),
        limb("L", "Hand_I", "Hand_I", "Foot_I", "Leg_I", "Calf_I"),
        limb("R", "Hand_I", "Hand_I", "Foot_I", "Leg_I", "Calf_I"),
        head="F_Head_I", waist="F_Waist_I",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=29., sway=.93, dip=.96, jump=1.02, arm_open=8., smile=.91),
    ),
    "凛御银灰": Character(
        "build_char_1045_svash2",
        Gait(3, .242, 146.97, 1.,
             Sole(3.188, 32.604, 3.869, -91.297), Sole(-7.325, 27.824, 3.283, -90.633)),
        limb("L", palm="Palm_1"),
        limb("R", palm="Hand_2"),
        foreground_dance_arm=True,
        dance=DanceStyle(stance=35., sway=.82, dip=.87, jump=.9, arm_open=6., smile=.62),
    ),
    "圣聆初雪": Character(
        "build_char_1046_sbell2",
        Gait(4, .75, 124.98, -.25,
             Sole(-3.717, 27.049, 9.336, -91.518), Sole(8.592, 30.613, 9.904, -88.933),
             playback_rate=2.),
        # The visible hands on Relax and Move use the opposite-side slot names.
        ("B_R_Hand_I", "B_R_Hand_I", "F_L_Foot_I", "F_L_Leg_I", "F_L_Calf_I"),
        ("F_L_Hand_I2", "F_L_Hand_I2", "F_R_Foot_I", "F_R_Leg_I", "F_R_Calf_I"),
        head="F_Head_II", waist="F_Waist_II",
        foreground_dance_arm=True,
        dance=DanceStyle(stance=28., sway=.76, dip=.8, jump=.86, arm_open=7., smile=.83),
    ),
    "牙仙": Character(
        "re1999_305301_toothfairy",
        Gait(1, .25, 151.04, -6.05,
             Sole(39.68, 84.32, 2.21, -100.56), Sole(40.06, 56.96, -44.81, -92.42),
             keep_authored_pose=True),
        ("305301_shou4", "305301_shou4", "305301_jiao1", "305301_liqun14", "305301_liqun15"),
        ("305301_shou5", "305301_shou2_1", "305301_jiao2", "305301_liqun16", "305301_liqun17"),
        walk="walk", idle="idle", head="305301_bozi", waist="305301_liqun",
        dance=DanceStyle(stance=24., sway=.74, dip=.75, jump=.90, arm_open=4.,
                         ready_dip=6., cheer_pitch=3.),
    ),
    "37": Character(
        "re1999_306601_37",
        Gait(2, .75, 328.68, -12.81,
             Sole(1.62, 43.08, -2.09, -89.46), Sole(34.95, 51.81, -3., -50.35),
             keep_authored_pose=True),
        ("306601_z_zuoshou1", "306601_z_zuoshou1", "306601_z_zuoxiaotui",
         "306601_z_youdatui2", "306601_z_youdatui3"),
        ("306601_z_youbi1_2", "306601_z_youbi1_2", "306601_z_youxiaotui",
         "306601_z_youdatui", "306601_z_youdatui4"),
        walk="walk", idle="idle", head="306601_z_bozi", waist="306601_z_shangshen",
        dance=DanceStyle(stance=28., sway=.76, dip=.80, jump=.92, arm_open=4.,
                         ready_dip=6., cheer_pitch=3.),
    ),
    "十四行诗": Character(
        "re1999_302301_sonetto",
        # The side-on walk uses different shoe meshes and IK axes from idle.
        # Keep the two authored strides and calibrate contact points on idle.
        Gait(2, .25, 288., -1.,
             Sole(20.63, 66.81, .60, -81.91), Sole(-24.68, 57.30, -3.15, -138.49),
             keep_authored_pose=True),
        ("shou1", "shou2_1", "z_youjiao", "z_youtui2", "z_youtui3"),
        ("shou3", "shou3", "z_zuojiao", "z_zuotui1", "z_zuotui2"),
        walk="walk", idle="idle", head="z_lian", waist="z_shenti",
        dance=DanceStyle(stance=28., sway=.76, dip=.80, jump=.92, arm_open=4.,
                         ready_dip=6., cheer_pitch=3.),
    ),
}

# The whale maid wears project-drawn parts on the existing two-arm motion rig.
ROSTER["大肥鱼"] = replace(ROSTER["塞雷娅"], asset="dafeiyu", motion_asset=ROSTER["塞雷娅"].asset)

# These packs provide separate standing, rear and window poses.
STANDING_ROLES = {role: profile for role, profile in ROSTER.items() if not profile.chair_only}


_SEARCH_ALIASES = {"尤里卡": "u-official", "凛御银灰": "领域银灰"}


def matches_role(name, query):
    """两个选择器共用别名，保存和联网时仍用正式代号。"""
    return query in name.casefold() or query in _SEARCH_ALIASES.get(name, "")


# Cloth slots grouped by fastening bone. An empty name pins the panel to
# the trunk. Keep the real sleeves, glove layers and finger IK on the arm.
DRAPES = {
    "尤里卡": {"": ("F_Skirt_02", "F_L_Coat_03", "F_Accessory_03", "F_Accessory_04")},
    "淬羽赫默": {"": ("F_L_Collar", "F_Cloth_A", "F_R_Sleeve_D", "F_R_Sleeve_A", "F_R_Sleeve_B",
                    "F_L_Sleeve_A", "F_L_Sleeve_B", "F_L_Sleeve_C")},
    "逻各斯": {
        "": ("F_Ball_b", "F_Ball_c"),
        "F_L_Forearm": ("F_L_Sleeve", "F_L_Sleeve_a", "F_L_Sleeve_b", "F_L_Sleeve_bb",
                        "F_L_Sleeve_s", "F_L_Sleeve_sss"),
        "F_R_Forearm": ("F_R_Sleeve", "F_R_Sleeve_a", "F_R_Sleeve_aa", "F_R_Sleeve_b",
                        "F_R_Sleeve_Tape", "F_R_Forearm_a"),
    },
    "Mon3tr": {"": ("F_CoatB", "F_Coat_R", "F_Coat_Rb")},
    "纯烬艾雅法拉": {
        "": ("F_M_Coat_D", "F_M_Coat", "F_L_Coat", "F_R_Coat", "F_L_Redline", "F_R_Redline",
             "F_L_Collar", "F_R_Collar", "F_L_Sleeve", "F_R_Sleeve", "F_L_Line_A", "F_R_Line_A",
             "F_L_Line_BB", "F_L_Line_BF", "F_R_Line_BB", "F_R_Metal", "F_R_Metaiback",
             "F_L_Zipper", "F_R_Zipper", "F_L_Pen", "F_L_Pocket", "F_L_Metal"),
    },
    "旅骨": {"": ("F_Cloth_1", "F_Cloth_6", "F_Cloth_8", "F_Annex_4")},
    "莫菲丝": {"": ("F_R_Coat", "F_L_Collarbelt", "F_R_Collarbelt", "F_R_Collar", "F_R_Collarline")},
    "余": {"": tuple(f"F_Clothes_{i}" for i in (5, 6, 8, 9, 10, 11, 13, 22, 24, 25))},
    "圣约送葬人": {"": ("F_R_Scarf_A",)},
    "玛恩纳": {"": ("F_Bag_Rope",)},
    "妮芙": {
        "": ("F_Cloak", "F_L_Cloak", "F_R_Cloak", "F_L_Cloak_2", "F_R_Cloak_2",
             "F_L_Cloak_Button", "F_R_Arm_Tape_Button", "F_L_Arm_Tape", "F_R_Arm_Tape",
             "F_L_Arm_Tape_2", "F_R_Arm_Tape_2"),
    },
    "伊芙利特": {"": ("F_L_shawl_A", "F_L_shawl_B", "F_R_shawl_A", "F_R_shawl_B")},
    "酒神": {"": ("F_L_WL_A", "F_L_WL_B", "F_L_WL_C", "F_R_WL_A", "F_R_WL_B", "F_Ribbon_B")},
    "白金": {"F_R_daizi1": ("F_R_daizi1",), "F_R_daizi2": ("F_R_daizi2",)},
    "望": {"F_R_Hand_Ring_Tape": ("F_R_Hand_Ring_Tape",)},
    "可露希尔": {name: (name,) for name in ("F_L_Belt_II", "F_L_Belt_III", "F_R_Belt_I", "F_R_Belt_II")},
    "37": {
        "": ("306601_z_youshoubai_xia3", "306601_z_youbidi", "306601_z_youshoubai_xia2",
             "306601_z_youshoubai_xia1", "306601_z_youbi1_4", "306601_z_youbi1_1",
             "306601_z_zuojiandai", "306601_z_zuojiandai2"),
    },
    "十四行诗": {
        "": ("z_jianpihou", "z_zuojianpi1", "z_zuojianpi2", "z_zuojianpikou",
             "z_youjianpi1", "z_youjianpi2", "z_youjianpikou"),
    },
}
