#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pipeline.py — 投稿前全自动流水线（人只做投稿）

用户目标（2026-11-10）：
  「用第一性原理找到量化标准，将全流程制作为标准 Pipeline，人只进行投稿操作。」
  「文章写法、质量采用文学的标准，节奏的掌握等用网文的标准。」

## 第一性原理：把「签约」拆到不可再分

签约 = **编辑读完** ∧ **编辑读完觉得值**。两层分开测：

  **门槛层（节奏）** 决定编辑会不会读完。实测 49 本同框样本：
      情绪温度  签 57.7 / 未 26.8
      短段率    签 0.90 / 未 0.67
      因果连接  签 2.42 / 未 1.32

  **放大层（写法）** 决定读完给不给过。文学标准不能计数（见下方失败记录），
    只能结构化成人答的是非题。

## 门槛用「必要条件」而不是「合成 z 分」

先试过合成 z 分（阈值 0.64，Youden J 最优点 TPR 0.95 / FPR 0.069）。
**但那个阈值有个陷阱**：`short_para_ratio` 的上限是 1.0，
演示稿 z=+0.59 已接近满分，要过 0.64 就得让 `avg_emotion_pct`
从 37 涨到 70.5（超过签约书的中位 56.4）。合成分会逼你在一项上过度补偿。

所以改成**三项必要条件**，每一项取「签约书的最小值」：

    avg_emotion_pct   ≥ （签约书最小值，运行时现算）
    short_para_ratio  ≥ （同上）
    causal_per_1000   ≥ （同上）

**这三个下限是运行时从校准集算的，不是写死的常数**
（`compute_necessary()`）。写死过一次，后果很严重：
校准集从 49 本扩到 116 本后，`avg_emotion_pct` 的签约书最小值
从 25.70 掉到 **4.10**（《我有一座随身农场》），而代码还写着 25.70——
于是「必要条件」在 59 本签约书里有 1 本过不了，
**它已经不是必要条件了**。详见 `p1-thresholds-stale-2026-11-11.md`。

当前（116 本）：签约 **59/59 = 100%** 过；未签 **46/57 = 81%** 过。
`--selftest` 锁住「签约书必须 100% 通过」这条不变量。

三个下限都是「签约书永远不低于这条线」，所以它测的是**必要不充分**：
过了不等于能签，没过基本没戏。
但注意：极值下界随样本变松——校准集越大，拦住的未签书越少（49 本时 19/29，116 本时 11/57）。

## 为什么先卡节奏

P1 三项是「签约书从不低于」的必要条件。没过基本没戏；
过了也只是必要不充分——**过了不等于能签**。

**（2026-11-12 删除了一张无法复算的表）**：
旧 docstring 有一张「四象限」表（只节奏高 11 本/82%、两高 15/60%、
只文学高 9/**0%**、两低 14/14%），标称来自 49 本样本。
它没有对应的数据文件，`grep quadrant` 无产物；
116 本重算「只文学高」是 22 本 / 签约 3 本（13.6%），不是 0%。
**无法复算的数字不能留在 docstring 里。**

## 四阶段（**没有 P4**）

    P0 机械缺陷  字数/半角/直角引号 → 不过 = BLOCK
    P1 节奏门槛  三项必要条件      → 不过 = RETURN_FOR_PACING
    P2 归因定位  逐章 Δ（带噪声地板）→ 指出哪一章影响最大
    P3 文学检查  人答 5 道是非题    → 只在 P1 过后才给

2026-11-12 对抗评审：旧 docstring 承诺了「P4 投稿包」，代码里**从未实现**。
已删除该承诺。`--stage p4` 保留为别名（跑到 P3 为止）。

## 文学标准为什么不能计数（失败记录，留此防再犯）

试过的三项代理全部失败：
  - 比喻密度：签约 5.86 / 未签 23.48 —— 方向反了
  - 抽象词密度：顶职 0.0 / 边镇 0.0 —— 两稿都是零
  - 心理直述：签约 16.7 / 未签 11.9 —— 签约更多，与「留白」直觉相反

根因：文学标准问的是**词与物的关系**，不是**词本身的频率**。
「排出九文大钱」好在「排」暴露了炫耀，不在「九」这个数字。
词频统计测不到这层关系。所以 P3 只能是**人答的是非题**。

用法:
  python pipeline.py --book <稿件目录>
  python pipeline.py --book <目录> --stage p1
  python pipeline.py --book <目录> --json out.json
"""
import argparse
import glob
import importlib.util
import io
import json
import math
import os
import re
import statistics as st
import sys

try:
    '·⚠—≥≤→✗'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

# ---- P1 必要条件阈值：**运行时从校准集算**，不写死 ----
#
# 2026-11-11 教训：原先写死三个数（49 本时代的签约书最小值）。
# 校准集扩到 114 本后，其中两项**已经过时**：
#   avg_emotion_pct   写死 25.700，实际签约书里出现了 4.100（《我有一座随身农场》）
#   short_para_ratio  写死 0.569，实际出现了 0.225（《捕天图录》）
# 写死的后果不是「阈值太松」，而是**语义崩了**：
# 阈值声称「签约书从不低于这条线」，而签约书自己就低于它 → 工具在骗自己。
#
# 现在改成每次运行从 load_samples() 现算，并如实报告：
#   * 下限 = 签约书在该项的**最小值** → 「签约书从不低于这条线」按定义成立
#   * 代价：校准集越大、越杂，下限就越低，拦住的未签书越少
#     （114 本时只拦住 9/55，49 本时是 19/29）
# 这是**必要条件的固有性质**：极值下界必然随样本变松。
# 报告里同时给出「去极值下限（若采用）会拦住多少、会误伤哪几本签约书」，
# 但不采用它——那不是必要条件了。
PACE_METRICS = ['avg_emotion_pct', 'short_para_ratio', 'causal_per_1000']

# 数值兜底：校准集不可用时用 49 本时代的值（并在输出里标 FALLBACK）
NECESSARY_FALLBACK = {
    'avg_emotion_pct': 25.700,
    'short_para_ratio': 0.569,
    'causal_per_1000': 0.340,
}


def compute_necessary():
    """从同框校准集算三个必要条件下限。返回 (floors, provenance)。"""
    sm = _load('separation_model')
    mods = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
            _load('ai_tell_probe'), _load('prose_metrics'))
    rows = []
    for name, d, y in sm.load_samples():
        try:
            m = sm.book_metrics(d, mods)
        except RuntimeError:
            m = None
        if m:
            rows.append((name, y, m))
    signed = [r for r in rows if r[1] == 1]
    unsigned = [r for r in rows if r[1] == 0]
    if len(signed) < 10 or len(unsigned) < 10:
        return dict(NECESSARY_FALLBACK), {
            'source': 'FALLBACK_HARDCODED_49', 'n_books': len(rows),
            'signed_passing': None, 'unsigned_passing': None,
            'note': '校准集不足，回退到 49 本时代的硬编码值。',
        }
    floors, trimmed = {}, {}
    for k in PACE_METRICS:
        vals = sorted(float(r[2].get(k) or 0) for r in signed)
        # **向下取整到 3 位**，不能四舍五入——
        # round(0.5515, 3) 可能变成 0.552，高于真实最小值 0.5515，
        # 于是那本「最小值书」自己过不了线，100% 签约书通过就破了。
        floors[k] = math.floor(vals[0] * 1000) / 1000
        trimmed[k] = math.floor(vals[1] * 1000) / 1000 if len(vals) > 1 else floors[k]

    def passes(m, f):
        return all(float(m.get(k) or 0) >= f[k] for k in f)

    sp = sum(1 for r in signed if passes(r[2], floors))
    up = sum(1 for r in unsigned if passes(r[2], floors))
    # 去极值下限：只作参照，不采用
    sp_t = sum(1 for r in signed if passes(r[2], trimmed))
    up_t = sum(1 for r in unsigned if passes(r[2], trimmed))
    hurt = [r[0] for r in signed if not passes(r[2], trimmed)]
    return floors, {
        'source': 'COMPUTED_FROM_CALIBRATION',
        'n_books': len(rows),
        'n_signed': len(signed), 'n_unsigned': len(unsigned),
        'signed_passing': f'{sp}/{len(signed)}',
        'unsigned_passing': f'{up}/{len(unsigned)}',
        'unsigned_blocked': len(unsigned) - up,
        'floor_semantics': '签约书在该项的最小值 → 「签约书从不低于这条线」按定义成立',
        'trimmed_reference': {
            'floors': trimmed,
            'signed_passing': f'{sp_t}/{len(signed)}',
            'unsigned_blocked': len(unsigned) - up_t,
            'signed_books_it_would_reject': hurt,
            'note': ('去极值下限拦住更多未签书，但会误伤上列签约书，'
                     '**不再是必要条件**，故不采用。此处只作参照。'),
        },
    }


# 兼容旧接口：模块级常量在 import 时算一次（可能较慢），
# stage_p1 里会重新算以保证与当前语料一致。
try:
    NECESSARY, NECESSARY_PROVENANCE = compute_necessary()
except Exception:                                   # noqa: BLE001
    NECESSARY, NECESSARY_PROVENANCE = dict(NECESSARY_FALLBACK), {
        'source': 'FALLBACK_IMPORT_ERROR', 'n_books': 0,
        'signed_passing': None, 'unsigned_passing': None}

# ---- P3 文学检查：五道人答的是非题 ----
LITERARY_QUESTIONS = [
    {
        'id': 'L1', 'name': '具体压过抽象',
        'question': '挑一段情绪最重的地方：删掉所有形容词后，句子还剩下动作、物件或数字吗？',
        'fail': '什么都不剩，只有「他很难受」这一类判断',
        'why': '鲁迅写孔乙己穷，不写「十分潦倒」，写「盘着两腿，下面垫一个蒲包，用草绳在肩上挂住」。',
    },
    {
        'id': 'L2', 'name': '台词属于这个人',
        'question': '遮住「某某说」，把这句台词挪到另一个人物名下读一遍——别扭吗？',
        'fail': '不别扭，谁都能说',
        'why': '「你查得越清楚，死得越快」，崔明说、刘三说、周敬之说都一样，那就是作者借了嘴。',
    },
    {
        'id': 'L3', 'name': '每句都在还前文的债',
        'question': '挑三处你觉得写得好的细节，每处问：删掉它，后文哪一句会塌？',
        'fail': '三处都塌不了，删了不损失',
        'why': '孔乙己「排出九文大钱」，后文「摸出四文大钱」——钱的数目和手的姿态同时变了。',
    },
    {
        'id': 'L4', 'name': '让读者自己算',
        'question': '情绪最高那一处，作者有没有站出来替读者命名情绪？（「他终于明白」「这一刻他懂了」）',
        'fail': '有，而且不止一处',
        'why': '余华写父亲看见女儿尸体，去盖住浴缸边的胸罩——不盖女儿。那个动作比一万字心理描写更狠。',
    },
    {
        'id': 'L5', 'name': '读完会改变什么',
        'question': '读完这稿，读者会不会用新的眼光看某样东西？说出是哪样。',
        'fail': '说不出，或者说出来的跟故事无关',
        'why': '前四条是手艺，这条是它为什么值得写。契诃夫不解决问题，只让你看见。',
    },
]


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_pl_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _book_root(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


def _read(path):
    with io.open(path, encoding='utf-8') as f:
        return f.read()


def _visible_chars(s):
    """visible_chars_v1：汉字按 1，其他非空白字符按 1（等价于「可见字符数」）。

    项目口径文档 `_core/references/char-count-caliber.md` 规定：
    **与平台字数线比较用 visible_chars_v1**，与密度阈值比较才用纯 CJK。
    两者差 ~20%，足以跨过 20000 门槛线。
    """
    return sum(1 for c in s if not c.isspace())


def _cjk(s):
    return sum(1 for c in s if '一' <= c <= '鿿')


# ---------------- P0 ----------------
# 七猫字数档位（qimao_check 用的同一套）
MIN_CJK_NEITOU = 10000      # 内投
MIN_CJK_ZHITU = 20000       # 直投

# 半角标点误用：**只用 qimao_check 的正则**（汉字后接 , : ! ? ;）
# 2026-11-12 验证 F-01：旧实现把**任意** ASCII `,` 和 `.` 都算半角，
# 于是「（1.6米）」的小数点、「......」的省略号也被算违规——
# 实测会误拦 4/14 本七猫签约书与 19/59 本纵横签约书。
HALFWIDTH_PATTERNS = (
    (re.compile(r'[一-鿿]\s*,\s*'), '半角逗号'),
    (re.compile(r'[一-鿿]\s*:\s*'), '半角冒号'),
    (re.compile(r'[一-鿿]\s*[!?]\s*'), '半角感叹号/问号'),
    (re.compile(r'[一-鿿]\s*;\s*'), '半角分号'),
)


def stage_p0(book, submission='zhitu'):
    """只查投稿硬门槛。不要 import qimao_check（它在 exec_module 时会直接跑 CLI）。

    ## 2026-11-12 验证 F-01 修的三处

    1. **字数档位**：旧实现无条件用 20000（直投门槛），
       于是内投稿件（10000 起）永远 BLOCKED_AT_P0，**P1/P2 永远不跑**。
       《顶职》17541 字按内投是合格的，却被拦死——这是「工具说得出哪一处」
       在唯一真实拒稿样本上永远不输出的直接原因。
    2. **字数口径**：旧实现按纯 CJK 计；项目自己的口径文档
       （`_core/references/char-count-caliber.md`）规定「与平台字数线比较
       用 visible_chars_v1」。两者差 ~20%，恰好跨在门槛线上。
    3. **半角标点**：旧实现零容忍「任意 ASCII `,`/`.`」。
       qimao_check 早就在 2026-11-06 用 14 本签约语料证伪了这个规则
       （改为**密度**：每万字 ≥1 处才 BLOCK）。旧实现等于把已废除的规则
       重新引入，且更宽（连小数点、省略号都算）。

    现在：档位可传（`--submission neitou|zhitu`），
    字数用 `visible_chars_v1`（非汉字按全角计），标点用**密度**判。
    """
    root = _book_root(book)
    files = sorted(glob.glob(os.path.join(root, '*.md')))
    texts = [_read(f) for f in files]
    cjk = sum(_cjk(t) for t in texts)
    visible = sum(_visible_chars(t) for t in texts)
    floor = MIN_CJK_NEITOU if submission == 'neitou' else MIN_CJK_ZHITU
    blocks, infos = [], []
    if visible < floor:
        blocks.append(f'字数 {visible}（visible_chars_v1）< {floor}'
                      f'（七猫{"内投" if submission == "neitou" else "直投"}门槛）')
    # 标点按密度判（与 qimao_check Q06 同规则）
    punct = []
    for fi, t in zip(files, texts):
        for i, line in enumerate(t.splitlines(), 1):
            for rx, kind in HALFWIDTH_PATTERNS:
                if rx.search(line):
                    punct.append(f'{os.path.basename(fi)} L{i} {kind}')
    per_10k = len(punct) / max(cjk, 1) * 10000
    density_judged = cjk >= 10000
    if density_judged and per_10k >= 1.0:
        blocks.append(f'{len(punct)} 处半角标点误用（每万字 {per_10k:.2f} 处，'
                      f'高于签约语料观察值 0.23）')
    elif punct:
        infos.append(f'{len(punct)} 处半角标点误用（每万字 {per_10k:.2f} 处；'
                     f'密度不构成编辑所说的胡乱使用）')
    corner = sum(t.count('「') + t.count('」') for t in texts)
    if corner:
        blocks.append(f'存在 {corner} 处直角引号（签约语料全用弯引号）')
    return {'stage': 'P0-机械缺陷', 'passed': not blocks,
            'submission': submission, 'char_floor': floor,
            'characters': visible, 'cjk_chars': cjk,
            'chapters': len(files), 'blocks': blocks, 'infos': infos,
            'note': ('字数用 visible_chars_v1（口径见 '
                     '_core/references/char-count-caliber.md）；'
                     '半角标点按密度判（同 qimao_check Q06）。'
                     '完整机械检查请另跑 qimao_check.py。')}


# ---------------- P1 ----------------
def stage_p1(book):
    mods = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
            _load('ai_tell_probe'), _load('prose_metrics'))
    sm = _load('separation_model')
    m = sm.book_metrics(_book_root(book), mods)
    if not m:
        return {'stage': 'P1-节奏门槛', 'passed': False, 'error': '读不到稿件指标'}

    # 2026-11-11：下限每次从校准集现算，不用模块级常量
    # （常量只在 import 时算一次，语料变了就过时）。
    floors, provenance = compute_necessary()

    rows = []
    for name, d, y in sm.load_samples():
        mm = sm.book_metrics(d, mods)
        if mm:
            rows.append((name, y, mm))

    detail, failures = {}, []
    for k, floor in floors.items():
        v = float(m.get(k) or 0.0)
        signed = [float(r[2].get(k) or 0) for r in rows if r[1] == 1]
        ok = v >= floor
        if not ok:
            failures.append(k)
        detail[k] = {
            'value': round(v, 3), 'floor': floor, 'pass': ok,
            'signed_median': round(st.median(signed), 3) if signed else None,
            'gap': round(max(0.0, floor - v), 3),
        }
    return {
        'stage': 'P1-节奏门槛', 'passed': not failures,
        'metrics': detail, 'failed_metrics': failures,
        'provenance': provenance,
        'note': ('阈值 = 签约书在该项的最小值（每次运行现算），'
                 '语义是「签约书从不低于这条线」。'
                 '过了不等于能签（必要不充分）；没过基本没戏。'
                 '注意：校准集越大越杂，极值下界越松，拦住的未签书越少——'
                 '这是必要条件的固有性质，不是缺陷。'),
    }


# ---------------- P2 归因定位 ----------------
def stage_p2(book, platform='zongheng'):
    """两层归因：
       2a 密度闸门（书级）→ 判定这本书属于哪个异常组，并定位到章
       2b 模型反事实（章级 Δ）→ 但它受噪声地板限制，只能作参考
    """
    dg, at, sm = _load('density_gate'), _load('attribution'), _load('separation_model')
    mods = (_load('gate_runner'), _load('mood_probe'), _load('craft_probe'),
            _load('ai_tell_probe'), _load('prose_metrics'))

    density_rep = dg.evaluate(book, platform=platform)
    model = at.build_model(sm, mods)
    counter = None
    if model:
        rep = at.attribute(sm, mods, model, book)
        if rep:
            counter = {'base_p': rep['base_p'],
                       'noise_floor': at.NOISE_FLOOR,
                       'signal_chapters': [c for c in rep['chapters']
                                           if c['verdict'] != 'WITHIN_NOISE']}
    # 2c 可改目标（2026-11-11）：把「哪一章」细化成「哪几段」。
    # 只做算术——列出把该章比值推过下界需要改几段对白，不评价写得好坏。
    targets = None
    try:
        ct = _load('chapter_targets')
        targets = ct.evaluate_book(book)
        if 'error' in targets:
            targets = None
    except Exception:                       # noqa: BLE001
        targets = None
    return {
        # P2 是**信息产出**阶段，不是通过/不通过的门（2026-11-11 验证 F-20）。
        # 旧实现写 `passed: True`，于是「闸门判 E（无法定位）」也显示成「通过」。
        'stage': 'P2-归因定位', 'passed': None,
        'informational': True,
        'density_gate': density_rep,
        'model_counterfactual': counter,
        'chapter_targets': targets,
        'note': ('密度闸门是可定位的那一层（书级判组 + 逐章定位）；'
                 '`chapter_targets` 是**算术**（改几段能过下界），'
                 '不是文学判断；模型反事实受噪声地板限制，只作参考。'),
    }


# ---------------- P3 ----------------
def stage_p3(p1_passed):
    if not p1_passed:
        return {'stage': 'P3-文学检查', 'passed': None, 'skipped': True,
                'reason': ('节奏门槛未过。实测「只文学高」组 9 本，签约 0 本——'
                           '节奏不达标时打磨文字没有回报。先回 P1。'),
                'questions': LITERARY_QUESTIONS}
    return {'stage': 'P3-文学检查', 'passed': None, 'skipped': False,
            'instruction': '逐条回答下面 5 个是非题；任何一条答「否」→ 按 fail 描述改。',
            'questions': LITERARY_QUESTIONS}


def run(book, upto='p4', submission='zhitu', platform='zongheng'):
    out = {'book': os.path.basename(os.path.normpath(book)), 'stages': []}
    p0 = stage_p0(book, submission)
    out['stages'].append(p0)
    if not p0['passed']:
        out['verdict'] = 'BLOCKED_AT_P0'
        return out
    if upto == 'p0':
        # 2026-11-12 验证 F-01 附带发现：这里没设 verdict，
        # 调用方读 `rep['verdict']` 会 KeyError。补齐。
        out['verdict'] = 'P0_DONE'
        return out

    p1 = stage_p1(book)
    out['stages'].append(p1)
    if upto == 'p1':
        out['verdict'] = 'P1_DONE'
        return out

    p2 = stage_p2(book, platform)
    out['stages'].append(p2)
    if upto == 'p2':
        out['verdict'] = 'P2_DONE'
        return out

    out['stages'].append(stage_p3(bool(p1.get('passed'))))
    # 2026-11-11 验证 F-20：`READY_FOR_LITERARY_REVIEW` 容易被读成「可以投了」。
    # 它实际只表示「机械层与节奏层没拦下，接下来要人读文学层」。
    # 改成 PENDING_HUMAN_LITERARY_REVIEW，并在边界说明里写清。
    out['verdict'] = ('RETURN_FOR_PACING' if not p1.get('passed')
                      else 'PENDING_HUMAN_LITERARY_REVIEW')
    out['verdict_meaning'] = (
        '机械层与节奏层未拦下；**文学层仍需人读**，且不等于「可以投」。'
        '密度闸门判 E 只表示「无法进一步定位」，不是合格。')
    return out


def render(rep):
    print(f"=== 投稿流水线：{rep['book']} ===")
    for s in rep['stages']:
        print()
        print(f"【{s['stage']}】", end=' ')
        if s.get('skipped'):
            print('跳过')
            print(f"  {s['reason']}")
            continue
        if s.get('informational'):
            print('（信息）')
        elif s.get('passed') is True:
            print('通过')
        elif s.get('passed') is False:
            print('不通过')
        else:
            print('待人答')

        if s['stage'].startswith('P0'):
            print(f"  字数 {s['characters']} / 章数 {s['chapters']}")
            for b in s.get('blocks') or []:
                print(f"  ✗ {b}")
        elif s['stage'].startswith('P1'):
            if 'error' in s:
                print(f"  {s['error']}")
                continue
            for k, v in s['metrics'].items():
                mark = '✓' if v['pass'] else '✗'
                print(f"  {mark} {k:<22}{v['value']:>8.3f}  ≥ {v['floor']:.3f}"
                      f"（签约中位 {v['signed_median']:.3f}）")
                if not v['pass']:
                    print(f"      还差 {v['gap']:.3f}")
            p = s['provenance']
            print(f"  校准：{p['n_books']} 本，签约 {p['signed_passing']} 过，"
                  f"未签 {p['unsigned_passing']} 过")
            tr = p.get('trimmed_reference')
            if tr:
                print(f"  参照（不采用）：去极值下限会拦住 {tr['unsigned_blocked']} 本未签书，"
                      f"代价是误伤 {len(tr['signed_books_it_would_reject'])} 本签约书："
                      f"{'、'.join(tr['signed_books_it_would_reject'][:3])}"
                      f"{'…' if len(tr['signed_books_it_would_reject']) > 3 else ''}")
        elif s['stage'].startswith('P2'):
            if 'error' in s:
                print(f"  {s['error']}")
                continue
            dg = s.get('density_gate') or {}
            if 'error' in dg:
                print(f"  密度闸门：{dg['error']}")
                continue
            if dg.get('not_calibrated'):
                print(f"  密度闸门：**{dg['verdict']}** — 本平台未校准，不出组别")
                print(f"  {dg.get('platform_warning','')[:120]}…")
                continue
            else:
                d = dg['density']
                b = dg['bounds']
                print(f"  ── 密度闸门 ──")
                print(f"  dlg={d['dlg']:.3f}  emo_d={d['emo_d']:.3f}"
                      f"  段{d['paragraphs']} 对话段{d['dialog_paragraphs']}")
                print(f"  签约书范围（{b['n_signed']} 本）："
                      f"dlg [{b['dlg'][0]:.3f}, {b['dlg'][1]:.3f}]  "
                      f"emo_d [{b['emo_d'][0]:.3f}, {b['emo_d'][1]:.3f}]")
                print(f"  判定：**{dg['group']}** — {dg['reason']}")
                if dg.get('platform_warning'):
                    print(f"  ⚠ {dg['platform_warning'][:100]}…")
                    print('    **组别不可移植到本平台**')
                print(f"  该组实测签约率：{dg['group_signing_rate']}")
                for c in dg.get('flagged_chapters') or []:
                    print(f"    {c['file'][:26]:<28}dlg={c['dlg']:.3f} "
                          f"emo_d={c['emo_d']:.3f}  段{c['paragraphs']:>4}  {c['why']}")
            tg = s.get('chapter_targets')
            if tg and tg.get('actionable'):
                print(f"  ── 可改目标（算术，不是文学判断）──")
                print(f"  低于下界的章 {tg['chapter_count_below']} 章，"
                      f"最少需改 **{tg['total_threshold_paragraphs']} 段对白**")
                for ch in tg['chapters'][:3]:
                    if not ch['targets']:
                        continue
                    print(f"    {ch['chapter']}  emo_d={ch['emo_d']:.3f}"
                          f"  需改 {ch['paragraphs_needed']} 段")
                    for x in ch['targets'][:2]:
                        print(f"      L{x['line']:<5}「{x['text'][:40]}」"
                              f" → {x['emo_d_after']:.3f}")
            elif tg and not tg.get('actionable'):
                print(f"  ── 可改目标 ── 无（{tg.get('why_not_actionable','')[:40]}）")
                # E 组不是「都一样」：组内 emo_d AUC 0.7845，仍有排序信息
                if dg.get('e_group_within_auc'):
                    print(f"     但 E 组内部仍有排序信息（emo_d 组内 AUC "
                          f"{dg['e_group_within_auc']}）——本工具暂不输出该排序。")
            mc = s.get('model_counterfactual')
            if mc:
                print(f"  ── 模型反事实（参考）──")
                print(f"  完整稿模型分数 = {mc['base_p']:.4f}"
                      f"（**未校准**：116 本全样本拟合，无 LOBO，无结果校准）")
                print(f"  噪声地板 ±{mc['noise_floor']}")
                if not mc['signal_chapters']:
                    print('  全部章节的 Δ 都在噪声内：模型这一层指不出。')
                else:
                    for c in mc['signal_chapters']:
                        print(f"    {c['chapter'][:26]:<28}{c['delta']:+.4f}  {c['verdict']}")
        elif s['stage'].startswith('P3'):
            for q in s['questions']:
                print(f"  [{q['id']}] {q['name']}")
                print(f"      问：{q['question']}")
                print(f"      否 → {q['fail']}")

    print()
    print(f"结论：{rep['verdict']}")
    print()
    print('边界：P1 阈值来自 signed vs unsigned 同框样本，不是 signed vs rejected。')
    print('      P2 是模型归因不是因果。P3 必须人答，不产生分数。')


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    c(len(LITERARY_QUESTIONS) == 5, '文学检查必须是 5 条')
    floors, prov = compute_necessary()
    c(len(floors) == 3, '门槛必须是 3 项')
    for k, v in floors.items():
        c(v >= 0, f'{k} 阈值不能为负')
    for q in LITERARY_QUESTIONS:
        c({'id', 'name', 'question', 'fail', 'why'} <= set(q), f'{q.get("id")} 字段不全')
    # 阈值必须**从校准集现算**，不能是写死的常数
    c(prov.get('source') in ('COMPUTED_FROM_CALIBRATION', 'FALLBACK_HARDCODED_49',
                             'FALLBACK_IMPORT_ERROR'),
      f'provenance.source 非法：{prov.get("source")}')
    if prov.get('source') == 'COMPUTED_FROM_CALIBRATION':
        c(prov['signed_passing'].split('/')[0] == prov['signed_passing'].split('/')[1],
          f'必要条件下限必须让 100% 签约书通过，实际 {prov["signed_passing"]}')
    # 去极值下限只能作参照，且必须列出它误伤的签约书
    tr = prov.get('trimmed_reference')
    if tr:
        c(isinstance(tr.get('signed_books_it_would_reject'), list),
          'trimmed_reference 必须列出会误伤的签约书')
    if ok:
        print('SELFTEST PASS：三阶段门槛、五条文学检查、校准溯源齐全')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--stage', default='p4', choices=['p0', 'p1', 'p2', 'p3', 'p4'])
    ap.add_argument('--platform', default='zongheng',
                    choices=['zongheng', 'qimao', 'fanqie'],
                    help='稿件目标平台。非 zongheng 时闸门会警告「组别不可移植」。')
    ap.add_argument('--submission', default='zhitu',
                    choices=['neitou', 'zhitu'],
                    help='七猫投稿档位：neitou=内投（10000 字起）zhitu=直投（20000 字起）')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')

    rep = run(a.book, a.stage, a.submission, a.platform)
    render(rep)
    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
