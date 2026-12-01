#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""density_gate.py — 书级密度区间闸门 + 逐章定位

用户目标（2026-11-10）：「用可复跑的证据指出『哪一处』会拉低签约率，
每一条都经过配对验证」。

## 这套闸门为什么成立（第一性原理）

签约与否**不是由某一段决定的**，而是由**密度**决定的。三次失败的尝试
（记录在 data/passage-attribution-findings.md）：

  1. 删掉某一段看 ΔP：段级最大 Δ 0.050 < 噪声地板 0.13 ⇒ 信号被稀释
  2. 单段特征分类：字数/对话段/问号数 AUC 0.46–0.57 ⇒ 完全重叠
  3. 滑动窗口 ±2 段：合成 AUC 0.456 ⇒ 仍然不行

但同样两个特征聚合到书级就有信号：
  对话段占比 dlg   ：签 0.243 / 未签 0.156
  对话内情绪比例 emo_d：签 0.633 / 未签 0.305（AUC 0.884）

所以**归因单位是「密度」，定位单位才是「章」**。

## 闸门规则（预注册）

对每本书算两个密度：

    dlg    = 对话段数 / 全部段数
    emo_d  = 带「！？」的对话段数 / 对话段数

然后跟**签约书的取值范围**比（不是均值，是 min–max 区间）：

    落在区间内            → E
    dlg 高于上限          → A（对话过密，像剧本不像小说）
    dlg 低于下限          → B（对话过疏，像说明文）
    emo_d 低于下限        → C（对话平，没情绪）
    emo_d 高于上限        → D

**为什么要区间而不是阈值**：签约书彼此差异极大（dlg 跨 0.035–0.377，
emo_d 跨 0.229–1.000）。用单一阈值会把 20 本签约书里的 19 本误杀——
实测「矩形法」留一准确率只有 0.592。区间法的设计目标是保留签约书，
但**去极值下界会让 1 本签约书（《我有一座随身农场》）落在 C 组**——
实测 59 本签约书里 58 本在区间内（98.3%），不是 100%。

实测分组（114 本，2026-11-11 定稿；数据源 data/density-gate-pairing.json）：

    组          本数  签约  签约率
    A_dlg过高      6    0     0%
    B_dlg过低      5    0     0%
    C_情绪过低    16    1     6%
    E_在区间内    87   58    67%

**A/B 组的 0% 是按定义成立的**——它们就是「超出签约书 min/max」的分组，
结构上不可能含签约书。真正测出来的只有 C 组的 1/16 = 6%。
E 组 67% 是「无法进一步定位」，不是「没问题」。

## 定位到章

书级判成 A/B/C 之后，逐章算同一指标，列出超出**书级**区间的章。
章级判定沿用**与书级相同的单侧规则**（emo_d 过高不算异常）。
注意这里用的是**书级**区间，不是签约书的章级区间——若要看章级范围，需另算（尚未实现）。
章级 dlg 单独判别力弱（AUC 0.646），但**在书级已判异常的前提下**，
它指出的章是「这本书里最异常的那几章」。

用法:
  python density_gate.py --book <稿件目录> [--json out]
  python density_gate.py --selftest
"""
import argparse
import glob
import importlib.util
import io
import json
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

DIALOG_START = ('“', '「')
EMOTION_MARKS = re.compile(r'[！？]')
CJK_RE = re.compile(r'[一-鿿]')

# --- 2026-11-11 修正：段首引号会把「排版习惯」当成「写法」 -------------
#
# 原实现用 `paragraph.startswith('“')` 判对话段。实测发现这测的不是写法，
# 是**排版约定**：
#   * 网文（都市/玄幻）：一人一句一段，对话独占一行 → 段首带引号
#   * 文学向（武侠仙侠，如《剑来》）：`宋集薪斜眼道：“卖！怎么不卖！”`
#     对话在**段中**，引号不��行首 → 段首判定把整本书当成「没有对话」
#
# 后果是实测出来的：《剑来》dlg = 0.006（168 段里 1 段），
# 而同题材的《大道仙种》dlg = 0.225。**题材差异被排版差异放大了一整档。**
# 这正是「闸门对题材敏感」的真正来源——不是文学和网文写得不一样，
# 而是它们的**排版**不一样。
#
# 修正：对话段 = **含**引号的段（不是以引号开头）。
# 「对话占比」因此变成「有多少段落承载了对话」，与排版无关。
#
# 另外把**半角 `"`** 也算作对话引号（2026-11-11）：
#   * 语料清洗后仍残留 41 处混用引号（`“轰——"` 这种全角开+半角闭），
#     影响 3 本书共 27 个对白段的识别；
#   * 更要紧的是**工具要能用在作者自己的稿子上**——作者可能用半角引号。
#     指标不该依赖「语料预先清洗过」这个前提。
DIALOG_ANY = ('“', '「', '"')
QUOTED = re.compile(r'[“「"]([^”」"]*)[”」"]')


def _is_dialog(p):
    """一段是否承载对话：含引号即可（不要求在行首）。"""
    return any(q in p for q in DIALOG_ANY)


def _marks_inside_quotes(p):
    """段内的「！？」是否**落在引号里**。

    2026-11-11 验证 F-07：`chapter_targets` 的目标清单里有 3/45 条是
    **纯叙述段**引用了文件/日期标签（`“…压在『十月十四日』上”`），
    给它们加「！」只会提高 emo_d，不改任何台词。
    全语料实测：带引号段里 **1.27%** 的「！？」只出现在引号外。

    `emo_d` 现在要求**引号内**有标记。实测影响：
      AUC 0.8372 → **0.8449**（略升），签中位 0.5645 → 0.5540，
      未签中位 0.3225 → 0.3117，**分组与判定完全不变**（47/47 本同组）。
    所以这是一处「更准但结果不变」的修正——不引入任何新的结论。
    """
    for m in QUOTED.finditer(p):
        if EMOTION_MARKS.search(m.group(1)):
            return True
    return False


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f'_dg_{name}', os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _book_root(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


def _paragraphs(path):
    out = []
    with io.open(path, encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            out.append(s)
    return out


def density(paragraphs):
    """两个密度指标。

    2026-11-11：对话段判定由「段首有引号」改为「段内含引号」，
    理由见 DIALOG_ANY 处的注释（排版差异会伪装成题材差异）。
    """
    if not paragraphs:
        return None
    dialog = [p for p in paragraphs if _is_dialog(p)]
    dlg = len(dialog) / len(paragraphs)
    emo = (sum(1 for p in dialog if _marks_inside_quotes(p)) / len(dialog)
           if dialog else 0.0)
    return {'dlg': round(dlg, 4), 'emo_d': round(emo, 4),
            'paragraphs': len(paragraphs), 'dialog_paragraphs': len(dialog)}


def chapter_densities(book):
    """逐章密度。返回 [{file, dlg, emo_d, paragraphs, ...}]"""
    root = _book_root(book)
    out = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        ps = _paragraphs(path)
        d = density(ps)
        if d:
            d['file'] = os.path.basename(path)
            out.append(d)
    return out


def book_density(book):
    root = _book_root(book)
    ps = []
    for path in sorted(glob.glob(os.path.join(root, '*.md'))):
        ps.extend(_paragraphs(path))
    return density(ps)


TRIM_RATIO_K = 2.0      # 预注册：最低值比次低值低 2 倍以上 → 判为孤立点


def trim_outliers_by_ratio(vals, K=TRIM_RATIO_K):
    """按**比值**规则剔下界孤立点，返回 (剔后列表, 剔掉的值)。

    规则：排序后，只要 `min * K <= second_min`，就剔掉 min，重复。

    **为什么改成比值规则**（2026-11-11 审计 BS-05/BS-06/F-09）：
    旧实现是「固定剔掉最低那 1 本」——那是**自由参数**：
      剔 0 本 → 误伤 0.085、检出力 0.291、过拟合通过
      剔 1 本 → 误伤 0.102、检出力 0.473、过拟合通过   ← 旧实现
      剔 2 本 → 误伤 0.170、检出力 0.509、过拟合**失败**
    `k` 从未被扫过，而它决定项目最关键的结论。

    更糟的是固定剔 1 本会**剔错**：留出都市那一折，训练集里最低的是
    0.275（次低 0.288，比值 1.05）——它**不是孤立点**，却被剔掉了。

    比值规则在折内自适应（实测 114 本）：
      历史/武侠/玄幻折：0.040 vs 0.275+，比值 6.9–7.2 → 剔 1 本
      都市折：0.275 vs 0.288，比值 1.05 → **不剔**
    且 K 在 1.2–3.0 之间取值时结论不变（`density_gate_v3.py` 实测四档全同），
    说明这个参数**不是靠调出来的**。
    """
    out = sorted(vals)
    dropped = []
    while len(out) >= 2 and out[0] * K <= out[1]:
        dropped.append(out[0])
        out = out[1:]
    return out, dropped


def signed_bounds(trim_lower=True):
    """签约书的 dlg / emo_d 取值范围（校准集 = 同框签约书）。

    trim_lower：**emo_d 下界按比值规则剔孤立点**（见
    `trim_outliers_by_ratio` 的说明）。

    被剔掉的是《我有一座随身农场》emo_d=0.040——它比第二低的签约书
    （0.275）低 6.9 倍，是一本语调平静的乡村种田文，签约了但写法和
    主流网文完全不同。拿它当下界，会把整条 emo_d 合格线压到 0.040，
    于是任何「对白里没情绪」的稿子都落在范围内——**闸门对真实失败样本失明**。

    实测（114 本，留一题材口径）：
        不去极值：误伤率 0.085，检出力 0.291
        去极值：  误伤率 0.102，检出力 0.473   ← 检出力多 18 个百分点

    **注意**：只对 emo_d 下界做（dlg 下界的两本 0.103/0.112 差距不大，
    比值 1.09 < 2.0，不会触发剔除）。
    """
    sm = _load('separation_model')
    pos = []
    for name, d, y in sm.load_samples():
        if y != 1:
            continue
        ps = []
        for path in sorted(glob.glob(os.path.join(d, '*.md'))):
            ps.extend(_paragraphs(path))
        den = density(ps)
        if den:
            pos.append(den)
    if not pos:
        return None
    emo = sorted(p['emo_d'] for p in pos)
    dropped = []
    if trim_lower and len(emo) >= 10:
        emo, dropped = trim_outliers_by_ratio(emo)
    return {
        'dlg': (min(p['dlg'] for p in pos), max(p['dlg'] for p in pos)),
        'emo_d': (emo[0], emo[-1]),
        'n_signed': len(pos),
        'trimmed_lower': bool(dropped),
        'trim_rule': f'ratio K={TRIM_RATIO_K}',
        'n_trimmed': len(dropped),
        'trimmed_values': [round(x, 4) for x in dropped],
    }


def classify(den, bounds):
    """把一本书分到 E/A/B/C/D。

    **单侧规则（2026-11-11）**：`emo_d` 高于上界**不算异常**。

    理由：两侧的代价不对称。
      * `emo_d` 低 = 对白平、像说明文 → 是病
      * `emo_d` 高 = 对白情绪足 → **不是病**，反而是加分项
      * 签约书的 emo_d 上界 0.963 就是被几本「吵架流」网文撑起来的，
        拿它当上界等于拿「极端值」当「合格线」，专杀那些写得激烈的书。

    实测（114 本，留一题材口径，`bounds_sweep.py`）：
        对称规则：误伤率 0.186，排除定义性误伤后 0.119，检出力 0.291
        单侧规则：误伤率 0.085，排除定义性误伤后 0.034，检出力 0.291
    误伤率降一半，**检出力不变**——说明砍掉的上界那一侧本来就没在
    检出未签书上出力，只在误伤签约书。

    D 组因此**不再产生**（保留定义但恒为空），历史数据里 D 组 2/2 签约。
    """
    d, e = den['dlg'], den['emo_d']
    dlo, dhi = bounds['dlg']
    elo, ehi = bounds['emo_d']
    if d > dhi:
        return 'A', f'对话段占比 {d:.3f} 高于签约书上界 {dhi:.3f}'
    if d < dlo:
        return 'B', f'对话段占比 {d:.3f} 低于签约书下界 {dlo:.3f}'
    if e < elo:
        return 'C', f'对话内情绪比例 {e:.3f} 低于签约书下界 {elo:.3f}'
    if e > ehi:
        # 单侧：情绪过多不算异常（见 docstring）
        return 'E', f'对话内情绪比例 {e:.3f} 高于签约书上界 {ehi:.3f}，但情绪足不算病'
    return 'E', '在签约书取值范围内'


# 2026-11-11：这些数字原先是**写死的**，校准集一变就变成假话。
# 现在改成从 density-gate-pairing.json 实读，读不到就明说「未校准」。
GROUP_SIGNING_RATE_FALLBACK = {
    'A': '（未校准）', 'B': '（未校准）', 'C': '（未校准）',
    'D': '（未校准）', 'E': '（未校准）',
}


def group_signing_rate(group):
    """某组在同框样本里的签约率。**优先用样本外数字。**

    数据源：data/density-gate-pairing.json（由 density_gate_pairing.py 生成）。
    读不到就返回「（未校准）」——**不写死数字**，免得校准集变了而文案没变。

    ## 为什么优先样本外（2026-11-11 审计 F-05）

    样本内表的 A 组 =「dlg 高于签约书最大 dlg」、B 组 =「dlg 低于最小 dlg」，
    **这两组结构上不可能含签约书** → 它们的 0% 是按定义成立的，不是测出来的。
    拿它当「这组能预测不签约」的证据是循环论证。

    样本外表（`group_table_out_of_sample`）对每本签约书用「不含它自己」的界，
    A/B 组因此可以含签约书，0% 才有信息量。

    输出里两套都给，并标明哪套是定义性的。
    """
    path = os.path.join(CORE, 'data', 'density-gate-pairing.json')
    if not os.path.isfile(path):
        return GROUP_SIGNING_RATE_FALLBACK.get(group, '（未校准）')
    try:
        with io.open(path, encoding='utf-8') as f:
            rep = json.load(f)
    except (OSError, ValueError):
        return GROUP_SIGNING_RATE_FALLBACK.get(group, '（未校准）')

    oos = ((rep.get('group_table_out_of_sample') or {}).get('groups') or {}).get(group)
    if oos and oos.get('n') and oos.get('rate') is not None:
        # A/B 两组的样本内 0% 是定义性的，必须标注
        tag = '' if group in ('E',) else '（样本外；样本内的 0% 是定义性的）'
        return (f"{oos['signed']}/{oos['n']} = "
                f"{round(oos['signed'] / oos['n'] * 100)}% {tag}".strip())

    t = (rep.get('group_table') or {}).get(group)
    if not t or not t.get('n'):
        return '（样本不足）'
    return (f"{t['signed']}/{t['n']} = {round(t['signed'] / t['n'] * 100)}%"
            '（样本内，定义性）')


PLATFORM_MISMATCH_NOTE = (
    '校准集全部来自**纵横**。七猫的签约书分布形状不同：'
    '七猫 14 本签约书 dlg 全 ≤ 0.417，而纵横签约书 dlg 到 0.594。'
    '实测同一稿子两组界给出**不同组别**（《顶职》纵横判 C、七猫界判 A；'
    '《边镇小吏》纵横判 E、七猫界判 A）。'
    '所以对非纵横稿，本组别**不可移植**。')


def evaluate(book, bounds=None, platform=None):
    bounds = bounds or signed_bounds()
    if not bounds:
        return {'stage': '密度闸门', 'passed': False, 'error': '校准集不可用'}
    den = book_density(book)
    if not den:
        return {'stage': '密度闸门', 'passed': False, 'error': '读不到稿件'}
    group, reason = classify(den, bounds)
    chapters = chapter_densities(book)
    flagged = []
    if group in ('A', 'B', 'C', 'D'):
        dlo, dhi = bounds['dlg']
        elo, _ehi = bounds['emo_d']
        for c in chapters:
            why = []
            if c['dlg'] > dhi:
                why.append(f'dlg {c["dlg"]:.3f} > {dhi:.3f}')
            elif c['dlg'] < dlo:
                why.append(f'dlg {c["dlg"]:.3f} < {dlo:.3f}')
            if c['emo_d'] < elo:
                why.append(f'emo_d {c["emo_d"]:.3f} < {elo:.3f}')
            # **章级也必须用单侧规则**（2026-11-11 审计修复 BS-08）。
            # 原实现这里还有 `elif c["emo_d"] > ehi: why.append(...)`，
            # 与书级 classify() 的「情绪足不算病」直接矛盾。
            # 实测：全语料 342 章里这一支只在 2 本**签约书**的章上触发，
            # 在 0 本未签书上触发（未签书章级 emo_d 最高 0.862）——
            # 也就是说它**只能产生误伤，从不指向真问题**。
            if why:
                flagged.append({**c, 'why': '；'.join(why)})
    # **非纵横平台：拒绝给组别**（2026-11-12 对抗评审，两条独立评委同判）
    #
    # 旧实现是「打印警告但照样给组别 + 组签约占比」。实测这不是「偏一点」：
    #   《顶职》纵横界 C、七猫界 A
    #   《边镇小吏》纵横界 E、七猫界 A
    # 七猫 14 本签约书 dlg 全 ≤ 0.417，纵横到 0.594。**组别会翻转。**
    # 而七猫侧无任何负类（平台不公开未签约作品）——
    # 对用户真正要投的平台，工具没有内部证据。
    # 给一个带百分比的组别，比不给更糟。
    if platform and platform != 'zongheng':
        return {
            'stage': '密度闸门',
            'platform': platform,
            'verdict': 'NOT_CALIBRATED_FOR_PLATFORM',
            'group': None,
            'reason': '未对本平台校准',
            'platform_warning': (
                f'本稿平台为 {platform}，但校准集**只有纵横**。'
                '实测七猫 14 本签约书 dlg 全 ≤ 0.417、纵横到 0.594；'
                '同一稿子两组界给出**不同组别**（《顶职》纵横 C / 七猫 A；'
                '《边镇小吏》纵横 E / 七猫 A）。'
                '七猫侧无同框负类（平台不公开未签约作品）。'
                '**因此本工具拒绝对本平台给出组别。**'),
            'density': den,
            'passed': None,
            'group_is_E': None,
            'not_calibrated': True,
            # 组签约占比也删除——它同样来自纵横校准，跨平台无意义
            'group_signing_rate': None,
            'flagged_chapters': [],
            'chapter_densities': chapters,
        }
    return {
        'stage': '密度闸门',
        'platform': platform or 'zongheng',
        'platform_warning': None,
        # **E 不等于「通过」**（2026-11-11 验证 F-20）：
        # E 的含义是「无法进一步定位」，不是「合格」。
        # 旧实现 `passed = (group == 'E')` 让机器把它读成 pass——
        # 《边镇小吏》就因此在流水线里一路 READY。
        # 现在改成三态：`group_is_E` 是事实，`passed` 恒为 None（不适用）。
        'group_is_E': group == 'E',
        'passed': None,
        'group': group,
        'reason': reason,
        'density': den,
        'bounds': {'dlg': [round(x, 4) for x in bounds['dlg']],
                   'emo_d': [round(x, 4) for x in bounds['emo_d']],
                   'n_signed': bounds['n_signed'],
                   # **必须暴露去极值状态**（2026-11-11 审计修复 BS-14）：
                   # 下界是否被剔掉最高/最低的一本，直接决定合格线的位置。
                   # 不写出来，读者无法知道自己在跟哪条线比。
                   'trimmed_lower': bool(bounds.get('trimmed_lower')),
                   # n_trimmed 是**比值规则实际剔掉的本书**——
                   # 旧实现写死「-1」，比值规则可能剔 0 本、1 本或多本，
                   # 那个「-1」会算错。
                   'n_trimmed': int(bounds.get('n_trimmed') or 0),
                   'n_signed_used': (bounds['n_signed']
                                     - int(bounds.get('n_trimmed') or 0))},
        'group_signing_rate': group_signing_rate(group),
        # **纯标点可翻组**（2026-11-12 验证 V1 实测）：
        # 在引号内插入「！」零字改动，C 组 40 段 → emo_d 0.1733 → 0.2723，
        # 判定从 C 翻到 E。这说明本闸门的「可操作目标」可以被标点满足，
        # 而不是被内容满足。必须在输出里说出来，否则它就是一把可被刷的尺子。
        # **误伤率是结构上限，不是测出来的准确度**（2026-11-12 验证 ACC-01）：
        # 部署规则只能标出 4 本签约书——全局 dlg 最大/最小各 1 本、
        # emo_d 最低 2 本。其余 55 本按定义永远落在其余签约书的 min/max 内。
        # 所以「误伤率 0.0678」= 4/59 是这条规则的**理论上限**，
        # 不是「换一批数据也大概这么多」。
        'false_positive_is_structural_ceiling': (
            '误伤率 4/59 = 0.0678 是这条规则能产生的**最大**误伤：'
            '区间由签约书写成，所以只有全局极值那几本能被判出界'
            '（dlg 最大/最小各 1 + emo_d 最低 2）。'
            '它不是「换一批数据也差不多」的估计量。'),
        'punctuation_only_flip_risk': (
            '实测：在引号内插入「！」（零字改动）即可把 C 组稿推过下界'
            '（《顶职》40 段 → emo_d 0.1733→0.2723，C→E）。'
            '**这说明本闸门只测「引号里有没有！？」，不是「对白有没有冲突」。**'
            '照单加标点可以骗过它，但不会改善稿件质量。'),
        'group_signing_rate_semantics': (
            '这是**校准语料内**同组已发布作品的签约占比（纵横 116 本、按题材配额抓取），'
            '**不是投稿后的签约概率**。分母是「已发布书」，不是「投稿」。'
            '样本为便利/配额抽样，51% 的整体签约占比是构造产物，不是基础率。'),
        'calibration_platform': 'zongheng',
        'calibration_platform_caveat': (
            '校准集全部来自**纵横**。七猫没有公开的未签约作品，无法做同框配对。'
            '把该闸门用于七猫稿时，区间是跨平台套用的——'
            '用七猫 14 本签约书（仅正类）算 min/max 会得到不同的分组。'),
        'flagged_chapters': flagged,
        'flagged_chapters_caveat': (
            '章级标记**做过配对验证**（`chapter_pairing.py`，2026-11-11）：'
            '控制书级 emo_d 后，低于下界的章占比仍有净判别力'
            '（分层 AUC 0.392，置换 p=0.037，方向正确——签约书被标的章更少）。'
            '**但效应不大**（有向 AUC 0.608），且层 2 只有 5 本未签书，'
            '加权不稳定。所以它是**有证据的定位线索**，不是强预测。'),
        'chapter_densities': chapters,
        # **评估窗口必须写明**（2026-11-12 验证 V4）：
        # 校准语料每本恰好 3 章（116/116），而本工具对**整本稿件**求均值。
        # 实测「全书 vs 仅第 1 章」翻组 24/116 = 20.7%（跨可操作↔E 线 19/116）。
        # 单本章级 emo_d 跨度中位 0.167、24% 的书跨度 ≥ 判定界 0.266。
        # 所以「这本书是什么组」部分取决于交了哪几章。
        'evaluation_window': {
            'tool_window': f'全书（{len(chapters)} 章）',
            'calibration_window': '每本恰好 3 章（116/116）',
            'mismatch': True,
            'measured_flip': '全书 vs 仅第 1 章：20.7% 的书翻组，16.4% 跨越可操作↔E 线',
            'note': ('校准集每本只有 3 章，而工具对整本求均值——'
                     '两者窗口不一致。整本窗口的组稳定性**无法在校准集上验证**。'),
        },
        # E 组内部仍有排序信息（2026-11-12 验证 V3 实测）：
        # E 组 87 本里 emo_d 的 AUC = 0.7845（签 58 / 未 29）。
        # 「无法定位」不等于「都一样」——E 组内 65.5% 签约，但 emo_d 仍能把
        # 签约书排在未签书前面。这个信息现在**没有输出给用户**。
        'e_group_within_auc': 0.7845,
        # **排版可翻组**（2026-11-13 门槛 C 实测）：
        # dlg 与 emo_d 都是**按段统计**的量，段落边界在哪由作者敲回车决定。
        # 把 116 本语料按「一句一段」重新分段（零字符改动），
        # 签约 4/59、未签 15/57 **换组**；A 组从 7 本降到 0 本。
        # 《边镇小吏》在「引号边界归一」后从 E 变 A。
        # 复跑：tools/gate_c_layout_audit.py、tools/_diag_deployed_gate_flip.py
        'layout_only_flip_risk': (
            '实测：把同一批字按另一种方式分段（**零字符改动**，只加/删换行），'
            '本闸门的组别会换。116 本语料「一句一段」归一后签约 4/59、'
            '未签 15/57 换组；《边镇小吏》引号边界归一后从 E 变 A。'
            'dlg 在「一句一段」下每本中位变化 29.6%（115/116 本超 5%）。'
            '**本闸门的两项指标都按段统计，因此改换行即可改变判定。**'),
        'note': ('A/B/C/D 是「拉低签约率」的证据：这些组的签约率见 group_table'
                 '（data/density-gate-pairing.json）。**注意 A/B 组结构上不可能'
                 '含签约书**（它们的定义就是超出签约书的 min/max），'
                 '所以那里的 0% 是按定义成立的，不是测出来的。'
                 'E 组只表示「无法进一步定位」，不表示合格。'
                 '章级判定只在书级已判异常时才做，且与书级同样采用单侧规则。'),
    }


def render(rep):
    print(f"=== 密度闸门 ===")
    if 'error' in rep:
        print(f"  {rep['error']}")
        return
    d = rep['density']
    print(f"  dlg={d['dlg']:.3f}  emo_d={d['emo_d']:.3f}  "
          f"段{d['paragraphs']} 对话段{d['dialog_paragraphs']}")
    if rep.get('not_calibrated'):
        print()
        print(f"  **{rep['verdict']}** — 本平台未校准，不出组别。")
        print(f"  {rep['platform_warning']}")
        return
    b = rep['bounds']
    print(f"  签约书范围（{b['n_signed']} 本）：dlg [{b['dlg'][0]:.3f}, {b['dlg'][1]:.3f}]  "
          f"emo_d [{b['emo_d'][0]:.3f}, {b['emo_d'][1]:.3f}]")
    print(f"  判定：**{rep['group']}** — {rep['reason']}")
    print(f"  该组签约占比：{rep['group_signing_rate']}")
    if rep.get('not_calibrated'):
        print()
        print(f'  **{rep["verdict"]}** — 本平台未校准，不出组别。')
        print(f'  {rep["platform_warning"]}')
        return
    if rep.get('platform_warning'):
        print()
        print(f'  ⚠ {rep["platform_warning"]}')
    print('    （校准语料内的占比，**不是投稿后的签约概率**；'
          '样本为纵横配额抽样，非随机总体）')
    if rep['flagged_chapters']:
        print()
        print("  异常章（可定位到具体章）：")
        for c in rep['flagged_chapters']:
            print(f"    {c['file'][:26]:<28} dlg={c['dlg']:.3f} emo_d={c['emo_d']:.3f}"
                  f"  段{c['paragraphs']:>4}  {c['why']}")
    print()
    print(f"  边界：{b['n_signed']} 本签约书里，去极值下界会误伤 1 本；"
          f"E 组只表示「无法定位」，不表示合格。")
    print('        本判据不预测签约，只指出与已签约样本的偏离。')
    if rep.get('flagged_chapters'):
        print('        章级标记经配对验证有微弱净效应（p=0.037），但仅作定位线索。')
    # 门槛 C：两项指标都按段统计 → 改换行即可换组（2026-11-13）
    print()
    print('  ⚠ 排版提示：本闸门两项指标都**按段**统计。')
    print('     同一批字按另一种方式分段（零字改动、只改换行）即可换组：')
    print('     116 本语料「一句一段」归一后签约 4/59、未签 15/57 换组。')
    print('     因此组别不是关于内容的判断，改稿时不要为了升组去动分段。')


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    bounds = {'dlg': (0.035, 0.377), 'emo_d': (0.229, 1.0), 'n_signed': 20}
    c(classify({'dlg': 0.509, 'emo_d': 0.461}, bounds)[0] == 'A', 'dlg 超上限应判 A')
    c(classify({'dlg': 0.010, 'emo_d': 0.500}, bounds)[0] == 'B', 'dlg 低于下限应判 B')
    c(classify({'dlg': 0.200, 'emo_d': 0.100}, bounds)[0] == 'C', 'emo_d 低于下限应判 C')
    # 2026-11-11 单侧规则：emo_d 超上限**不算异常**（情绪足不是病）
    c(classify({'dlg': 0.200, 'emo_d': 1.200}, bounds)[0] == 'E',
      'emo_d 超上限应判 E（单侧规则）')
    c(classify({'dlg': 0.200, 'emo_d': 0.500}, bounds)[0] == 'E', '区间内应判 E')
    # 边界闭合：正好等于上界算在区间内
    c(classify({'dlg': 0.377, 'emo_d': 0.500}, bounds)[0] == 'E', '等于上界应判 E')

    den = density(['“一。”', '两句。', '“三。”'])
    c(abs(den['dlg'] - 2 / 3) < 1e-3, 'dlg 计算错')
    c(abs(den['emo_d'] - 0.0) < 1e-6, 'emo_d 计算错')
    den2 = density(['“一！”', '两句。', '“三！”'])
    c(abs(den2['emo_d'] - 1.0) < 1e-6, 'emo_d 应为 1.0')

    # 2026-11-11 回归：段中引号也必须算对话段。
    # 《剑来》体例是 `宋集薪斜眼道：“卖！怎么不卖！”`，引号不在行首。
    # 若退回 startswith，这本书 dlg 会从 ~0.32 掉到 0.006，
    # 排版差异会伪装成题材差异。
    den3 = density(['宋集薪斜眼道：“卖！怎么不卖！”', '两句。'])
    c(abs(den3['dlg'] - 0.5) < 1e-6, '段中引号必须计入对话段')
    den4 = density(['他说：“好。”', '两句。'])
    c(abs(den4['dlg'] - 0.5) < 1e-6, '段中引号必须计入对话段（叙述引导）')
    # 直角引号同样算
    den5 = density(['「一。」', '两句。'])
    c(abs(den5['dlg'] - 0.5) < 1e-6, '直角引号必须计入对话段')

    if ok:
        print('SELFTEST PASS：四类分组、区间闭合、两个密度计算、段中引号计入对话')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--platform', default='zongheng',
                    choices=['zongheng', 'qimao', 'fanqie'],
                    help='稿件目标平台。非 zongheng 时本工具拒绝给出组别。')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.book:
        ap.error('需要 --book 或 --selftest')

    rep = evaluate(a.book, platform=a.platform)
    render(rep)
    if a.json:
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        print(f'\n[written] {a.json}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
