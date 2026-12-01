#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""文风探针：量化「清晰度」与「风格统一」的可测指标
用法: python style_probe.py <file1.md> [file2.md ...]
"""
import re, sys, os, json, statistics as st
from pathlib import Path
from collections import Counter

SENT_SPLIT = re.compile(r'[。！？…]+|(?<=[”"])\s*$')
CJK = re.compile(r'[\u4e00-\u9fff]')
DIALOG = re.compile(r'[“"「][^”"」]{1,200}[”"」]')
CLASSICAL = set('之乎者也矣焉哉其乃遂乃即殊甚颇皆咸悉')
IDIOM = re.compile(r'[\u4e00-\u9fff]{4}(?=[，。！？])')


def cjk_count(s):
    return len(CJK.findall(s))


def strip_md(t):
    t = re.sub(r'^---.*?---', '', t, flags=re.S)
    t = re.sub(r'^#.*$', '', t, flags=re.M)
    return t


def read_text(path):
    """编码降级链：utf-8(-sig) → gb18030。
    返回 (text, encoding)。gb18030 命中说明文件非预期编码，
    指标照出但 gate_runner 会把该行标 undetermined（2026-10-28 契约）。
    两种都失败 → 抛异常，由 gate_runner 按文件捕获为 has_error。"""
    with open(path, 'rb') as f:
        b = f.read()
    if b.startswith(b'\xef\xbb\xbf'):
        try:
            return b.decode('utf-8-sig'), 'utf-8'
        except UnicodeDecodeError:
            pass
    try:
        return b.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return b.decode('gb18030', errors='replace'), 'gb18030'


def probe(path):
    raw, enc = read_text(path)
    body = strip_md(raw)
    paras = [p.strip() for p in body.split('\n') if p.strip()]
    # 句子：按中文句末标点切，保留引号内对话
    sents = []
    for p in paras:
        parts = [x for x in SENT_SPLIT.split(p) if x and x.strip()]
        sents.extend([x.strip() for x in parts])

    sent_lens = [cjk_count(s) for s in sents if cjk_count(s) > 0]
    para_lens = [cjk_count(p) for p in paras if cjk_count(p) > 0]
    dialogs = DIALOG.findall(body)
    dialog_chars = sum(cjk_count(d) for d in dialogs)
    total = sum(cjk_count(p) for p in paras)

    # 长句占比
    long_sents = [x for x in sent_lens if x > 40]
    # 短段占比（手机阅读适配）
    short_paras = [x for x in para_lens if x <= 40]
    # 「的」密度
    de = body.count('的')
    # 文言词密度
    clas = sum(body.count(c) for c in CLASSICAL)
    # 标点偏好
    punct = {p: body.count(p) for p in ['，', '。', '、', '；', '——', '……', '！', '？']}
    # 成语/四字格密度
    idiom = len(IDIOM.findall(body))
    # 对话句 vs 叙述句平均长度
    dialog_sents, narr_sents = [], []
    for s in sents:
        n = cjk_count(s)
        if n == 0:
            continue
        (dialog_sents if DIALOG.search(s) else narr_sents).append(n)

    per1000 = lambda x: round(x / max(total, 1) * 1000, 2)

    return {
        'file': os.path.basename(path),
        'encoding': enc,
        # visible_chars: **纯汉字数**（历史口径，阈值按它校准，勿改）
        #   ⚠ 名字与 storyctl 的 visible_chars_v1（去空白可见字符）同名不同义，
        #   同章同文件两者差约 15%。见 platforms/_core/references/char-count-caliber.md
        'visible_chars': total,
        # cjk_chars: visible_chars 的显式别名（新代码请用这个，避免歧义）
        'cjk_chars': total,
        # visible_chars_v1: 去空白可见字符数（与 storyctl 同口径，跨工具比较用这个）
        'visible_chars_v1': len(re.sub(r'\s', '', body)),
        'paras': len(para_lens),
        'sents': len(sent_lens),
        'sent_len_mean': round(st.mean(sent_lens), 1) if sent_lens else 0,
        'sent_len_median': st.median(sent_lens) if sent_lens else 0,
        'sent_len_cv': round(st.pstdev(sent_lens) / st.mean(sent_lens), 3) if len(sent_lens) > 1 else 0,
        'long_sent_ratio': round(len(long_sents) / max(len(sent_lens), 1), 3),
        'para_len_mean': round(st.mean(para_lens), 1) if para_lens else 0,
        'short_para_ratio': round(len(short_paras) / max(len(para_lens), 1), 3),
        'dialog_ratio': round(dialog_chars / max(total, 1), 3),
        'de_per_1000': per1000(de),
        'classical_per_1000': per1000(clas),
        'idiom_per_1000': per1000(idiom),
        'punct_per_1000': {k: per1000(v) for k, v in punct.items()},
        'dialog_sent_mean': round(st.mean(dialog_sents), 1) if dialog_sents else 0,
        'narr_sent_mean': round(st.mean(narr_sents), 1) if narr_sents else 0,
    }


def main():
    files = sys.argv[1:]
    # **`--help` 与不存在文件要给用法，不要抛 traceback**（2026-11-29 修）。
    #
    # 旧实现只检查 `if not files`——于是 `--help` 被当成文件名，
    # `FileNotFoundError: '--help'` + 原始 traceback。
    # 探针是给 judge/编排者调的，报错必须是「怎么用」。
    _usage = ("usage: python style_probe.py <file.md> [...]\n"
              "输出：可见字数 / 段数 / 句数 / 句长（均值·中位·变异） / "
              "对话占比 / 标点密度")
    if not files or any(a in ("-h", "--help") for a in files):
        print(_usage)
        return 0
    _missing = [f for f in files if not Path(f).is_file()]
    if _missing:
        print(f"错误：文件不存在 {_missing[:3]}\n{_usage}")
        return 2
    rows = [probe(f) for f in files]
    keys = ['visible_chars', 'paras', 'sents', 'sent_len_mean', 'sent_len_median', 'sent_len_cv',
            'long_sent_ratio', 'para_len_mean', 'short_para_ratio', 'dialog_ratio',
            'de_per_1000', 'classical_per_1000', 'idiom_per_1000',
            'dialog_sent_mean', 'narr_sent_mean']
    w = max(len(k) for k in keys) + 2
    print('指标'.ljust(w) + ''.join(r['file'][:22].ljust(24) for r in rows))
    for k in keys:
        print(k.ljust(w) + ''.join(str(r[k]).ljust(24) for r in rows))
    print('\n标点密度（每千字）')
    for p in ['，', '。', '、', '；', '——', '……', '！', '？']:
        print('  ' + p.ljust(6) + ''.join(str(r['punct_per_1000'][p]).ljust(12) for r in rows))
    print('\n' + json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    # **必须用 `sys.exit()` 传递返回值**（2026-11-29 修）。
    # 旧写法 `main()` 丢弃返回值，于是「文件不存在 → return 2」
    # 在 shell 里仍是 exit 0，调用方无法判断失败。
    sys.exit(main())
