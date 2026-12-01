#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_c_normalized_nested.py — 归一之后还有没有指标过阶梯？（预注册实验）

预注册：`data/layout-normalization-preregistration-2026-11-13.md`
（写于 2026-11-13 01:02，本脚本在其后运行）

## 做四件事

1. **主分析**：两条归一规则 × 28 个指标，逐一过判别力阶梯
2. **嵌套验证**：外层留一书 / 留一题材，内层从 56 个（规则×指标）组合里选一个，
   只报外层成绩
3. **置换检验（含搜索）**：零假设下重复整条流程，N=1000
4. **门槛 C 复核**：在 Q 下过阶梯的，拿 S 重排再测一次

## 输出

- 文本报告
- `data/gate-c-normalized.json`

用法：
    python gate_c_normalized_nested.py
    python gate_c_normalized_nested.py --n-perm 200      # 快速跑
"""
import argparse
import glob
import io
import json
import os
import random
import re
import statistics as st
import sys
import zlib

try:
    '·—≥≤→⚠⛔'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

SENT = re.compile(r'(?<=[。！？!?])')
QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
QSPLIT = re.compile(r'(?<=[”」"])(?=(?:(?![“「"]).)*[“「"])')
DIALOG = ('“', '「', '"')
FUNC = '的了是在不我他她它你们这那就都也还又很把被给让对从向于为以而且但与所因为所以吗呢吧啊呀么之其'


def _load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        f'_nc_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ---------- 归一规则（预注册 §二）----------

def canon_quote(ps):
    """规则 Q：引号边界断段。零字符改动。"""
    out = []
    for p in ps:
        if len(QUOTED.findall(p)) > 1:
            parts = [x.strip() for x in QSPLIT.split(p) if x.strip()]
            out.extend(parts if len(parts) > 1 else [p])
        else:
            out.append(p)
    return out


def canon_sentence(ps):
    """规则 S：一句一段。零字符改动。"""
    out = []
    for p in ps:
        parts = [x.strip() for x in SENT.split(p) if x.strip()]
        out.extend(parts if parts else [p])
    return out


RULES = {'Q': canon_quote, 'S': canon_sentence}


# ---------- 28 个指标（预注册 §三）----------

def _sents(ps):
    return [x.strip() for p in ps for x in SENT.split(p) if x.strip()]


def _feats(ps):
    ss = _sents(ps)
    chars = sum(len(p) for p in ps) or 1
    n_par = len(ps) or 1
    n_sent = len(ss) or 1
    lens = [len(s) for s in ss] or [0]
    m = st.mean(lens)
    dl = [p for p in ps if any(q in p for q in DIALOG)]
    sdl = [s for s in ss if any(q in s for q in DIALOG)]
    text = ''.join(ps)
    turns = sum(len(QUOTED.findall(p)) for p in dl) / len(dl) if dl else 0.0
    short_run = best = cur = 0
    for p in ps:
        if len(p) <= 12:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    short_run = float(best)
    return {
        # A 组：按段
        'dlg': len(dl) / n_par,
        'emo_d': (sum(1 for p in dl if any(re.search(r'[！？]', mm.group(1))
                                           for mm in QUOTED.finditer(p))) / len(dl)
                  if dl else 0.0),
        'very_long_ratio': sum(1 for p in ps if len(p) >= 100) / n_par,
        'turn_per_para': turns,
        'mean_para_len': chars / n_par,
        'len_cv': (st.pstdev([len(p) for p in ps]) / (chars / n_par)) if n_par > 2 else 0.0,
        'short_ratio': sum(1 for p in ps if len(p) <= 12) / n_par,
        'short_run': short_run,
        # B 组：按句
        'sent_len_mean': m,
        'sent_len_cv': (st.pstdev(lens) / m) if m else 0.0,
        'sent_len_median': st.median(lens),
        'long_sent_40': sum(1 for x in lens if x >= 40) / n_sent,
        'long_sent_60': sum(1 for x in lens if x >= 60) / n_sent,
        'short_sent_12': sum(1 for x in lens if x <= 12) / n_sent,
        'sent_per_1k': 1000 * n_sent / chars,
        'q_sent_ratio': sum(1 for s in ss if s.rstrip().endswith(('？', '?'))) / n_sent,
        'excl_sent_ratio': sum(1 for s in ss if s.rstrip().endswith(('！', '!'))) / n_sent,
        'dialog_sent_ratio': len(sdl) / n_sent,
        'dialog_sent_len': st.mean(len(x) for x in sdl) if sdl else 0.0,
        'comma_per_sent': sum(s.count('，') for s in ss) / n_sent,
        'long_dialog_sent': (sum(1 for s in sdl if len(s) >= 60) / max(1, len(sdl))),
        # C 组：字符层
        'func_char_share': sum(1 for c in text if c in FUNC) / chars,
        'comma_per_1k': 1000 * text.count('，') / chars,
        'period_per_1k': 1000 * text.count('。') / chars,
        'ellipsis_per_1k': 1000 * text.count('…') / chars,
        'dash_per_1k': 1000 * text.count('—') / chars,
        'excl_per_1k': 1000 * text.count('！') / chars,
        'quest_per_1k': 1000 * text.count('？') / chars,
        'quote_char_share': sum(len(mm.group(1)) for mm in QUOTED.finditer(text)) / chars,
    }


METRIC_GROUP = {
    'dlg': 'A', 'emo_d': 'A', 'very_long_ratio': 'A', 'turn_per_para': 'A',
    'mean_para_len': 'A', 'len_cv': 'A', 'short_ratio': 'A', 'short_run': 'A',
}


def paras(book):
    body = os.path.join(book, '正文')
    root = body if os.path.isdir(body) else book
    out = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        with io.open(path, encoding='utf-8') as f:
            fm = False
            for line in f:
                s = line.strip()
                if s == '---':
                    fm = not fm
                    continue
                if fm or not s or s.startswith('#'):
                    continue
                out.append(s)
    return out


def genre_of(name):
    p = os.path.join(os.path.dirname(CORE), 'zongheng', 'corpus',
                     'positive_store', '_index.json')

    def _lookup(path, name):
        try:
            d = json.load(io.open(path, encoding='utf-8'))
        except (OSError, ValueError):
            return None
        for b in d.get('books', []):
            if b.get('dir') == name:
                # 2026-11-13 修：部分条目没有 store_category（正 20 本、负 29 本），
                # 只读 store_category 会让 49/116 本落进 '?'，留一题材变成
                # 「留一锅杂烩」。必须回退到 category。
                return b.get('store_category') or b.get('category') or '?'
        return None

    got = _lookup(p, name)
    if got is None:
        got = _lookup(p.replace('positive_store', 'negative_unsigned'), name)
    return got or '?'


# ---------- 阶梯 ----------

def ladder(p, n, disc):
    a = disc.mann_whitney_auc(p, n)
    sw = disc.threshold_sweep(p, n) or {}
    sp = sw.get('strict_point') or {}
    tpr, f95 = sp.get('tpr'), sp.get('fpr_upper95')
    ok = (tpr is not None and f95 is not None
          and tpr >= disc.TPR_BAR and f95 <= disc.FPR_BAR)
    return {'auc': round(a, 4) if a is not None else None,
            'auc_directed': round(max(a, 1 - a), 4) if a is not None else None,
            'tpr': tpr, 'fpr': sp.get('fpr'), 'fpr_upper95': f95,
            'passed': bool(ok)}


def load_books():
    sm = _load('separation_model')
    out = []
    for name, d, y in sm.load_samples():
        ps = paras(d)
        if ps:
            out.append({'name': name, 'y': y, 'genre': genre_of(name), 'raw': ps})
    return out


def build_matrix(books):
    """{rule: {metric: [value per book]}}"""
    out = {}
    for tag, fn in RULES.items():
        feats = [_feats(fn(b['raw'])) for b in books]
        out[tag] = {k: [f[k] for f in feats] for k in feats[0]}
    return out


def best_combo(mat, books, idx=None):
    """在给定样本上，从 规则×指标 里选 FPR95 最小（同分 TPR 大）的一个。"""
    if idx is None:
        idx = range(len(books))
    disc = _load('discrimination')
    best = None
    for rule in RULES:
        for m, vals in mat[rule].items():
            p = [vals[i] for i in idx if books[i]['y'] == 1]
            n = [vals[i] for i in idx if books[i]['y'] == 0]
            if len(p) < 5 or len(n) < 5:
                continue
            sw = disc.threshold_sweep(p, n) or {}
            sp = sw.get('strict_point') or {}
            f95 = sp.get('fpr_upper95')
            if f95 is None:
                continue
            key = (f95, -sp['tpr'])
            if best is None or key < best['key']:
                best = {'key': key, 'rule': rule, 'metric': m,
                        'threshold': (sw.get('best_j') or {}).get('threshold'),
                        'direction': sw.get('direction')}
    return best


def outer_lobo(mat, books):
    """外层留一书：内层选组合，外层只判留出本。"""
    hit = kill = n = 0
    picks = {}
    for i, held in enumerate(books):
        tr = [j for j in range(len(books)) if j != i]
        b = best_combo(mat, books, tr)
        if not b:
            continue
        picks[f"{b['rule']}:{b['metric']}"] = picks.get(f"{b['rule']}:{b['metric']}", 0) + 1
        x = mat[b['rule']][b['metric']][i]
        thr = b['threshold']
        if thr is None:
            continue
        flagged = (x > thr) if b['direction'] == 'neg_higher' else (x < thr)
        n += 1
        if held['y'] == 0 and flagged:
            kill += 1
        elif held['y'] == 1 and not flagged:
            hit += 1
    return {'hit': hit, 'kill': kill, 'n': n,
            'accuracy': round((hit + kill) / n, 4) if n else None,
            'picks': dict(sorted(picks.items(), key=lambda kv: -kv[1])[:5])}


def outer_logo(mat, books):
    """外层留一题材。"""
    genres = sorted({b['genre'] for b in books})
    lines = []
    for g in genres:
        te = [i for i, b in enumerate(books) if b['genre'] == g]
        tr = [i for i, b in enumerate(books) if b['genre'] != g]
        if len(te) < 8:
            continue
        b = best_combo(mat, books, tr)
        if not b or b['threshold'] is None:
            continue
        tp = [books[i] for i in te if books[i]['y'] == 1]
        tn = [books[i] for i in te if books[i]['y'] == 0]
        flagged = lambda x: (x > b['threshold']) if b['direction'] == 'neg_higher' \
            else (x < b['threshold'])
        vals = mat[b['rule']][b['metric']]
        h = sum(1 for i in te if books[i]['y'] == 1 and not flagged(vals[i]))
        k = sum(1 for i in te if books[i]['y'] == 0 and flagged(vals[i]))
        lines.append({'genre': g, 'rule': b['rule'], 'metric': b['metric'],
                      'threshold': b['threshold'],
                      'signed_pass': h, 'signed_total': len(tp),
                      'unsigned_kill': k, 'unsigned_total': len(tn)})
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n-perm', type=int, default=1000)
    ap.add_argument('--json', default=os.path.join(DATA, 'gate-c-normalized.json'))
    a = ap.parse_args()
    disc = _load('discrimination')

    books = load_books()
    print('样本：%d 本（%d 签 / %d 未签）' % (
        len(books), sum(1 for b in books if b['y'] == 1),
        sum(1 for b in books if b['y'] == 0)))
    print('预注册：data/layout-normalization-preregistration-2026-11-13.md')
    print()

    mat = build_matrix(books)
    TOT = sum(len(mat[r]) for r in mat)
    print('候选组合：2 条规则 × %d 指标 = %d' % (len(mat['Q']), TOT))
    print()

    rep = {'n_books': len(books), 'n_signed': sum(1 for b in books if b['y'] == 1),
           'n_unsigned': sum(1 for b in books if b['y'] == 0),
           'n_combos': TOT, 'preregistration':
           'data/layout-normalization-preregistration-2026-11-13.md',
           'main': [], 'passed_main': []}

    print('=== 1. 主分析：每条规则 × 每个指标 ===')
    for rule in RULES:
        print()
        print('  规则 %s' % ('Q 引号边界断段' if rule == 'Q' else 'S 一句一段'))
        print('  %-18s %-3s %8s %8s %6s %8s %s' % (
            '指标', '组', '有向AUC', 'TPR', 'FPR', 'FPR95', '阶梯'))
        for m in sorted(mat[rule]):
            vals = mat[rule][m]
            p = [v for v, b in zip(vals, books) if b['y'] == 1]
            n = [v for v, b in zip(vals, books) if b['y'] == 0]
            L = ladder(p, n, disc)
            g = METRIC_GROUP.get(m, 'B' if m.startswith(('sent', 'long', 'short_sent',
                                                         'q_sent', 'excl', 'dialog',
                                                         'comma_per_sent')) else 'C')
            print('  %-18s %-3s %8s %8s %6s %8s %s' % (
                m, g, L['auc_directed'], L['tpr'], L['fpr'], L['fpr_upper95'],
                'PASS' if L['passed'] else 'FAIL'))
            row = {'rule': rule, 'metric': m, 'group': g, **L}
            rep['main'].append(row)
            if L['passed']:
                rep['passed_main'].append(row)

    print()
    print('主分析过阶梯：%d / %d' % (len(rep['passed_main']), len(rep['main'])))
    for r in rep['passed_main']:
        print('  %s:%s  有向AUC %s  TPR %s  FPR95 %s' % (
            r['rule'], r['metric'], r['auc_directed'], r['tpr'], r['fpr_upper95']))

    # ---------- 嵌套 ----------
    print()
    print('=== 2. 嵌套验证（只报外层）===')
    lobo = outer_lobo(mat, books)
    print('  外层留一书：签约判对 %d / %d，未签判异常 %d / %d，合计准确率 %s' % (
        lobo['hit'], rep['n_signed'], lobo['kill'], rep['n_unsigned'], lobo['accuracy']))
    print('  内层最常选中（前 5）：')
    for k, v in lobo['picks'].items():
        print('    %-22s %d 折' % (k, v))
    logo = outer_logo(mat, books)
    print('  外层留一题材：')
    for r in logo:
        print('    %-8s 选 %s:%-16s 阈值 %.4f  签约通过 %d/%d  未签判异常 %d/%d' % (
            r['genre'], r['rule'], r['metric'], r['threshold'],
            r['signed_pass'], r['signed_total'],
            r['unsigned_kill'], r['unsigned_total']))
    rep['nested'] = {'lobo': lobo, 'logo': logo}

    # ---------- 置换（含搜索）----------
    print()
    print('=== 3. 置换检验（含 56 组合搜索）× %d ===' % a.n_perm)
    labels = [b['y'] for b in books]
    obs = best_combo(mat, books)
    obs_auc = None
    if obs:
        vals = mat[obs['rule']][obs['metric']]
        p = [v for v, y in zip(vals, labels) if y == 1]
        n = [v for v, y in zip(vals, labels) if y == 0]
        aa = disc.mann_whitney_auc(p, n)
        obs_auc = max(aa, 1 - aa)
    rng = random.Random(zlib.crc32(b'normalized-nested-v1'))
    null = []
    null_pass = 0
    for _ in range(a.n_perm):
        lab = labels[:]
        rng.shuffle(lab)
        nb = [{'y': y, 'raw': b['raw']} for b, y in zip(books, lab)]
        b2 = best_combo(mat, nb)
        if not b2:
            continue
        vals = mat[b2['rule']][b2['metric']]
        p = [v for v, y in zip(vals, lab) if y == 1]
        n = [v for v, y in zip(vals, lab) if y == 0]
        aa = disc.mann_whitney_auc(p, n)
        null.append(max(aa, 1 - aa))
        sw = disc.threshold_sweep(p, n) or {}
        sp = sw.get('strict_point') or {}
        if sp.get('fpr_upper95') and sp['fpr_upper95'] <= disc.FPR_BAR \
                and sp['tpr'] >= disc.TPR_BAR:
            null_pass += 1
    null.sort()
    ge = sum(1 for x in null if x >= obs_auc) if obs_auc else None
    print('  观测最优：%s:%s 有向AUC %.4f' % (obs['rule'], obs['metric'], obs_auc))
    if null:
        print('  零分布：中位 %.4f  p95 %.4f  max %.4f' % (
            st.median(null), null[int(.95 * len(null))], null[-1]))
        print('  「≥观测」比例 = %.4f' % (ge / len(null)))
        print('  「有任一组过阶梯」比例 = %.4f（搜索后的空通过率）' % (null_pass / len(null)))
    rep['permutation'] = {'n': a.n_perm, 'observed': obs,
                          'observed_auc': round(obs_auc, 4) if obs_auc else None,
                          'null_median': round(st.median(null), 4) if null else None,
                          'null_p95': round(null[int(.95 * len(null))], 4) if null else None,
                          'p_value': round(ge / len(null), 4) if ge is not None and null else None,
                          'null_pass_rate': round(null_pass / len(null), 4) if null else None}

    # ---------- 门槛 C 复核 ----------
    print()
    print('=== 4. 门槛 C 复核：在 Q 下过阶梯的，用 S 重排再测 ===')
    any_q = [r for r in rep['passed_main'] if r['rule'] == 'Q']
    if not any_q:
        print('  Q 下没有过阶梯的指标，无可复核。')
    cross_rule = []
    for r in any_q:
        vals = mat['S'][r['metric']]
        p = [v for v, b in zip(vals, books) if b['y'] == 1]
        n = [v for v, b in zip(vals, books) if b['y'] == 0]
        L = ladder(p, n, disc)
        cross_rule.append({'metric': r['metric'], **L})
        print('  %-18s 在 S 下 有向AUC %s TPR %s FPR95 %s → %s' % (
            r['metric'], L['auc_directed'], L['tpr'], L['fpr_upper95'],
            '仍 PASS' if L['passed'] else 'FAIL（只对某一种排版有效）'))
    # 对称地：在 S 下过阶梯的，用 Q 重排再测
    any_s = [r for r in rep['passed_main'] if r['rule'] == 'S']
    for r in any_s:
        vals = mat['Q'][r['metric']]
        p = [v for v, b in zip(vals, books) if b['y'] == 1]
        n = [v for v, b in zip(vals, books) if b['y'] == 0]
        L = ladder(p, n, disc)
        cross_rule.append({'metric': r['metric'], **L})
        print('  %-18s 在 Q 下 有向AUC %s TPR %s FPR95 %s → %s' % (
            r['metric'], L['auc_directed'], L['tpr'], L['fpr_upper95'],
            '仍 PASS' if L['passed'] else 'FAIL（只对某一种排版有效）'))
    rep['cross_rule'] = cross_rule
    robust = [r for r in rep['passed_main']
              if any(c['metric'] == r['metric'] and c['passed'] for c in cross_rule)]

    # ---------- 裁决 ----------
    print()
    print('=== 5. 裁决（按预注册 §五）===')
    n_pass = len(rep['passed_main'])
    nested_ok = True
    if lobo['accuracy'] is not None and lobo['accuracy'] < 0.6:
        nested_ok = False
    if rep['permutation'].get('null_pass_rate') is not None and \
            rep['permutation']['null_pass_rate'] > 0.05:
        nested_ok = False
    if n_pass == 0:
        verdict = 'CORPUS_EXHAUSTED'
        msg = ('归一后 0 个指标过阶梯。按预注册：这份语料判为无法支撑内容判据。')
        drift = []
        for m in mat['Q']:
            if METRIC_GROUP.get(m) == 'A':
                continue
            vq, vs = mat['Q'][m], mat['S'][m]
            rel = [abs(b - a_) / max(abs(a_), 1e-9) for a_, b in zip(vq, vs)]
            drift.append((m, st.median(rel)))
        stable = [(m, d) for m, d in drift if d <= 0.05]
        if stable:
            verdict = 'CORPUS_EXHAUSTED_STRONG'
            msg = ('归一后 0 个指标过阶梯，而 %d / %d 个 B/C 组指标在两种重排下'
                   '数值稳定（中位变化 ≤5%%）——不是指标选错，是语料没有可学的信号。'
                   % (len(stable), len(drift)))
        rep['stable_bc_metrics'] = [
            {'metric': m, 'median_rel_change': round(d, 4)} for m, d in stable]
    elif not nested_ok:
        verdict = 'SEARCH_ARTIFACT'
        msg = ('主分析有 %d 个过阶梯，但嵌套验证外层不足（留一书准确率 %s）'
               '或搜索后空通过率 %.3f > 0.05。'
               % (n_pass, lobo['accuracy'],
                  rep['permutation'].get('null_pass_rate') or 0.0))
        rep['stable_bc_metrics'] = []
    elif not robust:
        # 过阶梯的指标只在一种排版约定下成立 → 按 §4.4 不算成立
        verdict = 'LAYOUT_CONVENTION_ONLY'
        msg = ('主分析有 %d 个过阶梯，嵌套验证外层也成立（留一书 %s，'
               '置换 p = %s），**但换另一种重排就塌掉**。'
               '按预注册 §4.4：它仍只是「某一种排版约定」的指标，不是内容指标。'
               % (n_pass, lobo['accuracy'],
                  rep['permutation'].get('p_value')))
        rep['stable_bc_metrics'] = []
    else:
        verdict = 'USABLE_CANDIDATE'
        msg = ('有 %d 个指标过阶梯、嵌套外层成立、且跨重排仍成立。'
               '仍不是签约预测，需真实账本。' % len(robust))
        rep['stable_bc_metrics'] = []
    print('  %s' % verdict)
    print('  %s' % msg)
    rep['verdict'] = verdict
    rep['verdict_note'] = msg

    with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print()
    print('[written] %s' % a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
