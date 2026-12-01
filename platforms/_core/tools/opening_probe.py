#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""opening_probe.py — 开篇钩子探针（补「闸门测不到编辑真实拒稿维度」这一缺口）

为什么有这个东西（2026-11-05）：
  联网检索到的网文拒稿复盘（编辑访谈、拒签雷区清单）里，编辑判断的核心维度是
  **开篇/黄金三章**——「前 300 字没出现主角名、500 字没出现一个事件」是高频拒稿原因；
  另有「节奏流水账」「书名-简介-第一章口径不一致」等。而本仓库现行的 9 道闸门测的是
  **形态**（段落密度、句长、对话占比、动作词密度），不是**结构与事件推进**。
  这解释了为什么闸门在真实退稿样本上命中率 0.0：不是阈值没调准，是测的东西和编辑看的东西不同。

本探针测「开篇是否已经开始了故事」（可机械判定的部分）：
  opening_char_to_name      前多少字出现主角名（编辑经验值：300 字内）
  opening_char_to_event     前多少字出现一个具体事件（经验值：500 字内）
  first_sentence_action     首句是否有动作（不是纯设定/风景/背景铺陈）
  opening_dialog_ratio      开篇 500 字内的对话占比（开篇是"演"还是"讲"）
  opening_paragraph_count   开篇 500 字被切成几段（碎片化 or 大段铺陈）
  setup_only_run            连续多少句只有背景/设定、没有人物动作（"铺垫段"长度）
  first_conflict_pos        第一个冲突/危机句的位置（句序，-1 = 未检出）

边界：本探针**只测开篇形态与事件启动**，不判断故事好不好、能不能签约、爽不爽。
  它是一个**待验证的候选指标集**——必须经 discrimination.py 用配对样本算出判别力，
  未达 SAMPLES_PASSED_PENDING_LEDGER 前，只能作定位线索。

用法:
  python opening_probe.py --json <正文目录> [更多目录]
  python opening_probe.py --selftest
退出码: 0 正常；1 自检失败；2 用法/目录错误。
"""
import argparse
import glob
import io
import json
import os
import re
import sys

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CHAPTER_PAT = re.compile(r'第(\d{1,4})章[\s：:_]*')
CJK = re.compile(r'[一-鿿]')
QUOTE = re.compile(r'[“"「][^”"」]{0,300}[”"」]')
SENT = re.compile(r'[^。！？\n]{1,300}[。！？]')

# 冲突/危机信号：出现即视为「故事已经开始推动」，属形态信号，不是语义判断
# 注意：不要留空分支（末尾的 '|' 会产生零宽匹配，让每一处都算命中）。
CONFLICT = re.compile(
    r'拒绝|不能|不肯|不许|没资格|被退|驳回|查无|对不上|不对|少写|多写|错|'
    r'滚出去|滚蛋|威胁|逼|抢|夺|拦下|挡住|警告|处分|换人|顶替|冒名|'
    r'质问|质疑|翻脸|撕破|拍桌|摔|骂|吵|闹|'
    r'不批|不通过|作废|冻结|停职|降职|扣|罚')

# 纯背景/设定铺陈信号（这些句子本身不推动事件）
SETUP = re.compile(
    r'^\s*(那年|那一年|多年以后|此前|从前|以前|后来才知道|要说|话说|'
    r'众所周知|说起来|提起|不得不提|要说起|以下|本章|第一章|楔子)')

ACTION_VERB = re.compile(
    r'走|跑|站|坐|拿|放|推|拉|拽|抬|按|翻|看|盯|说|问|答|喊|叫|笑|哭|打|踢|抓|'
    r'扔|递|接|转身|点头|摇头|开门|关门|上车|下车|进去|出来|抬头|低头|回头|'
    r'伸手|起身|坐下|站起来|递给|摔|拍|撕|拦|抢|夺|退')


def cjk(s):
    return len(CJK.findall(s))


def read_text(path):
    with open(path, 'rb') as f:
        b = f.read()
    try:
        return b.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return b.decode('gb18030', errors='replace'), 'gb18030'


def strip_md(t):
    t = re.sub(r'^---.*?---', '', t, flags=re.S)
    t = re.sub(r'^#.*$', '', t, flags=re.M)
    return t


def chapter_sort_key(path):
    base = os.path.basename(path)
    m = CHAPTER_PAT.search(base)
    if m:
        return (0, int(m.group(1)), base)
    m2 = re.search(r'ch(\d+)', base)
    return (1, int(m2.group(1)), base) if m2 else (2, 0, base)


def _load_org():
    """动态导入 clarity_org_probe（人名识别只留一份实现）。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        'clarity_org_probe', os.path.join(HERE, 'clarity_org_probe.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules['clarity_org_probe'] = m
    spec.loader.exec_module(m)
    return m


# 开篇人名定位：姓起头 2–3 字 + 紧跟施事标记。频率法要求整章出现≥2次，
# 短章/新出场人物会被漏掉；开篇扫描不依赖频率，代价是更依赖施事上下文，
# 属候选信号（由 discrimination.py 验证，不单独作结论）。
AGENT_MARK = re.compile(
    r'(?P<name>[一-鿿]{2,3})(?=(把|说|问|答|笑|站|走|看|点|摇|抬|低|转|伸|叫|喊|递|接|拦|退|'
    r'抓|拍|摔|瞪|愣|皱眉|道|没|不|才|就|已经|正在))')
# 含虚词/指代成分的 token 不是人名（「那一年才」「这时候说」等）
NAME_BAD_CHARS = set('这那谁什么时候年日天就都也又还只把被给让对和与或而之的了着们既不很太')


def opening_name_pos(body, surname_set):
    """开篇 600 字内，首个「姓+名+施事标记」的人名候选位置；找不到返回 -1。"""
    for m in AGENT_MARK.finditer(body[:600]):
        tok = m.group('name')
        if tok[0] not in surname_set:
            continue
        if any(c in NAME_BAD_CHARS for c in tok):
            continue
        return m.start()
    return -1


def probe_chapter(path):
    raw, enc = read_text(path)
    body = strip_md(raw)
    paras = [p.strip() for p in body.splitlines() if p.strip()]
    if not paras:
        return None
    org = _load_org()
    names = org.find_names(body, min_freq=2)

    # 主角名首次位置：频率法名字的最早出现 与 开篇「姓+名+施事」扫描 取更早者
    cands = [body.find(n) for n in names if body.find(n) >= 0]
    open_pos = opening_name_pos(body, org.SURNAME)
    if open_pos >= 0:
        cands.append(open_pos)
    name_pos = min(cands) if cands else None
    # 首个事件句位置（句序 + 字符偏移）
    sents = [s.strip() for s in SENT.findall(body) if cjk(s) > 0]
    event_idx, event_pos = -1, None
    for idx, s in enumerate(sents):
        if CONFLICT.search(s):
            event_idx, event_pos = idx, body.find(s)
            break

    # 开篇 500 字窗口
    head = body[:500]
    head_dialog = sum(cjk(d) for d in QUOTE.findall(head))
    head_total = cjk(head)
    head_para = 0
    acc = 0
    for p in paras:
        acc += cjk(p)
        if acc <= 500:
            head_para += 1
        else:
            break

    # 首句是否有动作
    first_sent = sents[0] if sents else ''
    first_has_action = bool(ACTION_VERB.search(first_sent))

    # 连续铺垫段（只有背景/设定、没有动作的句子最长连续长度）
    setup_run, cur = 0, 0
    for s in sents[:40]:
        if SETUP.match(s) or (not ACTION_VERB.search(s) and not CONFLICT.search(s)):
            cur += 1
            setup_run = max(setup_run, cur)
        else:
            cur = 0

    return {
        'file': os.path.basename(path),
        'encoding': enc,
        'chars': cjk(body),
        'names_found': len(names),
        'opening_char_to_name': name_pos if name_pos is not None else -1,
        'opening_char_to_event': event_pos if event_pos is not None else -1,
        'first_conflict_sent_idx': event_idx,
        'first_sentence_action': int(first_has_action),
        'opening_dialog_ratio': round(head_dialog / max(head_total, 1), 3),
        'opening_paragraph_count': head_para,
        'setup_only_run': setup_run,
    }


def probe_dir(d):
    files = sorted(glob.glob(os.path.join(d, '*章*.md')))
    if not files:
        files = sorted(glob.glob(os.path.join(d, '*.md')))
    if not files:
        return None
    files = sorted(files, key=chapter_sort_key)
    results = []
    for fp in files:
        r = probe_chapter(fp)
        if r:
            results.append(r)
    if not results:
        return None
    totals = {
        'chapters': len(results),
        'avg_char_to_name': round(sum(r['opening_char_to_name'] for r in results if r['opening_char_to_name'] >= 0)
                                  / max(sum(1 for r in results if r['opening_char_to_name'] >= 0), 1), 1),
        'chapters_with_name_in_300': sum(1 for r in results if 0 <= r['opening_char_to_name'] <= 300),
        'chapters_with_event_in_500': sum(1 for r in results if 0 <= r['opening_char_to_event'] <= 500),
        'chapters_with_conflict': sum(1 for r in results if r['first_conflict_sent_idx'] >= 0),
        'avg_setup_only_run': round(sum(r['setup_only_run'] for r in results) / len(results), 1),
        'avg_opening_dialog_ratio': round(sum(r['opening_dialog_ratio'] for r in results) / len(results), 3),
    }
    return {'results': results, 'totals': totals}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('dirs', nargs='*')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.dirs:
        print('[ERROR] 需要提供章节目录或使用 --selftest', file=sys.stderr)
        return 2
    all_results = []
    for d in a.dirs:
        if not os.path.isdir(d):
            print(f'[WARN] 目录不存在：{d}', file=sys.stderr)
            continue
        r = probe_dir(d)
        if r is None:
            print(f'[WARN] 未找到章节文件：{d}', file=sys.stderr)
            continue
        r['dir'] = d
        all_results.append(r)
    if not all_results:
        print('[ERROR] 没有有效章节目录', file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({'results': all_results,
                          'scope_note': '开篇形态与事件启动的候选指标，未校准、非闸门、非达标线；'
                                       '判别力须由 discrimination.py 用配对样本验证'},
                         ensure_ascii=False, indent=1))
    else:
        for r in all_results:
            t = r['totals']
            print(f"[{r['dir']}] {t['chapters']} 章："
                  f"开篇300字内有主角名 {t['chapters_with_name_in_300']}/{t['chapters']}，"
                  f"500字内有事件 {t['chapters_with_event_in_500']}/{t['chapters']}，"
                  f"检出冲突 {t['chapters_with_conflict']}/{t['chapters']}；"
                  f"最长铺垫段 {t['avg_setup_only_run']} 句，"
                  f"开篇对话占比 {t['avg_opening_dialog_ratio']}")
        print('\n以上只是开篇形态的描述性观察：未校准、不是闸门、不构成达标线。')
    return 0


def selftest():
    """正负例：钩子样本 vs 铺垫样本必须能区分。"""
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    import tempfile
    with tempfile.TemporaryDirectory() as d:
        hook = os.path.join(d, '第001章_有钩子.md')
        with io.open(hook, 'w', encoding='utf-8') as f:
            f.write('沈砚把那张表拍在桌上，说：“这上头少写了两口人。”\n\n'
                    '郑维明站在门口没有动。\n\n'
                    '“你查清楚了？”\n\n'
                    '“查清楚了。车间里三班的考勤表上，这两口人被抹掉了。”\n\n'
                    '他把照片推过去：“昨天夜班的值守表上，有人签了字。”\n')
        setup = os.path.join(d, '第002章_铺垫.md')
        with io.open(setup, 'w', encoding='utf-8') as f:
            f.write('那一年他才二十三岁。凡事都要从厂里的规矩说起，'
                    '说起那年的冬天， winters 风雪封路，也封住了所有人的念头。\n\n'
                    '要说这家厂的历史，那是另外一段话。厂区有两排宿舍，'
                    '食堂在东头，车间在南边。这样的布局在当时是常见的。\n\n'
                    '众人皆知，三班的任务一向最重。\n')
        r = probe_dir(d)
        check(r is not None, '目录能跑')
        by_file = {x['file']: x for x in r['results']}
        h = by_file.get('第001章_有钩子.md')
        s = by_file.get('第002章_铺垫.md')
        check(h is not None and s is not None, '两章都被读到')
        if h and s:
            check(h['opening_char_to_name'] >= 0,
                  '钩子样本应检出主角名')
            check(h['opening_char_to_event'] >= 0,
                  '钩子样本应检出事件')
            check(s['opening_char_to_name'] < 0 or s['opening_char_to_name'] > 300,
                  '铺垫样本不应在 300 字内出现主角名')
            check(s['opening_char_to_event'] < 0 or s['opening_char_to_event'] > 500,
                  '铺垫样本不应在 500 字内出现事件')
            check(h['setup_only_run'] < s['setup_only_run'],
                  f"钩子样本铺垫段应更短：{h['setup_only_run']} vs {s['setup_only_run']}")

        # 回归：冲突正则不得有零宽空分支（否则每处都算命中，事件检测恒为真）
        for alt in CONFLICT.pattern.split('|'):
            check(alt != '', f'CONFLICT 正则有空分支：{CONFLICT.pattern!r}')
        neutral = '那年的冬天很冷，风雪封了路。厂区有两排宿舍，食堂在东头。'
        check(CONFLICT.search(neutral) is None,
              '中性铺垫句不得命中冲突信号（零宽匹配回归）')
    if ok:
        print('SELFTEST PASS：开篇钩子样本与铺垫样本成功区分')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
