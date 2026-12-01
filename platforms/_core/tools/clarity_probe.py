#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清晰度探针：量化「读者要费多少力才能看懂」
指标对应编辑话术里的「表述清晰度不足」
"""
import re, sys, os, json, statistics as st
from pathlib import Path

PRON = re.compile(r'^(他|她|它|他们|她们|那人|这人|对方|车上的人|后头的人)')
SPEECH = re.compile(r'(说|问|答|道|喊|叫|回|应|嘟囔|嘀咕|接话|开口|低声|高声|嗓子)')
QUOTE = re.compile(r'[“"「][^”"」]{1,200}[”"」]')
CJK = re.compile(r'[\u4e00-\u9fff]')
NAME = re.compile(r'[\u4e00-\u9fff]{2,3}(?=(说|问|答|道|把|从|在|没|的|走|站|看))')


def cjk(s):
    return len(CJK.findall(s))


def probe(path):
    import style_probe as _sp
    raw, _enc = _sp.read_text(path)
    body = re.sub(r'^---.*?---', '', raw, flags=re.S)
    body = re.sub(r'^#.*$', '', body, flags=re.M)
    paras = [p.strip() for p in body.split('\n') if p.strip()]
    total = sum(cjk(p) for p in paras)

    # 1) 段落首句以代词开头 → 指代不明风险
    pron_start = 0
    for p in paras:
        first = re.split(r'[。！？]', p)[0]
        if PRON.match(first.strip()):
            pron_start += 1

    # 2) 对话归属距离：引号段落距最近"有人名或说话动词"的段落有多远
    q_idx = [i for i, p in enumerate(paras) if QUOTE.search(p)]
    attr_idx = [i for i, p in enumerate(paras) if SPEECH.search(p) or NAME.search(p)]
    lags, far = [], 0
    for i in q_idx:
        if not attr_idx:
            far += 1
            continue
        d = min(abs(i - j) for j in attr_idx)
        lags.append(d)
        if d > 1:
            far += 1

    # 3) 句长分布
    sents = [s.strip() for s in re.split(r'[。！？…]+', body) if cjk(s) > 0]
    lens = [cjk(s) for s in sents]
    lens_sorted = sorted(lens)

    # 4) 连续短句链（≥5 句都 <10 字）
    run = best = 0
    for n in lens:
        run = run + 1 if n < 10 else 0
        best = max(best, run)

    # 5) 信息密度：每 1000 字出现的数字/专名
    nums = len(re.findall(r'[一二三四五六七八九十百千0-9]+(?=[块米平人年元角口])', body))
    names = len(set(NAME.findall(body)))

    return {
        'file': os.path.basename(path)[:26],
        'visible': total,
        'paras': len(paras),
        'pron_start_ratio': round(pron_start / max(len(paras), 1), 3),
        'quote_paras': len(q_idx),
        'attr_lag_median': round(st.median(lags), 1) if lags else 0,
        'far_attr_ratio': round(far / max(len(q_idx), 1), 3),
        'sent_p50': lens_sorted[len(lens_sorted) // 2] if lens_sorted else 0,
        'sent_p90': lens_sorted[int(len(lens_sorted) * 0.9)] if lens_sorted else 0,
        'sent_max': max(lens) if lens else 0,
        'short_chain_max': best,
        'numbers_per_1000': round(nums / max(total, 1) * 1000, 1),
        'distinct_names': names,
    }


def main():
    files = sys.argv[1:]
    # **参数校验**（2026-11-29 修）。
    #
    # 旧实现直接 `files = sys.argv[1:]` 然后逐个 probe：
    #   · `--help` 被当成文件名 → `FileNotFoundError: '--help'` + 原始 traceback
    #   · 无参数 → `rows` 为空 → `rows[0]` 抛 `IndexError`
    #
    # 探针是给 judge/编排者调的，报错必须是「怎么用」而不是 traceback。
    # （同一批修复：clarity_org_probe / style_probe / clarity_probe）
    _usage = ("usage: python clarity_probe.py <file.md> [...]\n"
              "输出：清晰度与可读性指标（句长/段长/对话占比等）")
    if not files or any(a in ("-h", "--help") for a in files):
        print(_usage)
        return 0
    _missing = [f for f in files if not Path(f).is_file()]
    if _missing:
        print(f"错误：文件不存在 {_missing[:3]}\n{_usage}")
        return 2
    rows = [probe(f) for f in files]
    if not rows:
        print(f"错误：没有可分析的内容\n{_usage}")
        return 2
    keys = list(rows[0].keys())[1:]
    w = 20
    print('指标'.ljust(w) + ''.join(r['file'][:20].ljust(22) for r in rows))
    for k in keys:
        print(k.ljust(w) + ''.join(str(r[k]).ljust(22) for r in rows))
    print('\n' + json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    # **必须用 `sys.exit()` 传递返回值**（2026-11-29 修）。
    sys.exit(main())
