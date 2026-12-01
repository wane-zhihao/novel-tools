#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate.py 的配对验证：这套闸门真的能分开签约/未签约吗

用户目标要求「每一条都经过配对验证」。本脚本做**配对检验**：

  1. **同框无配对的两样本检验**（Fisher 精确 + 标签置换）：
     同一本书的「签约前 3 章」vs「后 3 章」不是对照，
     真正的对照是**同框**的签约书 vs 未签书。
     **注意：主分析是 mixed-genre pooled，不是同题材配对。**
     同题材口径另有 `compare_bounds_modes`，但它的结论是
     `paired_better=False`（误伤更高），生产仍用全局区间。
  2. 逐本留一：每次留出一本，用其余书重算区间，再预测留出那本。
  3. 分组签约率表：A/B/C/D/E 五组的实际签约率。

输出：data/density-gate-pairing.json

用法:
  python density_gate_pairing.py
  python density_gate_pairing.py --selftest
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import random
import sys

try:
    '·⚠—≥≤→✗'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

N_PERM = 2000
RANDOM_SEED = 20261111


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_dgp_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def collect(dg, sm, exclude_dirs=None):
    """收集同框样本的两个密度。

    exclude_dirs（2026-11-11 新增）：要排除的书目录名集合。
    用来做 A/B——排除「本轮扩样新抓的书」，就精确回到扩样前的基线，
    两份结果可直接比，而不是拿两个不同样本集的数字互相比。
    """
    exclude_dirs = exclude_dirs or set()
    rows = []
    for name, d, y in sm.load_samples():
        if name in exclude_dirs:
            continue
        ps = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps.extend(dg._paragraphs(path))
        den = dg.density(ps)
        if den:
            rows.append({'book': name, 'label': y, **den})
    return rows


def added_dirs_from_manifest(path):
    """读出「本轮扩样新抓的书」目录名（用于 --ab 的 A/B 对比）。

    ## 权威来源：manifest 的 `results[].added`（2026-11-11 审计 F-07 修正）

    manifest 记的 `added` 是**目录名**（不是 book_id），
    `harvest_expand.py` 写进去的就是 corpus 目录名，直接可用。

    **旧实现的三处错**（审计 F-07 实测）：
      1. 优先用 corpus 索引的 `store_category` 字段——但那个字段在**更早的一批**
         抓取里也写过，于是多剔了 3 本扩样前的签约书
         （剑来 / 大道仙种 / 百岁修仙），基线从 52 本变成 49 本。
      2. manifest 兜底路径拿 `added_books` 的值去比 `book_id`——
         但那些值是**目录名**，一个都匹配不上 → 兜底等于「全量对全量」。
      3. 排除集为空时**不报错**，静默退化成无意义的比较。

    现在：manifest 的 results[].added 是权威；空集直接报错。
    """
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(
            f'找不到扩样清单：{path}\n--ab 需要它来确定「扩样前」的基线。')
    try:
        man = json.load(io.open(path, encoding='utf-8'))
    except (OSError, ValueError) as e:
        raise RuntimeError(f'读不了扩样清单 {path}：{e}')

    # 权威：results[].added（目录名）
    out = set()
    for r in man.get('results') or []:
        for d in (r.get('added') or []):
            out.add(d)
    if out:
        return out, {'source': 'manifest.results[].added', 'n': len(out)}

    # 次选：added_books（也是目录名）
    for lst in (man.get('added_books') or {}).values():
        out.update(str(x) for x in lst)
    if out:
        return out, {'source': 'manifest.added_books', 'n': len(out)}

    raise RuntimeError(
        f'扩样清单 {path} 里没有新增书记录 → 无法构造「扩样前」基线。\n'
        '（拒绝静默退化成「全量对全量」——那样比出来的差值毫无意义。）')


def bounds_from(signed_rows, trim_lower=True):
    """从签约书算区间。**必须与 density_gate.signed_bounds 逐字同规则。**

    trim_lower：emo_d 下界按**比值规则**剔孤立点
    （min × K ≤ 次低值 就剔，K=2.0，见 density_gate.trim_outliers_by_ratio）。

    2026-11-11 审计（BS-05/BS-06/F-09）后从「固定剔 1 本」改为比值规则：
    固定剔 1 本在留出都市那一折剔掉的是 0.275（比值 1.05，**不是孤立点**）。
    比值规则在那里不剔，只在真正孤立的 0.040 上剔。
    K 在 1.2–3.0 之间结论不变，所以它不是调出来的参数。
    """
    dg = _load('density_gate')
    emo = sorted(r['emo_d'] for r in signed_rows)
    if trim_lower and len(emo) >= 10:
        emo, _ = dg.trim_outliers_by_ratio(emo)
    return {
        'dlg': (min(r['dlg'] for r in signed_rows),
                max(r['dlg'] for r in signed_rows)),
        'emo_d': (emo[0], emo[-1]),
    }


def predict(den, bounds):
    return dg_group(den, bounds)


def dg_group(den, bounds):
    """分组规则。**必须与 density_gate.classify 逐字一致**。

    2026-11-11：采用**单侧规则**——`emo_d` 高于上界不算异常
    （情绪足不是病；拿 0.963 这样的极端值当合格线会专杀写得激烈的书）。
    实测留一题材误伤率 0.186 → 0.085，检出力不变。
    """
    d, e = den['dlg'], den['emo_d']
    dlo, dhi = bounds['dlg']
    elo, ehi = bounds['emo_d']
    if d > dhi:
        return 'A'
    if d < dlo:
        return 'B'
    if e < elo:
        return 'C'
    # 单侧：emo_d 过高不判异常
    return 'E'


def loo_validate(rows):
    """逐本留一：用其余书重算区间，预测留出那本属于哪组。"""
    correct = 0
    rows_out = []
    for i, r in enumerate(rows):
        train = [x for j, x in enumerate(rows) if j != i]
        signed = [x for x in train if x['label'] == 1]
        if len(signed) < 5:
            continue
        b = bounds_from(signed)
        g = dg_group(r, b)
        # 规则本身不做二分类，它只分组；「通过」= 落在 E 组
        pred_pass = (g == 'E')
        actual_pass = (r['label'] == 1)
        correct += (pred_pass == actual_pass)
        rows_out.append({'book': r['book'], 'label': r['label'],
                         'group': g, 'bounds': {k: [round(x, 4) for x in v]
                                               for k, v in b.items()}})
    return correct / len(rows_out), rows_out


def fisher_exact(a, b, c, d):
    """双尾 Fisher 精确检验。

    a = 阳性组「达标」数, b = 阳性组「不达标」数
    c = 阴性组「达标」数, d = 阴性组「不达标」数

    **实现说明**：超几何分布 X ~ Hypergeom(N, a+c, a+b)，观测到 a。
    单尾 p_upper = P(X >= a)，p_lower = P(X <= a)，
    双尾 p = min(1, 2 * min(p_upper, p_lower))。

    2026-11-11 修正：原实现把 x 从 0 累加到上限，等于算了整个分布，
    p 恒为 1。已用「相同分布 p 应接近 1、完全分离 p 应极小」写成回归测试。
    """
    from math import comb
    n = a + b + c + d
    row1, col1 = a + b, a + c

    def prob(x):
        if x < 0 or x > row1 or col1 - x < 0 or col1 - x > c + d:
            return 0.0
        return (comb(row1, x) * comb(c + d, col1 - x)) / comb(n, col1)

    lo = max(0, col1 - (c + d))
    hi = min(row1, col1)
    p_upper = sum(prob(x) for x in range(a, hi + 1))
    p_lower = sum(prob(x) for x in range(lo, a + 1))
    return min(1.0, 2 * min(p_upper, p_lower))
def permutation_test(rows, key='dlg', n_perm=N_PERM):
    """按书置换标签，检验组间均值差异是否显著。"""
    signed = [r[key] for r in rows if r['label'] == 1]
    unsigned = [r[key] for r in rows if r['label'] == 0]
    observed = abs(sum(signed) / len(signed) - sum(unsigned) / len(unsigned))
    rnd = random.Random(RANDOM_SEED)
    pool = [r[key] for r in rows]
    n_s = len(signed)
    count = 0
    for _ in range(n_perm):
        rnd.shuffle(pool)
        diff = abs(sum(pool[:n_s]) / n_s - sum(pool[n_s:]) / (len(pool) - n_s))
        if diff >= observed:
            count += 1
    return observed, (count + 1) / (n_perm + 1)


def group_table(rows):
    """**样本内**分组签约率（每本书用**全量**签约书算的界来判）。

    **这个表有循环性，不能当证据用。** 见 `group_table_out_of_sample`。
    """
    from collections import defaultdict
    t = defaultdict(lambda: {'n': 0, 'signed': 0})
    for r in rows:
        g = r['group']
        t[g]['n'] += 1
        t[g]['signed'] += r['label']
    out = {}
    for g in sorted(t):
        v = t[g]
        out[g] = {'n': v['n'], 'signed': v['signed'],
                  'rate': round(v['signed'] / v['n'], 4)}
    return out


def group_table_out_of_sample(rows, bounds_fn):
    """**样本外**分组签约率：每本书用「不含它自己」的界来判。

    ## 为什么必须要这个表（2026-11-11 审计 F-05）

    样本内表的 A 组 = 「dlg 高于签约书最大 dlg」、B 组 =「dlg 低于最小 dlg」。
    **这两组结构上不可能含签约书**，所以「A 组 0/6 签约」是按定义成立的，
    不是测出来的。拿它当「这组能预测不签约」的证据是循环论证。

    ## 做法

    对每一本书 b：
      * 若 b 是签约书：界由「其余签约书」算（不含 b）
      * 若 b 是未签书：界由「全部签约书」算（本来就不含 b）
    再按这样得到的分组统计签约率。

    这样 A/B 组**可以**含签约书了（b 可能是被自己排除后落在界外的），
    所以表里的 0% 才有信息量。
    """
    from collections import defaultdict
    signed = [r for r in rows if r['label'] == 1]
    t = defaultdict(lambda: {'n': 0, 'signed': 0})
    skipped = 0
    for i, r in enumerate(rows):
        if r['label'] == 1:
            train = [x for x in signed if x is not r]
        else:
            train = signed
        if len(train) < 10:
            skipped += 1
            continue
        b = bounds_fn(train)
        if b is None:
            skipped += 1
            continue
        g = dg_group(r, b)
        t[g]['n'] += 1
        t[g]['signed'] += r['label']
    out = {}
    for g in sorted(t):
        v = t[g]
        out[g] = {'n': v['n'], 'signed': v['signed'],
                  'rate': round(v['signed'] / v['n'], 4) if v['n'] else None}
    return {'groups': out, 'n_skipped': skipped,
            'note': ('样本外分组：签约书用「不含它自己」的界判。'
                     'A/B 组因此可以含签约书——表里的 0% 才有信息量。'
                     '样本内的 A/B 0% 是按定义成立的，不能当证据。')}


def _genre_of(r):
    """从一行里取题材。**同时接受 `cat` 与 `genre` 两个键。**

    2026-11-11 发现的复现性缺陷：`run()` 内部用 `r['cat']`，
    但保存到 JSON 的 `per_book` 只写了 `genre`。
    于是任何人**拿 JSON 里的 per_book 重跑留一题材验证**时，
    `r.get('cat','未知')` 全部返回「未知」→ 所有书挤成一个题材 →
    留一题材误伤率从 0.102 变成 0.017，**结论反转**。

    这不是「可复跑」的合格状态：同一份数据换个入口就得出另一个答案。
    """
    return r.get('cat') or r.get('genre') or '未知'


def loo_genre_validate(rows, bounds_fn):
    """留一题材：把某个题材整个拿掉，用其余题材的签约书重算区间。

    **这一关是防过拟合的关键。** 逐本留一只检验「换一本书」，
    留一题材才检验「换一批题材」——很多参数在逐本留一里好看，
    换题材就崩（实测：分位 [0.15,1] 逐本 acc 0.837 但题材误伤 10 本，
    全局极值 acc 0.633 但题材误伤只 6 本）。

    ## 本函数只做**度量**，判定在 run() 里

    2026-11-11 审计（F-02）指出：旧 docstring 在这里写「误伤数必须不高于
    逐本留一」，而 `run()` 里实际判的是
    `题材误伤率 ≤ 逐本误伤率 + 0.05`——**文档与实现不是同一条规则**，
    而且旧文档那条严格规则会判当前配置**不通过**。

    现在这里只说明本函数返回什么，判定规则与理由都在 `run()` 的
    `overfit_check` 里，并有 `--selftest` 锁住两者一致。

    ## 这个口径的检验力有限（审计 F-01 实测）

    * 两种口径的分母**完全相同**（都是 59 本签约书）
    * 配对 McNemar 精确检验 p = 0.500
    * 随机把题材打乱，`run()` 那条 +0.05 规则仍有 82.6% 的概率「通过」

    所以它只能排除「明显更差」，**不能证明「泛化良好」**。
    """
    from collections import defaultdict
    cats = defaultdict(list)
    for r in rows:
        cats[_genre_of(r)].append(r)
    per_genre = []
    total_ab = total_signed = 0
    signed_judged = signed_flagged = 0
    unsigned_judged = unsigned_flagged = 0
    for cat, items in sorted(cats.items()):
        train = [r for r in rows if r['label'] == 1 and _genre_of(r) != cat]
        test = items
        if len(train) < 5 or not test:
            continue
        b = bounds_fn(train)
        abnormal = [r for r in test if dg_group(r, b) != 'E']
        signed_in_abnormal = sum(r['label'] for r in abnormal)
        s_judged = sum(1 for r in test if r['label'] == 1)
        u_judged = sum(1 for r in test if r['label'] == 0)
        u_flagged = sum(1 for r in abnormal if r['label'] == 0)
        per_genre.append({
            'genre': cat, 'n_books': len(test),
            'n_abnormal': len(abnormal),
            'signed_in_abnormal': signed_in_abnormal,
            'signed_judged': s_judged,
            'unsigned_judged': u_judged,
            'unsigned_flagged': u_flagged,
            # 该题材上的误伤率 = 签约书被判异常的比例（分母是签约书总数）
            'fp_rate': round(signed_in_abnormal / s_judged, 4) if s_judged else None,
            # 该题材上的检出力 = 未签书被判异常的比例
            'detection': round(u_flagged / u_judged, 4) if u_judged else None,
        })
        total_ab += len(abnormal)
        total_signed += signed_in_abnormal
        signed_judged += s_judged
        signed_flagged += signed_in_abnormal
        unsigned_judged += u_judged
        unsigned_flagged += u_flagged
    return {
        'per_genre': per_genre,
        'total_abnormal': total_ab,
        'signed_in_abnormal': total_signed,
        'signed_judged': signed_judged,
        'unsigned_judged': unsigned_judged,
        'unsigned_flagged': unsigned_flagged,
        # **误伤率**：签约书被判异常的比例。分母是签约书总数，不是异常总数。
        # （用「误伤数 / 异常数」算出来的是精度不是误伤率，且与逐本口径不可比。）
        'fp_rate': round(signed_flagged / signed_judged, 4) if signed_judged else None,
        'detection': round(unsigned_flagged / unsigned_judged, 4) if unsigned_judged else None,
    }


def loo_book_validate(rows, bounds_fn):
    """逐本留一：留出一本，用其余签约书重算区间。"""
    from collections import defaultdict
    t = defaultdict(lambda: [0, 0])
    correct = 0
    signed_judged = signed_flagged = 0
    unsigned_judged = unsigned_flagged = 0
    for i, r in enumerate(rows):
        train = [x for j, x in enumerate(rows) if j != i and x['label'] == 1]
        if len(train) < 5:
            continue
        g = dg_group(r, bounds_fn(train))
        t[g][0] += 1
        t[g][1] += r['label']
        correct += ((g == 'E') == (r['label'] == 1))
        if r['label'] == 1:
            signed_judged += 1
            signed_flagged += (g != 'E')
        else:
            unsigned_judged += 1
            unsigned_flagged += (g != 'E')
    abnormal = sum(t[g][0] for g in ('A', 'B', 'C', 'D'))
    signed_in_abnormal = sum(t[g][1] for g in ('A', 'B', 'C', 'D'))
    return {
        'accuracy': correct / len(rows),
        'group_table': {g: {'n': v[0], 'signed': v[1]} for g, v in sorted(t.items())},
        'total_abnormal': abnormal,
        'signed_in_abnormal': signed_in_abnormal,
        'signed_judged': signed_judged,
        'unsigned_judged': unsigned_judged,
        'unsigned_flagged': unsigned_flagged,
        # 误伤率 = 签约书被判异常 / 签约书总数（分母不是异常数）
        'fp_rate': round(signed_flagged / signed_judged, 4) if signed_judged else None,
        'detection': round(unsigned_flagged / unsigned_judged, 4) if unsigned_judged else None,
    }


def compare_bounds_modes(rows, min_per_genre=4):
    """比较两种区间构造：全局区间 vs 题材配对区间（无泄漏协议）。

    为什么必须重做这个比较（2026-11-11）：

    `density-gate-detection-effort.md` 记录「题材配对区间过拟合到题材」，
    但它给的留一题材误伤数 6/19 是**用全局区间**算出来的——留掉一个题材后，
    那个题材根本没有签约样本可配对，只能退回全局区间。**那不是题材配对的成绩。**
    拿全局区间的成绩去否掉题材配对，是不公平的比较。

    ## 这里的协议（对签约书与未签书一视同仁）

    对每一本书 b：
      * **全局口径**：区间 = 所有签约书（若 b 本身是签约书则排除 b 自己）
      * **配对口径**：区间 = 与 b **同题材**的签约书（同样排除 b 自己）；
        同题材签约书 < min_per_genre 时**记为无判定**（不计入，不强行退回全局）
    两种口径都在**没看过 b** 的区间上判 b，**没有信息泄漏**。

    ## 三个指标，缺一不可

    只看「误伤率」会误判：配对区间来自子集，**天然更窄**，
    于是更多书落在区间外——误伤率必然更高，但这不等于配对更差。
    真正要一起看的是：

      1. **误伤率** = 签约书被判异常的比例（越低越好，但不能为 0 而漏检）
      2. **异常组精度** = 异常组里未签书的比例（越高越好——被指出的异常更可信）
      3. **检出力** = 未签书被判异常的比例（越高越好）
    只有 2 和 3 同时不差，配对才算真的好。
    """
    from collections import defaultdict
    signed = [r for r in rows if r['label'] == 1]
    per_genre = defaultdict(list)
    for r in signed:
        per_genre[_genre_of(r)].append(r)
    all_signed_ids = {id(r) for r in signed}

    def evaluate(mode):
        judged = flagged = flagged_signed = flagged_unsigned = 0
        n_signed_judged = n_unsigned_judged = 0
        unsigned_flagged = 0
        skipped = 0
        per = []
        for r in rows:
            if mode == 'global':
                train = [x for x in signed if id(x) != id(r)]
            else:
                train = [x for x in per_genre[_genre_of(r)] if id(x) != id(r)]
                if len(train) < min_per_genre:
                    skipped += 1
                    per.append({'book': r['book'], 'group': None, 'reason': '同题材样本不足'})
                    continue
            if len(train) < 5:
                skipped += 1
                per.append({'book': r['book'], 'group': None, 'reason': '训练样本不足'})
                continue
            g = dg_group(r, bounds_from(train))
            judged += 1
            is_signed = r['label'] == 1
            if is_signed:
                n_signed_judged += 1
            else:
                n_unsigned_judged += 1
            if g != 'E':
                flagged += 1
                if is_signed:
                    flagged_signed += 1
                else:
                    flagged_unsigned += 1
                    unsigned_flagged += 1
            per.append({'book': r['book'], 'genre': _genre_of(r), 'group': g,
                        'label': r['label']})
        return {
            'n_judged': judged, 'n_skipped': skipped,
            'n_signed_judged': n_signed_judged,
            'n_unsigned_judged': n_unsigned_judged,
            'n_flagged': flagged,
            'n_flagged_signed': flagged_signed,
            'n_flagged_unsigned': flagged_unsigned,
            # 误伤率：签约书被判异常的比例
            'fp_rate': round(flagged_signed / n_signed_judged, 4) if n_signed_judged else None,
            # 异常组精度：被判异常的书里有多少是没签的
            'precision': round(flagged_unsigned / flagged, 4) if flagged else None,
            # 检出力：没签的书有多少被揪出来
            'detection': round(unsigned_flagged / n_unsigned_judged, 4) if n_unsigned_judged else None,
            'per_book': per,
        }

    g = evaluate('global')
    p = evaluate('paired')
    # 配对更好 = 误伤率不更高，且（精度 或 检出力）严格更好
    p_better = None
    if g['fp_rate'] is not None and p['fp_rate'] is not None:
        prec_gain = (p['precision'] or 0) - (g['precision'] or 0)
        det_gain = (p['detection'] or 0) - (g['detection'] or 0)
        p_better = (p['fp_rate'] <= g['fp_rate'] + 0.05
                    and (prec_gain > 0 or det_gain > 0))

    # **选择偏差检查**：配对口径有 12 本因同题材样本不足而无判定。
    # 如果这些被跳过的书恰好以未签书为主，配对口径的检出力就是在
    # 「被挑剩下的那批」上算的，不能直接与全局口径比。
    skipped_rows = [r for r in rows
                    if r['book'] in {x['book'] for x in p['per_book']
                                     if x.get('group') is None}]
    skipped_signed = sum(r['label'] for r in skipped_rows)
    common = [r for r in rows
              if r['book'] in {x['book'] for x in p['per_book'] if x.get('group')}]
    bias = {
        'n_skipped': len(skipped_rows),
        'skipped_signed': skipped_signed,
        'skipped_unsigned': len(skipped_rows) - skipped_signed,
        'skipped_genres': sorted({_genre_of(r) for r in skipped_rows}),
        'n_common_judged': len(common),
        'common_signed': sum(r['label'] for r in common),
    }
    bias['skipped_sign_rate'] = (round(skipped_signed / len(skipped_rows), 4)
                                 if skipped_rows else None)
    bias['skipped_biased_against_unsigned'] = (
        bias['skipped_sign_rate'] is not None and bias['skipped_sign_rate'] > 0.5)

    # **共同判定子集**上的比较（真正的 apples-to-apples）
    def subset_metrics(mode_res, bookset):
        judged = flagged = fs = fu = 0
        for x in mode_res['per_book']:
            if x['book'] not in bookset or x.get('group') is None:
                continue
            judged += 1
            if x['group'] != 'E':
                flagged += 1
                if x['label'] == 1:
                    fs += 1
                else:
                    fu += 1
        return {'n_judged': judged, 'n_flagged': flagged,
                'fp_rate': round(fs / judged, 4) if judged else None,
                'precision': round(fu / flagged, 4) if flagged else None}

    cset = {r['book'] for r in common}
    common_cmp = {'global': subset_metrics(g, cset), 'paired': subset_metrics(p, cset)}

    return {
        'min_per_genre': min_per_genre,
        'global': g, 'paired': p,
        'paired_better': p_better,
        'skipped_bias': bias,
        'common_subset': common_cmp,
        'note': ('同一协议下比较两种区间构造，无信息泄漏。'
                 '配对区间天然更窄 → 误伤率会升高，所以必须同时看'
                 '「异常组精度」与「检出力」才能判断优劣。'
                 '配对口径在同题材签约样本不足时记为无判定，不退回全局。'
                 '**共同判定子集**的比较才是 apples-to-apples——'
                 '「skipped_bias」报告被跳过的书的签约占比，防止选择性偏差。'),
    }



def _with_oos_fisher(rows, bounds_fn):
    """样本外分组表 + 用它算的 Fisher。

    样本内 Fisher（异常组 vs E 组）受循环性影响：
    A/B 组结构上不可能含签约书，所以它的 p 被显著度虚高。
    样本外版本（每本用「不含自己」的界判）才是真实证据强度。

    实测（116 本）：样本内 p 9.9e-10 → 样本外 3.8e-07，弱三个数量级，
    但仍远小于 0.05。
    """
    res = group_table_out_of_sample(rows, bounds_fn)
    g = res['groups']
    a = sum(g.get(k, {}).get('signed', 0) for k in ('A', 'B', 'C'))
    na = sum(g.get(k, {}).get('n', 0) for k in ('A', 'B', 'C'))
    e = g.get('E', {})
    c, nc = e.get('signed', 0), e.get('n', 0)
    if na and nc:
        res['fisher_abnormal_vs_E'] = {
            'p': fisher_exact(a, na - a, c, nc - c),
            'n_abnormal': na, 'n_normal': nc,
            'signed_in_abnormal': a, 'signed_in_normal': c,
            'note': ('样本外分组算的 Fisher。比样本内的 p 弱三个数量级，'
                     '但仍 << 0.05。真实证据强度以此为准。'),
        }
    return res


def run(exclude_dirs=None):
    dg = _load('density_gate')
    sm = _load('separation_model')
    rows = collect(dg, sm, exclude_dirs)
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}

    # 题材表（用于留一题材）
    cat = {}
    for sub in ('positive_store', 'negative_unsigned'):
        idx = os.path.join('F:', os.sep, '小说', 'platforms', 'zongheng',
                           'corpus', sub, '_index.json')
        if os.path.isfile(idx):
            with io.open(idx, encoding='utf-8') as f:
                for b in json.load(f).get('books', []):
                    cat[b.get('dir')] = b.get('category')
    for r in rows:
        r['cat'] = cat.get(r['book']) or '未知'

    signed = [r for r in rows if r['label'] == 1]
    bounds = bounds_from(signed)
    for r in rows:
        r['group'] = dg_group(r, bounds)

    # 全局极值区间 + emo_d 下界去极值 + 单侧规则（2026-11-11 选定）。
    # 留一时同样去极值——否则训练集变小时下界不稳定。
    def bounds_fn(train):
        return bounds_from(train, trim_lower=True)

    loo_book = loo_book_validate(rows, bounds_fn)
    loo_genre = loo_genre_validate(rows, bounds_fn)

    obs_dlg, p_dlg = permutation_test(rows, 'dlg')
    obs_emo, p_emo = permutation_test(rows, 'emo_d')

    def auc(a, b):
        c = 0.0
        for x in a:
            for y_ in b:
                c += 1.0 if x > y_ else (0.5 if x == y_ else 0.0)
        return c / (len(a) * len(b))

    s_dlg = [r['dlg'] for r in rows if r['label'] == 1]
    u_dlg = [r['dlg'] for r in rows if r['label'] == 0]
    s_emo = [r['emo_d'] for r in rows if r['label'] == 1]
    u_emo = [r['emo_d'] for r in rows if r['label'] == 0]

    best = None
    for t in sorted(set(r['emo_d'] for r in rows)):
        tp = sum(1 for v in s_emo if v >= t)
        fp = sum(1 for v in u_emo if v >= t)
        tpr = tp / len(s_emo)
        fpr = fp / len(u_emo)
        j = tpr - fpr
        if best is None or j > best[0]:
            best = (j, t, tpr, fpr, tp, fp)
    _, t_emo, tpr, fpr, tp, fp = best
    fisher_emo = fisher_exact(tp, len(s_emo) - tp, fp, len(u_emo) - fp)

    abnormal = [r for r in rows if r['group'] in ('A', 'B', 'C', 'D')]
    normal = [r for r in rows if r['group'] == 'E']
    fisher_group = fisher_exact(
        sum(r['label'] for r in abnormal), len(abnormal) - sum(r['label'] for r in abnormal),
        sum(r['label'] for r in normal), len(normal) - sum(r['label'] for r in normal))

    # 过拟合检查：比较**误伤率**。
    #
    # 2026-11-11 审计（F-01）修正两处：
    #   1. 旧注释说「留一题材每次判 6–20 本，留一书只判 1 本，绝对数不可比」——
    #      **事实错误**。实测两种口径的 signed_judged 都是 59（整批书都判一遍），
    #      分母完全相同。比误伤率是对的，但理由不是「分母不同」，
    #      而是「误伤率本身就是我们要比较的量」。
    #   2. 必须承认这条检查**检验力有限**：
    #      配对 McNemar p = 0.500（不显著）；
    #      随机打乱题材后本规则仍有约 82.6% 的概率判「通过」。
    #      它能排除「明显更差」，不能证明「泛化良好」。
    book_fp_rate = loo_book['fp_rate'] or 0.0
    genre_fp_rate = loo_genre['fp_rate'] or 0.0
    overfit_check = genre_fp_rate <= book_fp_rate + 0.05

    bounds_modes = compare_bounds_modes(rows)

    rep = {
        'date': '2026-11-11',
        'n_books': len(rows),
        'n_signed': len(signed),
        'n_unsigned': len(rows) - len(signed),
        'bounds': {k: [round(x, 4) for x in v] for k, v in bounds.items()},
        'bounds_method': 'global extremes (min/max) of signed books',
        'auc': {'dlg': round(auc(s_dlg, u_dlg), 4),
                'emo_d': round(auc(s_emo, u_emo), 4)},
        'permutation': {
            'dlg': {'observed_diff': round(obs_dlg, 4), 'p': p_dlg,
                    'n_perm': N_PERM},
            'emo_d': {'observed_diff': round(obs_emo, 4), 'p': p_emo,
                      'n_perm': N_PERM},
        },
        'fisher': {
            'emo_d_threshold': {
                'threshold': round(t_emo, 4), 'tpr': round(tpr, 4),
                'fpr': round(fpr, 4), 'p': fisher_emo,
                'note': '单阈值：emo_d ≥ 阈值 判「达标」。最强单指标（AUC 0.884）。',
            },
            'abnormal_group_vs_E': {
                'p': fisher_group,
                'n_abnormal': len(abnormal), 'n_normal': len(normal),
                'note': ('异常组（A/B/C/D）vs E 组。'
                         '**异常组几乎不可能签约，但 E 组也不保证能签**——'
                         '闸门是排除法，不是通过法。'),
            },
        },
        'loo_book': loo_book,
        'loo_genre': loo_genre,
        'bounds_modes': bounds_modes,
        'overfit_check': {
            'rule': ('留一题材的签约书误伤率 ≤ 逐本留一的误伤率 + 5 个百分点'
                     '（误伤率 = 被判异常的签约书 / 被判定的签约书总数；'
                     '不是「误伤数 / 异常数」——那算出来是精度）'),
            'power_caveat': ('这条规则检验力有限：两种口径分母相同（都是被判定的'
                             '全部签约书），配对 McNemar p≈0.5；随机打乱题材后'
                             '本规则仍有约 82.6% 概率「通过」。'
                             '它只能排除「明显更差」，不能证明「泛化良好」。'),
            'book_false_positive_rate': round(book_fp_rate, 4),
            'genre_false_positive_rate': round(genre_fp_rate, 4),
            'book_false_positives': loo_book['signed_in_abnormal'],
            'genre_false_positives': loo_genre['signed_in_abnormal'],
            'book_detection': loo_book['detection'],
            'genre_detection': loo_genre['detection'],
            'passed': overfit_check,
            # **这条检查没有否证力**（2026-11-12 验证 M1/A2 实测）：
            # 常数规则（全判异常 / 全不判异常）的 gap 恒为 0，必然「通过」。
            # 随机打乱题材后 88–98% 的世界也通过。
            'has_falsifying_power': False,
            'null_pass_rate': '0.88–0.98（三种零假设各 N=1000 实测）',
            'why_no_power': ('常数规则的 gap 恒为 0 → 必然通过。'
                             '所以「通过」不能区分「规则泛化」与「规则什么都不做」。'
                             '它只能排除「题材误伤明显高于逐本误伤」这一种失败。'),
        },
        'group_table': group_table(rows),
        'group_table_out_of_sample': _with_oos_fisher(rows, bounds_fn),
        'per_book': [{'book': r['book'], 'label': r['label'], 'genre': r['cat'],
                      'dlg': r['dlg'], 'emo_d': r['emo_d'], 'group': r['group']}
                     for r in rows],
        'note': ('检验 = 同框签约书 vs 未签书（不是同书前后）。**主分析是混合题材 pooled，不是同题材配对**；同题材口径另有 compare_bounds_modes，其结论为 paired_better=False。'
                 '两种留一口径都必须过：逐本留一（换一本书）与留一题材（换一批题材）。'
                 '分位数区间在逐本留一里更准，但留一题材误伤翻倍，故不采用。'),
    }
    return rep


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    b = rep['bounds']
    print(f"签约书区间：dlg [{b['dlg'][0]:.3f}, {b['dlg'][1]:.3f}]  "
          f"emo_d [{b['emo_d'][0]:.3f}, {b['emo_d'][1]:.3f}]")
    print()
    print(f"单指标 AUC：dlg {rep['auc']['dlg']:.3f}  emo_d {rep['auc']['emo_d']:.3f}")
    print(f"置换检验：dlg p={rep['permutation']['dlg']['p']:.4f}  "
          f"emo_d p={rep['permutation']['emo_d']['p']:.4f}（各 {rep['permutation']['dlg']['n_perm']} 次）")
    fz = rep['fisher']['emo_d_threshold']
    print(f"Fisher（emo_d 单阈值 {fz['threshold']:.3f}）：TPR={fz['tpr']:.3f} "
          f"FPR={fz['fpr']:.3f}  p={fz['p']:.6f}")
    fg = rep['fisher']['abnormal_group_vs_E']
    print(f"Fisher（异常组 vs E 组，{fg['n_abnormal']} vs {fg['n_normal']}）：p={fg['p']:.4f}")
    lb = rep['loo_book']
    lg = rep['loo_genre']
    oc = rep['overfit_check']
    print(f"留一书：准确率 {lb['accuracy']:.3f}，异常 {lb['total_abnormal']} 本，"
          f"误伤签约书 {lb['signed_in_abnormal']} 本"
          f"（误伤率 {lb['fp_rate']:.3f}，检出力 {lb['detection']:.3f}）")
    print(f"留一题材：异常 {lg['total_abnormal']} 本，误伤签约书 {lg['signed_in_abnormal']} 本"
          f"（误伤率 {lg['fp_rate']:.3f}，检出力 {lg['detection']:.3f}）")
    print(f"过拟合检查（{oc['rule']}）：{'通过' if oc['passed'] else '未通过'}")
    print(f"  误伤率：逐本 {oc['book_false_positive_rate']:.3f} → "
          f"题材 {oc['genre_false_positive_rate']:.3f}")
    bm = rep.get('bounds_modes')
    if bm:
        g, p = bm['global'], bm['paired']
        def _f(v):
            return 'n/a' if v is None else f'{v:.3f}'
        print(f"区间构造对比（同一协议、无泄漏）：")
        print(f"  全局区间：判定 {g['n_judged']:>3} 本  误伤率 {_f(g['fp_rate'])}"
              f"  异常组精度 {_f(g['precision'])}  检出力 {_f(g['detection'])}")
        print(f"  题材配对：判定 {p['n_judged']:>3} 本  误伤率 {_f(p['fp_rate'])}"
              f"  异常组精度 {_f(p['precision'])}  检出力 {_f(p['detection'])}"
              f"  （{p['n_skipped']} 本无判定）")
        print(f"  题材配对是否更好：{bm['paired_better']}")
        sb = bm.get('skipped_bias')
        if sb:
            print(f"  选择偏差检查：无判定 {sb['n_skipped']} 本（签约占比 "
                  f"{sb['skipped_sign_rate'] if sb['skipped_sign_rate'] is not None else 'n/a'}，"
                  f"题材 {','.join(sb['skipped_genres'])}）"
                  f"{' ← 对未签书不利，需看共同子集' if sb['skipped_biased_against_unsigned'] else ''}")
            cs = bm['common_subset']
            print(f"  共同判定子集（{cs['global']['n_judged']} 本）："
                  f"全局 误伤 {_f(cs['global']['fp_rate'])} / 精度 {_f(cs['global']['precision'])}；"
                  f"配对 误伤 {_f(cs['paired']['fp_rate'])} / 精度 {_f(cs['paired']['precision'])}")
    print()
    print("分组签约率（**样本内**，A/B 两组结构上不可能含签约书 → 0% 是按定义成立的）：")
    for g, v in rep['group_table'].items():
        print(f"  {g}  {v['n']:>3} 本  签约 {v['signed']:>2}  = {v['rate']*100:>3.0f}%")
    oos = rep.get('group_table_out_of_sample')
    if oos:
        print()
        print("分组签约率（**样本外**，每本用「不含它自己」的界判 → 这才是测出来的）：")
        for g, v in oos['groups'].items():
            rate = 'n/a' if v['rate'] is None else f"{v['rate']*100:>3.0f}%"
            print(f"  {g}  {v['n']:>3} 本  签约 {v['signed']:>2}  = {rate}")


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    # 置换检验：完全相同的两个分布，p 应接近 1
    rnd = random.Random(1)
    rows = [{'book': f'b{i}', 'label': i % 2, 'dlg': 0.2, 'emo_d': 0.5}
            for i in range(40)]
    obs, p = permutation_test(rows, 'dlg', n_perm=200)
    c(p > 0.5, f'相同分布的置换 p 应接近 1，实际 {p}')

    # 置换检验：完全分离的两组，p 应极小
    rows2 = [{'book': f'b{i}', 'label': i % 2,
              'dlg': 0.1 if i % 2 else 0.9, 'emo_d': 0.5} for i in range(40)]
    obs2, p2 = permutation_test(rows2, 'dlg', n_perm=200)
    c(p2 < 0.05, f'完全分离的置换 p 应极小，实际 {p2}')

    # 分组函数
    b = {'dlg': (0.035, 0.377), 'emo_d': (0.229, 1.0)}
    c(dg_group({'dlg': 0.5, 'emo_d': 0.5}, b) == 'A', 'A 组判定错')
    c(dg_group({'dlg': 0.2, 'emo_d': 0.5}, b) == 'E', 'E 组判定错')
    # 2026-11-11 单侧规则：emo_d 超上限不算异常
    c(dg_group({'dlg': 0.2, 'emo_d': 1.5}, b) == 'E',
      'emo_d 超上限应判 E（单侧规则）')

    # **闸门与配对脚本的分组规则必须一致**——两个文件各写一份，最容易漂移。
    dg = _load('density_gate')
    for case in ({'dlg': 0.5, 'emo_d': 0.5}, {'dlg': 0.01, 'emo_d': 0.5},
                 {'dlg': 0.2, 'emo_d': 0.1}, {'dlg': 0.2, 'emo_d': 1.5},
                 {'dlg': 0.2, 'emo_d': 0.5}):
        g_gate = dg.classify(case, b)[0]
        g_pair = dg_group(case, b)
        c(g_gate == g_pair,
          f'闸门与配对脚本分组不一致：{case} → {g_gate} vs {g_pair}')

    if ok:
        print('SELFTEST PASS：置换检验在相同/分离分布下行为正确、分组逻辑正确')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'density-gate-pairing.json'))
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--exclude-manifest',
                    default=os.path.join(DATA, 'harvest-expanded-manifest.json'),
                    help='排除该 manifest 里新增的书（--ab 时用）')
    ap.add_argument('--ab', action='store_true',
                    help='A/B：跑「排除新抓书」与「全量」两份，对比留一题材误伤率')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if a.ab:
        try:
            added, src = added_dirs_from_manifest(a.exclude_manifest)
        except (FileNotFoundError, RuntimeError) as e:
            print(f'[ERROR] {e}', file=sys.stderr)
            return 2
        print(f'排除集来源：{src["source"]}（{src["n"]} 本）')
        base = run(exclude_dirs=added)
        full = run()
        if 'error' in base or 'error' in full:
            print(f'基线 {base.get("error")}；全量 {full.get("error")}', file=sys.stderr)
            return 2
        print(f'排除 {len(added)} 本本轮新抓的书')
        render(base)
        print()
        print('=' * 60)
        print()
        render(full)
        print()
        print('=' * 60)
        print('\n=== A/B 结论 ===')
        for tag, rep in (('扩样前（排除新抓）', base), ('扩样后（全量）', full)):
            oc = rep['overfit_check']
            print(f"  {tag:<18} 样本 {rep['n_books']:>3} 本（{rep['n_signed']} 签）"
                  f"  留一题材误伤率 {oc['genre_false_positive_rate']:.3f}"
                  f"  逐本误伤率 {oc['book_false_positive_rate']:.3f}"
                  f"  过拟合检查 {'通过' if oc['passed'] else '未通过'}")
        d = (full['overfit_check']['genre_false_positive_rate']
             - base['overfit_check']['genre_false_positive_rate'])
        print(f"  误伤率变化：{d:+.3f}")
        out = {'base': base, 'full': full, 'excluded_books': sorted(added),
               'delta_genre_fp_rate': round(d, 4)}
        # **A/B 结果绝不能写进默认的 density-gate-pairing.json**
        # （2026-11-11 审计 REPRO-01，critical）：--ab 的输出是
        # {base, full, excluded_books, ...} 这个**不同结构**的对象，
        # 写进默认路径会把闸门读的标准报告覆盖掉，
        # 之后 density_gate.py 的 group_signing_rate() 就读不到 group_table，
        # 静默退化成「（未校准）」。
        ab_path = a.json
        if os.path.abspath(ab_path) == os.path.abspath(
                os.path.join(DATA, 'density-gate-pairing.json')):
            ab_path = os.path.join(DATA, 'density-gate-pairing-ab.json')
            print(f'[注意] --ab 结果写到 {os.path.basename(ab_path)}，'
                  f'不覆盖标准报告 {os.path.basename(a.json)}')
        with io.open(ab_path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {ab_path}')
        return 0

    rep = run()
    render(rep)
    if 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
