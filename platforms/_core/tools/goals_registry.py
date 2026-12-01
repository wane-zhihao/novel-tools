#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""goals_registry.py — 「已验证目标」注册表：把「空集/内部标准」变成机器派生事实

goal 条款：未通过判别力验证的指标永远只作定位线索、不得进入改稿目标；
agents/skills/workflow 的产出以「已验证模型判接近签约稿」为内部标准。
两者都需要一个**唯一事实源**：本脚本把三平台的 discrimination-report、
criteria-calibration-report、（Phase 2 起）agent-calibration 报告 + 投稿账本
+ 人工批准文件，纯函数式地派生成 `data/goals-registry.json`。

规则（写进测试锁死）：
  - `approved_by_human` 只从人工维护的 `goals-approvals.json` 复制；本脚本永不写入、永不置真。
  - eligible 判定式（全绿才真）：
      gate/probe：verdict == SAMPLES_PASSED_PENDING_LEDGER ∧ lobo.status == OK
                  ∧ outer_hit_rate ≥ 0.7 ∧ outer_false_kill_rate ≤ 0.2
                  ∧ ledger_consistency == CONSISTENT ∧ approved_by_human
      criterion(external_norm)：status == EXTERNAL_NORM_PENDING_DISCRIMINATION（必要符合率达标）
                  ∧ ledger_consistency == CONSISTENT ∧ approved_by_human
      agent_review：agent-calibration 过同构阶梯 ∧ ledger_consistency == CONSISTENT ∧ approved_by_human
  - hard_format 标准不进注册表（它们是投稿包规范，不是改稿目标）。
  - 降级是确定的：approvals 中存在、但当前判定式不通过的条目 ⇒ eligible=false
    且写入 demotions（含原因）；晋级永远需要人工先批准。
  - 纯函数：同一批输入文件 ⇒ 逐字节一致（无时钟字段；provenance 用各报告的
    inputs_fingerprint + 报告文件自身 sha256）。

用法:
  python goals_registry.py            # 生成 data/goals-registry.json
  python goals_registry.py --selftest
退出码：0 正常；1 自检失败；2 输入缺失/损坏。
"""
import argparse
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
DATA = os.path.join(CORE, 'data')
APPROVALS = os.path.join(DATA, 'goals-approvals.json')
OUT = os.path.join(DATA, 'goals-registry.json')
PLATFORMS = ('qimao', 'fanqie', 'zongheng')

# 2026-11-09 修：这里原为 0.8/0.10，与 discrimination.py 预注册的 0.7/0.2 不一致。
# 同一个门槛写在两处且值不同，后果是「discrimination 判 SAMPLES_PASSED 的指标，
# 注册表用更严的旧值判不过」——判定阶梯与文档表述不一致（goal 明令禁止）。
# 以 discrimination.py 的预注册值为唯一事实源（该值在看数之前写定）。
OUTER_HIT_BAR = 0.7
OUTER_KILL_BAR = 0.2
BOOK_FLAG_THRESHOLD = 0.5   # 书级：≥50% 章节被 flag 记为该书命中


def sha256_file(path):
    if not os.path.isfile(path):
        return None
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def load_json(path, required=True):
    if not os.path.isfile(path):
        if required:
            print(f'[ERROR] 缺少输入文件：{path}', file=sys.stderr)
            sys.exit(2)
        return None
    with io.open(path, encoding='utf-8') as f:
        return json.load(f)


def negative_books(samples_cfg, platform, outcomes):
    """平台拒稿组的 {book: outcome_id}；book 名与 discrimination 的 chapter_values 对齐。"""
    out_ref = {}
    for grp in (samples_cfg.get('platforms', {}).get(platform, {}).get('negative_groups') or []):
        gdir = grp['dir'].replace('/', os.sep).rstrip(os.sep)
        base = os.path.basename(gdir)
        book = base
        if base in ('正文', 'body'):
            book = os.path.basename(os.path.dirname(gdir))
        ref = grp.get('outcome_ref') or ''
        oid = ref.split('#', 1)[1] if '#' in ref else None
        out_ref[book] = oid
    return out_ref


def flag_rate(chapters, direction, threshold):
    if not chapters or threshold is None:
        return None
    if direction == 'neg_lower':
        f = sum(1 for x in chapters if x < threshold)
    else:
        f = sum(1 for x in chapters if x > threshold)
    return f / len(chapters)


def metric_consistency(rep, platform, neg_books_map):
    """用报告自带的 strict_point + 逐章值，算拒稿书本在候选操作点下的账本一致性。

    2026-11-08 修：原实现无视操作点是否合法（fpr 0.45 的阈值也照用），
    导致「没有可用操作点」的指标反而被记为 INCONSISTENT，与 verdict 冲突。
    现在：操作点必须本身满足 FPR(95%上界) 门槛，否则记 NO_VALID_OPERATING_POINT。

    2026-11-09 修：判定时若同框子集是有效结果，账本也必须用**同框操作点**。
    原先这里读全样本 strict_point，而 verdict/LOBO 读同框；两者口径不同，
    会出现「用同框判晋级、却用全样本阈值算账本」的错配。
    """
    results = {}
    for m in rep.get('metrics', []):
        eff = m.get('same_frame_subset') or m
        sw = eff.get('threshold_candidates') or {}
        pt = sw.get('strict_point')
        direction = sw.get('direction')
        key = m['metric']
        if not pt or pt.get('fpr_upper95', pt.get('fpr', 1.0)) > 0.25:
            results[key] = {'status': 'NO_VALID_OPERATING_POINT', 'books_hit': 0,
                            'books_checked': 0,
                            'strict_point': pt, 'direction': direction}
            continue
        hits, misses = 0, 0
        # 账本一致性只对**真实投稿拒稿**样本计数（REJECTED_LEDGER）；
        # UNSIGNED_PUBLISHED 是另一语义，不得混进「账本回校」。
        for book in sorted({cv['book'] for cv in rep.get('chapter_values', [])
                            if cv['role'] == 'negative'
                            and cv.get('label', 'REJECTED_LEDGER') == 'REJECTED_LEDGER'}):
            chs = [cv['values'].get(key) for cv in rep['chapter_values']
                   if cv['role'] == 'negative' and cv['book'] == book
                   and cv.get('label', 'REJECTED_LEDGER') == 'REJECTED_LEDGER'
                   and cv['values'].get(key) is not None]
            rate = flag_rate(chs, direction, pt.get('threshold'))
            if rate is None:
                continue
            if rate >= BOOK_FLAG_THRESHOLD:
                hits += 1
            else:
                misses += 1
        total = hits + misses
        if not neg_books_map:
            results[key] = {'status': 'NO_NEGATIVES', 'books_hit': 0, 'books_checked': 0}
        elif total == 0:
            results[key] = {'status': 'NO_REJECTED_LEDGER_BOOKS', 'books_hit': 0, 'books_checked': 0}
        else:
            status = 'CONSISTENT' if misses == 0 and total >= 1 else 'INCONSISTENT'
            results[key] = {'status': status, 'books_hit': hits, 'books_checked': total,
                            'strict_point': pt, 'direction': direction,
                            'scope': 'REJECTED_LEDGER only'}
    return results


def criterion_consistency(crep, neg_books_map):
    res = {}
    neg_rows = [b for b in crep.get('books', []) if b['role'] == 'negative']
    for e in crep.get('criteria', []):
        cid = e['id']
        hits = misses = 0
        for b in neg_rows:
            for r in b['per_criterion']:
                if r['criterion'] == cid and 'compliant' in r:
                    if r['compliant'] is False:
                        hits += 1
                    else:
                        misses += 1
        if not neg_books_map:
            res[cid] = {'status': 'NO_NEGATIVES', 'books_hit': 0, 'books_checked': 0}
        elif hits + misses == 0:
            res[cid] = {'status': 'NOT_APPLICABLE', 'books_hit': 0, 'books_checked': 0}
        else:
            res[cid] = {'status': 'CONSISTENT' if misses == 0 else 'INCONSISTENT',
                        'books_hit': hits, 'books_checked': hits + misses}
    return res


def build(approvals_path=APPROVALS, out_path=OUT, dry=False):
    samples = load_json(os.path.join(DATA, 'samples.json'))
    outcomes = load_json(os.path.join(DATA, 'submission-outcomes.json'))
    approvals_doc = load_json(approvals_path, required=False) or {'approvals': {}}
    approvals = approvals_doc.get('approvals') or {}
    for a in approvals.values():
        if isinstance(a, dict) and a.get('approved') is True:
            pass  # 人工批准：只读，不改动

    entries, demotions = [], []
    based_on = {}
    for platform in PLATFORMS:
        dpath = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'discrimination-report.json')
        cpath = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'criteria-calibration-report.json')
        apath = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'agent-calibration-report.json')
        drep = load_json(dpath)
        crep = load_json(cpath, required=False)
        arep = load_json(apath, required=False) if os.path.isfile(apath) else None
        based_on[platform] = {
            'discrimination': {'sha256': sha256_file(dpath), 'inputs_fingerprint': drep.get('inputs_fingerprint')},
            'criteria': {'sha256': sha256_file(cpath),
                         'inputs_fingerprint': (crep or {}).get('inputs_fingerprint')} if crep else None,
            'agent_calibration': {'sha256': sha256_file(apath)} if arep else None,
        }
        neg_map = negative_books(samples, platform, outcomes)
        mcon = metric_consistency(drep, platform, neg_map)

        for m in drep.get('metrics', []):
            kind = 'gate' if m.get('kind') == 'gate' else 'probe'
            name = m.get('gate_id', '') + '/' + m['metric'] if kind == 'gate' else m['metric']
            rid = f'{platform}:{kind}:{name}'
            con = mcon.get(m['metric'], {'status': 'NO_NEGATIVES'})
            # 2026-11-09：有同框子集时，以**同框**结果为准。
            # 正例原先全部来自榜单（= 签约 + 热门），负例来自书库（多为冷门）；
            # 跨框比较分不清「签约」与「热门」。同框子集消除了这个混杂，
            # 它是更严的检验：全样本过、同框不过 ⇒ 测的是热度，不算数。
            eff = m
            frame_note = None
            if m.get('same_frame_subset'):
                eff = m['same_frame_subset']
                frame_note = eff.get('frame')
            lobo = eff.get('lobo') or {}
            approved = bool((approvals.get(rid) or {}).get('approved')) if isinstance(approvals.get(rid), dict) else bool(approvals.get(rid))
            blockers = []
            if eff.get('verdict') != 'SAMPLES_PASSED_PENDING_LEDGER':
                blockers.append(f"verdict={eff.get('verdict')}"
                                + ('（同框子集）' if frame_note else ''))
            if not (lobo.get('status') == 'OK'
                    and (lobo.get('outer_hit_rate') or 0) >= OUTER_HIT_BAR
                    and (lobo.get('outer_false_kill_rate') if lobo.get('outer_false_kill_rate') is not None else 1) <= OUTER_KILL_BAR):
                blockers.append(f"lobo={lobo.get('status')}")
            if con['status'] != 'CONSISTENT':
                blockers.append(f"ledger={con['status']}")
            if not approved:
                blockers.append('未获人工批准')
            eligible = not blockers
            if rid in approvals and approvals.get(rid) and not eligible:
                demotions.append({'id': rid, 'because': blockers, 'based_on_fingerprint': drep.get('inputs_fingerprint')})
            entries.append({
                'id': rid, 'platform': platform, 'class': kind,
                'name': m['metric'], 'gate_id': m.get('gate_id'),
                'source_report': f'platforms/{platform}/harness/discrimination-report.json',
                'verdict': eff.get('verdict'),
                'same_frame_applied': bool(frame_note),
                'same_frame': frame_note,
                'lobo': {'status': lobo.get('status'),
                         'outer_hit_rate': lobo.get('outer_hit_rate'),
                         'outer_false_kill_rate': lobo.get('outer_false_kill_rate')},
                'ledger_consistency': con,
                'approved_by_human': approved,
                'eligible': eligible,
                'blockers': blockers,
            })

        if crep:
            ccon = criterion_consistency(crep, neg_map)
            for e in crep.get('criteria', []):
                if e['class'] == 'hard_format':
                    continue  # 投稿包规范，不是改稿目标
                rid = f'{platform}:criterion:{e["id"]}'
                con = ccon.get(e['id'], {'status': 'NOT_APPLICABLE'})
                approved = bool((approvals.get(rid) or {}).get('approved')) if isinstance(approvals.get(rid), dict) else bool(approvals.get(rid))
                blockers = []
                if e['status'] == 'OBSERVATION_DOWNGRADED':
                    blockers.append(f"必要符合率 {e.get('necessity_compliance_pos')} < 0.80，已降级")
                elif e['status'] == 'MEASURED_ONLY':
                    blockers.append('无合规方向（编辑措辞为倾向建议）')
                elif e['status'] != 'EXTERNAL_NORM_PENDING_DISCRIMINATION':
                    blockers.append(f"status={e['status']}")
                if con['status'] != 'CONSISTENT':
                    blockers.append(f"ledger={con['status']}")
                if not approved:
                    blockers.append('未获人工批准')
                eligible = not blockers
                if rid in approvals and approvals.get(rid) and not eligible:
                    demotions.append({'id': rid, 'because': blockers,
                                      'based_on_fingerprint': crep.get('inputs_fingerprint')})
                entries.append({
                    'id': rid, 'platform': platform, 'class': 'criterion',
                    'name': e['id'],
                    'source_report': f'platforms/{platform}/harness/criteria-calibration-report.json',
                    'verdict': e['status'],
                    'necessity_compliance_pos': e.get('necessity_compliance_pos'),
                    'ledger_consistency': con,
                    'approved_by_human': approved,
                    'eligible': eligible,
                    'blockers': blockers,
                })

        if arep:
            for a in arep.get('agents', []):
                rid = f"{platform}:agent_review:{a['agent']}"
                approved = bool((approvals.get(rid) or {}).get('approved')) if isinstance(approvals.get(rid), dict) else bool(approvals.get(rid))
                blockers = []
                if a.get('verdict') != 'SAMPLES_PASSED_PENDING_LEDGER':
                    blockers.append(f"verdict={a.get('verdict')}")
                # 2026-11-07：provenance 硬条件——pipeline 历史判定永不可进 eligible 路径
                if a.get('provenance') != 'platform_agent':
                    blockers.append(f"provenance={a.get('provenance')}")
                lc = (a.get('ledger_consistency') or {}).get('status')
                if lc != 'CONSISTENT':
                    blockers.append(f'ledger={lc}')
                if not approved:
                    blockers.append('未获人工批准')
                entries.append({
                    'id': rid, 'platform': platform, 'class': 'agent_review', 'name': a['agent'],
                    'source_report': f'platforms/{platform}/harness/agent-calibration-report.json',
                    'verdict': a.get('verdict'),
                    'provenance': a.get('provenance'),   # 键名对齐 agent_calibration 报告
                    'ledger_consistency': a.get('ledger_consistency'),
                    'approved_by_human': approved,
                    'eligible': not blockers,
                    'blockers': blockers,
                })

    # **注册闸门指标，让 goal_guard 真正管住它**（2026-11-12 对抗评审 M4）
    #
    # 旧注册表 115 条里没有 emo_d / dlg——所以 goal_guard 报「新违规 0」
    # 是**定义性**的：守卫不认识这两个名字，拦不住「G1/G3 已达成」这类表述。
    # 现在按 `gate_ladder_audit.json` 的实际判定把它们注册进受管名称。
    ladder_path = os.path.join(DATA, 'gate-ladder-audit.json')
    if os.path.isfile(ladder_path):
        try:
            ladder = json.load(io.open(ladder_path, encoding='utf-8'))
        except (OSError, ValueError):
            ladder = None
        if ladder:
            for m in ladder.get('metrics', []):
                raw = m['metric']
                name = raw.split('（')[0].strip()     # 'emo_d（闸门主指标）' -> 'emo_d'
                entries.append({
                    'id': f'zongheng:probe:{name}',
                    'platform': 'zongheng',
                    'class': 'probe',
                    'name': name,
                    'gate_id': 'density-gate',
                    'source_report': 'platforms/_core/data/gate-ladder-audit.json',
                    'verdict': m['verdict_by_project_ladder'],
                    'same_frame_applied': False,
                    'same_frame': None,
                    'lobo': {'status': 'NOT_RUN', 'outer_hit_rate': None,
                             'outer_false_kill_rate': None},
                    'ledger_consistency': {'status': 'NO_NEGATIVES'},
                    'approved_by_human': False,
                    'eligible': False,
                    'blockers': [f"verdict={m['verdict_by_project_ladder']}",
                                 f"fpr_upper95={m['strict_point'].get('fpr_upper95')}"
                                 f"> 门槛{m['fpr_bar']}"],
                    'note': ('2026-11-12 对抗评审后补登记：该指标未过项目自己的'
                             '判别力阶梯，**不得**写成「已达成」。'),
                })

    eligible_ids = [e['id'] for e in entries if e['eligible']]
    registry = {
        'tool': 'goals_registry.py', 'version': 1,
        'scope_note': ('本表是「可进入改稿目标的指标/标准/复核项」的唯一事实源。'
                       'eligible 判定式见文件头 docstring；hard_format 投稿规范不在本表（它不是改稿目标）。'
                       '文档与 agent 提示词只允许引用本表，不允许各自硬编码「空集/未定义」。'),
        'based_on': based_on,
        'approvals_file': 'platforms/_core/data/goals-approvals.json（人工所有；脚本永不写入）',
        'contract_adjacent_definition': {
            'formula': '本表全部 eligible 项达标 + 人工语义复核',
            'eligible_count': len(eligible_ids),
            'state': 'DEFINED' if eligible_ids else 'UNDEFINED_EMPTY_SET（等待配对样本与验证；非「宽松」也非「靠感觉补」）',
        },
        'entries': entries,
        'demotions': demotions,
    }
    txt = json.dumps(registry, ensure_ascii=False, indent=1)
    if not dry:
        with io.open(out_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(txt)
    n = len(entries)
    print(f'注册表生成：{n} 条目，eligible={len(eligible_ids)}，demotions={len(demotions)}'
          + ('（dry-run 未落盘）' if dry else f' → {out_path}'))
    if not eligible_ids:
        print('  当前 eligible 集合为空 ⇒ 「接近签约稿」内部标准按定义处于未定义状态（这是事实，不是缺陷）。')
    return 0


def selftest():
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    import tempfile
    if not os.path.isfile(APPROVALS):
        check(False, f'缺少人工批准文件：{APPROVALS}')
    with tempfile.TemporaryDirectory() as d:
        out1, out2 = (os.path.join(d, f'r{i}.json') for i in (1, 2))
        check(build(out_path=out1) == 0, '首次生成应 rc=0')
        check(build(out_path=out2) == 0, '二次生成应 rc=0')
        b1, b2 = open(out1, 'rb').read(), open(out2, 'rb').read()
        check(b1 == b2, '注册表两次生成逐字节不一致（纯函数承诺被破坏）')
        reg = json.loads(b1.decode('utf-8'))
        check(len(reg['entries']) > 0, '注册表为空——三份报告至少之一缺失')
        check(not any('generated_at' in json.dumps(e) for e in reg['entries']),
              '注册表条目不得含时钟字段')
        # 当前现实：没有任何条目过阶梯 ⇒ eligible 必须全 false
        check(reg['contract_adjacent_definition']['eligible_count'] == 0,
              'eligible_count 应为 0（当前无指标过验证）')
        check(all(not e['eligible'] for e in reg['entries']),
              '存在未过全部关卡却 eligible=true 的条目')
        # 伪造人工批准（不存在的 id + 一个真实但未过阶梯的 id）⇒ 仍不得 eligible
        fake_ap = os.path.join(d, 'approvals.json')
        some_id = reg['entries'][0]['id']
        with io.open(fake_ap, 'w', encoding='utf-8') as f:
            json.dump({'approvals': {some_id: True, 'made:up:id': True}}, f)
        out3 = os.path.join(d, 'r3.json')
        check(build(approvals_path=fake_ap, out_path=out3) == 0, '带伪造批准应 rc=0')
        reg3 = json.load(io.open(out3, encoding='utf-8'))
        e3 = {e['id']: e for e in reg3['entries']}
        check(not e3[some_id]['eligible'], f'仅凭人工批准不得越过阶梯：{some_id} 仍应 false')
        check(any(dm['id'] == some_id for dm in reg3['demotions']),
              '被批准但关卡未过 ⇒ 应记录降级原因')
    if ok:
        print('SELFTEST PASS：纯函数确定性 + 晋级不越级 + 批准不可伪造关卡')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return build(dry=a.dry_run)


if __name__ == '__main__':
    sys.exit(main())
