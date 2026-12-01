#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_check_benchmark.py — 检查器自身的检出率/误报率基准（可复算）

为什么有这个工具（2026-11-06）：
  「工具能不能提高签约率」不可在本地验证（需要真实投稿结果）。
  但有一条**可以验证**的前置条件：工具能不能可靠地检出它声称能检出的缺陷。
  如果检出率是 0 或误报率高，那么它对签约率的影响只能是非负以外的任何值——
  连「不因机械性原因被刷掉」这个唯一可辩护的作用都不成立。

做法：为每条机械可判规则构造两类夹具——
  缺陷夹具：**只违反该规则**，其余全合规
  干净夹具：完全不违反任何规则
跑真实 CLI，按输出里的规则 ID 与档位判定，统计：
  recall    = 缺陷夹具被判 BLOCK 的比例（应 100%）
  fp_rate   = 干净夹具被判 BLOCK 的比例（应 0%）

用法:
  python qimao_check_benchmark.py [--json]
  python qimao_check_benchmark.py --selftest
退出码: 0 = recall 全 100% 且 fp 全 0；1 = 有未达标项；2 = 用法错误。
"""
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile

try:
    '⚠·—≥'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(HERE, 'qimao_check.py')
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
PY = sys.executable
ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8',
       'PYTHONDONTWRITEBYTECODE': '1'}

# 合规正文（段落短、无半角标点、无直角引号、非纯对话、字数够）
CLEAN_PARA = '沈括把册子摊开，一行一行往下看。数字对不上，他记在心里。'
CLEAN_DIALOG = '“这账不对。”他说。'
CLEAN_PARA_2 = '崔明没有回答，只是看着窗外。风从廊下吹过去。'


def clean_book(n_chars=10500):
    """生成完全合规的正文（多章，每段短，**含足量对话**）。

    **2026-11-29 修**：原来的段落选择写成了

        p = CLEAN_PARA if len(paras) % 3 else CLEAN_DIALOG if len(paras) % 3 == 1 else CLEAN_PARA_2

    `len(paras) % 3` 为真（1 或 2）时取 `CLEAN_PARA`，只有为 0 时才进入
    第二个条件 `== 1`——而 0 永远不等于 1。**`CLEAN_DIALOG` 一次都没被选中。**

    结果这份「干净正文」对话占比 0%，probe 判它
    「对话严重缺失，已退化为大纲式干瘪转述」——**夹具自己不合格，
    却用来断言「干净正文不应有 BLOCK」**。

    这个夹具此前从未被跑过（第 71 节发现的 30 个孤儿测试之一），
    所以这个错误一直躺着。
    """
    paras = []
    total = 0
    while total < n_chars:
        # 每 3 段里 1 段对话（约 33% 对话段落占比，落在签约样本区间内）
        i = len(paras)
        p = CLEAN_DIALOG if i % 3 == 1 else (CLEAN_PARA if i % 3 == 0 else CLEAN_PARA_2)
        paras.append(p)
        total += len(re.findall(r'[一-鿿]', p))
    # 切成 5 章
    per = len(paras) // 5 + 1
    return {f'第{i+1:03d}章_甲.md': '\n\n'.join(paras[i*per:(i+1)*per])
            for i in range(5)}


def run_checker(files, tmpdir):
    body = os.path.join(tmpdir, '正文')
    os.makedirs(body, exist_ok=True)
    for name, text in files.items():
        with io.open(os.path.join(body, name), 'w', encoding='utf-8') as f:
            f.write(text)
    p = subprocess.run([PY, CHECKER, '--manuscript', tmpdir, '--submission', 'neitou'],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', env=ENV)
    blocks, warns = set(), set()
    # 只解析明细行：「  ✗ BLOCK Q01-wordcount      正文字数门槛」
    # 汇总行「BLOCK 0 项 · …」不匹配（规则名必须像 ID：字母+数字+连字符）
    detail = re.compile(r'(BLOCK|CONFIRM|WARN|INFO)\s+([A-Z]\d{2}[a-z]?-[A-Za-z0-9-]+)')
    in_detail = False
    for line in p.stdout.splitlines():
        if line.startswith('=== '):
            in_detail = True
            continue
        if not in_detail:
            continue
        m = detail.search(line)
        if m:
            tier, rid = m.group(1), m.group(2)
            (blocks if tier == 'BLOCK' else warns).add(rid)
    return p.returncode, blocks, warns


def make_cases():
    """每条规则一组：(rule_id, 缺陷构造函数, 说明)。"""
    base = clean_book()

    def with_defect(rule, mutate):
        files = dict(base)
        first = sorted(files)[0]
        files[first] = mutate(files[first])
        return files

    def many_halfwidth(n):
        """造 n 处半角逗号。Q06 是密度规则（每万字 ≥1 处才 BLOCK），
        所以夹具必须够密——单处误用在长文里是签约语料里也存在的常态。"""
        files = dict(base)
        first = sorted(files)[0]
        bad = '\n\n'.join(f'沈括说, 这账不对。' for _ in range(n))
        files[first] = files[first] + '\n\n' + bad
        return files

    cases = [
        ('Q01-wordcount', '正文字数不足', lambda: {
            '第001章_甲.md': CLEAN_PARA + '\n\n' + CLEAN_DIALOG}),
        ('Q05-format-paragraph', '单段超 150 字',
         lambda: with_defect('Q05', lambda t: t + '\n\n' + ('沈括' + '把册子往下翻，' * 30 + '。'))),
        ('Q06-format-punctuation', '半角逗号密度超阈值', lambda: many_halfwidth(12)),
        ('Q06b-corner-quote', '用直角引号',
         lambda: with_defect('Q06b', lambda t: t + '\n\n「这账不对。」')),
    ]
    return base, cases


def benchmark():
    base, cases = make_cases()
    rows = []
    for rule_id, desc, build in cases:
        defective = build()
        # recall：缺陷应被判 BLOCK
        with tempfile.TemporaryDirectory() as d1:
            _, blocks_def, _ = run_checker(defective, d1)
        detected = rule_id in blocks_def
        # false positive：干净夹具不得因**该规则**被判 BLOCK
        with tempfile.TemporaryDirectory() as d2:
            _, blocks_clean, _ = run_checker(base, d2)
        fp = rule_id in blocks_clean
        rows.append({'rule': rule_id, 'case': desc,
                     'detected': detected, 'false_positive': fp})

    recall = sum(1 for r in rows if r['detected']) / len(rows)
    fps = [r['rule'] for r in rows if r['false_positive']]

    # 效度：把检查器跑在**已签约语料**上，除字数门槛外不应被任何规则判 BLOCK。
    # 这是防「规则过严误杀真作品」的唯一实证手段。
    validity = signed_corpus_false_kills()

    report = {
        'tool': 'qimao_check_benchmark.py', 'version': 2,
        'scope_note': ('本基准只验证检查器对**机械可判缺陷**的检出能力与对已签约语料的'
                       '误杀率，不验证也不声称对签约率的影响。签约结果是外部变量，'
                       '本地无法测。'),
        'rules_tested': len(rows),
        'recall': round(recall, 3),
        'false_positive_rules': fps,
        'signed_corpus_validity': validity,
        'rows': rows,
    }
    return report


def signed_corpus_false_kills():
    """在七猫签约语料上跑检查器，统计除字数门槛外的误杀。"""
    import glob
    corpus_root = os.path.join(os.path.dirname(os.path.dirname(HERE)),
                               'qimao', 'corpus')
    books = []
    for group in sorted(glob.glob(os.path.join(corpus_root, 'positive*', '*'))):
        if os.path.isdir(group) and glob.glob(os.path.join(group, 'ch*.md')):
            books.append(group)
    killed = []
    for b in books:
        tmp = tempfile.mkdtemp()
        try:
            body = os.path.join(tmp, '正文')
            os.makedirs(body)
            for i, f in enumerate(sorted(glob.glob(os.path.join(b, 'ch*.md'))), 1):
                raw = io.open(f, encoding='utf-8', errors='replace').read()
                text = raw.split('---', 2)[-1]
                io.open(os.path.join(body, f'第{i:03d}章_x.md'), 'w',
                        encoding='utf-8').write(text)
            _, blocks, _ = run_checker({}, tmp)
            non_word = [x for x in blocks if x != 'Q01-wordcount']
            if non_word:
                killed.append({'book': os.path.basename(b), 'rules': non_word})
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
    return {'books_tested': len(books), 'false_killed': killed,
            'false_kill_rate': round(len(killed) / max(len(books), 1), 3),
            'note': ('语料只有前 3 章（约 6 千字），Q01 字数门槛必然触发，'
                     '故排除 Q01 后统计。')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    rep = benchmark()
    out = os.path.join(DATA, 'qimao-check-benchmark.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)

    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print('=== 检查器检出率基准 ===')
        print(f"{'规则':<26}{'用例':<18}{'检出':<8}{'误报':<8}")
        for r in rep['rows']:
            print(f"{r['rule']:<26}{r['case']:<18}"
                  f"{'✓' if r['detected'] else '✗':<8}{'✗' if r['false_positive'] else '✓':<8}")
        print(f"\n检出率 {rep['recall']:.0%}（{sum(1 for r in rep['rows'] if r['detected'])}/"
              f"{rep['rules_tested']}）")
        if rep['false_positive_rules']:
            print(f"误报：{rep['false_positive_rules']}")
        v = rep['signed_corpus_validity']
        print(f"签约语料效度：{v['books_tested']} 本中误杀 {len(v['false_killed'])} 本"
              f"（误杀率 {v['false_kill_rate']:.0%}，已排除仅因语料只有 3 章而触发的 Q01）")
        print(f'报告：{out}')
        print('\n本基准只证明「工具能检出它声称能检出的机械缺陷，且不误杀已签约作品」，'
              '不证明、也不声称能提高签约率。')
    return 0 if (rep['recall'] == 1.0 and not rep['false_positive_rules']
                 and not rep['signed_corpus_validity']['false_killed']) else 1


def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    base = clean_book()
    with tempfile.TemporaryDirectory() as d:
        rc, blocks, _ = run_checker(base, d)
    check(rc == 0, f'干净正文不应有 BLOCK，实际 rc={rc} blocks={blocks}')
    check(not blocks, f'干净正文误报：{blocks}')

    # 每条缺陷都必须被抓
    _, cases = make_cases()
    for rule_id, desc, build in cases:
        with tempfile.TemporaryDirectory() as d:
            _, blocks, _ = run_checker(build(), d)
        check(rule_id in blocks, f'{rule_id}（{desc}）未被判 BLOCK')

    if ok:
        print('SELFTEST PASS：干净正文零误报 + 四类缺陷全部检出')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
