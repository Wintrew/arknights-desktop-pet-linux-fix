# 明日方舟桌宠

QQ群：978533157

**源码公开，仅限非商业使用。** 可以自用、学习、修改和免费分享。禁止出售、收费代装、广告变现，以及将本项目代码用于商业产品、服务或经营活动。[项目非商业许可证](LICENSE)

干员们和大肥鱼会沿桌面下沿行走。右键可以直接选择「坐下休息」「后空翻」或「随音乐起舞」。右键自己的桌宠或系统托盘图标，选择「设置」可打开同一个独立窗口。切换干员、人物大小和舞步等选项都在「常规」页。按住手掌、头部、胸口或任意一条小腿，可以用不同的姿势拎起角色。

# ***此仓库为linux特供，Win和Mac请不要找我。另外大部分教程以及干员以及装饰的教程也不会在下文出现，如果有教程问题请找[官方版本](https://github.com/tangjiewei0336/arknights-desktop-pet),另外如果出现本仓库的问题请在本仓库issue和pr，感谢阅读此说明。***

| 干员在桌面散步 | 串门后一起跳舞 | 帮忙送文件 |
| :---: | :---: | :---: |
| ![缪尔赛思、阿米娅和塞雷娅](docs/manual/images/cover.webp) | ![缪尔赛思和阿米娅面对面跳舞](docs/manual/images/duet.webp) | ![选择接收设备，阿米娅准备送件](docs/manual/images/delivery.webp) |

## 安装与首次启动

从 [最新发布页](https://github.com/Wintrew/arknights-desktop-pet-linux-fix/releases/) 下载与你的电脑架构对应的压缩包。运行 `uname -m` 即可查看架构。

| 架构 | 下载文件后缀 | 构建环境 |
| --- | --- | --- |
| Intel 或 AMD 64 位（`x86_64`） | `Linux-x86_64.tar.gz` | Ubuntu 22.04，glibc 2.35 |
| ARM 64 位（`aarch64`） | `Linux-aarch64.tar.gz` | Ubuntu 24.04，glibc 2.39 |

在下载目录执行以下命令，将示例版本号换成你下载的版本。解压后也可以在文件管理器里打开 `ArknightsDesktopPet` 目录，双击同名程序。程序自带 Python、Qt 和角色资源，移动时请保留整个目录。

```sh
tar -xzf "Arknights-Desktop-Pet-<版本或构建号>-Linux-$(uname -m).tar.gz"
./ArknightsDesktopPet/ArknightsDesktopPet
```

若要在 Linux 应用菜单中显示桌宠和阿米娅图标，移动到长期使用的位置后，运行 `./ArknightsDesktopPet/ArknightsDesktopPet --install-launcher`。之后移动安装目录时，从新位置再运行一次。

桌宠通过 X11 定位在桌面下沿。在 Wayland 会话中，只要桌面提供 XWayland，程序就会自动使用它。纯 Wayland 会话需要启用 XWayland，或在登录界面选择 X11 会话。[Qt 的窗口定位说明](https://doc.qt.io/qt-6/application-windows.html)

悬停时的「上一首」「播放 / 暂停」「下一首」通过桌面会话的 MPRIS 控制播放器。右键打开「随音乐起舞」后，桌宠通过 PulseAudio 或 `pipewire-pulse` 跟随系统播放的声音。精简安装的 Ubuntu 如提示缺少 `libpulse.so.0`，可执行 `sudo apt install libpulse0`。[MPRIS 播放器接口](https://specifications.freedesktop.org/mpris/latest/Player_Interface.html)



## 开发与构建

### 从源码运行

[pet.py](pet.py) 是桌宠的启动入口。[deskpet/animation](deskpet/animation) 负责角色、骨骼和音乐编舞，[deskpet/desktop](deskpet/desktop) 负责窗口、显示器和系统集成，[deskpet/network](deskpet/network) 负责局域网串门、设备互信和文件收发。

### 动画实现

按名称查找动作、判断条件和 Python 执行接口，可从 [API 参考](docs/api/index.md) 开始。

[在线文档](https://tangjiewei0336.github.io/arknights-desktop-pet/)汇总了用户手册和开发说明。角色何时离开行走、抓取后怎样落地、访客何时加入双人舞，以及文件投递如何触发传送门，见[桌宠状态机](docs/状态机.md)。舞蹈每帧控制哪些骨骼见[动作轨道与骨骼绑定](docs/动作轨道与骨骼绑定.md)。大肥鱼的骨骼复用、正面分件和背面帧图生成见[大肥鱼的素材与动画实现](docs/大肥鱼素材与动画实现.md)。[仓库文档目录](docs/README.md)

Qt 6 提供透明置顶窗口、鼠标事件与桌面坐标。画布按所在屏幕的设备像素比绘制，支持 Retina 和 Windows 分数缩放。每帧由 Spine 3.8 采样骨骼、插槽和蒙皮网格，原生模块按模型绘制顺序将图集纹理合成到 Qt 图像。

提起时会冻结行走轨道的最后一个姿势，并过渡到待机。肩、肘逐渐伸直，桌宠根据当前手掌坐标跟随鼠标，拖动加速度驱动身体摆动。默认服装和额外服装分别绑定骨骼、手掌和衣料插槽。举手之前先记录披风、包带等布片的位置，保留原本的褶皱，避免手腕把整片衣摆拉起。

每套模型分别校准步幅、支撑相和接地点。普通步行由髋膝 IK 抵消身体前进的位移，换脚时渐进交接。新约能天使保留原版蹦跳步。蕾缪安以轮椅接地，纯烬艾雅法拉骑羊时跟踪羊蹄，下地后改用两只鞋底。

### 构建发布包

主程序随附预装干员、全员头像预览、宿舍预览和通用座具等共享资源。发行时在仓库根目录准备两类独立资源包。

1. 运行 `python packaging/build-role-packs.py --output role-packs/v2`，为每个角色生成一个 ZIP，并校验同目录中的桌面乐队动作包。保留 `role-packs/v1/` 下的旧包，供 2.5 及更早版本下载。
2. 按[主题包构建说明](room-packs/README.md)生成 `room-packs/v1/` 下的主题 ZIP、清单和预览图。两类独立 ZIP 都要按原名发布到仓库 `main` 分支的对应目录，供客户端按需下载。
3. 运行 `python packaging/build-resource-bundles.py`，将 `build/bundles/` 下的干员和宿舍合集作为 Release 附件发布。版本号取自 `packaging/VERSION`。

新增角色或修改头像后，运行 `python packaging/build-portrait-previews.py` 更新安装包内的离线头像。



在目标架构的 Ubuntu 上，从仓库根目录运行以下命令。系统的 pipx 会调用 uv 安装与 CI 相同的 Python 3.12.10 并创建构建环境。若已安装 Python 3.12.10，可用 `python3.12 -m venv .venv` 替代 pipx 命令。只需从源码运行时，可以用虚拟环境的 Python 运行 `pet.py`。

```sh
sudo apt install pipx build-essential libpulse-dev libfontconfig1 fonts-noto-cjk libgl1 libegl1 libxkbcommon-x11-0 \
  libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-xinerama0 libxcb-image0 libxcb-render-util0 libxcb-shape0
pipx run --spec uv uv venv --python 3.12.10 --seed .venv
.venv/bin/python -m pip install -r requirements.txt PySide6-Essentials==6.8.3 pyinstaller==6.22.3
.venv/bin/python packaging/build-linux.py
```

生成的 `.tar.gz` 位于 `dist/`。用于发布的构建环境、X11 窗口与托盘检查、虚拟音频输出测试见 [Linux 构建流程](.github/workflows/linux.yml)。

## 许可与素材

项目非商业许可证适用于原创的桌宠程序、动画控制代码、构建脚本、测试和文档文字。个人和机构均须遵守非商业限制，换用自己的角色也一样。免费分发原版或修改版时，请附上版权声明与许可全文，并标明所作修改。[项目非商业许可证全文](LICENSE)

《明日方舟》的角色模型、纹理、预制动作，以及渲染出的背身帧、图标和截图，权利归鹰角网络及相应权利人。Ark-Models 对其收录的素材注明仅供非商业使用。集成或分发 Spine 3.8 运行时还须遵守其随附条款，发行包中的 Qt 等依赖各有许可。[素材与第三方组件说明](THIRD_PARTY.md) · [Spine 3.8 许可证](vendor/spine-c/LICENSE)
