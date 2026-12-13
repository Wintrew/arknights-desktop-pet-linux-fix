"""Rear rig bindings for outfits whose skeletons differ from the base model."""

from dataclasses import dataclass


def sides(part):
    return tuple(tuple(part.format(s=side).split()) for side in ("L", "R"))


def arms(left="B_L_Hand", right="B_R_Hand"):
    return (("B_L_Arm", "B_L_Forearm", left), ("B_R_Arm", "B_R_Forearm", right))


LEGS = sides("B_{s}_Leg B_{s}_Calf B_{s}_Foot")
THIGHS = sides("B_{s}_Thigh B_{s}_Leg B_{s}_Foot")
CALVES = sides("B_{s}_Thigh B_{s}_Calf B_{s}_Foot")
SHANKS = sides("B_{s}_Thigh2 B_{s}_Shank2 B_{s}_Foot2")
BOOT_II = sides("B_{s}_Leg_I2 B_{s}_Calf_I2 B_{s}_Foot_I3")


@dataclass(frozen=True)
class Rear:
    """Each hand uses a shoulder, elbow and visible palm slot. Each leg uses
    hip, knee and ankle bones. 'side' is the screen direction of the first arm.
    """

    arms: tuple = arms()
    legs: tuple = LEGS
    hide: tuple = ()
    side: int = -1
    torso: str = "B_Chest"
    head: str = "B_Head"
    feet: tuple = ()
    spread: float = .77
    foreground: bool = False


OUTFITS = {
    "002_amiya_epoque#4": Rear(head="bone41"),
    "002_amiya_test#1": Rear(),
    "002_amiya_winter#1": Rear(hide=("B_R_Weapon",)),
    "003_kalts_boc#6": Rear(
        (("B_Arm_L", "B_Forearmn_L", "B_L_Forearm"), ("B_Arm_R", "B_Forearm_R", "B_Hand_R_III")),
        sides("B_Thigh_{s} B_Calf_{s} B_Foot_{s}"), ("B_Weapon", "F_Weapon")),
    "003_kalts_sale#14": Rear(
        (("B_L_Arm_2", "B_L_Arm_4", "B_LHandB"), ("B_R_Arm_2", "B_R_Arm_4", "B_R_Handhold")),
        sides("B_{s}_Leg_2 B_{s}_Leg_4 B_{s}_Foot2"), ("B_Weapon",), torso="B_Chest2", head="B_Face2"),
    "1016_agoat2_epoque#34": Rear(
        (("B_L_Arm_3", "B_L_Forearm_6", "B_L_Hand_1"), ("B_R_Arm_2", "B_R_Forearm_9", "B_R_Hand_1")),
        (("B_L_Leg_1", "B_L_Calf_1", "B_L_Foot_6"), ("B_R_Leg_1", "B_R_Calf_1", "B_R_Foot_8")),
        ("C_Weapon",), torso="B_Chest_4", head="B_Head_7"),
    "1016_agoat2_epoque#57": Rear(arms("B_L_Hand_B"), THIGHS, ("C_Weapon", "C_Ling", "C_Leaf"), head="B_Face"),
    "1028_texas2_epoque#36": Rear(arms("B_L_Hand_1"), hide=("B_Weapon",)),
    "1028_texas2_iteration#1": Rear(
        (("B_Arm_L", "B_Forearm_L", "C_Hand_I2"), ("B_Arm_R", "B_Forearm_R", "C_Hand_I")),
        sides("B_Thigh_{s} B_Calf_{s} B_Foot_{s}"), ("F_Weapon", "B_Coat_Weapon"), head="B_Hand",
        feet=("B_Foot_L_A", "B_Foot_R_A")),
    "1031_slent2_epoque#32": Rear(
        (("B_L_Arm", "B_L_Froearm_A", "C_Hand_Ca3"), ("B_R_Arm", "B_R_Froearm", "B_Hand_R")),
        (("B_L_Leg", "B_L_Calf", "B_L_Foot_C"), ("B_R_Leg", "B_R_Calf", "B_R_Calfc")),
        ("C_Weapon",), head="B_Head3", feet=("B_Foot_L_B", "B_Foot_R_B")),
    "1032_excu2_sale#12": Rear(
        (("F_L_Arm2", "B_L_Arm", "B_L_Hand"), ("F_R_Arm3", "F_R_Forearm2", "B_R_Hand")),
        hide=("C_Gun", "B_Camera"), head="B_Face", foreground=True),
    "1032_excu2_sanrio#2": Rear(
        (("F_L_Upperarm2", "F_L_Forearm2", "F_L_Hand_Fist2"), ("F_R_Upperarm2", "F_R_Forearm2", "F_R_Forearm2")),
        sides("F_{s}_Thigh2 F_{s}_Shank2 F_{s}_Foot2"), ("T_", "F_Weapon", "HandAtk"),
        torso="F_Chest2", head="F_Face2"),
    # The battle Back rig reuses the front face above a complete rear hair layer.
    "1035_wisdel_game#9": Rear(
        sides("B_{s}_Arm B_{s}_Arm B_{s}_Arm"), sides("B_{s}_Leg B_{s}_Leg B_{s}_Leg"),
        ("B_Face", "B_EMO", "B_Hair"), 1, torso="B_Body", head="B_Face_Base", feet=("B_L_Leg", "B_R_Leg")),
    "1035_wisdel_sale#14": Rear(
        (("B_L_Arm_I2", "B_L_Forearm_II2", "B_L_C_Hand_I2"), ("B_R_Arm_I2", "B_R_Forearm_II2", "B_R_Hand_II2")),
        BOOT_II, ("B_Weapon",), torso="B_Chest_I6", head="B_Head_6"),
    "1038_whitw2_sale#15": Rear(arms("B_L_Hand_1"), hide=("F_Weapon",), head="B_Face"),
    "1040_blaze2_nlc#1": Rear(
        (("B_L_Arm", "B_L_Forearm", "B_L_Fist"), ("B_R_Arm", "B_R_Forearm3", "B_R_Palm")),
        hide=("F_Weapon", "F_F_Umbre"), torso="B_Chest3"),
    "1040_blaze2_winter#5": Rear(arms("B_L_Hand_A"), THIGHS, ("C_Weapon",), head="B_Face"),
    "1041_angel2_iteration#6": Rear(
        arms("B_L_Hand_2", "B_R_Palm_1"),
        (("B_L_Leg_A", "B_L_Calf_A", "B_L_Foot2"), ("B_R_Leg_A", "F_R_Calf2", "F_R_Foot_2")), ("C_Lute",), 1),
    "1042_phatm2_sightseer#4": Rear(arms("B_L_Hand_B"), THIGHS, ("C_Weapon",), head="B_Face"),
    "134_ifrit_kfc#1": Rear(arms("B_L_Hand", "B_R_Hand_Fist"),
                            hide=("B_Gun", "B_Tube", "B_Gas", "B_L_Gas", "B_R_Gas", "B_Balloon", "B_Line")),
    "134_ifrit_rilakkuma#1": Rear(
        (("B_L_Arm_I2", "B_L_Forearm_II2", "B_L_Hand_I"), ("B_R_Arm_i2", "B_R_Forearm_II2", "B_R_Hand_I")),
        BOOT_II, ("B_Weapon", "B_kuma"), torso="B_Chest_I4", head="B_Head_II3"),
    "134_ifrit_summer#1": Rear(hide=("B_SeasoningBottle", "B_SprayGun", "B_Bottle", "B_Stick", "B_Dango",
                                    "B_Grill", "B_Meat", "B_Fork", "B_Shovel", "B_Clip", "B_Gas")),
    "188_helage_boc#2": Rear(legs=CALVES, hide=("B_Weapon", "B_Scabbard")),
    "188_helage_snow#9": Rear(legs=(LEGS[0], ("B_R_Leg", "B_Calf", "B_R_Foot")),
                             hide=("B_Weapon", "C_Weapon"), torso="B_Body", head="F_Face2"),
    "2012_typhon_summer#17": Rear(
        sides("B_{s}_Arm_1 B_{s}_Forearm_1 B_{s}_C_Hand_01"),
        sides("B_{s}_Leg_1 B_{s}_Calf_1 B_{s}_Foot_2"), ("C_Weapon",), torso="B_Chest_6", head="B_Head_3"),
    "2012_typhon_wild#9": Rear(
        (("B_L_Arm_02", "B_L_Forearm_01", "B_L_C_Hand_01"), ("B_R_Arm_01", "B_R_Forearm_01", "B_R_C_Hand_01")),
        sides("B_{s}_Leg_01 B_{s}_Claf_01 B_{s}_Foot_02"), ("C_Weapon", "C_A_Weapon", "C_Crankshaft", "B_Weapon"),
        torso="B_Body_04", head="B_Head_07"),
    "2013_cerber_summer#4": Rear(hide=("B_Staff", "B_Knife", "B_Bottle", "B_Axe", "B_Dagger", "B_Sword",
                                    "B_Weapon", "B_GN_Drive", "B_Cloth")),
    "2013_cerber_whirlwind#2": Rear(hide=("B_Cane", "B_Pack", "B_Axe", "B_Fnief", "B_Staff")),
    "2026_yu_nian#12": Rear(
        (("B_Arm_L", "B_Forearm_L", "B_Hand_L_Close_1"), ("B_Am_R", "B_Forearm_R", "B_Hand_R_Open_1")),
        sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}"), ("F_Line", "F_Basket", "F_Weapon"), torso="B_Breast"),
    "202_demkni_ambiencesynesthesia#7": Rear(
        (("B_L_Upperarm2", "B_L_Forearm2", "B_L_Hand_FP"), ("B_R_Upperarm2", "B_R_Forearm2", "B_HandGun_Plam")),
        SHANKS, ("Weapon_", "B_Shield", "B_StarA"), torso="B_Chest2", head="B_Face2"),
    "202_demkni_boc#1": Rear(
        arms("B_L_Hand_2", "B_R_Hand_2"), (LEGS[1], LEGS[0]), ("F_", "B_Weapon", "B_Grenade"), 1),
    "202_demkni_test#1": Rear(hide=("B_Shield", "B_Weapon")),
    "204_platnm_summer#3": Rear(sides("B_Arm_{s} B_Forearm_{s} B_Hand_{s}"),
                              sides("B_Thigh_{s} B_Calf_{s} B_Foot_{s}"), ("B_Weapon",)),
    "213_mostma_ambiencesynesthesia#6": Rear(
        (("B_L_Arm_I2", "B_L_Forearm_II2", "B_L_Hand_I_II2"), ("B_R_Arm_I2", "B_R_Forearm_I2", "B_R_F_Hand2")),
        sides("B_{s}_Leg_I2 B_{s}_Calf_I2 B_{s}_Foot_I2"), ("B_Wand",), torso="B_Chest_I2", head="B_Head_I2"),
    "213_mostma_epoque#5": Rear(hide=("B_Ghost", "B_Weapon")),
    "249_mlyss_ambiencesynesthesia#6": Rear(
        (("B_Arm_L", "B_Forearm_L", "B_Hand_R_Close2"), ("B_Arm_R", "B_Forearm_R", "B_Hand_R_Open_11")),
        sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}"), ("F_Weapon", "F_Ball", "B_Light"), torso="B_Breast"),
    "249_mlyss_boc#8": Rear(
        (("B_Arm_L", "B_Clothes_13", "B_Hand_L_Close_1"), ("B_Arm_R", "B_Clothes_8", "B_Hand_R_Close")),
        sides("B_Leg_{s} B_Calf_{s} B_Foot_{s}"), ("F_Weapon", "F_Stone"), torso="B_Clothes_1", head="B_Clothes_2"),
    "274_astesi_epoque#23": Rear(arms("B_Hand_L_Close", "B_Hand_L_Close_01"),
                                hide=("F_Weapon", "B_Box"), side=1),
    "274_astesi_epoque#5": Rear(hide=("B_Sword", "B_Ball", "B_Stand"), side=1),
    "274_astesi_shining#1": Rear(
        (("B_L_Arm_1", "B_L_Forearm_1", "B_L_Hand_01"), ("B_R_Arm_1", "B_R_Forearm_1", "B_R_Hand_1")),
        sides("B_{s}_Leg_1 B_{s}_Calf_1 B_{s}_Foot_2"), ("C_Sword",), torso="B_Chest_5", head="B_Head_2"),
    "293_thorns_boc#8": Rear(
        (("B_Arm_L", "B_Clothes_9", "F_Hand_L_Close2"), ("B_Arm_R", "B_Forearm_R", "B_Hand_R_Open_1")),
        sides("B_Leg_{s} B_Calf_{s} B_Shoes_{s}"), ("F_Weapon",), torso="B_Breast"),
    "293_thorns_it#1": Rear(arms("B_L_Hand_A"), hide=("Weapon", "B_Weapon", "Sack_", "Tube_")),
    "4027_heyak_ambiencesynesthesia#4": Rear(arms("B_L_Hand_A", "B_R_Handclose"), THIGHS,
                                         ("C_Weapon", "C_WPL"), head="B_Face"),
    "4027_heyak_epoque#50": Rear(arms("B_L_Hand_2", "B_R_Palm_8"),
                                 (LEGS[0], ("B_R_Leg", "B_R_Calf", "B_R_Foot_")), ("C_Weapon",), 1,
                                 torso="B_Chest3", head="B_Head4"),
    "4064_mlynar_epoque#28": Rear(
        (("B_L_Arm2", "B_L_Forearm_C2", "B_F_L_Hand"), ("B_R_Arm", "B_R_Forearm", "B_R_Hand_A")),
        (("B_L_Leg2", "B_L_Calf2", "B_L_Foot2"), ("B_R_leg2", "B_R_Calf2", "B_R_Foot2")),
        ("B_Sword",), torso="B_Chest5", head="B_Face2"),
    "4064_mlynar_iteration#3": Rear(arms("B_L_Hand", "F_L_Hand_A2"), (LEGS[0], ("F_R_Leg2", "F_R_Calf2", "F_R_Foot2")),
                                  ("F_Weapon", "C_Weapon", "B_Weapon"), 1),
    "4116_blkkgt_witch#5": Rear(arms("B_L_Hand_A", "B_R_Handclose"), THIGHS, ("C_Weapon", "B_Weapon"), head="B_Face"),
    "4119_wanqin_epoque#41": Rear(arms("B_L_Palm_1", "B_R_Palm_1"), hide=("C_",), side=1),
    "4121_zuole_nian#11": Rear(arms("B_L_Hand", "B_R_Hand_A"),
                                hide=("B_Weapon", "B_Scabbard", "F_Box", "B_Box"), head="B_Face"),
    "4121_zuole_sale#16": Rear(arms("B_L_Hand", "B_R_Handb"), hide=("C_Weapon", "C_Stone", "B_Sword"), head="F_Face2"),
    "4133_logos_ambiencesynesthesia#6": Rear(arms("F_La_Hand2", "B_R_Palm"), hide=("B_Weapon",)),
    "4146_nymph_ambiencesynesthesia#6": Rear(
        (("B_L_Arm_A", "B_L_Arm_B", "B_L_HandHold"), ("B_R_Arm_A", "B_R_Arm_B", "B_R_Hand")),
        sides("B_{s}_Leg_A B_{s}_Leg_B B_{s}_Foot"), ("B_Weapon", "B_Bag"), head="B_Face"),
    "4146_nymph_epoque#42": Rear(
        (("B_R_Arm_2", "B_R_ArmCake2", "B_R_Hand_Cake"),),
        sides("B_{s}_Leg_2 B_{s}_Leg_4 B_{s}_Foot2"), ("BP_", "B_Fork"), 1,
        torso="B_Chest2", head="B_Face2"),
    "4177_brigid_epoque#53": Rear(head="B_Face2"),
    "4179_monstr_boc#11": Rear(
        (("B_L_Upperarm2", "B_L_Forearm2", "B_L_Hand_Plam3"), ("B_R_Upperarm2", "B_R_Forearm2", "B_R_SleeveB")),
        SHANKS, ("Knf", "B_Knf", "Stong", "Skl1"), torso="B_Chest3", head="B_Face2"),
    "4182_oblvns_avemujica#1": Rear(arms("B_L_Hand_B"), sides("B_{s}_Leg B_{s}_Calf B_{s}_Shoe"),
                                   ("C_Weapon",), head="F_Head2", feet=("B_L_Shoes", "B_R_Shoes")),
    "4193_lemuen_ambiencesynesthesia#7": Rear(
        arms("F_Hand_Sp_11"), (("B_X_1", "B_X_2", "B_X_3"), ("B_Y_1", "B_Y_2", "B_Y_3")),
        ("F_Weapon", "F_HB"), feet=("B_Chair_7", "B_Chair_9")),
    "4195_radian_game#8": Rear(arms("B_L_Forearm", "B_R_Palm"), THIGHS,
                                ("B_L_YE", "B_R_YE", "B_LB_"), head="B_Face"),
    "472_pasngr_epoque#17": Rear(arms("B_L_Forearm", "B_R_palm"), hide=("Weapon", "B_R_Fist2", "Fly_")),
}

# Preserve the authored drape of shared capes and hanging strips while the
# arm chains are reposed. An empty anchor follows the torso.
OUTFIT_DRAPES = {
    "1016_agoat2_epoque#57": {"B_Coat_Arm": ""},
    "1031_slent2_epoque#32": {f"B_Coat_{part}": "" for part in "ABCdEFGHIJK"},
    "1040_blaze2_nlc#1": {"B_Belt_s": "", "B_Scarf": ""},
    "1040_blaze2_winter#5": {
        "B_R_Sleeve_D": "B_R_Sleeve_B1", "B_R_Sleeve_B": "B_R_Sleeve_D", "B_R_Sleeve_C": "B_R_Sleeve_C",
    },
    "1042_phatm2_sightseer#4": {
        "B_L_Ribbon_A": "B_L_Ribbon_root", "B_L_Ribbon_B": "B_L_Ribbon_root",
        "B_L_Ribbon_C": "B_L_Ribbon_root", "B_L_Ribbon_D": "",
    },
    "2013_cerber_whirlwind#2": {"B_L_Chains": ""},
    "204_platnm_summer#3": {"B_Arm_R_Tape": "", "B_Arm_L_Tape": ""},
    "213_mostma_ambiencesynesthesia#6": {
        "B_L_Skirt_III2": "",
        "B_R_Sleeve_I2": "B_R_Sleeve_I2", "B_R_Sleeve_IV2": "B_R_Sleeve_IV2", "B_R_Sleeve_V2": "B_R_Sleeve_IV2",
    },
    "249_mlyss_boc#8": {"B_Clothes_3": "", "B_Clothes_1": ""},
    "4027_heyak_ambiencesynesthesia#4": {"B_Beltcloth_A": "", "B_Beltcloth_B": ""},
    "4064_mlynar_iteration#3": {"B_L_Rib_B": "F_L_Rib_Ba2", "B_Back_Rope": "", "B_Rib_A": ""},
    "4116_blkkgt_witch#5": {
        "B_Cape_A": "", "B_Cape_B": "", "B_Armline": "",
        "B_L_Capeline": "", "B_R_Capeline": "", "B_M_Capeline": "", "B_L_Ribbon": "",
    },
    "4121_zuole_nian#11": {"B_R_Collar_Deco": "", "B_L_Collar_Deco": ""},
    "4121_zuole_sale#16": {"B_Chest_Lack": ""},
    "4133_logos_ambiencesynesthesia#6": {
        "B_L_Cloak_Down": "", "B_R_Cloak_Down": "", "B_Rb_Cloak": "", "B_Rbs_Cloak": "",
        "B_R_Sleeve_b": "", "B_L_Sleeve_b": "", "B_R_Coat_ub": "", "B_L_Coat_ua": "",
        "B_L_Sleeve_a": "", "B_R_Sleeve_a": "",
    },
    "4182_oblvns_avemujica#1": {"B_R_Dress_Adda": "", "B_R_Dress_Addb": ""},
    "4193_lemuen_ambiencesynesthesia#7": {"B_Annex_10": "", "B_Annex_9": "", "B_Annex_8": "", "B_Annex_5": ""},
    "4195_radian_game#8": {"B_R_Shawl_Line": "", "B_L_Shawl_Line": "", "B_R_Shawl": "", "B_L_Shawl": ""},
    "472_pasngr_epoque#17": {"B_Blue": "", "B_Blue_tape": "", "B_Blue_rope_b": ""},
}
