# 明日方舟桌宠

七位角色会沿桌面下沿行走。右键可以切换角色，按住手掌、胸口或任意一条小腿，可以用不同的姿势把她拎起来。

## 安装 Windows 版

从 [GitHub Releases](https://github.com/tangjiewei0336/arknights-desktop-pet/releases/latest) 下载 **Windows-x64.zip**，将整个压缩包解压，双击文件夹中的 **ArknightsDesktopPet.exe**。应用内置七套模型和运行环境，可以离线使用。移动桌宠时请一并移动旁边的 `_internal` 文件夹。

## 安装 macOS 版

从 [GitHub Releases](https://github.com/tangjiewei0336/arknights-desktop-pet/releases/latest) 下载 DMG，打开后将 **Arknights Desktop Pet** 拖入 **Applications**。应用自带七套模型、Python、Qt 和 Spine 运行时，安装后可离线使用。通用二进制面向 macOS 14.4 及以上的 Apple Silicon 与 Intel Mac。此版本使用本地临时签名，尚未取得 Apple Developer ID 签名及公证，首次打开时 Gatekeeper 可能拦截。

## 局域网穿屏

两台电脑连到同一个可互访的局域网，在各自的桌宠上右键打开「局域网穿屏」，勾选「开启局域网穿屏」。菜单会显示已发现的电脑数。名字默认取自电脑账号，可在「修改我的名字」中更改，重启后会记住名字和开关。

- 每次走到桌面的左墙或右墙，桌宠有 **25%** 的概率随机去另一台已开启的电脑。访客从对面屏幕相应的边缘走进来，头顶显示主人的名字，也可以和当地桌宠一起活动。访客再次碰壁可以继续串门或回家。
- 在 Mac 菜单栏或 Windows 系统托盘右键点击阿米娅图标，选择「召回我的桌宠」，她就会回到鼠标所在的屏幕。接待方也可以右键访客选择「送回主人身边」。关闭穿屏或连接中断时，桌宠会自动回家。
- 两端通过 IPv4 广播与单播应答发现彼此（UDP 45932）。1.6.1 起，即使只有一方能主动建立 TCP 连接，对方也可以用这条连接送桌宠来访。两台都更新即可使用双向邀请。第一次开启时，如系统询问，请允许桌宠访问本地网络；Windows 防火墙需允许应用在对应的专用网络通信。访客 Wi-Fi 的设备隔离或跨子网会影响发现。

## 从源码运行

双击 macOS 的 `启动阿米娅.command`。首次启动需要 Python 3.10+、C 编译器（macOS 可用 Xcode Command Line Tools）和网络来安装 PySide6。脚本在项目内创建虚拟环境，首次运行或 C 源码更改后编译 Spine 模块。之后可以离线运行。

- 鼠标移到角色身上，她会停步举起双手。头顶依次弹出「上一首」「播放 / 暂停」「下一首」，随后她放下双手回到待机。把指针移到按钮上即可控制当前响应系统媒体键的播放器。移开后按钮收起，角色恢复行走。macOS 推荐先将应用拖入「应用程序」再启动。首次点击媒体按钮时，桌宠会向系统申请辅助功能权限，按系统提示打开桌宠的开关后再次点击即可。若曾关闭提示，再点媒体按钮会打开对应设置页。从源码运行时，授权条目可能显示为 Python 或启动它的终端。右键打开「切换角色」，再选择干员。
- 右键打开「人物大小」，可选大（100%）、中（80%）、小（60%）。所有角色共用此设置，重启后会记住。
- 可选阿米娅、克丽斯腾、缪尔赛思、塞雷娅、淬羽赫默、新约能天使和霍尔海雅。克丽斯腾使用战斗模型的 `Move_A` 和 `Idle_A`，其他角色使用默认服装的基建行走和待机动画。
- 角色走路或悬停时，右键选择「后空翻」。她会先屈髋下蹲、向后摆臂，蹬地时就开始向后旋转。离地后弯腰收膝，收团越紧转得越快，落地前展体减速，脚触地后再下蹲缓冲并接回走路。
- 指针进入手掌周围 32 个逻辑像素时会变成手形。按住左键提起任意一只手，左右拖动或突然停下，可以看到身体摆动并逐渐稳定。
- 按住胸口向上拖，角色会像被叼起的小猫一样低头、蜷腿。松手后她会伸腿迎地，屈膝缓冲，再站直。
- 按住左腿或右腿向上拖，角色会绕被抓住的小腿翻转倒挂。松手后她从当前角度收身侧落，用手撑地，把脚收回身下再站起来。
- 松手会保留拖动速度，角色落回桌面下沿后恢复行走。切换到其他普通窗口后桌宠仍保持置顶。右键打开「表情」，可选择随互动变化、微笑、紧张或闭眼，也可以从右键菜单退出。

## 动画实现

Qt 6 提供透明置顶窗口、鼠标事件与桌面坐标。画布按所在屏幕的设备像素比绘制，支持 Retina 和 Windows 分数缩放。每帧由 Spine 3.8 采样骨骼、插槽和蒙皮网格，原生模块按模型绘制顺序将图集纹理合成到 Qt 图像。

提起时会冻结行走轨道的最后一个姿势，并过渡到待机。肩、肘逐渐伸直，桌宠根据当前手掌坐标跟随鼠标，拖动加速度驱动身体摆动。克丽斯腾的左手在袖内，使用可见袖口作为抓取点。每套模型单独绑定骨骼和插槽。七套步态分别校准了步幅、支撑相、左右鞋底接触点和地面高度。新约能天使使用完整的原版蹦跳步，用短暂踩实地面的两段动作匹配桌面移动速度。其余角色承重时由髋膝 IK 抵消身体前进的位移，换脚时渐进交接。缪尔赛思的鞋底单独跟踪，霍尔海雅按一个动画循环内的两轮步态处理。

## 构建 macOS 发布包

在安装了 Xcode Command Line Tools 的 Mac 上，使用 python.org 的通用版 Python 3.12 创建 `.venv`。以下命令在仓库根目录执行，产物位于 `dist/`。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install PySide6-Essentials==6.8.3 pyinstaller==6.22.3
./packaging/build-macos.sh
```

## 构建 Windows 发布包

在 Windows x64 上使用 64 位 Python 3.12 和 MinGW-w64 的 `gcc`。把编译器加入 PATH，在仓库根目录运行以下命令。脚本会解压 ZIP 到含中文的临时目录，检查七套资源并测试应用启动。

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install PySide6-Essentials==6.8.3 pyinstaller==6.22.3
.venv\Scripts\python packaging/build-windows.py
```

## 素材和运行时

角色素材、Spine Runtimes 和发行包中的第三方库各有相应许可。使用前请阅读[第三方声明](THIRD_PARTY.md)。

图集、纹理和骨骼文件来自 Ark-Models 的[干员基建模型](https://github.com/isHarryh/Ark-Models/tree/main/models)与[克丽斯腾战斗模型](https://github.com/isHarryh/Ark-Models/tree/main/models_enemies/1543_cstlrs)。角色素材版权归上海鹰角网络有限公司所有，上游注明仅限非商业使用。

项目使用 [Esoteric Software 的 spine-c 3.8](https://github.com/EsotericSoftware/spine-runtimes/tree/3.8/spine-c)。运行时的使用与分发条件见 [随附许可证](vendor/spine-c/LICENSE)。
