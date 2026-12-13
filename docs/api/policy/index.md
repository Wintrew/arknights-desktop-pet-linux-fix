# 动作脚本（.policy）

将脚本保存为 UTF-8 编码的 `.policy` 文件，再右键桌宠选择「执行动作策略…」。你只需写动作和判断条件。桌宠负责角色接近、骨骼接触、动作收势和鼠标中断。

```python
attempt(high_five(), otherwise=nod(duration_s=0.6, intensity=0.55))
```

附近有能击掌的搭档时执行击掌。没有合适搭档时改为点头。需要让拖行停在抓持状态，可使用 `drag(hold=True)`，再右键角色结束。

| 查阅 | 内容 |
| --- | --- |
| [文件格式](../format.md) | 文件限制、角色绑定、校验和执行结果。 |
| [控制流程](../flow.md) | 顺序执行、`attempt`、分支、有限循环和等待。 |
| [判断条件](../conditions.md) | 动作能否启动、掉落物状态，以及条件组合。 |
| [完整动作索引](../index.md#动作索引) | 各动作的参数、启动要求和完成条件。 |

[双人互动示例](../../examples/interaction.policy) · [点头循环示例](../../examples/nod-loop.policy)
