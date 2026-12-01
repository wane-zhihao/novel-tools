# 市面上的 AI 味 / 文风工具调研（2026-11-09）

> 目的：用户要求「到市场上搜索对应的 Agent、Skill 或其他工具」。本文件记录找到了什么、
> 哪些直接可用、哪些要在本地复核后才可信，以及它们与 Novel Tools 的分工。

## 一、找到了什么

| 项目 | 类型 | 关键能力 | 许可 | 链接 |
|---|---|---|---|---|
| **cn-antislop** | 指纹分析工具链 | 四层指纹（L0 字面 n-gram / L1 混合骨架 / L2 POS 模板 / 结构），ρ=AI频率/(人类频率+0.5)，ρ≥3 判 slop；附带 2025 段 DeepSeek 生成语料与现成《AI味自检清单》 | MIT | https://github.com/Yi-111-a/cn-antislop |
| **renwei 人味** | Claude Code / Cursor Skill 套件 | 4 个 skill（novel/deai/style/review），71 条去 AI 味规则 + **每万字限额**（题材自动放宽）；检测脚本输出「AI 腔指数」 | 见仓库 | https://github.com/MAXCUK/renwei |
| **humanize-chinese** | 检测 + 降重 | BERT + XGBoost + Rule 三路融合，HC3 AUROC 0.968 / F1 0.906；抗同义词替换鲁棒性下降 <5% | MIT-NC | https://github.com/AfishInLake/humanize-chinese |
| **Gx664/AIGC** | 本地离线检测箱 | 9 个引擎（SimpleAI 中文 / GLTR / Fast-DetectGPT / Binoculars 等），段落级高亮 | 见仓库 | https://github.com/Gx664/AIGC |
| **AITextJury** | 多检测器工作台 | Stylometry + LLM-Perplexity + BYOM 分类器并排跑，带本地校准 | MIT | https://github.com/YiCQi/AITextJury |
| **ai-text-detector-zh-en** | HuggingFace 模型 | XLM-RoBERTa 中英双语分类器，ONNX / Transformers.js 可用 | 见模型页 | https://huggingface.co/Mike0307/ai-text-detector-zh-en |
| **awesome-novel-skills** | Skill 索引 | 收录扫榜拆书、长篇连载、去 AI 味、短剧剧本等 | — | https://github.com/UnderleveledBuilder/awesome-novel-skills |

## 二、哪些直接用了

**采纳了 cn-antislop 的《AI味自检清单》**——把它 5 条硬指标里的可机械判定项，加上 renwei 的限额思路，
落成 `platforms/_core/tools/ai_tell_probe.py` 的 8 条规则 + 句长标准差：

| 规则 | 来源 |
|---|---|
| `dash_per_10k` 破折号密度 | cn-antislop「最稳健的单一指标」，AI 10.45/千字 vs 真人 0.60 |
| `de_very_adj_per_10k`「V 得很 A」 | cn-antislop 硬指标第 5 条 |
| `body_part_per_10k` 指尖/掌心/瞳孔/嘴角 | cn-antislop「身体器官癖」 |
| `vague_simile_per_10k` 像是有什么/像是被 | cn-antislop 套路 B |
| `sensory_inward_per_10k` 听见自己/深吸一口气 | cn-antislop 套路 C |
| `slop_adverb_per_10k` 猛地/骤然/缓缓/渗出 | cn-antislop「副词癖」 |
| `sound_rhetoric_per_10k` 发出一声/空气中弥漫 | cn-antislop 套路 D |
| `ai_default_name_per_10k` 沈砚/陈默/林默… | cn-antislop「模型默认人名」 |
| `sentence_len_sd` 句长标准差 | cn-antislop 硬指标第 3 条 |

## 三、哪些没直接接

- **BERT/XGBoost 检测器**（humanize-chinese、Gx664/AIGC、ai-text-detector-zh-en）没接。
  理由：它们输出「这段多大概率是 AI 写的」——这是**检测**，不是**判别力**。
  而且它们训练在 HC3（问答/论文）上，与网文分布不同；清单本身就写明「混合文本检测率从 91% 掉到 68%」。
  接进来只会多一个无法验证的黑箱分数。
- **renwei 的 skill 套件**没装。理由：它是写作工作流，不是测量工具；其 71 条规则的
  **每万字限额**思路已经体现在我们的判定方式里（见下）。
- **不装任何 skill 到全局**：本项目边界是 `F:/小说/platforms/`，装全局 skill 会侵入用户的
  Claude Code 环境，超出授权范围。

## 四、本地复核的结果（这是本文件最重要的部分）

**规则有名不等于在本平台有效。**把 8 条规则全部接入 `discrimination.py`，
用同框配对样本（20 正 / 14 负，书为独立单元）检验：

| 规则 | 同框 AUC | verdict |
|---|---|---|
| `dash_per_10k` | **0.736** | NO_SEPARATION（无可用操作点） |
| `de_very_adj_per_10k` | 0.627 | NO_SEPARATION |
| `body_part_per_10k` | 0.513 | NO_SEPARATION |
| `vague_simile_per_10k` | 0.492 | NO_SEPARATION |
| `sensory_inward_per_10k` | 0.472 | NO_SEPARATION |
| `slop_adverb_per_10k` | 0.543 | NO_SEPARATION |
| `sound_rhetoric_per_10k` | 0.500 | NO_SEPARATION |
| `ai_default_name_per_10k` | 0.571 | NO_SEPARATION |
| `sentence_len_sd` | 0.525 | NO_SEPARATION |

**最意外的一条**：cn-antislop 称破折号是「最稳健的单一指标」，在我们样本上 AUC 0.736 已经很接近门槛，
但**没有任何可用操作点**——要把未签约命中率提到 0.8，阈值必须低到把所有签约书也判中（FPR=1.0）。
原因是零膨胀：签约书 20 本里 8 本破折号为 0，未签书 14 本里 2 本也为 0。

**结论：照抄清单可以，照抄结论不行。** 清单能告诉我们「AI 会写什么」，
但不能告诉我们「什么能区分签约」。

## 五、实际改了什么

基于清单，对演示稿做了两项修改（都不依赖统计，只依赖规则本身）：

1. **清除全部 19 处「V 得很 A」**（拉得很长 / 压得很低 / 笑得很短……）。
   这是清单里最硬的句式规则，且改动是纯语句级的，不损失信息。
2. **破折号 17 处 → 9 处**，只保留对话被打断的那几处。清单的 AI 均值 10.45/千字远高于我们的 0.47，
   但我们仍按「叙述用破折号 = 偷懒」处理。

两项修改后，`qimao_check` 仍 BLOCK 0，`verified_metrics` 的情绪温度仍 0/9 章低于门槛。

## 六、分工

- **市场工具**：告诉我「AI 写作的通病清单」——覆盖广、有语料支撑、但阈值是跨题材的。
- **Novel Tools**：回答「这些通病在这条赛道上有没有区分力」——样本窄、门槛严、结论只覆盖本站。
- 两者不冲突：市场工具产出候选规则，本地配对样本决定规则去留。
