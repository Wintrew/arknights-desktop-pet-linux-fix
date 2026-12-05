# 第三方素材与组件

根目录的项目非商业许可证适用于项目贡献者原创的程序、动画控制逻辑、构建脚本、测试和文档文字，仅允许非商业使用。发行包在 `Licenses/LICENSE` 中附有相同文本。

这是免费的非官方同人桌宠。《明日方舟》的角色名称、美术、纹理、骨骼和预制动作归上海鹰角网络有限公司及相应权利人。基建模型来源 Ark-Models 注明仅限非商业用途。战斗背面模型来源 ArknightsResource 将其项目用途说明为学习和研究。使用角色内容渲染出的 `assets/back`、`assets/back-dance`、`assets/hang` 图像、设备列表头像（`assets/portraits`）、应用图标（含 `packaging/Amiya.ico`）、教程截图和演示中的角色画面同样涉及原素材权利。[基建素材版权声明](https://github.com/isHarryh/Ark-Models#版权声明) · [战斗素材来源声明](https://github.com/fexli/ArknightsResource/blob/53d2ac251329a54d714dec3b0b6fbdbedef1df17/README.md#0x00-legal-notice)

贝洛内（德米特里）、逻各斯、缄默德克萨斯、Mon3tr、异客、维什戴尔、左乐、电弧和纯烬艾雅法拉的默认服装基建模型来自 Ark-Models 的固定提交。[模型目录](https://github.com/isHarryh/Ark-Models/tree/40f15061a722e2d7afbc743c75d991b4db3c0203/models)

Spine C Runtime 3.8 版权所有 Esoteric Software LLC。集成和分发适用随附的 2019 年版 Spine Runtimes License Agreement。如未按 Spine Editor License Agreement 第 2 节取得集成授权，则每位产品用户须取得自己的 Spine Editor 许可证。完整条款在仓库的 `vendor/spine-c/LICENSE` 及发行包的 Licenses/Spine 目录中。[Spine 运行时许可证](https://github.com/EsotericSoftware/spine-runtimes/blob/3.8/LICENSE)

macOS、Windows 和 Linux 包动态加载 Qt、PySide6 和 Shiboken6（6.8.3）。这些组件按各自的开源许可证分发，LGPLv3 的库可按许可证规定进行替换，并可为调试修改后的库进行逆向工程。包内附有 GPLv3、LGPLv3 许可文本。对应源代码见 [Qt 6.8.3](https://download.qt.io/archive/qt/6.8/6.8.3/) 和 [Qt for Python](https://code.qt.io/cgit/pyside/pyside-setup.git/tag/?h=v6.8.3)。

发行包随附 CPython 3.12.10 和 PyInstaller 6.22.3 引导程序。Python 许可和 PyInstaller 引导程序例外条款位于 macOS 应用的 `Contents/Resources/Licenses` 或 Windows、Linux 文件夹的 `_internal/Licenses`。[CPython 源码](https://github.com/python/cpython/tree/v3.12.10) · [PyInstaller 源码](https://github.com/pyinstaller/pyinstaller)

Linux 的声音采集使用桌面系统提供的 `libpulse.so.0`。随 Linux 包分发的 Ubuntu 共享库版权声明位于 `_internal/Licenses/Ubuntu`。

Windows 与 Linux 安装包使用 cryptography 生成局域网文件传输的临时设备证书。cryptography、cffi 及 pycparser 的许可随包附于 Licenses 目录。macOS 使用系统自带的 LibreSSL 生成证书。

Linux 版通过 python-xlib 读取 X11 窗口的边框和堆叠顺序。该库和依赖 six 的许可随 Linux 包分发。[python-xlib 源码](https://github.com/python-xlib/python-xlib) · [six 源码](https://github.com/benjaminp/six)

## 板凳素材

休息用的板凳精灵由本项目使用 ImageGen 单独生成。导出时裁去了透明边距，并保留了透明通道。对于贡献者有权授权的部分，这张板凳图也按项目非商业许可证提供。[板凳精灵](assets/rest_bench.png)

生成提示词为「透明背景的明日方舟基建小人家具精灵。单独一张矮而宽的无靠背木板凳，暖灰木面、深灰金属凳脚、细深色描边、简洁赛璐璐明暗。近正面略见右侧与少量坐面，长边接近水平。完整四脚，适合缩小显示，无人、无字、无地面或投影。」

## 转身的背面帧

背身舞步和扒窗下落使用同一批默认服装的背面骨骼制作。`assets/back-dance` 收录「背身踏拍」和「背身回望」，`assets/hang` 收录每位干员抓住窗沿、屈膝以及放直身体的连续姿态和抓点。

`assets/back` 中的透明帧图使用阿米娅、淬羽赫默、新约能天使、塞雷娅、缪尔赛思、霍尔海雅、万顷、塔露拉（友方）和复奏默认服装的战斗背面骨骼与原版 Idle 动作渲染。渲染时隐藏了战斗武器及其特效。新约能天使和塔露拉（友方）的基建图集还收录了同一服装的高分辨率背面部件，转身、背身舞步和扒窗动作均使用这些部件。角色美术、纹理和动作的权利归原权利人所有。[战斗背面素材来源](https://github.com/fexli/ArknightsResource/tree/53d2ac251329a54d714dec3b0b6fbdbedef1df17/spine) · [基建素材来源](https://github.com/isHarryh/Ark-Models)

贝洛内（德米特里）、逻各斯、缄默德克萨斯、Mon3tr、异客、维什戴尔、左乐、电弧和纯烬艾雅法拉同样使用默认服装的战斗背面骨骼。缄默德克萨斯的背面帧搭配基建模型里的高清图集渲染。[新增角色背面素材来源](https://github.com/fexli/ArknightsResource/tree/344f8aea8fe5054168352c5b41032df73a2bb736/spine)

## 大肥鱼与塔露拉火雨

大肥鱼是 DeepSeek 社区的鲸鱼娘。原型「溟月」由上善无形创作，鲸鱼女仆二次设计出自 ZipZipPipe。角色资料参照 YunYueSama 和 xiaoweigen 整理的设定。项目使用内置 ImageGen 参照女仆版六视图绘制了透明部件，包括正背头部、后发、鲸尾、正背裙装、上臂、袖口、手、大腿、白袜和鞋。背身动作另用一体绘制的背面长发和带白袜的后跟，以现有双臂骨架驱动，并自行合成头像、背身舞步和扒窗动作。这组角色美术及其衍生帧采用 CC BY-NC-SA 4.0。[设定与署名记录](https://github.com/xiaoweigen/deepseek-dafeiyu-assets/blob/main/NOTICE.md) · [YunYueSama 角色设定](https://github.com/YunYueSama/codex-deepseek-pet) · [许可全文](https://creativecommons.org/licenses/by-nc-sa/4.0/)

生成要求为浅矢车菊蓝到天蓝色的长卷发、单根弯呆毛、带蓝结的白尖耳鳍、白褶发箍、鲸鱼围裙、金纹裙边、白褶袜与金扣圆头鞋。桌宠采用较宽的四肢轮廓和赛璐璐阴影。[部件目录](assets/dafeiyu)

技能图标使用游戏战斗界面的 `sprite_skill_ready`。火雨取自国服 Android 资源版本 `26-11-27-15-06-12-14016618` 的 `battle/prefabs/effects/oxi.814139.ab`。桌宠将三技能 `oxi_skill_03_trail_01` 中的 `mesh_sphere_054` 三维核心和 `fire_34_6` 粒子图预渲染为透明动画帧，另行编排桌面上的弹道和时序。桌面火雨的横向队列参考 JT8-3 的「不息恶火」。[关卡实战图](https://maito52.hatenablog.com/entry/2025/01/12/000000) 这些游戏美术归鹰角网络及相应权利人。[游戏资源清单](https://ak.hycdn.cn/assetbundle/official/Android/assets/26-11-27-15-06-12-14016618/hot_update_list.json)
