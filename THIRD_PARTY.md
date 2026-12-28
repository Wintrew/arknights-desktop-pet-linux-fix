# 第三方素材与组件

根目录的项目非商业许可证适用于项目贡献者原创的程序、动画控制逻辑、构建脚本、测试和文档文字，仅允许非商业使用。发行包在 `Licenses/LICENSE` 中附有相同文本。

这是免费的非官方同人桌宠。《明日方舟》的角色名称、美术、纹理、骨骼和预制动作归上海鹰角网络有限公司及相应权利人。基建模型来源 Ark-Models 注明仅限非商业用途。战斗背面模型来源 ArknightsResource 将其项目用途说明为学习和研究。使用角色内容渲染出的 `assets/back`、`assets/back-dance`、`assets/hang` 图像、设备列表头像（`assets/portraits`）、应用图标（含 `packaging/Amiya.ico`）、教程截图和演示中的角色画面同样涉及原素材权利。[基建素材版权声明](https://github.com/isHarryh/Ark-Models#版权声明) · [战斗素材来源声明](https://github.com/fexli/ArknightsResource/blob/53d2ac251329a54d714dec3b0b6fbdbedef1df17/README.md#0x00-legal-notice)

贝洛内（德米特里）、逻各斯、缄默德克萨斯、Mon3tr、异客、维什戴尔、左乐、电弧、纯烬艾雅法拉、旅骨、丰川祥子、刻俄柏、赫拉格、予愿安洁莉娜、莫菲丝、水灯心、余、提丰、莫斯提马和星极的默认服装基建模型来自 Ark-Models 的固定提交。[模型目录](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models)

凛御银灰和圣聆初雪使用本地提供的 Ark-Models 基建模型 [1045_svash2](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/1045_svash2) 和 [1046_sbell2](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/1046_sbell2)。背面素材与头像来自本地提供的 [ArknightsResource](https://github.com/fexli/ArknightsResource/tree/97d32049b27929a9d5f4a18018a396d69b5e99d2)。

缪尔赛思的[流形](https://github.com/fexli/ArknightsResource/tree/97d32049b27929a9d5f4a18018a396d69b5e99d2/spine/token_10030_mlyss_wtrman)和维什戴尔的[魂灵之影](https://github.com/fexli/ArknightsResource/tree/97d32049b27929a9d5f4a18018a396d69b5e99d2/spine/token_10035_wisdel_wward)使用本地提供的 ArknightsResource 中各两款时装的 Front 骨骼、图集和贴图。素材位于 `assets/effects/flowing_shape` 和 `assets/effects/soul_shadow`。原美术与动画权利归相应权利人。

逻各斯圆凳滑行使用「罗德岛工作间」中的[白色圆凳](https://wiki.biligame.com/arknights/白色圆凳)。[渲染脚本](packaging/render_stool.py)使用本地主题包 `furni_set_elite.zip` 中的 `furni_elite_stool_01` 模型和贴图生成[透明图层](assets/logos_stool.png)。游戏美术及其衍生画面的权利归原权利人所有。

## 服装、预览与轮椅

35 位《明日方舟》角色的 59 套额外服装使用本地提供的 [Ark-Models 基建模型](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models)。职业分类和服装名称对应 ArknightsResource 的[角色表](https://github.com/fexli/ArknightsResource/blob/97d32049b27929a9d5f4a18018a396d69b5e99d2/gamedata/excel/character_table.json)与[时装表](https://github.com/fexli/ArknightsResource/blob/97d32049b27929a9d5f4a18018a396d69b5e99d2/gamedata/excel/skin_table.json)。[服装目录](deskpet/animation/outfits.py)保留各套基建模型的标识。头像、动态预览、转身、背身舞步和扒窗图像均沿用对应服装的美术。背面骨骼来自同一份本地提供的 [ArknightsResource 战斗模型](https://github.com/fexli/ArknightsResource/tree/97d32049b27929a9d5f4a18018a396d69b5e99d2/spine)。

通用轮椅的[前后两层图集](assets/wheelchair)由[提取脚本](packaging/extract_wheelchair.py)从[蕾缪安默认服装的基建模型](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/4193_lemuen)渲染。脚本保留车架和轮组，另外绘制推把。纯烬艾雅法拉「远行前的野餐」的小羊和下地站姿来自[该服装的基建模型](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/1016_agoat2_epoque%2334)。上述游戏素材及衍生画面涉及的原作权利仍归相应权利人。

尤里卡的原装电竞椅、人物骨骼、表情和头像来自本地提供的 [Ark-Models 4091_ulika](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/4091_ulika)。直播间背景与界面由程序绘制，参考了用户提供的游戏直播场景截图。

直播间另使用本地提供的[尤里卡「云上直播间」基建模型](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models/4091_ulika_sanrio%231)。站姿由桌宠在运行时调整，模型与服装所含联动美术归原作及相应权利人。

## 基建宿舍

家具主题、物件定义和原版布置来自 [ArknightsResource 的 building_data.json](https://github.com/fexli/ArknightsResource/blob/97d32049b27929a9d5f4a18018a396d69b5e99d2/gamedata/excel/building_data.json)。预览图和可选主题包使用本地静态模型与贴图导出，源版本见[国服 Android 资源清单](https://ak.hycdn.cn/assetbundle/official/Android/assets/26-11-27-15-06-12-14016618/hot_update_list.json)。原作及联动美术归各自权利人所有。

## 桌面乐队

角色资源中的演奏图集由用户提供的 ArknightsResource 正面模型与动作渲染，素材信息见[角色动作清单](docs/polytrack/roles.md)。它们不包含在主安装包中。

## 运行时与依赖

Windows 可选动捕组件单独打包，使用 [MediaPipe](https://github.com/google-ai-edge/mediapipe)、[OpenCV](https://github.com/opencv/opencv) 与 [NumPy](https://github.com/numpy/numpy)。组件的 `Licenses` 目录收录依赖许可，`Licenses/models.txt` 列出 Google MediaPipe Tasks 人体、面部和手部模型的下载地址与 SHA-256。桌宠主程序不含这些模型。

Spine C Runtime 3.8 版权所有 Esoteric Software LLC。集成和分发适用随附的 2019 年版 Spine Runtimes License Agreement。如未按 Spine Editor License Agreement 第 2 节取得集成授权，则每位产品用户须取得自己的 Spine Editor 许可证。完整条款在仓库的 `vendor/spine-c/LICENSE` 及发行包的 Licenses/Spine 目录中。[Spine 运行时许可证](https://github.com/EsotericSoftware/spine-runtimes/blob/3.8/LICENSE)

macOS、Windows 和 Linux 包动态加载 Qt、PySide6 和 Shiboken6（6.8.3）。这些组件按各自的开源许可证分发，LGPLv3 的库可按许可证规定进行替换，并可为调试修改后的库进行逆向工程。包内附有 GPLv3、LGPLv3 许可文本。对应源代码见 [Qt 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/) 和 [Qt for Python](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.8.3)。

发行包随附 CPython 3.12.10 和 PyInstaller 6.22.3 引导程序。Python 许可和 PyInstaller 引导程序例外条款位于 macOS 应用的 `Contents/Resources/Licenses` 或 Windows、Linux 文件夹的 `_internal/Licenses`。[CPython 源码](https://github.com/python/cpython/tree/v3.12.10) · [PyInstaller 源码](https://github.com/pyinstaller/pyinstaller)

Linux 的声音采集使用桌面系统提供的 `libpulse.so.0`。随 Linux 包分发的 Ubuntu 共享库版权声明位于 `_internal/Licenses/Ubuntu`。

Windows 与 Linux 安装包使用 cryptography 生成局域网文件传输的临时设备证书。cryptography、cffi 及 pycparser 的许可随包附于 Licenses 目录。macOS 使用系统自带的 LibreSSL 生成证书。

Linux 版通过 python-xlib 读取 X11 窗口的边框和堆叠顺序。该库和依赖 six 的许可随 Linux 包分发。[python-xlib 源码](https://github.com/python-xlib/python-xlib) · [six 源码](https://github.com/benjaminp/six)

## 《重返未来：1999》十四行诗、牙仙和 37

角色形象、原始骨骼、纹理和游戏动作归深蓝互动及相应权利人。项目使用本地提供的[十四行诗](https://github.com/myssal/Reverse-1999-CN-Asset/tree/0d58a3479ea7ebe8641bd54d010e6701253da4d0/roles/302301_shisihangshi)、[牙仙](https://github.com/myssal/Reverse-1999-CN-Asset/tree/0d58a3479ea7ebe8641bd54d010e6701253da4d0/roles/305301_yaxian)和 [37](https://github.com/myssal/Reverse-1999-CN-Asset/tree/0d58a3479ea7ebe8641bd54d010e6701253da4d0/roles/v1a4_306601_37) 的默认服装素材，将荒原模型的 Spine 4.2 骨架和图集转换为适配本项目 Spine 3.8 运行时的资源，文件名以 `re1999_` 开头。

头像取自待机姿势。十四行诗和牙仙的背面由模型分件重新组合，37 的背面使用战斗模型中的背面分件。背身舞步和扒窗动作为桌宠单独编排。项目代码许可证不涵盖原游戏素材。

## PRTS 角色卡

`assets/social/operator_cards.json` 依据 PRTS 贡献者整理的干员条目、密录和剧情索引，由千问生成中文摘要。每张卡附有来源修订链接，性格栏为桌宠互动使用的推断。角色设定及游戏原文归上海鹰角网络科技有限公司及相应权利人。PRTS 贡献者编写的内容及本项目对这些内容的改编按 CC BY-NC-SA 4.0 署名、非商业性使用、相同方式共享。[PRTS 干员一览](https://prts.wiki/w/干员一览) · [PRTS 剧情索引](https://prts.wiki/w/干员剧情一览) · [许可全文](https://creativecommons.org/licenses/by-nc-sa/4.0/)

## 板凳素材

休息用的板凳精灵由本项目使用 ImageGen 单独生成。导出时裁去了透明边距，并保留了透明通道。对于贡献者有权授权的部分，这张板凳图也按项目非商业许可证提供。[板凳精灵](assets/rest_bench.png)

生成提示词为「透明背景的明日方舟基建小人家具精灵。单独一张矮而宽的无靠背木板凳，暖灰木面、深灰金属凳脚、细深色描边、简洁赛璐璐明暗。近正面略见右侧与少量坐面，长边接近水平。完整四脚，适合缩小显示，无人、无字、无地面或投影。」

## 手持互动物件

「查看板夹」沿用缪尔赛思默认基建模型已有的 `F_Board` 附件。桌宠从已安装的角色包读取这一区域，并按自定义抓点和手臂姿势绘制。[仓库中的基建图集定义](assets/build_char_249_mlyss.atlas) · [基建素材来源](https://github.com/isHarryh/Ark-Models)

## 转身的背面帧

默认服装和额外服装分别制作背面帧。`assets/back-dance` 收录「背身踏拍」和「背身回望」，`assets/hang` 收录各套服装下抓住窗沿、屈膝以及放直身体的连续姿态和抓点。

`assets/back` 中的透明帧图使用阿米娅、淬羽赫默、新约能天使、塞雷娅、缪尔赛思、霍尔海雅、万顷、塔露拉（友方）和复奏默认服装的战斗背面骨骼与原版 Idle 动作渲染。渲染时隐藏了战斗武器及其特效。新约能天使和塔露拉（友方）的基建图集还收录了同一服装的高分辨率背面部件，转身、背身舞步和扒窗动作均使用这些部件。角色美术、纹理和动作的权利归原权利人所有。[战斗背面素材来源](https://github.com/fexli/ArknightsResource/tree/53d2ac251329a54d714dec3b0b6fbdbedef1df17/spine) · [基建素材来源](https://github.com/isHarryh/Ark-Models)

贝洛内（德米特里）、逻各斯、缄默德克萨斯、Mon3tr、异客、维什戴尔、左乐、电弧、纯烬艾雅法拉、旅骨、丰川祥子、刻俄柏、赫拉格、予愿安洁莉娜、莫菲丝、水灯心、余、提丰、莫斯提马和星极同样使用默认服装的战斗背面骨骼。缄默德克萨斯的背面帧搭配基建模型里的高清图集渲染。[新增角色背面素材来源](https://github.com/fexli/ArknightsResource/tree/344f8aea8fe5054168352c5b41032df73a2bb736/spine)

圣约送葬人、蕾缪安、玛恩纳、棘刺、烛煌、妮芙、伊芙利特、荒芜拉普兰德、凯尔希、酒神、锏、白金、望和可露希尔使用本地提供的 [Ark-Models 默认基建模型](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models) 和 [ArknightsResource 战斗背面模型](https://github.com/fexli/ArknightsResource/tree/97d32049b27929a9d5f4a18018a396d69b5e99d2/spine)。头像和离线预览取自基建待机姿势，转身、背身舞步和扒窗图集由背面模型渲染。

## 大肥鱼与塔露拉火雨

大肥鱼是 DeepSeek 社区的鲸鱼娘。原型「溟月」由上善无形创作，鲸鱼女仆二次设计出自 ZipZipPipe。角色资料参照 YunYueSama 和 xiaoweigen 整理的设定。项目使用内置 ImageGen 参照女仆版六视图绘制了透明部件，包括正背头部、后发、鲸尾、正背裙装、上臂、袖口、手、大腿、白袜和鞋。正面复用塞雷娅的双臂骨骼。背面帧图用独立部件合成，包含一体绘制的背面长发和带白袜的后跟。头像、背身舞步和扒窗动作的生成过程见[大肥鱼的素材与动画实现](docs/大肥鱼素材与动画实现.md)。这组角色美术及其衍生帧采用 CC BY-NC-SA 4.0。[设定与署名记录](https://github.com/xiaoweigen/deepseek-dafeiyu-assets/blob/main/NOTICE.md) · [YunYueSama 角色设定](https://github.com/YunYueSama/codex-deepseek-pet) · [许可全文](https://creativecommons.org/licenses/by-nc-sa/4.0/)

生成要求为浅矢车菊蓝到天蓝色的长卷发、单根弯呆毛、带蓝结的白尖耳鳍、白褶发箍、鲸鱼围裙、金纹裙边、白褶袜与金扣圆头鞋。桌宠采用较宽的四肢轮廓和赛璐璐阴影。[部件目录](assets/dafeiyu)

技能图标使用游戏战斗界面的 `sprite_skill_ready`。火雨取自国服 Android 资源版本 `26-11-27-15-06-12-14016618` 的 `battle/prefabs/effects/oxi.814139.ab`。桌宠将三技能 `oxi_skill_03_trail_01` 中的 `mesh_sphere_054` 三维核心和 `fire_34_6` 粒子图预渲染为透明动画帧，另行编排桌面上的弹道和时序。桌面火雨的横向队列参考 JT8-3 的「不息恶火」。[关卡实战图](https://maito52.hatenablog.com/entry/2025/01/12/000000) 这些游戏美术归鹰角网络及相应权利人。[游戏资源清单](https://ak.hycdn.cn/assetbundle/official/Android/assets/26-11-27-15-06-12-14016618/hot_update_list.json)
