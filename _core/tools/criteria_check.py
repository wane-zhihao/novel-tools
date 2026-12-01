#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""criteria_check.py — 编辑公开评判标准的量化审计器（criteria-library.json 的执行端）

三类知识分治（与库内 epistemic_classes 一致）：
  hard_format        引用即依据，可阻断投稿包（确定性检查）
  external_norm      编辑给了数字/明确特征：今天先量化「签约语料符合率」=必要性审计；
                     符合率 <80% ⇒ 自动降级 OBSERVATION（编辑口径在签约样本上不是必要条件）；
                     拒稿侧方向只是 n 台观察，未过 discrimination 不写合格线
  statistical_candidate  只报测量值与分布，输出禁止出现 PASS/FAIL

两种用法：
  python criteria_check.py --platform qimao                 # 校准审计（读 samples.json 配对样本）
      → platforms/<p>/harness/criteria-calibration-report.json（逐书测量值落盘，可手工复算）
  python criteria_check.py --manuscript <书目录> --platform qimao   # 投稿前逐条报告
  python criteria_check.py --selftest

退出码：0 正常 / 1 自检失败或稿件存在 hard_format BLOCK / 2 用法错误。
"""
import argparse
import glob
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
REPO_ROOT = os.path.dirname(PLATFORMS_ROOT)
LIB = os.path.join(CORE, 'data', 'criteria-library.json')
SAMPLES = os.path.join(CORE, 'data', 'samples.json')

NECESSITY_BAR = 0.80  # external_norm 签约语料符合率下限（低于 ⇒ 降级 OBSERVATION）


def _load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def chapter_files(book_dir):
    fs = sorted(glob.glob(os.path.join(book_dir, '*章*.md')))
    if not fs:
        fs = sorted(glob.glob(os.path.join(book_dir, '*.md')))
    op = _op
    return sorted(fs, key=op.chapter_sort_key)


def book_measure(book_dir):
    """对一本书（章节目录）算所有标准需要的测量值。"""
    op = _op
    gr = _gr
    st = _st
    files = chapter_files(book_dir)
    if not files:
        return None
    m = {'chapters': len(files)}
    total = 0
    max_para = 0
    paras_over_1000 = 0
    over50 = 0
    sent_n = 0
    first_event_char = None
    setup_preamble_ch1 = None
    psy_count = 0
    name_candidates = set()
    running_offset = 0
    for idx, fp in enumerate(files):
        raw, _enc = op.read_text(fp)
        body = op.strip_md(raw)
        c = op.cjk(body)
        total += c
        # 段落墙测量（C3）
        for p in body.splitlines():
            pc = op.cjk(p)
            if pc > max_para:
                max_para = pc
            if pc > 1000:
                paras_over_1000 += 1
        # 句长（C4）：按中文句末切，去引号后计字
        for s in st.SENT_SPLIT.split(body):
            if not s or not s.strip():
                continue
            sent = re.sub(r'[“”"「」]', '', s.strip())
            sc = op.cjk(sent)
            if sc == 0:
                continue
            sent_n += 1
            if sc > 50:
                over50 += 1
        # 心理词密度（C9，ch1–3）
        if idx < 3:
            org = _org_mod()
            psy_count += sum(body.count(w) for w in org.PSY)
        # 首个事件（C5）：全书 CONFLICT 句的汉字偏移
        if first_event_char is None:
            pos_local = 0
            for s in st.SENT_SPLIT.split(body):
                sc = op.cjk(s or '')
                if s and op.CONFLICT.search(s) and sc > 0:
                    first_event_char = running_offset + pos_local
                    break
                pos_local += sc
        # ch1 铺垫段（C6）：首个动作/冲突句之前的连续非动作/非冲突句汉字数
        if idx == 0:
            acc = 0
            for s in st.SENT_SPLIT.split(body):
                if not s or op.cjk(s) == 0:
                    continue
                if op.CONFLICT.search(s) or op.ACTION_VERB.search(s):
                    break
                acc += op.cjk(s)
            setup_preamble_ch1 = acc
            # 开篇人名候选（C8）
            for mm in op.AGENT_MARK.finditer(body[:500]):
                tok = mm.group('name')
                if tok[0] in _SURNAME and not any(ch in op.NAME_BAD_CHARS for ch in tok):
                    name_candidates.add(tok)
        running_offset += c
    m.update({
        'total_cjk': total,
        'max_paragraph_cjk': max_para,
        'paragraphs_over_1000': paras_over_1000,
        'over50_sentence_ratio': round(over50 / max(sent_n, 1), 3),
        'first_event_char': first_event_char,          # None=未检出
        'setup_preamble_ch1_chars': setup_preamble_ch1,
        'psy_per_1000_first3': None,
        'opening_name_candidates_ch1_500': len(name_candidates),
    })
    # C7：复用 opening_probe 的 ch1 判定
    od = _op.probe_dir(book_dir)
    if od and od['results']:
        ch1 = od['results'][0]
        e = ch1.get('opening_char_to_event')
        m['opening_event_char_ch1'] = None if e == -1 else e
    else:
        m['opening_event_char_ch1'] = None
    ch123 = sum(op.cjk(op.strip_md(op.read_text(f)[0])) for f in files[:3])
    m['psy_per_1000_first3'] = round(psy_count / max(ch123, 1) * 1000, 2)
    return m


_org_cache = {}


def _org_mod():
    if 'm' not in _org_cache:
        _org_cache['m'] = _load('clarity_org_probe')
    return _org_cache['m']


_op = None
_gr = None
_st = None
_SURNAME = set()


def init_modules():
    global _op, _gr, _st, _SURNAME
    if _op is not None:
        return
    _op = _load('opening_probe')
    _gr = _load('gate_runner')
    _st = _load('style_probe')
    _SURNAME = _org_mod().SURNAME


def crits_for(lib, platform):
    """本平台可用的标准。

    平台隔离：标准必须显式标注 platform 且与请求平台**完全相等**才启用；
    `platform` 为 null/缺失的标准不自动套用到任何平台（R1：不得跨平台借用编辑口径）。
    需要多平台共用时必须显式写 platform 列表（来源由人确认）。"""
    out = []
    for c in lib['criteria']:
        p = c.get('platform')
        if p == platform:
            out.append(c)
        elif isinstance(p, (list, tuple)) and platform in p:
            out.append(c)
    return out


def eval_criterion(c, m, book_label):
    """返回该书的逐条判定；statistical 类永不出 PASS/FAIL。"""
    cid = c['id']
    cls = c['class']
    out = {'criterion': cid, 'class': cls}
    if cls == 'statistical_candidate':
        if cid == 'C3-paragraph-wall':
            out['measured'] = {'max_paragraph_cjk': m['max_paragraph_cjk'],
                               'paragraphs_over_1000': m['paragraphs_over_1000']}
        elif cid == 'C8-many-names-opening':
            out['measured'] = {'opening_name_candidates_ch1_500': m['opening_name_candidates_ch1_500']}
        elif cid == 'C9-description-presence':
            out['measured'] = {'psy_per_1000_first3': m['psy_per_1000_first3']}
        out['status'] = 'MEASURED'
        return out
    if cls == 'external_norm':
        thr = c.get('threshold') or {}
        if cid == 'C5-event-in-first-10k':
            v = m['first_event_char']
            lim = thr['max_first_event_char']
            out['measured'] = {'first_event_char': v, 'limit': lim}
        elif cid == 'C6-setup-two-k':
            v = m['setup_preamble_ch1_chars']
            lim = thr['max_setup_preamble_chars']
            out['measured'] = {'setup_preamble_ch1_chars': v, 'limit': lim}
        elif cid == 'C7-opening-conflict':
            v = m.get('opening_event_char_ch1')
            lim = thr['opening_event_within']
            out['measured'] = {'opening_event_char_ch1': v, 'limit': lim}
        elif cid == 'C4-sentence-50':
            out['measured'] = {'over50_sentence_ratio': m['over50_sentence_ratio'],
                               'note': '编辑用词为「最好」；只报分布'}
            out['status'] = 'MEASURED'
            return out
        v = out['measured'].get(next(k for k in out['measured'] if k != 'limit'))
        lim = out['measured'].get('limit')
        if v is None:
            out['status'] = 'NO_EVENT_DETECTED'   # 未检出=最坏方向
            out['compliant'] = False
        else:
            out['compliant'] = v <= lim
            out['status'] = 'COMPLIANT' if out['compliant'] else 'FLAGGED'
        return out
    # hard_format
    if cid == 'C1-submission-package':
        ok = m['total_cjk'] >= (c['threshold']['min_total_cjk'])
        out['measured'] = {'total_cjk': m['total_cjk'], 'required': c['threshold']['min_total_cjk']}
        out['status'] = 'PASS' if ok else 'BLOCK'
    elif cid == 'C2-title-length':
        out['status'] = 'N/A'
        out['note'] = '书名检查在 --manuscript 模式用 --title 传入'
    return out


def calibrate(platform, out_path=None):
    init_modules()
    lib = json.load(io.open(LIB, encoding='utf-8'))
    cfg = json.load(io.open(SAMPLES, encoding='utf-8'))
    disc = _load('discrimination')
    pcfg = cfg['platforms'][platform]
    report = {'tool': 'criteria_check.py', 'version': 1, 'platform': platform,
              'inputs_fingerprint': disc.inputs_fingerprint(
                  platform, extra_paths=[LIB, os.path.join(HERE, 'criteria_check.py')]),
              'necessity_bar': NECESSITY_BAR, 'criteria': [], 'books': []}
    crits = crits_for(lib, platform)
    for role, key in (('positive', 'positive_groups'), ('negative', 'negative_groups')):
        for grp in pcfg.get(key) or []:
            gdir = os.path.join(REPO_ROOT, grp['dir'].replace('/', os.sep))
            if not os.path.isdir(gdir):
                continue
            subs = sorted(d for d in os.listdir(gdir)
                          if os.path.isdir(os.path.join(gdir, d)) and not d.startswith('_'))
            book_dirs = [os.path.join(gdir, d) for d in subs] or [gdir]
            for bd in book_dirs:
                m = book_measure(bd)
                if m is None:
                    continue
                # 2026-11-07 修 D-01：单本书目录为 正文/body 时用父目录名，与
                # discrimination.gather_rows 的书名口径对齐（原先统一写死「正文」，
                # 导致 criteria 报告与 discrimination 报告按书对账全部失败）
                label = os.path.basename(bd)
                if label in ('正文', 'body'):
                    label = os.path.basename(os.path.dirname(bd.rstrip('/\\')))
                per = []
                # hard_format 是投稿包规则，语料只有前 3 章，不应在语料上出 BLOCK
                for c in crits:
                    r = eval_criterion(c, m, label)
                    if c['class'] == 'hard_format' and r.get('status') == 'BLOCK':
                        r = {**r, 'status': 'NOT_APPLICABLE_PARTIAL_SAMPLE',
                             'note': '硬规则针对完整投稿包；语料仅前 3 章，不适用'}
                    per.append(r)
                report['books'].append({'role': role, 'group': grp.get('id'), 'book': label,
                                        'measurements': m, 'per_criterion': per})
    # 汇总：external_norm 必要性审计
    for c in crits:
        entry = {'id': c['id'], 'class': c['class'], 'statement': c['statement']}
        judged = [b for b in report['books'] if b['role'] == 'positive'
                  for r in b['per_criterion']
                  if r['criterion'] == c['id'] and 'compliant' in r]
        n_pass = sum(1 for b in judged for r in b['per_criterion']
                     if r['criterion'] == c['id'] and r.get('compliant'))
        neg = [b for b in report['books'] if b['role'] == 'negative'
               for r in b['per_criterion']
               if r['criterion'] == c['id'] and 'compliant' in r]
        n_neg_flagged = sum(1 for b in neg for r in b['per_criterion']
                            if r['criterion'] == c['id'] and r.get('compliant') is False)
        if c['class'] == 'external_norm' and not (c.get('threshold') or {}).get('over50_ratio_report_only'):
            rate = round(n_pass / len(judged), 3) if judged else None
            entry['necessity_compliance_pos'] = rate
            entry['pos_books_audited'] = len(judged)
            if rate is not None and rate < NECESSITY_BAR:
                entry['status'] = 'OBSERVATION_DOWNGRADED'
                entry['reason'] = (f'签约语料符合率 {rate:.0%} < {NECESSITY_BAR:.0%}：'
                                   '编辑口径在这批签约样本上不成立为必要条件，降为观察项')
            else:
                entry['status'] = 'EXTERNAL_NORM_PENDING_DISCRIMINATION'
                # 2026-11-07 修 C-01：原实现无条件写「与拒稿侧初步一致」，未看拒稿侧是否命中
                entry['reason'] = (
                    f'签约侧必要符合率 {rate:.0%}（{len(judged)} 本）；'
                    f'拒稿侧命中 {n_neg_flagged}/{len(neg)}；'
                    '判据仅来自编辑原文、判别力仍受 n 限制，只可作带来源的观察，不得写成合格线')
        else:
            if c['class'] == 'external_norm':
                entry['status'] = 'MEASURED_ONLY'
                entry['reason'] = '编辑措辞为倾向建议（「最好」），无合规方向，只给分布'
            elif c['class'] == 'statistical_candidate':
                entry['status'] = 'MEASURED_ONLY'
            else:
                entry['status'] = 'HARD_RULE'
        entry['neg_books_flagged'] = n_neg_flagged
        entry['neg_books_audited'] = len(neg)
        entry['source_quotes'] = [s['quote'] for s in c.get('source', [])]
        report['criteria'].append(entry)
    out = out_path or os.path.join(PLATFORMS_ROOT, platform, 'harness',
                                   'criteria-calibration-report.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    n_pos = sum(1 for b in report['books'] if b['role'] == 'positive')
    n_neg = sum(1 for b in report['books'] if b['role'] == 'negative')
    print(f'=== criteria 校准（{platform}）：正例 {n_pos} 本 / 反例 {n_neg} 本 ===')
    if not report['criteria']:
        print('  本地出处中暂无本平台编辑的量化口径（R1：不借用他平台编辑原文当本标准）；'
              '扩充路径同 recalibration_protocol。')
    for e in report['criteria']:
        nc = e.get('necessity_compliance_pos')
        print(f"  {e['id']:<24}{e['class']:<14}"
              + (f"必要符合率 {nc if nc is not None else '-'}   " if 'necessity_compliance_pos' in e else '                 ')
              + f"拒稿侧命中 {e['neg_books_flagged']}/{e['neg_books_audited']}  → {e['status']}")
    print(f'报告已写入 {out}（逐书测量值落盘，可手工复算）')
    return 0


def check_manuscript(path, platform, title=None):
    init_modules()
    lib = json.load(io.open(LIB, encoding='utf-8'))
    crits = crits_for(lib, platform)
    cal_path = os.path.join(PLATFORMS_ROOT, platform, 'harness', 'criteria-calibration-report.json')
    cal = json.load(io.open(cal_path, encoding='utf-8')) if os.path.isfile(cal_path) else None
    cal_by_id = {e['id']: e for e in (cal or {}).get('criteria', [])}
    body_dir = path if os.path.isdir(path) else os.path.dirname(path)
    inner = os.path.join(body_dir, '正文')
    if os.path.isdir(inner):
        body_dir = inner
    m = book_measure(body_dir)
    if m is None:
        print(f'[ERROR] 未找到章节文件：{body_dir}', file=sys.stderr)
        return 2
    rc = 0
    print(f"=== 投稿前标准报告：{body_dir}（{m['chapters']} 章，共 {m['total_cjk']} 汉字）===")
    for c in crits:
        if c['id'] == 'C2-title-length':
            if title:
                ok = len(title) <= c['threshold']['max_chars']
                print(f"  C2 书名 {title!r} → {'PASS' if ok else 'BLOCK'}（≤{c['threshold']['max_chars']} 字，来源引用）")
                if not ok:
                    rc = 1
            else:
                print('  C2 书名检查：未传 --title，跳过')
            continue
        r = eval_criterion(c, m, os.path.basename(body_dir))
        if c['class'] == 'hard_format':
            mark = {'PASS': '✓', 'BLOCK': '✗ BLOCK'}[r['status']]
            print(f"  {r['criterion']:<24}{mark}  {r['measured']}  依据：{c['source'][0]['quote'][:30]}")
            if r['status'] == 'BLOCK':
                rc = 1
        elif c['class'] == 'external_norm' and r['status'] in ('COMPLIANT', 'FLAGGED', 'NO_EVENT_DETECTED'):
            e = cal_by_id.get(c['id'], {})
            st = e.get('status', '未做必要性审计')
            nc = e.get('necessity_compliance_pos')
            extra = f"（签约语料必要符合率 {nc}；{st}）" if nc is not None else f'（{st}）'
            if st == 'OBSERVATION_DOWNGRADED':
                print(f"  {r['criterion']:<24}OBSERVE {r['measured']} {extra}")
            else:
                print(f"  {r['criterion']:<24}{r['status']:<8} {r['measured']} {extra}")
        else:
            print(f"  {r['criterion']:<24}MEASURED {r.get('measured', r.get('note', ''))}")
    print('\n说明：COMPLIANT/FLAGGED 只是「与编辑公开口径的一致性」，不是平台达标判定；'
          '判别力未验证的标准不得作为合格线（honesty_rules）。')
    return rc


def selftest():
    init_modules()
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    import tempfile
    lib = json.load(io.open(LIB, encoding='utf-8'))
    by_id = {c['id']: c for c in lib['criteria']}

    with tempfile.TemporaryDirectory() as d:
        # 快节奏开篇（应全部合规）
        with io.open(os.path.join(d, '第001章.md'), 'w', encoding='utf-8') as f:
            f.write('"你敢删我的表？"沈砚把考勤卡拍在桌上。\n\n郑维明皱眉，不吭声。\n\n'
                    '"少写了两口人，你担得起？"\n\n他把照片推到对方面前。\n')
        m = book_measure(d)
        check(m is not None, '能测量')
        r5 = eval_criterion(by_id['C5-event-in-first-10k'], m, 'x')
        check(r5['status'] == 'COMPLIANT', f'快节奏开篇 C5 应 COMPLIANT，实际 {r5}')
        r6 = eval_criterion(by_id['C6-setup-two-k'], m, 'x')
        check(r6['status'] == 'COMPLIANT', f'C6 应 COMPLIANT，实际 {r6}')
        r1 = eval_criterion(by_id['C1-submission-package'], m, 'x')
        check(r1['status'] == 'BLOCK', '1 万字不足时应 BLOCK（hard_format）')
        r3 = eval_criterion(by_id['C3-paragraph-wall'], m, 'x')
        check(r3['status'] == 'MEASURED' and 'PASS' not in str(r3), 'statistical 不得出 PASS/FAIL')

    with tempfile.TemporaryDirectory() as d2:
        # 铺垫墙开篇（前段全是背景、无动作/冲突句）
        slow = ('那一年冬天很冷，厂区的路被雪封了整整一个月。厂里的规矩是一天三班轮着运转，'
                '早班五点开始，中班十点交更，夜班要熬到凌晨。车间主任换了三任，'
                '工友们谈起家里的收成和粮票的用处，谁都记得那些年不容易。'
                '厂子的历史要追溯到建厂那年，当时这里还是一片荒地，'
                '后来才慢慢有了宿舍、食堂和卫生所，一切都慢了下来。') * 18
        with io.open(os.path.join(d2, '第001章.md'), 'w', encoding='utf-8') as f:
            f.write(slow)
        m2 = book_measure(d2)
        r6b = eval_criterion(by_id['C6-setup-two-k'], m2, 'y')
        check(r6b['status'] in ('FLAGGED', 'NO_EVENT_DETECTED'),
              f'铺垫墙 C6 应 FLAGGED/NO_EVENT，实际 {r6b}')
        r7 = eval_criterion(by_id['C7-opening-conflict'], m2, 'y')
        check(r7['status'] in ('FLAGGED', 'NO_EVENT_DETECTED'), '铺垫墙 C7 不应 COMPLIANT')

    # 标准库完整性：每条都必须可溯源（id/class/source 引用齐全），且平台必须显式标注
    lib_check = json.load(io.open(LIB, encoding='utf-8'))
    check(all('id' in c and 'class' in c and 'source' in c and c['source'] for c in lib_check['criteria']),
          '标准库每条都必须有 id/class/带引用的 source')
    check(all(c.get('platform') for c in lib_check['criteria']),
          '标准库每条都必须显式标注 platform（不得留 null——避免跨平台借用编辑口径）')
    # 平台隔离：番茄的 C4 不得出现在七猫/纵横的标准集合里
    for plat, forbid in (('qimao', 'C4-sentence-50'), ('zongheng', 'C4-sentence-50'),
                         ('qimao', 'C2-title-length'), ('zongheng', 'C2-title-length')):
        ids = {c['id'] for c in crits_for(lib_check, plat)}
        check(forbid not in ids, f'{plat} 不得启用 {forbid}（跨平台口径串味）')
    if ok:
        print('SELFTEST PASS：hard_format 阻断、external_norm 双向区分、statistical 不出判定')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=['qimao', 'fanqie', 'zongheng'])
    ap.add_argument('--out', default=None, help='报告输出路径（默认 <平台>/harness/criteria-calibration-report.json）')
    ap.add_argument('--manuscript')
    ap.add_argument('--title')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.platform:
        print('需要 --platform（校准）或 --manuscript + --platform（投稿前检查），或 --selftest',
              file=sys.stderr)
        return 2
    if a.manuscript:
        return check_manuscript(a.manuscript, a.platform, a.title)
    return calibrate(a.platform, a.out)


if __name__ == '__main__':
    sys.exit(main())
