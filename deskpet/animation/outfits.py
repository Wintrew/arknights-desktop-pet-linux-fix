"""职业与服装目录。角色身份固定，服装 ID 对应各自的基建模型。"""
from deskpet.animation.roster import ROSTER


# Local character_table profession and skin_table buildingId. Only the registered
# operator form is included, so alternate professions stay separate.
_BY_CATEGORY = {
    "先锋": ("缪尔赛思", "万顷", "可露希尔", "凛御银灰"),
    "近卫": ("塔露拉（友方）", "贝洛内（德米特里）", "左乐", "丰川祥子", "赫拉格", "星极", "圣约送葬人", "玛恩纳", "棘刺", "锏"),
    "重装": ("塞雷娅", "余"),
    "狙击": ("维什戴尔", "水灯心", "提丰", "蕾缪安", "白金"),
    "术师": ("阿米娅", "霍尔海雅", "复奏", "逻各斯", "异客", "刻俄柏", "莫菲丝", "莫斯提马", "烛煌", "妮芙", "伊芙利特", "荒芜拉普兰德", "圣聆初雪"),
    "医疗": ("Mon3tr", "纯烬艾雅法拉", "凯尔希"),
    "辅助": ("淬羽赫默", "电弧", "酒神", "尤里卡"),
    "特种": ("新约能天使", "缄默德克萨斯", "旅骨", "予愿安洁莉娜", "望"),
}
CATEGORIES = (*_BY_CATEGORY, "联动")
CATEGORY_BY_ROLE = {role: "联动" for role in ROSTER}
CATEGORY_BY_ROLE.update((role, category) for category, roles in _BY_CATEGORY.items() for role in roles)

_NAMES = {
    "build_char_002_amiya_winter#1": "报童",
    "build_char_002_amiya_epoque#4": "见习联结者",
    "build_char_002_amiya_test#1": "播种者",
    "build_char_249_mlyss_boc#8": "新枝",
    "build_char_249_mlyss_ambiencesynesthesia#6": "漫步于黄金之梦",
    "build_char_202_demkni_test#1": "铁律",
    "build_char_202_demkni_boc#1": "坚城",
    "build_char_202_demkni_ambiencesynesthesia#7": "黑白冷峻",
    "build_char_1031_slent2_epoque#32": "栖息",
    "build_char_1041_angel2_iteration#6": "寻翼之歌",
    "build_char_4027_heyak_epoque#50": "恒久祭礼",
    "build_char_4027_heyak_ambiencesynesthesia#4": "历世流风",
    "build_char_4119_wanqin_epoque#41": "万顷阳光",
    "build_char_4133_logos_ambiencesynesthesia#6": "辉煌的静谧",
    "build_char_1028_texas2_epoque#36": "幽兰秘辛",
    "build_char_1028_texas2_iteration#1": "破翼者",
    "build_char_4179_monstr_boc#11": "锋锐",
    "build_char_472_pasngr_epoque#17": "今昔须臾之梦",
    "build_char_1035_wisdel_sale#14": "超新星",
    "build_char_1035_wisdel_game#9": "绝对主角",
    "build_char_4121_zuole_sale#16": "无息破局",
    "build_char_4121_zuole_nian#11": "少年游",
    "build_char_4195_radian_game#8": "乱数法则",
    "build_char_1016_agoat2_epoque#34": "远行前的野餐",
    "build_char_1016_agoat2_epoque#57": "后来的故事",
    "build_char_4182_oblvns_avemujica#1": "旋律的主人",
    "build_char_2013_cerber_whirlwind#2": "无拘无束",
    "build_char_2013_cerber_summer#4": "夏卉 FA333",
    "build_char_188_helage_snow#9": "严霜之下",
    "build_char_188_helage_boc#2": "歧路幻影",
    "build_char_4177_brigid_epoque#53": "轻语入梦",
    "build_char_2026_yu_nian#12": "愿清晓",
    "build_char_2012_typhon_summer#17": "温差 RT.RX07",
    "build_char_2012_typhon_wild#9": "北地引路人",
    "build_char_213_mostma_epoque#5": "除魅",
    "build_char_213_mostma_ambiencesynesthesia#6": "幻语乐痕",
    "build_char_274_astesi_epoque#5": "寻耀",
    "build_char_274_astesi_epoque#23": "奇工妙想",
    "build_char_274_astesi_shining#1": "殿堂上的游禽",
    "build_char_1032_excu2_sale#12": "众志归一",
    "build_char_1032_excu2_sanrio#2": "蒸汽寻踪者",
    "build_char_4193_lemuen_ambiencesynesthesia#7": "暮星安魂曲",
    "build_char_4064_mlynar_epoque#28": "远路",
    "build_char_4064_mlynar_iteration#3": "苍茫怒号",
    "build_char_293_thorns_boc#8": "锋潮",
    "build_char_293_thorns_it#1": "惬意",
    "build_char_1040_blaze2_winter#5": "夜归人",
    "build_char_1040_blaze2_nlc#1": "夜行烛火",
    "build_char_4146_nymph_epoque#42": "甜美配方",
    "build_char_4146_nymph_ambiencesynesthesia#6": "繁花梦幻谈",
    "build_char_134_ifrit_summer#1": "日晒 SS.SP",
    "build_char_134_ifrit_kfc#1": "儿童派对",
    "build_char_134_ifrit_rilakkuma#1": "轻松旅途",
    "build_char_1038_whitw2_sale#15": "无序的谦卑",
    "build_char_003_kalts_sale#14": "时遗",
    "build_char_003_kalts_boc#6": "残余",
    "build_char_1042_phatm2_sightseer#4": "真我自扼",
    "build_char_4116_blkkgt_witch#5": "暗月的影子",
    "build_char_204_platnm_summer#3": "灿阳朝露 SD05",
}
_CHOICES = {
    role: (("", "默认服装"), *((asset, label) for asset, label in _NAMES.items()
                          if asset.startswith(profile.asset + "_")))
    for role, profile in ROSTER.items()
}
# Only the front skeleton is available for this costume. Keep desktop actions,
# saved outfits and visits on the regular wardrobe.
CLOUD_STUDIO = "build_char_4091_ulika_sanrio#1"
_STUDIO_CHOICES = {"尤里卡": ((CLOUD_STUDIO, "云上直播间"),)}


def outfit_choices(role, *, studio=False):
    """按游戏内顺序列出默认服装和适用的时装。"""
    return _CHOICES[role] + (_STUDIO_CHOICES.get(role, ()) if studio else ())


def valid_outfit(role, outfit, *, studio=False):
    """只接受该角色名下的服装，禁止从设置或网络直接传入文件路径。"""
    return isinstance(role, str) and isinstance(outfit, str) and role in _CHOICES and any(
        key == outfit for key, _ in outfit_choices(role, studio=studio))


def outfit_available(role, outfit):
    """判断指定服装的模型能否从预装目录或角色包载入。"""
    from deskpet.animation.role_assets import role_asset_root

    return role_asset_root(role, outfit) is not None


def default_outfit(settings, role):
    """只有明确指定了默认皮肤才返回标识。空串代表指定了原装。"""
    outfit = settings.value(f"defaultOutfits/{ROSTER[role].asset}")
    return outfit if valid_outfit(role, outfit) and outfit_available(role, outfit) else None


def set_default_outfit(settings, role, outfit):
    """独立保存默认皮肤，取消时恢复按上次应用的服装选择。"""
    key = f"defaultOutfits/{ROSTER[role].asset}"
    if outfit is None:
        settings.remove(key)
    elif valid_outfit(role, outfit) and outfit_available(role, outfit):
        settings.setValue(key, outfit)


def saved_outfit(settings, role):
    """优先使用指定的默认皮肤，未指定时沿用上次应用的服装。"""
    preferred = default_outfit(settings, role)
    if preferred is not None:
        return preferred
    outfit = settings.value(f"outfits/{ROSTER[role].asset}", "")
    return outfit if outfit and valid_outfit(role, outfit) and outfit_available(role, outfit) else ""
