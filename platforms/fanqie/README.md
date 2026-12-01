# fanqie — 番茄写作与投稿仓库

> 覆盖：番茄小说
> 依赖内核：`../_core` v0.1.0（只读，不修改）
> 建立：2026-10-23

---

## 这个仓库是什么

番茄**唯一的**写作与投稿方案来源。涉及番茄的决策只看本仓库，不看另一个平台仓库。

## 目录

| 文件 | 内容 |
|---|---|
| `01_投稿方案.md` | 连载/完本签约模式、政策证据边界、作者后台核验清单 |
| `02_写作方案.md` | 官方课程观点与可选开篇、节奏、排版提示；注明非平台阈值 |
| `03_评分卡.md` | 19 项本地复核问题，均为可选建议或后台核验项；含本地悬念构思参考 |
| `harness/HARNESS.md` | **Harness 五组件**，其中 H5 含番茄独有的「悬念接力表」 |
| `harness/gates.json` | 6 项统计文本提示（全部 advisory，无阻断项）；另声明独立事实层 |
| `harness/discrimination-report.json` | 配对签约/拒稿判别力报告（2026-11-05 计算）：番茄正例 0 章 / 反例 0 章，17 项指标全部 `NOT_COMPUTABLE_NO_SAMPLES` |
| `tools/fanqie-chapter-check.py` | 按需统一复核单章，转发至共享 `_core/tools/chapter_check.py`，运行 storyctl、gate_runner 与 fact_gate |
| `harness/style-anchor.json` | 文风锚：探索性区间、跨平台工具差异样本和限制 |
| `workflow/WORKFLOW.md` | **W0–W8 九阶段**，W3 含悬念接力表，W8 是数据预检 |
| `agents/` | 5 个 agent 提示词文档（非已注册 subagent）：算法侦察 / 钩子设计 / 写手 / 留存诊断 / 首秀预检 |
| `skills/fanqie-write/SKILL.md` | 技能入口（仓库副本）；聊天入口为注册副本 `~\.workbuddy-ai\skills\fanqie-write`，description 两处同文 |
| `plugin.json` | 插件清单 |
| `config/thresholds.json` | 全部阈值 + 出处 + 时效标注 |
| `corpus/` | 番茄作家课堂语料（271 篇 / 100 万字，只增不改） |
| `投稿包/` | 每次投稿的成品与回执 |

## 语料状态

| 项 | 值 |
|---|---|
| 来源 | `fanqienovel.com/api/node/tutorial/list` + 文章页 JSON |
| 分类 | 品类指南 75 · 大神专访 64 · 新手专区 57 · 写作技巧 50 · 平台宝典 25 |
| 篇数 | 271 篇，全文 |
| 体量 | 3.5 MB / 约 100 万字 |
| 覆盖度 | 人设 137 篇 · 节奏 136 · 情绪 131 · 开篇 128 · 男频 93 · 爽点 89 |

## 这个仓库最重要的三条

1. 番茄采用免费阅读与数据分发；完读、追读等是发布后指标，旧样本不构成当前保证。
2. 课程中的爽点/钩子密度和排版建议是写作提示，除非当前官方规则明确要求，不称为硬门槛。
3. 签约模式（连载/完本）、作者等级和作品创建时间会影响资格；每次从对应作品作者后台核对。

## 判别力闭环（未验证指标不得进入改稿目标）

配对签约/拒稿的判别力验证由 `../_core/tools/discrimination.py` 承担，结果落盘 `harness/discrimination-report.json`；重跑逐字节一致（七猫、纵横侧已验证，逐章原始值全落盘可手工复算）。番茄侧因无样本，报告的 `chapter_values` 为空数组，17 项指标只有 verdict 与 `pos_chapters=0 neg_chapters=0` 这一条理由。

| 项 | 番茄当前状态 |
|---|---|
| 正例（签约正文） | 0 章 / 0 本 —— 本地 271 篇语料全部是教学文章 |
| 反例（退稿正文） | 0 章 / 0 本 |
| 17 项指标 verdict | 全部 `NOT_COMPUTABLE_NO_SAMPLES`（5 项 gates + 12 项探针） |
| 现行区间回放 | 误杀率与命中率均为 `null`：没有样本可供回放，不产出任何判别力结论 |
| 样本登记 | `platforms/_core/data/samples.json`（番茄 `positive_groups` 与 `negative_groups` 均为空） |

判定阶梯（工具顺序执行，永不越级）：`NOT_COMPUTABLE_NO_SAMPLES`（无——该指标不进入任何定位、目标或参考表述）→ `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（拒稿书 <3 或签约书 <6）→ `NO_SEPARATION`（分离未达下述门槛，或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点）→ `SAMPLES_PASSED_PENDING_LEDGER`（**方向无关的分离强度** max(AUC, 1−AUC) ≥ 0.8，其按书聚类 bootstrap 置信区间的分离下界 max(ci.p025, 1−ci.p975) > 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 FPR≤10% 且 TPR≥80% 的操作点）→ 账本回校 + 人工确认后才可作目标。独立单元是**书**，同书章节相关。

**不变式**：凡 `discrimination-report.json` 中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（或已达该等级但未经账本回校与人工确认）的指标，只许作定位线索，**禁止写进改稿目标、合格线或达标值**。番茄当前没有任何指标达到该等级，因此**没有任何番茄指标可以进入改稿目标**。本条是三平台共用的闭环规则，不是把别的平台标准套到番茄。

**「接近签约稿」的内部标准**：agents / skill / workflow 的产出内部标准 = 已通过判别力验证的指标集合全部达标 + 人工语义复核。当前该指标集合为空，番茄侧内部标准处于**未定义（等待样本扩充）**状态；在此之前「写到签约稿水平」这类说法不成立。

**样本扩充的唯一路径**：先攒下真实的番茄签约正文与退稿正文（退稿需带编辑理由原文），登记进 `platforms/_core/data/submission-outcomes.json` 与 `platforms/_core/data/samples.json`，再重跑判别力。因字体反爬而掉字的采集样本不得用作校准（见 `harness/校准受阻说明.md`）。

**recalibration 摘要**（每次真实投稿出结果后按序执行，全文见 `platforms/_core/data/submission-outcomes.json` 的 `recalibration_protocol`）：

1. 追加 outcome：过签/退稿结论 + 理由逐字记录，粒度不明就写不明
2. 拒稿作品正文入库 → 更新 `samples.json` 对应 `negative_groups`
3. 重算：`python platforms/_core/tools/discrimination.py --platform fanqie`
4. verdict 达 `SAMPLES_PASSED_PENDING_LEDGER` 且历史 outcomes 回校一致 → 人工确认后方可写进改稿目标
5. 入选后每次新 outcome 回测，出现反例误杀/漏检即降回 `UNVERIFIED` 并在报告 `reason` 记录降级原因

事实层 `fact_gate`（F1–F6）不在分布判别范围：它是确定性一致性检查，用 fixture 正负例自测（`fact_gate --selftest`），不走上面的判定阶梯。

## 已知局限

- 文风区间属于探索性 advisory，未用足量番茄签约/拒稿正文校准；不用于评判作品或推断平台结果。
- 判别力未验证：番茄侧配对样本为 0 正 0 反，17 项指标全部 `NOT_COMPUTABLE_NO_SAMPLES`；攒下真实签约/退稿正文之前，任何统计区间只能作定位线索。
- 爽点/钩子的自动识别未实现，人工标记只用于组织讨论。
- 2026-09 完本模式官方公告已记录；旧连载节点和 2026-10-12 等级调整不能泛化。投前核对当前作者等级、作品创建日期和后台签约入口。

## 验收

内核升级后重跑：

```
python ../_core/tools/style_probe.py <任一已完稿章节>
python ../_core/tools/clarity_probe.py <同上>

# 内核或语料变更后重算判别力（从平台目录运行；报告默认覆盖写 harness/discrimination-report.json）
python ../_core/tools/discrimination.py --platform fanqie
python ../_core/tools/discrimination.py --selftest
```

内核升级后的快速检查只验证工具能否读取正文并输出本地统计；`config/thresholds.json` 的探索区间全部为 advisory，不能作为验收、平台对照或提交门槛。番茄与七猫的资料分别维护，不交叉套用平台规则。
