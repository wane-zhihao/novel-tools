# _core — 共享内核

> 版本：0.1.0 ｜ 建立：2026-10-23
> **只读**：平台仓库不得修改本目录，平台差异一律写进各自的 `config/thresholds.json`。

## 为什么存在

完全隔离 = 每个平台复制一份工具。这正是本机技能链已经踩过的坑：
`check-ai-patterns.js` 在 4 个技能下 md5 完全相同（`3d54756e…`），
要求同步的 `check-shared-files.sh` 根本不存在。

所以：**代码共享一份，配置隔离三份。**

## tools/

| 工具 | 作用 | 输入 | 输出 |
|---|---|---|---|
| `style_probe.py` | 文风指纹：段长、句长分布、的密度、文言词、对话比、标点偏好 | 1..N 个 .md | 对比表 + JSON |
| `clarity_probe.py` | 清晰度：段/千字、句长 p50/p90、短句链、对话归属距离、信息密度 | 1..N 个 .md | 对比表 + JSON |
| `clarity_org_probe.py` | 信息组织：因果词、问句、动作链、数字密度 | 1..N 个 .md | 对比表 + JSON |
| `gate_runner.py` | 按 `<平台>/harness/gates.json` 逐项比较，输出 PASS/WARN/BLOCK | 平台目录 + .md | 文本表或 `--json` |
| `calibrate.py` | 历史校准脚本：从样本算区间与响应率 | 平台目录 + 样本 | JSON 报告 |
| `discrimination.py` | **配对判别力验证**：用「签约正例 / 真实拒稿反例」算现行区间的误杀率与命中率、按**书**聚类的 AUC 置信区间与标签置换检验、候选操作点，并按判定阶梯给结论（独立单元=书，同书章节相关；见下节） | 平台目录 + `data/samples.json` | `--selftest`；`<平台>/harness/discrimination-report.json`（逐章原始值全落盘，重跑逐字节一致、可手工复算） |
| `opening_probe.py` | 开篇钩子探针（2026-11-06 新增）：主角名/事件出现位置、首句动作、开篇对话占比、纯铺垫连句数——对应检索到的编辑拒稿高频维度「黄金三章」；已并入 discrimination 报告的 12 项探针 | 正文目录 | `--selftest`（钩子/铺垫正负例）；`--json` |
| `gate_forensics.py` | 闸门取证（2026-11-06 新增）：现行闸门在配对样本上的误杀/命中现值，以及「强行 100% 命中该拒稿本所需的阈值与代价」——防止把调阈值识别单本当成修闸门（过拟合检测） | 平台目录（读其 discrimination-report） | `--selftest` |
| `criteria_check.py` | **编辑公开标准的量化审计**（2026-11-06 新增）：执行 `data/criteria-library.json`——把编辑/官方课程原文里的评判标准分三类落地：hard_format（引用即依据，可阻断）、external_norm（先算签约语料必要符合率，<80% 自动降级 OBSERVATION）、statistical_candidate（只报分布，禁出 PASS/FAIL）。今天就能量化的两件事：规则的外部出处引用 + 各平台签约语料（qimao/zongheng 各 14 本，fanqie 0 本）的必要符合率。**平台隔离**：标准须显式标注 platform，缺失/为 null 的不自动套用（防跨平台借用编辑口径） | `--platform <p> [--out <路径>]` 校准；`--manuscript <书目录> [--title]` 投稿前检查 | `<平台>/harness/criteria-calibration-report.json`；`--selftest` |
| `agent_calibration.py` | **agent 复核的配对校准**（goal 第三腿，2026-11-06 新增）：把注册 agent 复核输出对照签约/拒稿样本算复核级命中率与误杀率（独立单元=书）；provenance 分层——`platform_agent` 才可进 eligible 路径，`pipeline_historical`（_pipeline 历史 judge 产物）永只作结构参考；账本一致性需人工确认可绝不为假 | `--platform <p>|all`；`--seed-pipeline <dir> --platform <p> --book <书名>`（幂等导入） | `<平台>/harness/agent-calibration-report.json`；`--selftest` |
| `goals_registry.py` | **唯一事实源注册表**：合并三份判别力报告 + 标准审计 + agent 校准 + 投稿账本 + 人工批准文件，纯函数派生 `goals-registry.json`；eligible 判定式=过阶梯∧LOBO 泛化∧账本一致∧人工批准（脚本永不置真批准）；被批准但未过关卡者自动进 demotions | 无参生成；`--selftest` | `data/goals-registry.json`（逐字节确定） |
| `goal_guard.py` | 「未验证指标不得进入改稿目标」的**机器强制**：扫描平台文档中「受管名称+达标/合格线/签约水平措辞」且行内无**强否定式**豁免语义（只许作定位线索/禁止写进/verdict≠/降级/唯一事实源…）的行。豁免词表刻意收紧——早期版本「行内任意位置出现任一豁免词即整行豁免」实测可被「（详见 verdict 一栏）」夹带消解，现已封堵；基线冻结、只报告不改写；新违规 rc=1 | `--baseline` 重建基线；`--selftest` | `data/goal-guard-report.json` |
| `recalibrate.py` | **recalibration_protocol 五步的单命令执行端**：schema 校验→判别力×3→criteria×3→agent 校准×3→注册表→goal_guard→discover+12 selftest→integrity（works/gates/WorkBuddy 引用清单运行前后一致，否则失败）；`--dry-run` 不写仓库文件 | `python recalibrate.py` | 控制台步骤表 + `data/integrity-manifest.json`（`--snapshot-integrity` 人工重登记） |
| `selftest.py` | 历史回归脚本（**已失效**，见下） | 平台目录 + 负例 | 文本结果 |

### `selftest.py` 的当前状态

该脚本按"正例不得 BLOCK / 负例必须 BLOCK"设计，但：

1. 三个平台现均为全 advisory、阻断数 0，因此**没有任何负例会被 BLOCK**；
2. 不传 `--neg` 时它仍打印"✅ 全部通过"，容易把空转误读为质量已验证；
3. 七猫的可用负例实际是纵横驳回文本，不是七猫拒稿样本。

**结论**：不要把 `selftest.py` 的绿色结果当作质量保证或投稿条件。它只适合做"指标能算出来"的冒烟检查。

## 判别力闭环：`discrimination.py` + `data/`

2026-11-05 起，`gates.json` 登记的闸门与 `discrimination.py` 的 `PROBE_METRICS` 探针都必须用
本地配对的**签约正例 / 真实退稿反例**验证判别力，不再靠"区间看起来合理"。工具只负责计算和落盘，
结论一律由判定阶梯给出。**报告覆盖面之外**——工具输出过、但没出现在 discrimination-report.json
的任何统计量（如纵横 metrics_only 打印的 action_density、number_per_1000、multi_actor_sent_ratio
观察值）——同样只许作定位线索，不得进入改稿目标。

- **独立单元 = 书，不是章**：同一本书的各章统计相关，42 章不等于 42 个样本。
- **报告可复算**：逐章原始值全部写进 JSON，报告里任何比例都能手工复算；同一命令重跑，报告逐字节一致。
- **重算命令**（仓库根下执行，`--out` 可另存）：
  `python platforms/_core/tools/discrimination.py --platform qimao|zongheng|fanqie`
  默认写 `platforms/<平台>/harness/discrimination-report.json`。
- ⚠ 用正常 `python` 跑，**不要用 `python -I`**：隔离模式下探针模块的动态 import 失败，每章打一条
  `[WARN] 指标计算失败 … ModuleNotFoundError`，退出码仍是 0，但 counts 全 0、报告退化成
  `NOT_COMPUTABLE_NO_SAMPLES`。看到这一档先查 import，别当成"样本没了"。

### 判定阶梯（顺序执行，永不越级）

| 档位 | 触发条件 | 允许的用途 |
|---|---|---|
| `NOT_COMPUTABLE_NO_SAMPLES` | 任一侧没有章节样本 | 无——该指标不进入任何定位、目标或参考表述（不禁止工具输出原始实测值） |
| `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` | 拒稿书 < 3 或签约书 < 6 | 只作定位线索 |
| `NO_SEPARATION` | 样本够但：分离未达标（下述三条任一），**或虽有分离但没有 FPR ≤ 10% 且 TPR ≥ 80% 的可用操作点** | 只作定位线索 |
| `SAMPLES_PASSED_PENDING_LEDGER` | **方向无关的分离强度** max(AUC, 1−AUC) ≥ 0.8，其按书聚类 bootstrap 置信区间的分离下界 max(ci.p025, 1−ci.p975) > 0.5（反向指标同样算分离），按书标签置换 p < 0.05，且存在 FPR ≤ 10%、TPR ≥ 80% 的操作点 | 仍只是**候选**，还不是目标 |

**升级阶梯的最后一跳不在工具里。** `SAMPLES_PASSED_PENDING_LEDGER` 只代表"样本侧通过"：
要成为改稿目标，还须用 `data/submission-outcomes.json` 账本里的**历史投稿结果回校**
（该指标在同一批真实拒稿本上方向一致）**+ 人工确认**。此后每来一条新 outcome 都要回测，
出现反例误杀/漏检即把指标降回 `UNVERIFIED`。

**当前三平台无一达标**（以落盘报告与其 `inputs_fingerprint` 为准）：qimao 21 项（9 闸门 + 12 探针）、zongheng 17 项
全部停在 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（拒稿侧各只有 1 本），fanqie 因 0 正 0 负全部
`NOT_COMPUTABLE_NO_SAMPLES`。agent 复核腿（2026-11-06 起）：现行 fluency-reviewer 已有 2 条真配对复核
（拒稿本《顶职》flagged、签约本桃花劫 pass），停在 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`（复核书数 1/1）
且账本一致性为 `PENDING_HUMAN_ALIGNMENT`（agent 自评对齐「平淡」，未经人工确认不算）；`_pipeline` 历史
判定 5 条永远只记 `STRUCTURAL_REFERENCE_ONLY`。也就是说：现在没有任何统计指标或复核项有资格写进改稿目标
或合格线——唯一事实源是 `data/goals-registry.json`（当前 eligible=0 条），文档不得各自声明「空集/未定义」。

### `data/` 登记的九个文件

| 文件 | 作用 |
|---|---|
| `platforms/_core/data/samples.json` | 配对样本登记：各平台 `positive_groups` / `negative_groups` 的目录、题材、位置段、本数与出处。**路径一律相对仓库根**（`F:/小说`）。负例必须是**真实退稿/驳回作品**——不合成、不跨平台借用（纵横驳回稿不得充当七猫负例）。正例目前只有开篇 ch1–3，中盘无代表。 |
| `platforms/_core/data/submission-outcomes.json` | 投稿结果账本：每条真实投稿 outcome（作品、平台、结果、编辑理由**逐字**、理由粒度、样本路径），末尾 `recalibration_protocol` 五步 —— 拿结果 → 拒稿正文入库并更新 samples.json → 重跑 `discrimination.py` → 达到 `SAMPLES_PASSED_PENDING_LEDGER` 且历史 outcome 回校一致 → **人工确认**后才写进改稿目标；已入选目标之后每次新 outcome 回测（执行端=`recalibrate.py`）。 |
| `platforms/_core/data/criteria-library.json` | 编辑公开标准库：每条带原文引用与出处文件；三类分治 + honesty_rules + `editor_reason_taxonomy`（拒稿理由→标准/指标簇映射，agent 校准与注册表共用）。 |
| `platforms/_core/data/agent-review-log.json` | 复核日志：注册 agent 复核与 `_pipeline` 历史判定的统一落盘（provenance 分层、幂等 review_id）。 |
| `platforms/_core/data/goals-registry.json` | **已验证目标唯一事实源**（机器生成，勿手改）：全部受管条目的 verdict/LOBO/账本/批准/eligible 与降级记录。 |
| `platforms/_core/data/goals-approvals.json` | 人工批准文件（人所有，脚本只读）：只有这里批准的条目才可能 eligible。 |
| `platforms/_core/data/goal-guard-baseline.json` | goal_guard 基线：现存候选冻结，防存量淹没增量；文档整改后由人 `--baseline` 重建。 |

新结果进来时先记账本、再更新 samples.json、最后重跑报告；顺序反了就会算出无法解释的判别力。

### 事实层不走分布判别

`fact_gate.py`（F1–F6）是**确定性**一致性检查，验证方式是 fixture 正负例自测：
`python platforms/_core/tools/fact_gate.py --selftest`。它没有分布可言，因此不进
`discrimination.py` 的指标表，报告的 `scope_note` 也明确把它排除在外。
别把这两种验证方式混着引用：分布档位不适用于 fact_gate，fixture 通过也不构成判别力证据。

### 观察数字（只作后续扩充的基线，不作结论）

qimao 配对：正 42 章 / 14 本（各书开篇 ch1–3）vs 反 9 章 / 1 本（《顶职》，2026-10-28 七猫退稿，
理由原文「综合质量一般、故事的叙述较为平淡」）。

- 现行 9 道闸门在这唯一一本真实拒稿稿上**命中率 0.0**——9 章全部通过闸门。闸门"通过"不等于能识别退稿。
- `dialog_ratio` 现行区间在正例侧误杀率 0.071。
- `emotion_intensity_percent`（带 !/？ 的对话句占全部对话句的比例）方向与"平淡"反馈一致：
  P(反>正) = 0.013、按书置换 p = 0.0665——单本拒稿，不足以验证。
- `narration_action_density` 方向相反：P(反>正) = 0.966，拒稿稿的动作词密度更高。词频指标 ≠ 情绪锋利。

**「让闸门命中这一本」的代价核算**（`gate_forensics.py`，2026-11-06）：把阈值收到恰好排除《顶职》全部 9 章，各闸门要误杀的签约样本比例——
G2-a 段密度 73.8%、G3-a 句长 71.4%、G3-b 对话占比 85.7%、G3-c 短句链 61.9%、G6-a 字数 97.6%、
G8 因果 83.3%、G11 问句 73.8%、G9-b 动作链 83.3%；只有 G9 叙述动作密度代价小（11.9%），
但那是「拒稿稿动作词更多」这个反直觉方向。**结论：在 n=1 本拒稿上不存在「既命中又不误杀」的阈值——
收窄现有区间不是修闸门，是把样本背下来。** 真正可做的（已做）：把测不到的维度补出来。

**补的维度——开篇钩子**（`opening_probe.py`，联网检索的编辑拒稿口径：前 300 字要有主角名、
前 500 字要有事件，占新人拒稿主因）：实测《顶职》9/9 章 300 字内有主角名、4/9 章 500 字内有事件，
与签约开篇同级——**「开篇没钩子」对《顶职》不成立**，编辑说的「平淡」不在开篇结构上。
六个开篇指标已并入 discrimination 报告，verdict 同样 `UNVERIFIED`（AUC 0.32–0.69，无一有分离）。
这是本轮最有信息量的负结果：排除了一个候选根因。

zongheng：正 42 章 / 14 本 vs 反 4 章 / 1 本（《重回七九年》被纵横驳回，理由原文已入账本）；
统计层 `execution_mode = metrics_only`，现行配置没有区间判定可回放，只算得出分布分离度与候选阈值。

fanqie：正 0 负 0（本地语料全是教学文章，没有签约正文，也没有拒稿正文）→ 全部无法计算。

### 不等样本的量化：criteria 库 + LOBO 书本级泛化（2026-11-06）

「攒够拒稿书才能验证」只卡住**区分力**这一件事。今天就能量化的还有三件，已全部落地：

1. **规则的外部出处**：编辑/官方课程原文即判据来源（本地 600 篇教学语料 + 联网检索），
   逐条引用进 `data/criteria-library.json`——判据不再是「区间看起来合理」，而是「编辑 X 原文说 Y」。
2. **必要性审计**：每条 external_norm 在全部签约书（qimao 14 本、zongheng 14 本）上算符合率；
   **<80% 自动降级 OBSERVATION**——编辑口径若在签约样本上都不成立为必要条件，谁也不能拿它当合格线。
   这是可复算的、不依赖拒稿样本的量化结论。
3. **区间泛化性（LOBO）**：`discrimination.py` 对每道闸门做「留一书本重推导 p05–p95」——
   阈值只在被检书之外选择，测现行区间的跨书误杀漂移；报告字段 `lobo_range_stability`。
   阈值选点同口径的拒稿侧泛化（`lobo.outer_hit_rate`）在每侧 ≥2 本前显式
   `NOT_COMPUTABLE_NEEDS_2_BOOKS_PER_SIDE`，不装算得出。

三类知识分治与 honesty_rules 全文见 `data/criteria-library.json`。

## 用法

```bash
python platforms/_core/tools/style_probe.py   <章节1.md> <章节2.md> ...
python platforms/_core/tools/clarity_probe.py <章节1.md> <章节2.md> ...
python platforms/_core/tools/clarity_org_probe.py <章节1.md> ...
python platforms/_core/tools/gate_runner.py --platform <平台目录> <章节.md>
python platforms/_core/tools/discrimination.py --platform qimao|zongheng|fanqie   # 判别力报告
python platforms/_core/tools/discrimination.py --selftest                        # 判定阶梯自检
```

## 回归入口（tools/ 下 test_*.py）

```bash
cd platforms/_core/tools
PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 python -m unittest discover -s . -p "test_*.py"
```

| 文件 | 锁住的行为 |
|---|---|
| `test_chapter_check_wrappers.py` | 三平台入口对 `--platform` / `--platform=` / 缺省三种形态的转发与默认值 |
| `test_chapter_check_describe.py` | `--describe` 缺 `--platform` 时返回用法错误（rc=2），不抛异常 |
| `test_check_payoff_contract.py` | `check_payoff --json` 负载形状与 `field_semantics` 每条路径可解析、旧键别名等值 |
| `test_discrimination.py` | `discrimination.py` 重跑逐字节一致（文件字节比对）、报告覆盖 gates.json 全部闸门 + 承诺的十二项探针（含开篇钩子 6 项）、命中/误杀率与 AUC 可从 chapter_values 手工复算、书数门槛以报告 `promotion_criteria`（写死承诺值 3/6）判阶梯不越级、inputs_fingerprint 存在且稳定 |
| `test_goal_guard.py` | goal_guard fixture 行为（违规必抓/豁免不误报/corpus 排除）+ 全仓扫描零新违规 + 受管名称与注册表同步 + agent 校准 provenance/批准不可伪造 + recalibrate 输入校验与 integrity 覆盖 |
| `test_goals_registry.py` | 注册表纯函数逐字节一致、当前 eligible=0、条目无时钟字段、三类平台计数锁定（27/18/17，agent 条目不锁） |

另：`chapter_check.py / fact_gate.py / mood_probe.py / check_payoff.py / isolation_guard.py / discrimination.py / criteria_check.py / opening_probe.py / gate_forensics.py / agent_calibration.py / goal_guard.py / goals_registry.py` 各自带 `--selftest`（正负例）。`gate_runner.py` 无独立 selftest，其行为由 `chapter_check.py --selftest` 与 `selftest.py` 冒烟覆盖。

**单命令全链**：`python recalibrate.py`（26 步，含以上全部 + integrity 自证）；干跑 `--dry-run` 不写仓库文件。

## 边界

**属于这里**（任何平台都该满足）：段落密度、句长分布、对话占比、指代距离、信息密度。

**不属于这里**（各平台写死）：签约字数门槛、数据指标、稿费全勤、题材范围、开篇字数红线。

## 待补（parked——与「指标验证优先于功能新增」冲突，goal 达成前不启动）

- `check-style-drift.py` —— 与 `style-anchor.json` 比对，输出 blocking 列表
- `emit-anchor` —— 从过稿样本生成锚（可加进 `style_probe.py` 的 `--emit-anchor`）
