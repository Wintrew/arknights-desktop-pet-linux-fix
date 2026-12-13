---
title: Python 类与继承
description: 桌宠策略、角色、动作与骨骼的类职责、构造参数和继承关系。
---

# Python 类与继承

桌宠的动作从脚本走向画面，依次经过四层。`PolicyRunner` 决定下一步做什么，`RoamingDesktop` 检查当前桌面能否执行，动作类逐帧更新姿势，`Amiya` 和 `Rig` 则负责角色窗口与骨骼画面。本页说明这些类如何分工，以及扩展动作时可复用哪一层。[策略执行参数](python.md) · [底层动画参数](rig/index.md)

## 角色与桌面宿主 { #desktop }

### `Amiya` { #amiya }

```python
Amiya(role=None, size=None, owner="")
```

一个 `Amiya` 实例就是一个桌宠窗口，可以显示 `ROSTER` 中的任意角色。它记录当前屏幕 `display`、骨骼在桌面的原点 `root`、动作模式 `mode`，以及绘制角色的 `Rig`。鼠标抓取、坐下、起跳和跨屏都由它的帧循环更新。

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `role` | `None` | `ROSTER` 中的角色名称。省略时本机角色读保存的名称，缺失或无效时使用阿米娅。访客省略时也使用阿米娅。 |
| `size` | `None` | `100`、`80` 或 `60`，对应大、中、小。省略时读取保存的尺寸。 |
| `owner` | `""` | 访客头顶显示的名称，空串用于本机角色。 |

组合姿势时先更新 `Rig`，再调整 `root`，最后调用 `Amiya.redraw()` 刷新窗体和鼠标命中区域。[帧更新顺序](rig/motion.md#step) · [状态机](../状态机.md) · [源码](../../pet.py)

### `RoamingDesktop` { #roamingdesktop }

```python
RoamingDesktop(home, *, identity_directory=None)
```

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `home` | 必填 | 本机的 `Amiya` 对象。构造器将管理器设为 `home.desktop`，并接入窗体信号。 |
| `identity_directory` | `None` | 本机文件传输身份的保存目录。默认使用系统通用应用数据目录下的 `ArknightsDesktopPet`，测试可传独立目录。 |

桌面管理器协调本机角色和访客。它保存当前的 `policy_runner`、`gesture_action`、`pair_contact`、`duet`，也管理文件投递。`run_policy()` 绑定脚本中的 `self`、`home`、`partner`，检查动作能否开始，并让 Qt 定时器推进脚本。角色自己的帧循环更新手势和双人姿势。鼠标抓取或访客离场时，管理器会中断相关动作。[`run_policy`](python.md#run_policy) · [源码](../../deskpet/network/roaming_ui.py)

## 策略和动作实例 { #actions }

[`PolicyRunner`](python.md#policyrunner) 记录脚本执行到哪里、还要等多久、哪些角色参与其中。它调用桌面管理器提供的 `start` 和 `check`。每个已启动的动作都有一个 [`ActionReceipt`](python.md#actionreceipt)，脚本通过回执得知动作是否完成。拾取动作使用 `PickupReceipt`，只有物品真正被拿起时才报告完成。

```mermaid
classDiagram
    direction TB
    PolicyAction <|-- GestureAction
    PolicyAction <|-- PairAction
    PolicyAction <|-- Pickup
    GestureAction <|-- Nod
    GestureAction <|-- Wave
    GestureAction <|-- Bow
    GestureAction <|-- UseItem
    PairAction <|-- FaceToFaceAction
    FaceToFaceAction <|-- HighFive
    FaceToFaceAction <|-- Hug
    PairAction <|-- PushWheelchair
    PairAction <|-- TransportAction
    TransportAction <|-- Drag
    TransportAction <|-- Carry
    TransportAction ..> GroundRise : 松手后创建
    ActionReceipt <|-- PickupReceipt
```

### `PolicyAction` { #policyaction }

`PolicyAction` 是动作的抽象基类。子类通过 [`prepare(cls, desktop, node, actor, target)`](python.md#prepare) 实现启动检查。返回 `None` 表示当前不可用，返回可调用对象表示可以开始。`can_start(...)` 只检查这个结果，真正执行时才调用准备好的对象，取得 `ActionReceipt`。具体动作的 `action` 名称用于 `ACTION_HANDLERS` 分派。[抽象类源码](../../deskpet/animation/actions/_base.py) · [动作注册](../../deskpet/animation/actions/__init__.py)

### `GestureAction` { #gestureaction }

```python
GestureAction(actor, *, duration: float, intensity: float, target=None)
```

| 参数 | 含义 |
| --- | --- |
| `actor` | 做手势的 `Amiya`。实例保存角色原来的模式、朝向与步态相位，供收势恢复。 |
| `duration` | 整个手势持续的秒数，对应脚本参数 `duration_s`。 |
| `intensity` | 手势幅度权重，使用 `0` 到 `1`。时长由 `duration` 决定。 |
| `target` | 可选的同屏角色。启动时朝向它，动作过程中检查其可见性。 |

基类逐帧采样待机姿势，再调用子类的 `pose()` 修正指定骨骼。`Nod` 旋转头部，`Wave` 选择一只空闲手。`advance(dt)` 的 `dt` 以秒计，返回 `True` 时动作还在进行。`release(*, interrupted=False, preserve_pose=False)` 负责恢复角色状态，鼠标接管时可保留当前姿势。[基类源码](../../deskpet/animation/actions/_gesture.py) · [点头](actions/nod.md) · [单手招呼](actions/wave.md)

### `PairAction` { #pairaction }

```python
PairAction(actor, passenger)
```

`actor` 是发起者，`passenger` 是配对的另一位 `Amiya`。基类记录双方与起始屏幕、工作区、体型和地面高度。`still_available()` 在动作进行中检查这些条件。具体动作的 `advance(dt)` 从发起者的帧循环更新两位角色，返回 `False` 表示动作结束。

`release(interruptor=None, *, interrupted=False)` 释放仍由动作控制的角色。传入 `interruptor` 时，为将接手该角色的鼠标交互保留当前姿态。击掌与拥抱通过 `FaceToFaceAction` 共用走近、朝向与站位计算。击掌瞄准共同掌心，拥抱瞄准对方上身和腰侧。[基类源码](../../deskpet/animation/actions/_pair.py) · [击掌](actions/high_five.md) · [拥抱](../../deskpet/animation/actions/hug.py)

### `PushWheelchair` { #pushwheelchair }

`PushWheelchair(actor, passenger)` 要求 `actor` 可以步行，`passenger` 已坐轮椅。`can_start` 检查双方状态、能否用手握把以及当前工作区能否容纳两人。动作先让两人会合，再让推行者握住推把。移动时轮底保持贴地，手的位置受肩膀与臂长约束。推行者减速停稳后松手，乘员继续坐在轮椅上。[脚本调用](actions/push_wheelchair.md) · [源码](../../deskpet/animation/actions/push_wheelchair.py)

### `TransportAction` { #transportaction }

`TransportAction` 在 `PairAction` 的基础上，统一处理靠近、建立接触、移动、松手和起身。`Drag` 约束手掌与脚踝，`Carry` 约束肩部与髋部。`Drag` 还可以通过 `hold=True` 在移动结束后保持抓持；用户右键结束时，`request_release()` 从当下姿态进入松手阶段。

`phase` 可读出当前阶段，依次可能是 `approach`、`lift`、`travel`、`hold`、`release` 或 `rise`。`hold` 阶段会一直保持接触，直到调用 `request_release()`。松手和起身阶段都完成后，桌面管理器才会释放双方并完成动作回执。

| 方法 | 子类承担的工作 |
| --- | --- |
| `prepare_passenger()` | 建立接触前，为被带动的角色选择姿态或抓点。 |
| `pose_passenger(dt, weight)` | 按本帧时长 `dt` 更新对方的骨骼，用 `weight` 控制接触姿势的强度。 |
| `apply_contact(dt, weight, base)` | 根据接触强度和参考位置 `base` 放置对方，并解算手掌、脚踝或肩部接触。`base` 是 `QPointF`，松手时会从当前位置过渡到落地点。 |
| `after_draw(weight)` | 双方绘制完成后更新依赖画面位置的组件，例如肩扛的手臂覆盖层。 |
| `rise_keys` | 子类提供的起身关键姿势。`Drag` 和 `Carry` 分别提供 `DRAG_RISE`、`CARRY_RISE`。 |

`pose_passenger` 与 `apply_contact` 是子类必须实现的方法。`weight` 在建立接触时从 `0` 增至 `1`，松手时再降至 `0`。随后，基类创建 `GroundRise`，等搭档站稳才结束动作。[搬运基类](../../deskpet/animation/actions/_pair.py) · [拖行](actions/drag.md) · [肩扛](actions/carry.md)

### `GroundRise` { #groundrise }

```python
GroundRise.from_pet(pet, floor, keys)
rise.advance(dt)
```

`GroundRise` 是拖行和肩扛共用的起身器。`pet` 是需要起身的角色，`floor` 是桌面地面在全局坐标中的纵坐标，`keys` 是按时间排列的六项骨骼姿势。构造时会记下角色当前的倾角和水平位置。每帧调用 `advance(dt)`，它会先更新骨骼画面，再用新轮廓计算贴地高度，避免用上一帧的形状定位。返回 `True` 表示仍在起身，返回 `False` 表示已经站稳。`DRAG_RISE` 与 `CARRY_RISE` 提供两套关键姿势，同一执行器也可供后续搬运动作使用。[源码](../../deskpet/animation/recovery.py)

### `Pickup` 与 `PickupReceipt` { #pickup }

文件投递管理器持有当前掉落物，并从角色的走路分支调用 `Pickup.advance(courier, pet, dt, area)`。`courier` 是该管理器，`pet` 是要拾取物件的角色，`dt` 是帧间隔秒数，`area` 是当前屏幕工作区。返回 `True` 表示本帧由拾取逻辑接管。

策略调用可取得 `PickupReceipt(courier, actor, packet)`，其中 `packet` 是要跟踪的同一个 `FallenPacket`。物件被真正拾起后，回执变为 `completed`。掉落物因取消或拖走而消失时，回执变为 `interrupted`。[拾取](actions/pickup.md) · [源码](../../deskpet/animation/actions/pickup.py)

## 骨骼与接触 { #animation }

### `Rig` { #rig }

```python
Rig(name="阿米娅", factor=1.0)
```

| 参数 | 默认值 | 含义 |
| --- | --- | --- |
| `name` | `"阿米娅"` | `ROSTER` 中的名称，用于加载骨骼、贴图、动作轨道及关节绑定。 |
| `factor` | `1.0` | 相对该角色标准体型的倍率。桌宠的中、小档分别传 `0.8`、`0.6`。 |

`Rig` 持有 Spine 模型句柄与绘制缓冲 `frame`。`step()` 采样基础动画和叠加参数，局部修正方法更新关节，`draw()` 把得到的姿势写入图像。`set_scale(factor)` 改变逻辑尺寸和步速，`set_render_density(device_ratio)` 根据显示器像素比更新缓冲。独立创建的实例用完后调用 `close()` 释放模型句柄。[构造与骨骼源码](../../deskpet/animation/rig.py) · [`step` 完整参数](rig/motion.md#step) · [局部姿势函数](rig/pose.md)

### `Attachment` { #attachment }

`Attachment(driver, follower_anchor, translate)` 是可在多帧复用的平移约束。前两个回调每帧返回桌面锚点，第三个回调把 `[驱动位置 − 跟随位置] × weight` 应用到跟随者。肩扛用它移动搭档，拾取用它移动物件。各动作自行安排旋转、支撑和释放。[构造参数与示例](rig/contacts.md#attachment-solve) · [源码](../../deskpet/animation/contacts.py)

### `Character`、`Gait`、`Sole` 与 `DanceStyle` { #character }

| 类型 | 描述的数据 |
| --- | --- |
| `Character` | 一个干员的图集、骨骼资源、动作轨道名及关节和槽位绑定。`motion_asset` 可指定复用的骨架资源，`hand_sides` 提供实际可用的手侧。 |
| `Gait` | 走路循环数量、承重相位、步幅、地面标定与两只鞋底的数据。 |
| `Sole` | 单只脚在承重时的横向位置、鞋底的局部点和着地角度。 |
| `DanceStyle` | 站距、摆动、下沉、跳跃、手臂和表情等因角色而异的表演参数。 |

`ROSTER` 把名称映射到 `Character`。更换干员时，`Rig` 重新按这些绑定加载资源，同一套动作类可使用新的手、肩、髋和脚踝。[动作轨道与骨骼绑定](../动作轨道与骨骼绑定.md) · [配置源码](../../deskpet/animation/roster.py)
