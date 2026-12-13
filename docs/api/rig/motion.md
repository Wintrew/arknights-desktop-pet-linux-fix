# 步态与帧更新

`Rig` 负责采样步行和待机姿势；`Amiya` 或当前动作负责更新角色在桌面上的位置。要让脚步跟得上移动距离，采样时间和桌面位移需要同步。本页的接口供 Python 源码调用。

## 步行轨道 { #gait }

### `walk` { #walk }

```text
Rig.walk(enabled)
```

`enabled=True` 切到行走轨道，`False` 切到待机轨道。使用通用轮椅的乘员保持坐姿，开关只控制车轮是否随移动转动。返回 `None`。

### `set_wheelchair` { #set_wheelchair }

```python
from deskpet.animation.wheelchair import uses_wheelchair

if not uses_wheelchair(pet.rig):
    pet.set_wheelchair(True)
```

在桌面上调用 `Amiya.set_wheelchair(enabled)` 可让角色坐上或离开通用轮椅。切换成功时会按轮底或脚底重新贴地并返回 `True`。角色需要处于行走或悬停状态，传送和起跳期间无法切换。蕾缪安的轮椅随模型自带，两套服装都无法移除轮椅。判断任一角色是否坐轮椅应使用 `uses_wheelchair(rig)`。

单独渲染骨骼时，`Rig.set_wheelchair(True)` 会先切入坐姿，等过渡结束再确定轮椅的几何位置。`rig.wheelchair_layout.ground` 是轮底锚点，`handles` 是两根推把的位置，坐标均为局部逻辑像素。`Rig.set_wheelchair(False)` 恢复原有步态。该方法返回 `None`。[轮椅图层与锚点](../../../deskpet/animation/wheelchair.py) · [推轮椅](../actions/push_wheelchair.md)

### `walk_phase` { #walk_phase }

```text
Rig.walk_phase()
```

读取当前行走环的相位，正常范围为 `[0, 1)`。没有活跃的行走轨道时返回 `0`。

### `set_walk_phase` { #set_walk_phase }

```text
Rig.set_walk_phase(phase)
```

`phase` 以行走环占比传入，调用方提供 `[0, 1)` 内的值。只对当前行走轨道生效，返回 `None`。

`Rig.walk_speed` 是按角色大小调整后的步速，单位为 Qt 逻辑像素每秒。双人动作先更新 `root.x()`，再用“实际位移 ÷ 步速”推进步行动画，因此靠近目标时，短步也能对应实际移动距离。[双人动作的步行实现](../../../deskpet/animation/actions/_pair.py)

### `step_grounded` { #step_grounded }

```text
step_grounded(pet, x, dt, moving, floor, *, redraw=True)
```

| 参数 | 含义 |
| --- | --- |
| `pet` | 要移动的 `Amiya`。 |
| `x` | 新的全局水平坐标，单位为 Qt 逻辑像素。 |
| `dt` | 本帧经过的秒数。进入待机时用于采样姿态。 |
| `moving` | 为真时使用行走轨道，并用实际位移换算采样间隔。为假时切换到待机。 |
| `floor` | 当前地面在全局桌面坐标中的 `y`。 |
| `redraw` | 默认为 `True`，控制骨骼帧何时绘制。桌宠窗体由上层动作刷新。 |

更新 `pet.root` 与当前骨骼姿势，将纵坐标对齐到脚底支撑高度，返回 `None`。[双人步行源码](../../../deskpet/animation/actions/_pair.py)

## `step` { #step }

`step()` 每帧先采样 Spine 动画，再叠加抓取、落地、举手、坐姿或舞蹈等姿势。普通站立与行走通常只需调用 `rig.step(dt, 0, 0.0, 0.0)`。

```text
Rig.step(
    dt, side, weight, tilt, air=0.0, lag=0.0, impact=0.0, face=0,
    flip=None, hands=0.0, grip=HAND, dance=None, tracks=None,
    turn=None, quiet=0.0, footwork=(0.0, 0.0), soft=(0.0, 0.0),
    stage=(0.0, 0.0, 0.0, 0.0, 0.0), seat_swing=0.0,
    rear_pose=None, *, redraw=True,
)
```

### 通用姿势与抓取

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `dt` | 必填 | 时间步长，以秒计。由调用方按帧间隔计算，步行也可以按实际移动距离换算。`0.0` 可在当前轨道时间重新采样。 |
| `side` | 必填 | 抓取使用的骨骼侧别，`0` 或 `1`。抓手时使用当前角色实际存在的手侧。普通步行可传 `0`。 |
| `weight` | 必填 | 抓取姿态的混合权重，`0` 到 `1`。普通站立或走路传 `0.0`。 |
| `tilt` | 必填 | 骨骼局部倾角，单位为弧度。直立传 `0.0`，从桌面姿态计算时通常传 `pet.angle * pet.facing`。 |
| `air` | `0.0` | 腿部悬垂与折屈的权重。普通接地时为 `0`，抓起时可渐变到 `1`。 |
| `lag` | `0.0` | 腿部滞后摆动量，带符号、无量纲。由拖拽速度与身体旋转的阻尼响应得到。 |
| `impact` | `0.0` | 落地缓冲权重，影响腿部屈曲。普通姿势为 `0`。 |
| `face` | `0` | `0` 使用基础表情，`1`、`2`、`3` 对应微笑、紧张、闭眼。`4` 到 `6` 是阿米娅的互动表情，`DANCE_AUTO_FACE` 让舞蹈根据起跳和动作自动切换表情。 |
| `blink` | `None` | 这一次眨眼的归一化进度。动作可用 `blink_phase(elapsed)` 将秒数换算为相位，使用眼睑轨道叠加到当前表情。 |
| `flip` | `None` | 可选六元组 `(fold, thigh, shin, arm, forearm, reach)`。前五项分别给出躯干折叠、大腿、小腿、上臂和前臂的度数，`reach` 为手臂混合权重。用于后空翻或下落恢复。 |
| `hands` | `0.0` | 悬停时双手举起的混合权重，`0` 到 `1`。 |
| `grip` | `HAND` | 抓取类型。还可传 `CHEST` 或 `LEG`，影响姿态和腿部的解算方式。 |
| `seat_swing` | `0.0` | 窗沿坐姿摆脚的有符号幅度。两侧腿沿相反方向摆动，`0` 关闭摆脚。 |
| `redraw` | `True` | 是否将更新的骨骼立即画入角色帧。需要在本帧继续应用局部修正时传 `False`，再调用 `rig.draw()`。 |

### 舞蹈与转身

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `dance` | `None` | 可选六元组 `(beats, blend, steps, accent, cheer, wave_arms)`。依次为相对当前舞步起点的拍数、舞蹈总混合、脚步强度、重拍强度、应援跳权重和交替挥手权重。 |
| `tracks` | `None` | 三条参考舞步的混合权重，按点额抱心、斜指侧点、开掌敬礼排列。 |
| `turn` | `None` | 正背面转身的归一化相位，只有 `0 < turn < 1` 时启用投影。 |
| `quiet` | `0.0` | 轻轻摇头的权重，增加时降低常规舞蹈的手脚活动。 |
| `footwork` | `(0.0, 0.0)` | 并步横移、交替提膝的权重。桌面位移由舞步调用方另外积分。 |
| `soft` | `(0.0, 0.0)` | 侧点轻礼和花瓣托颊的权重。 |
| `stage` | `(0.0, 0.0, 0.0, 0.0, 0.0)` | 切分肩律、月牙侧弧、爵士方步、恰恰点换、回眸定格的权重，顺序与 `STAGE_MOVES` 一致。 |
| `rear_pose` | `None` | 可选三元组 `(move, loop_phase, turn_phase)`，用于背身踏拍或背身回望。`loop_phase` 以循环数计，`turn_phase` 控制朝背面投影的程度。 |

只有设置 `dance` 后，其余舞蹈参数才会参与采样。混合权重通常从 `0` 平滑变化到 `1`。返回值是舞步使角色向上抬起的高度，单位为 Qt 逻辑像素；普通姿势返回 `0.0`。[骨骼适配器](../../../deskpet/animation/rig.py) · [舞步采样调用](../../../pet.py)

`Rig.draw()` 把当前骨架和贴图画进角色帧；`Amiya.redraw()` 再把角色帧及界面叠层画到桌宠窗口，并更新窗口位置和鼠标命中范围。需要一帧内连续修正多个关节时，先传 `redraw=False`，最后统一绘制。

拖行和肩扛松手后会调用 [`GroundRise`](../classes.md#groundrise)。它先绘制新的骨骼姿势，再用本帧的可见轮廓求地面高度，避免起身时脚底忽高忽低。[起身实现](../../../deskpet/animation/recovery.py)

## 坐姿与绘制分辨率 { #pose-and-density }

| 接口 | 参数和返回值 |
| --- | --- |
| `Rig.sit(arrival_duration=0.0)` | `arrival_duration` 为入座过渡的秒数。`0.0` 切换到普通坐姿，正值用于从当前被抓姿态衔接窗沿入座。返回 `None`。 |
| `Rig.set_scale(factor)` | `factor` 是相对标准体型的倍率，例如 `0.8`。同步更新站立高度、坐姿范围和步速，返回 `None`。 |
| `Rig.set_render_density(device_ratio)` | `device_ratio` 来自当前窗体的 `devicePixelRatioF()`。需要重建帧缓冲时返回 `True`，调用方随后重绘。 |
| `Amiya.redraw(refresh_hover_area=False)` | `refresh_hover_area=True` 时，在 `hover` 模式根据最新角色轮廓刷新悬停区域。此参数用于切换角色或调整体型后的重排，返回 `None`。 |

## `support` { #support }

```text
Rig.support(angle=0.0)
```

以给定局部角度计算鞋底与地面支撑。`angle` 使用弧度，桌宠带朝向计算时通常传 `pet.angle * pet.facing`。返回一个四元组。

| 索引 | 含义 |
| --- | --- |
| `0`、`1` | 两个鞋底支撑点投影到水平轴的位置。 |
| `2` | 用于让脚底贴到 `floor` 的纵向根位置偏移。调用方用 `pet.root.setY(floor + offset)`。 |
| `3` | 左侧承重权重，`0`–`1`。 |

前三项使用 Qt 逻辑像素。步行时纵向偏移会按步态轨道的混合量向角色地面基线过渡。倒提落地等姿态还可用 `Amiya.ground_offset()` 根据角色轮廓补正。 [地面支撑实现](../../../native/amiya.c) · [桌宠的落地偏移](../../../pet.py)

## `basis` { #basis }

```text
pet.basis()
```

返回角色当前的 `QTransform`，包含朝向镜像和旋转。后空翻时绕当前翻转中心旋转。计算桌面位置时，用它映射骨架局部点，再加上 `pet.root`。 [锚点与接触](contacts.md)

## `walk_across_displays` { #walk_across_displays }

```text
pet.walk_across_displays(area, stride)
```

| 参数 | 说明 |
| --- | --- |
| `area` | 当前显示器的 Qt 工作区矩形。 |
| `stride` | 本帧沿 `pet.facing` 前进的非负距离，单位为逻辑像素。正常行走使用 `rig.walk_speed * dt`。 |

更新角色的水平根位置，返回 `None`。接近相邻显示器时会设置跨屏目标并进入 `cross`。遇到没有相邻显示器的边缘时，会通知宿主，并根据是否等待串门处理停步或掉头。需要在当前屏幕完成双人动作时，使用该动作计算好的站位和行程。 [桌宠移动实现](../../../pet.py)

[骨骼姿势](pose.md) · [底层动画索引](index.md)
