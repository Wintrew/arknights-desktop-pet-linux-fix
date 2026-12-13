# 标关节与导出

## 运行

使用 Python 3.10 或以上版本。组装和离线预览只用标准库。以下命令在技能根目录执行，示例中的相对路径换成任务实际路径。每次为 `--out` 选一个尚不存在的目录。

```sh
python -B scripts/build.py lead.json --out output/solo-v1
python -B scripts/build.py lead.json partner.json --out output/duo-v1
python -B scripts/check_native.py --repo /path/to/arknights-desktop-pet --out output/duo-v1
```

每人传一个配置文件。双人按文件顺序安排领舞、应答，可用 `reply` 显式指定。打开输出根目录的 `preview.html` 播放、暂停、镜像和检查骨架。子目录中的 `<id>.profile.json` 可直接传回组装脚本，与同名纹理放在一起。`<id>.json` 是输出的 Spine 数据。

用户需要自行修改动作或长期维护时，把实际使用的 `build.py`、`fitting.py`、`motion.py`、`spine_binary.py` 和 `viewer.py` 一起放入成品的 `source` 目录。给出使用成品相对路径的重建命令，例如在成品目录运行 `python -B source/build.py sprout/sprout.profile.json --out ../sprout-v2`。改动作后同时重建预览与二进制。

项目原生检查需要项目 Python 环境、PySide6 及 `build` 下已编译的 amiya 动态库。它会验证行走落脚、动作切换和项目舞步，输出 `native-preview.png`，装有 Pillow 时还会导出 `walk.gif`。原生库缺失时可先验证离线页面，说明二进制尚未实测。离线页面读取骨架 JSON，不能代替二进制加载验证。

## 按实际 PNG 测量

复制 [示例配置](profile.json) 到任务目录。它展示一张 1968 × 1254 分件图的实测格式，未附带图片。新图逐项重测，避免套用示例的裁边量。必填 `id`、`texture`、`head`、`outfit`、`arms`、`legs`。

- `id` 为小写英文或数字开头的文件名，可含下划线和短横线。`label` 为预览名。`texture` 是相对配置文件的 RGBA PNG 路径，原图会原样复制。
- 图集像素从左上角向右、向下计。`rect=[左,上,右,下]` 取整，右和下边界不包含在内。锚点和关节点用**整张图的绝对像素**，Y 为整数且在框内。用透明区域找各件外框，再目测原画上关节中心，关节沿肢体自上而下排列。
- `head`、`outfit` 和单个发束均写成 `[rect,[锚点X,锚点Y],[sx,sy],[挂点X,挂点Y]]`。缩放等于目标模型尺寸除以部件像素尺寸。挂点使用父骨骼局部单位，向右、向上为正。头的颈点和衣服的领口都挂在 `F_Chest`，发根挂在 `F_Head`。可从头宽 180、颈点 [0,51]、领口 [0,57] 起调。
- `arms`、`legs`、`hair` 都按近侧 L、远侧 R 排列。默认朝右时近侧在画面左边。每条肢体为 `[rect,[[起点X,Y],[中点X,Y],[末点X,Y]],横向缩放]`。手臂标肩、肘、腕，腿标髋、膝、踝。腕以下保留完整手，踝以下保留鞋。纵向长度由骨架决定，脚底到踝为 21。
- `shoulder` 是单侧肩到胸部中线的水平距离，默认 32。`arm` 是两段臂长，默认 [47,51]。腿长固定为 63 和 64。优先调整肩宽、衣领位置和横向缩放，让抬臂时的肩头藏进衣服，下摆遮住腿根。
- `hair` 默认 [null,null]，可只填一侧。短卷设 `articulated_hair=false`，长发设为 true 并用 `spring` 调摆动幅度。`sleeve_inset` 从上臂左缘内收，`tip_inset` 从长发末端右缘内收，单位是源图像素，通常都用 [0,0]。
- `extras` 为可选刚性挂件数组。每件设置独立 `name`、`parent`、`region` 和可选 `after`。父骨骼选 `F_Waist`、`F_Chest` 或 `F_Head`，区域格式同头部。省略 `after` 画在最后方，填 `F_Chest` 或 `F_Head` 则紧跟该图层绘制。例如头顶发饰可用以下条目。

```json
{"name":"pin","parent":"F_Head","after":"F_Head","region":[[8,8,88,68],[48,60],[0.3,0.3],[36,150]]}
```

## 调动作时保留的接口

- [build.py](../scripts/build.py) 生成 `root → F_Waist → F_Chest → F_Head`，双臂各 Arm、Forearm、Hand、Finger，双腿各 Leg、Calf、Foot，包括根骨和末端标记共 18 根。每束头发增加 Hair、Tip，分段发束再加 Flow，每个额外挂件增加一根。手脚槽名与项目抓握、落脚接口对应。
- [motion.py](../scripts/motion.py) 的 `Move` 每秒一个周期，步幅 152。脚底贴地段抵消根节点位移，项目缩放 0.5 时前进 76 像素/秒。镜像只翻整个角色。`Move.drawOrder` 从零时刻把远侧三段手臂移到双腿之后，配合远侧屈肘收拳。`Relax` 和 `Dance` 用默认层序。
- `Relax` 为 3.2 秒循环。`Dance` 默认 185 BPM、八拍。前四拍同步，后四拍轮流领舞。每拍前约 72% 保持手势，末段加速，落拍轻微回弹。按需要改 `BPM`、`POSES` 和 `pose_at` 中的编排。打包器只支持本技能使用的 Spine 3.8 单皮肤、区域、加权网格、旋转、位移及绘制顺序。
