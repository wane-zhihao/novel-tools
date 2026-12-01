#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mood_probe.py — 对话情绪与章尾文本形态观察（描述性探针）

背景：2026-10-28《顶职》被七猫以「叙述较为平淡」驳回，促成本探针建立。
指标只作描述性观察；基线覆盖有限、尚未校准，不能据此下质量结论。
历史对照数字以 `works/顶职/投稿包/退稿复盘_2026-10-28.md` 的更正记录为准。

本探针输出四项描述性观察，供投稿复核时按需参考；不接入 gate_runner，也不要求据此改稿。**不是闸门**——只报告事实，不判定通过/拒绝。
与 gate_runner 同契约：exit 0；--json 时带 undetermined 标记短稿不可靠。

用法:
  python mood_probe.py --genre shuangwen <正文目录> [更多目录]
  python mood_probe.py --selftest

契约字段（路径按 --json 实际负载；results[] 是「目录」层，章节条目在 results[].results[]）:
  results[].results[].emotion_intensity_percent: 单章对话内带！/？的比例
  results[].results[].tail_burst: 单章尾窗段落行中，≤12 个汉字且以句末标点结尾的行数
  results[].results[].rhetorical_questions: 单章质问/反问句计数
  results[].results[].short_ratio_at_chapter_end: 单章尾窗所有非空行的汉字均值（仅描述性，未校准）
  results[].totals: 每目录聚合（avg_* 系列；avg_emotion_pct 按对话数加权）
  totals.*: 跨目录聚合；totals.avg_emotion_pct 为全体对话加权占比，
  totals.dialog_count / totals.dialog_punct_count 为该加权值的分母 / 分子

参考语料观察值见 JSON target_baselines.observed_corpus；数据只覆盖七猫榜单作品开篇，定义仍有启发性限制，不是质量阈值。
对话情绪标点和质问句指标同样没有校准阈值。
"""
import argparse
import glob
import io
import json
import os
import re
import subprocess
import sys

try:
    '·⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

SENT_SPLIT = re.compile(r'[。！？…]+|(?<=[”"])\s*$')
DIALOG_PAT = re.compile(r'[“"「][^”"」]{1,200}[”"」]')
# 2026-11-09 测量缺陷修正：中文小说常把一句话拆成
#   “A，”他说，“B”
# DIALOG_PAT 会把这种写法数成 2 条对话，而它其实是 **1 个说话轮**。
# 后果：`emotion_intensity_percent` 的分母随「你爱不爱用分割式写法」变动，
# 与「对话热不热」无关——演示稿碎片率 51.7%、签约书均值 28.1%，
# 同一批文字仅因写法不同就会被低估约 4 个百分点（实测 27.1 → 31.2）。
# SPLIT_JOIN 把被短标签切开的同一轮重新拼回，得到轮次级口径。
# 分割点可以是 ，！？…——“走！”他说，“再不走就来不及了。” 同样是 1 轮。
SPLIT_JOIN = re.compile(
    '“([^“”\n]{1,100})([，！？…])”'
    '([^“”\n]{0,18}?)，'
    '“([^“”\n]*?)”')


def dialog_turns(body):
    """按**说话轮**切分对话（合并 “A，”他说，“B” 这种分割式写法）。"""
    # 保留原本的句末标点（“走！”说说…… 合并后仍要带 ！，否则情绪占比会被抹掉）
    merged = SPLIT_JOIN.sub(
        lambda m: ('“' + m.group(1) + m.group(2) + m.group(4) + '”'
                   + m.group(3)),
        body)
    return DIALOG_PAT.findall(merged)


CHAPTER_PAT = re.compile(r'第(\d{1,4})章[\s：:_]*')


def chapter_sort_key(path):
    """章序一律按**标题里的「第N章」**判定，不信文件名前缀。

    纵横语料实证：`ch02_第8章_...md` 的前缀 ch02 与真实章号 8 不一致
    （万仙来朝 ch01_第1章/ch02_第4章/ch03_第5章；凡人修仙 ch01_第7章/ch02_第8章/ch03_第10章），
    按前缀排会把章序排错位。前缀只作最后兜底。
    """
    base = os.path.basename(path)
    m = CHAPTER_PAT.search(base)
    if m:
        return (0, int(m.group(1)), base)
    m2 = re.search(r'ch(\d+)', base)          # 兜底：chNN_ 前缀
    if m2:
        return (1, int(m2.group(1)), base)
    return (2, 0, base)

CJK = re.compile(r'[一-鿿]')
Rhetorical = re.compile(r'(你.{0,6}[敢想猜]|凭什么|不然呢|谁核过|信谁)')


def strip_md(t):
    t = re.sub(r'^---.*?---', '', t, flags=re.S)
    t = re.sub(r'^#.*$', '', t, flags=re.M)
    return t


def cjk_count(s):
    return len(CJK.findall(s))


def read_text(path):
    with open(path, 'rb') as f:
        b = f.read()
    try:
        return b.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return b.decode('gb18030', errors='replace'), 'gb18030'


def probe_chapter(chap_dir):
    files = sorted(glob.glob(os.path.join(chap_dir, '*章*.md')))
    if not files:
        #  fallback 通配符
        files = sorted(glob.glob(os.path.join(chap_dir, '*.md')))
    if not files:
        return None
    # 按章节号排序
    files = sorted(files, key=chapter_sort_key)

    results = []
    totals = {'chapters': len(files),
              'emotion_counts': [],
              'dialog_count': 0,
              'dialog_punct_count': 0,
              'tail_bursts': [],
              'rhetorics': 0,
              'short_ratios_end': []}

    for fp in files:
        text_raw, enc = read_text(fp)
        body = strip_md(text_raw)
        paras = [p.strip() for p in body.splitlines() if p.strip()]
        total_chars = sum(cjk_count(p) for p in paras)

        # 对话统计
        dialogs = dialog_turns(body)   # 轮次级口径（2026-11-09）
        dial_with_punct = sum(1 for d in dialogs if '!' in d or '?' in d or '！' in d or '？' in d)
        emo_pct = dial_with_punct / max(len(dialogs), 1) * 100

        # 章尾短句爆发（尾部 30% 的段落行中 ≤12 字且以句末标点结尾的行数）
        lines = [l for l in body.splitlines() if l.strip() and not l.startswith('#')]
        n = len(lines)
        tail_count = max(1, n - int(n * 0.7)) if n else 0
        tail_lines = lines[-tail_count:] if tail_count else []
        burst = 0
        short_lens = []
        for line in tail_lines:
            chars = cjk_count(line)
            if re.search(r'[。！？]$', line) and chars <= 12:
                burst += 1
            short_lens.append(chars)
        avg_short_end = sum(short_lens) / max(len(short_lens), 1) if short_lens else 0

        # 质问句统计
        rhetors = len(Rhetorical.findall(body))

        totals['emotion_counts'].append(emo_pct)
        totals['dialog_count'] += len(dialogs)
        totals['dialog_punct_count'] += dial_with_punct
        totals['tail_bursts'].append(burst)
        totals['rhetorics'] += rhetors
        totals['short_ratios_end'].append(avg_short_end)

        results.append({
            'file': os.path.basename(fp),
            'emotion_intensity_percent': round(emo_pct, 1),
            'tail_burst': burst,
            'rhetorical_questions': rhetors,
            'short_ratio_at_chapter_end': round(avg_short_end, 1),
            'tail_window_lines': len(tail_lines),
            'chars': total_chars,
        })

    # 全书聚合
    totals['avg_emotion_pct'] = round(totals['dialog_punct_count'] / max(totals['dialog_count'], 1) * 100, 1)
    totals['avg_tail_burst'] = round(sum(totals['tail_bursts']) / max(len(totals['tail_bursts']), 1), 1)
    totals['avg_rhetorical_per_chap'] = round(totals['rhetorics'] / max(totals['chapters'], 1), 1)
    totals['avg_short_at_end'] = round(sum(totals['short_ratios_end']) / max(len(totals['short_ratios_end']), 1), 1)

    return {
        'results': results,
        'totals': totals,
        'undetermined': any(r.get('chars', 0) < 800 for r in results),
    }


def aggregate_emotion_pct(results):
    """对所有对话句加权，目录与章节不得等权影响全篇占比。"""
    dialogue_count = sum(r['totals']['dialog_count'] for r in results)
    punct_count = sum(r['totals']['dialog_punct_count'] for r in results)
    return round(punct_count / max(dialogue_count, 1) * 100, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--genre', default='shuangwen', help='记录题材标签；不选择区间或阈值')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('dirs', nargs='*', help='章节目录列表（可选，selftest 时不需要）')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if not a.dirs:
        print('[ERROR] 需要提供章节目录或使用 --selftest')
        return 2

    all_results = []
    grand_total = {'chapters': 0,
                   'avg_emotion_pct': 0,
                   'avg_tail_burst': 0,
                   'avg_rhetorical_per_chap': 0,
                   'avg_short_at_end': 0,
                   'undetermined': False}

    for chap_dir in a.dirs:
        if not os.path.isdir(chap_dir):
            print(f'[WARN] 目录不存在：{chap_dir}')
            continue
        r = probe_chapter(chap_dir)
        if r is None:
            print(f'[WARN] 未找到符合「第N章*.md」的文件：{chap_dir}')
            continue
        r['dir'] = chap_dir
        all_results.append(r)

    if not all_results:
        print('[ERROR] 没有有效章节目录')
        return 1

    # 合并计算
    total_chaps = sum(ar['totals']['chapters'] for ar in all_results)
    total_tails = [ar['totals']['avg_tail_burst'] for ar in all_results]
    total_rhets = [ar['totals']['avg_rhetorical_per_chap'] for ar in all_results]
    total_shorts = [ar['totals']['avg_short_at_end'] for ar in all_results]
    has_undet = any(ar.get('undetermined') for ar in all_results)

    grand_total.update({
        'chapters': total_chaps,
        'dialog_count': sum(ar['totals']['dialog_count'] for ar in all_results),
        'dialog_punct_count': sum(ar['totals']['dialog_punct_count'] for ar in all_results),
        'avg_emotion_pct': aggregate_emotion_pct(all_results),
        'avg_tail_burst': round(sum(total_tails) / max(len(total_tails), 1), 1),
        'avg_rhetorical_per_chap': round(sum(total_rhets) / max(len(total_rhets), 1), 1),
        'avg_short_at_end': round(sum(total_shorts) / max(len(total_shorts), 1), 1),
        'undetermined': has_undet,
    })

    if a.json:
        output = {
            'genre': a.genre,
            'results': all_results,
            'totals': grand_total,
            'target_baselines': {
                'calibrated': False,
                '_status': 'uncalibrated — 未校准，仅供参考，不得作为达标线或对外承诺',
                '_source': 'qimao/corpus/positive（8 本 × 前 3 章 = 24 章，榜单样本）',
                '_caveat': ('语料主体是七猫作家学院教学文章，小说正文仅这 24 章且只覆盖开篇；'
                            '中盘/卷末无代表性。以下中位数只代表「榜单作品开篇章尾短句密度」，'
                            '不是全书基线，也不是平台门槛。'),
                'observed_corpus': {
                    'tail_burst': {'n': 24, 'mean': 7.6, 'median': 7.5,
                                   'range': '2-16', 'ge_8': '12/24 (50%)'},
                },
                'shuangwen': {
                    'emotional_intensity_percent': 'uncalibrated: observed metric only',
                    'tail_burst': 'uncalibrated: observed corpus median 7.5; not a quality threshold',
                    'rhetorical_questions': 'uncalibrated: observed metric only',
                    'short_ratio_at_chapter_end': 'uncalibrated: tail-window mean CJK chars per non-empty line',
                },
            },
        }
        print(json.dumps(output, ensure_ascii=False, indent=1))
    else:
        mark = 'WARN' if grand_total['undetermined'] else 'INFO'
        print(f'[{mark}] 情绪强度探针  ({grand_total["chapters"]} 章)')
        print(f'  情绪标点占比：{grand_total["avg_emotion_pct"]}%  （未校准，仅观察）')
        print(f'  章尾短句爆发：{grand_total["avg_tail_burst"]:.1f}   （语料中位 7.5，未校准）')
        print(f'  质问/反问句：  {grand_total["avg_rhetorical_per_chap"]:.1f}/章  （未校准，仅观察）')
        print(f'  章尾行长均值：{grand_total["avg_short_at_end"]:.1f}字  （尾窗所有非空行，仅描述性）')
        if grand_total['undetermined']:
            print('  ⚠ 有章节<800 字，指标不可靠')
    return 0


def selftest():
    """Prove-It：构造两份临时文件，一份高情绪、一份低情绪，必须能区分"""
    import tempfile
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    with tempfile.TemporaryDirectory() as d:
        # 高情绪版
        high = '第001章_高情绪.md'
        io.open(os.path.join(d, high), 'w', encoding='utf-8').write(
            '''"你敢不敢跟我赌一把！"他摔门而去。\n\n"不然呢？你能拿我怎么样？!"她怒吼道。''')
        r = probe_chapter(d)
        check(r is not None, '高情绪样本能跑')
        check(r['totals']['avg_emotion_pct'] > 30, f'高情绪样本 emo_pct 应>30%，实际{r["totals"]["avg_emotion_pct"]}')

        # CRLF 回归（2026-11-01）：splitlines() 应统一识别 CRLF 行尾，确保句末标点仍可匹配。
        d3 = tempfile.mkdtemp()
        crlf = '第001章_crlf.md'
        with open(os.path.join(d3, crlf), 'w', encoding='utf-8', newline='\r\n') as f:
            f.write('走了。\n\n停了。\n\n他没回头。\n')
        r3 = probe_chapter(d3)
        import shutil
        shutil.rmtree(d3)
        check(r3 is not None, 'CRLF 样本能跑')
        check(r3['totals']['avg_tail_burst'] > 0,
              f'CRLF 文件的 tail_burst 必须>0（2026-11-01 的 \\r bug），实际{r3["totals"]["avg_tail_burst"]}')

        # 加权聚合：100/100 个对话带标点 vs 0/1 个对话带标点，整体应为 100/101。
        with tempfile.TemporaryDirectory() as d_weighted:
            io.open(os.path.join(d_weighted, '第001章_多对话.md'), 'w', encoding='utf-8').write(
                ' '.join(['“好！”'] * 100))
            io.open(os.path.join(d_weighted, '第002章_单对话.md'), 'w', encoding='utf-8').write(
                '“好。”')
            weighted = probe_chapter(d_weighted)
            check(weighted['totals']['avg_emotion_pct'] == 99.0,
                  f'情绪标点占比应按对话数加权为99.0%，实际{weighted["totals"]["avg_emotion_pct"]}')

        # 跨目录也按全体对话数加权，不对每本书/每个目录等权平均。
        with tempfile.TemporaryDirectory() as d_many, tempfile.TemporaryDirectory() as d_one:
            io.open(os.path.join(d_many, '第001章_多对话.md'), 'w', encoding='utf-8').write(
                ' '.join(['“好！”'] * 100))
            io.open(os.path.join(d_one, '第001章_单对话.md'), 'w', encoding='utf-8').write('“好。”')
            aggregate = subprocess.run(
                [sys.executable, os.path.abspath(__file__), '--json', d_many, d_one],
                capture_output=True, text=True, encoding='utf-8', errors='replace',
                env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'})
            check(aggregate.returncode == 0,
                  f'多目录探针应运行成功，rc={aggregate.returncode} stderr={aggregate.stderr}')
            payload = json.loads(aggregate.stdout)
            check(payload['totals']['avg_emotion_pct'] == 99.0,
                  f'跨目录加权占比应为99.0%，实际{payload["totals"]["avg_emotion_pct"]}')
            check(payload['totals'].get('dialog_count') == 101,
                  f'顶层对话总数应为101，实际{payload["totals"].get("dialog_count")}')
            check(payload['totals'].get('dialog_punct_count') == 100,
                  f'顶层含情绪标点对话数应为100，实际{payload["totals"].get("dialog_punct_count")}')

        # 低情绪版（新目录避免混入高情绪）
        d2 = tempfile.mkdtemp()
        low = '第001章_低情绪.md'
        io.open(os.path.join(d2, low), 'w', encoding='utf-8').write(
            '''"我们走吧。"他说。\n\n"好的。"她点头。''')
        r2 = probe_chapter(d2)
        shutil.rmtree(d2)
        check(r2 is not None, '低情绪样本能跑')
        check(r2['totals']['avg_emotion_pct'] < 20, f'低情绪样本 emo_pct 应<20%，实际{r2["totals"]["avg_emotion_pct"]}')
        check(r2['totals']['avg_tail_burst'] < 3, f'低情绪样本 burst 应<3，实际{r2["totals"]["avg_tail_burst"]}')

        # 短章也必须从尾部取样，不能把整章（尤其章头）当作章尾。
        with tempfile.TemporaryDirectory() as d4:
            short = ['走了。'] * 7 + ['这是一段没有句末标点的较长结尾'] * 3
            io.open(os.path.join(d4, '第001章_短章.md'), 'w', encoding='utf-8').write('\n'.join(short))
            r4 = probe_chapter(d4)
            check(r4 is not None, '短章尾段样本能跑')
            check(r4['results'][0]['tail_burst'] == 0,
                  f'短章开头的短句不得计入章尾爆发，实际 {r4["results"][0]["tail_burst"]}')
            check(r4['results'][0]['tail_window_lines'] == 3,
                  f'10 行短章应只取末尾 3 行，实际 {r4["results"][0].get("tail_window_lines")}')

        # 默认简体中文 Windows 控制台编码 GBK 无法输出警告符，探测必须检查该字符。
        try:
            '⚠'.encode('gbk')
            check(False, '⚠ 应能复现为 GBK 不可编码字符')
        except UnicodeEncodeError:
            try:
                '·⚠'.encode('gbk')
            except UnicodeEncodeError:
                check(True, 'GBK 输出探测包含实际警告符号')
            else:
                check(False, '编码探测不得只检查 GBK 可编码的中点')

    if ok:
        print('SELFTEST PASS：高情绪/低情绪样本成功区分')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
