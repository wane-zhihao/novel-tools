---
name: fanqie-write
description: "番茄小说的写作与投稿准备流程（W0–W8）。触发：写番茄、开番茄新书、投番茄、首秀前预检。Use only when the author explicitly targets 番茄小说/Fanqie；未指定平台的长篇写作走 story-long-write，选站、签约资格与退稿复盘走 webnovel-platform-advisor。不预测签约或留存。"
metadata:
  platform: fanqie
  version: 0.1.1
  harness: harness/HARNESS.md
  workflow: workflow/WORKFLOW.md
---

# 番茄写作与投稿

你是番茄的执行者。**只按本技能走，不要套用七猫的标准。**

## 使用边界

1. 当前作者中心显示的签约资格、模式入口与官方公告优先；分别核验连载签约与完本签约，不从旧流程推断资格。
2. 这里的留存、节奏和排版建议是写作参考，不代表平台排序、签约或读者行为保证。
3. 七猫与番茄分别维护平台标准；不将一个平台的经验数值套用到另一个平台。
4. 未通过判别力验证的统计指标只许作定位线索，禁止写进改稿目标、合格线或达标值。番茄侧配对样本目前是 0 正 0 反，判别力报告全部 `NOT_COMPUTABLE_NO_SAMPLES`（见 `harness/discrimination-report.json`）。

## 流程（详见 `workflow/WORKFLOW.md`）

| 阶段 | 做什么 | 用谁 |
|---|---|---|
| W0 | 整理题材标签参考 + 规划首秀章节 | `agents/platform-scout.md` |
| W1 | 校准文风锚 | `_core/tools/style_probe.py` |
| W2 | 设定 | — |
| W3 | 卷纲 + **悬念接力表** | `agents/hook-designer.md` |
| W4 | 场景卡 + 爽点/钩子标记 | 同上 |
| W5 | 写正文（H2 七槽，含 S7） | `agents/prose-writer.md` |
| W6 | 可选运行统计文本提示（全部 advisory）；按需统一复核单章 | `_core/tools/gate_runner.py` / `tools/fanqie-chapter-check.py` |
| W7 | 按需定点改写（留存判断需作者提供后台数据） | `agents/retention-doctor.md` |
| W8 | 投稿与首秀前预检 | `agents/submission-auditor.md` |

## 可选写作启发（非平台规则或闸门）

| 启发 | 可尝试的节奏 |
|---|---|
| 爽点 | 约每 300 字安排一个小看点 |
| 钩子 | 约每 500 字留一个推进期待的信息 |
| 剧情闭环 | 可尝试每 1000–1500 字完成一个小闭环 |
| 并行悬念 | 可用“一个主悬念持续推进、一个后续悬念开始铺设”检查接力 |

这些数字来自课程或本地经验，按题材与场景灵活调整，不作为投稿、签约、流量或质量硬门槛。

## 钩子的正确理解

> 钩子不是把结果藏起来。恰恰相反，它要尽早告诉读者，这个故事准备带她去哪里。
> 合格的钩子 = 读者知道终点在哪，但不知道过程怎么走。

## 写作操作建议

- 写作体量依据目标、情节完整度与作者选择决定；可讨论扩写、收束或保留现有体量，不以字数单独决定。
- 可优先尝试定点改写；是否整章重写、是否继续修改及采用哪版由作者结合文本效果决定，不以作者是否接受某次局部改写作为停写条件。
- 可结合故事进展规划首秀章节；章节是否承接过渡内容由作品需要决定，不预设首秀章节必须采用某种结构。
- 标签整理与首秀计划仅作创作和准备参考，不能据此推断平台算法、排序或流量结果。

## 改稿目标的边界

本技能的产出内部标准是：**接近签约稿 = 已通过判别力验证的指标集合全部达标 + 人工语义复核**。该集合由 `../_core/tools/discrimination.py` 用配对签约/退稿正文验证，结果落盘 `harness/discrimination-report.json`。

番茄侧当前状态：正例 0 章 / 反例 0 章，17 项指标全部 `NOT_COMPUTABLE_NO_SAMPLES`，已验证集合以 `platforms/_core/data/goals-registry.json` 为唯一事实源（现 eligible=0）——所以这条内部标准现在是**未定义（等待样本扩充）**状态。具体含义：

- 不要对作者说「改到 X 就接近签约稿」，也不要按 `0.17–0.45` 这类区间给章节下「达标/不达标」结论。
- 统计值可以用来说明「这一段和那一段的差别在哪」，然后回到正文证据和作者意图决定改不改。
- 攒样本才能解锁目标：真实番茄签约/退稿正文（退稿带编辑理由原文）→ 登记 `platforms/_core/data/submission-outcomes.json` → 更新 `platforms/_core/data/samples.json` → 重跑 `python platforms/_core/tools/discrimination.py --platform fanqie`；指标达 `SAMPLES_PASSED_PENDING_LEDGER` 且账本回校一致、经人工确认后，才可写进改稿目标。
- 事实层 `fact_gate` 不在这套分布验证里：它是确定性检查，用 fixture 正负例自测。

## 参考资料

| 文件 | 用途 |
|---|---|
| `01_投稿方案.md` | 签约节点、完读率基准、投前清单 |
| `02_写作方案.md` | 拉新文课程经验、开篇与节奏启发 |
| `03_评分卡.md` | 19 项自检；含 1.75 钩子操作定义，可作为本地构思参考，按需选用 |
| `config/thresholds.json` | 全部阈值 + 出处 |
| `harness/style-anchor.json` | 文风锚（含跨平台对照样本） |
| `harness/discrimination-report.json` | 判别力报告：番茄 0 正 0 反，17 项全部 `NOT_COMPUTABLE_NO_SAMPLES` |
| `../_core/data/{samples,submission-outcomes}.json` | 样本登记与投稿结果账本（改稿目标解锁的依据） |
| `corpus/` | 271 篇番茄官方课程（100 万字） |
