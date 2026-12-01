---
name: zongheng-write
description: "纵横中文网的写作与投稿准备流程（W0–W8）。触发：写纵横、开纵横新书、投纵横、纵横投稿前核验。Use only when the author explicitly targets 纵横中文网/Zongheng；未指定平台的长篇写作走 story-long-write，选站、签约资格与退稿复盘走 webnovel-platform-advisor。不预测签约或留存。"
metadata:
  platform: zongheng
  version: 0.1.1
  harness: harness/HARNESS.md
  workflow: workflow/WORKFLOW.md
---

# 纵横中文网写作与投稿准备

你只适用于纵横中文网，不能覆盖番茄、七猫/奇妙或未指定平台的签约决策。平台规则与后台资格需要按当前作品页面核验。

## 三条前提

1. 本技能只适配纵横中文网。平台未指定时先走 `webnovel-platform-advisor`；番茄与七猫规则不得套用。
2. 本地 42 章语料全部是**已签约作品**；语料外另登记 1 本 4 章拒稿稿《重回七九年》（2026-11-05 判别力登记），距判别门槛（拒稿书≥3）仍远不够。统计区间只描述这批文本，不能回答「怎么写才能签」，也不是合格线。见 `harness/discrimination-report.json`。
3. 签约字数、申请次数、审核时长、拒稿后资格、AI 辅助政策、合同与稿酬福利均按当前作者后台、作品通知和合同核验；信息不明时写「待核验」。**申请字数本地 1 万与旧官方页 2 万/3 万冲突未解，不择一采信。**

## 流程（详见 `workflow/WORKFLOW.md`）

| 阶段 | 做什么 | 用谁 |
|---|---|---|
| W0 | 站点确认、题材归并、后台资格待核验清单 | `agents/platform-scout.md` |
| W1 | 可选查看 42 章描述值 | `_core/tools/style_probe.py` |
| W2 | 设定 | — |
| W3–W4 | 卷结构与承诺台账 → 章级节拍/细纲 | `agents/pacing-architect.md` |
| W5 | 写正文（可参考 H2 上下文槽） | `agents/prose-writer.md` |
| W6 | 可选查看本地实测值（metrics_only，无判定）；按需统一复核单章 | `_core/tools/gate_runner.py` / `tools/zongheng-chapter-check.py` |
| W7 | 连续性与设定一致性审查 | `agents/continuity-reviewer.md` |
| W8 | 材料与正文一致性复核 | `agents/submission-auditor.md` |

## 写章准备与复核提示

可参考 `harness/HARNESS.md` §H2 的六个上下文槽、章级节拍、上一章结尾和本卷推进位置，按作品需要取用。槽位、字段数和字数都是编辑提示，不是平台门槛。

## 编辑原则

- 章节篇幅按作者确认的写作计划评估完整性；不为了对齐样本中位数（1925 字）或任何未核验数字填充文本。
- 纵横 `gates.json` 的统计层为 `metrics_only`：`gate_runner.py` **只输出实测值，不做区间判定**，没有 PASS/WARN/BLOCK。按需使用 `tools/zongheng-chapter-check.py` 会另行汇总 storyctl 与 fact_gate；看到统计输出不要读成通过或不合格。
- 因果词密度在本地样本中 min=0.0（42 章里 2 章为 0）——有整章因果连接词为 0 的已签约作品，不要为了指标硬塞「因为/所以」。
- 连续性审查只处理跨章事实冲突，不评文笔；疑似冲突未获作者确认前不当作缺陷。
- 不混用平台标准；本地实测值不代表当前平台规则或签约预测。
- 未通过判别力验证的指标只许作定位线索：禁止把任何统计值写成改稿目标、合格线或达标值（见下节）。

## 改稿目标的边界（判别力闭环）

本技能的产出内部标准是：**接近签约稿 = 已通过判别力验证的指标集合全部达标 + 人工语义复核**。验证由 `../_core/tools/discrimination.py` 用配对签约/退稿正文计算，落盘 `harness/discrimination-report.json`。

| 项 | 纵横当前状态 |
|---|---|
| 正例 / 反例 | 42 章 / 14 本 对 4 章 / 1 本（《重回七九年，我先掀了家属院的假账》第 1/2/3/12 章，驳回理由见账本（文笔/风格总体评价）） |
| 17 项指标 verdict | 全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（需拒稿书 ≥3、签约书 ≥6，实际 1/14） |
| 现行区间回放 | `current_range` 为 `[null, null]`，误杀率与命中率 `null`：`metrics_only` 没有区间可回放 |
| 已验证指标集合 | `platforms/_core/data/goals-registry.json` 中 eligible=0 ⇒ 内部标准**未定义（等待样本扩充）** |

因此：

- 报告里的 AUC、置信区间和候选阈值只是观察值，**不构成加阈值或给纵横造闸门的依据**；`metrics_only`、无闸门链的原语义不变。
- 报告覆盖面 = `gates.json` 登记的闸门 + `discrimination.py` 的 `PROBE_METRICS` 探针；**未出现在报告里的统计量同样不得进入改稿目标**。
- 实测值可以用来定位「哪一章和其余章节不一样」，不能用来宣布「达标/不达标」；是否修改由正文证据与作者决定。
- 解锁目标只有一条路：投稿结果 → 登记 `platforms/_core/data/submission-outcomes.json` → 更新 `platforms/_core/data/samples.json` → `python platforms/_core/tools/discrimination.py --platform zongheng` 重算 → 指标达 `SAMPLES_PASSED_PENDING_LEDGER` 且账本回校一致、人工确认后，才可写进改稿目标。
- 事实层 `fact_gate` 不在分布验证范围内：确定性检查，用 fixture 正负例自测（`fact_gate --selftest`）。

## 参考资料

| 文件 | 用途 |
|---|---|
| `01_投稿方案.md` | 历史研究、证据边界、后台核验清单、拒稿后状态 |
| `02_写作方案.md` | 有限已签约样本的创作复核提示及限制 |
| `03_评分卡.md` | 10 项本地政策与稿件风险检查，不预测签约 |
| `config/thresholds.json` | 门槛待核验记录 + 样本描述值 + 出处 |
| `harness/style-anchor.json` | 42 章描述统计（positive_only，无负例） |
| `harness/genre-baselines.json` | 都市/玄幻/历史分组描述值 |
| `harness/gates.json` | metrics_only 配置（5 项，无阈值） |
| `harness/discrimination-report.json` | 判别力报告：17 项全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` |
| `../_core/data/{samples,submission-outcomes}.json` | 样本登记与投稿结果账本（改稿目标解锁的依据，含 recalibration_protocol） |
| `corpus/` | 42 章已签约作品语料（14 本 × 前 3 个免费章） |
| `FETCH-NOTES.md` | 抓取方法与 VIP 墙限制 |
