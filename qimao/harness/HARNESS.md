# 七猫/奇妙 · Harness

> 版本 1.2.0 ｜ 2026-11-05（初版 1.1.0，2026-10-26）
> Harness = 文本复核支撑层，用于整理编辑提示与本地信号。**统计层（gates.json 的 9 项）全部 advisory**；**事实层（fact_layer，fact_gate.py 执行）F1–F4 为 B 级阻断**（七猫 2026-10-28 接入；2026-11-01 起由共享三段式实现供三个平台入口调用）。小样本只支持探索性文本观察，不预测签约。指标能否被用作改稿目标，由下文「判别力闭环」的 verdict 决定。

---

## 组件总览

| # | 组件 | 落点 | 状态 |
|---|---|---|---|
| H1 | 文风锚 | `style-anchor.json` | 有限样本参考；统计区间仅 advisory |
| H2 | 上下文装配 | 本文 §H2 + `agents/prose-writer.md` | 就绪 |
| H3 | 文本与事实复核 | `gates.json` + `_core/tools/gate_runner.py` + `_core/tools/fact_gate.py` + 平台 `*-chapter-check.py` 入口 | **可运行** |
| H4 | 定点改写回路 | `agents/fluency-reviewer.md` | 就绪 |
| H5 | 台账 | 复用 story 系 `追踪/_tracking-state.json` | 复用，未改造 |

---

## H1 · 文风锚

**描述区间**（`style-anchor.json` → `target`）只用于说明所采样文本，不是写作规范、目标值或平台门槛。历史报告中的签约文本与对照文本并非同平台结果：对照稿件被纵横驳回，不是七猫拒稿样本。段落密度、句长和对话占比不能据此判断七猫签约/拒稿差异；题材、抽样和测量限制明显。因此只将指标作为编辑提示，结合具体文本判断，不据此预测签约。

样本仅覆盖少量作品和章节：正面只有开篇 ch1–3，拒稿侧只有 1 本（《顶职》），独立单元数不足以检验七猫签约区分力，判别力闭环据此把 H1、H3 的所有指标判为 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（见下文「判别力闭环」）。若作者需要跨样本比较，记录平台、作品状态、来源和日期，并只报告描述值；不要将区间当作目标或据此机械改写。

---

## H2 · 上下文装配（可按需参考六槽）

| 槽 | 内容（编辑提示） | 参考预算 | 可检查的问题 |
|---|---|---|---|
| S1 | 场景卡（可按需梳理地点/人物/冲突/变化） | 按作品需要 | 是否有清楚的场景目标和变化 |
| S2 | 上一章末原文（可选取约 **200 字**） | 约 200 字供参考 | 本章是否承接必要信息 |
| S3 | 本卷主线一句话 + 本章推进到哪 | ≤100 字供参考 | 事件是否服务主线 |
| S4 | 在场角色：名字 + 一句话动机 | ≤200 字供参考 | 动机与行动是否连贯 |
| S5 | 文风锚样本 3–5 段 | ≤600 字供参考 | 仅作风格比较；锚未经校准时可跳过 |
| S6 | 本章暂不出现的人物与信息 | ≤100 字供参考 | 信息揭示时机是否合适 |

可按 S1→S2→S3 梳理写作内容，再参考 S4→S5 处理角色与表达，S6 用于记录信息揭示安排；槽位、拍数和字数都是可调整的编辑提示，不是平台要求。

---

## H3 · 文本与事实复核

**统计层本地脚本提示**（`gates.json` 的 9 项，全部 advisory；事实层见下节）：

| 项 | 观察内容 | 状态 | 当前值 | 备注 |
|---|---|---|---|---|
| G2-a | 段/千字 | A（advisory） | 33.1–63.7（采样描述范围） | 七猫榜单样本（签约状态为推断，未复核）描述；跨平台对照不参与此区间 |
| G3-a | 句长中位数 | A（advisory） | 11–27（采样描述范围） | 题材敏感；不用于区分签约结果 |
| G3-b | 对话占比 | A（advisory） | 0.05–0.46（观察范围） | 未证明有质量或签约区分力 |
| G3-c | 连续短句链 | A（advisory） | ≤7（提示值） | 结合上下文人工复核 |
| G6-a | 单章字数 | A（advisory） | <1500 提醒 | 仅提示检查可能截断；不是平台阈值，不阻断复核或投稿准备 |
| G8 | 因果显式度 | A（advisory） | 提示值见 `gates.json` | 词频不等于因果清晰度；检查正文语境 |
| G9 | 叙述动作词密度 | A（advisory） | 提示值见 `gates.json` | 词表敏感；只用于定位文本供人工查看 |
| G11 | 问句密度 | A（advisory） | 提示值见 `gates.json` | 问句数量不代表人物心理质量 |
| G9-b | 动作链长 | A（advisory） | ≤7 | 探索性统计提示；不作质量标准 |

以上 9 项与 `gates.json` 的 gates[] 一一对应；统计项全部 advisory。

## 事实层（fact_layer，B 级阻断）

| ID | 名称 | 级别 | 说明 |
|---|---|---|---|
| F1 | 字数断言 | B | 「X个字」与实际长度不符即阻断 |
| F2 | 违禁标点 | B | 台账 forbidden_punct 显式声明才启用 |
| F3 | 日期链 | B | 相对时间换算与台账断言比对 |
| F4 | 数值一致 | B | value 声明校验 + countdown 跨章算术 |
| F5 | 人名连续性 | A | 提示 |
| F6 | 段落重复 | A | 提示 |

事实层由 `platforms/_core/tools/fact_gate.py` 执行（与 gate_runner 分离的调用形态：位置参数为正文目录）。契约：exit 0 = 非阻断（pass/advisory/unverified）、1 = blocked、2 = 配置错误；**unverified 的 rc 与 pass 相同，判定必须读 --json 的 status**。项目台账：`<书>/追踪/_fact-assertions.json`。

**边界**：脚本只能报告内部文本信号。跨平台对照来自被纵横驳回的作品，不是七猫拒稿样本；本地唯一的七猫拒稿样本是《顶职》（1 本），按书算独立单元仍不足以检验签约区分力，这 9 项的配对检验见下文「判别力闭环」——现行区间在该拒稿样本上命中率 0.0，签约侧 `dialog_ratio` 误杀率 0.071。开篇、主线、AI 相关文本信号等均需引用正文并由人工复核。

**运行**：

```bash
python ../_core/tools/gate_runner.py --platform "F:\小说\platforms\qimao" 正文/第001章_*.md
```

gate_runner 的运行结果只表示统计层内部文本提示（全部 advisory）。可单独运行 fact_gate，或用 `tools/qimao-chapter-check.py --project <书目录> --chapter N --genre shuangwen --json` 统一查看 storyctl、gate_runner 与 fact_gate；事实层 `unverified`、工具错误及不完整判定不得当作完成复核。任何结果都不得解释为平台通过或拒稿。

**不可脚本化的部分**（编辑复核提示，见 `03_评分卡.md`）：
可抽看开篇约 200/600/6000 字、前三章情节变化、场景切换、过渡、文本连贯性和主线推进。这些切片与检查项不是平台门槛；短切片和有限样本不足以代表全篇，需结合上下文判断。

---

> **样本状态（2026-11-08 作者确认）**：《顶职》已被放弃，**只作失败样本**参与判别力校准与复盘；不继续撰写、不提改稿建议、不重投。样本登记与账本已标 `status=abandoned`。

## 判别力闭环（验证层）

这一节不在 H1–H5 之内，而是决定 H1/H3 的数字能被用到什么程度：H1、H3 的区间和提示值都只描述签约样本，从来没有回答「这些指标能不能把签约稿和拒稿稿分开」。判别力闭环就是这条验证——用本地登记的配对样本（签约 vs 真实拒稿）对每个指标做一次分布检验，检验结论决定该指标的合法用法。

**工具与报告**：`platforms/_core/tools/discrimination.py`（配对签约/拒稿判别力验证器，`--selftest` 通过）。输出 `harness/discrimination-report.json`：逐章原始值全部落盘，可手工复算；重跑同一命令的报告逐字节一致（2026-11-05 验证）。**独立单元是「书」**——同一本书的章节彼此相关，不能按章数充当独立样本。

```bash
python ../_core/tools/discrimination.py --platform qimao
```

**判定阶梯**（每个指标只能停在其中一档，向上需要下一档条件全部满足）：

| 档位 | 含义 | 该档允许的用法 |
|---|---|---|
| `NOT_COMPUTABLE_NO_SAMPLES` | 某一侧样本为 0，无法计算 | 无——该指标不进入任何定位、目标或参考表述（不禁止工具输出原始实测值） |
| `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` | 拒稿书 < 3 或签约书 < 6，独立单元数不足 | 只作定位线索，数字仅供观察 |
| `NO_SEPARATION` | 样本数够但分离未达标（下述三条任一），**或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点** | 只作定位线索 |
| `SAMPLES_PASSED_PENDING_LEDGER` | **方向无关的分离强度** max(AUC, 1−AUC) ≥ 0.8，其按书聚类 bootstrap 置信区间的分离下界 max(ci.p025, 1−ci.p975) > 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 FPR≤10% 且 TPR≥80% 的操作点 | 仍需 `platforms/_core/data/submission-outcomes.json` 账本回校 + 人工确认，之后才可作改稿目标 |

门槛写在该工具的 `promotion_criteria`（同时抄进报告同名字段），不在 `gates.json` 里；本工具不改 `gates.json` 的任何键。

**七猫现状**（报告计算于 2026-11-05）：正面 42 章 / 14 本（七猫榜单样本（签约状态为推断，未复核），仅开篇 ch1–3）；负面 9 章 / 1 本（《顶职》，2026-10-28 七猫退稿，编辑理由原文「综合质量一般、故事的叙述较为平淡」）。**全部 21 项（9 项闸门指标 + 12 项探针指标（含 6 项开篇钩子））verdict 均为 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`**。

**命中率 0.0**：现行 9 道闸门在唯一真实拒稿样本上的命中率是 **0.0**——《顶职》9 章对 G2-a…G9-b 全部 `pass`，一道都没触发。也就是说这批区间能描述签约样本，但目前识别不出一份已被编辑判为「叙述平淡」的稿子。同一批区间在签约侧并非零误杀：`dialog_ratio` 误杀率 0.071，`action_chain_max` 0.024。

**两个方向性观察（都不构成结论）**：
- `emotion_intensity_percent`（对话中含「！」/「？」的占比）方向与「平淡」反馈一致：P(拒稿>签约)=0.013，按书置换 p=0.0665。**开篇对齐子集**（负例只取第 1–3 章，与正例位置对齐）复算为 P=0.016、p=0.075——两套都远未达门槛，verdict 不变。一本拒稿样本不足以验证，只能说这个方向值得继续攒样本。
- `narration_action_density` 方向相反：P(拒稿>签约)=0.966，被拒稿的动作词密度反而更高。词频指标不等于情绪锋利——把这类指标当改稿目标，可能把稿子推向与编辑反馈相反的方向。

**位置不齐的影响**：正例只有开篇 ch1–3，负例是 ch1–9 全书，因此报告另算一份 `opening_matched_subset`（负例只取第 1–3 章）。位置对齐后变化最大的两项：`causal_per_1000` AUC 0.423→0.817、`dialog_ratio` AUC 0.569→0.413。**凡引用分布数字处都必须说明用的是哪一套**（全量 or 开篇对齐），不得只挑有利的一套。

**`gates.json` 的 `critical_finding` 已过期（点名说明）**：该字段仍写「no Qimao rejected-work sample / cannot test Qimao signing discrimination」。这一前提已被 2026-11-05 的登记部分推翻——现在有 1 本真实拒稿负例（《顶职》），检验也已执行，结论是 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（样本不足），不是「无法检验」。该字段按接口契约冻结未改；引用时以 `harness/discrimination-report.json` 与本节为准。

**核心不变式**：

> 凡 `discrimination-report.json` 中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（且未经 `submission-outcomes.json` 账本回校 + 人工确认）的指标，只许作定位线索，禁止写进改稿目标、合格线或达标值。**当前七猫没有任何指标达到该等级，因此没有任何指标可以进入改稿目标。**
>
> 报告覆盖面 = `gates.json` 登记的闸门 + `discrimination.py` 的 `PROBE_METRICS` 探针；**其它工具输出过、但未出现在 `discrimination-report.json` 里的统计量同样不得进入改稿目标。**

**「接近签约稿」的内部标准**：本 harness 的产出内部标准 = 已通过判别力验证的指标集合全部达标 + 人工语义复核（该集合当前为空，见 goals-registry；未验证指标只许作定位线索，不得作为达标要求）；该集合的唯一事实源是 `platforms/_core/data/goals-registry.json`（当前 eligible 集合为空，以下两句是其派生事实，不是独立口径）。当前该指标集合为空，因此内部标准处于**未定义（等待样本扩充）**状态，实际可依赖的只剩后半句：人工语义复核。这也是 H4 不做自动改写、`fluency-reviewer` 以正文证据为准的原因。

**事实层不在这套验证范围内**：`fact_gate` 的 F1–F4 是确定性一致性检查（字数断言、日期链、数值一致、违禁标点），验证方式是 fixture 正负例自测（`python ../_core/tools/fact_gate.py --selftest`，当前通过），不是分布判别。分布阶梯的 verdict 不改变 fact_gate 的 B 级阻断地位，事实层也不因「未通过判别力验证」而降级或升格。

**每次真实投稿结果出来后**（`platforms/_core/data/submission-outcomes.json` → `recalibration_protocol` 的摘要）：

1. 先把该次结果登记进 `submission-outcomes.json`（结果 + 编辑理由原文，不凭记忆改写）；
2. 更新 `platforms/_core/data/samples.json` 对应平台的 positive/negative group；
3. 重跑 `python ../_core/tools/discrimination.py --platform qimao`；
4. 指标达到 `SAMPLES_PASSED_PENDING_LEDGER` 后，还须用账本对历史真实投稿结果回校并通过人工确认，才能写进改稿目标；
5. 已选定目标之后，每出现新 outcome 都回测一次：出现误杀或漏检即把该指标降回 `UNVERIFIED`，并在报告 reason 中记录原因。

---

## H4 · 按需文本修改

对有具体正文依据且作者认可的问题，可修改相关段落并结合上下文复核。脚本提示本身不要求修改，也不构成阻断；是否改写、扩写或调整结构由问题范围和作者意图决定。**改稿目标不得引用未通过判别力验证的指标**（见上文「判别力闭环」的核心不变式）：这类数字只能用来定位到某段文本，不能写成「改到某值以上」。

---

## H5 · 台账

可复用 story 系的 `追踪/_tracking-state.json` 记录写作状态。
可在投稿准备时人工盘点伏笔铺设与回收情况，作为叙事连贯性提示；不设置固定比例或告警线。这是编辑建议，不是七猫官方要求。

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
python tools/qimao-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json

# 多章一起看漂移
python ../_core/tools/style_probe.py <书目录>/正文/第001章_xxx.md <书目录>/正文/第002章_xxx.md

# 配置与插件完整性（平台根 cwd）
python -c "import json,os;d=json.load(open('plugin.json',encoding='utf-8'));print(len(d['agents']),all(os.path.isfile(a['path']) for a in d['agents']))"

# 判别力报告重算（语料或 gates 变更后）+ 工具自检
python ../_core/tools/discrimination.py --platform qimao
python ../_core/tools/discrimination.py --selftest
```

## 已知缺口

1. H1 外部参照样本有限，指标只能作为暂定提示
2. 场景目标与拍数需人工结合文本判断
3. AI 检测信号不能判断作者身份，需人工复核文本
4. 伏笔铺设与回收属于定性阅读事项
5. 判别力验证的拒稿侧只有 1 本《顶职》，21 项指标全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`，因此「接近签约稿」的内部标准处于未定义（等待样本扩充）状态；补齐方式是每次真实投稿后登记 outcome、更新 samples.json 并重跑 `discrimination.py`，而不是调高现有区间的置信度
