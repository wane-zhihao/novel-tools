# 番茄 · Harness

> 版本 0.3.0 ｜ 2026-10-26（2026-11-05 接入判别力报告：只做增量与精确化，既有 advisory 语义与 `harness_version` 不变）
> Harness 用于整理上下文与本地文本观察。番茄和七猫的资料分别维护；番茄的统计区间未用干净的签约/拒稿正文校准，所有本地统计项均为 advisory，不作为平台门槛、质量判定或结果预测。
> 2026-11-05 起，这个「未校准」状态由 `discrimination-report.json` 落盘记录：番茄侧正例 0 章 / 反例 0 章，17 项指标全部 `NOT_COMPUTABLE_NO_SAMPLES`（见本文 §判别力验证）。

---

## 组件总览

| # | 组件 | 落点 | 状态 |
|---|---|---|---|
| H1 | 文风锚 | `style-anchor.json` | 结构就绪，**待实测校准** |
| H2 | 上下文装配 | 本文 §H2 | 就绪（槽位比七猫多 S7） |
| H3 | 文本与事实复核 | `gates.json` + `_core/tools/gate_runner.py` + `fact_gate.py` + `tools/fanqie-chapter-check.py` | **可运行** |
| H4 | 定点改写回路 | 按正文证据提供可选建议 | 可用 |
| H5 | 台账 + 悬念接力表 | 本文 §H5 | 设计就绪，未实现 |
| —（H1/H3 前置） | 判别力验证 | `discrimination-report.json` + `_core/tools/discrimination.py` | **已生成；番茄 0 正 0 反 → 全部无法验证** |

---

## H1 · 文风锚

**探索性统计区间**：

| 指标 | 配置区间 | 依据 | 边界 |
|---|---|---|---|
| 段/千字 | 45–70 | 早期推算，未实测 | 不作平台偏好或写作目标 |
| 句长中位数 | 10–16 | 早期推算，未实测 | 仅在作者要求时报告 |
| 对话占比 | 0.17–0.45 | 未校准经验值 | 不代表质量或读者偏好 |

不比较番茄与七猫的“宽严”或读者接受度。跨平台文本在 runner 中的 PASS/BLOCK 只是不同本地配置对统计值的响应，不能证明平台偏好或审核结果。

目前没有干净的番茄签约/拒稿正文样本用于校准。未来即使补入样本，统计差异也只作为探索性研究；不以它生成平台硬阈值或签约预测。

上表三个区间的验证状态已由 `discrimination-report.json` 记录：`G2-a`/`G3-a`/`G3-b`/`G3-c`/`G6-a` 五项 gate 指标因 `pos_chapters=0 neg_chapters=0` 全部判为 `NOT_COMPUTABLE_NO_SAMPLES`，现行区间在配对样本上的误杀率与命中率都是 `null`（无样本可回放）。这就是「未校准」的具体形态，见本文 §判别力验证。

---

## H2 · 上下文装配（可选的 7 槽参考）

| 槽 | 内容参考 | 参考预算 | 项目说明 |
|---|---|---|---|
| S1 | 场景卡（可选，拍数由作者决定） | 可选参考 | |
| S2 | 上一章末原文 | 按需摘录 | |
| S3 | 主线推进位置 | 按需整理 | |
| S4 | 在场角色 | 按需整理 | |
| S5 | 文风锚样本 | 如有且作者需要 | |
| S6 | 作者指定暂不出现的信息 | 按需整理 | |
| S7 | 未揭晓期待清单 | 可选上下文 | 项目内工具 |

S7 可用于记录未揭晓的剧情期待，帮助整理长篇连续性。它是本项目的可选创作工具，不代表平台要求；课程案例不能确立完读下降的统一原因。

---

## H3 · 闸门链

**可选文本提示**（`gates.json`）：

| 项 | 观察内容 | 配置值 | 状态 |
|---|---|---|---|
| G2-a | 段/千字 | 45–70 | A（advisory，未校准） |
| G3-a | 句长中位数 | 10–16 | A（advisory，未校准） |
| G3-b | 对话占比 | 0.17–0.45 | A（advisory，未校准） |
| G3-c | 连续短句链 | ≤8 | A（advisory，未校准） |
| G6-a | 单章篇幅观察 | <2000 提示 | A（advisory，不是平台最低字数） |
| G6-b | 单章篇幅观察 | >3200 提示 | A（advisory，不要求拆章） |

**运行**：

```bash
python ../_core/tools/gate_runner.py --platform "F:\小说\platforms\fanqie" 正文/第001章_*.md
```

脚本输出为通用 `PASS`、`WARN` 或 `BLOCK` 标签。当前配置中所有统计项均为 advisory；它们不阻断写作或投稿准备，标签也不表示平台结果。项目另声明独立 fact_gate 事实层；需要统一复核单章时可运行 `tools/fanqie-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json`。开篇、节奏和悬念设计可在用户需要时结合具体正文讨论，见 `03_评分卡.md`。

---

## 判别力验证（H1/H3 的前置门槛）

H1 的区间和 H3 的观察项都要先回答一个问题：**它们能不能把签约稿和退稿分开**。这件事由 `../_core/tools/discrimination.py` 用配对样本计算，结果落盘 `discrimination-report.json`。该工具在七猫、纵横侧已验证「逐章原始值全落盘、重跑逐字节一致、比例可手工复算」；番茄侧因为无样本，报告的 `chapter_values` 是空数组，只有 verdict 与理由。

**重算**（从平台目录运行，报告默认覆盖写 `harness/discrimination-report.json`）：

```bash
python ../_core/tools/discrimination.py --platform fanqie
```

**2026-11-05 报告状态**：

| 项 | 值 |
|---|---|
| 正例 | 0 章 / 0 本（本地 271 篇语料全部是教学文章，无签约正文） |
| 反例 | 0 章 / 0 本 |
| 指标 | 17 项 = 5 项 gate（`G2-a`/`G3-a`/`G3-b`/`G3-c`/`G6-a`；`G6-b` 与 `G6-a` 同为 `visible_chars`，合并为一项，合并后回放取 `G6-a` 区间 `[2000, null]`——`G6-b` 的 `>3200` 上界从未被回放覆盖）+ 12 项探针（情绪强度、章尾爆发、设问、章尾短句占比、强模式命中、弱信号、开篇钩子 6 项：名位置／事件位置／冲突句序／首句动作／开篇对话占比／纯铺垫连句） |
| verdict | 全部 `NOT_COMPUTABLE_NO_SAMPLES` |
| 现行区间回放 | 误杀率 / 命中率 = `null` |
| 样本登记 | `platforms/_core/data/samples.json`（`fanqie.positive_groups`、`negative_groups` 均为空数组） |

**判定阶梯**（工具顺序执行，永不越级）：`NOT_COMPUTABLE_NO_SAMPLES`（无——该指标不进入任何定位、目标或参考表述；这不禁止工具照常输出原始实测值）→ `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（拒稿书 <3 或签约书 <6）→ `NO_SEPARATION`（分离未达下述门槛，或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点）→ `SAMPLES_PASSED_PENDING_LEDGER`（**方向无关的分离强度** max(AUC, 1−AUC) ≥ 0.8，其按书聚类 bootstrap 置信区间的分离下界 max(ci.p025, 1−ci.p975) > 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 FPR≤10% 且 TPR≥80% 的操作点）→ 账本回校 + 人工确认后才可作目标。独立单元是**书**：同书章节相关，章数多不等于样本多。

**不变式**：凡报告中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（或已达该等级但未经账本回校与人工确认）的指标，只许作定位线索，**禁止写进改稿目标、合格线或达标值**。番茄当前 0 项达标，因此**没有任何番茄统计指标可以进入改稿目标**；H3 的 `PASS`/`WARN`/`BLOCK` 标签同样不构成目标。报告覆盖面 = `gates.json` 登记的闸门 + `discrimination.py` 的 `PROBE_METRICS` 探针；**其它工具输出过、但未出现在报告里的统计量同样不得进入改稿目标。**

**「接近签约稿」的内部标准**：本 Harness 与 agents / skill / workflow 的产出内部标准 = 已通过判别力验证的指标集合全部达标 + 人工语义复核。当前该集合为空，番茄侧内部标准是**未定义（等待样本扩充）**，不是「宽松」，也不是「靠人工感觉补上」。

**样本扩充的唯一路径**：先攒下真实的番茄签约正文与退稿正文（退稿带编辑理由原文），登记 `platforms/_core/data/submission-outcomes.json` → 更新 `platforms/_core/data/samples.json` → 重跑本工具。掉字样本（字体反爬所致）不能用，见 `校准受阻说明.md`。

**recalibration 摘要**（每次真实投稿出结果后；全文见 `platforms/_core/data/submission-outcomes.json` 的 `recalibration_protocol`）：① 追加 outcome，理由逐字 ② 拒稿正文入库，更新对应 `negative_groups` ③ 重跑 `discrimination.py --platform fanqie` ④ 达 `SAMPLES_PASSED_PENDING_LEDGER` 且历史 outcomes 回校一致 → 人工确认后才写进改稿目标 ⑤ 入选后每个新 outcome 回测，出现反例即降回 `UNVERIFIED`。

**范围**：本节只覆盖统计层与探针的分布判别力。事实层 `fact_gate`（F1–F6）是确定性一致性检查，用 fixture 正负例自测（`fact_gate --selftest`），不走判定阶梯，也不因番茄样本为 0 而失效。

---

## H4 · 定点改写回路

可按具体正文证据提出定点修改建议；统计提示不要求自动改写。平台分发与审核机制不从本地文本探针推断。改写目标受上文不变式约束：未验证指标只能用于定位问题，不能写成「改到某个数值」。

---

## H5 · 台账 + 悬念接力表（番茄独有）

可选维护悬念接力表，记录作者认为有用的剧情期待：

| 字段 | 用途 |
|---|---|
| 钩子 ID（可选） | 作者自定义的识别标记 |
| 埋设位置（可选） | 记录相关章节或场景 |
| 计划揭晓位置（可选） | 作者暂定的后续安排 |
| 状态（可选） | 记录铺设中、已揭晓或已调整等状态 |
| 并行数（可选） | 整理统计，不设目标值或告警线 |

**可选检查**：作者可用“一个主线期待持续推进，并逐步铺设后续目标”作为构思提示。`1.75` 与“连续 3 章”是本地操作化说法，不是平台阈值、完读率预测或强制门禁。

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
python tools/fanqie-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json

# 多章一起看漂移
python ../_core/tools/style_probe.py <书目录>/正文/第001章_xxx.md <书目录>/正文/第002章_xxx.md

# 配置与插件完整性（平台根 cwd）
python -c "import json,os;d=json.load(open('plugin.json',encoding='utf-8'));print(len(d['agents']),all(os.path.isfile(a['path']) for a in d['agents']))"

# 判别力报告重算（语料或 gates 变更后）+ 工具自检
python ../_core/tools/discrimination.py --platform fanqie
python ../_core/tools/discrimination.py --selftest
```

## 已知缺口

1. H1 区间未以足量番茄签约/拒稿正文校准，仅作 advisory；判别力报告已把这一状态落盘：番茄 0 正 0 反，17 项指标全部 `NOT_COMPUTABLE_NO_SAMPLES`
2. 爽点/钩子由人工结合故事讨论，不作平台阈值
3. H5 悬念接力表只有设计，没有实现
4. 完读率、追读率是发布后平台数据；任何写作阶段的文本指标都不能替代或预测它们
5. 因判别力集合为空，「接近签约稿」的内部标准当前**未定义（等待样本扩充）**；攒下真实番茄签约/退稿正文并进账本前，没有任何指标可以进入改稿目标
