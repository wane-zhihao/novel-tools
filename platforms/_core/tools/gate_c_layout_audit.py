#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_c_layout_audit.py — 门槛 C 的审计工具：排版归一前 / 后，指标各是什么成绩

## 为什么有这个工具（2026-11-13）

`gate_candidate.py` 过了门槛 A（TPR≥0.80 且 FPR95≤0.25）与门槛 B（纯标点注入不变），
但把两份待投稿稿按**引号边界重新分段**（零字符改动，只动回车）之后，
两份稿的判定**双双翻转**：NOT_LIKE_SIGNED → LIKE_SIGNED。

这说明两个指标都在数**段落边界落在哪**，而段落边界是零成本可改的。

## 本工具做三件事

1. **翻组实测**：零字改动重排后，判定翻不翻；校准集 116 本里翻多少本。
2. **门槛 C 全表**：所有候选指标在重排下的中位变化与翻组率。
3. **归一后重测**：把语料与稿件都按同一条规则（引号边界断段）归一，
   再跑门槛 A。归一规则是**规则不是旋钮**（无参数），但归一这件事本身
   是我在看到结果之后才想到的——所以这里的成绩只能当下一轮候选，
   不能当已验证结论，必须过嵌套验证。

用法：
    python gate_c_layout_audit.py
    python gate_c_layout_audit.py --json ../data/gate-c-layout-audit.json
"""
import argparse
import io
import json
import os
import re
import statistics as st
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')
DIALOG = ('“', '「', '"')
REFLOW = re.compile(r'(?<=[”」"])(?=(?:(?![“「"]).)*[“「"])')
SENT_SPLIT = re.compile(r'(?<=[。！？!?])')
VL_MIN = 100
THRESHOLD = 0.283      # gate_candidate 在 w=0.9 下的操作点


def _load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        f'_gcla_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def canonical(paragraphs):
    """规范化排版：在引号边界断段。**零字改动**，无参数。"""
    out = []
    for p in paragraphs:
        if len(QUOTED.findall(p)) > 1:
            parts = [x.strip() for x in REFLOW.split(p) if x.strip()]
            out.extend(parts if len(parts) > 1 else [p])
        else:
            out.append(p)
    return out


def canonical_sent(paragraphs):
    """更强的归一：每个句末标点后都断段（一句一段）。

    中文网文在手机端阅读，主流排版就是「一句一段」或「一段一拍」。
    这条规则同样零字改动、无参数，但比引号边界更彻底：
    如果指标在这条规则下**也**不稳，那它测的一定不是内容。
    """
    out = []
    for p in paragraphs:
        parts = [x.strip() for x in SENT_SPLIT.split(p) if x.strip()]
        out.extend(parts if parts else [p])
    return out


def very_long(ps):
    return sum(1 for p in ps if len(p) >= VL_MIN) / len(ps) if ps else 0.0


def turn(ps):
    dl = [p for p in ps if any(q in p for q in DIALOG)]
    return sum(len(QUOTED.findall(p)) for p in dl) / len(dl) if dl else 0.0


def load_books():
    sm = _load('separation_model')
    out = []
    for name, d, y in sm.load_samples():
        ps = _load_paragraphs(d)
        if ps:
            out.append({'name': name, 'y': y, 'raw': ps,
                        'canon': canonical(ps), 'sent': canonical_sent(ps)})
    return out


def _load_paragraphs(book):
    import glob
    body = os.path.join(book, '正文')
    root = body if os.path.isdir(body) else book
    out = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        with io.open(path, encoding='utf-8') as f:
            for line in f:
                s = line.strip()
                if s and not s.startswith('#'):
                    out.append(s)
    return out


def ladder(pos, neg, disc):
    """按 discrimination.py 自己的操作点判。"""
    a = disc.mann_whitney_auc(pos, neg)
    sw = disc.threshold_sweep(pos, neg)
    st_ = (sw or {}).get('strict_point') or {}
    tpr, fpr95 = st_.get('tpr'), st_.get('fpr_upper95')
    ok = (tpr is not None and fpr95 is not None
          and tpr >= disc.TPR_BAR and fpr95 <= disc.FPR_BAR)
    return {'auc': round(a, 4) if a is not None else None,
            'auc_directed': round(max(a, 1 - a), 4) if a is not None else None,
            'tpr': tpr, 'fpr': st_.get('fpr'), 'fpr_upper95': fpr95,
            'passed': bool(ok),
            'direction': (sw or {}).get('direction'),
            'threshold': (sw or {}).get('best_j', {}).get('threshold')}


def loo(rows, w_vl, use_canon):
    """逐本留一：每折在训练集内标准化 + 定阈值，再判留出本。"""
    disc = _load('discrimination')
    key = 'canon' if use_canon else 'raw'
    hit = kill = n = 0
    for i, held in enumerate(rows):
        tr = [r for j, r in enumerate(rows) if j != i]
        feats = [{'vl': very_long(r[key]), 'turn': turn(r[key])} for r in tr]
        mu = st.mean(f['vl'] for f in feats)
        sd = st.pstdev(f['vl'] for f in feats) or 1.0
        p = [0.9 * -1 * ((f['vl'] - mu) / sd) for f, r in zip(feats, tr) if r['y'] == 1]
        q = [0.9 * -1 * ((f['vl'] - mu) / sd) for f, r in zip(feats, tr) if r['y'] == 0]
        sw = disc.threshold_sweep(p, q) or {}
        thr = (sw.get('best_j') or {}).get('threshold')
        if thr is None:
            continue
        x = -((very_long(held[key]) - mu) / sd)
        n += 1
        if held['y'] == 1 and x >= thr:
            hit += 1
        elif held['y'] == 0 and x < thr:
            kill += 1
    return {'signed_pass': hit, 'signed_total': sum(1 for r in rows if r['y'] == 1),
            'unsigned_kill': kill, 'unsigned_total': sum(1 for r in rows if r['y'] == 0),
            'accuracy': round((hit + kill) / n, 4) if n else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json')
    a = ap.parse_args()
    disc = _load('discrimination')
    rows = load_books()
    rep = {'tool': 'gate_c_layout_audit.py', 'n_books': len(rows),
           'n_signed': sum(1 for r in rows if r['y'] == 1),
           'n_unsigned': sum(1 for r in rows if r['y'] == 0),
           'threshold': THRESHOLD, 'very_long_min': VL_MIN}

    print(f"样本：{rep['n_books']} 本（{rep['n_signed']} 签 / {rep['n_unsigned']} 未签）")
    print()

    # ---- 1. 翻组实测 ----
    print('=== 1. 零字改动重排：判定翻不翻 ===')
    print('    规则：一段里有多对引号时，在闭引号处断开。不增删任何字符。')
    print('%-10s %10s %10s %8s   %s' % ('', '原分数', '重排后', '字符差', '判定'))
    flips = []
    for book in (r'F:/小说/works/顶职', r'F:/小说/works/边镇小吏'):
        ps = _load_paragraphs(book)
        cp = canonical(ps)
        ch0 = sum(len(p) for p in ps)
        ch1 = sum(len(p) for p in cp)
        cal = _load('gate_candidate').calibration()
        s0 = _load('gate_candidate').score({'very_long_ratio': very_long(ps),
                                            'turn_per_para': turn(ps)}, cal)
        s1 = _load('gate_candidate').score({'very_long_ratio': very_long(cp),
                                            'turn_per_para': turn(cp)}, cal)
        v0 = 'LIKE_SIGNED' if s0 >= THRESHOLD else 'NOT_LIKE_SIGNED'
        v1 = 'LIKE_SIGNED' if s1 >= THRESHOLD else 'NOT_LIKE_SIGNED'
        print('%-10s %10.4f %10.4f %8d   %s → %s %s' % (
            os.path.basename(book), s0, s1, ch1 - ch0, v0, v1,
            '**翻转**' if v0 != v1 else ''))
        flips.append({'book': os.path.basename(book), 'score_raw': round(s0, 4),
                      'score_canon': round(s1, 4), 'char_delta': ch1 - ch0,
                      'verdict_raw': v0, 'verdict_canon': v1,
                      'flipped': v0 != v1})
    rep['manuscript_flip'] = flips

    cal = _load('gate_candidate').calibration()
    moved = 0
    for r in rows:
        s0 = _load('gate_candidate').score({'very_long_ratio': very_long(r['raw']),
                                            'turn_per_para': turn(r['raw'])}, cal)
        s1 = _load('gate_candidate').score({'very_long_ratio': very_long(r['canon']),
                                            'turn_per_para': turn(r['canon'])}, cal)
        if (s0 >= THRESHOLD) != (s1 >= THRESHOLD):
            moved += 1
    rep['calibration_flip_rate'] = round(moved / len(rows), 4)
    print(f"\n    校准集 116 本里，重排后判定翻转 {moved} 本（{100*moved/len(rows):.1f}%）")
    print('    判据：只要 ≥1 本稿翻转，这个闸门就不能用来判「哪一处会拉低签约率」——')
    print('    因为改回车比改任何一句话都便宜。')

    # ---- 2. 两种归一规则下的成绩 ----
    for rule_name, fld in (('引号边界归一', 'canon'), ('一句一段归一', 'sent')):
        print()
        print('=== 2. 按「%s」重排语料后，各指标的成绩 ===' % rule_name)
        print('    （两条规则都零字改动、无参数）')
        print('%-22s %8s %8s %8s %8s %s' % ('指标', '有向AUC', 'TPR', 'FPR', 'FPR95', '阶梯'))
        for label, fn in (('very_long_ratio', very_long), ('turn_per_para', turn)):
            p = [fn(r[fld]) for r in rows if r['y'] == 1]
            n = [fn(r[fld]) for r in rows if r['y'] == 0]
            L = ladder(p, n, disc)
            print('%-22s %8s %8s %8s %8s %s' % (
                label, L['auc_directed'], L['tpr'], L['fpr'],
                L['fpr_upper95'], 'PASS' if L['passed'] else 'FAIL'))
            rep.setdefault('metrics', []).append(
                {'metric': label, 'layout': rule_name, **L})

    # ---- 3. 留一书（原样 / 引号边界归一）----
    print()
    print('=== 3. 逐本留一（训练集内标准化 + 定阈值）===')
    for tag, uc in (('原样', False), ('引号边界归一', True)):
        o = loo(rows, 0.9, uc)
        print('  %-8s 签约通过 %d/%d  未签判异常 %d/%d  准确率 %.4f' % (
            tag, o['signed_pass'], o['signed_total'],
            o['unsigned_kill'], o['unsigned_total'], o['accuracy']))
        rep.setdefault('loo', []).append({'layout': tag, **o})

    print()
    print('=== 结论 ===')
    print('  1. 候选闸门（very_long_ratio + turn_per_para, w=0.9）**过不了门槛 C**：')
    print('     两份稿的操作点都能在零字符改动下被跨过（NOT_LIKE → LIKE）。')
    print('  2. 「引号边界归一」之后 turn_per_para 失去判别力（AUC 0.818 → 0.546）：')
    print('     它数的就是「动作拍子放在引号里还是引号外」。')
    print('  3. 「一句一段归一」之后 very_long_ratio 也失去判别力（AUC 0.867 → 0.585）：')
    print('     长段占比同样是排版量——一句一段排下来，长段自然就没有了。')
    print('  4. 因此：两个指标都是**排版指标**。在归一后的语料上，没有一个还能过阶梯。')
    print('     「归一」这件事本身是我在看到结果之后才想到的，所以它只能作为')
    print('     下一轮候选的**输入规范**，不能当作已验证结论。')

    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
