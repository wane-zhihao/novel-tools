# 七猫中文网 / 奇妙小说网 · 写作与投稿研究

> 覆盖：七猫中文网 / 奇妙小说网。纵横和番茄为独立平台，使用各自目录与规则。
> 依赖内核：`../_core` v0.1.0（只读，不修改）
> 建立：2026-10-23

---

## 这个仓库是什么

七猫中文网/奇妙小说网的本地写作与投稿研究。纵横和番茄是独立平台，必须参考各自资料及当期官方规则。本仓库的 Skill/Agent 已注册到 WorkBuddy：写作流程走 `qimao-write`，签约准备与退稿复盘走 `qimao-signing-advisor`。

## 目录

| 文件 | 内容 |
|---|---|
| `01_投稿方案.md` | 七猫/奇妙投稿研究、证据边界、拒稿状态核验与作者决策清单 |
| `02_写作方案.md` | 七猫/奇妙写作研究与可选编辑提示，注明样本和平台规则边界 |
| `03_评分卡.md` | 投稿准备度自检；区分文本风险、内部 advisory 与后台政策核验 |
| `harness/HARNESS.md` | **Harness 五组件**（文风锚 / 上下文装配 / 文本与事实复核 / 定点改写 / 台账） |
| `harness/gates.json` | 内部文本探针；所有指标均为 advisory，不预测签约 |
| `harness/discrimination-report.json` | 判别力配对检验报告（签约 vs 真实拒稿，按书计独立单元）；每项指标的 verdict 与逐章原始值，决定该指标能否进入改稿目标 |
| `harness/criteria-calibration-report.json` | 编辑公开标准的量化审计报告（`criteria_check.py` + `platforms/_core/data/criteria-library.json`）：每条标准带编辑原文引用、14 本签约书的必要符合率、拒稿侧观察；必要符合率 <80% 自动降级 OBSERVATION |
| `harness/style-anchor.json` | 文风锚：有限样本描述区间与研究限制 |
| `workflow/WORKFLOW.md` | **W0–W8 九阶段**，每阶段输入/输出/闸门/失败处置 |
| `agents/` | 5 个 Agent：平台侦察 / 场景卡 / 写手 / 流畅度审查 / 投稿体检 |
| `skills/qimao-write/SKILL.md` | 技能入口，串起整条链 |
| `plugin.json` | 插件清单（skills / agents / commands / 依赖 / 已知缺口） |
| `config/thresholds.json` | 全部阈值 + 出处 + 时效标注 |
| `corpus/` | 七猫作家学院语料（只增不改） |
| `投稿包/` | 每次投稿的成品与回执 |

## 语料状态

| 项 | 值 |
|---|---|
| 来源 | `bbs.qimao.com/detail/{thread_id}`（登录态抓取，2026-10-23） |
| 篇数 | **329 篇**（抓取 329/329，零失败） |
| 正文合计 | **102.3 万字**，平均 3,109 字/篇 |
| 体量 | 2.8 MB |
| 清洗 | 已去导航/页码/等级徽章；脚本在 `F:\小说\_调研\clean_qimao.py` |
| 对比 | 列表接口只有约 200 字摘要，详情页全文差 **16 倍** |

**语料中可参考的材料：**

| 篇 | 字数 | 为什么重要 |
|---|---|---|
| `017__新人必看！什么样的稿子会被一眼拒` | 5,760 | 2024 编辑文章中的文本与投稿格式问题示例，不是当前完整规则清单 |
| `019__未签约或被拒过稿的作者一定要看` | 6,054 | 拒稿模板的本质分类 + 三个真实过稿案例 |
| `041__从0到1搭出一条能让读者持续追下去的剧情钩子` | 6,959 | 钩子的严格定义 |
| `001__那个男人又来了！审核小哥解读新版内容安全规范` | 7,719 | 内容安全红线 |
| `008__七猫签约上架全流程详解：直投 vs 内投` | — | 历史流程参考；当前资格和时限需后台确认 |

> **样本状态（2026-11-08 作者确认）**：《顶职》已被放弃，**只作失败样本**参与判别力校准与复盘；不继续撰写、不提改稿建议、不重投。样本登记与账本已标 `status=abandoned`。

## 这个仓库最重要的三条

1. **当前申请门槛、机会次数和拒稿后资格必须按具体作品后台核验。** 本地历史资料不代表现行统一规则。
2. 七猫官方编辑材料强调主线、情节连贯、人物动机、可读性和原创；字符数阈值及经验比例不是签约概率。
3. 本地统计全部为 advisory。历史对照稿件被纵横驳回，不是七猫拒稿样本，因此不能从这些数据推断七猫签约区分力。语义问题需依据正文人工判断，不能包装成签约预测。现已有 `harness/discrimination-report.json` 做配对检验（正面 42 章/14 本榜单开篇（签约未复核） vs 负面 9 章/1 本《顶职》真实退稿），结论是 21 项指标全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`：拒稿侧只有 1 本书，达不到判定阶梯要求的拒稿书 ≥3、签约书 ≥6，所以签约区分力至今仍是未验证项，而不是「已验证无效」。

## 已知局限

- `02_写作方案.md` 和 `harness/gates.json` 中的文风/信息组织统计来自少量本地样本；只作 advisory。样本不能证明过签预测能力，见已标明为历史记录的 `harness/校准报告.md`。
- 稿费、全勤、字数门槛、申请次数及审核时长均需在作者后台按当前作品状态复核；“七猫系”不等于纵横与七猫共享同一规则。
- `tools/` 含 `fetch_positive.py`（语料抓取）、`qimao-chapter-check.py`（章节复核入口，转发至共享 `_core/tools/chapter_check.py`，依次运行 storyctl、gate_runner 与 fact_gate）和 `fixtures/`（测试样本）。番茄与纵横有各自的平台入口；其余编辑复核仍为人工工作。是否继续自动化须先证明能稳定提供有用信号，不把未验证指标设为提交门禁。
- **判别力闭环的核心不变式**：凡 `harness/discrimination-report.json` 中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（未验证；只许作定位线索，禁止写进改稿目标）（且未经 `../_core/data/submission-outcomes.json` 账本回校 + 人工确认）的指标，只许作定位线索，禁止写进改稿目标、合格线或达标值。当前七猫没有任何指标达到该等级，因此没有任何指标可以进入改稿目标；「接近签约稿」的内部标准（= 已通过判别力验证的指标全部达标 + 人工语义复核）因此处于未定义（等待样本扩充）状态。已落地的配对检验同时给出一个反面观察：现行 9 道闸门在那本真实被拒的《顶职》上命中率 0.0（9 章全部通过），`narration_action_density` 方向还与直觉相反（P(拒稿>签约)=0.966，拒稿稿动作词密度更高），说明词频类指标不等于情绪锋利。事实层 `fact_gate` 不在这套分布检验内：它是确定性一致性检查，用 fixture 正负例自测（`fact_gate.py --selftest`）。

## 验收

内核升级后，重跑：

```
python ../_core/tools/style_probe.py <任一已完稿章节>
python ../_core/tools/gate_runner.py --platform . --json <同上>
python tools/qimao-chapter-check.py --project <书目录> --chapter 1 --genre shuangwen --json
python ../_core/tools/discrimination.py --platform qimao
```

输出仅用于核对工具是否正常读取文本及报告本地观察；当前所有统计项均为 advisory，判别力报告里 21 项指标的 verdict 全部 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`，因此没有任何一项可以进入改稿目标。`discrimination.py` 重跑逐字节一致、逐章原始值落盘可手工复算（`--selftest` 通过）。若内核改了指标定义，再同步更新对应配置和说明；每次真实投稿出结果后，按 `../_core/data/submission-outcomes.json` 的 `recalibration_protocol` 回写并重跑该工具。
