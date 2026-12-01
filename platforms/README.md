# platforms — 多平台写作与投稿工作区

> 建立：2026-10-23 ｜ 审计修订：2026-10-26
> 目的：番茄、七猫/奇妙、纵横三个平台的**投稿方案、写作方案、评分卡、语料、工具**物理隔离，互不污染。

---

## 一、目录约定

```
F:\小说\platforms\
├── README.md          ← 本文件：隔离规则
├── _core\             ← 共享内核（只读，不属任何平台）
│   ├── VERSION
│   ├── tools\         style_probe / clarity_probe / clarity_org_probe
│   │                  gate_runner / fact_gate / chapter_check / mood_probe / check_payoff
│   │                  discrimination / criteria_check / opening_probe / gate_forensics
│   │                  agent_calibration / goals_registry / goal_guard / recalibrate
│   │                  adapter_guard / isolation_guard / selftests + test_*.py 回归
│   ├── data\          samples / submission-outcomes / criteria-library / agent-review-log
│   │                  goals-registry（唯一事实源，机器生成）/ goals-approvals（人工所有）
│   │                  goal-guard-baseline / integrity-manifest
│   └── schema\        方案文档的统一结构
├── fanqie\            ← 番茄仓库（完整：plugin + 5 Agent + Skill + Workflow）
│   ├── plugin.json    插件清单（skills / agents / commands）
│   ├── 01_投稿方案.md  02_写作方案.md  03_评分卡.md
│   ├── harness\       HARNESS.md · gates.json · style-anchor.json
│   │                  + 三份验证报告（discrimination / criteria-calibration / agent-calibration）
│   ├── workflow\      WORKFLOW.md（W0–W8）
│   ├── agents\        5 个平台专属 Agent
│   ├── skills\        fanqie-write（SKILL.md）
│   ├── config\        thresholds.json
│   ├── tools\         fanqie-chapter-check.py（三段式章节复核入口）
│   └── corpus\        该平台语料（只增不改）
├── qimao\             ← 七猫/奇妙仓库（完整：plugin + 5 Agent + Skill + Workflow）
│   ├── tools\         fetch_positive.py + qimao-chapter-check.py（三段式章节复核入口）
│   └── …              其余结构同 fanqie
└── zongheng\          ← 纵横仓库（完整：plugin + 5 Agent + Skill + Workflow）
    ├── plugin.json    插件清单
    ├── 01_投稿方案.md  02_写作方案.md  03_评分卡.md
    ├── harness\       HARNESS.md · gates.json · style-anchor.json · genre-baselines.json
    │                  + 三份验证报告（discrimination / criteria-calibration / agent-calibration）
    ├── workflow\      WORKFLOW.md（W0–W8）
    ├── agents\        5 个平台 agent 提示词文档（非已注册 subagent：无运行时加载器，由模型按路径打开；含纵横专属 pacing-architect / continuity-reviewer）
    ├── skills\        zongheng-write（SKILL.md）
    ├── config\        thresholds.json
    └── tools\         fetch_positive.py + zongheng-chapter-check.py（三段式章节复核入口）
```

三平台现已同构（含技能注册）。三平台均有可选的单章统一复核入口；这不改变各自统计配置和使用边界。纵横仍有两处实质不同，不要按番茄/七猫的直觉套用：

> 归档注记（2026-11-06）：原 `platforms/agents/` 下 9 个无不变式、未被任何注册表引用的旧同名副本
> 已移入 `F:\小说\_backup\orphan_agents_20261106\`（含 README 说明）；权威 agent 只在各平台 `agents/`。

1. **统计层只报数不判定**：`harness/gates.json` 为 `execution_mode: "metrics_only"`，
   `gate_runner` 输出 `METRICS` 状态与各项实测值，**没有 PASS/WARN/BLOCK**。纵横语料零反例、语料外仅登记 1 本拒稿稿——未达判别门槛，任何阈值都会是拍脑袋。
2. **W3–W4 / W7 是纵横专属 Agent**：`pacing-architect`（节奏与卷结构）、`continuity-reviewer`（连续性与设定一致性），
   不对应番茄的钩子/留存诊断，也不对应七猫的场景卡/流畅度审查。

---

## 二、三条硬规则

**R1 · 平台之间不得互相依赖，但允许「对照提醒」。**

禁止：
- 任何 `../fanqie/`、`../qimao/`、`../zongheng/` 的**路径引用**（读对方的数据、配置、语料）
- 用对方的阈值当自己的阈值
- 共用一份 `thresholds.json`

允许（但必须显式标注）：
- 一句"不要套用对方的 X"式的**防错提醒**
- 在「与对方差异」小节里做对比表

理由：三平台的读者行为、审稿机制、数据指标并不同。**混用会把不同优化目标搅在一起**——但完全不提对方，反而容易在实操时误用。

**R2 · 平台只读 `_core`，不改 `_core`。**
平台差异一律通过 `config/thresholds.json` 表达，不允许 fork 内核代码。
例外：`_core` 的**确定性 bug**（如指标未进输出白名单、配置字段未被读取）可直接修，
但**不得借修改内核新增阈值、加 B 级闸门或改变平台判定语义**。修内核须同步跑三平台回归。
理由：`banned-words.md` 5 份副本、`check-ai-patterns.js` 4 份副本 md5 全同——复制式分发必然漂移，这是本机已验证的教训。

**R3 · 语料只增不改。**
`corpus/` 里的抓取稿保持原样，清洗与提炼结果写到 `03_评分卡.md` 或 `config/`。
理由：语料是证据，改了就无法回溯某条规则出自哪篇。

---

## 三、`_core` 的边界

**属于 `_core`**（与平台无关，任何平台都该满足）：
- 段落密度、句长分布、对话占比、「的」密度、文言词密度 → `style_probe.py`
- 指代距离、短句链、信息密度 → `clarity_probe.py`
- 因果词、问句、动作链等组织指标 → `clarity_org_probe.py`
- 配置驱动的统计比较 → `gate_runner.py`

**不属于 `_core`**（各平台写在自己仓库）：
- 签约字数门槛、申请次数、审核时长
- 数据指标（番茄的完读/追读是发布后平台数据）
- 稿费与全勤规则
- 题材收稿范围
- 开篇切片位置（属各平台 advisory 提示，不是红线）

> **审计注记（2026-10-26）**：本节曾写"七猫 2 万 / 纵横 1 万 / 番茄 2 万"和"开篇字数红线（七猫前 200 字，番茄 300 字）"。
> 这些数字来源不一、未经当前后台核验，且"红线"定性已被撤销，故删除。三平台的当前资格一律以作品作者后台为准。

---

## 四、为什么不是"完全隔离多份工具"

完全隔离 = 每个平台复制一份工具。这正是我们在技能链里发现并要修的病：
`check-ai-patterns.js` 在 4 个技能下 md5 完全相同（`3d54756e…`），改一处要改四处，而要求同步的脚本 `check-shared-files.sh` 根本不存在。

所以：**代码共享一份，配置隔离三份**。隔离发生在"数据与决策"层，不在"实现"层。

如果将来确实需要平台专属工具，放进 `<平台>/tools/`，**不要**回写到 `_core`。

---

## 五、版本与验收

`_core/VERSION` 记录内核版本。平台仓库的 `README.md` 里写自己依赖的版本号。

内核改动后，**三个平台**都要重跑一次可运行性检查（见各自 README 的"验收"节）。
验收只证明工具能读取正文并输出统计；它不验证平台门槛、质量判定或签约结果。

---

## 六、技能注册状态

各平台的 `skills/<name>/SKILL.md` 是**仓库副本**（相对路径、供仓库内引用）。
要在聊天中调用，另有一份**注册适配层**在 `~\.workbuddy-ai\skills\`（绝对路径、不复制规则细节）。

| 平台 | 注册名 | 管什么 | 与谁分界 |
|---|---|---|---|
| 番茄 | `fanqie-write` | W0–W8 写作与投稿准备 | 选站/签约资格 → `webnovel-platform-advisor`；通用写作 → `story-long-write` |
| 七猫/奇妙 | `qimao-write` | W0–W8 写作（场景卡/正文/流畅度） | 签约准备与退稿 → `qimao-signing-advisor` |
| 七猫/奇妙 | `qimao-signing-advisor` | 签约准备、投稿文书、退稿复盘 | 写作流程 → `qimao-write` |
| 纵横 | `zongheng-write` | W0–W8 写作与投稿准备 | 选站/签约资格 → `webnovel-platform-advisor` |
| 跨平台 | `webnovel-platform-advisor` | 选站、政策核验、退稿分析、跨平台比较 | 具体写作各归其 write 技能 |

**两处必须同文的只有 `name` 与 `description`**（决定触发路由）；`harness`/`workflow`/`source_repo` 本就不同（适配层用绝对路径，仓库副本用相对路径）。改描述须两处同改并递增 `version`，否则会出现两套触发行为。

路径与 description 的一致性由守护测试强制，不靠人工约定：

```bash
python "F:\小说\platforms\_core\tools\adapter_guard.py"   # 退出码 0=通过，1=有失效路径或描述漂移
```

它检查两件事：① 适配层里每条 `F:\小说\...` 绝对路径是否仍然存在（仓库搬家会静默失效）；② 适配层与仓库副本的 `description` 是否仍同文。已用 Prove-It 验证：故意改坏一条路径 → FAIL，故意改坏 description → FAIL，恢复 → PASS。

注册层只放流程与绝对路径；规则细节以仓库副本为准，避免双份漂移。
