# 自测：路径与价值的第一手数字（2026-11-12）

> 这是我在对抗性评审跑之前/期间**自己做**的测量，不是抄评审的结论。
> 所有数字都可在本文件末尾的命令复算。

## 一、覆盖率：72% 的书得到的是「什么也没说」

样本外分组（`density-gate-pairing.json`）：

| 组 | 本数 | 签约 | 签约占比 |
|---|---|---|---|
| A | 7 | 1 | 14.3% |
| B | 7 | 1 | 14.3% |
| C | 18 | 2 | 11.1% |
| **E** | **84** | **55** | **65.5%** |
| 合计 | 116 | 59 | 50.9% |

- **能给出可操作结论（A/B/C）的：32/116 = 27.6%**
- **E 组：84/116 = 72.4%** —— 这 72% 的作者拿到的是「在范围内」，
  等于「没有信息」。工具只对四分之一的人说话。

## 二、位移有多大

以 50.9% 为基准：

| 组 | 占比 | 相对基准 |
|---|---|---|
| C 组 | 11.1% | **−39.8 个百分点** |
| E 组 | 65.5% | **+14.6 个百分点** |

**C 组的位移看着很大（−40pp）。** 但它的分母是 18 本、分子 2 本。
按 Wilson 95% CI，2/18 的区间是 [3.1%, 32.7%]；
55/84 的区间是 [54.8%, 74.8%]。**两个区间不重叠**——所以方向是真的。

**但这不是「签约概率」，是「这批已发布作品里签约的占比」。**
而且这批是按题材配额抓的，不是随机抽样。

## 三、dlg 的增量贡献（我自己测的）

去掉 dlg、只用 emo_d：

| 配置 | 分组 | C 组签约 | 抓到未签 |
|---|---|---|---|
| 只看 emo_d | C 1/23 | 4.3% | 22 本 |
| emo_d + dlg（现行） | C 1/17, A 0/6, B 0/6 | 5.9% | 28 本 |

**dlg 多抓 6 本未签书（全是 A 组：dlg 0.60–0.72 的密室/账本类书）。**
但那 6 本在 emo_d 上都在范围内——也就是说，
**它们是靠一个 AUC 0.4963（无判别力）的指标抓出来的**。
A 组结构上不可能含签约书，所以「0 签约」是定义性的，无法验证这 6 本抓得对不对。

**结论：dlg 有增量，但它的增量无法被现有设计验证。**

## 四、过拟合检查的检验力（我自己复现的）

审计说「随机打乱题材后 82.6% 通过」。我做了两版：

| 零假设 | 300 次里通过 | 通过率 |
|---|---|---|
| 打乱题材标签（保持各题材大小） | 278 | **92.7%** |
| 完全随机分配题材 | 265 | **88.3%** |

**实际 gap = +0.0339；零假设下 gap 均值 +0.0175、中位 +0.0169。**
实际值确实在零分布右侧，但**88–93% 的随机世界也能通过这条规则**。

**这条检查几乎不能否证任何东西。** 它能排除「明显更差」，不能证明「泛化良好」。

## 五、样本量：G4 需要多少

| 观察 | 95% CI 下界 |
|---|---|
| 18/20 = 90% | 69.9% |
| 27/30 = 90% | 74.4% |
| 45/50 = 90% | 78.6% |
| 90/100 = 90% | 82.6% |
| 180/200 = 90% | 85.1% |

**要区分「90%」与「70%」（80% power, α=0.05），最少 n ≈ 39 次真实投稿。**

现在的账本：**2 条，0 条签约**。完成度 0/39。

## 六、干预证据：零

改稿前后对比数据存在（`craft-revision-baseline.md`：改前 9 章、17,030 汉字、
`emotion_intensity` 39.58），但**没有任何一份数据把「改稿」与「签约结果」连起来**。

能做到的只有：「改完之后，某些文本指标变了」。
做不到的是：「改完之后，签约率上升了」。

**这是整条路径最薄弱的一环**：工具能说「这段的 emo_d 低」，
但**没有任何证据表明提高 emo_d 会让书更容易签**。
`emo_d` 与签约的关联是**观察性**的，不是因果的。
一个可能的反向解释：写得好的作者自然会让对白有情绪起伏，
而「签约」也与「写得好」相关——两者都是第三变量（作者水平）的结果，
不是彼此的原因。

## 七、判别力阶梯没接上

项目自己的 `discrimination.py` 有四级阶梯
（`NOT_COMPUTABLE_NO_SAMPLES` / `UNVERIFIED_INSUFFICIENT_INDEPENDENCE` /
`NO_SEPARATION` / `SAMPLES_PASSED_PENDING_LEDGER`）。

**`density_gate.py` 没有被接进去。** grep 结果：

```
grep -rn "density_gate" discrimination.py goals_registry.py
→ 无结果
```

也就是说：闸门是自己另立的一套验证（留一书 / 留一题材 / 嵌套），
**没有走项目已经建好的准入阶梯**。这是流程上的分裂——
一个指标要么项目统一认证，要么不认；现在出现了第三条路。

## 八、死重量清点

`ls *_core/tools/*.py` 里 2026-11-11/12 新增/大改的文件，
被主流程（`pipeline.py` / `submission_snapshot.py` / `submission_ledger.py`）真正调用的：

| 文件 | 被主流程调用？ |
|---|---|
| `density_gate.py` | ✅ pipeline P2 |
| `density_gate_pairing.py` | ❌ 只手动跑 |
| `bounds_sweep.py` | ❌ 只手动跑 |
| `density_gate_v2.py` | ❌ 只手动跑 |
| `density_gate_v2_combo.py` | ❌ 只手动跑 |
| `density_gate_v3.py` | ❌ 只手动跑 |
| `frame_confound_check.py` | ❌ 只手动跑 |
| `frame_direct_test.py` | ❌ 只手动跑 |
| `chapter_pairing.py` | ❌ 只手动跑 |
| `chapter_targets.py` | ✅ pipeline P2 |
| `corpus_normalize.py` | ❌ 一次性 |
| `label_harvest.py` | ✅ 抓取时 |
| `harvest_expand.py` | ✅ 抓取时 |
| `submission_snapshot.py` | ✅ 投稿前 |
| `submission_ledger.py` | ✅ 结果回来后 |

**8 个文件是「验证用」，不进主流程。** 这不一定是坏事——
验证脚本本来就不该进生产。但它们的**结论**（误伤率、检出力、过拟合检查）
被写进了文档，而那些结论是手动跑出来的快照，**不会随语料更新自动重算**。

## 九、复跑

```bash
cd F:/小说/platforms/_core/tools

# 覆盖率与位移
python -X utf8 -c "import json,io; d=json.load(io.open('../data/density-gate-pairing.json',encoding='utf-8')); print(d['group_table_out_of_sample']['groups'])"

# dlg 增量
python -X utf8 -c "
import json,io,importlib.util,sys
sys.path.insert(0,'.')
s=importlib.util.spec_from_file_location('dg','density_gate.py'); dg=importlib.util.module_from_spec(s); s.loader.exec_module(dg)
d=json.load(io.open('../data/density-gate-pairing.json',encoding='utf-8'))
sig=[r['emo_d'] for r in d['per_book'] if r['label']==1]
lo=dg.trim_outliers_by_ratio(sorted(sig))[0][0]
from collections import Counter
print(Counter(('C' if r['emo_d']<lo else 'E', r['label']) for r in d['per_book']))
"

# 过拟合零假设（见正文表）
# discrimation.py 是否接上闸门
grep -rn "density_gate" discrimination.py goals_registry.py
```
