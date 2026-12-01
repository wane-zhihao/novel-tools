# 纵横中文网 · Harness

> 版本 0.1.0 ｜ 2026-10-26
> Harness = 文本观察支撑层。纵横统计层配置为 `metrics_only`：**只输出实测值，不做区间判定**，没有 PASS/WARN/BLOCK，统计阻断项为 0；平台另有独立事实层，见按需统一复核入口。
> 本地 42 章语料全部为已签约作品，配对拒稿对照严重不足（语料外仅登记 1 本拒稿稿），不能建立统计指标的合格边界，也不预测签约。
> 2026-11-05 起，配对判别力的验证结果落盘 `discrimination-report.json`：拒稿侧新增 1 本 4 章，仍不足以建立边界，17 项指标全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`。本平台的 `metrics_only` 语义不因该报告改变。

---

## 组件总览

| # | 组件 | 落点 | 状态 |
|---|---|---|---|
| H1 | 文风参考 | `style-anchor.json` | 42 章描述值；positive_only，无负例 |
| H2 | 上下文装配 | 本文 §H2 + `agents/prose-writer.md` | 就绪 |
| H3 | 文本实测（非闸门） | `gates.json` + `_core/tools/gate_runner.py` | `metrics_only`，只报数 |
| H4 | 定点改写回路 | `agents/continuity-reviewer.md` | 就绪 |
| H5 | 连续性账本 | 本文 §H5 | 就绪（人工维护） |
| —（H1/H3 前置） | 判别力验证 | `discrimination-report.json` + `_core/tools/discrimination.py` | 已生成；正 42 章/14 本 vs 反 4 章/1 本，17 项全部 `UNVERIFIED` |

> **注意**：本平台没有「闸门链」。`gates.json` 的 5 个条目均无 `range/min/max`，
> `gate_runner` 会按 `execution_mode: metrics_only` 跳过区间比较，只输出实测值。
> 任何「通过/未通过」「闸门」「红线」的说法都不适用于纵横统计层。平台还声明独立事实层；按需使用 `tools/zongheng-chapter-check.py` 可汇总 storyctl、gate_runner 与 fact_gate，统计层仍只报数。

---

## H1 · 文风参考

**描述值**（42 章已签约样本，5%–95% 分位）：

| 指标 | 观察区间 | 说明 |
|---|---|---|
| 段落密度 | 26.75–70.19 段/千字 | 题材差异明显；都市样本最可靠 |
| 句长中位数 | 10–32.17 | 分布很宽，不设统一标准 |
| 对话占比 | 0.04–0.49 | 覆盖纯叙述到对话主导 |
| 因果词密度 | 0.32–7.25 | **min=0.0**：42 章里 2 章因果连接词密度为 0 |
| 可见字数 | 1635–3180（中位 1925） | 单章长度 |

> **分位数口径**：上表区间来自 `style-anchor.json` 的线性插值分位法；`discrimination-report.json` 对同 42 章用最近秩法重算，得 26.4–70.4 / 10–32.5 / 0.043–0.487 / 0.31–7.33（段落密度、句长中位数、对话占比、因果词密度）。两套数字是口径差，不是数据矛盾；任何一套都不携带「已验证」许可。

**边界**：这些数值只描述所采样文本。超出区间只表示与这 42 章不同，不代表稿件好坏、平台偏好或签约结果。
玄幻/历史各只有 3 本（9 章），题材级区间代表性弱，不要据此给单篇作品设目标。
这些上界的验证状态见本文 §判别力验证：17 项指标全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`，所以上表只是描述值。

---

## H2 · 上下文装配（可按需参考六槽）

| 槽 | 内容（编辑提示） | 参考预算 | 可检查的问题 |
|---|---|---|---|
| S1 | 章级节拍（目标/阻力/变化/出口） | 按作品需要 | 本章是否完成既定推进 |
| S2 | 上一章末原文（可选取约 200 字） | 约 200 字供参考 | 本章是否承接必要信息 |
| S3 | 本卷目标 + 本章推进位置 | ≤100 字供参考 | 事件是否服务卷目标 |
| S4 | 在场角色：名字 + 一句话动机 | ≤200 字供参考 | 动机与行动是否连贯 |
| S5 | 文风参考样本 3–5 段 | ≤600 字供参考 | 仅作风格比较；未确认时不作目标 |
| S6 | 本章暂不出现的人物与信息 | ≤100 字供参考 | 信息揭示时机是否合适 |

槽位、字段数和字数都是可调整的编辑提示，不是平台要求。优先遵守作者明确给出的创作目标、连续性事实与禁用信息。

---

## H3 · 文本实测（`metrics_only`，不是闸门；可选统一复核入口）

**运行**：

```bash
python ../_core/tools/gate_runner.py --platform . 正文/第001章_*.md

# 按需统一复核单章（从平台目录运行）
python tools/zongheng-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json
```

**输出形态**：

```
[METRICS] 第001章_xxx.md  (zongheng)
  visible_chars=... paragraphs_per_1000=... sent_len_median=... dialog_ratio=...
  causal_per_1000=... narration_action_density=... action_chain_max=...
  question_per_1000=... multi_actor_sent_ratio=...
  （本平台配置为 metrics_only：只报实测值，不做区间判定）
  · [advisory] ZH-PARA 段落密度观察: ... ← 只输出实测值供人工比对
  ...
```

**5 个观察项**：

| 项 | 观察内容 | 判定 |
|---|---|---|
| ZH-PARA | 段落密度 | 无（只报数） |
| ZH-SENT | 句长中位数 | 无（只报数） |
| ZH-DIALOG | 对话占比 | 无（只报数） |
| ZH-CAUSAL | 因果词密度 | 无（只报数） |
| ZH-LENGTH | 可见字数 | 无（只报数） |

`--genre` 在本平台不会注入题材区间（`execution_mode` 会跳过覆盖），传与不传都只输出实测值。

**为什么不做判定**：纵横本地反例至今只有 1 本（4 章），达不到判别门槛，任何区间上限都会是拍脑袋；把它包装成「闸门」会误导作者。
如果将来补入配对拒稿样本，应先更新 `style-anchor.json` 与校准说明，再讨论是否需要判定，而不是直接加阈值。

---

## 判别力验证（不改变 `metrics_only` 语义）

上一句「将来补入配对拒稿样本」已经有了第一步：拒稿侧登记 1 本 4 章。是否够格判定，由 `../_core/tools/discrimination.py` 用配对样本算，结果落盘 `discrimination-report.json`（含逐章原始值，重跑逐字节一致，任何比例可手工复算）。

**重算**（从平台目录运行，报告默认覆盖写 `harness/discrimination-report.json`）：

```bash
python ../_core/tools/discrimination.py --platform zongheng
```

**2026-11-05 报告状态**：

| 项 | 值 |
|---|---|
| 正例 | 42 章 / 14 本（都市 8 · 历史 3 · 玄幻 3，各取前 3 个免费章） |
| 反例 | 4 章 / 1 本（《重回七九年，我先掀了家属院的假账》第 1/2/3/12 章） |
| 驳回理由 | 本地无记录（`submission-outcomes.json` 的 `editor_reason_verbatim` 为 `null`），无法做因果级回校，只能做分布级对照 |
| 17 项指标 verdict | 全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`：需要拒稿书 ≥3、签约书 ≥6，实际 1/14 |
| 现行区间回放 | 5 项 gate 的 `current_range` = `[null, null]`，`pos_false_kill_rate` 与 `neg_hit_rate` = `null`；12 项探针本就无现行区间 |
| 开篇对齐子集 | 负例只取第 1–3 章与正例位置对齐后重算，verdict 不变 |
| 报告中的 AUC / CI / 候选阈值 | 只是观察值，**不构成加阈值或改 `metrics_only` 的依据** |

**判定阶梯**（工具顺序执行，永不越级）：`NOT_COMPUTABLE_NO_SAMPLES`（无——该指标不进入任何定位、目标或参考表述；这不禁止工具照常输出原始实测值）→ `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（拒稿书 <3 或签约书 <6）→ `NO_SEPARATION`（分离强度未达下述门槛，或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点）→ `SAMPLES_PASSED_PENDING_LEDGER`（分离强度 max(AUC, 1−AUC) ≥ 0.8，其按书聚类的 bootstrap 置信区间下界（max(ci.p025, 1−ci.p975)）> 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 TPR≥80% 且 FPR≤10% 的操作点）→ 账本回校 + 人工确认。独立单元是**书**：14 本对 1 本，反例章数再多也只有 1 个独立单元。

**不变式**：凡报告中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（或已达该等级但未经账本回校与人工确认）的指标，只许作定位线索，**禁止写进改稿目标、合格线或达标值**。纵横当前 0 项达标；这与「统计层只报数、没有闸门链」是同一条边界的两种说法，`metrics_only` 原语义保持不变。报告覆盖面 = `gates.json` 登记的闸门 + `discrimination.py` 的 `PROBE_METRICS` 探针；其它工具输出过、但未出现在 `discrimination-report.json` 的统计量（如纵横 `metrics_only` 输出的 action_density、number_per_1000、multi_actor_sent_ratio 观察值）同样不得进入改稿目标。

**「接近签约稿」的内部标准**：本文与 agents / skill / workflow 的产出内部标准 = 已通过判别力验证的指标集合全部达标 + 人工语义复核。该集合的唯一事实源是 `platforms/_core/data/goals-registry.json`（`contract_adjacent_definition.eligible_count` 现为 0），内部标准因此处于**未定义（等待样本扩充）**状态；不能退化成「按 42 章描述值对齐」。

**recalibration 摘要**（每次真实投稿出结果后；全文见 `platforms/_core/data/submission-outcomes.json` 的 `recalibration_protocol`）：① 追加 outcome（结论 + 理由逐字，粒度不明写不明） ② 拒稿正文入库 → 更新 `platforms/_core/data/samples.json` 的 `negative_groups` ③ 重跑 `discrimination.py --platform zongheng` ④ 达 `SAMPLES_PASSED_PENDING_LEDGER` 且历史 outcomes 回校一致 → 人工确认后方可写进改稿目标 ⑤ 入选目标后每个新 outcome 回测，出现反例误杀/漏检即降回 `UNVERIFIED` 并在 `reason` 记录降级原因。

**范围**：本节只覆盖统计层与探针的分布判别力。事实层 `fact_gate`（F1–F6）是确定性一致性检查，用 fixture 正负例自测（`fact_gate --selftest`），不走判定阶梯；按需统一复核入口照旧运行 storyctl、gate_runner 与 fact_gate。
旧的 `calibration-report.json` 中 `discrimination` 字段已置空，不可引用为区分力证据；判别力结论现在只认 `discrimination-report.json`。

---

## H4 · 按需定点修改

对有具体正文依据且作者认可的问题，可做最小片段修改并回看上下文。
本平台 H4 主要服务于 **连续性冲突**（事实前后矛盾），不服务于文风调整。
脚本实测值本身不要求修改；是否改写、扩写或调整结构由问题范围和作者意图决定。
实测值可以帮定位到哪一章异常，但不能当成改写目标（见 §判别力验证的不变式）。

---

## H5 · 连续性账本

人工维护，建议与 `大纲/` 同目录：

| 维度 | 记录内容 |
|---|---|
| 人物 | 姓名｜当前状态（伤势/等级/身份/位置）｜最后确认章 |
| 称谓 | 姓名/绰号/尊称｜关系｜首次出现章 |
| 时间线 | 事件｜发生章｜与其他事件先后 |
| 地点 | 场景｜所在章｜转移方式 |
| 能力与物品 | 项｜来源章｜消耗/丢失｜当前状态 |
| 已立设定 | 规则｜建立章｜是否被违反 |
| 未兑现承诺 | 内容｜埋设章｜计划兑现章｜状态 |

台账用于核对，不设「回收率」或「每章必须推进」的门槛。

---

## 一键自检

> 以下命令统一从**平台仓库根**（如 `F:/小说/platforms/qimao`）运行。
> 本机主 shell 为 PowerShell，`*.md` 通配符不会被程序展开——`gate_runner`/`style_probe`
> 不接受 glob，请先用 `Get-ChildItem` 拿到真实文件名，或改用 Git Bash。

```bash
# 单命令全链（判别力→标准→agent 校准→注册表→守卫→回归→integrity）
python ../_core/tools/recalibrate.py
python ../_core/tools/recalibrate.py --dry-run   # 只读：不写仓库文件

# 单章统计（平台根 cwd；文件名需显式给出）
python ../_core/tools/gate_runner.py --platform . <书目录>/正文/第001章_xxx.md

# 单章三段式复核（平台根 cwd）
python tools/zongheng-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json

# 多章一起看漂移
python ../_core/tools/style_probe.py <书目录>/正文/第001章_xxx.md <书目录>/正文/第002章_xxx.md

# 配置与插件完整性（平台根 cwd）
python -c "import json,os;d=json.load(open('plugin.json',encoding='utf-8'));print(len(d['agents']),all(os.path.isfile(a['path']) for a in d['agents']))"

# 判别力报告重算（语料或 gates 变更后）+ 工具自检
python ../_core/tools/discrimination.py --platform zongheng
python ../_core/tools/discrimination.py --selftest
```

## 已知缺口

1. 正例 14 本对拒稿反例只有 **1 本 4 章**，独立单元数不足；判别力报告 17 项全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`，仍无法建立合格边界（拒稿书需 ≥3、签约书需 ≥6）
2. `gates.json` 为 `metrics_only`，只报数不判定；这是有意设计，不是未完成。报告里 gate 的 `current_range` 与回放比例都是 `null`，正是因为没有区间可回放
3. 玄幻/历史各 3 本（9 章），题材级描述代表性弱
4. 审核时长、申请次数、稿酬全勤在本地无可用证据
5. 申请字数门槛（1 万 vs 2 万/3 万）冲突未解，一律待核验
6. `calibration-report.json` 为历史产物，`discrimination` 已置空，不可引用为区分力证据；判别力结论只认 `discrimination-report.json`
7. 反例《重回七九年》的驳回理由见账本（文笔/风格总体评价），只能做分布级对照，理由粒度粗，只能做方向一致性回校，不能做因果级归因
8. 已验证指标集合以 `platforms/_core/data/goals-registry.json` 为唯一事实源（当前 eligible=0），「接近签约稿」的内部标准处于**未定义（等待样本扩充）**状态；未验证指标禁止进入改稿目标
