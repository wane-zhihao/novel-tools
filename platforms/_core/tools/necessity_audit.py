#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""necessity_audit.py — 正类蒸馏：把「签约作品共同特征」变成可复算的必要条件候选

背景（2026-11-06）：
  七猫不公开未签约作品（官方原文：不会对未签约作品进行上架和人工审核章节），
  因此**负类物理上不存在**，无法做配对判别力验证。
  用户提出：没有负类就蒸馏正类，把正类共同点作为标准。

本工具实现这个方法的**正确形式**——必要条件审计（necessity analysis）：
  对每条候选特征，统计「有多少签约作品满足它」。

判定（预注册，写死）：
  满足率 = 14/14（100%）  → CANDIDATE_NECESSARY   可作为「必要条件过滤器」
  满足率 ≥ 90%           → MAJORITY              多数满足，只作观察
  满足率 < 90%           → NOT_NECESSARY         不是必要条件，不得写入改稿目标

**逻辑边界（不可越过）**：
  必要条件审计只能回答「签约作品一定具备 X 吗」。
  它**不能**回答「具备 X 就一定签约吗」——那是充分条件，需要负类才能验证。
  因此本工具输出的任何特征，都只能用来**排除明显不合格**，
  不能用来判定「这份稿子接近签约稿」。

用法:
  python necessity_audit.py --platform qimao [--json]
  python necessity_audit.py --platform qimao --check-current   # 回测现有标准
  python necessity_audit.py --selftest
退出码: 0 正常；1 自检失败；2 输入错误。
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
    '⚠·—≥'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
REPO_ROOT = os.path.dirname(PLATFORMS_ROOT)
DATA = os.path.join(CORE, 'data')
SAMPLES = os.path.join(DATA, 'samples.json')

NECESSARY_BAR = 1.00     # 100% = 候选必要条件（预注册）
MAJORITY_BAR = 0.90      # ≥90% = 多数满足，只作观察

CJK = re.compile(r'[一-鿿]')
DIALOG = re.compile(r'[“"][^”"]{1,300}[”"]')
CH = re.compile(r'第(\d{1,4})章')

# 与 qimao_review_drill 同源的信号词表（此处独立实现以免跨工具私有依赖）
NAME_ACTION = re.compile(
    r'(把|说|问|答|站|走|看|拿|推|递|翻|拍|抓|坐|起|转|点|抬|低|喊|叫|笑|'
    r'道|想|要|得|不|没|已|才|就|将|被|让|给|对|朝|向)')
NAME_STOP = set('时候 什么 这样 那样 现在 已经 还是 就是 不是 没有 知道 觉得 '
                '看到 听到 起来 出来 进来 过来 一个 这个 那个 他们 我们 你们 '
                '自己 因为 所以 但是 可是 然后 虽然 如果 于是 结果 只是'.split())
OPPONENT_LOSES = re.compile(
    r'(脸色|脸)(变|白|青|僵|沉|挂)|哑口|噎住|说不出话|没接上话|'
    r'(后退|退后)半?步|低了头|不敢(再|说|看)|沉默(了|着)?(很久|一会|半晌)')
WITNESS = re.compile(r'(七个人|几个人|众人|围观|在场|当着|在场的人|旁边|门外|堂上)')
PRESSURE = re.compile(
    r'(被(扣|关|抓|拿|押|盯|威胁|警告))|(威胁|警告|带走|押下去|关起来|派人跟)')


def read(p):
    with open(p, 'rb') as f:
        b = f.read()
    for enc in ('utf-8', 'gb18030'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'replace')


def identify_protagonist(text, top=3, min_count=2):
    cand = {}
    for m in NAME_ACTION.finditer(text):
        head = text[max(0, m.start() - 3):m.start()]
        for L in (3, 2):
            n = head[-L:]
            if (len(n) == L and all('一' <= ch <= '鿿' for ch in n)
                    and n not in NAME_STOP):
                cand[n] = cand.get(n, 0) + 1
    ranked = sorted(cand.items(), key=lambda kv: -kv[1])
    names = [n for n, c in ranked[:top] if c >= min_count]
    if not names and ranked:
        names = [ranked[0][0]]
    return names


def book_features(book_dir):
    """一本书（目录）的特征向量。"""
    body = os.path.join(book_dir, '正文')
    d = body if os.path.isdir(body) else book_dir
    if not os.path.isdir(d):
        return None
    files = [f for f in sorted(os.listdir(d)) if f.endswith('.md') and CH.search(f)]
    if not files:
        files = [f for f in sorted(os.listdir(d)) if f.endswith('.md')]
    if not files:
        return None
    text = '\n'.join(read(os.path.join(d, f)) for f in files)
    n = len(CJK.findall(text))
    if not n:
        return None
    names = identify_protagonist(text)
    if names:
        alt = '|'.join(map(re.escape, names))
        acts = re.compile(rf'({alt})[^。！？\n]{{0,12}}'
                          r'(把|拿|推|递|翻开|抓|拍|摊|走|问|说|指出|算|查)')
    else:
        acts = re.compile(r'主角[^。！？\n]{0,12}(把|拿|推|递|抓|拍|走|问|说)')
    paras = [p for p in text.splitlines() if p.strip() and CJK.findall(p)]
    lens = [len(CJK.findall(p)) for p in paras]
    return {
        'book': os.path.basename(book_dir.rstrip('/\\')),
        'chars': n,
        'chapters': len(files),
        'protagonist_acts_per_10k': round(len(acts.findall(text)) / n * 10000, 2),
        'opponent_loses_per_10k': round(len(OPPONENT_LOSES.findall(text)) / n * 10000, 2),
        'witness_per_10k': round(len(WITNESS.findall(text)) / n * 10000, 2),
        'pressure_per_10k': round(len(PRESSURE.findall(text)) / n * 10000, 2),
        'dialog_pct': round(sum(len(CJK.findall(x)) for x in DIALOG.findall(text)) / n * 100, 2),
        'para_median': round(st.median(lens), 2) if lens else 0,
        'para_max': max(lens) if lens else 0,
        'para_count': len(lens),
    }


def positive_books(platform):
    cfg = json.load(io.open(SAMPLES, encoding='utf-8'))
    out = []
    for grp in cfg['platforms'][platform].get('positive_groups') or []:
        gdir = os.path.join(REPO_ROOT, grp['dir'].replace('/', os.sep))
        if not os.path.isdir(gdir):
            continue
        subs = sorted(x for x in os.listdir(gdir)
                      if os.path.isdir(os.path.join(gdir, x)) and not x.startswith('_'))
        if subs:
            out.extend(os.path.join(gdir, s) for s in subs)
        else:
            out.append(gdir)
    return out


# ---- 候选特征定义：(id, 名称, 判据函数, 门槛说明) ----
CRITERIA = [
    ('N01', '主角主动出手 > 0', lambda f: f['protagonist_acts_per_10k'] > 0,
     '主角（自动识别）有主动动作句'),
    ('N02', '对话占比 ≥ 10%', lambda f: f['dialog_pct'] >= 10, '对话不能近乎为零'),
    ('N03', '段落中位 ≤ 30 字', lambda f: f['para_median'] <= 30, '手机阅读分段'),
    ('N04', '单段 ≤ 150 字', lambda f: f['para_max'] <= 150, '编辑点名段落粘连'),
    ('N05', '对手可见负面变化 > 0', lambda f: f['opponent_loses_per_10k'] > 0,
     '旧三拍「第三拍」'),
    ('N06', '主角被压 > 0', lambda f: f['pressure_per_10k'] > 0, '旧三拍「第一拍」'),
    ('N07', '旁观者在场 > 0', lambda f: f['witness_per_10k'] > 0, '爽点「被看见」'),
    ('N08', '对话占比 ≤ 50%', lambda f: f['dialog_pct'] <= 50, '不能纯对话'),
    ('N09', '段落中位 ≥ 10 字', lambda f: f['para_median'] >= 10, '不能一行一句'),
]


def classify(rate):
    if rate >= NECESSARY_BAR:
        return 'CANDIDATE_NECESSARY'
    if rate >= MAJORITY_BAR:
        return 'MAJORITY_ONLY'
    return 'NOT_NECESSARY'


def audit(platform):
    books = positive_books(platform)
    rows = []
    for b in books:
        f = book_features(b)
        if f:
            rows.append(f)
    if not rows:
        print(f'[ERROR] 平台 {platform} 没有可用的正例书', file=sys.stderr)
        return 2

    n = len(rows)
    results = []
    for cid, name, fn, note in CRITERIA:
        hit = sum(1 for r in rows if fn(r))
        rate = hit / n
        results.append({
            'id': cid, 'name': name, 'note': note,
            'satisfied': hit, 'total': n,
            'rate': round(rate, 3),
            'verdict': classify(rate),
        })

    report = {
        'tool': 'necessity_audit.py', 'version': 1,
        'platform': platform,
        'scope_note': ('正类蒸馏（必要条件审计）。只能回答「签约作品一定具备 X 吗」，'
                       '不能回答「具备 X 就一定签约吗」——后者需负类，七猫不公开未签约作品'
                       '（官方原文：不会对未签约作品进行上架和人工审核章节），故本地不可验证。'
                       'CANDIDATE_NECESSARY 只能用于排除明显不合格，不能用于判定「接近签约稿」。'),
        'sample': {'books': n, 'source': 'samples.json positive_groups'},
        'thresholds': {'necessary': NECESSARY_BAR, 'majority': MAJORITY_BAR},
        'criteria': results,
        'books': rows,
    }
    return report


def check_current_standards(platform):
    """回测现有标准：把已有门槛拿去问签约语料，看满足率。"""
    sys.path.insert(0, HERE)
    import discrimination as D
    cfg = json.load(io.open(SAMPLES, encoding='utf-8'))
    rows = D.gather_rows(cfg, cfg['platforms'][platform],
                         D._load('gate_runner'), D._load('mood_probe'),
                         D._load('check_payoff'), D._load('opening_probe'))
    pos = [r for r in rows if r['role'] == 'positive']

    def rate_of(key, fn):
        vals = [r['metrics'].get(key) for r in pos if r['metrics'].get(key) is not None]
        if not vals:
            return None
        return sum(1 for v in vals if fn(v)) / len(vals)

    checks = [
        ('A1', '情绪标点占比 ≥ 20%', 'emotion_intensity_percent', lambda v: v >= 20,
         '旧调研基准'),
        ('A2', '章尾爆发 ≥ 8/章', 'tail_burst', lambda v: v >= 8, '旧调研基准'),
        ('A3', '质问/反问 ≥ 3/章', 'rhetorical_questions', lambda v: v >= 3, '旧调研基准'),
        ('A4', '强模式命中 ≥ 1（=有第三拍）', 'strong_pattern_match_count', lambda v: v >= 1,
         '旧三拍理论'),
        ('A5', '开篇事件 ≤ 500 字', 'opening_char_to_event',
         lambda v: 0 <= v <= 500, '编辑「第一章就要有亮点」'),
    ]
    out = []
    for cid, name, key, fn, note in checks:
        r = rate_of(key, fn)
        if r is None:
            out.append({'id': cid, 'name': name, 'note': note, 'rate': None,
                        'verdict': 'NO_DATA'})
            continue
        out.append({'id': cid, 'name': name, 'note': note, 'rate': round(r, 3),
                    'verdict': classify(r)})
    return {'platform': platform, 'sample_chapters': len(pos), 'checks': out}


def render(rep):
    print(f"=== 正类蒸馏 · 必要条件审计（{rep['platform']}，"
          f"{rep['sample']['books']} 本签约书）===")
    print('  只回答「签约作品一定具备 X 吗」；不能回答「具备 X 就能签」。\n')
    print(f"  {'ID':<5}{'特征':<22}{'满足':<9}{'满足率':<8}{'判定'}")
    for c in rep['criteria']:
        mark = {'CANDIDATE_NECESSARY': '✓ 候选必要条件',
                'MAJORITY_ONLY': '· 多数非必要',
                'NOT_NECESSARY': '✗ 不是必要条件'}[c['verdict']]
        print(f"  {c['id']:<5}{c['name']:<22}{c['satisfied']}/{c['total']:<6}"
              f"{c['rate']*100:>6.1f}%  {mark}")
    print('\n  读数：CANDIDATE_NECESSARY = 14/14 都满足，可用于排除明显不合格；')
    print('        NOT_NECESSARY = 连签约作品都不满足，不得写成改稿目标。')


def render_current(cur):
    print(f"\n=== 回测现有标准（{cur['platform']}，{cur['sample_chapters']} 签约章节）===")
    print(f"  {'ID':<5}{'标准':<28}{'满足率':<8}{'判定'}")
    for c in cur['checks']:
        if c['rate'] is None:
            print(f"  {c['id']:<5}{c['name']:<28}{'无数据':<8}NO_DATA")
            continue
        mark = {'CANDIDATE_NECESSARY': '✓ 候选必要条件',
                'MAJORITY_ONLY': '· 多数非必要',
                'NOT_NECESSARY': '✗ 不是必要条件'}[c['verdict']]
        print(f"  {c['id']:<5}{c['name']:<28}{c['rate']*100:>6.1f}%  {mark}")
    bad = [c['name'] for c in cur['checks']
           if c['verdict'] == 'NOT_NECESSARY']
    if bad:
        print(f"\n  ⚠ 以下标准连签约作品都不满足，应降级为观察项：")
        for b in bad:
            print(f'      - {b}')


def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    # 分类边界
    check(classify(1.0) == 'CANDIDATE_NECESSARY', '100% 应为候选必要条件')
    check(classify(0.95) == 'MAJORITY_ONLY', '95% 应为多数非必要')
    check(classify(0.5) == 'NOT_NECESSARY', '50% 应为不是必要条件')

    # 特征抽取
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文')
        os.makedirs(body)
        io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8').write(
            '沈括把册子摊开。\n\n沈括说要查。\n\n“这账不对。”他说。\n\n'
            '崔明的脸色变了。\n\n七个人都在场，看着他。\n')
        f = book_features(d)
        check(f is not None, '应能抽取特征')
        check(f['protagonist_acts_per_10k'] > 0, f"主角出手应>0：{f}")
        check(f['opponent_loses_per_10k'] > 0, f"对手变化应>0：{f}")
        check(f['witness_per_10k'] > 0, f"旁观者应>0：{f}");
        check(f['dialog_pct'] > 0, f"对话占比应>0：{f}")

    # 边界声明
    rep = audit('qimao')
    check('不能回答' in rep['scope_note'], 'scope_note 必须声明不能回答充分条件')
    check('不公开未签约作品' in rep['scope_note'], 'scope_note 必须写明负类缺失原因')

    if ok:
        print('SELFTEST PASS：三档判定 + 特征抽取 + 边界声明')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=['qimao', 'fanqie', 'zongheng'], default='qimao')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--check-current', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    rep = audit(a.platform)
    if isinstance(rep, int):
        return rep
    cur = check_current_standards(a.platform) if a.check_current else None
    if cur:
        rep['current_standards'] = cur

    out = os.path.join(DATA, f'necessity-audit-{a.platform}.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)

    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        render(rep)
        if cur:
            render_current(cur)
        print(f'\n报告：{out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
