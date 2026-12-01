#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rejection_map.py — 把真实拒稿理由映射成带定位的检查清单（**只读，不判定**）

## 为什么要有（2026-12-01）

`submission-outcomes.json` 里存着三条七猫真实拒稿原话：

    顶职      综合质量一般、故事的叙述较为平淡
    边镇小吏   文笔在风格上不够统一、不够流畅、在细节刻画上力度稍弱
    真龙出狱   文笔有待提升

这三条经验**此前完全没被工具吸收**——没有任何代码读它们去驱动改稿。
作者每次只能自己重新想「编辑说的『不够统一』到底指什么」。

本工具把「编辑原话」→「涉及哪一层」→「哪个工具能给出可核对的值」
这条链走完，输出一份带定位的清单。

## 它不做什么

* **不判定**。不设阈值、不打分、不说「这项不合格」。
* **不预测签约**。七猫不公开未签约作品，负类样本物理不存在
  （见 `qimao-signing-goal-root-cause.json`），任何预测都是编的。
* **不改原话**。`editor_reason_verbatim` 逐字引用，归纳写在 `note` 里
  并明确标注那是本仓库的归纳，不是编辑本人的意思。
* **不硬套**。原话对不上任何维度时，输出「未匹配」，不找最近似的顶替。

## 用法

    python rejection_map.py --book "F:/小说/works/真龙出狱"
    python rejection_map.py --book "F:/小说/works/边镇小吏" --json out.json
    python rejection_map.py --list          # 只列已收录的拒稿
    python rejection_map.py --selftest

退出码：0 正常；1 参数/数据问题；2 找不到 playbook（显式失败，不静默返回空）。
"""
import argparse
import contextlib
import glob
import importlib.util
import io
import json
import os
import re
import statistics as st
import sys
from pathlib import Path

try:
    '·—≥≤→⚠「」'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
DATA = os.path.join(CORE, 'data')

PLAYBOOK = os.path.join(DATA, 'rejection-playbook.json')
OUTCOMES = os.path.join(DATA, 'submission-outcomes.json')

ADVISORY_BANNER = (
    '以下为**未校准的候选线索**，不是合格判定。'
    '本工具不设阈值、不打分、不预测签约——'
    '七猫不公开未签约作品，负类样本物理不存在，任何预测都是编的。'
)


def load_json(path):
    with io.open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_playbook():
    """读 playbook；缺失时**显式失败**，不返回空结构。

    静默返回空 = 「这本书没有历史拒稿经验可参考」与
    「playbook 文件丢了」无法区分，本项目反复吃过这个亏。
    """
    if not os.path.isfile(PLAYBOOK):
        raise FileNotFoundError(
            '找不到拒稿剧本：%s\n'
            '这是显式失败，不是「无历史拒稿」——请先确认文件存在。' % PLAYBOOK)
    return load_json(PLAYBOOK)


def verify_against_outcomes(pb):
    """核对 playbook 里的原话与 outcomes 台账是否逐字一致。

    台账是唯一真源；playbook 抄错一个字，就会让「编辑原话」
    变成本仓库的转述。这里把它挡住。
    """
    problems = []
    if not os.path.isfile(OUTCOMES):
        return [{'level': 'warn',
                 'message': '找不到 submission-outcomes.json，跳过原话核对'}]
    try:
        ledger = load_json(OUTCOMES)
    except (OSError, ValueError) as exc:
        return [{'level': 'warn', 'message': '台账不可读：%s' % exc}]

    by_work = {}
    for o in ledger.get('outcomes') or []:
        by_work.setdefault(o.get('work'), []).append(o)

    for entry in pb.get('outcomes') or []:
        work = entry.get('work')
        rows = by_work.get(work)
        if not rows:
            problems.append({
                'level': 'error',
                'message': 'playbook 收录了《%s》，但台账里没有这本书的投稿结果' % work,
            })
            continue
        verbatim = entry.get('editor_reason_verbatim')
        if not any(r.get('editor_reason_verbatim') == verbatim for r in rows):
            problems.append({
                'level': 'error',
                'message': ('《%s》的原话与台账不一致：playbook=%r，台账=%r'
                            % (work, verbatim,
                               [r.get('editor_reason_verbatim') for r in rows])),
            })
    return problems


def collect_checks(pb, only_work=None):
    """把 playbook 展开成「检查项 → 出处」的清单。"""
    out = []
    for entry in pb.get('outcomes') or []:
        work = entry.get('work')
        if only_work and work != only_work:
            continue
        for group in entry.get('decomposed') or []:
            for chk in group.get('checks') or []:
                out.append({
                    'work': work,
                    'phrase': group.get('phrase'),
                    'layer': group.get('layer'),
                    'check_id': chk.get('id'),
                    'tool': chk.get('tool'),
                    'what': chk.get('what'),
                    'locate': chk.get('locate'),
                    'priority': chk.get('priority'),
                    'note': chk.get('note'),
                })
    return out


_CHAPTER_NO_RE = re.compile(r'(?:ch|第)\s*0*(\d{1,4})', re.I)


def _body_scan_dir(book):
    body = os.path.join(book, '正文')
    return body if os.path.isdir(body) else book


def _chapter_files_sorted(book):
    d = _body_scan_dir(book)
    files = glob.glob(os.path.join(d, '*.md'))
    if not files:
        return []
    if d == book:
        # 书根目录回退时优先只取章节文件，避开 简介/设定/大纲 等元文件
        ch_files = [p for p in files if _CHAPTER_NO_RE.search(os.path.basename(p))]
        if ch_files:
            files = ch_files
    else:
        files = [p for p in files if not os.path.basename(p).startswith('_')
                 and '_原稿_' not in os.path.basename(p)]

    def key(p):
        bn = os.path.basename(p)
        m = _CHAPTER_NO_RE.search(bn)
        return (0, int(m.group(1)), bn) if m else (1, 0, bn)

    return sorted(files, key=key)


def _wb_scripts_dir():
    return os.path.join(
        os.environ.get('WORKBUDDY_ROOT', r'F:/WorkBuddy AI'),
        'Novel Platform', 'novel-workbench', 'scripts')


def _locate_tool(tool_name):
    if not tool_name:
        return None
    p = os.path.join(HERE, tool_name)
    if os.path.isfile(p):
        return p
    p2 = os.path.join(_wb_scripts_dir(), tool_name)
    if os.path.isfile(p2):
        return p2
    return None


def _load_tool_module(tool_name, cache):
    if tool_name in cache:
        return cache[tool_name]
    path = _locate_tool(tool_name)
    if not path:
        cache[tool_name] = None
        return None
    mod_name = '_rm_tool_' + re.sub(r'[^a-zA-Z0-9_]+', '_', tool_name)
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if not spec or not spec.loader:
        cache[tool_name] = None
        return None
    mod = importlib.util.module_from_spec(spec)
    # silence tools whose module body probes stdout/cwd safely; keep import fast
    spec.loader.exec_module(mod)
    cache[tool_name] = mod
    return mod


def _get_style_probe_rows(book, cache):
    key = ('data', 'style_probe.py')
    if key in cache:
        return cache[key]
    mod = _load_tool_module('style_probe.py', cache)
    if mod is None:
        return None
    files = _chapter_files_sorted(book)
    rows = []
    for fp in files:
        r = mod.probe(fp)
        if r and r.get('visible_chars', 0) > 0:
            rows.append(r)
    cache[key] = rows
    return rows


def _get_clarity_org_rows(book, cache):
    key = ('data', 'clarity_org_probe.py')
    if key in cache:
        return cache[key]
    mod = _load_tool_module('clarity_org_probe.py', cache)
    if mod is None:
        return None
    rows = []
    for fp in _chapter_files_sorted(book):
        r = mod.probe(fp)
        if r and r.get('visible', 0) > 0:
            rows.append(r)
    cache[key] = rows
    return rows


def _get_commercial_report(book, cache):
    key = ('data', 'commercial_tension_probe.py')
    if key in cache:
        return cache[key]
    mod = _load_tool_module('commercial_tension_probe.py', cache)
    if mod is None:
        return None
    rep = mod.analyze_book_dir(Path(book))
    cache[key] = rep
    return rep


def _get_ai_tell_report(book, cache):
    key = ('data', 'ai_tell_probe.py')
    if key in cache:
        return cache[key]
    mod = _load_tool_module('ai_tell_probe.py', cache)
    if mod is None:
        return None
    rep = mod.probe_chapter(_body_scan_dir(book))
    cache[key] = rep
    return rep


def _get_craft_rows(book, cache):
    key = ('data', 'craft_probe.py')
    if key in cache:
        return cache[key]
    mod = _load_tool_module('craft_probe.py', cache)
    if mod is None:
        return None
    rows = []
    for fp in _chapter_files_sorted(book):
        m = mod.metrics(mod.read(fp))
        if m:
            m['file'] = os.path.basename(fp)
            rows.append(m)
    cache[key] = rows
    return rows


def _eval_single_check(book, cid, tool_name, cache):
    """按 (check_id, tool) 运行只读局部测量；返回 (status, observed, summary, reason)。"""
    if _locate_tool(tool_name) is None:
        return 'unavailable', None, '', f'未找到工具 {tool_name}'

    files = _chapter_files_sorted(book)
    if not files:
        return 'not_applicable', None, '', '找不到可读的正文章节'

    if tool_name == 'style_drift.py':
        mod = _load_tool_module('style_drift.py', cache)
        if mod is None:
            return 'unavailable', None, '', '找不到 style_drift.py'
        vecs, raw_texts = [], {}
        for fp in files:
            bn = os.path.basename(fp)
            raw = mod.strip_front(mod.read(fp))
            v = mod.vec(raw)
            if v:
                vecs.append({'file': bn, **v})
                raw_texts[bn] = raw
        if len(vecs) < 2:
            return 'not_applicable', None, '', '有效章节（≥100汉字）不足 2 章，无法计算相邻章漂移'
        pairs = []
        for va, vb in zip(vecs, vecs[1:]):
            d = mod.drift(va, vb)
            pairs.append({'from': va['file'], 'to': vb['file'], **d})
        mx = max(pairs, key=lambda p: p['distance'])
        top_dims = sorted(mx['per_dim'].items(), key=lambda kv: -abs(kv[1]))[:2]
        ex = mod.explain_pair(raw_texts.get(mx['from'], ''), raw_texts.get(mx['to'], ''), mx['per_dim'])[:2]
        obs = {
            'chapters': len(vecs),
            'max_distance': round(mx['distance'], 3),
            'median_distance': round(st.median(p['distance'] for p in pairs), 3),
            'from_file': mx['from'],
            'to_file': mx['to'],
            'top_dims': [{'dim': k, 'sigma': round(v, 3)} for k, v in top_dims],
            'explain': ex,
        }
        top_txt = '、'.join(f'{k}({v:+.2f}σ)' for k, v in top_dims)
        summary = f"最大相邻章漂移 {obs['max_distance']:.3f}（{mx['from']}→{mx['to']}；主因 {top_txt}）"
        return 'collected', obs, summary, ''

    if tool_name == 'style_probe.py' and cid == 'sentence_length':
        rows = _get_style_probe_rows(book, cache)
        if rows is None:
            return 'unavailable', None, '', '找不到 style_probe.py'
        if not rows:
            return 'not_applicable', None, '', '正文章节无有效汉字统计'
        vals = [r['sent_len_median'] for r in rows]
        jumps = [abs(b - a) for a, b in zip(vals, vals[1:])]
        max_jump = round(max(jumps), 2) if jumps else 0.0
        obs = {
            'chapters': len(rows),
            'min': min(vals),
            'median': round(st.median(vals), 2),
            'max': max(vals),
            'max_adjacent_jump': max_jump,
        }
        summary = f"句长中位 {obs['min']}–{obs['max']} 字（全书中位 {obs['median']}，最大相邻跳变 {max_jump}）"
        return 'collected', obs, summary, ''

    if tool_name == 'style_probe.py' and cid == 'em_dash_ellipsis':
        rows = _get_style_probe_rows(book, cache)
        if rows is None:
            return 'unavailable', None, '', '找不到 style_probe.py'
        if not rows:
            return 'not_applicable', None, '', '正文章节无有效汉字统计'
        dash_vals = [r.get('punct_per_1000', {}).get('——', 0.0) for r in rows]
        ell_vals = [r.get('punct_per_1000', {}).get('……', 0.0) for r in rows]
        obs = {
            'chapters': len(rows),
            'dash_per_1000_median': round(st.median(dash_vals), 2),
            'dash_per_1000_max': max(dash_vals),
            'ellipsis_per_1000_median': round(st.median(ell_vals), 2),
            'ellipsis_per_1000_max': max(ell_vals),
        }
        summary = (f"破折号/千字 中位 {obs['dash_per_1000_median']}（最大 {obs['dash_per_1000_max']}）；"
                   f"省略号/千字 中位 {obs['ellipsis_per_1000_median']}（最大 {obs['ellipsis_per_1000_max']}）")
        return 'collected', obs, summary, ''

    if tool_name == 'ai_tell_probe.py':
        rep = _get_ai_tell_report(book, cache)
        if rep is None:
            return 'unavailable', None, '', '找不到 ai_tell_probe.py'
        if not rep or not rep.get('results'):
            return 'not_applicable', None, '', '没有足够汉字章可供 AI 味探针统计'
        totals = rep['totals']
        worst = max(rep['results'], key=lambda r: r.get('slop_adverb_per_10k', 0.0))
        obs = {
            'chapters': totals['chapters'],
            'chars': totals['chars'],
            'slop_adverb_per_10k': totals['slop_adverb_per_10k'],
            'body_part_per_10k': totals['body_part_per_10k'],
            'vague_simile_per_10k': totals['vague_simile_per_10k'],
            'sensory_inward_per_10k': totals['sensory_inward_per_10k'],
            'dash_per_10k': totals['dash_per_10k'],
            'sentence_len_sd': totals['sentence_len_sd'],
            'worst_slop_chapter': {'file': worst['file'], 'value': worst['slop_adverb_per_10k']},
        }
        summary = (f"AI 副词 {obs['slop_adverb_per_10k']}/万字（最高 {worst['file']}={worst['slop_adverb_per_10k']}）· "
                   f"身体局部 {obs['body_part_per_10k']}/万字 · 模糊比喻 {obs['vague_simile_per_10k']}/万字 · "
                   f"句长SD {obs['sentence_len_sd']}")
        return 'collected', obs, summary, ''

    if tool_name == 'commercial_tension_probe.py' and cid == 'verbatim_repeat':
        rep = _get_commercial_report(book, cache)
        if rep is None:
            return 'unavailable', None, '', '找不到 commercial_tension_probe.py'
        ch_rows = rep.get('chapters') or []
        adj_hits = []
        adj_blk = []
        for ch in ch_rows:
            pq = ch.get('prose_quality') or {}
            hits = pq.get('adjacent_repeat_hits') or []
            blk = pq.get('adjacent_repeat_blocking') or []
            if hits:
                adj_hits.append({'file': ch.get('file'), 'hits': hits[:3]})
            if blk:
                adj_blk.append({'file': ch.get('file'), 'hits': blk[:3]})
        cross = rep.get('trope_repeat_warnings') or []
        obs = {
            'chapters': rep.get('total_chapters', len(ch_rows)),
            'adjacent_repeat_chapters': len(adj_hits),
            'adjacent_repeat_blocking_chapters': len(adj_blk),
            'cross_chapter_repeats': len(cross),
            'samples': adj_hits[:3],
            'cross_samples': cross[:3],
        }
        summary = f"章内近距复述命中 {len(adj_hits)} 章（阻断级 {len(adj_blk)}）· 跨章套路复读 {len(cross)} 处"
        return 'collected', obs, summary, ''

    if tool_name == 'commercial_tension_probe.py':
        rep = _get_commercial_report(book, cache)
        if rep is None:
            return 'unavailable', None, '', '找不到 commercial_tension_probe.py'
        obs = {
            'chapters': rep.get('total_chapters', 0),
            'blocking_count': rep.get('blocking_count', 0),
            'prose_blocking_count': rep.get('prose_blocking_count', 0),
            'cliffhanger_miss_chapters': rep.get('cliffhanger_miss_chapters') or [],
            'cliffhanger_miss_rate': rep.get('cliffhanger_miss_rate', 0.0),
            'advisory_count': len(rep.get('advisory_reasons') or []),
            'sample_blocking': (rep.get('blocking') or [])[:3],
        }
        miss_n = len(obs['cliffhanger_miss_chapters'])
        summary = (f"阻断信号 {obs['blocking_count']} 条 · 提示 {obs['advisory_count']} 条 · "
                   f"缺章末悬念 {miss_n}/{obs['chapters']} 章")
        return 'collected', obs, summary, ''

    if tool_name == 'clarity_org_probe.py' and cid == 'bare_narration':
        rows = _get_clarity_org_rows(book, cache)
        if rows is None:
            return 'unavailable', None, '', '找不到 clarity_org_probe.py'
        if not rows:
            return 'not_applicable', None, '', '正文章节无有效统计'
        worst = max(rows, key=lambda r: r.get('action_chain_max', 0))
        chains = worst.get('action_chains') or []
        excerpt = chains[0].get('excerpt', '') if chains else ''
        obs = {
            'chapters': len(rows),
            'action_chain_max': worst.get('action_chain_max', 0),
            'worst_file': worst.get('file', ''),
            'excerpt': excerpt,
        }
        summary = f"最长连续纯叙述句链 {obs['action_chain_max']} 句（{obs['worst_file']}）"
        return 'collected', obs, summary, ''

    if tool_name == 'clarity_org_probe.py':
        rows = _get_clarity_org_rows(book, cache)
        if rows is None:
            return 'unavailable', None, '', '找不到 clarity_org_probe.py'
        if not rows:
            return 'not_applicable', None, '', '正文章节无有效统计'
        c_vals = [r.get('causal_per_1000', 0.0) for r in rows]
        worst_top = max(rows, key=lambda r: r.get('causal_top_share', 0.0))
        obs = {
            'chapters': len(rows),
            'causal_per_1000_min': min(c_vals),
            'causal_per_1000_median': round(st.median(c_vals), 2),
            'causal_per_1000_max': max(c_vals),
            'worst_top_file': worst_top.get('file', ''),
            'worst_top_word': worst_top.get('causal_top_word', ''),
            'worst_top_share': worst_top.get('causal_top_share', 0.0),
        }
        summary = (f"因果密度/千字 {obs['causal_per_1000_min']}–{obs['causal_per_1000_max']}（中位 {obs['causal_per_1000_median']}）；"
                   f"最高单因果词「{obs['worst_top_word'] or '-'}」占 {obs['worst_top_share']:.0%}（{obs['worst_top_file']}）")
        return 'collected', obs, summary, ''

    if tool_name == 'mood_probe.py':
        mod = _load_tool_module('mood_probe.py', cache)
        if mod is None:
            return 'unavailable', None, '', '找不到 mood_probe.py'
        rep = mod.probe_chapter(_body_scan_dir(book))
        if not rep or not rep.get('results'):
            return 'not_applicable', None, '', '正文章节无有效情绪统计'
        t = rep['totals']
        ch_pcts = [r['emotion_intensity_percent'] for r in rep['results']]
        avg_pct = t.get('avg_emotion_pct', 0.0)
        obs = {
            'chapters': t.get('chapters', len(ch_pcts)),
            'avg_emotion_pct': avg_pct,
            'avg_emotion_ratio': round(avg_pct / 100.0, 3),
            'min_chapter_pct': min(ch_pcts),
            'max_chapter_pct': max(ch_pcts),
            'avg_tail_burst': t.get('avg_tail_burst', 0.0),
            'avg_rhetorical_per_chap': t.get('avg_rhetorical_per_chap', 0.0),
        }
        summary = f"全书对话情绪比例 {avg_pct:.1f}%（合 {obs['avg_emotion_ratio']:.3f}，各章 {obs['min_chapter_pct']:.1f}%–{obs['max_chapter_pct']:.1f}%）"
        return 'collected', obs, summary, ''

    if tool_name == 'craft_probe.py':
        rows = _get_craft_rows(book, cache)
        if rows is None:
            return 'unavailable', None, '', '找不到 craft_probe.py'
        if not rows:
            return 'not_applicable', None, '', '正文章节无有效统计'
        ab = [r['action_beat_per_1000'] for r in rows]
        psy = [r['psych_tell_per_1000'] for r in rows]
        obs = {
            'chapters': len(rows),
            'action_beat_min': min(ab),
            'action_beat_median': round(st.median(ab), 2),
            'action_beat_max': max(ab),
            'psych_tell_median': round(st.median(psy), 2),
        }
        summary = (f"动作节拍 {obs['action_beat_min']}–{obs['action_beat_max']}/万字（中位 {obs['action_beat_median']}）· "
                   f"心理直述中位 {obs['psych_tell_median']}/万字")
        return 'collected', obs, summary, ''

    if tool_name == 'qimao_check.py':
        mod = _load_tool_module('qimao_check.py', cache)
        if mod is None:
            return 'unavailable', None, '', '找不到 qimao_check.py'
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = mod.check(book)
        txt = buf.getvalue()
        q10b = ''
        for line in txt.splitlines():
            if 'Q10b-ai-cliche-slop' in line:
                q10b = line.strip()
        obs = {'returncode': rc, 'q10b_line': q10b}
        return 'collected', obs, (q10b or f'qimao_check rc={rc}'), ''

    if _locate_tool(tool_name) is None:
        return 'unavailable', None, '', f'未找到工具 {tool_name}'
    return 'not_applicable', None, '', f'暂无 {tool_name}（{cid}）自动实测适配器'


def run_checks_for_book(book, checks):
    """对给定书，尽量取到每个检查项的实测值。

    **只调用只读工具**；任何工具缺失、不适用或异常都如实记录，
    不中断、也不把失败伪装成通过或编造数值。
    """
    results = []
    seen = set()
    cache = {}
    for chk in checks:
        cid = chk.get('check_id') or chk.get('id')
        if cid in seen:
            continue
        seen.add(cid)
        row = dict(chk)
        row['observed'] = None
        row['summary'] = ''
        row['status'] = 'not_collected'
        row['reason'] = ''
        tool_name = chk.get('tool') or ''
        try:
            status, observed, summary, reason = _eval_single_check(book, cid, tool_name, cache)
            row['status'] = status
            row['observed'] = observed
            row['summary'] = summary
            row['reason'] = reason
        except Exception as exc:
            row['status'] = 'failed'
            row['reason'] = f'{type(exc).__name__}: {exc}'
        results.append(row)
    return results


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print('SELFTEST FAIL：' + msg)
            ok = False

    # ① playbook 必须可读
    try:
        pb = load_playbook()
    except FileNotFoundError as exc:
        print('SELFTEST FAIL：%s' % exc)
        return 1
    c(bool(pb.get('outcomes')), 'playbook 应至少收录一条拒稿')

    # ② 每条都必须有逐字原话与分解
    for e in pb['outcomes']:
        c(bool(e.get('editor_reason_verbatim')),
          '《%s》缺 editor_reason_verbatim' % e.get('work'))
        c(bool(e.get('decomposed')),
          '《%s》缺 decomposed' % e.get('work'))

    # ③ 原话必须与台账逐字一致
    probs = verify_against_outcomes(pb)
    errs = [p for p in probs if p['level'] == 'error']
    c(not errs, '原话核对失败：%s' % errs)

    # ④ 「不可分解」的条目必须老实留空 checks，不许硬套
    for e in pb['outcomes']:
        for g in e.get('decomposed') or []:
            if g.get('layer') == '不可分解':
                c(not g.get('checks'),
                  '《%s》的「%s」标为不可分解却带了 checks'
                  % (e.get('work'), g.get('phrase')))

    # ⑤ 展开出的检查项都要有出处，且列出的 .py 工具确实存在于本地
    rows = collect_checks(pb)
    c(bool(rows), '应能展开出检查项')
    for r in rows:
        c(bool(r.get('tool')), '检查项 %s 缺 tool' % r.get('check_id'))
        c(bool(r.get('locate')), '检查项 %s 缺 locate（不可定位就没用）' % r.get('check_id'))
        c(bool(_locate_tool(r.get('tool'))),
          '检查项 %s 指向的工具不存在：%s' % (r.get('check_id'), r.get('tool')))

    # ⑥ run_checks_for_book 对不存在的工具必须如实标 unavailable，不能伪装通过
    fb = run_checks_for_book(HERE, [{'check_id': 'fake_chk', 'tool': 'no_such_tool.py'}])
    c(len(fb) == 1 and fb[0]['status'] == 'unavailable' and fb[0]['observed'] is None,
      f'缺失工具应如实标 unavailable，实际 {fb}')

    if ok:
        print('SELFTEST PASS：playbook 可读、原话与台账一致、'
              '不可分解项不硬套、检查项均带真实存在工具与定位')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--book')
    ap.add_argument('--json')
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()

    try:
        pb = load_playbook()
    except FileNotFoundError as exc:
        print(str(exc))
        return 2

    problems = verify_against_outcomes(pb)
    errs = [p for p in problems if p['level'] == 'error']

    if a.list:
        print('=== 已收录的真实拒稿（%d 条）===' % len(pb.get('outcomes') or []))
        for e in pb.get('outcomes') or []:
            print()
            print('  《%s》 %s  %s' % (e.get('work'), e.get('platform'), e.get('date')))
            print('    编辑原话：%s' % e.get('editor_reason_verbatim'))
            for g in e.get('decomposed') or []:
                n = len(g.get('checks') or [])
                print('    · %s → %s（%d 项检查）' % (
                    g.get('phrase'), g.get('layer'), n))
        if errs:
            print()
            print('  ⚠ 原话核对有 %d 处问题：' % len(errs))
            for p in errs:
                print('    %s' % p['message'])
        return 0

    if not a.book:
        ap.error('需要 --book，或用 --list 只看已收录的拒稿')

    if not os.path.isdir(a.book):
        print('书目目录不存在：%s' % a.book)
        return 1

    book_name = os.path.basename(os.path.normpath(a.book))
    print('=== 历史拒稿理由 → 检查清单（只读，不判定）===')
    print('  书：%s' % book_name)
    print()
    print('  %s' % ADVISORY_BANNER)
    if errs:
        print()
        print('  ⚠ playbook 与台账有 %d 处不一致，先修数据再看结论：' % len(errs))
        for p in errs:
            print('    %s' % p['message'])

    checks = collect_checks(pb)
    observed_checks = run_checks_for_book(a.book, checks)
    print()
    print('=== 全部检查项（%d 条，按拒稿出处分组）===' % len(checks))
    by_work = {}
    for r in checks:
        by_work.setdefault(r['work'], []).append(r)
    for work, rows in by_work.items():
        print()
        print('  《%s》被拒理由分解：' % work)
        for r in rows:
            star = ' [高优先]' if r.get('priority') else ''
            print('    · %-16s %s' % (r['check_id'], r['what']))
            print('        工具：%s' % r['tool'])
            print('        定位：%s%s' % (r['locate'], star))
            if r.get('note'):
                print('        备注：%s' % r['note'])

    print()
    print('=== 本书实测观察值（%d 项去重；只定位，不设达标线）===' % len(observed_checks))
    for r in observed_checks:
        st_lbl = {'collected': '实测', 'not_applicable': '不适用',
                  'unavailable': '缺工具', 'failed': '异常'}.get(r['status'], r['status'])
        msg = r['summary'] if r['status'] == 'collected' else (r['reason'] or '未能取到')
        print('  · %-18s [%s] %s' % (r['check_id'], st_lbl, msg))
        obs = r.get('observed') or {}
        if isinstance(obs, dict):
            if obs.get('explain'):
                ex0 = obs['explain'][0]
                cb = ex0.get('chapter_b') or {}
                if cb:
                    print('      漂移定位 %s(%s): 后章第%s段 「%s」' % (
                        ex0.get('dim'), ex0.get('direction', ''), cb.get('para_index'), cb.get('excerpt', '')))
            elif obs.get('excerpt'):
                print('      纯叙述摘录（%s）: 「%s」' % (obs.get('worst_file', ''), obs['excerpt']))

    print()
    print('=== 本书可直接跑的工具 ===')
    tools = sorted({r['tool'] for r in checks if r.get('tool', '').endswith('.py')})
    for t in tools:
        found = []
        if os.path.isfile(os.path.join(HERE, t)):
            found.append('tools')
        if os.path.isfile(os.path.join(_wb_scripts_dir(), t)):
            found.append('workbench/scripts')
        state = ('存在（%s）' % '、'.join(found)) if found else '**两处都未找到**'
        print('  %-32s %s' % (t, state))

    print()
    print('=== 边界 ===')
    print('  本清单只回答「编辑那句话涉及哪一层、哪个工具能给出可核对的值」。')
    print('  它**不**回答「改到多少分就能签约」——那个数不存在，')
    print('  因为七猫不公开未签约作品，本地无法建立负类样本。')
    print('  原话是编辑的；分解与备注是本仓库的归纳，两者不可混为一谈。')

    if a.json:
        payload = {
            'tool': 'rejection_map.py',
            'version': 2,
            'book': book_name,
            'advisory_banner': ADVISORY_BANNER,
            'playbook_problems': problems,
            'checks': checks,
            'observed_checks': observed_checks,
            'boundary': '只读、不判定、不预测签约',
        }
        with io.open(a.json, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        print('\n[written] %s' % a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
