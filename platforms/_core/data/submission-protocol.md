# 投稿闭环协议：从「投稿前留档」到「校准曲线」（2026-11-11）

## 一、为什么要有这个

用户的总目标里最难的一条是 **G4**：
> 「最终目标是 Novel Tools 产出的稿子有**不低于 9 成的把握签约**」

这条**只能靠真实投稿结果证明**。但直到今天，本项目的账本长这样：

```
data/submission-outcomes.json
  ├─ 2026-10-28-qimao-dingzhi      《顶职》七猫拒      ← 真实
  ├─ 2026-10-before25-zongheng-huqi79 《重回七九年》纵横拒 ← 真实
  ├─ corpus-qimao-14books           （语料批次，不是单本投稿）
  └─ corpus-zongheng-14books        （语料批次，不是单本投稿）
```

**两个致命缺陷：**

1. **只有负类**：2 条真实投稿全是拒稿，0 条签约。
   负类只能证明「工具没把拒稿稿说成好稿」，
   **不能证明工具能认出会签的稿**。
2. **没有投稿前的判断**：账本里没记「投稿前工具说了什么」。
   所以没法把「工具说的」和「实际发生的」对上。

**没有第二层，就永远只能宣称「9 成」，永远证明不了。**

## 二、现在的闭环（工具已就位）

```
                        投稿前                          投稿后
  稿件 ──→ submission_snapshot.py ──→ 快照（不可变）      │
              密度闸门 + P0/P1/P2                   真实结果
              稿件指纹（每章 sha256）                   │
                    │                                  │
                    │        submission_ledger.py       │
                    └──────────────► 校准曲线 ◄────────┘
```

### 工具

| 工具 | 做什么 | 输出 |
|---|---|---|
| `submission_snapshot.py` | 投稿前跑一遍工具，把判断 + 稿件指纹冻结 | `data/submission-snapshots/<id>.json` |
| `submission_ledger.py` | 把快照与真实结果对上，按闸门分组算实际签约率 | `data/submission-calibration.json` |

## 三、快照里必须有什么（以及为什么）

| 字段 | 为什么 |
|---|---|
| `fingerprint`（每章 sha256 + 全文 sha256） | 事后能证明「投的是同一稿」。否则「投稿前说 E、投的是改过的稿」无法排除 |
| `tool_output.density_gate`（组、理由、密度原始值、界、异常章） | 校准曲线要按组算；异常章是给作者看的定位 |
| `gate_semantics`（逐字写清边界） | **防止日后被当成「90% 把握」的证据**。语义是 signed vs unsigned，不是 signed vs rejected |
| `tool_output.pipeline`（P0/P1/P2 各阶段结论） | 将来 P1 阈值若改，要能重算历史快照 |

### 不可变规则

快照一旦写入**不覆盖**。稿件改了要新建一个 `--snapshot-id`。
理由：快照是**证据**，可覆盖的证据等于没有证据。

## 四、当前状态（诚实版）

```
$ python submission_ledger.py
投稿前快照 2 份；账本结果 4 条；配对成功 0 条
其中真实签约 0 条 / 拒稿 2 条

配对明细：
  顶职    qimao  rejected  工具判 C  异常章 8 章  匹配依据 TITLE
      对话内情绪比例 0.178 低于签约书下界 0.266
      编辑原话：综合质量一般、故事的叙述较为平淡
  重回七九年，我先掀了家属院的假账  rejected  **无投稿前快照**

分组实际签约率：
  C  n=1  签约 0  拒稿 1  → 样本不足（n=1 < 10），不报率

判定：**NO_POSITIVE_OUTCOMES**
  账本里一条真实**签约**结果都没有 → 无法算校准曲线。
```

**能说的**：《顶职》被工具判成 C（对白里没情绪，8 章），
七猫拒稿，编辑原话「综合质量一般、故事的叙述较为平淡」。
**方向一致**。

**但必须补一条更硬的限定（2026-11-11 验证 SEM-02）**：
《顶职》的拒稿日期是 **2026-10-28**，而那份快照建于 **2026-11-11**——
**它是事后回填的，不是投稿前留档**。所以「方向一致」只能是**回顾性吻合**，
不是一次预测。真正的预测必须满足：快照的 `created_at` 早于结果日期。

工具现在强制要求这条：
* 快照写 `created_at`（UTC）与工具源码 sha256
* `submission_ledger.py` 逐条检查 `snapshot_created_after_outcome`
* 没有 `created_at` 的旧快照被标为「无法证明是投稿前留档」

**不能说的**：这**一条**不构成预测力证据。
需要 ≥30 次投稿、混合题材、混合编辑、混合时间，
才能谈「9 成」。

**工具的硬约束**（写死在代码里，不靠自觉）：
- 样本量 < 10 的组**不报率**，只报「样本不足」
- 每条结论都标 n，不许只给百分比
- 匹配依据写在每条配对里（目前只有 `TITLE`——因为 outcome 那边没记指纹）
- 只统计已有结果，**不预测未发生的投稿**

## 五、要补的第一件事

**在 outcome 那边也记稿件指纹。**
现在匹配只能靠书名（`TITLE`）。若同一本书改过几稿投了几次，
靠名字会把它们混成一条。补法：在 `submission-outcomes.json` 的每条里加
`snapshot_id` 字段（值就是 `submission_snapshot.py` 打印的那个）。

## 六、复跑

```bash
cd F:/小说/platforms/_core/tools
# 投稿前（每投一次必做）
python -X utf8 submission_snapshot.py --book "F:/小说/_sandbox/边镇小吏" --platform qimao
# 结果回来后
python -X utf8 submission_ledger.py
python -X utf8 submission_snapshot.py --list
```

数据：`data/submission-snapshots/`、`data/submission-calibration.json`
