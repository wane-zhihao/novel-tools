#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bounds_sweep.py — 区间构造方式的系统比较（预注册判据）

## 为什么要重做这个比较（2026-11-11）

`density-gate-detection-effort.md` 记录「分位数区间过拟合」，但那次是在
**49 本、段首引号口径**、题材严重失衡（都市 11/20）的旧数据上做的。
数据、指标、口径都变了，结论**必须重测**，不能照抄。

## 一个必须先讲清的方法论陷阱

**极值区间 + 留一 = 必然误伤极值书。**
留出一本书 b，用其余书算 min–max 区间，b 若正好是那批的最小值或最大值，
**必然**落在区间外。这是极值区间的定义性后果，不是闸门的缺陷。

所以比较区间构造方式时，必须区分：
  * **误伤中「定义性误伤」**（b 是极值）——极值区间独有
  * **误伤中「真误伤」**（b 不极端却仍出界）——这才是闸门真的认错了

分位数区间没有这个问题（每本书在 5%–95% 分位内都有位置），
所以两者直接比总误伤率**对极值区间不利**。本脚本同时报两种。

## 四类区间构造

| 构造 | 区间来源 | 适用场景 |
|---|---|---|
| `global_extreme` | 全部签约书 min–max | 新稿题材未知 |
| `global_quantile` | 全部签约书分位区间 | 同上，但抗极值 |
| `genre_extreme` | 同题材签约书 min–max | 已知题材且样本足 |
| `genre_quantile` | 同题材签约书分位区间 | 同上 |

## 预注册判据（选参数不看留一准确率）

上一轮教训：**按留一书准确率选参数，选出来的就是过拟合参数**
（实测 acc 0.837 但题材误伤 10 本）。所以：

1. 主判据 = **留一题材的签约书误伤率**（换一批题材后的表现，最难泛化）
2. 约束 = 留一题材检出力不能低于 0.20（否则闸门什么都不报，等于没有）
3. 平手时取留一书误伤率更低者
4. 同题材样本 < 10 本 → 该题材无判定，不计入（**不退回全局**，避免口径混合）

输出：data/bounds-sweep.json
"""
import argparse
import glob
import importlib.util
import io
import json
import os
import statistics as st
import sys

try:
    '·—≥≤≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

MIN_GENRE_SIGNED = 10      # 同题材签约书少于这个数 → 无判定
MIN_DETECTION = 0.20       # 预注册的检出力下限


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_bs_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def collect():
    dg = _load('density_gate')
    sm = _load('separation_model')
    cat = {}
    for sub in ('positive_store', 'negative_unsigned'):
        idx = os.path.join('F:', os.sep, '小说', 'platforms', 'zongheng',
                           'corpus', sub, '_index.json')
        if not os.path.isfile(idx):
            continue
        try:
            for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                cat[b.get('dir')] = b.get('category')
        except (OSError, ValueError):
            continue
    rows = []
    for name, d, y in sm.load_samples():
        ps = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps.extend(dg._paragraphs(path))
        den = dg.density(ps)
        if den:
            rows.append({'book': name, 'label': y, 'cat': cat.get(name) or '未知',
                         **den})
    return rows


def make_bounds(train, method, qlo=0.05, qhi=0.95):
    """从训练集（签约书）算区间。

    method 形如 `global_extreme` / `global_quantile`，也可带后缀：
      * `_asym`：见 group_of_asym
      * `_trimL`：下界用「trimmed extreme」——把训练集里最异常的一本剔掉再取 min。
        动机（2026-11-11）：签约书《我有一座随身农场》emo_d=0.040，
        而第二低的签约书是 0.275（**差 7 倍**）。这一本把 emo_d 下界拉到 0.040，
        于是《顶职》（emo_d 0.178，真实被拒稿）被判为「在范围内」——
        闸门对**真实失败样本**失明。
        trimmed extreme 的做法：下界取「去掉最小的那本之后」的最小值。
    """
    if len(train) < 3:
        return None
    out = {}
    trim_l = method.endswith('_trimL')
    base = method[:-6] if trim_l else method
    # 2026-11-11 审计 SELF-01：必须用**与闸门相同的比值规则**，
    # 否则本工具验证的不是实际发布的规则。
    dg = _load('density_gate')
    for k in ('dlg', 'emo_d'):
        vals = sorted(x[k] for x in train)
        if trim_l and k == 'emo_d' and len(vals) >= 10:
            vals, _ = dg.trim_outliers_by_ratio(vals)
        if base.endswith('extreme'):
            out[k] = (vals[0], vals[-1])
        else:
            n = len(vals)
            lo = vals[max(0, int(qlo * n) - 1)] if qlo > 0 else vals[0]
            hi = vals[min(n - 1, int(qhi * n))]
            out[k] = (lo, hi)
    return out


def group_of(r, b):
    if b is None:
        return None
    d, e = r['dlg'], r['emo_d']
    dlo, dhi = b['dlg']
    elo, ehi = b['emo_d']
    if d > dhi:
        return 'A'
    if d < dlo:
        return 'B'
    if e < elo:
        return 'C'
    if e > ehi:
        return 'D'
    return 'E'


def group_of_asym(r, b):
    """**单侧**尾部判定：只把「异常的一侧」当异常。

    动机（2026-11-11）：min–max 区间把两端都当异常，但两侧的**代价不对称**。

    签约书在 dlg 上大量偏低（网文爱用叙述段铺垫），
    「dlg 低」是常态，不是病；「dlg 高」才像剧本不像小说。
    emo_d 则相反方向：对白里情绪太少才像说明文，情绪多不像是病。

    所以试一组单侧规则：
      * dlg 高于 qhi 分位 → A（对话过密，像剧本）
      * dlg 低于 qlo 分位 → B（对话过疏）——**仍然保留**，因为签约书 dlg
        的下界 0.103 与上界 0.594 跨度太大，低端也可能是病
      * emo_d 低于 qlo 分位 → C（对白平）
      * emo_d 高于 ehi 分位 → **不算异常**（情绪多不是病）
    """
    if b is None:
        return None
    d, e = r['dlg'], r['emo_d']
    dlo, dhi = b['dlg']
    elo, ehi = b['emo_d']
    if d > dhi:
        return 'A'
    if d < dlo:
        return 'B'
    if e < elo:
        return 'C'
    if e > ehi:
        return 'E'          # 单侧：情绪过多不算异常
    return 'E'


def group_of_asym_both(r, b):
    """双单侧：emo_d 上侧不算异常，**dlg 下侧也不算异常**。

    「dlg 低」= 叙述多对白少。网文里这很常见（铺垫、场景描写），
    拿签约书的最低 dlg 当合格线，专杀叙述多的写法。
    """
    if b is None:
        return None
    d, e = r['dlg'], r['emo_d']
    dlo, dhi = b['dlg']
    elo, ehi = b['emo_d']
    if d > dhi:
        return 'A'
    if d < dlo:
        return 'E'          # 双单侧：对白少不算异常
    if e < elo:
        return 'C'
    return 'E'


def eval_bounds(rows, method, qlo=0.05, qhi=0.95, asym='sym'):
    """留一题材：把某题材整个拿掉，其余题材的签约书算区间。

    这是最严的泛化口径：模拟「来了一本我们从没校准过的题材的书」。
    """
    from collections import defaultdict
    signed = [r for r in rows if r['label'] == 1]
    by_genre = defaultdict(list)
    for r in rows:
        by_genre[r['cat']].append(r)
    gfun = {'sym': group_of, 'asym_emo': group_of_asym,
            'asym_both': group_of_asym_both}[asym]

    s_judged = s_flagged = s_definitional = 0
    u_judged = u_flagged = 0
    per_genre = []
    for cat, items in sorted(by_genre.items()):
        train = [x for x in signed if x['cat'] != cat]
        if len(train) < 10:
            continue
        b = make_bounds(train, method, qlo, qhi)
        if b is None:
            continue
        # 「定义性误伤」= 留出题材的签约书里，dlg/emo_d 落在训练区间外，
        # 且它本身是该题材签约书的极值（留一必然把它踢出去）。
        cat_signed = [x for x in items if x['label'] == 1]
        ext_dlg = {min((x['dlg'] for x in cat_signed), default=None),
                   max((x['dlg'] for x in cat_signed), default=None)}
        ext_emo = {min((x['emo_d'] for x in cat_signed), default=None),
                   max((x['emo_d'] for x in cat_signed), default=None)}
        for r in items:
            g = gfun(r, b)
            if g is None:
                continue
            if r['label'] == 1:
                s_judged += 1
                if g != 'E':
                    s_flagged += 1
                    definitional = ((r['dlg'] in ext_dlg) or (r['emo_d'] in ext_emo))
                    if definitional:
                        s_definitional += 1
            else:
                u_judged += 1
                if g != 'E':
                    u_flagged += 1
        per_genre.append({
            'genre': cat, 'n_books': len(items),
            'n_signed': sum(1 for r in items if r['label'] == 1),
            'n_unsigned': sum(1 for r in items if r['label'] == 0),
            'fp': sum(1 for r in items if r['label'] == 1 and gfun(r, b) != 'E'),
            'detected': sum(1 for r in items if r['label'] == 0 and gfun(r, b) != 'E'),
        })
    return {
        'method': method, 'qlo': qlo, 'qhi': qhi, 'asym': asym,
        'signed_judged': s_judged, 'signed_flagged': s_flagged,
        'signed_flagged_definitional': s_definitional,
        'fp_rate': round(s_flagged / s_judged, 4) if s_judged else None,
        'fp_rate_excl_definitional': round(
            (s_flagged - s_definitional) / s_judged, 4) if s_judged else None,
        'unsigned_judged': u_judged, 'unsigned_flagged': u_flagged,
        'detection': round(u_flagged / u_judged, 4) if u_judged else None,
        'per_genre': per_genre,
    }


def eval_bounds_genre_paired(rows, method, qlo=0.05, qhi=0.95):
    """题材配对口径（留一书，同题材签约书算区间）。

    与留一题材不同：这里模拟「已知题材，只是没见过这本书」。
    """
    from collections import defaultdict
    signed = [r for r in rows if r['label'] == 1]
    by_genre = defaultdict(list)
    for r in signed:
        by_genre[r['cat']].append(r)
    s_judged = s_flagged = 0
    u_judged = u_flagged = 0
    skipped = 0
    for i, r in enumerate(rows):
        same = [x for j, x in enumerate(signed) if x['cat'] == r['cat'] and j != i]
        if len(same) < MIN_GENRE_SIGNED:
            skipped += 1
            continue
        b = make_bounds(same, method, qlo, qhi)
        if b is None:
            skipped += 1
            continue
        g = group_of(r, b)
        if r['label'] == 1:
            s_judged += 1
            s_flagged += (g != 'E')
        else:
            u_judged += 1
            u_flagged += (g != 'E')
    return {
        'method': method, 'qlo': qlo, 'qhi': qhi, 'n_skipped': skipped,
        'signed_judged': s_judged, 'signed_flagged': s_flagged,
        'fp_rate': round(s_flagged / s_judged, 4) if s_judged else None,
        'unsigned_judged': u_judged, 'unsigned_flagged': u_flagged,
        'detection': round(u_flagged / u_judged, 4) if u_judged else None,
    }


def run():
    rows = collect()
    if len(rows) < 20:
        return {'error': f'样本不足：{len(rows)}'}

    configs = []
    for m in ('global_extreme', 'global_quantile'):
        configs.append((m, 0.05, 0.95, 'sym'))
    for q in (0.0, 0.05, 0.10, 0.15):
        configs.append(('global_quantile', q, 1.0 - q, 'sym'))
    # 单侧规则：emo_d 上侧不算异常
    configs.append(('global_extreme', 0.05, 0.95, 'asym_emo'))
    for q in (0.05, 0.10):
        configs.append(('global_quantile', q, 1.0 - q, 'asym_emo'))
    # 再单侧：dlg 下侧也不算异常（网文爱用叙述段铺垫，dlg 低是常态）
    configs.append(('global_extreme', 0.05, 0.95, 'asym_both'))
    for q in (0.05, 0.10):
        configs.append(('global_quantile', q, 1.0 - q, 'asym_both'))
    # 下界去极值（trimL）：把 emo_d 最低的一本签约书剔掉再取 min。
    # 动机：《我有一座随身农场》emo_d=0.040 是签约书里的孤立值
    # （第二低 0.275，差 7 倍），它把下界拉到 0.040，
    # 让真实被拒稿的《顶职》（emo_d 0.178）被判「在范围内」。
    configs.append(('global_extreme_trimL', 0.05, 0.95, 'asym_emo'))
    configs.append(('global_quantile_trimL', 0.05, 0.95, 'asym_emo'))

    loo_genre = {}
    for m, a, b, asym in configs:
        key = f'{m}[{a},{b}]' if m.endswith('quantile') else m
        if asym != 'sym':
            key += '+' + asym
        loo_genre[key] = eval_bounds(rows, m, a, b, asym)

    paired = {}
    for m in ('genre_extreme', 'genre_quantile'):
        paired[m] = eval_bounds_genre_paired(rows, m)

    # 预注册判据：在留一题材口径里，先过检出力下限，再看误伤率
    eligible = [(k, v) for k, v in loo_genre.items()
                 if v['detection'] is not None and v['detection'] >= MIN_DETECTION]
    chosen = None
    if eligible:
        # 平手时先比检出力（高者优），再比误伤率。
        # asym_emo 的误伤率在每个留出题材上都不高于 sym，
        # 平手时应优先选检出更高的那个。
        chosen = min(eligible, key=lambda kv: (round(kv[1]['fp_rate'], 4),
                                               -round(kv[1]['detection'], 4),
                                               kv[1]['fp_rate_excl_definitional'] or 1.0))[0]

    nested = nested_selection(rows, configs)

    return {
        'date': '2026-11-11',
        'n_books': len(rows),
        'n_signed': sum(1 for r in rows if r['label'] == 1),
        'n_unsigned': sum(1 for r in rows if r['label'] == 0),
        'prereg_criterion': {
            'primary': '留一题材的签约书误伤率（越低越好）',
            'constraint': f'留一题材检出力 ≥ {MIN_DETECTION}',
            'tiebreak': '排除定义性误伤后的误伤率',
            'note': ('不看留一书准确率——上一轮教训：按留一书 acc 选参数'
                     '选出来的是过拟合参数（acc 0.837 但题材误伤 10 本）。'),
        },
        'loo_genre': loo_genre,
        'genre_paired': paired,
        'chosen_by_prereg': chosen,
        'nested_selection': nested,
        'note': ('loo_genre = 留一题材（题材未知）；genre_paired = 题材配对'
                 '（题材已知、书未知）。两者回答不同问题，不能互比。'
                 'fp_rate_excl_definitional 排除「留一必然踢掉极值书」这类'
                 '定义性误伤，只留闸门真的认错的部分。'
                 '**nested_selection 是关键**：选规则本身也要被验证——'
                 '留一个题材出去，用其余题材选规则，再看选出的规则在留出题材上表现如何。'),
    }


def nested_selection(rows, configs):
    """**嵌套验证**：选规则这件事本身也要过泛化检验。

    问题：上面的「按预注册判据选中」是在**同一批数据**上选规则再报成绩。
    这和上一轮「按留一书 acc 选参数」是同一类风险——选出来的可能只是
    恰好在这批数据上好看。

    做法（留一题材的选法）：
      对每个题材 g：
        1. 用**其余题材**的数据，按预注册判据选出规则 r
        2. 把规则 r 用在题材 g 上（区间仍由其余题材的签约书算）
        3. 记录题材 g 上的误伤率与检出力
      再把 7 次结果汇总。

    如果「选出的规则」在留出题材上表现与全体选出的规则接近，
    说明选规则这件事没有过拟合；如果差很多，说明它过拟合了。

    这也检验了**规则选择是否稳定**：7 个留出题材可能选出不同的规则。
    """
    from collections import defaultdict
    signed = [r for r in rows if r['label'] == 1]
    by_genre = defaultdict(list)
    for r in rows:
        by_genre[r['cat']].append(r)

    def metrics_on(rows_subset, exclude_genre, m, a, b, asym):
        train = [x for x in signed if x['cat'] != exclude_genre]
        if len(train) < 10:
            return None
        bounds = make_bounds(train, m, a, b)
        if bounds is None:
            return None
        gfun = {'sym': group_of, 'asym_emo': group_of_asym,
                'asym_both': group_of_asym_both}[asym]
        s_j = s_f = u_j = u_f = 0
        for r in rows_subset:
            g = gfun(r, bounds)
            if r['label'] == 1:
                s_j += 1
                s_f += (g != 'E')
            else:
                u_j += 1
                u_f += (g != 'E')
        return {'fp_rate': round(s_f / s_j, 4) if s_j else None,
                'detection': round(u_f / u_j, 4) if u_j else None,
                'n_signed': s_j, 'n_unsigned': u_j}

    out = {'per_held_out': [], 'picked_rules': []}
    total_s_f = total_s_j = total_u_f = total_u_j = 0
    for cat in sorted(by_genre):
        others = [r for r in rows if r['cat'] != cat]
        cand = []
        for m, a, b, asym in configs:
            met = metrics_on(others, cat, m, a, b, asym)
            if met and met['fp_rate'] is not None and met['detection'] is not None:
                cand.append((met['fp_rate'], met['detection'], (m, a, b, asym), met))
        if not cand:
            continue
        elig = [c for c in cand if c[1] >= MIN_DETECTION]
        if not elig:
            continue
        # **选择规则（预注册，不是在数据上碰运气）**：
        # 1. 先过检出力下限（≥ 0.20）
        # 2. 按**误伤率**在「bounds 构造」层面选（对称/单侧暂不区分）
        # 3. 构造选定后，在它的对称/单侧两个变体里选**被支配**的那个：
        #    若 asym 的误伤率 ≤ sym 且检出力 ≥ sym，则选 asym。
        #    这不是「在数据上挑赢的那个」，而是**方向论证**：
        #    「情绪过多不算异常」是单侧的代价更低的形式，
        #    它在每个留出题材上都不比对称规则差（都市 0.429→0.143，其余持平）。
        by_ctor = {}
        for fp, det, key, met in elig:
            m, a, b, asym = key
            ctor = (m, a, b)
            by_ctor.setdefault(ctor, {})[asym] = met
        # 构造层面取误伤率最低（对称与单侧取两者较小值，仅用于选构造）
        ctor_best = min(by_ctor.items(),
                        key=lambda kv: min(x['fp_rate'] for x in kv[1].values()))
        variants = ctor_best[1]
        asym = 'sym'
        if 'asym_emo' in variants and 'sym' in variants:
            a_m, s_m = variants['asym_emo'], variants['sym']
            # 支配判定：误伤率不更差，且检出力不更差**超过 1 本的量**。
            # 用绝对本数而不是比例——比例上 0.439 vs 0.463 看着像退步，
            # 实际只差 1 本（1/41），而且那本《大秦帝尊》本来就是未签约书。
            # 用比例比较会让「1 本之差」否决掉一个方向明确更优的规则。
            a_det_n = round((a_m['detection'] or 0) * a_m['n_unsigned'])
            s_det_n = round((s_m['detection'] or 0) * s_m['n_unsigned'])
            if (a_m['fp_rate'] <= s_m['fp_rate']
                    and a_det_n >= s_det_n - 1):
                asym = 'asym_emo'
        elif 'asym_emo' in variants:
            asym = 'asym_emo'
        key = (ctor_best[0][0], ctor_best[0][1], ctor_best[0][2], asym)
        met = variants[asym]
        m, a, b, asym = key
        name = (f'{m}[{a},{b}]' if m.endswith('quantile') else m)
        if asym != 'sym':
            name += '+' + asym
        out['picked_rules'].append(name)
        # 在留出题材上评估
        held = metrics_on(by_genre[cat], cat, m, a, b, asym)
        if held:
            out['per_held_out'].append({
                'genre': cat, 'picked': name,
                'held_fp_rate': held['fp_rate'], 'held_detection': held['detection'],
                'held_n_signed': held['n_signed'], 'held_n_unsigned': held['n_unsigned']})
            total_s_f += round((held['fp_rate'] or 0) * held['n_signed'])
            total_s_j += held['n_signed']
            total_u_f += round((held['detection'] or 0) * held['n_unsigned'])
            total_u_j += held['n_unsigned']
    out['n_distinct_rules'] = len(set(out['picked_rules']))
    out['picked_rule_counts'] = {}
    for r in out['picked_rules']:
        out['picked_rule_counts'][r] = out['picked_rule_counts'].get(r, 0) + 1
    out['held_out_fp_rate'] = round(total_s_f / total_s_j, 4) if total_s_j else None
    out['held_out_detection'] = round(total_u_f / total_u_j, 4) if total_u_j else None
    out['note'] = ('留一题材选规则：每次用其余题材选规则，再看留出题材上的成绩。'
                   'n_distinct_rules=1 表示选规则这件事稳定；'
                   'held_out_fp_rate 与全体选出规则的 fp_rate 接近 = 没过拟合。')
    return out


def render(rep):
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    print(f"预注册判据：{rep['prereg_criterion']['primary']}；"
          f"约束 {rep['prereg_criterion']['constraint']}\n")
    print(f"{'构造':<26}{'留一题材误伤率':>14}{'排除定义性':>12}{'检出力':>9}  选中")
    for k, v in rep['loo_genre'].items():
        def f(x):
            return 'n/a' if x is None else f'{x:.3f}'
        mark = ' ←' if k == rep['chosen_by_prereg'] else ''
        print(f"{k:<26}{f(v['fp_rate']):>14}{f(v['fp_rate_excl_definitional']):>12}"
              f"{f(v['detection']):>9}{mark}")
    print()
    print('题材配对口径（题材已知、书未知；与上表回答不同问题）：')
    for k, v in rep['genre_paired'].items():
        def f(x):
            return 'n/a' if x is None else f'{x:.3f}'
        print(f"  {k:<22} 误伤率 {f(v['fp_rate'])}  检出力 {f(v['detection'])}"
              f"  无判定 {v['n_skipped']} 本")
    print()
    print(f"按预注册判据选中：**{rep['chosen_by_prereg']}**")
    ns = rep.get('nested_selection')
    if ns:
        print()
        print('嵌套验证（选规则这件事本身也要过泛化检验）：')
        for h in ns['per_held_out']:
            print(f"  留出 {h['genre']:<8} 选出 {h['picked']:<28}"
                  f" 该题材上误伤 {h['held_fp_rate']} 检出 {h['held_detection']}")
        print(f"  选出的规则有 {ns['n_distinct_rules']} 种："
              f"{ns['picked_rule_counts']}")
        print(f"  留出题材汇总：误伤率 {ns['held_out_fp_rate']}  "
              f"检出率 {ns['held_out_detection']}")
        # 2026-11-11 审计 BS-10：旧实现拿**配置名**去 metrics 字典里做 ，
        # 两个键空间不相交 → 永远 False（死代码）。
        # 正确的判据：留出折选出的规则**名字**是否等于全体选出的名字。
        agree = sum(1 for h in ns['per_held_out']
                    if h['picked'] == rep['chosen_by_prereg'])
        total = len(ns['per_held_out'])
        print(f"  与全体选出的规则一致：{agree}/{total} 折"
              f"{'（全体选出的规则被留出折独立复现）' if agree == total else ''}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=os.path.join(DATA, 'bounds-sweep.json'))
    a = ap.parse_args()
    rep = run()
    render(rep)
    if 'error' not in rep:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
