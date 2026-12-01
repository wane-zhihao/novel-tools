# 字数口径对照（2026-11-01）

> 起因：novel-workbench 的 PRD 接口面审查发现——同一章同一文件，
> `gate_runner` 的 `metrics.visible_chars` 与 `storyctl` 的 `length.actual` **差 15.8%**。

## 事实

《顶职》第 001 章实测：

| 字段 | 值 | 实际口径 | 所属工具 |
|---|---|---|---|
| `gate_runner` → `metrics.visible_chars` | 1992 | **纯汉字数**（只数 CJK） | `_core/tools/style_probe.py:85` |
| `storyctl` → `length.actual` | 2366 | **去空白可见字符**（`visible_chars_v1`） | `story-long-write/scripts/wordcount_core.py` |

两者**同名不同义**。PRD 附录把 `visible_chars_v1` 定义为去空白可见字符，
而 M3 又要求「可见字符 / 纯汉字」双口径并列——按现字段名渲染会把汉字数标成可见字符。

## 已做的处置（additive，不改旧键语义）

`style_probe.probe()` 与 `gate_runner` 的 metrics 现在同时给三个键：

```
visible_chars    = 1992   ← 纯汉字数（**历史口径**，阈值按它校准，不要改）
cjk_chars        = 1992   ← visible_chars 的显式别名（新代码用这个，避免歧义）
visible_chars_v1 = 2366   ← 去空白可见字符（与 storyctl 同口径，跨工具比较用这个）
```

**为什么没有直接改 `visible_chars` 的语义**：
`gates.json` 的 G6-a（单章字数下限 1500）与 `min_chars_for_density_metrics`（1000）
都是**按纯汉字数校准的**。改语义等于把两个阈值的单位换掉，
全部历史校准与密度指标的比较基准一起漂移。
所以旧键保持不变，用别名与新键把两套口径**显式并列**，由调用方按需选。

## 对调用方的约定

| 用途 | 用哪个键 |
|---|---|
| 与 storyctl / 平台字数线比较 | `visible_chars_v1` |
| 与密度类阈值（G6-a、min_chars）比较 | `cjk_chars`（或旧 `visible_chars`） |
| 只需要「这章多长」的粗略展示 | `visible_chars_v1`（人读的是字数） |

## 相关

- `metrics` 新增两个键属**接口面扩展**（只增不改），已按约定通知 novel-workbench。
- 跨工具比较前先确认对方用的是哪个键——这正是本次两工具差 15.8% 的成因。
