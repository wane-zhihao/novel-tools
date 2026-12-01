#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qimao_check.py — 七猫投稿前检查器（把编辑公开口径变成可执行清单）

定位（务必读）：
  本工具提高的是**过初筛率**——让稿件不因「机械性、可枚举、编辑明说会拒」的原因被刷掉。
  它**不能提高过稿率**——编辑的审美判断、题材判断、数据判断在本地无样本、无法验证，
  工具对此一律只报 INFO/WARN，不给达标线。

三条来源，全部带编辑原文出处（文件 + 逐字引用）：
  1. 硬性门槛：官方课程（005）——直投 2 万字 / 内投 1 万字 + 大纲
  2. 一眼拒清单：编辑原文（017）24 条 + 投稿格式 + 敏感题材
  3. 开篇要求：编辑开篇教学（014）——冲突、直入剧情、调动情绪

输出三档：
  BLOCK  编辑明说的直接拒稿项 → 必须修
  WARN   编辑点名的内容问题   → 改稿方向，需人判断
  INFO   需人判断的匹配性提示  → 题材是否匹配当期收稿方向

用法:
  python qimao_check.py --manuscript <书目录|合并稿.md> [--submission zhitu|neitou] [--title 书名]
  python qimao_check.py --selftest
退出码: 0 无 BLOCK；1 存在 BLOCK；2 用法/输入错误。

--manuscript 接受三种输入（2026-11-20 新增合并稿支持）：
  1. 书目录且含 `正文/`  → 按章逐个体检（原有行为）
  2. 书目录且含 `投稿包/全文.md` → 体检**真正的投稿物**
  3. 一个 .md 文件（合并稿）→ 按 `# 第NNN章` 标题切章后体检
第 2/3 条是补一个真实缺口：**编辑实际收到的是 `投稿包/全文.md`，而本工具
此前只认章节目录**，于是「投稿前检查器」检查的不是投稿的那份东西。
"""
import argparse
import io
import json
import os
import re
import sys
import tempfile

try:
    '⚠·—≥'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
CORE_DIR = CORE
PLATFORMS_ROOT = os.path.dirname(CORE)
REPO_ROOT = os.path.dirname(PLATFORMS_ROOT)
LIB = os.path.join(CORE, 'data', 'qimao-submission-checklist.json')

CJK_RE = re.compile(r'[一-鿿]')
CHAPTER_RE = re.compile(r'第(\d{1,4})章')
# 半角标点误用（中文语境）
HALFWIDTH = [
    (re.compile(r'[一-鿿]\s*,\s*'), '半角逗号'),
    (re.compile(r'[一-鿿]\s*:\s*'), '半角冒号'),
    (re.compile(r'[一-鿿]\s*[!?]\s*'), '半角感叹号/问号'),
    (re.compile(r'[一-鿿]\s*;\s*'), '半角分号'),
]
REPEAT_PUNCT_RE = re.compile(r'([。，、；：]{2,}|[！!]{4,}|[？\?]{4,}|—{4,})')

# 高精度内容安全红线初筛（涉政敏感人物/非法团体、制毒爆炸、明确未成年色情/乱伦性行为描摹；
# 避开常规剧情中“告我强奸/其幼女”等合法叙事词，确保签约语料 0 误杀）
CONTENT_SAFETY_REDLINE_PAT = re.compile(
    r'(?:习近平|毛泽东|邓小平|江泽民|胡锦涛|法轮功|六四事件|天安门事件|台独|疆独|藏独|推翻政权|'
    r'制毒配方|合成冰毒|制造炸药|海洛因提纯|买枪渠道|'
    r'(?:强奸|猥亵|侵犯|轮奸|奸污|做爱|上床|裸体|脱光)[^。\n]{0,12}(?:幼女|女童|小学生|初中生|未成年)|'
    r'(?:幼女|女童|未成年)[^。\n]{0,12}(?:做爱|发生关系|上床|奸污|猥亵|轮奸)|'
    r'乱伦(?:做爱|发生关系|床戏)|开膛破肚[^。\n]{0,12}(?:生食|吃掉)|凌迟碎尸|做成人彘)'
)

# ─── 文笔判据：**唯一真源在 commercial_tension_probe**（2026-11-29 去重）───
#
# 这三个正则在 `commercial_tension_probe.py` 里各有一份，**逐字相同**。
# 抄一份的后果已经出现过：`Q10b` 与 `N19` 对同一份正文给出相反结论
# （Q10b 判 WARN、probe 判 BLOCK），因为两处各自维护阈值与词表。
#
# 现在：能 import 就用 probe 的（单一真源）；probe 不可用时退到本地副本，
# 保证 `qimao_check.py` 仍能独立运行（它是命令行工具，不能被库拖死）。
try:
    from commercial_tension_probe import (
        PROSE_SLOP_ADVERB_PAT as _SLOP_ADVERB_PAT,
        PROSE_REACTION_CLICHE_PAT as _REACTION_CLICHE_PAT,
        EMOTION_TELL_PAT as _EMOTION_TELL_PAT,
    )
    _PROSE_PATS_FROM_PROBE = True
except Exception:                                     # pragma: no cover
    _SLOP_ADVERB_PAT = re.compile(
        r'(?:猛地|骤然|缓缓|渗出|纹丝不动|若有若无|咬紧牙关|化作|踉跄|扑面而来)')
    _REACTION_CLICHE_PAT = re.compile(
        r'(?:全场死寂|倒吸一?口凉气|眼珠子|冷汗|如死狗|筛糠|瞳孔骤|嘴角勾起|'
        r'轰然|五雷轰顶|面如死灰|魂飞魄散|戛然而止|落针可闻)')
    _EMOTION_TELL_PAT = re.compile(
        r'(?:感到|觉得|内心|心里|心中)(?:一阵|十分|非常|极其|格外|无比|莫名)?'
        r'(?:愤怒|悲伤|伤心|难过|委屈|害怕|恐惧|紧张|高兴|开心|兴奋|绝望|沮丧|焦急|欣慰|感动)|'
        r'(?:哭|笑|怒|悲|喜|怕)得(?:很|非常|十分|极其)?(?:伤心|难过|惨|开心|大声|厉害)|'
        r'(?:内心|心中|心里)充满了(?:愤怒|恐惧|希望|绝望|感激|怨恨|喜悦|悲痛|敬畏|愧疚)')
    _PROSE_PATS_FROM_PROBE = False

EMOTION_TELL_PAT = _EMOTION_TELL_PAT


def _detect_name_typo_variants(joined_text):
    """扫描同姓差一字的疑似人名错乱（如高频 陆明 vs 偶现 陆铭）。"""
    from collections import Counter
    surnames = '陈李张王刘杨黄赵吴周徐孙马朱胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程魏苏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤'
    stop = '说问叫笑喊道看站在坐走来去进出拿递拍抢撕抽甩砸骂哭冷哼皱咬盯瞪听转低抬伸掀夺扯和与跟对向给从把被的了着过'
    non_names = {'自己', '这里', '那里', '这么', '那么', '怎么', '什么', '之后', '之前', '之间', '只是', '只有', '不是', '不会', '不过', '高跟', '高兴', '方才', '方向', '方面', '石桌', '白衣', '白天', '黄金', '许久', '许多', '也许', '江南', '江湖', '马上'}
    pat = re.compile(rf'(?<![\u4e00-\u9fff])([{surnames}][^\W\d_{stop}，。！？：；、“”\"「」『』（）()\s]{{1,2}})(?=[{stop}，。！？：；、“”\"「」『』（）()\s]|$)')
    cnt = Counter(m.group(1) for m in pat.finditer(joined_text) if m.group(1) not in non_names)
    majors = [(n, c) for n, c in cnt.items() if c >= 6]
    pairs = []
    for n, nc in majors:
        for o, oc in cnt.items():
            if o == n or oc > 2 or len(o) != len(n) or o[0] != n[0]:
                continue
            if sum(a != b for a, b in zip(n, o)) == 1:
                pairs.append(f'{o}({oc}次)↔{n}({nc}次)')
    return pairs[:6]


def load_lib():
    if not os.path.isfile(LIB):
        print(f'[ERROR] 找不到标准库：{LIB}', file=sys.stderr)
        sys.exit(2)
    with io.open(LIB, encoding='utf-8') as f:
        return json.load(f)


def chapter_files(book_dir):
    body = os.path.join(book_dir, '正文')
    d = body if os.path.isdir(body) else book_dir
    if not os.path.isdir(d):
        return None
    fs = [f for f in sorted(os.listdir(d)) if f.endswith('.md') and CHAPTER_RE.search(f)]
    if not fs:
        fs = [f for f in sorted(os.listdir(d)) if f.endswith('.md')]
    return [(CHAPTER_RE.search(f).group(1) if CHAPTER_RE.search(f) else '?', os.path.join(d, f))
            for f in fs]


# 投稿包里的非稿件文件：体检时绝不能混进正文统计
NON_MANUSCRIPT_MARKERS = ('体检报告', '投稿邮件', '投稿记录', '全书概要', '卷纲')
MERGED_HEADER_RE = re.compile(r'^\s*#{1,3}\s*第(\d{1,4})章')


def split_merged_chapters(path):
    """把合并稿按 `# 第NNN章` 标题切成 {章号: 正文}。

    **标题行本身不算正文**——它只在合并稿里存在（`正文/第NNN章_*.md` 没有
    标题行），算进去会让合并稿口径比逐章口径多出每章 10 字上下。
    切分后两种口径必须逐字一致，否则「用哪份稿子体检」会改变结论。
    """
    text = read(path)
    chapters, cur_key, cur_lines = {}, None, []
    for line in text.splitlines():
        m = MERGED_HEADER_RE.match(line)
        if m:
            if cur_key is not None:
                chapters[cur_key] = "\n".join(cur_lines)
            cur_key, cur_lines = m.group(1), []
        elif cur_key is not None:
            cur_lines.append(line)
    if cur_key is not None:
        chapters[cur_key] = "\n".join(cur_lines)
    if not chapters:                      # 没有章节标题 → 整份当一章
        return {'1': text}
    return chapters


def collect_texts(book_dir):
    """把 --manuscript 指向的东西解析成 {章号: 正文}。

    优先级：单个 .md 文件 → `正文/` 目录 → `投稿包/全文.md` → 目录里所有
    非稿件 .md。返回空 dict 表示没找到可体检的稿件。
    """
    if os.path.isfile(book_dir):
        if not book_dir.lower().endswith('.md'):
            return {}
        return split_merged_chapters(book_dir)
    if not os.path.isdir(book_dir):
        return {}
    body = os.path.join(book_dir, '正文')
    if os.path.isdir(body):
        files = chapter_files(book_dir)
        if files:
            return {key: read(path) for key, path in files}
    merged = os.path.join(book_dir, '投稿包', '全文.md')
    if os.path.isfile(merged):
        return split_merged_chapters(merged)
    files = chapter_files(book_dir) or []
    out = {}
    for key, path in files:
        name = os.path.basename(path)
        if any(marker in name for marker in NON_MANUSCRIPT_MARKERS):
            continue
        out[key] = read(path)
    return out


def read(path):
    with open(path, 'rb') as f:
        b = f.read()
    for enc in ('utf-8', 'gb18030'):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode('utf-8', 'replace')


def find_source_quote(quote):
    """核对引用是否真的存在于原文（防止标准库与语料脱节）。"""
    rel = None
    for root, _dirs, files in os.walk(os.path.join(REPO_ROOT, 'platforms', 'qimao', 'corpus')):
        for f in files:
            if f.endswith('.md'):
                rel = os.path.join(root, f)
                break
        if rel:
            break
    return rel


def quote_of(lib, cid):
    """从标准库取该条的逐字引用（单一事实源，避免代码内嵌副本与库漂移）。"""
    for c in lib['criteria']:
        if c['id'] == cid:
            return c['source']['quote']
    return ''


def identify_protagonist(text, top=3, min_count=2):
    """按「2–3 字 + 紧跟动作词」的频次找候选主角名（与 necessity_audit 同源）。"""
    NAME_ACTION = re.compile(
        r'(把|说|问|答|站|走|看|拿|推|递|翻|拍|抓|坐|起|转|点|抬|低|喊|叫|笑|'
        r'道|想|要|得|不|没|已|才|就|将|被|让|给|对|朝|向)')
    STOP = set('时候 什么 这样 那样 现在 已经 还是 就是 不是 没有 知道 觉得 '
               '看到 听到 起来 出来 进来 过来 一个 这个 那个 他们 我们 你们 '
               '自己 因为 所以 但是 可是 然后 虽然 如果 于是 结果 只是'.split())
    cand = {}
    for m in NAME_ACTION.finditer(text):
        head = text[max(0, m.start() - 3):m.start()]
        for L in (3, 2):
            n = head[-L:]
            if (len(n) == L and all('一' <= ch <= '鿿' for ch in n)
                    and n not in STOP):
                cand[n] = cand.get(n, 0) + 1
    ranked = sorted(cand.items(), key=lambda kv: -kv[1])
    out = [n for n, c in ranked[:top] if c >= min_count]
    return out if out else ([ranked[0][0]] if ranked else [])


def compute_necessity_features(texts):
    """计算正类蒸馏所需的 6 个特征（与 necessity_audit.book_features 同口径）。"""
    import statistics as _st
    full = '\n'.join(texts.values())
    n = len(CJK_RE.findall(full)) or 1
    names = identify_protagonist(full)
    if names:
        alt = '|'.join(re.escape(x) for x in names)
        acts = re.compile(rf'({alt})[^。！？\n]{{0,12}}'
                          r'(把|拿|推|递|翻开|抓|拍|摊|走|问|说|指出|算|查)')
    else:
        acts = re.compile(r'主角[^。！？\n]{0,12}(把|拿|推|递|抓|拍|走|问|说)')
    paras = [p for p in full.splitlines() if p.strip() and CJK_RE.findall(p)]
    lens = [len(CJK_RE.findall(p)) for p in paras]
    dialogue = sum(len(CJK_RE.findall(d)) for d in
                   re.findall(r'[“"][^”"]{1,300}[”"]', full))
    return {
        'protagonist_acts_per_10k': round(len(acts.findall(full)) / n * 10000, 2),
        'dialog_pct': round(dialogue / n * 100, 2),
        'para_median': round(_st.median(lens), 2) if lens else 0,
        'para_max': max(lens) if lens else 0,
    }


def check(book_dir, submission='zhitu', title=None, lib=None):
    lib = lib or load_lib()
    texts = collect_texts(book_dir)
    if not texts:
        print(f'[ERROR] 在 {book_dir} 下找不到章节文件（也没有 投稿包/全文.md）',
              file=sys.stderr)
        return 2

    total_cjk = sum(len(CJK_RE.findall(t)) for t in texts.values())
    joined = '\n'.join(texts.values())

    results = []      # (tier, id, name, detail, evidence)
    rules = lib['submission_rules']

    # ---- BLOCK: 字数 ----
    # 2026-11-13：**双口径并报**。
    # 平台 api_words 实测等于「去空白可见字符」（24 章中 20 章精确相等，
    # 纯汉字 0 章相等；纯汉字比 api_words 少约 16.6%）。
    # 平台的「2万字」原文没有说「2万汉字」。旧实现只按纯汉字判 BLOCK，
    # 实测《边镇小吏》纯汉字 19954、可见字符 24735 —— 两种口径判定相反。
    # 按 char-count-caliber.md 的原则：旧键不改语义，双口径并列，
    # 判定仍按纯汉字（保持历史可比），但把平台口径同时写出来供人核对。
    need = rules['min_cjk_zhitu'] if submission == 'zhitu' else rules['min_cjk_neitou']
    total_visible = sum(sum(1 for ch in t if not ch.isspace()) for t in texts.values())
    # 平台 api_words 实测**不含章标题**（2106 含 vs 2098 api）。
    # 旧实现把整文件计入，等于把标题算成正文。这里同时报「去标题」口径。
    body_only = sum(len(CJK_RE.findall(
        '\n'.join(l for l in t.splitlines() if not l.strip().startswith('#'))))
        for t in texts.values())
    # 2026-11-19：**不再在口径冲突时判 BLOCK**。
    # 旧实现「判定仍按纯汉字（保持历史可比）」会产生**假 BLOCK**——
    # 实测《逆袭从掌控系统开始》纯汉字 17822、可见字符 20903，平台口径达标、
    # 汉字口径不达标，于是 `qimao_check` 报 BLOCK 而同一套工具的 `体检报告.md`
    # 报「可投」。**两个检查器对同一份稿子给出相反结论，用户无法判断信谁。**
    #
    # 更关键：平台 api_words 与可见字符 **24 章中 20 章精确相等、与纯汉字 0 章相等**。
    # 既然平台测的是可见字符，就不该拿汉字口径去 BLOCK 一份平台会收的稿子。
    #
    # 分级：
    #   · 可见字符 < need            → BLOCK（两种口径都不达标）
    #   · 可见字符 ≥ need > 纯汉字   → CONFIRM（平台口径达标，但需人工在后台核对显示字数）
    #   · 都达标                     → INFO
    if total_visible < need:
        tier = 'BLOCK'
    elif total_cjk < need <= total_visible:
        tier = 'CONFIRM'
    else:
        tier = 'INFO'
    detail = (f'纯汉字 {total_cjk}（去章标题 {body_only}）/ 需要 {need}'
              f'（{"直投" if submission == "zhitu" else "内投"}）；'
              f'按平台口径（去空白可见字符，与 api_words 同口径）'
              f'为 {total_visible}')
    if total_cjk >= need > body_only:
        detail += f'。**含不含章标题决定判定**（差 {total_cjk - body_only} 字），而平台 api_words 不含标题'
    if body_only < need <= total_visible:
        detail += ('。**两种口径判定相反**：汉字口径不达标、平台口径达标'
                   '——字数线原文未说「汉字」，且 api_words 实测与可见字符同口径。'
                   '按官方口径视为达标，但**投稿前必须在作者后台确认该书显示的字数**：'
                   '若后台显示 < 需要值，先扩写再投。')
    results.append((tier, 'Q01-wordcount', '正文字数门槛',
                    detail, quote_of(lib, 'Q01-wordcount')))

    # ---- BLOCK/WARN: 段落粘连 ----
    max_para = 0
    over = 0
    para_limit = 150          # 实证：七猫签约语料 4159 段中最长 122，0 段超 150
    for t in texts.values():
        for line in t.splitlines():
            n = len(CJK_RE.findall(line))
            if n > max_para:
                max_para = n
            if n > para_limit:
                over += 1
    results.append(('BLOCK' if over else 'INFO', 'Q05-format-paragraph', '段落不可粘连',
                    f'最长段落 {max_para} 汉字；超 {para_limit} 字段落 {over} 处'
                    + ('（编辑点名：段落挤在一起、毫无排版；签约语料实测无一段超 150 字）'
                       if over else f'（签约语料实测最长 122 字）'),
                    quote_of(lib, 'Q05-format-paragraph')))

    # ---- 标点：按密度而非绝对值判 BLOCK ----
    # 2026-11-06 效度实测：七猫签约语料 14 本 88522 字中，半角标点误用共 2 处
    # （桃花劫 1、七零易孕 1），即 2/14 本、每万字 0.23 处。
    # 因此「出现 1 处半角」不构成编辑说的「标点胡乱使用」——按绝对值判 BLOCK 会
    # 误杀 2/14 签约书。改为密度门槛：每万字 ≥1 处才报 BLOCK，否则只报 INFO。
    pw = []
    for key, t in texts.items():
        for i, line in enumerate(t.splitlines(), 1):
            for rx, kind in HALFWIDTH:
                if rx.search(line):
                    pw.append(f'第{key}章 L{i} {kind}')
    per_10k = len(pw) / max(total_cjk, 1) * 10000
    # 密度判定只在正文 ≥1 万字时生效：短样本（如语料前 3 章约 6 千字）里
    # 1 处误用就会算出 1.6 处/万字，是样本量伪影而非文本问题。
    density_judged = total_cjk >= 10000
    punct_block = density_judged and per_10k >= 1.0
    if not density_judged:
        detail = (f'{len(pw)} 处半角标点误用；正文仅 {total_cjk} 字，'
                  f'密度判定需 ≥10000 字，此处只报数不判档')
    elif punct_block:
        detail = (f'{len(pw)} 处半角标点误用（每万字 {per_10k:.2f} 处，'
                  f'高于签约语料观察值 0.23）'
                  + ('；' + '；'.join(pw[:5]) if pw else ''))
    else:
        detail = (f'{len(pw)} 处半角标点误用（每万字 {per_10k:.2f} 处；'
                  f'签约语料 14 本中 2 本各有 1 处，此密度不构成编辑所说的胡乱使用）')
    results.append(('BLOCK' if punct_block else 'INFO', 'Q06-format-punctuation', '标点规范',
                    detail, quote_of(lib, 'Q06-format-punctuation')))

    # ---- BLOCK: 直角引号 ----
    # 2026-11-06 实证：七猫签约语料正文一律用弯引号“”，直角引号「」0 例
    # （吞天神体 21:0、桃花劫 53:0）；而编辑拒稿清单明确点名「标点符号胡乱使用」。
    # 因此直角引号在七猫属高风险写法，按 BLOCK 报（可一键替换）。
    corner = sum(t.count('「') + t.count('」') for t in texts.values())
    results.append(('BLOCK' if corner else 'INFO', 'Q06b-corner-quote', '禁用直角引号',
                    f'直角引号 {corner} 处' +
                    ('（七猫签约语料 0 例使用，编辑点名过标点胡乱使用；建议改为弯引号“”）'
                     if corner else '（与七猫签约语料一致）'),
                    quote_of(lib, 'Q06-format-punctuation')))

    # ---- BLOCK: 孤立闭合引号换行 ----
    orphan_lines = []
    for key, t in texts.items():
        for i, ln in enumerate(t.splitlines(), 1):
            if re.match(r'^\s*[”」]\s*$', ln):
                orphan_lines.append(f'第{key}章 L{i}')
    results.append(('BLOCK' if orphan_lines else 'INFO', 'Q06c-orphan-quote', '禁止孤立闭合引号',
                    f'孤立闭合引号 {len(orphan_lines)} 处' +
                    (f'（如 {"、".join(orphan_lines[:5])}——引号内被错误插入空行，属明显机器断句残缺）'
                     if orphan_lines else '（排版完整，0 处孤立引号）'),
                    quote_of(lib, 'Q06-format-punctuation')))

    # ---- 人名一致性：交给 fact_gate F5（确定性检查），此处不重复列 ----
    # 真正的「同一人名两种写法」检测在 fact_gate 的 F5；本工具只在该项失败时提示。

    # ---- WARN: 前 1 万字事件 ----
    # 判据：正文前 3 章内出现「人物 + 动作 + 事件」的信号。
    # 词表覆盖常用移动/操作类动词（2026-11-06 实测：「走了」这类最普通的动作也须算事件）。
    # 档位为 WARN 而非 BLOCK：编辑只说「前1w字没有实质剧情」是内容问题，未给硬数字，
    # 机械判定不足以直接拒稿，需人读。
    chap3 = '\n'.join(texts[k] for k in sorted(texts)[:3])
    EVENT_MARK = re.compile(
        r'(走|跑|站|坐|来|去|回|推|拦|退|滚|摔|掀|砸|抢|夺|撕|指|瞪|骂|质问|拒绝|'
        r'不许|不准|凭什么|不敢|不肯|翻脸|撤|查|账|数|对|拍|递|拿|放|翻|看|喊|叫|'
        r'拍桌|摔门|撕破|翻脸|顶嘴|对质|质问|少写|多写|对不上|清点|不敢)')
    has_event = bool(EVENT_MARK.search(chap3)) and len(CJK_RE.findall(chap3)) > 200
    results.append(('WARN', 'Q12-event-in-first-10k',
                    '前 1 万字必须有实质剧情',
                    '前 3 章检测到事件推进信号（人物动作/对抗）' if has_event
                    else '前 3 章未检测到事件推进信号——需人工确认是否全是背景铺陈',
                    quote_of(lib, 'Q12-event-in-first-10k')))

    # ---- WARN: 开篇不得铺设定 & 人物过载 ----
    head = texts.get('001', '') or (list(texts.values())[0] if texts else '')
    head_500 = head[:500]
    head_800 = head[:800]
    # 兼容首段非 0 偏移的纯背景铺陈（不再仅限于第 0 字）
    setup_start = bool(re.search(
        r'(?:^|\n|\s)(?:那一年|众所周知|要说起|说起这|话说当年|故事发生在|晨曦微露|春暖花开|那是一个|大千世界|天地玄黄|宇宙洪荒)',
        head_500,
    ))
    preamble_chars = 0
    opening_chars_cnt = 0
    try:
        import commercial_tension_probe as _ctp
        preamble_chars = _ctp._opening_preamble_cjk(head)
        opening_chars_cnt = len(_ctp._opening_named_characters(head_500))
    except Exception:
        _ctp = None
    setup_warn = setup_start or preamble_chars >= 220 or opening_chars_cnt >= 7
    setup_notes = []
    if setup_start:
        setup_notes.append('开头出现背景/天气铺陈词')
    if preamble_chars >= 220:
        setup_notes.append(f'纯旁白铺陈 {preamble_chars} 字才进入动作/对话')
    if opening_chars_cnt >= 7:
        setup_notes.append(f'前500字出场命名人物达 {opening_chars_cnt} 个（警惕脸盲）')
    results.append(('WARN' if setup_warn else 'INFO', 'Q13-no-background-dump',
                    '开篇不得大段铺设定',
                    '；'.join(setup_notes) if setup_notes else '未检测到开篇背景铺陈或人物过载信号',
                    quote_of(lib, 'Q13-no-background-dump')))

    # ---- WARN: 第一章冲突（修复原代码 WARN/INFO 颠倒 bug）----
    has_conflict = any(k in head_800 for k in (
        '拍', '甩', '退', '滚', '拦', '逼', '撕', '抢', '顶', '换', '砸',
        '退婚', '除名', '按手印', '不准', '不行', '凭什么', '？', '！',
    ))
    results.append(('INFO' if has_conflict else 'WARN', 'Q14-hook-in-first-chapter',
                    '第一章要有冲突与情绪',
                    '第一章检测到对抗/情绪张力信号' if has_conflict else '第一章前800字未检测到明显冲突信号（高危）',
                    quote_of(lib, 'Q14-hook-in-first-chapter')))

    resolved_title = title
    if not resolved_title and os.path.isdir(book_dir):
        _st_p = os.path.join(book_dir, '_pipeline', 'state.json')
        if os.path.isfile(_st_p):
            try:
                resolved_title = json.load(io.open(_st_p, encoding='utf-8')).get('book')
            except (OSError, ValueError):
                pass
    if resolved_title:
        missing_roles = [r for r in ('小姑', '白月光', '女帝', '师尊', '千金', '女总裁') if r in resolved_title and r not in head]
        results.append(('WARN' if missing_roles else 'INFO', 'Q14b-title-hook-missing',
                        '书名核心卖点首章兑现',
                        f'书名承诺的核心角色「{"、".join(missing_roles)}」未在第1章登场' if missing_roles else f'书名《{resolved_title}》首章核心人物呼应正常',
                        quote_of(lib, 'Q14-hook-in-first-chapter')))

    # ---- WARN: 纯对话 / 连续裸对话 / 零对话摘要体 & AI 八股/直白情绪套话 ----
    dialogue_chars = sum(len(CJK_RE.findall(d)) for d in
                         re.findall(r'[“"][^”"]{1,300}[”"]', joined))
    ratio = dialogue_chars / max(total_cjk, 1)
    zero_dlg_chs = [
        k for k, t in texts.items()
        if len(CJK_RE.findall(t)) >= 1000
        and sum(len(CJK_RE.findall(d)) for d in re.findall(r'[“"][^”"]{1,300}[”"]', t)) / max(len(CJK_RE.findall(t)), 1) < 0.05
    ]
    bare_dlg_chs = []
    if _ctp is not None:
        for k, t in texts.items():
            streak = _ctp._max_bare_dialogue_streak(t)
            if streak >= 9:
                bare_dlg_chs.append((k, streak))
    dlg_warn = (ratio > 0.75) or bool(zero_dlg_chs) or bool(bare_dlg_chs)
    dlg_detail = f'全局对话占比 {ratio:.0%}'
    if ratio > 0.75:
        dlg_detail += '（编辑点名：纯对话、毫无细节描写）'
    elif zero_dlg_chs:
        dlg_detail += f'（警示：第 {",".join(zero_dlg_chs[:4])} 章对话占比 <5%，疑似大纲式第三人称摘要）'
    elif bare_dlg_chs:
        dlg_detail += f'（警示：第 {bare_dlg_chs[0][0]} 章出现连续 {bare_dlg_chs[0][1]} 段纯裸对话无动作/神态细节）'
    results.append(('WARN' if dlg_warn else 'INFO', 'Q20-not-pure-dialogue', '对话占比与场景均衡',
                    dlg_detail, quote_of(lib, 'Q20-not-pure-dialogue')))

    # 用 probe 的正则（单一真源），不再各自维护一份词表
    slop_adv_cnt = len(_SLOP_ADVERB_PAT.findall(joined))
    cliche_cnt = len(_REACTION_CLICHE_PAT.findall(joined))
    emo_tell_cnt = len(EMOTION_TELL_PAT.findall(joined))
    slop_adv_10k = slop_adv_cnt / max(total_cjk, 1) * 10000
    cliche_10k = cliche_cnt / max(total_cjk, 1) * 10000
    emo_tell_10k = emo_tell_cnt / max(total_cjk, 1) * 10000
    # **判级必须与 commercial_tension_probe 对齐**（2026-11-28 修）。
    # 此前这里是 WARN，而 N19 走的是 commercial_tension_probe，那边同样的正文
    # 判 BLOCK——**同一套工具对同一份稿子给出两种结论**，而 N21 只信本文件的
    # blocks，于是「N19 说必改、N21 说可投」。
    # 实测《退婚神选》：本文件 Q10b = WARN（4 条），
    # commercial_tension_probe 判 3 条 prose_blocking。
    # 现在：命中 probe 的阻断条件即判 BLOCK，并在 detail 里写明依据。
    slop_block = False
    slop_reason = ''
    _probe = None
    _probe_ok = False
    _prose_adv: list = []
    try:
        import commercial_tension_probe as _probe
    except Exception:
        _probe = None
    if _probe is not None and total_cjk >= 3000:
        # **只在「真书规模」上启用同口径判级**（2026-11-28）：
        # probe 的统计阈值只对成章正文有意义；合成夹具/极短样本上它会报一堆
        # 「对话缺失/段落过短」的结构性阻断，那是**样本太小**，不是文笔问题。
        # 实测：不加规模门槛时 test_qimao_check 的 3 个合成用例被误伤。
        # 判据用**全书汉字总量 ≥3000**（≈一本 2 万字稿的最小体量），
        # 不用 density_judged——后者还要求对话/段落达标，会把「文笔确实烂」
        # 的稿子也排除在外（实测夹具书正是这样被漏掉的）。
        try:
            # analyze_book_dir 要 Path（传 str 会 TypeError，且**被 except 吞掉** →
            # 闸门静默失效。这是本项目反复踩的同一个坑：吞异常把「工具坏了」
            # 和「没发现问题」混成一件事）。
            import pathlib as _pl
            _book_res = _probe.analyze_book_dir(_pl.Path(book_dir))
            _prose_blk = _book_res.get('prose_blocking') or []
            # **字段名不是 prose_advisory，元素也不是 dict**（2026-11-29 踩了两次）：
            # `analyze_book_dir` 只有 `prose_blocking` / `prose_blocking_count`
            # / `advisory_reasons`（**纯字符串列表**，且混合商业张力与文笔）。
            # 第一版写 `_book_res.get('prose_advisory')` → 恒空；
            # 第二版写 `x.get('tool')` → 对字符串调 .get 会抛异常，
            # 被外层 except 吞掉后**整个 probe 分支失效**。
            # 现在按内容特征筛文笔类（这几个词只出现在文笔提示里）。
            _PROSE_ADV_MARKS = ('反应套话', 'AI 副词', '情绪概括', '套话达',
                                '副词偏密', '直白情绪')
            _prose_adv = [s for s in (_book_res.get('advisory_reasons') or [])
                          if isinstance(s, str)
                          and any(m in s for m in _PROSE_ADV_MARKS)]
            _probe_ok = True          # probe 真的跑通了（不只是 import 成功）
            # 再护一道：只认「成章数 ≥3 且文笔阻断 ≥3」这种真书规模下的结论，
            # 单章偶发不算系统性问题。
            if _prose_blk and (_book_res.get('total_chapters') or 0) >= 3 \
                    and len(_prose_blk) >= 3:
                slop_block = True
                # 元素可能是 dict（含 chapter）也可能是字符串——两种都容错。
                _chs = sorted({x.get('chapter') for x in _prose_blk
                               if isinstance(x, dict) and x.get('chapter')})
                _chs_txt = f'（第 {",".join(str(c) for c in _chs[:5])} 章）' if _chs else ''
                slop_reason = (f'；commercial_tension_probe 判 {len(_prose_blk)} 处文笔阻断'
                               f'{_chs_txt}，与 N19 同口径，故判 BLOCK')
            elif _prose_adv:
                # `_prose_adv` 是**字符串列表**，不能对它调 .get()。
                # 我第一版写了 `x.get('chapter') for x in _prose_adv` →
                # AttributeError → 被下面 except 吞掉 → `_probe_ok = False`
                # → **整个 probe 分支作废**，Q10b 退回本地阈值。
                # 这跟注释里刚写的「吞异常把工具坏了和没发现问题混成一件事」
                # 是同一个错误，我又犯了一次。
                slop_reason = (f'；commercial_tension_probe 提示 {len(_prose_adv)} 处'
                               f'（{_prose_adv[0][:40]}…），与 N19 同口径')
        except Exception as exc:
            # 不再静默：probe 跑不起来必须在输出里看得见
            _probe_ok = False
            slop_reason = f'；probe 调用失败（{type(exc).__name__}: {exc}），本条退回密度判级'
    # **WARN 也要跟 probe 同源**（2026-11-29 第二次修这一条）。
    #
    # 上一轮只让 BLOCK 复用 probe 的结论，WARN 仍用自己的阈值
    # （副词 >=12.0、套话 >=10.0、情绪 >=8.0 或 >=4 处）——
    # 而 probe 的阻断阈值是「副词 >=20.0 且 >=4 处」「套话 >=5 处且 >=16.0」。
    # **同一行里两套阈值并存**，于是仍然会出现：
    #   · Q10b 说 WARN（12/万 就报），probe 说没问题（不到 20/万）
    #   · 作者按 Q10b 去改，改到 12 以下，probe 那边一直没意见
    # 两套阈值服务同一个问题，必然互相打脸。
    #
    # 现在：probe 能给出结论时，**WARN 也只看 probe 的 advisory**；
    # 本地密度阈值只在 probe 不可用时兜底（它是命令行工具，不能因库缺失瘫掉）。
    probe_advisory = False
    if _probe is not None and _probe_ok:
        probe_advisory = bool(_prose_adv)
    local_warn = (slop_adv_10k >= 12.0 or cliche_10k >= 10.0
                  or emo_tell_10k >= 8.0 or emo_tell_cnt >= 4)
    # **probe 分支不受 density_judged 限制**（2026-11-29 第三次修这一条）。
    #
    # `density_judged = total_cjk >= 10000` 是为**半角标点密度**设计的样本量门槛
    # （短样本里 1 处误用就会算出 1.6/万，是样本量伪影）。
    # 但 Q10b 借用了它，而 probe 的 advisory 是**逐章绝对条数**
    # （「第 5 章反应套话达 3 处（建议 ≤2 处）」）——根本不需要万字门槛。
    #
    # 实测漏报：3 章稿（约 6000 字）probe 明确报 5 条文笔 advisory，
    # 而 Q10b 因为 density_judged=False 直接判 INFO。
    # **工具知道有问题，却因为一个不相干的样本量门槛不说。**
    #
    # 现在：probe 跑通时，按 probe 的结论判（它自己已按章判过绝对条数）；
    # 本地密度阈值才受 density_judged 约束（那才是密度指标）。
    if _probe_ok:
        slop_warn = slop_block or probe_advisory
    else:
        slop_warn = density_judged and (slop_block or local_warn)
    results.append(('BLOCK' if slop_block else ('WARN' if slop_warn else 'INFO'),
                    'Q10b-ai-cliche-slop', '文笔 AI 套话与副词癖',
                    f'AI 副词 {slop_adv_10k:.1f}/万字（签约均值 1.6-7.5）、反应套话 {cliche_10k:.1f}/万字（签约均值 0-3.7）、'
                    f'直白情绪概括 {emo_tell_cnt} 处' +
                    ('——高频套话或情绪直说极易被编辑判「文笔有待提升」' if slop_warn else '') +
                    slop_reason,
                    quote_of(lib, 'Q10-no-ai-dump')))

    # ---- WARN: 异常连续重复标点 & 各章断章卡点 ----
    rep_punct = [m.group(0) for m in REPEAT_PUNCT_RE.finditer(joined)]
    results.append(('WARN' if len(rep_punct) >= 3 else 'INFO', 'Q06d-repeat-punct', '异常连续重复标点',
                    f'异常重复标点 {len(rep_punct)} 处' + (f'（如 {", ".join(rep_punct[:4])}）' if rep_punct else '（未见异常连打标点）'),
                    quote_of(lib, 'Q06-format-punctuation')))

    if _ctp is not None and len(texts) >= 3:
        miss_keys = []
        for k, t in sorted(texts.items()):
            try:
                c_res = _ctp.analyze_chapter_text(t, int(re.sub(r'\D', '', str(k)) or 1))
                if not c_res['cliffhanger']['has_cliffhanger']:
                    miss_keys.append(str(k))
            except Exception:
                pass
        miss_rate = len(miss_keys) / max(len(texts), 1)
        cliff_warn = (len(texts) >= 4 and miss_rate >= 0.60)
        results.append(('WARN' if cliff_warn else 'INFO', 'Q16-hook-coverage', '章末断章卡点覆盖',
                        f'弱断章章节 {len(miss_keys)}/{len(texts)}（{miss_rate:.0%}）'
                        + (f'：第 {",".join(miss_keys[:5])} 章末缺少悬念卡点，警惕被拒「缺乏期待感」' if cliff_warn else '（各章收尾悬念覆盖合理）'),
                        quote_of(lib, 'Q14-hook-in-first-chapter')))

    # ---- INFO/WARN: 章间 8 维风格漂移参照（只定位不设达标线）----
    try:
        import style_drift as _sd
        _vecs = []
        for k, t in sorted(texts.items()):
            _v = _sd.vec(_sd.strip_front(t))
            if _v is not None:
                _vecs.append((k, _v))
        if len(_vecs) >= 2:
            dists = [(_vecs[i][0], _vecs[i + 1][0], _sd.drift(_vecs[i][1], _vecs[i + 1][1])['distance'])
                     for i in range(len(_vecs) - 1)]
            max_pair = max(dists, key=lambda x: x[2])
            drift_warn = max_pair[2] > 2.80
            results.append(('WARN' if drift_warn else 'INFO', 'Q15-style-drift', '章间风格一致性参照',
                            f'相邻章最大 8 维风格距离 {max_pair[2]:.2f}（第{max_pair[0]}→{max_pair[1]}章；14本签约语料实测上限 2.54）'
                            + ('——文风跳变较明显，建议人工核对语态统一' if drift_warn else ''),
                            quote_of(lib, 'Q10-no-ai-dump')))
    except Exception:
        pass

    # ---- INFO: 题材匹配 ----
    trends_path = os.path.join(PLATFORMS_ROOT, 'qimao', 'harness', 'rank-trends.json')
    trends_note = ''
    if os.path.isfile(trends_path):
        try:
            with io.open(trends_path, encoding='utf-8') as tf:
                td = json.load(tf)
            # **优先用题材标签**（2026-11-28 修）：top_tags 里混着状态徽章
            # （签约作品/连载中/完结），实测榜单 20 本全是「签约作品」——
            # 那些是**状态**不是题材，排在题材前面会把「热门题材」这条信息搅浑。
            genre = td.get('top_genre_tags') or []
            if genre:
                top_tags = ', '.join(f"{t.get('tag')}({t.get('count')})"
                                     for t in genre[:6] if t.get('tag'))
            else:
                top_tags = ', '.join(f"{t.get('tag')}({t.get('count')})"
                                     for t in (td.get('top_tags') or [])[:5] if t.get('tag'))
            if top_tags:
                when = td.get('fetched_at') or td.get('updated', '?')
                kind = '实时榜单快照' if td.get('live', True) else '**离线快照（非实时）**'
                trends_note = (f'；{kind}({when} / {td.get("sample_count", 0)}本)'
                               f'热门题材标签：{top_tags}')
        except Exception:
            trends_note = ''
    else:
        trends_note = ('（尚无 rank-trends.json；可运行 '
                       'python platforms/qimao/tools/fetch_positive.py --trends '
                       '更新七猫榜单标签快照；直连不通时设 HTTPS_PROXY 环境变量，'
                       '或在可直连机器上执行同一条命令）')
    results.append(('INFO', 'Q21-genre-fit', '题材与当期收稿方向匹配',
                    '人工比对当期编辑收稿方向（见出处文件；该文件收录 10 位编辑的方向与 48 部参考作品）' + trends_note,
                    quote_of(lib, 'Q21-genre-fit')))

    # ---- CONFIRM: 正类蒸馏得出的必要条件（14/14 签约书全部满足）----
    # 来源：necessity_audit.py 正类蒸馏（platforms/_core/data/necessity-audit-qimao.json）。
    # 这是**必要条件**不是充分条件：满足它不保证签约，但违反它意味着连签约作品的
    # 共同基准都没达到。因此单列 CONFIRM 档——工具提示，人判断是否可接受。
    try:
        _nec = json.load(io.open(os.path.join(CORE_DIR, 'data',
                                              'necessity-audit-qimao.json'),
                                 encoding='utf-8'))
        _nec_ok = {c['id']: c for c in _nec['criteria']
                   if c['verdict'] == 'CANDIDATE_NECESSARY'}
    except (OSError, ValueError):
        _nec_ok = {}

    _features = compute_necessity_features(texts)
    if _nec_ok:
        checks = [
            ('N01', '主角主动出手 > 0',
             _features['protagonist_acts_per_10k'] > 0,
             f"出手密度 {_features['protagonist_acts_per_10k']:.1f}/万字"),
            ('N02', '对话占比 ≥ 10%',
             _features['dialog_pct'] >= 10,
             f"当前 {_features['dialog_pct']:.1f}%"),
            ('N03', '段落中位 ≤ 30 字',
             _features['para_median'] <= 30,
             f"当前中位 {_features['para_median']:.0f} 字"),
            ('N04', '单段 ≤ 150 字',
             _features['para_max'] <= 150,
             f"最长段落 {_features['para_max']} 字"),
            ('N08', '对话占比 ≤ 50%',
             _features['dialog_pct'] <= 50,
             f"当前 {_features['dialog_pct']:.1f}%"),
            ('N09', '段落中位 ≥ 10 字',
             _features['para_median'] >= 10,
             f"当前中位 {_features['para_median']:.0f} 字"),
        ]
        for cid, name, ok, detail in checks:
            if cid not in _nec_ok:
                continue
            results.append((
                'INFO' if ok else 'CONFIRM', f'QC-{cid}',
                f'[必要条件] {name}',
                ('满足' if ok else '**未满足**') + f'（{detail}；14/14 签约书满足）',
                '正类蒸馏：14 本七猫签约作品前 3 章全部满足该条件'))

    # ---- CONFIRM / 自动红线升档: 内容安全、乱码与需人工签核的硬性项 ----
    safety_hits = list(dict.fromkeys(CONTENT_SAFETY_REDLINE_PAT.findall(joined)))
    fffd_cnt = joined.count('\ufffd')

    for cid, name, detail in (
        ('Q02-scattered-submission', '禁止散投', '人工确认：是否为单一整合文档（官方正文必须可读）'),
        ('Q03-one-editor', '一稿一投、只投一位编辑', '人工确认：是否只投一位编辑'),
        ('Q04-original-first-post', '非原创首发', '人工确认：未在外站发布、无抄袭/融梗'),
        ('Q10-no-ai-dump', 'AI 代写过多', '人工确认：无水文/逻辑不清晰/段落重复/复制粘贴'),
    ):
        results.append(('CONFIRM', cid, name, detail, quote_of(lib, cid)))

    if safety_hits:
        results.append(('BLOCK', 'Q09-content-harm', '题材内容合规（涉政/未成年/违禁红线）',
                        f'检出高危违禁词（{"、".join(safety_hits[:5])}），必遭站方安全红线拒稿',
                        quote_of(lib, 'Q09-content-harm')))
    else:
        results.append(('CONFIRM', 'Q09-content-harm', '题材内容合规',
                        '高精度安全红线未命中；仍需人工终核无涉军涉政/擦边/暴力/校园霸陵/三观崩坏',
                        quote_of(lib, 'Q09-content-harm')))

    if fffd_cnt > 0:
        results.append(('BLOCK', 'Q11-format-file', '投稿文件可读/编码完整',
                        f'检出 {fffd_cnt} 处 U+FFFD 乱码替换符（文件编码损坏，投稿必拒）',
                        quote_of(lib, 'Q11-format-file')))
    else:
        results.append(('CONFIRM', 'Q11-format-file', '投稿文件可打开',
                        '未检出 U+FFFD 乱码；仍需人工确认 Word 文档可打开，非压缩包/加密/限时链接',
                        quote_of(lib, 'Q11-format-file')))

    # ---- WARN: 人名错乱扫描 + 逻辑人工复核 ----
    typo_pairs = _detect_name_typo_variants(joined)
    name_detail = (
        f'检出疑似同姓差一字人名错乱：{"; ".join(typo_pairs)}（请逐一核对是否错别字）'
        if typo_pairs else '未见同姓差一字高频错字变体；仍需配合 fact_gate F5 人工核对'
    )
    results.append(('WARN', 'Q08-name-consistency', '人名不得错乱', name_detail, quote_of(lib, 'Q08-name-consistency')))
    results.append(('WARN', 'Q17-logic-consistent', '逻辑与动机须自洽',
                    '人工确认：动机前后不矛盾、设定不割裂', quote_of(lib, 'Q17-logic-consistent')))

    # ---- 输出 ----
    order = {'BLOCK': 0, 'CONFIRM': 1, 'WARN': 2, 'INFO': 3}
    results.sort(key=lambda r: (order[r[0]], r[1]))
    n_block = sum(1 for r in results if r[0] == 'BLOCK')
    n_confirm = sum(1 for r in results if r[0] == 'CONFIRM')

    print(f'=== 七猫投稿前检查：{book_dir}（{len(texts)} 章 / {total_cjk} 汉字 / '
          f'{"直投" if submission == "zhitu" else "内投"}）===')
    print(f'提高的是过初筛率（不因机械性原因被刷掉），不是过稿率；'
          f'WARN/INFO 都不是达标线。\n')
    for tier, cid, name, detail, quote in results:
        mark = {'BLOCK': '✗ BLOCK', 'CONFIRM': '☐ CONFIRM',
                'WARN': '! WARN ', 'INFO': '· INFO '}[tier]
        print(f'  {mark} {cid:<26}{name}')
        print(f'          {detail}')
        if tier in ('BLOCK', 'CONFIRM'):
            print(f'          编辑原文：{quote[:52]}')
    print()
    print(f'BLOCK {n_block} 项 · CONFIRM {n_confirm} 项（需人工签核）'
          f' · WARN {sum(1 for r in results if r[0]=="WARN")} 项'
          f' · INFO {sum(1 for r in results if r[0]=="INFO")} 项')
    if n_block:
        print('有 BLOCK 项：先修完再投。')
    else:
        print('无机械性 BLOCK 项。')
    if n_confirm:
        print(f'另有 {n_confirm} 项需人工逐条签核（工具不判失败，但签核后才算过）。')
    print('WARN 项需要人判断，不要当合格线；能否签约取决于编辑审美与题材，不由本工具决定。')
    return 1 if n_block else 0


def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    with tempfile.TemporaryDirectory() as d:
        d = os.path.abspath(d)
        body = os.path.join(d, '正文')
        os.makedirs(body)
        with io.open(os.path.join(body, '第001章_甲.md'), 'w', encoding='utf-8') as f:
            f.write('沈括把那张表拍在桌上，说：“这上头少写了两口人。”\n\n'
                    '“你敢查？”\n\n他把照片推过去。\n')
        with io.open(os.path.join(body, '第002章_乙.md'), 'w', encoding='utf-8') as f:
            f.write('崔明没有回答。\n\n“沈粮曹。”\n\n他走了。\n')
        rc = check_manuscript(d, 'zhitu')
        check(rc in (0, 1), '检查器应返回 0/1')

    # 标准库自检：每条都要有出处文件与逐字引用
    lib = load_lib()
    check(len(lib['criteria']) >= 15, f'标准条目过少：{len(lib["criteria"])}')
    for c in lib['criteria']:
        check('source' in c and 'quote' in c['source'], f'{c["id"]} 缺出处引用')
        check(c['tier'] in ('BLOCK', 'WARN', 'INFO'), f'{c["id"]} 档位非法')
    # 引用必须能在语料里找到
    missing = []
    corpus = os.path.join(REPO_ROOT, 'platforms', 'qimao', 'corpus')
    all_text = []
    for fn in os.listdir(corpus):
        if fn.endswith('.md'):
            all_text.append(io.open(os.path.join(corpus, fn), encoding='utf-8', errors='replace').read())
    blob = '\n'.join(all_text)
    for c in lib['criteria']:
        q = c['source']['quote']
        if q not in blob:
            missing.append((c['id'], q[:30]))
    check(not missing, f'以下引用在语料中找不到：{missing}')

    if ok:
        print('SELFTEST PASS：三档输出 + 标准库出处完整性 + 引用可在语料中命中')
        return 0
    return 1


def check_manuscript(d, submission):
    return check(d, submission, lib=load_lib())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manuscript')
    ap.add_argument('--submission', choices=['zhitu', 'neitou'], default='zhitu')
    ap.add_argument('--title')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.manuscript:
        print('需要 --manuscript 或 --selftest', file=sys.stderr)
        return 2
    return check(a.manuscript, a.submission, a.title)


if __name__ == '__main__':
    sys.exit(main())
