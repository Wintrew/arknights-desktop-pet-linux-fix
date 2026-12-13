# 桌面接触与锚点

接触函数把角色骨骼上的点映射到桌面，让手掌、脚踝或物品在移动时仍能对齐。它们使用 Qt 逻辑像素，桌面坐标的 `x` 向右、`y` 向下；副显示器的坐标可能是负数。`.policy` 脚本通常只需调用[完整动作](../index.md#动作索引)。

| 接口 | 用途 |
| --- | --- |
| [`world_anchor`](#world_anchor) | 读取当前姿势中一个锚点的桌面位置。 |
| [`Rig.grip_point`、`Amiya.pick_grip`](#grip-points) | 读取骨骼局部抓点，或把鼠标点击解析为抓取类型。 |
| [`reach_hand`](#reach_hand) | 用一侧手臂的 IK 对准桌面目标，并测量剩余误差。 |
| [`Attachment.solve`](#attachment-solve) | 按两个锚点之间的偏差平移跟随者。 |

## `world_anchor` { #world_anchor }

```text
world_anchor(pet, kind, side=0) -> QPointF
```

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `pet` | `Amiya` | 已有当前骨骼姿势和桌面位置的角色。 |
| `kind` | `str` | 锚点名，取下表中的值。 |
| `side` | `int` | 骨架侧索引，默认 `0`。两侧索引为 `0` 与 `1`，不会随角色朝向改变。读取手或肩时选 `ROSTER[pet.rig.name].hand_sides` 中的索引。 |

| `kind` | 锚点 | `side` |
| --- | --- | --- |
| `hand` | 手掌接触点。有可见手掌时取其图形顶点的中心，模型可回退到腕部或袖口。 | 使用 |
| `shoulder` | 上臂的肩部转轴。 | 使用 |
| `chest` | 胸部到头部骨骼之间的抓点。 | 忽略 |
| `leg` | 小腿靠近脚踝的抓点。 | 使用 |
| `hip` | 两侧大腿根部在当前姿势中的中点。 | 忽略 |

返回的是当前姿势中该锚点的桌面坐标。读取操作不会改变角色。未知 `kind` 会抛出 `ValueError`；手和肩的 `side` 必须是角色实际支持的索引。

## 骨骼抓点与鼠标命中 { #grip-points }

| 接口 | 参数 | 返回值 |
| --- | --- | --- |
| `Rig.grip_point(grip, side)` | `grip` 为 `HAND`、`CHEST` 或 `LEG`。`side` 指定手或腿的骨骼侧索引，胸口抓点与侧别无关。 | 骨骼局部的 `QPointF`，使用角色缩放后的 Qt 逻辑像素，包含当前可用的转身投影。 |
| `Rig.palm(side)`、`Rig.shoulder(side)` | `side` 使用 `ROSTER[rig.name].hand_sides` 中的值。 | 当前掌心或肩关节转轴在骨骼局部的位置。 |
| `Rig.hip()` | 无参数。 | 髋部在骨骼局部的锚点。 |
| `Rig.mouth()` | 无参数。 | 读取当前姿势下的嘴部接触点，用于吸口对齐。优先读取活动嘴部附件，整脸贴图的角色使用跟随头骨的定位点。先选择表情和头部姿势，再读取。 |
| `Amiya.pick_grip(local)` | `local` 是窗体局部的 `QPointF`，通常传入鼠标事件的 `position()`。 | `(grip, side)` 或 `None`。点击可见头部时可得到 `CHEST`，贴近实际手掌或鞋子的点击优先匹配该部位。 |

需要直接以桌面位置建立约束时，使用 [`world_anchor`](#world_anchor)。[骨骼源码](../../../deskpet/animation/rig.py) · [点击判定源码](../../../pet.py)

## `reach_hand` { #reach_hand }

```text
reach_hand(pet, side, target, weight=1.0, *, redraw=True) -> float
```

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `pet` | `Amiya` | 伸手的角色。 |
| `side` | `int` | 手臂的骨架侧索引，取 `hand_sides` 中的值。 |
| `target` | `QPointF` | 桌面目标点。函数先将它转换到角色坐标，再调用 [`Rig.aim_hand`](pose.md#aim_hand)。 |
| `weight` | `float` | 姿势混合权重，取 `0`–`1`，默认 `1.0`。`0` 保留原姿势，`1` 应用完整修正。 |
| `redraw` | `bool` | 默认 `True`。姿势改变时刷新骨骼图像。批量操作可传 `False`，由调用方在帧末统一绘制。 |

返回当前手掌到目标的曼哈顿距离 `abs(dx) + abs(dy)`，单位为逻辑像素。目标超出臂展时，IK 会尽量伸向目标，返回值仍以原目标计算。动作可根据这个误差决定是否继续靠近。骨骼更新后，仍需由帧循环刷新桌宠窗口。

## `Attachment.solve` { #attachment-solve }

```text
Attachment(driver, follower_anchor, translate)
attachment.solve(weight=1.0) -> QPointF
```

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `driver` | `Callable[[], QPointF]` | 每次求解时读取驱动锚点的桌面位置。 |
| `follower_anchor` | `Callable[[], QPointF]` | 每次求解时读取跟随锚点的桌面位置。 |
| `translate` | `Callable[[QPointF], None]` | 把桌面位移应用到跟随者。角色跟随时通常更新其 `root`。 |
| `weight` | `float` | 默认 `1.0`。`0`–`1` 分别对应从零位移到完整对齐位移。函数直接使用传入值。 |

**返回值**为传给 `translate` 的位移 `(driver() - follower_anchor()) * weight`。一个 `Attachment` 对象可以在多帧中复用，每次求解均重新读取锚点。这里只计算平移。跟随者的旋转、贴地、释放和绘制由调用方处理。

### 示例

肩扛可以用发起者的肩部驱动搭档的骨盆。以下代码假定动作执行器已经选好可用的 `hand_side`，并已采样这一帧的姿势。

```python
from deskpet.animation.contacts import Attachment, world_anchor


def translate_partner(offset):
    partner.root += offset


attachment = Attachment(
    driver=lambda: world_anchor(actor, "shoulder", hand_side),
    follower_anchor=lambda: world_anchor(partner, "hip"),
    translate=translate_partner,
)
attachment.solve(weight=1.0)
```

同一帧需要更新多个姿势时，可以先采样基础动作，再应用骨骼修正和当前锚点的约束。如果修正了骨骼，帧末需先调用 `rig.draw()`，再用 `pet.redraw()` 更新窗口。

[局部骨骼姿势](pose.md) · [接触函数源码](../../../deskpet/animation/contacts.py)
