#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_payoff.py — 爽点三拍信号扫描（为人工复核提供候选线索，不判定章节质量）

背景：本工具源于《顶职》退稿复盘。正则信号不能可靠识别人物关系和语义，结果需要人工复核。

本脚本扫描章节尾窗，寻找候选「第三拍信号」：
  - 对手反应词：沉默/停顿/撤回消息/脸色挂住
  - 旁观者动作镜头：有人没说话/七个人里有人抬头/电话那头静了两秒
  - 道具特写：把 X 捏在手里/把 X 拍在桌上

输出格式同 mood_probe（JSON + 文本），作为 W7 fluency-reviewer 的补充检查清单。

用法:
  python check_payoff.py --genre shuangwen <正文目录> [更多目录]
  python check_payoff.py --selftest

判定边界：信号未校准，只输出候选线索，不提供质量阈值或闸门判定。
"""
import argparse
import glob
import io
import json
import os
import re
import sys

try:
    '·⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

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


def read_text(path):
    with open(path, 'rb') as f:
        b = f.read()
    try:
        return b.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return b.decode('gb18030', errors='replace'), 'gb18030'


# 第三拍候选信号模式库（启发式提示，未校准，不代表语义兑现）
# 注意：候选项内不得留空格，否则正则会要求匹配一个真实空格
#
# 2026-11-01 调整：原库把沉默、特写等形式信号当作“第三拍”，语义判断能力不足。
# 拆分为宽泛线索与较强的负面变化候选；两组都只是启发式，不能替代语境审查。
# 《顶职》旧库命中 13 次的手工复核只说明其中有假阳性，不构成当前模式库的准确率评估。
#   WEAK  = 形式线索，不等同于人物反应
#   STRONG= 较强的负面变化候选，不保证指向对手，也不保证构成兑现
THIRD_BEAT_PATTERNS_WEAK = {
    '沉默': [r'沉默', r'静了\s*[一二两三四五六七八九十]+\s*秒',
             r'停了\s*[一二两三四五六七八九十]+\s*秒', r'没说话'],
    '旁观反应': [r'(七个人|几个|有人)[^\n]{0,20}(没说话|抬了头|低下去|没吭声|转头)',
               r'旁边[^\n]{0,20}看'],
    '道具特写': [r'把.{0,3}[捏拍抓拿掐].{0,3}在.{0,4}(手|桌|面前)'],
    '质问句': [r'你.{0,6}[敢想猜]', r'凭什么', r'不然呢', r'谁核过', r'信谁'],
}
# 强信号：对手/旁观者的负面状态变化（撤回、否认、失态、被噎住）
THIRD_BEAT_PATTERNS_STRONG = {
    '撤回': [r'撤回.{0,10}消息', r'删.{0,10}掉', r'撤回', r'作废'],
    '脸色': [r'脸色.{0,10}(挂住|变了|沉了|僵)', r'脸.{0,10}(白|青|绿)',
             r'(哑口|噎住|说不出话|没接上话)'],
    '权力反转': [r'(被反将一军|被问住|答不上来|哑了|噎住)'],
}
# 兼容旧引用名
THIRD_BEAT_PATTERNS = THIRD_BEAT_PATTERNS_WEAK


def scan_chapter(chap_dir):
    files = sorted(glob.glob(os.path.join(chap_dir, '*章*.md')))
    if not files:
        files = sorted(glob.glob(os.path.join(chap_dir, '*.md')))
    if not files:
        return None

    files = sorted(files, key=chapter_sort_key)

    results = []
    totals = {'chapters': len(files),
              'chapters_with_third': 0,
              'chapters_with_strong': 0,
              'total_third_beats': 0,
              'total_strong_beats': 0,
              'missing_third_beats': []}

    for fp in files:
        text_raw, enc = read_text(fp)
        lines = [l.strip() for l in text_raw.splitlines() if l.strip()]
        n = len(lines)

        # 章尾窗口：取后 30% 行；长章额外覆盖末 12 行，短章不扩成整章。
        tail_count = max(1, n - int(n * 0.7)) if n else 0
        window_count = min(n, max(tail_count, 12 if n > 30 else 0))
        tail_lines = lines[-window_count:] if window_count else []
        tail_text = '\n'.join(tail_lines)
        # 强信号只是较强的负面变化候选，模式命中不等于语义兑现；弱信号只作线索
        found_signals = []
        found_strong = []
        for signal_name, patterns in THIRD_BEAT_PATTERNS_WEAK.items():
            for pattern in patterns:
                for m in re.findall(pattern, tail_text, re.I):
                    found_signals.append(f'{signal_name}: {str(m)[:40]}')
        for signal_name, patterns in THIRD_BEAT_PATTERNS_STRONG.items():
            for pattern in patterns:
                for m in re.findall(pattern, tail_text, re.I):
                    found_strong.append(f'{signal_name}: {str(m)[:40]}')

        has_third = len(found_signals) >= 1
        has_strong = len(found_strong) >= 1
        if has_third:
            totals['chapters_with_third'] += 1
            totals['total_third_beats'] += len(found_signals)
        if has_strong:
            totals['chapters_with_strong'] += 1
            totals['total_strong_beats'] += len(found_strong)
        if not has_strong:
            totals['missing_third_beats'].append({
                'file': os.path.basename(fp),
                'chars': sum(len(CJK.findall(l)) for l in lines),
                'reason': 'no_strong_pattern_match',
            })

        results.append({
            'file': os.path.basename(fp),
            'has_third_beat': has_strong,          # 兼容旧键：仅表示强模式匹配，可能被误读
            'has_strong_pattern_match': has_strong,
            'has_any_reaction': has_third,        # 兼容旧键：仅表示弱模式匹配，可能被误读
            'has_weak_signal_match': has_third,
            'third_beat_count': len(found_strong),  # 兼容旧键：仅表示强模式匹配数，可能被误读
            'strong_pattern_match_count': len(found_strong),
            'weak_signal_count': len(found_signals),
            'signals': (found_strong + found_signals)[:5],
            'missing_from_tail': len(tail_lines) == 0,
            'tail_window_lines': len(tail_lines),
        })

    # 全书聚合两套模式信号口径；强弱分类都未经过语义准确率校准。
    total_chaps = totals['chapters']
    present_rate = totals['chapters_with_third'] / max(total_chaps, 1) * 100
    avg_beats = totals['total_third_beats'] / max(total_chaps, 1)
    strong_rate = totals['chapters_with_strong'] / max(total_chaps, 1) * 100
    avg_strong = totals['total_strong_beats'] / max(total_chaps, 1)

    totals['third_beat_present_rate'] = round(present_rate, 1)        # 兼容旧键：弱模式线索覆盖率
    totals['avg_third_beats_per_chap'] = round(avg_beats, 2)          # 兼容旧键：弱模式匹配数/章
    totals['weak_signal_chapter_coverage_rate'] = totals['third_beat_present_rate']
    totals['avg_weak_signals_per_chap'] = totals['avg_third_beats_per_chap']
    totals['payoff_realized_rate'] = round(strong_rate, 1)             # 兼容旧键：强模式匹配覆盖率，不代表语义兑现
    totals['avg_payoff_realized_per_chap'] = round(avg_strong, 2)      # 兼容旧键：强模式每章匹配数
    totals['strong_pattern_match_rate'] = totals['payoff_realized_rate']
    totals['avg_strong_pattern_matches_per_chap'] = totals['avg_payoff_realized_per_chap']

    return {
        'results': results,
        'totals': totals,
        'undetermined': any(r.get('missing_from_tail') for r in results),
    }


def summary_mark(undetermined):
    """未校准的启发式指标不提供 OK/WARN 质量判断。"""
    return 'WARN' if undetermined else 'INFO'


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
    grand_total = {
        'chapters': 0,
        'chapters_with_third': 0,
        'total_third_beats': 0,
        'third_beat_present_rate': 0,
        'avg_third_beats_per_chap': 0,
        'missing_third_beats': [],
        'undetermined': False,
    }

    for chap_dir in a.dirs:
        if not os.path.isdir(chap_dir):
            print(f'[WARN] 目录不存在：{chap_dir}')
            continue
        r = scan_chapter(chap_dir)
        if r is None:
            print(f'[WARN] 未找到符合「第 N 章*.md」的文件：{chap_dir}')
            continue
        r['dir'] = chap_dir
        all_results.append(r)

    if not all_results:
        print('[ERROR] 没有有效章节目录')
        return 1

    # 合并计算
    total_chaps = sum(ar['totals']['chapters'] for ar in all_results)
    total_present = sum(ar['totals']['chapters_with_third'] for ar in all_results)
    total_beats = sum(ar['totals']['total_third_beats'] for ar in all_results)
    total_strong = sum(ar['totals'].get('chapters_with_strong', 0) for ar in all_results)
    total_strong_beats = sum(ar['totals'].get('total_strong_beats', 0) for ar in all_results)
    all_missing = [m for ar in all_results for m in ar['totals']['missing_third_beats']]
    has_undet = any(ar.get('undetermined') for ar in all_results)

    grand_total.update({
        'chapters': total_chaps,
        'chapters_with_third': total_present,  # 兼容旧键：弱模式至少命中一项的章节数
        'total_third_beats': total_beats,  # 兼容旧键：弱模式候选信号匹配数
        'chapters_with_strong': total_strong,
        'total_strong_beats': total_strong_beats,
        'third_beat_present_rate': round(total_present / max(total_chaps, 1) * 100, 1),  # 兼容旧键：弱模式线索覆盖率
        'avg_third_beats_per_chap': round(total_beats / max(total_chaps, 1), 2),  # 兼容旧键：弱模式匹配数/章
        'weak_signal_chapter_coverage_rate': round(total_present / max(total_chaps, 1) * 100, 1),
        'avg_weak_signals_per_chap': round(total_beats / max(total_chaps, 1), 2),
        'payoff_realized_rate': round(total_strong / max(total_chaps, 1) * 100, 1),  # 兼容旧键：强模式匹配率，不是兑现率
        'avg_payoff_realized_per_chap': round(total_strong_beats / max(total_chaps, 1), 2),  # 兼容旧键：强模式匹配数/章
        'strong_pattern_match_rate': round(total_strong / max(total_chaps, 1) * 100, 1),
        'avg_strong_pattern_matches_per_chap': round(total_strong_beats / max(total_chaps, 1), 2),
        'missing_third_beats': all_missing[:10],  # 兼容旧键：只显示前 10 个未命中强模式章节
        'undetermined': has_undet,
    })

    if a.json:
        output = {
            'genre': a.genre,
            'field_semantics': {
                'results[].results[].has_strong_pattern_match': '强模式正则命中；不代表语义上的第三拍成立',
                'results[].results[].strong_pattern_match_count': '强模式正则命中数；不代表语义兑现次数',
                'results[].results[].has_weak_signal_match': '弱模式候选信号命中；不代表语义反应成立',
                'results[].results[].weak_signal_count': '弱模式候选信号匹配数',
                'results[].results[].has_third_beat': '兼容旧字段，等同 has_strong_pattern_match；请改读强模式字段',
                'results[].results[].third_beat_count': '兼容旧字段，等同 strong_pattern_match_count；请改读强模式字段',
                'results[].results[].has_any_reaction': '兼容旧字段，等同 has_weak_signal_match；请改读弱信号字段',
                'results[].results[].missing_from_tail': '章尾扫描窗口是否为空；不代表缺少第三拍',
                'totals.strong_pattern_match_rate': '至少命中一个强模式的章节比例；不代表语义兑现率；多目录对应字段位于每个 results[].totals',
                'totals.avg_strong_pattern_matches_per_chap': '每章强模式命中数均值；不代表语义兑现次数；多目录对应字段位于每个 results[].totals',
                'totals.weak_signal_chapter_coverage_rate': '至少命中一个弱模式的章节比例；只代表线索覆盖；多目录对应字段位于每个 results[].totals',
                'totals.avg_weak_signals_per_chap': '每章弱模式候选信号匹配数均值；多目录对应字段位于每个 results[].totals',
                'totals.payoff_realized_rate': '兼容旧字段，等同 strong_pattern_match_rate；请改读强模式字段；多目录对应字段位于每个 results[].totals',
                'totals.avg_payoff_realized_per_chap': '兼容旧字段，等同 avg_strong_pattern_matches_per_chap；请改读强模式字段；多目录对应字段位于每个 results[].totals',
                'totals.third_beat_present_rate': '兼容旧字段，等同 weak_signal_chapter_coverage_rate；只代表线索覆盖；多目录对应字段位于每个 results[].totals',
                'totals.avg_third_beats_per_chap': '兼容旧字段，等同 avg_weak_signals_per_chap；只代表线索匹配数；多目录对应字段位于每个 results[].totals',
                'totals.chapters_with_third': '兼容旧字段，弱模式至少命中一项的章节数；多目录对应字段位于每个 results[].totals',
                'totals.chapters_with_strong': '至少命中一个强模式的章节数；不代表语义兑现章节数；多目录对应字段位于每个 results[].totals',
                'totals.total_strong_beats': '强模式正则命中总数；不代表语义兑现次数；多目录对应字段位于每个 results[].totals',
                'totals.total_third_beats': '兼容旧字段，弱模式候选信号匹配数；多目录对应字段位于每个 results[].totals',
                'totals.missing_third_beats': '兼容旧字段，未命中强模式的章节列表；不表示语义上缺少第三拍；多目录对应字段位于每个 results[].totals',
                'totals.undetermined': '章尾扫描窗口是否缺失；不代表质量或兑现判定；多目录对应字段位于每个 results[].undetermined',
            },
            'results': all_results,
            'totals': grand_total,
            'target_baselines': {
                'calibrated': False,
                '_status': 'uncalibrated — 仅作线索，不得作为改稿依据',
                '_known_false_positive': (
                    '旧弱模式在《顶职》命中沉默与质问等形式线索；正则命中不代表语义成立。'
                    '当前信号库没有精确率或召回率校准数据。'),
                '_measured_on_顶职': ('历史值：旧信号库（强+弱并集、未分档）曾在《顶职》报 77.8%（7/9 章）'
                                      '——那是并集模式覆盖率，不是第三拍成立率；当前口径拆分为弱模式线索覆盖'
                                      '（third_beat_present_rate）与强模式匹配覆盖（strong_pattern_match_rate）'
                                      '两个互不蕴含的指标，不再报并集'),
                'shuangwen': {
                    'third_beat_present_rate': 'uncalibrated: signal coverage only',
                    'avg_third_beats_per_chap': 'uncalibrated: signal count only',
                },
            },
        }
        print(json.dumps(output, ensure_ascii=False, indent=1))
    else:
        mark = summary_mark(grand_total['undetermined'])
        print(f'[{mark}] 爽点三拍信号扫描 ({grand_total["chapters"]} 章；规则未校准，仅供人工复核)')
        print(f'  强模式匹配覆盖：{grand_total["strong_pattern_match_rate"]}%  '
              f'每章 {grand_total["avg_strong_pattern_matches_per_chap"]:.2f} 次  ← 不代表语义兑现')
        print(f'  形式线索（含沉默/特写）：{grand_total["third_beat_present_rate"]}% 覆盖，'
              f'每章 {grand_total["avg_third_beats_per_chap"]:.2f} 处  ← 不等于语义兑现')
        if all_missing:
            print(f'\n  ⚠ 未命中强信号的章节（不代表语义上缺少第三拍）：')
            for m in all_missing[:5]:
                print(f"      - {m['file']} (字数：{m['chars']})")
            if len(all_missing) > 5:
                print(f"      … 共 {len(all_missing)} 章")
        if grand_total['undetermined']:
            print('\n  ⚠ 有章节行数不足，结果可能不准确')
    return 0


def selftest():
    """Prove-It：构造有候选信号和无候选信号的临时样本。"""
    import tempfile, shutil
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    # 有候选模式信号样本
    d1 = tempfile.mkdtemp()
    io.open(os.path.join(d1, '第001章_有第三拍.md'), 'w', encoding='utf-8').write(
        '''"你把郑维明的名字念出来了。"彭宇说，"当着七个人的面。\n\n电话那头静了两秒。"""''')
    r1 = scan_chapter(d1)
    check(r1 is not None, '有第三拍样本能跑')
    check(r1['totals']['chapters_with_third'] == 1, f'弱模式应命中 1 章，实际{r1["totals"]["chapters_with_third"]}')
    check(r1['totals']['third_beat_present_rate'] > 0, f'应识别候选线索，实际{r1["totals"]["third_beat_present_rate"]}')
    shutil.rmtree(d1)

    # 无候选模式信号样本
    d2 = tempfile.mkdtemp()
    io.open(os.path.join(d2, '第001章_无第三拍.md'), 'w', encoding='utf-8').write(
        '''我们走了。\n\n好的。\n\n他把它推到桌子正中。'''
    )
    r2 = scan_chapter(d2)
    shutil.rmtree(d2)
    check(r2 is not None, '无第三拍样本能跑')
    check(r2['totals']['chapters_with_third'] == 0, f'弱模式应不命中章节，实际{r2["totals"]["chapters_with_third"]}')
    check(r2['totals']['third_beat_present_rate'] < 50, f'应<50%，实际{r2["totals"]["third_beat_present_rate"]}')

    # 短章也只扫描尾段；章头信号不能冒充章尾兑现。
    with tempfile.TemporaryDirectory() as d3:
        short = ['他撤回了消息。'] * 7 + ['这是一段没有任何反应信号的较长收尾'] * 3
        io.open(os.path.join(d3, '第001章_短章.md'), 'w', encoding='utf-8').write('\n'.join(short))
        r3 = scan_chapter(d3)
        check(r3 is not None, '短章尾段样本能跑')
        check(r3['results'][0]['weak_signal_count'] == 0,
              f'短章开头的弱信号不得计入章尾，实际 {r3["results"][0]["weak_signal_count"]}')
        check(r3['results'][0]['third_beat_count'] == 0,
              f'短章开头的强信号不得计入章尾，实际 {r3["results"][0]["third_beat_count"]}')
        check(r3['results'][0]['has_third_beat'] is False,
              '短章开头的强信号不得标记为章尾命中')
        check(r3['results'][0]['tail_window_lines'] == 3,
              f'10 行短章应只取末尾 3 行，实际 {r3["results"][0].get("tail_window_lines")}')
    check(summary_mark(False) == 'INFO', '已判定时摘要标记不得根据未校准阈值给 OK/WARN')
    check(summary_mark(True) == 'WARN', '窗口缺失时应明确警告结果不完整')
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
        print('SELFTEST PASS：有/无候选信号样本成功区分')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
