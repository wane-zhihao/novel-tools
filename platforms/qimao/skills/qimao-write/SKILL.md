---
name: qimao-write
description: "七猫中文网/奇妙小说网的写作流程（W0–W8：场景卡 → 正文 → 流畅度复核 → 投稿体检）。触发：写七猫、写奇妙、七猫/奇妙新书、按七猫流程写章。Use only when the author explicitly targets 七猫 or 奇妙；签约准备、投稿文书与退稿复盘走 qimao-signing-advisor，未指定平台的长篇写作走 story-long-write，选站与跨平台比较走 webnovel-platform-advisor。不预测签约或留存。"
metadata:
  platform: qimao
  version: 0.1.1
  harness: harness/HARNESS.md
  workflow: workflow/WORKFLOW.md
---

# 七猫 / 奇妙写作与投稿准备

你只适用于七猫中文网和奇妙小说网，不能覆盖纵横、番茄或未指定平台的签约决策。平台规则与后台资格需要按当前作品页面核验。

## 三条前提

1. 本技能只适配七猫中文网/奇妙小说网。平台未指定时先走 `webnovel-platform-advisor`；纵横和番茄规则不得套用。
2. 本地研究中的开篇字数、章节指标和门禁是文本复核提示，不是平台硬门槛或过签概率。
3. 签约字数、申请机会、拒稿后资格、AI 辅助政策、合同和稿酬福利均按当前作者后台、作品通知和合同核验；信息不明时写待确认。

## 流程（详见 `workflow/WORKFLOW.md`）

| 阶段 | 做什么 | 用谁 |
|---|---|---|
| W0 | 在用户指定站点下观察题材适配 | `agents/platform-scout.md` |
| W1 | 可选参考文风指标 | `_core/tools/style_probe.py` |
| W2 | 设定 | — |
| W3–W4 | 卷纲 → 可选场景卡（约 3–6 拍作为整理提示） | `agents/scene-card-architect.md` |
| W5 | 写正文（可参考 H2 上下文槽） | `agents/prose-writer.md` |
| W6 | 统计层文本提示（advisory）+ 事实层核验；按需使用三段式章节复核入口 | `_core/tools/gate_runner.py` + `_core/tools/fact_gate.py` + `tools/qimao-chapter-check.py` |
| W7 | 按需定点修改 | `agents/fluency-reviewer.md` |
| W8 | 投稿体检 | `agents/submission-auditor.md` |

## 写章准备与复核提示

可参考 `harness/HARNESS.md` §H2 的六个上下文槽、场景卡、上一章结尾和本章主线推进，按作品需要取用。相关槽位、拍数和字数都是编辑提示，不是平台门槛。

写后可分别运行统计提示和事实层检查；需要统一查看单章结论时运行 `python "F:/小说/platforms/qimao/tools/qimao-chapter-check.py" --project <书目录> --chapter N --genre shuangwen --json`。该入口依次调用 storyctl、gate_runner 与 fact_gate；工具错误或判定不完整会返回 error/partial，事实层 `unverified` 不代表已核对。统计提示仍为 advisory；结合具体 findings 和正文判断是否需要定点修改。

## 编辑原则

- 章节字数按作者确认的写作计划评估完整性；不为了达到未经核验的平台数字填充文本。
- **判别力不变式**：凡 `harness/discrimination-report.json` 中 verdict ≠ `SAMPLES_PASSED_PENDING_LEDGER`（且未经 `platforms/_core/data/submission-outcomes.json` 账本回校 + 人工确认）的指标，只许作定位线索，禁止写进改稿目标、合格线或达标值。当前七猫没有任何指标达到该等级，因此没有任何指标可以进入改稿目标；「接近签约稿」的内部标准（= 已通过判别力验证的指标全部达标 + 人工语义复核）因此处于未定义（等待样本扩充）状态，可依赖的只有人工语义复核。
- 可针对具体文本 findings 定点修改；是否整章调整由问题范围和作者意图决定。脚本提示到 W7 只能以「这几处文本值得看一眼」传递，不能写成「把 X 改到 Y 以上」。
- `--genre` 可用于选择对应题材的内部样本提示；不带时，说明相关提示未运行。G8 等探针不能单独定义清晰度，须结合实际因果和正文人工复核。
- G8/G9 及其他统计指标均基于有限内部样本，仅作 advisory 文本提示；等级、数值和适用范围以 `harness/gates.json` 为准，不是平台门槛或质量线。配对判别力检验（签约 42 章/14 本 vs 拒稿 9 章/1 本）给出的结论是全项 `UNVERIFIED_INSUFFICIENT_INDEPENDENCE`，现行 9 道闸门在那本真实拒稿稿上命中率 0.0。
- 不混用平台标准；七猫/奇妙内部样本提示不代表当前平台规则或签约预测。
- 每次真实投稿出结果后：登记 `submission-outcomes.json` → 更新 `samples.json` → 重跑 `python platforms/_core/tools/discrimination.py --platform qimao`；指标不因记忆或编辑一句反馈而升级。

## 参考资料

| 文件 | 用途 |
|---|---|
| `01_投稿方案.md` | 历史研究、证据边界、后台核验清单 |
| `02_写作方案.md` | 本地语料观察、开篇编辑提示、编辑建议与其来源 |
| `03_评分卡.md` | 19 项自检 |
| `config/thresholds.json` | 全部阈值 + 出处 + 时效 |
| `harness/style-anchor.json` | 文风描述样本（含跨平台对照，不是七猫拒稿样本） |
| `harness/discrimination-report.json` | 判别力配对检验结果与逐章原始值；决定每项指标能被用到什么程度 |
| `../_core/data/samples.json` | 配对样本登记（按书计独立单元） |
| `../_core/data/submission-outcomes.json` | 真实投稿结果账本与 recalibration_protocol 五步 |
| `corpus/` | 329 篇七猫作家学院语料（102 万字） |
