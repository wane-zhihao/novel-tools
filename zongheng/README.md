# 纵横中文网写作与投稿研究

> 本目录只覆盖纵横中文网。番茄与七猫/奇妙使用独立平台资料。
> 补齐日期：2026-10-26（原仅有文档与 harness，无插件/Agent/Skill/Workflow）

## 文件

| 路径 | 用途 |
|---|---|
| `01_投稿方案.md` | 当前作者后台核验、证据边界、拒稿后状态处理 |
| `02_写作方案.md` | 基于有限已签约样本的创作复核提示及限制 |
| `03_评分卡.md` | 10 项本地政策与稿件风险检查，不预测签约 |
| `plugin.json` | 插件清单（skills / agents / commands） |
| `agents/` | 5 个平台专属 agent 提示词文档（非已注册 subagent）：侦察 / 节奏与卷结构 / 写手 / 连续性审查 / 材料复核 |
| `skills/zongheng-write/SKILL.md` | 技能入口 |
| `workflow/WORKFLOW.md` | W0–W8 九阶段 |
| `harness/HARNESS.md` | 组件总览 H1–H5 |
| `harness/gates.json` | `metrics_only` 配置（5 项，无阈值，只报数不判定） |
| `harness/style-anchor.json` | 42 章描述统计（positive_only，无负例） |
| `harness/genre-baselines.json` | 都市/玄幻/历史分组描述值 |
| `harness/calibration-report.json` | 历史校准产物（`discrimination` 已置空，不可引用） |
| `harness/discrimination-report.json` | 配对判别力报告（2026-11-05）：正 42 章/14 本 vs 反 4 章/1 本，17 项指标全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` |
| `config/thresholds.json` | 门槛待核验记录 + 样本描述值 + 出处 |
| `corpus/` | 42 章已签约作品语料（14 本 × 前 3 个免费章） |
| `tools/fetch_positive.py` | 语料抓取脚本 |
| `tools/zongheng-chapter-check.py` | 按需统一复核单章，转发至共享 `_core/tools/chapter_check.py`，运行 storyctl、gate_runner 与 fact_gate |
| `FETCH-NOTES.md` | 抓取方法与 VIP 墙限制 |
| `投稿包/` | 每次投稿的成品与回执 |

## 关键边界

- 官方旧站 `zh100.html` 写「满三万字正文自动进入后台审核」，`zh97.html` 写「2 万字起审核」，两页冲突且均为旧站；**当前门槛一律标待核验**。本地旧的「1 万字」说法已作废。
- 审核时长、申请次数、稿酬全勤在本地**无可用证据**，须按作品后台、通知与合同核验。
- 已签约样本不能提供拒稿边界或「如何写即可签约」的因果结论。
- 统计量不代表官方要求，不作为投稿阻断或签约预测。
- `gates.json` 的统计层为 `metrics_only`：`gate_runner` 只输出实测值，**没有 PASS/WARN/BLOCK**，不要称统计层为「闸门链」。平台另声明独立事实层；按需统一复核入口还会运行 storyctl 与 fact_gate。
- `zongheng-write` 已注册到 WorkBuddy 用户技能目录，并已收录于技能列表（运行时可见）。注册副本与仓库副本 description 同文，规则细节以仓库为准。
- 判别力报告里 17 项指标（5 gates + 12 探针）全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`：需要拒稿书 ≥3、签约书 ≥6，实际 1/14。报告中的 AUC、置信区间与候选阈值都只是观察值，**不构成加阈值的依据**，统计层仍是 `metrics_only`。

## 判别力闭环（未验证指标不得进入改稿目标）

配对签约/拒稿的判别力验证由 `../_core/tools/discrimination.py` 承担，落盘 `harness/discrimination-report.json`（含逐章原始值，重跑逐字节一致，比例可手工复算）。

| 项 | 纵横当前状态 |
|---|---|
| 正例 | 42 章 / 14 本（都市 8 · 历史 3 · 玄幻 3，各取前 3 个免费章） |
| 反例 | 4 章 / 1 本（《重回七九年，我先掀了家属院的假账》第 1/2/3/12 章；驳回理由见账本（文笔/风格总体评价）） |
| 17 项指标 verdict | 全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` |
| 现行区间回放 | `current_range` 为 `[null, null]`，误杀率与命中率均为 `null`——`metrics_only` 配置无区间可回放 |
| 开篇对齐子集 | 负例只取第 1–3 章与正例位置对齐后重算，verdict 不变 |
| 样本登记 | `platforms/_core/data/samples.json`；投稿结果账本 `platforms/_core/data/submission-outcomes.json` |

**不变式**：凡报告中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（或已达该等级但未经账本回校与人工确认）的指标，只许作定位线索，**禁止写进改稿目标、合格线或达标值**。当前三平台（七猫、纵横、番茄）没有任何指标达到该等级，因此没有任何指标可以进入改稿目标。

**「接近签约稿」的内部标准** = 已通过判别力验证的指标集合全部达标 + 人工语义复核。纵横侧该集合以 `platforms/_core/data/goals-registry.json` 为唯一事实源（现 eligible=0），内部标准处于**未定义（等待样本扩充）**状态；这与「统计层只报数」是同一条边界的两种说法。

**判定阶梯**（工具顺序执行，永不越级）：`NOT_COMPUTABLE_NO_SAMPLES`（无——该指标不进入任何定位、目标或参考表述）→ `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（拒稿书 <3 或签约书 <6）→ `NO_SEPARATION`（分离未达下述门槛，或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点）→ `SAMPLES_PASSED_PENDING_LEDGER`（**方向无关的分离强度** max(AUC, 1−AUC) ≥ 0.8，其按书聚类 bootstrap 置信区间的分离下界 max(ci.p025, 1−ci.p975) > 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 FPR≤10% 且 TPR≥80% 的操作点）→ 账本回校 + 人工确认。独立单元是**书**：14 本对 1 本，章数再多也只有 1 个拒稿独立单元。

**recalibration 摘要**（每次真实投稿出结果后；全文见 `submission-outcomes.json` 的 `recalibration_protocol`）：① 追加 outcome，理由逐字，粒度不明写不明 ② 拒稿正文入库 → 更新 `samples.json` 的 `negative_groups` ③ 重算 `python platforms/_core/tools/discrimination.py --platform zongheng` ④ 达 `SAMPLES_PASSED_PENDING_LEDGER` 且历史 outcomes 回校一致 → 人工确认后才可写进改稿目标 ⑤ 入选后每个新 outcome 回测，出现反例即降回 `UNVERIFIED`。

**范围**：事实层 `fact_gate`（F1–F6）不在这套分布验证内——它是确定性检查，用 fixture 正负例自测（`fact_gate --selftest`）。判别力结论此前曾记在 `calibration-report.json`，该文件的 `discrimination` 已置空，现由本报告接替。

## 与番茄/七猫的结构差异

三个平台目录同构（plugin + 5 agents + skill + workflow + harness），但纵横有两处实质不同：

1. **W3–W4 与 W7 的 Agent 是纵横专属命名**：`pacing-architect`（节奏与卷结构）与 `continuity-reviewer`（连续性与设定一致性），不对应番茄的钩子/留存或七猫的场景卡/流畅度。
2. **统计层只报数不判定**：纵横拒稿侧至今只有 1 本（4 章），未达判别门槛，任何阈值都会是拍脑袋，故 `execution_mode: metrics_only`。该配置的含义保持不变——`metrics_only` 不是「还没做判别力验证」，验证已做，结论是不足以判定。
