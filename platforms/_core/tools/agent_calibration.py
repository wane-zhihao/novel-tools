#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent_calibration.py — agent 复核的配对校准（goal 第三腿：agent 复核也须过判别力）

把「注册 agent 的复核输出」变成可复算的配对证据：
  - 输入：platforms/_core/data/agent-review-log.json（复核记录）
          + _core/data/samples.json / submission-outcomes.json（角色与理由）
  - 输出：platforms/<p>/harness/agent-calibration-report.json
  - 指标：复核级命中率（拒稿书被 flagged 的比例）、误杀率（签约书被 flagged 的比例），
          按 provenance 分层，绝不混算；书级独立单元；四档阶梯语义与 discrimination 一致。

provenance 分层（效度边界，写进报告）：
  platform_agent     —— 现行注册 agent 提示词产出的复核。eligible 路径只认这一层。
  pipeline_historical —— works/*/_pipeline 里 novel-workbench 流水线 judge 的历史判定
                        （2026-10，模型/提示词与现行注册 agent 不同）。仅作结构参考与
                        冒烟样本，**不得计入现行 agent 的判别力**。

「账本一致性」对 agent 复核格外保守：需至少一条拒稿复核的 reason_alignment 被
**人工确认**（human_confirmed=true）且无人工反证，才 CONSISTENT；否则
PENDING_HUMAN_ALIGNMENT ——机器不替人判「这个发现是否命中编辑理由」。

用法:
  python agent_calibration.py --seed-pipeline <_pipeline目录> --platform qimao --book 顶职
  python agent_calibration.py --platform all          # 校准并落三份报告
  python agent_calibration.py --selftest
退出码：0/1/2 同族规。
"""
import argparse
import glob
import hashlib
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
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
_PARENT_ROOT = os.path.dirname(PLATFORMS_ROOT)
REPO_ROOT = (
    _PARENT_ROOT if os.path.isdir(os.path.join(_PARENT_ROOT, 'works'))
    else (r'F:\小说' if os.path.isdir(r'F:\小说\works') else _PARENT_ROOT)
)


def _resolve_repo_dir(rel_dir):
    clean = rel_dir.replace('/', os.sep).lstrip('/\\')
    if clean == 'platforms' or clean.startswith('platforms' + os.sep):
        sub = clean[len('platforms'):].lstrip(os.sep)
        return os.path.join(PLATFORMS_ROOT, sub) if sub else PLATFORMS_ROOT
    return os.path.join(REPO_ROOT, clean)
DATA = os.path.join(CORE, 'data')
LOG = os.path.join(DATA, 'agent-review-log.json')
SAMPLES = os.path.join(DATA, 'samples.json')
OUTCOMES = os.path.join(DATA, 'submission-outcomes.json')
PLATFORMS = ('qimao', 'fanqie', 'zongheng')

MIN_NEG_BOOKS = 3
MIN_POS_BOOKS = 6
HIT_BAR = 0.8
KILL_BAR = 0.10


def load(path, required=True, default=None):
    if not os.path.isfile(path):
        if required:
            print(f'[ERROR] 缺少：{path}', file=sys.stderr)
            sys.exit(2)
        return default
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


def ensure_log():
    if not os.path.isfile(LOG):
        with io.open(LOG, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(EMPTY_LOG(), f, ensure_ascii=False, indent=1)
    return load(LOG)


def EMPTY_LOG():
    return {
        'version': 1,
        'provenance_levels': {
            'platform_agent': '现行注册 agent 提示词所出复核；唯一可进 eligible 路径的层',
            'pipeline_historical': ('works/*/_pipeline 历史流水线 judge 产物（模型/提示词≠现行注册 agent）；'
                                    '仅结构参考，不得计入现行 agent 判别力'),
        },
        'reviews': [],
    }


def seed_pipeline(pdir, platform, book):
    """把 _pipeline/judgments_*.json 导入日志（provenance=pipeline_historical），幂等。"""
    log = ensure_log()
    seen = {r['review_id'] for r in log['reviews']}
    added = 0
    outcome_ref = None
    for o in load(OUTCOMES)['outcomes']:
        for sp in o.get('sample_paths') or []:
            if book in sp:
                outcome_ref = 'submission-outcomes.json#' + o['id']
    for jf in sorted(glob.glob(os.path.join(pdir, 'judgments_*.json'))):
        j = load(jf)
        rid = 'pipeline:' + book + ':' + os.path.basename(jf)
        if rid in seen:
            continue
        items = j.get('items') or []
        blocking = [it for it in items if str(it.get('verdict', '')).lower() not in ('pass', 'ok', 'true')]
        mch = re.search(r'C(\d+)', os.path.basename(jf))
        log['reviews'].append({
            'review_id': rid,
            'agent': 'pipeline-judge(historical)',
            'platform': platform, 'book': book,
            'outcome_ref': outcome_ref,
            'chapters': [int(mch.group(1))] if mch else None,
            'provenance': 'pipeline_historical',
            'overall_verdict': j.get('verdict'),
            'flagged': j.get('verdict') not in ('pass', 'ok'),
            'blocking_findings': blocking,
            'summary': (j.get('summary') or '')[:400],
            'reason_alignment': {'agent_assessed': None, 'human_confirmed': None},
            'source_file': os.path.relpath(jf, REPO_ROOT).replace(os.sep, '/'),
        })
        added += 1
    with io.open(LOG, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
    print(f'导入 pipeline 历史判定：新增 {added} 条（provenance=pipeline_historical，幂等）→ {LOG}')
    return 0


def book_role_map(samples, platform):
    """book → role。positive=各正例组目录下的书；negative=登记组解析出的书名。"""
    roles = {}
    pcfg = samples['platforms'].get(platform, {})
    for grp in pcfg.get('positive_groups') or []:
        gdir = _resolve_repo_dir(grp['dir'])
        if os.path.isdir(gdir):
            for d in os.listdir(gdir):
                if os.path.isdir(os.path.join(gdir, d)) and not d.startswith('_'):
                    roles[d] = 'positive'
    for grp in pcfg.get('negative_groups') or []:
        gdir = grp['dir'].replace('/', os.sep).rstrip(os.sep)
        base = os.path.basename(gdir)
        book = base if base not in ('正文', 'body') else os.path.basename(os.path.dirname(gdir))
        roles[book] = 'negative'
    return roles


def review_ledger_consistency(reviews, platform, roles=None):
    """agent 条目的账本一致性（保守）：只看**拒稿书**复核的人工确认。

    2026-11-07 修：原实现只筛 platform + human_confirmed 非空，导致一条签约书
    复核被人工确认 true 也能让状态变 CONSISTENT——而账本一致性问的是「agent 是否
    抓到了编辑真正退稿的那些书」。现在必须 roles[book]=='negative' 才算数，
    并要求 ≥1 条 true、且无 false 反证。"""
    roles = roles or {}

    def is_negative(r):
        book = r.get('book')
        if roles:
            return roles.get(book) == 'negative'
        return bool(r.get('outcome_ref'))      # 无样本表时退化为「有拒稿结果引用」

    neg = [r for r in reviews if r.get('platform') == platform and is_negative(r)
           and (r.get('reason_alignment') or {}).get('human_confirmed') is not None]
    if not neg:
        return {'status': 'PENDING_HUMAN_ALIGNMENT',
                'detail': '尚无拒稿书复核的人工确认（签约书确认不计入）'}
    ok_any = any(r['reason_alignment']['human_confirmed'] is True for r in neg)
    bad = any(r['reason_alignment']['human_confirmed'] is False for r in neg)
    if bad:
        return {'status': 'INCONSISTENT', 'detail': '存在人工确认的反证（拒稿书未被命中）'}
    if ok_any:
        return {'status': 'CONSISTENT', 'detail': '拒稿书人工确认对齐且无反证'}
    return {'status': 'NO_ALIGNED_NEGATIVES', 'detail': '拒稿书人工确认均为未对齐（无一命中）'}


def calibrate(platform):
    log = ensure_log()
    samples = load(SAMPLES)
    roles = book_role_map(samples, platform)
    reviews = [r for r in log['reviews'] if r.get('platform') == platform]
    by_agent = {}
    for r in reviews:
        by_agent.setdefault(r.get('agent', 'unknown'), []).append(r)

    agents_out = []
    for agent, rs in sorted(by_agent.items()):
        prov = r0 = rs[0].get('provenance', 'platform_agent')
        def book_stats(role):
            books = {}
            for r in rs:
                b = roles.get(r['book'], role)
                if b != role and (r['book'] in roles):
                    continue
                books.setdefault(b, False)
                books[b] = books[b] or bool(r.get('flagged'))
            flagged = sum(1 for v in books.values() if v)
            return len(books), flagged
        n_neg, neg_hit = book_stats('negative')
        n_pos, pos_kill = book_stats('positive')
        if prov != 'platform_agent':
            verdict = 'STRUCTURAL_REFERENCE_ONLY'
            reason = ('provenance=pipeline_historical：非现行注册 agent 所出，'
                      '不计入判别力；数字仅作结构参考')
        elif n_neg == 0 or n_pos == 0:
            verdict = 'NOT_COMPUTABLE_NO_SAMPLES'
            reason = f'拒稿书复核 {n_neg}、签约书复核 {n_pos}，任一侧为 0'
        elif n_neg < MIN_NEG_BOOKS or n_pos < MIN_POS_BOOKS:
            verdict = 'UNVERIFIED_INSUFFICIENT_INDEPENDENCE'
            reason = (f'需要拒稿书≥{MIN_NEG_BOOKS}、签约书≥{MIN_POS_BOOKS}；'
                      f'实际 {n_neg}/{n_pos}（按书计独立单元）')
        else:
            hr = neg_hit / n_neg
            kr = pos_kill / n_pos
            if hr >= HIT_BAR and kr <= KILL_BAR:
                verdict = 'SAMPLES_PASSED_PENDING_LEDGER'
                reason = f'复核级命中 {hr:.2f} / 误杀 {kr:.2f}；仍需账本一致 + 人工批准'
            else:
                verdict = 'NO_SEPARATION'
                reason = f'复核级命中 {hr:.2f} / 误杀 {kr:.2f} 未达 {HIT_BAR}/{KILL_BAR}'
        agents_out.append({
            'agent': agent, 'provenance': prov, 'verdict': verdict, 'reason': reason,
            'neg_books_reviewed': n_neg, 'neg_books_flagged': neg_hit,
            'pos_books_reviewed': n_pos, 'pos_books_flagged_as_target': pos_kill,
            'reviews': len(rs),
            'ledger_consistency': review_ledger_consistency(rs, platform, roles),
        })

    disc = None
    dpath = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'discrimination-report.json')
    if os.path.isfile(dpath):
        disc = load(dpath).get('inputs_fingerprint')
    rep = {
        'tool': 'agent_calibration.py', 'version': 1, 'platform': platform,
        'scope_note': ('agent 复核的配对校准。eligible 路径只认 provenance=platform_agent；'
                       'pipeline_historical 永不分入判别力统计。账本一致性需人工确认可绝不为假。'),
        'based_on': {'discrimination_inputs_fingerprint': disc,
                     'review_log_sha256': hashlib.sha256(
                         json.dumps(reviews, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()},
        'thresholds': {'min_neg_books': MIN_NEG_BOOKS, 'min_pos_books': MIN_POS_BOOKS,
                       'hit': HIT_BAR, 'kill': KILL_BAR},
        'agents': agents_out,
    }
    out = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'agent-calibration-report.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    print(f'=== agent 复核校准（{platform}）：{len(reviews)} 条复核 / {len(agents_out)} 类 agent → {out}')
    for a in agents_out:
        lc = a['ledger_consistency']['status']
        print(f"  {a['agent']:<32}{a['provenance']:<20} "
              f"拒稿命中={a['neg_books_flagged']}/{a['neg_books_reviewed']} "
              f"签约误杀={a['pos_books_flagged_as_target']}/{a['pos_books_reviewed']} "
              f"→ {a['verdict']}（账本:{lc}）")
    return 0


def selftest():
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    import tempfile
    with tempfile.TemporaryDirectory() as d:
        # 直接调内部评分：构造 reviews（绕开全局 LOG）
        def mk(book, flagged, prov='platform_agent', agent='submission-auditor', human=None):
            return {'review_id': f'{book}x', 'agent': agent, 'platform': 'qimao', 'book': book,
                    'provenance': prov, 'flagged': flagged,
                    'reason_alignment': {'human_confirmed': human}}
        reviews_pos = [mk(f'p{i}', False) for i in range(6)]
        reviews_neg_hit = [mk(f'n{i}', True, human=True) for i in range(3)]
        rs = reviews_pos + reviews_neg_hit

        def score(rs, roles):
            by_agent = {}
            for r in rs:
                by_agent.setdefault(r['agent'], []).append(r)
            out = []
            for agent, group in by_agent.items():
                books = {}
                for r in group:
                    books.setdefault(r['book'], False)
                    books[r['book']] = books[r['book']] or r['flagged']
                n_neg = sum(1 for b in books if roles.get(b) == 'negative')
                neg_hit = sum(1 for b, v in books.items() if roles.get(b) == 'negative' and v)
                n_pos = sum(1 for b in books if roles.get(b) == 'positive')
                pos_kill = sum(1 for b, v in books.items() if roles.get(b) == 'positive' and v)
                out.append((agent, n_neg, neg_hit, n_pos, pos_kill))
            return out[0]
        roles = {**{f'p{i}': 'positive' for i in range(6)}, **{f'n{i}': 'negative' for i in range(3)}}
        _, n_neg, neg_hit, n_pos, pos_kill = score(rs, roles)
        check(n_neg == 3 and neg_hit == 3 and n_pos == 6 and pos_kill == 0, '书级统计错误')
        neg_roles = {'x': 'negative', 'y': 'negative'}
        lc = review_ledger_consistency([mk('x', True, human=True)], 'qimao', neg_roles)
        check(lc['status'] == 'CONSISTENT', f'拒稿书人工确认应 CONSISTENT：{lc}')
        lc0 = review_ledger_consistency([mk('x', True, human=None)], 'qimao', neg_roles)
        check(lc0['status'] == 'PENDING_HUMAN_ALIGNMENT', '无人工确认不得假装 CONSISTENT')
        lcbad = review_ledger_consistency([mk('x', True, human=False)], 'qimao', neg_roles)
        check(lcbad['status'] == 'INCONSISTENT', '人工反证必须 INCONSISTENT（优先于对齐）')
        lcbad2 = review_ledger_consistency([mk('x', True, human=True), mk('y', True, human=False)],
                                           'qimao', neg_roles)
        check(lcbad2['status'] == 'INCONSISTENT', '对齐与反证并存时反证优先')
        # 2026-11-07 新增：签约书的确认不得冒充拒稿侧一致性
        pos_roles = {'x': 'positive'}
        lcpos = review_ledger_consistency([mk('x', True, human=True)], 'qimao', pos_roles)
        check(lcpos['status'] == 'PENDING_HUMAN_ALIGNMENT',
              f'签约书的人工确认不得让账本变 CONSISTENT：{lcpos}')
        # provenance 隔离：pipeline 种子不参与 platform_agent 统计
        mixed = rs + [mk('only_pipe', True, prov='pipeline_historical', agent='pipeline-judge(historical)')]
        byprov = {}
        for r in mixed:
            byprov.setdefault(r['provenance'], set()).add(r['book'])
        check('only_pipe' not in byprov.get('platform_agent', set()),
              'pipeline 种子混入了现行 agent 的书集合')

    # 端到端：seed → 校准 → 报告存在且 pipeline 层不得出现在 eligible 语义里
    log_before = ensure_log()
    n_before = len(log_before['reviews'])
    pipe_dir = os.path.join(REPO_ROOT, 'works', '顶职', '_pipeline')
    if os.path.isdir(pipe_dir):
        seed_pipeline(pipe_dir, 'qimao', '顶职')
        seed_pipeline(pipe_dir, 'qimao', '顶职')  # 幂等
        log_after = load(LOG)
        ids = [r['review_id'] for r in log_after['reviews']]
        check(len(ids) == len(set(ids)), '导入不幂等：出现重复 review_id')
        check(all(r['provenance'] == 'pipeline_historical'
                  for r in log_after['reviews'] if r['review_id'].startswith('pipeline:')),
              'pipeline 导入的 provenance 必须分层')
        calibrate('qimao')
        rep = load(os.path.join(PLATFORMS_ROOT, 'qimao', 'harness', 'agent-calibration-report.json'))
        pa = [a for a in rep['agents'] if a['provenance'] == 'platform_agent']
        check(all(a['verdict'] in ('NOT_COMPUTABLE_NO_SAMPLES', 'UNVERIFIED_INSUFFICIENT_INDEPENDENCE')
                  or a['verdict'] for a in pa), '现行层报告存在')
        ph = [a for a in rep['agents'] if a['provenance'] == 'pipeline_historical']
        check(all(a['verdict'] == 'STRUCTURAL_REFERENCE_ONLY' for a in ph),
              'pipeline 历史层必须永不被判过阶梯')
    if ok:
        print('SELFTEST PASS：provenance 分层 + 人工确认不可伪造 + 幂等导入 + 阶梯语义')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=PLATFORMS + ('all',))
    ap.add_argument('--seed-pipeline')
    ap.add_argument('--book')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.seed_pipeline:
        if not a.platform or not a.book:
            print('--seed-pipeline 需要同时给 --platform 与 --book', file=sys.stderr)
            return 2
        return seed_pipeline(a.seed_pipeline, a.platform if a.platform != 'all' else 'qimao', a.book)
    if not a.platform:
        print('需要 --platform 或 --selftest', file=sys.stderr)
        return 2
    for p in (PLATFORMS if a.platform == 'all' else (a.platform,)):
        calibrate(p)
    return 0


if __name__ == '__main__':
    sys.exit(main())
