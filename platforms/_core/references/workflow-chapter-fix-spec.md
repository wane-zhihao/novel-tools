# story-long-write 步骤文档修正版（待应用）

> **为什么有这份文件**（2026-11-01）
>
> 目标文件：`C:\Users\Wane-\.config\magpie\library\skills\story-long-write\references\workflow-chapter.md`
> （经 `~/.qoder/skills/story-long-write` junction 指向同一目录）
>
> 该文件**不在 2026-10-28 审计范围内**（审计范围 = `platforms/**` + 三个 write 适配层），
> 而它恰恰是编排者真正照着办事的文件。查出 5 处失实，其中 1 处会**教出假绿灯**。
> 因它在项目外，覆盖需要授权 → 修正版落在此处 + `apply_workflow_chapter_fix.py` 一键应用。
>
> **本文件不改动任何书**（用户 2026-11-01 明确：只做 tools）。

---

## 失实清单（逐条带证据）

| # | 位置 | 原文 | 事实 | 严重度 |
|---|---|---|---|---|
| 1 | :27-33 | 「它串起两道」 | 实际三段：storyctl + gate_runner + fact_gate（`qimao-chapter-check.py` 10-28 起第三段已接） | medium |
| 2 | :31 | 「含 `storyctl chapter check --fix-punctuation`」 | wrapper 从不传 `--fix-punctuation`（只有 `--extra` 由调用方给，`qimao-chapter-check.py:89-90`） | medium |
| 3 | :32 | 「② 平台闸门 gate_runner（G8 + G9）」暗示阻断项 | 七猫 gates[] 9 项**全部 level=A**（advisory），`gate_runner.py:162` 只统计 `level=='B'` → **结构上给不出 rc=1** | high |
| 4 | :33 | 「任一道不通过即 BLOCK，退出码 1」 | 真能给 1 的只有 storyctl 质量阻断与 fact_gate blocked；统计层给不出 | high |
| 5 | :40 | 「**退出码 0 才算过**」 | fact_gate 的 `unverified` rc 也是 0 → **照这句办事会把「没建台账、F3/F4 根本没跑」读成通过** | **critical** |
| 6 | :29,:36 | `F://小说//platforms//...` 双斜杠 | 错误写法（Windows 能忍，但属错） | low |
| 7 | :29 | `--genre {niandai\|shuangwen}` 占位符 | 原样粘贴不可执行（与 SK-02 同源） | medium |
| 8 | :52 | 「合并检查退出码 0 **且** 事实闸门退出码 0」 | 承 #5：判据必须是 JSON `status`，不是 rc | **critical** |

---

## 修正后的段落（替换 :27-43）

```markdown
   - 运行章节复核（**一步到位，三段合一**）：
     ```
     {PYTHON} F:/小说/platforms/qimao/tools/qimao-chapter-check.py --project {项目根} --chapter {N} --genre niandai
     ```
     `--genre` 取 `niandai` 或 `shuangwen` 二选一（原样粘贴 `{niandai|shuangwen}` 不可执行；
     不带则题材相关闸门 skipped、该行标 undetermined）。
     它串起三段：
     ① `storyctl.py chapter check`（AI 句式 / 退化 / 细纲照搬 / 字数）
     ② 统计层 `gate_runner.py`（因果显式度 G8 + 叙述动作词密度 G9 等 9 项，**全部 advisory，不阻断**）
     ③ 事实层 `fact_gate.py`（全书性质，见下）
     退出码：`0`=无阻断（可能有提示或篇幅待决）/ `1`=阻断（要改稿）/
     `2`=检查不完整（工具失败、正文歧义、事实层未验证）。
     **退出码 2 不是通过**，是「这次没查成」，不许当 ready 往下走。

   - **③ 全书事实闸门（2026-10-28 增补，2026-11-01 由复核入口自动执行）**：
     事实层查的是**统计层结构上查不到的东西**：F1 字数断言（「X个字」与实际是否相符）、
     F2 违禁标点（须台账显式声明才启用）、F3 日期链（相对时间按章内偏移换算，与
     `追踪/_fact-assertions.json` 的断言比对）、F4 金额与关键数值跨章一致（value 声明 + countdown 算术）、
     F5 人名连续性、F6 段落重复。
     **判据是 JSON 的 `status` 字段，不是退出码**：
     `blocked`=有硬错必须改（退出码 1）；`unverified`=**没查成**（无台账或台账无断言，
     F3/F4 根本没跑，退出码 0，但**不得当作已核对**）；`advisory`/`pass`=可继续。
     单独手跑：`{PYTHON} F:/小说/platforms/_core/tools/fact_gate.py {项目根}/正文 --json`
     —— 路径用单斜杠（`F://小说//...` 双斜杠是错的）。
     退出码语义：`0`=非阻断（含 unverified）/ `1`=blocked /
     `2`=**配置或用法错误**（台账里出现不可换算的日期 token、非法日期、缺必填键、
     显式 `--config` 路径不存在）。`2` 是「台账坏了」，去修
     `追踪/_fact-assertions.json`，**不要去改正文**。
     新书首次运行会提示无配置 → 按 `fact_gate.py` 文件头的 schema 建
     `追踪/_fact-assertions.json`（base_date + chapter_offsets + 日期/数值断言），
     之后每章续写都要维护它；**改了时间线不同步改它，闸门会拦下来，这是故意的**。
     断言里的日期词必须属可换算词表（今天/今晚/明天/明晚/昨天/昨晚/前天/前晚/
     后天/后晚/大前天/次日/第二天）；写「当晚」「翌日」这类锚定不明的词会得到退出码 2 ——
     换用表内说法，或给闸门补场景级日期锚点。
```

## 修正后的硬规则（替换 :51-59）

```markdown
   > **硬规则（2026-10-23 增补，2026-10-28/2026-11-01 修订）**：「本章可提交」的判据是
   > **章节复核退出码 0，且其 JSON 的 `fact.status` ≠ `unverified`**。
   > - 退出码 0 **只代表文风与 AI 句式过关，不代表事实正确**
   >   ——它测的是句长、段落密度、对话占比、因果词、动作密度，**结构上测不出**
   >   「昨天该是今天」「不合格是 3 个字」「两个前任写成三个」。
   > - **退出码 0 但 `fact.status=unverified` → 本章未完成事实核对**，不得进入提交
   > - `fact.status=blocked`（退出码 1）→ 就地修净后重跑，**不许跳过、不许只在汇报里提一句**
   > - 退出码 2（error/partial）→ 先修工具或台账，**不得视为通过**
   > - 若未运行事实闸门，**不得声称本章已完成质检**
   > - **汇报纪律**：禁止说「全部处理好了／可以直接发」。必须分开写：
   >   「机器检查 N/N PASS」+「事实闸门 N 项」+「内容人工核对 X 项」+「未核对 Y 类」。
   >   2026-10-28 栽过一次：门禁 9/9 PASS、sha 全吻合，据此宣布可投稿，之后连查五轮
   >   又挖出 17 个硬错，其中 9 个是修复时自造的。
```

---

## 应用方式

```bash
python "F:/小说/platforms/_core/tools/apply_workflow_chapter_fix.py"
```

脚本会：备份原文件 → 按锚点文本替换（锚点不匹配就**报错退出**，不做模糊替换）→
打印改前改后对照。幂等：重复执行检测到已改过则跳过。
