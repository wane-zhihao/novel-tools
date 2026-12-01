#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""style_drift.py — 章间文风漂移（**只测量，不判定**）

## 来源

纵横的拒稿理由原文是：
    「文笔表述的清晰度略有不足、**在风格上不够统一**」

「不够统一」是一个**跨章比较**的性质，不是单章统计。
现有探针（`style_probe.py`）只对单文件出数，没有章间比较。

## 测什么

对每一对相邻章节，算一组**风格向量**的差异：

    sent_len_mean      平均句长
    dialog_ratio       对白字符占比
    short_para_ratio   短段（≤12 字）占比
    de_per_1000        「的」密度
    classical_per_1000 文言虚词密度
    punct_ratio        「，」「。」「！」「？」的构成

输出：
  * 每对相邻章的余弦距离 / 欧氏距离
  * 全书漂移的最大值、中位数、发生位置
  * **不做判定**——没有校准集，任何阈值都是编的

## 边界

本工具**不声称**「漂移大就不能签约」。它只回答「这两章在哪些量上差多少」。
要变成判断，需要有 `signed vs rejected` 的样本做校准——目前没有。

## `--explain`：把「距离 3.12」落回具体段落（2026-12-01 加）

原输出只说「第3→4章距离 3.12，主因 de_per_1000 +1.8」——作者看到这个
仍然不知道该改哪一句。`--explain` 把每个贡献最大的维度**映射回具体段落**，
给出该维在两章里最极端的段落 + 连续原文摘录（12–30 字）。

仍然**不判定**：它只回答「这两段是让该维变化的代表段」，
不回答「这两段写得不好」。是否改、怎么改由作者读完原文决定。

用法：
    python style_drift.py --book "F:/小说/_调研/recovered2/重回七九年"
    python style_drift.py --book "F:/小说/works/真龙出狱" --explain
    python style_drift.py --chapters a.md b.md c.md
    python style_drift.py --selftest
"""
import argparse
import glob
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
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

CJK = re.compile(r'[\u4e00-\u9fff]')
SENT = re.compile(r'[^。！？!?…]+[。！？!?…]*')
DIALOG = re.compile(r'[“「"]([^”」"]*)[”」"]')
CLASSICAL = set('之乎者也矣焉哉其乃遂即殊甚颇皆咸悉')


def read(path):
    with open(path, 'rb') as f:
        b = f.read()
    for enc in ('utf-8', 'gb18030'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'replace')


def strip_front(t):
    t = re.sub(r'^---.*?---\s*', '', t, flags=re.S)
    return '\n'.join(l for l in t.splitlines() if not l.strip().startswith('#'))


def vec(text):
    cjk = len(CJK.findall(text))
    if cjk < 100:
        return None
    ss = [s for s in SENT.findall(text) if CJK.search(s)]
    lens = [len(CJK.findall(s)) for s in ss] or [0]
    paras = [p for p in text.splitlines() if p.strip() and CJK.search(p)]
    plens = [len(CJK.findall(p)) for p in paras] or [0]
    dlg = sum(len(CJK.findall(m)) for m in DIALOG.findall(text))
    return {
        'sent_len_mean': st.mean(lens),
        'dialog_ratio': dlg / cjk,
        'short_para_ratio': sum(1 for x in plens if x <= 12) / len(plens),
        'de_per_1000': 1000 * text.count('的') / cjk,
        'classical_per_1000': 1000 * sum(1 for c in text if c in CLASSICAL) / cjk,
        'comma_ratio': text.count('，') / max(1, text.count('，') + text.count('。')),
        'excl_per_1000': 1000 * text.count('！') / cjk,
        'quest_per_1000': 1000 * text.count('？') / cjk,
    }


KEYS = ('sent_len_mean', 'dialog_ratio', 'short_para_ratio', 'de_per_1000',
        'classical_per_1000', 'comma_ratio', 'excl_per_1000', 'quest_per_1000')

# 归一化尺度：每个量的「一个典型波动」有多大。**这是描述性参照，不是判定线。**
# 取值来自七猫 8 本签约书 + 纵横 116 本的章内观察；用于让不同量级的维度可比。
SCALE = {
    'sent_len_mean': 6.0,
    'dialog_ratio': 0.15,
    'short_para_ratio': 0.15,
    'de_per_1000': 15.0,
    'classical_per_1000': 10.0,
    'comma_ratio': 0.10,
    'excl_per_1000': 6.0,
    'quest_per_1000': 6.0,
}


def drift(a, b):
    """两章风格向量的标准化欧氏距离 + 各维贡献。"""
    out = {}
    tot = 0.0
    for k in KEYS:
        d = (b[k] - a[k]) / SCALE[k]
        out[k] = round(d, 3)
        tot += d * d
    return {'distance': round(tot ** 0.5, 3), 'per_dim': out}


# ---------------------------------------------------------------- 段落级定位
#
# 每个维度在「一段」上的取值。用于把章级标量差落回具体段落。
# 只实现能对单段算出来的维度；算不出的（如 comma_ratio 需要句数基数）
# 也照算，因为它们的定义本身与长度无关。

def para_value(para, key):
    """单段在某维上的取值；无法计算时返回 None。"""
    cjk = len(CJK.findall(para))
    if cjk < 8:
        return None
    if key == 'sent_len_mean':
        ss = [s for s in SENT.findall(para) if CJK.search(s)]
        if not ss:
            return None
        return st.mean(len(CJK.findall(s)) for s in ss)
    if key == 'dialog_ratio':
        dlg = sum(len(CJK.findall(m)) for m in DIALOG.findall(para))
        return dlg / cjk
    if key == 'short_para_ratio':
        # 单段层面退化为「是否短段」，用 0/1 表示
        return 1.0 if cjk <= 12 else 0.0
    if key == 'de_per_1000':
        return 1000 * para.count('的') / cjk
    if key == 'classical_per_1000':
        return 1000 * sum(1 for c in para if c in CLASSICAL) / cjk
    if key == 'comma_ratio':
        base = para.count('，') + para.count('。')
        return para.count('，') / max(1, base)
    if key == 'excl_per_1000':
        return 1000 * para.count('！') / cjk
    if key == 'quest_per_1000':
        return 1000 * para.count('？') / cjk
    return None


def excerpt_of(para, limit=30, floor=12):
    """取该段的原文摘录（12–30 字）。

    不足 12 字时放宽到整段，**不截成半句**——半句摘录会让人找不到位置。
    """
    body = re.sub(r'\s+', '', para)
    if len(body) <= limit:
        return body
    cut = body[:limit]
    # 尽量在标点处断开，避免半个词
    for i in range(len(cut) - 1, floor - 1, -1):
        if cut[i] in '。！？，、；：':
            return cut[:i + 1]
    return cut


def paragraphs_with_index(text):
    """返回 [(序号, 段落原文)]，跳过空段与标题行。"""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        if not CJK.search(s):
            continue
        out.append((i, s))
    return out


def explain_pair(text_a, text_b, per_dim, top_n=3, min_para_cjk=20):
    """把一对章节的维度贡献落回具体段落。

    对贡献最大的 top_n 个维度，各给出：
      * 该维在两章里的代表段（B 取极端方向、A 取反方向）
      * 段落序号、原文摘录、该段在该维上的取值

    **为什么要 `min_para_cjk`**：短对白（如「皮肉瞬间泛起灰败的尸斑！」12 字）
    在密度类维度上极易算出极端值（1000*1/12 ≈ 83），会把代表段全占满，
    让人看到的是一堆感叹句碎片而不是成段叙述。要求段落至少有 20 个汉字，
    才把它当「代表段」候选——它要代表的是叙述风格，不是单句情绪。

    该门槛只影响**定位到的段落**，不影响章级向量与距离（那两处算法不变）。
    """
    paras_a = paragraphs_with_index(text_a)
    paras_b = paragraphs_with_index(text_b)

    def eligible(paras):
        out = []
        for idx, p in paras:
            if len(CJK.findall(p)) < min_para_cjk:
                continue
            out.append((idx, p))
        return out

    pool_a, pool_b = eligible(paras_a), eligible(paras_b)
    # 合格段落太少时退回全部，宁可给出短段也不给空
    if len(pool_a) < 3:
        pool_a = paras_a
    if len(pool_b) < 3:
        pool_b = paras_b

    ranked = sorted(per_dim.items(), key=lambda kv: -abs(kv[1]))[:top_n]
    out = []
    for key, contrib in ranked:
        if abs(contrib) < 0.05:
            continue
        # `short_para_ratio` 是「段落长度分布」的统计量，落到单段只剩 0/1，
        # 两侧都会取到 0 或 1，给不出可指认的位置。宁可跳过并说明，
        # 也不输出一条「A 第5段 = 0.000 / B 第1段 = 0.000」这种看似定位、
        # 实际无信息的条目。
        if key == 'short_para_ratio':
            out.append({
                'dim': key,
                'contribution_sigma': contrib,
                'direction': '段落长度分布',
                'chapter_a': None,
                'chapter_b': None,
                'note': ('该维是段落长度分布统计，无法落到单段；'
                         '它在章级已给出（短段占比），改稿时看整章即可'),
            })
            continue
        want_high_in_b = contrib > 0      # B 比 A 高 → B 里找最高、A 里找最低

        def extreme(paras, want_high):
            best = None
            for idx, p in paras:
                val = para_value(p, key)
                if val is None:
                    continue
                score = val if want_high else -val
                if best is None or score > best[0]:
                    best = (score, idx, p, val)
            return best

        ea = extreme(pool_a, not want_high_in_b)
        eb = extreme(pool_b, want_high_in_b)
        entry = {
            'dim': key,
            'contribution_sigma': contrib,
            'direction': 'B 高于 A' if want_high_in_b else 'B 低于 A',
            'chapter_a': None,
            'chapter_b': None,
        }
        if ea:
            entry['chapter_a'] = {
                'para_index': ea[1],
                'value': round(ea[3], 3),
                'excerpt': excerpt_of(ea[2]),
            }
        if eb:
            entry['chapter_b'] = {
                'para_index': eb[1],
                'value': round(eb[3], 3),
                'excerpt': excerpt_of(eb[2]),
            }
        out.append(entry)
    return out


def chapter_files(book):
    body = os.path.join(book, '正文')
    root = body if os.path.isdir(body) else book
    return sorted(glob.glob(os.path.join(root, '*.md')))


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    t1 = ('沈括把纸拿起来，凑到灯下。纸是糙纸，边角有毛。\n'
          '“这账不对。”他说。\n') * 30
    t2 = t1
    t3 = ('他站在那里，看着远处的山，心里想着很多事情，觉得一切都很遥远，'
          '仿佛永远也走不到尽头，也许这就是命吧。\n') * 30
    v1, v2, v3 = vec(t1), vec(t2), vec(t3)
    c(v1 is not None and v3 is not None, '向量应可计算')
    d_same = drift(v1, v2)['distance']
    d_diff = drift(v1, v3)['distance']
    c(d_same == 0.0, f'相同文本距离应为 0，实际 {d_same}')
    c(d_diff > 0.5, f'明显不同文本距离应 >0.5，实际 {d_diff}')

    # 输出的每个维度都必须有名有值，不能静默丢弃
    c(set(drift(v1, v3)['per_dim']) == set(KEYS), '每维都要有输出')
    if ok:
        print('SELFTEST PASS：同文距离 0、异文距离显著、维度完整')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--chapters', nargs='*')
    ap.add_argument('--json')
    ap.add_argument('--explain', action='store_true',
                    help='把最大漂移的贡献维度落回具体段落（只定位，不判定）')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    files = a.chapters or (chapter_files(a.book) if a.book else None)
    if not files:
        ap.error('需要 --book 或 --chapters')

    vecs = []
    texts = {}
    for f in files:
        raw = strip_front(read(f))
        v = vec(raw)
        if v:
            vecs.append({'file': os.path.basename(f), **v})
            texts[os.path.basename(f)] = raw
    if len(vecs) < 2:
        print('可比较的章不足 2 章（每章至少 100 汉字）')
        return 1

    print('=== 章间文风漂移（**只测量，不判定**）===')
    print('  比较对象：%d 章' % len(vecs))
    print()
    print('%-30s %8s  %s' % ('相邻章', '距离', '最大贡献维度'))
    pairs = []
    for i in range(len(vecs) - 1):
        d = drift(vecs[i], vecs[i + 1])
        top = max(d['per_dim'], key=lambda k: abs(d['per_dim'][k]))
        pair = {'from': vecs[i]['file'], 'to': vecs[i + 1]['file'], **d}
        if a.explain:
            pair['explain'] = explain_pair(
                texts.get(vecs[i]['file'], ''),
                texts.get(vecs[i + 1]['file'], ''),
                d['per_dim'])
        pairs.append(pair)
        print('%-30s %8.3f  %s %+.2f' % (
            '%s → %s' % (vecs[i]['file'][:12], vecs[i + 1]['file'][:12]),
            d['distance'], top, d['per_dim'][top]))

    ds = [p['distance'] for p in pairs]
    mx = max(pairs, key=lambda p: p['distance'])
    print()
    print('  最大漂移 %.3f（%s → %s）' % (
        mx['distance'], mx['from'][:14], mx['to'][:14]))
    print('  中位 %.3f' % st.median(ds))
    print()
    print('  各维在最大漂移里的贡献：')
    for k, v in sorted(mx['per_dim'].items(), key=lambda kv: -abs(kv[1])):
        print('    %-20s %+.3f' % (k, v))

    if a.explain:
        print()
        print('=== 最大漂移落到具体段落（只定位，不判定）===')
        for e in (mx.get('explain') or []):
            if e.get('note'):
                print('  %s（%s，%+.2fσ）' % (
                    e['dim'], e['direction'], e['contribution_sigma']))
                print('    %s' % e['note'])
                continue
            print('  %s（%s，%+.2fσ）' % (
                e['dim'], e['direction'], e['contribution_sigma']))
            ca, cb = e.get('chapter_a'), e.get('chapter_b')
            if ca:
                print('    A 第%d段 %s = %.3f' % (
                    ca['para_index'], e['dim'], ca['value']))
                print('      「%s」' % ca['excerpt'])
            if cb:
                print('    B 第%d段 %s = %.3f' % (
                    cb['para_index'], e['dim'], cb['value']))
                print('      「%s」' % cb['excerpt'])
        if not mx.get('explain'):
            print('  （最大漂移的各维贡献都 <0.05σ，无段落可指）')

    print()
    print('=== 边界 ===')
    print('  本工具只回答「这两章在这些量上差多少」。')
    print('  它**不声称**「漂移大就不能签约」——没有 signed vs rejected 的校准样本，')
    print('  任何阈值都是编的。纵横的拒稿原话「风格不够统一」是编辑的判断，')
    print('  本工具只提供它的**可核对的那一半**（哪些量变了、变了多少）。')
    if a.explain:
        print('  `--explain` 指出的段落是「让该维变化的代表段」，')
        print('  **不是说这些段落写得不好**；改不改由作者读完原文决定。')

    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump({'chapters': vecs, 'pairs': pairs,
                       'max': mx, 'median_distance': round(st.median(ds), 3),
                       'scale_note': 'SCALE 是描述性参照，不是判定线',
                       'explain_note': ('--explain 只把维度变化落回代表段，'
                                        '不评价段落好坏、不给合格线'),
                       'boundary': '只测量不判定；无 signed vs rejected 校准'},
                      f, ensure_ascii=False, indent=1)
        print('\n[written] %s' % a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
