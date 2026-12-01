#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gate_runner.py — 通用闸门执行器
代码共享，配置隔离：本脚本不含任何平台阈值，全部从 <platform>/harness/gates.json 读。

用法:
  python gate_runner.py --platform F:\\小说\\platforms\\qimao <章节.md> [更多章节.md]
  python gate_runner.py --platform ... --json      # 只输出 JSON

契约（2026-10-28 与 novel-workbench 约定）:
  退出码: 0 非阻断（含 advisory / metrics_only / unverified / 含 has_error 行）
          1 有 B 级不通过
          2 用法错误（找不到 platform/gates.json）
  判定必须读每行 JSON 的字段，不得只看退出码：
    status        "pass"|"advisory"|"blocked"|"metrics_only"；工具/读取失败时为 null
    has_error     true = 该文件未判定（缺失/解码失败/探针异常）——是故障，不是不可靠
    undetermined  true = 判定不可靠（短稿 insufficient_sample / 缺 --genre 的
                  skipped / 指标缺失 missing_metric）——提示但不阻断
    coverage      {"insufficient_sample": n, "skipped": n, "missing_metric": n,
                   "judged": n, "observed": n, "gates_total": n}
  判定顺序：has_error（故障）→ undetermined（不可靠）→ status。
  rc=1 且 stdout 非 JSON = 工具崩溃，不是内容阻断。
"""
import json, os, sys, argparse, importlib.util, statistics as st

# 中文 Windows 控制台（cp936）打印「⚠」会 UnicodeEncodeError → 崩成 rc=1，
# 而 rc=1 在现行配置下（B 级闸门数=0）只可能来自崩溃，调用方却会读成「内容被阻断」。
# 与 mood_probe / check_payoff / qimao-chapter-check 同款防护。
try:
    '⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


sp = _load('style_probe')
cp = _load('clarity_probe')
op = _load('clarity_org_probe')


def collect(path):
    s = sp.probe(path)
    c = cp.probe(path)
    o = op.probe(path) or {}
    m = dict(s)
    # clarity 里重名字段改名，避免覆盖
    for k, v in c.items():
        if k in ('file', 'visible', 'paras'):
            continue
        m['c_' + k] = v
    # 信息组织指标（不重名，直接并入）
    for k, v in o.items():
        if k in ('file', 'visible', 'paras'):
            continue
        m[k] = v
    # 派生指标
    m['paragraphs_per_1000'] = round(1000 / s['para_len_mean'], 1) if s['para_len_mean'] else 0
    m['visible_chars'] = s['visible_chars']
    return m


def load_genre_ranges(platform: str) -> dict:
    """读 <platform>/harness/genre-baselines.json，返回 {metric: {genre: [lo, hi]}}。

    没有该文件或没有 baselines 时返回空 dict，退回 gates.json 里的并集区间。
    """
    p = os.path.join(platform, 'harness', 'genre-baselines.json')
    if not os.path.isfile(p):
        return {}
    try:
        d = json.load(open(p, encoding='utf-8'))
    except Exception:
        return {}
    out = {}
    for genre, blk in (d.get('baselines') or {}).items():
        if not isinstance(blk, dict):
            continue  # 注释性键（如 note）不是区间块，跳过
        for metric, rng in blk.items():
            if isinstance(rng, list) and len(rng) == 2:
                out.setdefault(metric, {})[genre] = rng
    # organization_metrics 里 action_density 实际是 narration_action_density（剔除对话后）
    for genre, blk in (d.get('organization_metrics') or {}).items():
        if not isinstance(blk, dict):
            continue  # 注释性键（如 note）不是区间块，跳过
        for metric, rng in blk.items():
            if metric == 'action_density':
                metric = 'narration_action_density'
            if isinstance(rng, list) and len(rng) == 2:
                out.setdefault(metric, {})[genre] = rng
    return out


def evaluate(metrics, gates, genre=None, genre_ranges=None, execution_mode=None):
    genre_ranges = genre_ranges or {}
    # metrics_only：平台配置明确声明「只报数、不判定」。
    # 必须同时清掉 genre，否则 --genre 会从 genre-baselines.json 注入区间产生 fail，
    # 与配置声明矛盾（2026-10-26 修复）。
    if execution_mode == 'metrics_only':
        genre, genre_ranges = None, {}
    findings = []
    for g in gates:
        key = g['metric']
        if execution_mode == 'metrics_only':
            # 只输出实测值，不做区间比较；状态单独标 observed，不进入 fails
            findings.append({**g, 'status': 'observed', 'actual': metrics.get(key)})
            continue
        if g.get('genre_specific') and not genre:
            findings.append({**g, 'status': 'skipped', 'actual': metrics.get(key),
                             'note': '需要 --genre 才能判定（题材相关）'})
            continue
        if g.get('genre_specific') and genre and 'by_genre' in g:
            g = dict(g)
            v = g['by_genre'].get(genre)
            if v is not None:
                g['min'] = v
        # 题材级区间覆盖：有 --genre 且有该题材基准时，用题材区间替代并集区间
        range_from_genre = False
        # B 级闸门的边界来自「签约/被拒」的分离点，与题材无关，禁止被题材区间覆盖
        if genre and not g.get('no_genre_override') and key in genre_ranges and genre in genre_ranges[key]:
            g = dict(g)
            g['range'] = genre_ranges[key][genre]
            g['range_source'] = f'genre-baselines.json:{genre}'
            range_from_genre = True
        if key not in metrics:
            findings.append({**g, 'status': 'missing_metric', 'actual': None})
            continue
        actual = metrics[key]
        lo, hi = (g['range'][0], g['range'][1]) if 'range' in g else (g.get('min'), g.get('max'))
        ok = True
        if lo is not None and actual < lo:
            ok = False
        if hi is not None and actual > hi:
            ok = False
        # min_only 只在不走题材区间时生效：题材区间是实测双向边界，上下限都有意义
        if g.get('direction') == 'min_only' and not range_from_genre:
            ok = actual >= lo
        findings.append({**g, 'status': 'pass' if ok else 'fail', 'actual': actual})
    return findings


def coverage_of(findings):
    """统计各判定状态的数量，供调用方判断这行结果是判了还是没判。"""
    cov = {'judged': 0, 'skipped': 0, 'missing_metric': 0,
           'insufficient_sample': 0, 'observed': 0, 'gates_total': len(findings)}
    for f in findings:
        s = f.get('status')
        if s in ('pass', 'fail'):
            cov['judged'] += 1
        elif s in cov:
            cov[s] += 1
    return cov


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', required=True, help='平台仓库目录，如 F:\\小说\\platforms\\qimao')
    ap.add_argument('--json', action='store_true', help='只输出 JSON')
    ap.add_argument('--genre', help='题材（niandai / shuangwen），用于题材相关闸门')
    ap.add_argument('files', nargs='+')
    a = ap.parse_args()

    gates_path = os.path.join(a.platform, 'harness', 'gates.json')
    if not os.path.isfile(gates_path):
        print(f'找不到 {gates_path}', file=sys.stderr)
        return 2
    with open(gates_path, encoding='utf-8') as f:
        cfg = json.load(f)
    gates = cfg.get('gates', [])
    platform = cfg.get('platform', os.path.basename(a.platform))
    execution_mode = cfg.get('execution_mode')

    results, blocked_total, error_total = [], 0, 0
    for path in a.files:
        if not os.path.isfile(path):
            error_total += 1
            results.append({'file': os.path.basename(path), 'platform': platform,
                            'status': None, 'has_error': True,
                            'error': 'not found',
                            'blocked_count': 0, 'advisory_count': 0,
                            'metrics': {}, 'findings': []})
            continue
        try:
            metrics = collect(path)
        except Exception as e:                     # HAR-03：按文件捕获，不再整轮崩溃
            error_total += 1
            results.append({'file': os.path.basename(path), 'platform': platform,
                            'status': None, 'has_error': True,
                            'error': f'{type(e).__name__}: {e}',
                            'blocked_count': 0, 'advisory_count': 0,
                            'metrics': {}, 'findings': []})
            continue
        findings = evaluate(metrics, gates, a.genre, load_genre_ranges(a.platform), execution_mode)
        # 密度类指标在过短文本上不可靠
        minc = cfg.get('min_chars_for_density_metrics', 0)
        if minc and metrics.get('visible_chars', 0) < minc:
            for f in findings:
                if f['status'] == 'fail':
                    f['status'] = 'insufficient_sample'
                    f['note'] = f'文本 {metrics["visible_chars"]} 字 < {minc}，密度类指标不可靠'
        fails = [f for f in findings if f['status'] == 'fail']
        observed = [f for f in findings if f['status'] == 'observed']
        blocked = [f for f in fails if f.get('level') == 'B']
        blocked_total += len(blocked)
        if execution_mode == 'metrics_only':
            status = 'metrics_only'
        elif blocked:
            status = 'blocked'
        elif fails:
            status = 'advisory'
        else:
            status = 'pass'
        cov = coverage_of(findings)
        # HAR-01：insufficient_sample 的 fail 不再被吞——原值保留在
        # insufficient_findings，短稿整体标 undetermined，不得报 pass
        undet = (cov['insufficient_sample'] > 0 or cov['skipped'] > 0
                 or cov['missing_metric'] > 0)
        # 编码降级（gb18030 命中）≠ 故障：指标在，但来源非预期（2026-10-28 契约）
        if metrics.get('encoding') and metrics['encoding'] != 'utf-8':
            undet = True
        if undet and status == 'pass':
            status = 'advisory'      # 没判全的行不可能是全绿
        row = {
            'file': os.path.basename(path),
            'platform': platform,
            'status': status,
            'has_error': False,
            'undetermined': undet,
            'coverage': cov,
            'blocked_count': len(blocked),
            'advisory_count': len(fails) - len(blocked),
            'metrics': {k: metrics[k] for k in
                        ('visible_chars', 'cjk_chars', 'visible_chars_v1',
                         'paragraphs_per_1000', 'sent_len_median',
                         'dialog_ratio', 'causal_per_1000', 'narration_action_density',
                         'action_density', 'action_chain_max', 'number_per_1000',
                         'question_per_1000', 'multi_actor_sent_ratio',
                         # 2026-11-15 加：因果词多样性。**只透传，不设区间**——
                         # 它是定位线索（指出「果然 刷了 44 次」），不是合格线；
                         # qimao/harness/gates.json 未把它登记成 gate。
                         'causal_top_share', 'causal_top_word', 'causal_top_count',
                         'causal_per_1000_rotation') if k in metrics},
            'findings': fails,
        }
        if metrics.get('encoding'):
            row['metrics'] = {**{'encoding': metrics['encoding']}, **row['metrics']}
        if cov['insufficient_sample']:
            row['insufficient_findings'] = [
                f for f in findings if f['status'] == 'insufficient_sample']
        if observed:
            row['observed'] = observed
        results.append(row)

    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        for r in results:
            if r.get('has_error'):
                print(f"[ERR] {r['file']}: {r['error']}  ← 该文件未判定，"
                      f"不得计入通过（has_error=true）")
                continue
            mark = {'pass': 'PASS', 'advisory': 'WARN', 'blocked': 'BLOCK',
                    'metrics_only': 'METRICS'}[r['status']]
            print(f"\n[{mark}] {r['file']}  ({r['platform']})"
                  + ('  ⚠ 判定不完整' if r.get('undetermined') else ''))
            print('  ' + '  '.join(f'{k}={v}' for k, v in r['metrics'].items()))
            if r['status'] == 'metrics_only':
                print('  （本平台配置为 metrics_only：只报实测值，不做区间判定）')
            for f in r['findings']:
                exp = f.get('range') or [f.get('min'), f.get('max')]
                print(f"  · [{f['level']}] {f['id']} {f['name']}: {f['actual']} 期望 {exp}"
                      + (f'  ← {f["note"]}' if f.get('note') else ''))
            for f in r.get('insufficient_findings', []):
                exp = f.get('range') or [f.get('min'), f.get('max')]
                print(f"  · [未判定] {f['id']} {f['name']}: {f['actual']} 期望 {exp}"
                      + (f'  ← {f["note"]}' if f.get('note') else ''))
            for f in r.get('observed', []):
                print(f"  · [{f['level']}] {f['id']} {f['name']}: {f['actual']}"
                      + (f'  ← {f["note"]}' if f.get('note') else ''))
        print()
    return 1 if blocked_total else 0


if __name__ == '__main__':
    sys.exit(main())
