"""演奏能力属于具体服装和动作。角色名、道具或 ZIP 自报的声部不能证明有演奏动作。"""
from typing import NamedTuple


class Performance(NamedTuple):
    role: str
    slot: str
    source: str
    clip: str
    seconds: float
    sha256: str

    def supports(self, slot):
        return (self.slot == slot or (self.slot == "lead" and slot == "choir")
                or (slot == "strings" and self.slot in ("violin", "cello")))


SHEET = "performance.webp"
IDLE_SHEET = "idle.webp"


class Idle(NamedTuple):
    branch: str | None
    seconds: float
    rows: int
    sha256: str


# 原版 Idle 里也有拉弓、按键和扫弦。只取对应头部之下的原生轨道。
# 祐天寺若麦的待机只转鼓棒，不敲鼓，可保留整段动作。
IDLES = {
    "char_1037_amiya3": Idle("F_Head", 4., 5, "b00bb46eeae49409a0f6197fc6d38f151871d17b0f80d590a7bfd2f074681f90"),
    "char_245_cello": Idle("F_Head", 8., 8, "869ac4826329d27fa1cf3903e9eb20722ef4409cca8dd06bae20fb67edadf6d7"),
    "char_4182_oblvns": Idle("F_Head", 4., 5, "7cb602ab5bf3246bb2a8c3b23d781ac6238cc23757d278069ec83abd455e1f30"),
    "char_4183_mortis": Idle("F_Head", 20/3, 7, "62dcac964ea54d4a8600f598f9204d5e2794f59087988238d79779effccb381e"),
    "char_4184_dolris": Idle("F_Neck_A", 4., 5, "422d327ca020045f0e0a77b68d9dfee43916fdf2ec90ecb30fff8820bfe4e1b5"),
    "char_4185_amoris": Idle(None, 1., 3, "4320e48fca82b52212de9798835fabaabb9c3c42eba90e2e06fc3ca54b38571b"),
    "char_4186_tmoris": Idle("F_Head", 4., 5, "4b90ec16de56b3eb0c860e1220f2608ef0c215343efebe812c1aaaaa12bcaf72"),
}


# 与常驻模型共用角色包目录和安装流程。同一个干员的不同动作资源有各自的稳定标识。
# 时长来自原始动画。只登记已核对的动作图集，避免用改名的待机动作冒充演奏。
PERFORMANCES = {
    "char_1037_amiya3": Performance(
        "阿米娅（医疗）", "violin", "char_1037_amiya3_sale_13", "Attack", 1.6,
        "dd0bf351182aed9aece0a2cb4cf9ff2ea26d58c9c05ea640b9477ccf95602210"),
    "char_245_cello": Performance(
        "塑心", "cello", "char_245_cello", "Skill_3_Loop", 6.,
        "5e35552fd935b58b538de8917afff79bbea3d98c00530348fb754ba62b39b0e8"),
    "char_4182_oblvns": Performance(
        "丰川祥子", "piano", "char_4182_oblvns", "Skill_2_Loop_A", 1.3,
        "2a1e81df67fb02c8de7b0ec8060b17105e68e57414ed9eb0458a3db875cebf95"),
    "char_4183_mortis": Performance(
        "若叶睦", "guitar", "char_4183_mortis", "Attack", 1.2,
        "bb46263179d590042c167ecc95691e992c8683d9af8034f3ce5ca458b745514f"),
    "char_4184_dolris": Performance(
        "三角初华", "lead", "char_4184_dolris", "Skill_1_Loop", 10/3,
        "14dfe25c21c95676f40154e2636dabe023ce49e70edec28eaa94a79766ae3c7f"),
    "char_4185_amoris": Performance(
        "祐天寺若麦", "drums", "char_4185_amoris", "Skill_1", 1.8,
        "c9f8c10197bc5b3f5a2bbc07516efd3c6077d7c1b4e17338896279c6c33e069b"),
    "char_4186_tmoris": Performance(
        "八幡海铃", "bass", "char_4186_tmoris", "Skill_2_Loop", 2.,
        "d0e267b9916d0afaae8ccc266af41236c7c9ec9d34e6d1a82d5edc4b7350ff35"),
}
