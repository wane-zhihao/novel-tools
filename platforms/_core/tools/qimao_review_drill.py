#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_review_drill.py — 按编辑 13 个批评维度做**证据抽取**（不是判定）

为什么需要它（2026-11-06）：
  机械检查器只能保证「不被秒拒」。而七猫拒稿的真实理由是内容层面的
  ——「综合质量一般、故事的叙述较为平淡」。这 13 个维度机器判不了好坏，
  但**可以抽证据**：把每章里可能支撑/反驳某个维度的原文段落列出来，
  让人在 10 分钟内看完，而不是通读 1 万字再回忆。

定位（必须显式声明）：
  本工具**不判定**稿件好坏，不打分，不给合格线。它只做两件事：
    1. 按维度列出候选证据段落（带章节与行号）
    2. 报告结构性信号（如「对手吃瘪场景数」「主角主动出手次数」）
  所有信号都未校准，不得作为改稿依据；是否修改由作者读完原文后决定。

维度来源：platforms/_core/data/qimao-editor-dimensions.json（每条带编辑原文）

用法:
  python qimao_review_drill.py --manuscript <书目录> [--json]
  python qimao_review_drill.py --selftest
退出码: 0 正常完成（**与稿件质量无关**）；1 自检失败；2 用法/输入错误。
"""
import argparse
import io
import json
import os
import re
import sys

try:
    '⚠·—≥'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
DIMS = os.path.join(DATA, 'qimao-editor-dimensions.json')

CJK = re.compile(r'[一-鿿]')
CH = re.compile(r'第(\d{1,4})章')
DIALOG = re.compile(r'[“"][^”"]{1,300}[”"]')

# ---- 结构性信号词表（全部为启发式，未校准）----
# 主角名不能写死（2026-11-06 实测：写死「沈括」时，签约/未签约语料全部检出 0 次——
# 信号本身失效，却看起来"正常"）。改为从全文按出现频次自动识别主角名。
SIGNALS = {
    # 主角主动出手（推进剧情的是主角，而不是被动应付）
    'protagonist_acts': None,     # 运行时按识别出的主角名构建
    # 对手出现可见负面变化（吃瘪/沉默/退让/失态）
    'opponent_loses': re.compile(
        r'(脸色|脸)(变|白|青|僵|沉|挂)|哑口|噎住|说不出话|没接上话|'
        r'(后退|退后)半?步|低了头|不敢(再|说|看)|沉默(了|着)?(很久|一会|半晌)'),
    # 旁观者在场（第三拍需要"被看见"）
    'witness_present': re.compile(
        r'(七个人|几个人|众人|围观|在场|当着|在场的人|旁边|门外|堂上)'),
    # 主角被压（三拍的第一拍）
    'pressure': re.compile(
        r'(被(扣|关|抓|拿|押|盯|威胁|警告))|(威胁|警告|带走|押下去|关起来|派人跟)'),
}

# 名称识别的最小频次与停用词
_NAME_ACTION = re.compile(
    r'(把|说|问|答|站|走|看|拿|推|递|翻|拍|抓|坐|起|转|点|抬|低|喊|叫|笑|'
    r'道|想|要|得|不|没|已|才|就|将|被|让|给|对|朝|向)')
_NAME_STOP = set('时候 什么 这样 那样 现在 已经 还是 就是 不是 没有 知道 觉得 '
                 '看到 听到 起来 出来 进来 过来 一个 这个 那个 他们 我们 你们 '
                 '自己 因为 所以 但是 可是 然后 虽然 如果 于是 结果 只是 这样'.split())


def identify_protagonist(text, top=3, min_count=2):
    """按「2–3 字 + 紧跟动作词」的频次找候选主角名（启发式，可能错，故返回 top3）。

    2026-11-06：门槛从 3 次降到 2 次，短稿（<500 字夹具）也能识别；
    识别结果始终以 top3 候选形式呈现，不假设唯一正确答案。
    """
    cand = {}
    for m in _NAME_ACTION.finditer(text):
        name = text[max(0, m.start() - 3):m.start()]
        for L in (3, 2):
            n = name[-L:]
            if (len(n) == L and all('一' <= ch <= '鿿' for ch in n)
                    and n not in _NAME_STOP):
                cand[n] = cand.get(n, 0) + 1
    ranked = sorted(cand.items(), key=lambda kv: -kv[1])
    names = [n for n, c in ranked[:top] if c >= min_count]
    if not names and ranked:
        names = [ranked[0][0]]       # 短稿兜底：取最高频
    return names


def load_dims():
    if not os.path.isfile(DIMS):
        print(f'[ERROR] 缺少编辑维度库：{DIMS}', file=sys.stderr)
        sys.exit(2)
    with io.open(DIMS, encoding='utf-8') as f:
        return json.load(f)


def read(p):
    with open(p, 'rb') as f:
        b = f.read()
    for enc in ('utf-8', 'gb18030'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'replace')


def chapters(book):
    body = os.path.join(book, '正文')
    d = body if os.path.isdir(body) else book
    if not os.path.isdir(d):
        return None
    fs = [f for f in sorted(os.listdir(d)) if f.endswith('.md') and CH.search(f)]
    if not fs:
        fs = [f for f in sorted(os.listdir(d)) if f.endswith('.md')]
    out = []
    for f in fs:
        m = CH.search(f)
        out.append({'no': int(m.group(1)) if m else 0,
                    'file': f, 'text': read(os.path.join(d, f))})
    out.sort(key=lambda c: c['no'])
    return out


def sentences(text):
    """按句切，返回 [(line_no, sentence)]。"""
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        for piece in re.split(r'(?<=[。！？])', s):
            piece = piece.strip()
            if len(CJK.findall(piece)) >= 4:
                out.append((i, piece))
    return out


def drill(book):
    chs = chapters(book)
    if not chs:
        print(f'[ERROR] 在 {book} 下找不到章节', file=sys.stderr)
        return 2
    dims = load_dims()
    total_cjk = sum(len(CJK.findall(c['text'])) for c in chs)
    full = '\n'.join(c['text'] for c in chs)

    # 自动识别主角名（启发式；识别失败则退回「主角/他」弱信号）
    names = identify_protagonist(full)
    if names:
        alt = '|'.join(map(re.escape, names))
        signals = dict(SIGNALS)
        signals['protagonist_acts'] = re.compile(
            rf'({alt})[^。！？\n]{{0,12}}(把|拿|推|递|翻开|抓|拍|摊|走|问|说|指出|算|查)')
    else:
        signals = dict(SIGNALS)
        signals['protagonist_acts'] = re.compile(
            r'主角[^。！？\n]{0,12}(把|拿|推|递|抓|拍|走|问|说)')

    # ---- 结构性信号统计（全书）----
    stats = {k: 0 for k in signals}
    per_chapter = []
    for c in chs:
        row = {'chapter': c['no'], 'file': c['file'],
               'chars': len(CJK.findall(c['text']))}
        for k, rx in signals.items():
            n = len(rx.findall(c['text']))
            row[k] = n
            stats[k] += n
        row['dialog_ratio'] = round(
            sum(len(CJK.findall(d)) for d in DIALOG.findall(c['text']))
            / max(row['chars'], 1), 3)
        per_chapter.append(row)

    # ---- 每个维度的候选改法（2026-12-01 加）----
    #
    # 此前本工具只抽候选证据，抽完就没了下一步，作者仍要靠自己读。
    # `action` 补上「该看哪几处、典型改法是什么」。
    #
    # **仍然不判定**：action 不是评分，不是合格线，也不是编辑本人的意思。
    # 每条的 `where` 必须带具体章号/段落，否则不输出——「建议提升文笔」
    # 这种没有定位的话，写出来等于没写。
    ACTIONS = {
        'D01-payoff': ('爽点是否「被看见」',
                       '对手的负面变化要有旁观者在场，且写得可见（脸色/退让/失态）。'),
        'D02-character': ('性格是否靠行为立起来',
                          '把「他为人如何」的概述句，换成一次具体选择或一次拒绝。'),
        'D03-opening-clutter': ('开篇是否有背景倾倒',
                                '「那年/从前/众所周知」开头的段落，考虑后移或拆散到动作里。'),
        'D04-pacing': ('时间跳跃是否生硬',
                       '「过了三天/转眼」这类转场，补一句感官或动作落点，别直接跳到结果。'),
        'D05-mainline': ('主线目标是否明确',
                         '让主角在中段说出一次「我要什么、为什么现在必须做」。'),
        'D06-logic': ('因果是否只靠连接词',
                      '「因为…所以…」连用的地方，改成先给动作再给结果，让读者自己推。'),
        'D07-immersion': ('情绪是否直述',
                          '「感到/觉得/心里」后面接情绪词时，换成身体反应或动作。'),
        'D08-writing': ('比喻与副词是否过密',
                        '「仿佛/宛如/不禁/竟然」密集处，删掉一半，保留最有力的那一个。'),
        'D09-packaging': ('书名与简介是否贴合正文',
                          '简介里的卖点必须在正文前 3 章有对应场景。'),
        'D10-expectation': ('章末是否留钩子',
                            '「等/早晚/迟早」这类承诺句，放在章末而不是章中。'),
        'D11-supporting-cast': ('配角是否有功能',
                                '「众人/旁边有人」这类群像，至少给一个人一句台词。'),
        'D12-romance': ('感情线是否有递进',
                        '「喜欢/心动」不要只写内心，给一次具体互动。'),
        'D13-layout': ('排版是否规范',
                       '检查全角空格缩进、制表符、异常空行。'),
    }

    def action_for(dim_id, hits, chapters):
        """生成该维度的候选改法。无定位则返回 None，不输出空话。"""
        spec = ACTIONS.get(dim_id)
        if not spec:
            return None
        focus, advice = spec
        where = []
        for h in hits[:3]:
            where.append({'chapter': h['chapter'], 'line': h['line'],
                          'excerpt': h['text']})
        if not where:
            return {
                'focus': focus,
                'advice': advice,
                'where': [],
                'locate_note': ('本维度未抽到候选段落——可能是该维度在本书中'
                                '没有关键词命中，不代表它没问题；请人工通读确认。'),
            }
        return {'focus': focus, 'advice': advice, 'where': where}

    # ---- 每个维度抽候选证据（按维度关键词回抽句子）----
    KEYWORDS = {
        'D01-payoff': ('爽', '痛快', '解气', '打脸', '扬眉', '不敢', '脸色'),
        'D02-character': ('性格', '脾气', '为人', '他这个人', '她知道', '他觉得'),
        'D03-opening-clutter': ('那年', '从前', '以前', '众所周知', '要说起', '话说'),
        'D04-pacing': ('过了三天', '几天后', '与此同时', '转眼', '另一边', '同一时间'),
        'D05-mainline': ('目标', '要查', '要拿', '要救', '必须', '只有'),
        'D06-logic': ('因为', '所以', '于是', '结果', '这才', '原来'),
        'D07-immersion': ('感到', '觉得', '心里', '想起', '不由'),
        'D08-writing': ('仿佛', '宛如', '犹如', '不禁', '竟然'),
        'D09-packaging': ('这书名', '书籍简介', '大纲简介'),
        'D10-expectation': ('等着瞧', '走着瞧', '早晚', '总有一天', '迟早', '接下来', '用不了多久', '倒要看看'),
        'D11-supporting-cast': ('众人', '旁边', '有人', '几个人'),
        'D12-romance': ('喜欢', '心动', '脸红', '心跳加速', '耳根发烫', '小鹿乱撞'),
        'D13-layout': ('　　　　', '\t'),
    }
    evidence = {}
    for dim in dims['dimensions']:
        did = dim['id']
        kws = KEYWORDS.get(did, ())
        hits = []
        for c in chs:
            for ln, s in sentences(c['text']):
                if any(k in s for k in kws):
                    hits.append({'chapter': c['no'], 'line': ln, 'text': s[:60]})
                    if len(hits) >= 4:
                        break
            if len(hits) >= 4:
                break
        evidence[did] = {'name': dim['name'], 'quote': dim['quote'],
                         'candidates': hits,
                         'action': action_for(did, hits, per_chapter)}

    report = {
        'tool': 'qimao_review_drill.py', 'version': 1,
        'scope_note': ('本工具按编辑 13 个批评维度抽取候选证据与结构信号，'
                       '**不判定稿件好坏、不打分、不给合格线**。'
                       '所有信号均为启发式、未校准，只用于让人更快读到该读的段落；'
                       '是否修改由作者读完原文后决定。'),
        'action_note': ('每个维度的 `action` 是**候选改法**：它指出「该看哪几处、'
                        '典型改法是什么」，不是评分、不是合格线、不是编辑本人的意思。'),
        'manuscript': os.path.abspath(book),
        'chapters': len(chs),
        'total_cjk': total_cjk,
        'protagonist_candidates': names,
        'structural_signals': stats,
        'per_chapter': per_chapter,
        'dimension_evidence': evidence,
        'dimensions_source': 'platforms/_core/data/qimao-editor-dimensions.json',
    }
    return report


def render(rep):
    print(f"=== 编辑维度证据抽取：{rep['manuscript']}")
    print(f"    {rep['chapters']} 章 / {rep['total_cjk']} 汉字")
    print('    （本工具不判定好坏，只抽证据；信号未校准，不作改稿依据）\n')

    s = rep['structural_signals']
    print('【结构信号】')
    print(f"  主角主动出手     {s['protagonist_acts']:>4} 次")
    print(f"  对手可见负面变化 {s['opponent_loses']:>4} 次")
    print(f"  旁观者在场       {s['witness_present']:>4} 次")
    print(f"  主角被压         {s['pressure']:>4} 次")
    print()
    print('  三拍结构粗看：被压 → 出手 → 对手变化。')
    if s['opponent_loses'] == 0:
        print('  ⚠ 全书未检出「对手可见负面变化」——按编辑 D01 维度，这是常见弱点。')
    if s['witness_present'] == 0:
        print('  ⚠ 全书未检出旁观者在场——爽点的「被看见」环节可能缺失。')
    print()

    print('【逐章】')
    print(f"  {'章':<5}{'字数':<7}{'对话%':<8}{'出手':<6}{'对手变化':<9}{'旁观':<6}")
    for c in rep['per_chapter']:
        print(f"  {c['chapter']:<5}{c['chars']:<7}{c['dialog_ratio']*100:<8.0f}"
              f"{c['protagonist_acts']:<6}{c['opponent_loses']:<9}{c['witness_present']:<6}")
    print()

    print('【按编辑维度：候选证据（各取前 4 句）】')
    for did, d in rep['dimension_evidence'].items():
        print(f"\n  {did}  {d['name']}")
        print(f"    编辑原话：{d['quote'][:56]}")
        if d['candidates']:
            for e in d['candidates']:
                print(f"    · 第{e['chapter']}章 L{e['line']}  {e['text']}")
        else:
            print('    （未检索到关键词候选——不代表没有，需人读）')
        act = d.get('action')
        if act:
            print(f"    候选改法：{act['focus']}")
            print(f"      {act['advice']}")
            if act.get('locate_note'):
                print(f"      注：{act['locate_note']}")


def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    import tempfile
    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文')
        os.makedirs(body)
        # 平坦样本：主角一直被压，没有对手吃瘪、没有旁观者
        io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8').write(
            '沈括被带走，关进后院小屋。\n\n崔明威胁他。\n\n他没有说话。\n')
        flat = drill(d)
        check(flat['structural_signals']['opponent_loses'] == 0,
              f"平坦样本不应检出对手变化，实际 {flat['structural_signals']}")
        check(flat['structural_signals']['pressure'] > 0, '平坦样本应检出被压')

    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文')
        os.makedirs(body)
        io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8').write(
            '沈括把册子摊在堂上，七个人都在场。\n\n'
            '崔明的脸色变了，说不出话。\n\n'
            '众人看着他后退半步。\n')
        rich = drill(d)
        s = rich['structural_signals']
        check(s['opponent_loses'] > 0, f"应检出对手变化，实际 {s}")
        check(s['witness_present'] > 0, f"应检出旁观者，实际 {s}")
        check(s['protagonist_acts'] > 0, f"应检出主角出手，实际 {s}")

    # 边界声明必须在报告里
    rep = None
    with tempfile.TemporaryDirectory() as d:
        body = os.path.join(d, '正文')
        os.makedirs(body)
        io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8').write('测试。\n')
        rep = drill(d)
    check('不判定' in rep['scope_note'], 'scope_note 必须声明不判定')
    check('未校准' in rep['scope_note'], 'scope_note 必须声明未校准')

    if ok:
        print('SELFTEST PASS：平坦/有爽点样本可区分 + 边界声明完整')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manuscript')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.manuscript:
        print('需要 --manuscript 或 --selftest', file=sys.stderr)
        return 2
    rep = drill(a.manuscript)
    if isinstance(rep, int):
        return rep
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        render(rep)
    return 0


if __name__ == '__main__':
    sys.exit(main())
