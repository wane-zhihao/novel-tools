#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""apply_text_edits.py — 按结构化清单改稿，**每条都先验证再改**

## 为什么不用 sed / 手改

改稿必须可审计：
  * 每条 old_text 必须在目标文件里**恰好出现一次**，否则拒绝
  * 改之前整份备份到 `_backup_before_edits/<时间戳>/`
  * 每条的 before/after 落盘，可逐条复核
  * 行号只用于定位提示，**真正的匹配锚是 old_text**（行号会因前面的插入而漂移）

## 输入格式

    {"edits": [
      {"file": "正文/第003章_三百张契.md",
       "line": 29,
       "old_text": "每一户屯丁名下有几十亩地",
       "new_text": "每一户屯丁名下有五亩上下的薄地",
       "reason": "与 41 户合计 320 亩矛盾"}
    ]}

用法：
    python apply_text_edits.py --book "F:/小说/works/边镇小吏" --edits plan.json
    python apply_text_edits.py --book ... --edits plan.json --dry-run
    python apply_text_edits.py --selftest
"""
import argparse
import glob
import io
import json
import os
import shutil
import sys

try:
    '·—≥≤→⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')


def read(p):
    with io.open(p, encoding='utf-8') as f:
        return f.read()


def write(p, s):
    with io.open(p, 'w', encoding='utf-8', newline='\n') as f:
        f.write(s)


def apply(book, edits, dry_run=False, backup_tag='edit'):
    """返回 (成功条数, 失败列表, 变更记录)。"""
    texts = {}
    for e in edits:
        p = os.path.join(book, e['file'])
        if p not in texts:
            if not os.path.isfile(p):
                return 0, [{'edit': e, 'why': '文件不存在：%s' % e['file']}], []
            texts[p] = read(p)

    # 先全部校验，任何一条不合法就整体拒绝（不写半成品）
    fails = []
    seen = {}
    for i, e in enumerate(edits):
        p = os.path.join(book, e['file'])
        n = texts[p].count(e['old_text'])
        if n == 0:
            fails.append({'index': i, 'file': e['file'], 'line': e.get('line'),
                          'why': 'old_text 在文件中找不到',
                          'old_text': e['old_text'][:60]})
        elif n > 1:
            fails.append({'index': i, 'file': e['file'], 'line': e.get('line'),
                          'why': 'old_text 出现 %d 次，无法确定改哪一处' % n,
                          'old_text': e['old_text'][:60]})
        key = (e['file'], e['old_text'])
        if key in seen:
            fails.append({'index': i, 'file': e['file'],
                          'why': '与第 %d 条重复' % seen[key]})
        seen[key] = i
    if fails:
        return 0, fails, []

    changed = []
    for e in edits:
        p = os.path.join(book, e['file'])
        before = texts[p]
        after = before.replace(e['old_text'], e['new_text'], 1)
        texts[p] = after
        # 实际行号（用于记录，不是用于匹配）
        idx = before.find(e['old_text'])
        real_line = before[:idx].count('\n') + 1
        changed.append({'file': e['file'], 'declared_line': e.get('line'),
                        'real_line': real_line,
                        'old_text': e['old_text'],
                        'new_text': e['new_text'],
                        'reason': e.get('reason', '')})

    if dry_run:
        return len(changed), [], [dict(c, applied=False) for c in changed]

    # 备份本次改动涉及的正文文件
    bk = os.path.join(book, '_backup_before_edits', backup_tag)
    if os.path.isdir(bk):
        shutil.rmtree(bk)
    for p in texts:
        rel = os.path.relpath(p, book)
        dst = os.path.join(bk, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(p, dst)

    for p, s in texts.items():
        write(p, s)

    rec = os.path.join(book, '_backup_before_edits', backup_tag, 'changes.json')
    with io.open(rec, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'backup': bk, 'edits': changed}, f, ensure_ascii=False, indent=1)
    return len(changed), [], changed


def selftest():
    import tempfile
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文')
        os.makedirs(body)
        p = os.path.join(body, 'a.md')
        write(p, '第一行甲。\n第二行乙。\n第三行甲。\n')

        # 唯一匹配 → 应成功
        n, f, ch = apply(d, [{'file': '正文/a.md', 'old_text': '第二行乙。',
                              'new_text': '第二行丙。'}], backup_tag='t1')
        c(n == 1 and not f, '唯一匹配应成功')
        c('第二行丙。' in read(p), '内容应已替换')

        # 多处匹配 → 应整体拒绝，文件不变
        before = read(p)
        n, f, ch = apply(d, [{'file': '正文/a.md', 'old_text': '行甲。',
                              'new_text': 'X'}], backup_tag='t2')
        c(n == 0 and f and '出现' in f[0]['why'], '多处匹配应拒绝')
        c(read(p) == before, '拒绝时文件不得改动')

        # 找不到 → 拒绝
        n, f, ch = apply(d, [{'file': '正文/a.md', 'old_text': '不存在',
                              'new_text': 'X'}], backup_tag='t3')
        c(n == 0 and f, '找不到应拒绝')

        # 一批里有一条坏 → 整批不应用
        before = read(p)
        n, f, ch = apply(d, [
            {'file': '正文/a.md', 'old_text': '第三行甲。', 'new_text': '第三行丁。'},
            {'file': '正文/a.md', 'old_text': '不存在', 'new_text': 'X'},
        ], backup_tag='t4')
        c(n == 0 and len(f) == 1, '坏条目应导致整批拒绝')
        c(read(p) == before, '整批拒绝时不得写入')

        # dry-run 不写
        before = read(p)
        n, f, ch = apply(d, [{'file': '正文/a.md', 'old_text': '第三行甲。',
                              'new_text': 'Z'}], dry_run=True)
        c(n == 1 and read(p) == before, 'dry-run 不得写入')

    if ok:
        print('SELFTEST PASS：唯一匹配、多处拒绝、缺失拒绝、整批原子性、dry-run 不写')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--edits')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--tag', default='edit')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.book or not a.edits:
        ap.error('需要 --book 与 --edits')
    plan = json.load(io.open(a.edits, encoding='utf-8'))
    edits = plan.get('edits') or plan
    n, fails, changed = apply(a.book, edits, a.dry_run, a.tag)
    print('=== 应用改稿：%d 条 ===' % len(edits))
    if fails:
        print('**整批拒绝**，%d 条不合法：' % len(fails))
        for f in fails:
            print('  [%s] %s 第 %s 行：%s' % (
                f.get('index'), f.get('file'), f.get('line'), f.get('why')))
        return 1
    for c in changed:
        print('  %s:%s  %s → %s' % (
            c['file'], c['real_line'],
            c['old_text'][:44].replace('\n', ' '),
            c['new_text'][:44].replace('\n', ' ')))
    print()
    if a.dry_run:
        print('[dry-run] 未写入任何文件。')
    else:
        print('已写入 %d 个文件；备份在 %s/_backup_before_edits/%s/'
              % (len({c['file'] for c in changed}), a.book, a.tag))
    return 0


if __name__ == '__main__':
    sys.exit(main())
