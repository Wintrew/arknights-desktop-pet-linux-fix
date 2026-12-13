# `push_wheelchair` 推轮椅

步行的角色走到搭档身后，握住推把，推着轮椅前行一段。新约能天使会推着跑，其他在册干员推着走。动作结束时，推行者停稳松手，乘员继续坐在轮椅上。

## 语法 { #syntax }

```python
push_wheelchair(actor="self", target="partner")
```

两个参数均可省略。角色名见[角色绑定](../format.md#roles)。

| 参数 | 默认值 | 要求 |
| --- | --- | --- |
| `actor` | `"self"` | 发起推行的角色，未坐轮椅，至少有一只手能握住推把。 |
| `target` | `"partner"` | 轮椅上的另一位角色，可以是蕾缪安，也可以是已通过右键菜单「坐上轮椅」的搭档。 |

## 启动要求 { #requirements }

双方需要同屏可见，处于行走或悬停状态，位于同一深度，距离小于较高角色身高的 `2.6` 倍。屏幕内要能留出会合和推行的空间。携带文件、传送、跳跃或坐在窗沿时无法开始。

调用动作不会为角色添加或移除轮椅。两人都坐轮椅时无法互推。任一方坐轮椅时，拖行、肩扛、牵手跑和共乘扫帚都不可用。

## 示例 { #example }

下面的脚本会让步行的一方推车。自己坐轮椅时，把 `actor` 指向搭档即可。两个方向都不可用时，发起脚本的角色点头。

```python
if can_start(push_wheelchair()):
    push_wheelchair()
elif can_start(push_wheelchair(actor="partner", target="self")):
    push_wheelchair(actor="partner", target="self")
else:
    nod()
```

## 完成与中断 { #completion }

推行结束后自动松手，脚本继续执行下一句。鼠标抓取、工作区变化、角色大小变化或角色离场都会中断动作。

[判断能否开始](../conditions.md#can_start) · [轮椅切换与锚点](../rig/motion.md#set_wheelchair) · [动作实现](../../../deskpet/animation/actions/push_wheelchair.py)
