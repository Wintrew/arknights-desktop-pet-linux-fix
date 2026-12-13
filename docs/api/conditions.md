# 判断条件

在 [`if` 或 `elif`](flow.md#if) 后写条件。条件只检查当前桌面状态，不会启动动作。

## `can_start` { #can_start }

检查一个动作现在能否开始，包括角色、站位和参数限制。这个检查不会预先占用角色。执行动作时仍会再检查一次。只需在失败时换一个动作，可直接用 [`attempt`](flow.md#attempt)。

| 参数 | 类型 | 要求 |
| --- | --- | --- |
| `action` | 动作调用 | 必填，作为位置参数。接受[动作索引](index.md#动作索引)中的任一动作。 |

```python
if can_start(high_five()):
    high_five()
```

## `has_fallen_item` { #has_fallen_item }

指定角色可见，且它的文件包或板夹掉在桌面上时为真。这个条件只判断物品是否掉落。实际拾取时，角色还必须处于行走状态。

| 参数 | 类型 | 默认值 | 要求 |
| --- | --- | --- | --- |
| `actor` | 角色名 | `"self"` | 可选，接受[角色绑定](format.md#roles)中的值。 |

```python
if has_fallen_item(actor="home"):
    attempt(pickup(actor="home"))
```

## `and` { #all }

从左到右检查。遇到第一个假条件就停止；所有条件都为真，结果才为真。

```python
if not has_fallen_item() and can_start(high_five()):
    attempt(wave())
```

## `or` { #any }

从左到右检查。遇到第一个真条件就停止；全部为假时结果才为假。

```python
if can_start(carry()) or can_start(drag()):
    nod()
```

## `not` { #not }

把后面的条件结果取反。复杂条件可以用括号写清组合顺序。

```python
if not (has_fallen_item() or can_start(high_five())):
    nod()
```

[控制流程](flow.md) · [可载入的互动示例](../examples/interaction.policy)
