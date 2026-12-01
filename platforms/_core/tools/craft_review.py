#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_review.py — 按手工判据抽取「该改的句子」清单（不是打分）

为什么需要它（2026-11-10）：
  `craft_probe.py` 把余华/江南的工法拆成 8 条可计数指标，接入判别力阶梯后
  **全部 NO_SEPARATION**。这条路（计数 → 算 AUC → 看能否分开签约）已经证明
  走不通。本工具不复用那条路，它只回答一个更小的问题：
  **这一句违反了哪条判据、在第几章第几行。**

  所以它输出的是「引用 + 位置 + 判据名」，不是分数、不是排名、不是合格线。

能做什么 / 不能做什么（写死在代码里）：
  * 判据表 17 条，其中只有 2 条完全可机械判定，4 条部分可判，11 条必须人读。
  * 本工具只跑能机械判的（形容词、重复动作/物件），另外把「情绪标签词无征候」
    作为候选列出来供人判断。
  * 剩下 11 条会在输出末尾显式列出「需人工读」，绝不假装覆盖。

复用而非重写：
  * 章节切分 / 句级切分  ← qimao_review_drill.py
  * 对话轮次             ← mood_probe.dialog_turns

退出码永远是 0：这是阅读辅助，不是闸门。

用法:
  python craft_review.py --book works/边镇小吏
  python craft_review.py --book ... --json out.json
  python craft_review.py --selftest
"""
import argparse
import io
import json
import os
import re
import sys
from collections import defaultdict

try:
    '⚠·—≥≤→'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')
CRITERIA = os.path.join(DATA, 'craft-criteria.json')

CJK = re.compile(r'[一-鿿]')
SENT_END = re.compile(r'(?<=[。！？…])')

# 评价性形容词 / 程度副词 / 装饰性副词 / 四字套语（判据 4：形容词换物）
# 只收「删掉后能换成具体可见物」的词；身份、颜色、法律类别等必要限定词不收。
EVAL_ADJ = [
    '潦倒', '凄凉', '可怜', '悲惨', '孤独', '深刻', '难看', '不好', '很好', '不错',
    '可怕', '恐怖', '惊人', '骇人', '狰狞', '阴森', '温馨', '温暖', '甜蜜', '悲哀',
    '悲凉', '悲伤', '沉痛', '沉重', '轻松', '庄严', '肃穆', '诡异', '古怪', '奇妙',
]
DEGREE_ADV = [
    '无比', '十分', '非常', '极其', '异常', '格外', '分外', '颇为', '甚是', '很是',
    '极为', '最', '太', '更',
]
DECOR_ADV = ['缓缓', '静静', '深深', '默默', '悄悄', '慢慢', '轻轻', '淡淡', '微微']
FOUR_CHAR_IDIOM = [
    '心如刀割', '泪如雨下', '五味杂陈', '百感交集', '如释重负', '恍然大悟',
    '目瞪口呆', '面如土色', '魂飞魄散', '肝胆俱裂', '痛不欲生', '悲痛欲绝',
    '衣冠整齐', '衣冠楚楚', '道貌岸然', '处心积虑', '不动声色', '意味深长',
    '语重心长', '意味深长', '不寒而栗', '毛骨悚然',
]

# 情绪标签词（判据 1：情绪有主有征候，partial）
EMOTION_LABEL = [
    '笼罩着', '弥漫着', '说不出的', '莫名的', '一股说不清',
    '气氛', '空气中的',
]

# 「动作被特写」的候选模式（判据 11/7：复现必变义 / 动作有账）
# 只找会被读者记住的「物」，不找身体部位。
# 2026-11-10 修：原词表含「手指」「指节」「袖口」「衣角」——这些是人物的身体/衣着，
# 每个人身上都有，出现三次不构成「节拍器」。实测全稿 4 处「手指」全是误报。
ACTION_OBJECT = re.compile(
    r'(灯焰|灯苗|灯罩|灯座|茶碗|碗盖|碗底|封皮|册页|纸角|账页|'
    r'刀鞘|门框|门槛|椅腿|镇纸|土团|朱砂|布袋|木匣|纸条)'
)

# 公关/必要限定词白名单：这些「形容」不是偷懒，扫到时跳过。
ADJ_WHITELIST = {'最', '太', '更'}


def load_criteria(path=CRITERIA):
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


def criteria_by_id(doc):
    return {c['id']: c for c in doc['criteria']}


def read_chapters(book):
    """返回 [(chapter_name, [lines])]。复用 qimao_review_drill 的目录约定。"""
    body = os.path.join(book, '正文')
    root = body if os.path.isdir(body) else book
    files = sorted(f for f in os.listdir(root) if f.endswith('.md'))
    out = []
    for name in files:
        path = os.path.join(root, name)
        with io.open(path, encoding='utf-8') as f:
            out.append((name, f.read().splitlines()))
    return out


OPEN_QUOTES = '“「'
CLOSE_QUOTES = '”」'
SENT_MARKS = '。！？…'


def split_sentences(text):
    """按句末标点切句，但**不切引号内部**，且在收引号后断句。

    为什么要自己写：`re.split(r'(?<=[。！？…])')` 会把
    `“你脸色很难看。”他说。` 切成两半，引号配对被破坏，
    后面「台词还是叙述」的判断全部失真。

    收引号紧跟在句末标点后面（`。」`、`。”`）时，那一处本身就是一个句界：
    `「走。」他站起来。` 必须切成两句，否则台词和叙述黏在一起。
    """
    out, buf, depth = [], [], 0
    for ch in text:
        buf.append(ch)
        if ch in OPEN_QUOTES:
            depth += 1
        elif ch in CLOSE_QUOTES:
            depth = max(0, depth - 1)
            if depth == 0 and len(buf) >= 2 and buf[-2] in SENT_MARKS:
                out.append(''.join(buf).strip())
                buf = []
        elif ch in SENT_MARKS and depth == 0:
            out.append(''.join(buf).strip())
            buf = []
    tail = ''.join(buf).strip()
    if tail:
        out.append(tail)
    return [s for s in out if s]


def iter_sentences(lines):
    """(行号, 句子)。行号 1-based，与编辑器一致。"""
    for idx, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        s = re.sub(r'^#+\s*', '', s)
        if not s:
            continue
        for part in split_sentences(s):
            if part:
                yield idx, part


QUOTED = re.compile(r'“[^”]{0,300}”|「[^」]{0,300}」')

# 数量词里的「十分」不是程度副词：四十分钟 / 二十分 / 十分之一
# 这一类子串误判在《顶职》上实测占形容词命中的 40%。
NUMBER_WITH_FEN = re.compile(r'[一二三四五六七八九十百千两零〇0-9]十[分钟分]')


def mask_numbers(sent):
    """把数量词整体抹掉，避免「四十分钟」被当成「十分」+「钟」。"""
    return NUMBER_WITH_FEN.sub('＿', sent)


def outside_quotes(sent):
    """台词里的话是人物在说，不算叙述者偷懒；只判引号外的叙述。"""
    return QUOTED.sub('', sent)


def scan_adjectives(chapters, crit):
    """判据 4：形容词换物。返回 [(chapter, line, sentence, marker, kind)]"""
    hits = []
    kinds = (
        ('idiom', FOUR_CHAR_IDIOM),
        ('eval_adj', EVAL_ADJ),
        ('degree_adv', DEGREE_ADV),
        ('decor_adv', DECOR_ADV),
    )
    for chapter, lines in chapters:
        for line_no, sent in iter_sentences(lines):
            narrative = outside_quotes(sent)
            if not narrative.strip():
                continue          # 整句都是台词，没有叙述者的话可判
            # 数量词里的字不是修饰语（「四十分钟」≠「十分」+「钟」）
            narrative = mask_numbers(narrative)
            for kind, words in kinds:
                for w in words:
                    if w in ADJ_WHITELIST:
                        continue
                    if w in narrative:
                        hits.append({
                            'criterion': crit['id'],
                            'criterion_name': crit['name'],
                            'chapter': chapter,
                            'line': line_no,
                            'sentence': sent,
                            'marker': w,
                            'kind': kind,
                        })
                        break
    return hits


def scan_emotion_labels(chapters, crit):
    """判据 1（partial）：情绪标签词出现的地方，交给人判断有没有征候。"""
    hits = []
    for chapter, lines in chapters:
        for line_no, sent in iter_sentences(lines):
            for w in EMOTION_LABEL:
                if w in sent:
                    hits.append({
                        'criterion': crit['id'],
                        'criterion_name': crit['name'],
                        'chapter': chapter,
                        'line': line_no,
                        'sentence': sent,
                        'marker': w,
                        'kind': 'emotion_label',
                        'needs_human': True,
                    })
                    break
    return hits


def scan_repeats(chapters, crit, min_count=3):
    """判据 7 / 11（partial）：同章内同一「动作 + 物」出现 ≥3 次。

    机器只负责把「被反复特写的东西」找出来；有没有变义、进不进三本账，
    仍然要人判。这里的阈值 3 来自判据定义本身（「第二次」才算复现，
    「≥3 次」才构成节拍器），不是拟合出来的。
    """
    per_chapter = defaultdict(lambda: defaultdict(list))
    for chapter, lines in chapters:
        for line_no, sent in iter_sentences(lines):
            for m in ACTION_OBJECT.finditer(sent):
                per_chapter[chapter][m.group(1)].append((line_no, sent))

    hits = []
    for chapter, objects in per_chapter.items():
        for obj, occurrences in objects.items():
            if len(occurrences) < min_count:
                continue
            lines_seen = [o[0] for o in occurrences]
            hits.append({
                'criterion': crit['id'],
                'criterion_name': crit['name'],
                'chapter': chapter,
                'line': lines_seen[0],
                'sentence': occurrences[0][1],
                'marker': obj,
                'kind': 'repeat',
                'occurrences': [{'line': ln, 'sentence': s} for ln, s in occurrences],
                'needs_human': True,
                'note': f'「{obj}」在本章出现 {len(occurrences)} 次（行 {lines_seen}）；'
                        f'需人判：每次是否带来新信息',
            })
    return hits


def scan_text_corruption(chapters):
    """机械错误，不是判据命中：连续重复的半句 / 明显复制粘贴。"""
    out = []
    for chapter, lines in chapters:
        for idx, line in enumerate(lines, 1):
            s = line.strip()
            if len(s) < 12:
                continue
            half = len(s) // 2
            left, right = s[:half], s[half:]
            if left and left == right:
                out.append({'chapter': chapter, 'line': idx, 'sentence': s,
                            'reason': '整句对折重复'})
                continue
            # 「X，」重复两次的粘贴残留
            m = re.search(r'(.{6,}?)[，,]\s*(.{0,4})[，,].{0,4}?\1', s)
            if m:
                out.append({'chapter': chapter, 'line': idx, 'sentence': s,
                            'reason': '半句重复出现'})
    return out


def review(book, doc=None):
    doc = doc or load_criteria()
    ids = criteria_by_id(doc)
    chapters = read_chapters(book)

    findings = []
    findings += scan_adjectives(chapters, ids['adjective-to-object'])
    findings += scan_emotion_labels(chapters, ids['emotion-has-owner'])
    findings += scan_repeats(chapters, ids['recurrence-changes-meaning'])

    corruption = scan_text_corruption(chapters)

    covered = {'adjective-to-object', 'emotion-has-owner', 'recurrence-changes-meaning'}
    manual = [c for c in doc['criteria'] if c['id'] not in covered]

    return {
        'book': os.path.basename(os.path.normpath(book)),
        'findings': findings,
        'text_corruption': corruption,
        'manual_criteria': [
            {'id': c['id'], 'name': c['name'], 'test_question': c['test_question']}
            for c in manual
        ],
        'note': ('本清单是阅读辅助，不是评分。每条命中都要人判断真假；'
                 '未覆盖的判据必须人工读。'),
    }


def render(rep):
    print(f"=== 判据命中：{rep['book']} ===")
    print()
    by_crit = defaultdict(list)
    for f in rep['findings']:
        by_crit[(f['criterion_name'], f['criterion'])].append(f)

    for (name, cid), items in sorted(by_crit.items(), key=lambda kv: -len(kv[1])):
        print(f'[{name}] {len(items)} 处')
        for f in items[:8]:
            print(f"  {f['chapter']} L{f['line']}")
            print(f"    「{f['sentence'][:40]}」")
            if f.get('note'):
                print(f"    → {f['note']}")
            else:
                print(f"    → 命中词「{f['marker']}」（{f['kind']}），需人判是否可换物")
        if len(items) > 8:
            print(f'  …其余 {len(items) - 8} 处（见 --json）')
        print()

    if rep['text_corruption']:
        print(f"[TEXT_CORRUPTION] {len(rep['text_corruption'])} 处（非判据命中，是机械错误）")
        for c in rep['text_corruption'][:5]:
            print(f"  {c['chapter']} L{c['line']}  {c['reason']}")
            print(f"    「{c['sentence'][:40]}」")
        print()

    print(f"需人工读的 {len(rep['manual_criteria'])} 条（机器不判）：")
    for c in rep['manual_criteria']:
        print(f"  {c['name']:<14}{c['test_question']}")
    print()
    print('边界：本工具不输出得分、不判合格线、不作签约预测。')
    print('      每条命中都要人判断真假；上面列出的手工判据必须逐条读原文。')


def selftest():
    """判据表结构 + 探测器行为。返回 0/1。"""
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    doc = load_criteria()
    crits = doc['criteria']
    c(len(crits) == 17, f'判据应为 17 条，实际 {len(crits)}')
    c(len({x["id"] for x in crits}) == len(crits), '判据 id 重复')
    for x in crits:
        c(bool(x.get('source')), f'{x["id"]} 缺 source')
        c(x.get('mechanizable') in ('yes', 'partial', 'no'),
          f'{x["id"]} mechanizable 取值非法')
        c(bool(x.get('test_question')), f'{x["id"]} 缺五秒判法')
    counts = doc['notes']['counts']
    actual_yes = sum(1 for x in crits if x['mechanizable'] == 'yes')
    actual_no = sum(1 for x in crits if x['mechanizable'] == 'no')
    c(counts['mechanizable_yes'] == actual_yes, 'notes 里的 yes 计数与实际不符')
    c(counts['mechanizable_no'] == actual_no, 'notes 里的 no 计数与实际不符')
    c(len(doc.get('retired') or []) >= 10, '淘汰清单过短，说明没真淘汰')

    # 探测器行为
    doc_ids = criteria_by_id(doc)
    fake = [('测试章.md', [
        '# 标题',
        '他脸色很难看。',
        '“你脸色很难看。”他说。',        # 台词里的形容，不该命中
        '灯焰被他的动作带得一歪。',
        '灯焰跟着他的气偏了一下。',
        '灯焰又晃了一下。',
        '院子里弥漫着说不出的气氛。',
    ])]
    adj = scan_adjectives(fake, doc_ids['adjective-to-object'])
    lines = {h['line'] for h in adj}
    c(2 in lines, '叙述句里的「难看」应命中')
    c(3 not in lines, '台词里的「难看」不该命中')
    emo = scan_emotion_labels(fake, doc_ids['emotion-has-owner'])
    c(any('弥漫' in h['sentence'] for h in emo), '情绪标签词应命中')
    rep_hit = scan_repeats(fake, doc_ids['recurrence-changes-meaning'])
    c(any(h['marker'] == '灯焰' for h in rep_hit), '同章 3 次「灯焰」应命中')
    rep_hit2 = scan_repeats(fake, doc_ids['recurrence-changes-meaning'], min_count=9)
    c(not rep_hit2, '阈值调高后不该命中')

    if ok:
        print('SELFTEST PASS：判据表 17 条结构完整、探测器方向正确')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book', help='稿件目录（含 正文/ 或直接放 .md）')
    ap.add_argument('--json', help='把结果写到该 JSON 文件')
    ap.add_argument('--criteria', default=CRITERIA, help='判据表路径')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')

    rep = review(a.book, load_criteria(a.criteria))
    render(rep)

    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
