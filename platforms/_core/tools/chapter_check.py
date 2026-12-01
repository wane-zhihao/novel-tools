#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""chapter_check.py — 平台中性的章节复核入口（三段式，判定逻辑唯一真相源）

为什么要有这个文件（2026-11-01，与 novel-workbench 对齐后定的方案 A）：
  原先只有 `qimao/tools/qimao-chapter-check.py` 一个入口；现三个平台入口均转发至本实现。
  各平台按自己的入口调用，以对应配置运行三段复核；判定逻辑仍只有这一份。
  而纵横统计层是 metrics_only（结构上给不出阻断）、又不声明 fact_layer →
  **封板时一道阻断都不跑**。把逻辑收在一个平台中性实现里，三平台同形，
  避免「适配层变成第二个判定真相源」。

三段检查（各自状态保留，不互相覆盖）：
  1. storyctl.py chapter check  —— 质量 findings / 工具状态 / 篇幅待决
  2. gate_runner.py             —— 统计层文本提示（三平台当前全 advisory）
  3. fact_gate.py               —— 事实层 F1–F6（F1–F4 为 B 级阻断；全书性质）

判定顺序（唯一口径，不得在别处重写一遍）：
  has_error（工具/读取失败）> undetermined（判定不可靠）> status

verdict 优先级：error/partial > blocked > needs_decision > ready
退出码：
  0 = ready / needs_decision（无阻断，可能有提示或待决；advisory 为预留档，当前无路径产生）
  1 = blocked（storyctl 质量阻断、gate_runner B 级、fact_gate F1–F4 任一）
  2 = error / partial（任一工具失败、正文歧义、事实层未验证、用法错误）

正文定位规则（2026-11-01 与 novel-workbench 定稿，两边共用，禁止各写一份）：
  * 章号以**标题里的「第N章」为准**，`chNN_` 之类前缀只作辅助排序；
    正则 `第(\\d{1,4})章[\\s：:_]*` —— 1–4 位数字，兼容空格/下划线/半角冒号/全角冒号。
  * 排除 `_原稿_`、`.bak`、`_backup`；排除 `_pipeline/snapshots/`、`_pipeline/backups/`。
  * 同一章号命中 >1 个文件 → **歧义，列出候选并报错，不猜**（原 qimao 版是 sorted()[0]，
    会在 `_原稿_` 场景用错那份还报 ready）。

用法:
  python chapter_check.py --platform F:/小说/platforms/qimao --project <书目录> --chapter N
                          [--genre niandai|shuangwen] [--file <正文.md>] [--extra <透传 storyctl>]
  python chapter_check.py --selftest

依赖定位:
  storyctl 优先环境变量 STORYCTL_PATH；否则按常见安装位置探测，找不到 → verdict=partial（不是通过）。
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

try:
    '═⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))            # platforms/_core/tools
PLATFORMS_ROOT = os.path.dirname(os.path.dirname(HERE))       # platforms/
CORE_TOOLS = HERE                                              # platforms/_core/tools

CHAPTER_PAT = re.compile(r'第(\d{1,4})章[\s：:_]*')
EXCLUDE_HINTS = ('_原稿_', '.bak', '_backup')
EXCLUDE_DIRS = ('_pipeline',)


def find_body_file(project, chapter, explicit=None):
    """返回 (path, error)。error 非空表示歧义或缺失，调用方必须当失败处理，不得继续出数。"""
    if explicit:
        if not os.path.isfile(explicit):
            return None, f'--file 指定的正文不存在：{explicit}'
        return explicit, None
    body_dir = os.path.join(project, '正文')
    if not os.path.isdir(body_dir):
        return None, f'书目录里没有 正文/：{body_dir}'
    hits = []
    for root, dirs, _files in os.walk(body_dir):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for f in _files:
            if not f.endswith('.md'):
                continue
            if any(h in f for h in EXCLUDE_HINTS):
                continue
            m = CHAPTER_PAT.search(f)
            if m and int(m.group(1)) == int(chapter):
                hits.append(os.path.join(root, f))
    if not hits:
        return None, f'第 {chapter} 章在 {body_dir} 下没有现役正文（已排除 _原稿_/.bak/_backup 与 _pipeline/）'
    if len(hits) > 1:
        names = ', '.join(os.path.relpath(h, project).replace(os.sep, '/') for h in sorted(hits))
        return None, f'第 {chapter} 章命中 {len(hits)} 个正文文件，**不猜**，请清理歧义：{names}'
    return hits[0], None


def find_storyctl():
    env = os.environ.get('STORYCTL_PATH')
    if env:
        return env if os.path.isfile(env) else None
    home = os.path.expanduser('~')
    cand = []
    for base in (os.path.join(home, '.qoder'),
                 os.path.join(home, '.workbuddy-ai'),
                 os.path.join(home, '.config', 'magpie', 'library')):
        cand.append(os.path.join(base, 'skills', 'story-long-write', 'scripts', 'storyctl.py'))
    up = HERE
    for _ in range(8):
        cand.append(os.path.join(up, '.qoder', 'skills', 'story-long-write', 'scripts', 'storyctl.py'))
        up = os.path.dirname(up)
    for c in cand:
        if os.path.isfile(c):
            return c
    return None


def run(cmd):
    """子进程统一 UTF-8 双向：中文 Windows 管道默认 cp936，不强制会整段丢输出或抛解码异常。"""
    env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', env=env)
    except (OSError, ValueError) as e:
        return 2, f'{type(e).__name__}: {e}'
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def parse_json_object(out):
    """探针 --json 输出是多行缩进对象，后面可能跟 stderr；从第一个 '{' 起解析。"""
    i = out.find('{')
    if i < 0:
        return None
    try:
        return json.loads(out[i:])
    except (json.JSONDecodeError, ValueError):
        return None


def parse_json_array(out):
    s = out.strip()
    if not s.startswith('['):
        return None
    try:
        return json.loads(s)
    except (json.JSONDecodeError, ValueError):
        return None


def check(project, chapter, platform_dir, genre=None, body_file=None, extra=''):
    results, verdict = {}, 'ready'

    def degrade(v):
        """只允许把结论变得更不放心，不允许被后续步骤洗绿。"""
        nonlocal verdict
        # advisory 为预留档（当前无 degrade 路径写入），保留以防未来语义扩展时 KeyError
        rank = {'ready': 0, 'needs_decision': 1, 'advisory': 2, 'blocked': 3,
                'partial': 4, 'error': 5}
        if rank[v] > rank[verdict]:
            verdict = v

    # ---- 1. storyctl ----
    storyctl = find_storyctl()
    if storyctl:
        cmd = [sys.executable, storyctl, 'chapter', 'check', '--project', project,
               '--chapter', str(chapter)]
        if extra.strip():
            cmd += extra.split()
        rc, out = run(cmd)
        entry = {'exit': rc, 'output': out.strip()[:2000]}
        payload = parse_json_object(out) if out.strip() else None
        if isinstance(payload, dict) and payload.get('schema') == 'story-chapter-check/v1':
            st = payload.get('status')
            entry['status'] = st
            entry['length_status'] = (payload.get('length') or {}).get('status')
            entry['available_actions'] = payload.get('available_actions', [])
            if st == 'blocked':
                degrade('blocked')
            elif st == 'invalid':
                degrade('error')
            elif st == 'tool_unavailable':
                entry['note'] = '质量检查依赖不可用，当前结果仅作部分复核'
                degrade('partial')
            elif st == 'needs_decision':
                degrade('needs_decision')
            elif st != 'ready':
                entry['note'] = f'未知 storyctl 状态：{st}'
                degrade('error')
        elif rc == 3:
            entry['note'] = '质量检查依赖不可用，当前结果仅作部分复核'
            degrade('partial')
        else:
            entry['note'] = f'storyctl 未返回有效章节检查结果（退出码 {rc}）'
            degrade('error')
        results['storyctl'] = entry
    else:
        results['storyctl'] = {'note': '找不到 storyctl.py（可设 STORYCTL_PATH）；质量半段未执行'}
        degrade('partial')

    # ---- 正文定位（歧义即失败，不猜）----
    target, ferr = find_body_file(project, chapter, body_file)
    if ferr:
        results['gate'] = {'note': ferr}
        results['fact'] = {'note': f'因正文定位失败而跳过：{ferr}'}
        degrade('error')
        return results, verdict

    # ---- 2. gate_runner（统计层）----
    gr = os.path.join(CORE_TOOLS, 'gate_runner.py')
    if os.path.isfile(gr):
        cmd = [sys.executable, gr, '--platform', platform_dir, '--json']
        if genre:
            cmd += ['--genre', genre]
        cmd += [target]
        rc, out = run(cmd)
        entry = {'exit': rc, 'file': target.replace(os.sep, '/'), 'output': out.strip()[:2000]}
        if rc not in (0, 1):
            entry['note'] = 'gate_runner 执行失败（工具故障，不是内容判定）'
            degrade('error')
        else:
            rows = parse_json_array(out)
            row = rows[0] if rows else None
            if row is None:
                entry['note'] = 'gate_runner 输出无法解析（rc=1 时视为崩溃，不读成阻断）'
                degrade('error')
            elif row.get('has_error'):
                entry['note'] = f"正文未判定：{row.get('error')}"
                degrade('error')
            elif row.get('undetermined'):
                cov = row.get('coverage') or {}
                entry['note'] = ('统计层判定不完整（' +
                                 f"skipped={cov.get('skipped', 0)} "
                                 f"insufficient_sample={cov.get('insufficient_sample', 0)} "
                                 f"missing_metric={cov.get('missing_metric', 0)} "
                                 f"encoding={(row.get('metrics') or {}).get('encoding')}），只提示不阻断")
                degrade('partial')
            elif rc == 1 or row.get('status') == 'blocked':
                entry['note'] = '统计层存在 B 级阻断项（本地判定，不代表平台结论）'
                degrade('blocked')
        results['gate'] = entry
    else:
        results['gate'] = {'note': f'gate_runner.py 不存在：{gr}'}
        degrade('partial')

    # ---- 3. fact_gate（事实层，全书）----
    fg = os.path.join(CORE_TOOLS, 'fact_gate.py')
    body_dir = os.path.join(project, '正文')
    if os.path.isfile(fg) and os.path.isdir(body_dir):
        cmd = [sys.executable, fg, body_dir, '--json']
        conf = os.path.join(project, '追踪', '_fact-assertions.json')
        if os.path.isfile(conf):
            cmd += ['--config', conf]
        rc, out = run(cmd)
        entry = {'exit': rc}
        payload = parse_json_object(out)
        if rc == 2:
            entry['note'] = '事实台账配置错误（exit 2）：断言从未执行，须先修 追踪/_fact-assertions.json'
            entry['raw'] = out.strip()[-300:]
            degrade('error')
        elif payload is None:
            entry['note'] = 'fact_gate 输出无法解析（工具失败）'
            degrade('error')
        else:
            st = payload.get('status')
            entry['status'] = st
            entry['executed'] = payload.get('executed')
            entry['not_executed_reason'] = payload.get('not_executed_reason')
            entry['assertion_stats'] = payload.get('assertion_stats')
            if st == 'blocked':
                bl = payload.get('blocking') or []
                entry['note'] = f'事实层阻断 {len(bl)} 条：' + \
                    '；'.join(f"{b['gate']} {b['chapter']} {str(b['msg'])[:40]}" for b in bl[:3])
                degrade('blocked')
            elif st == 'unverified':
                entry['note'] = '事实层未判定（无台账或无断言），**不得当作已核对**'
                degrade('partial')
            elif st == 'advisory':
                entry['note'] = '事实层有提示项，需人工复核'
        results['fact'] = entry
    elif not os.path.isfile(fg):
        results['fact'] = {'note': f'fact_gate.py 不存在：{fg}'}
        degrade('partial')
    else:
        results['fact'] = {'note': f'没有 正文/ 目录，事实层跳过：{body_dir}'}
        degrade('partial')

    return results, verdict


def describe_platform(platform_dir):
    """报告本平台到底能不能阻断（供上层如实呈现，别把「跑过闸」读成「质量过关」）。"""
    cfgp = os.path.join(platform_dir, 'harness', 'gates.json')
    try:
        with open(cfgp, encoding='utf-8') as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None
    gates = cfg.get('gates') or []
    levels = [str(g.get('level')) for g in gates]
    fl = cfg.get('fact_layer') or {}
    flg = fl.get('gates') or []
    stats_block = any(l == 'B' for l in levels) and cfg.get('execution_mode') != 'metrics_only'
    fact_block = any(g.get('level') == 'B' for g in flg)
    # level 值域不只有 A/B（纵横用 "advisory"），按三类分桶，避免"少报"式失真
    counts = {
        'total': len(gates),
        'level_A': sum(1 for l in levels if l == 'A'),
        'level_B': sum(1 for l in levels if l == 'B'),
        'other_level': sum(1 for l in levels if l not in ('A', 'B')),
    }
    return {
        'platform': cfg.get('platform') or os.path.basename(platform_dir),
        'execution_mode': cfg.get('execution_mode') or 'advisory',
        'calibrated': bool(cfg.get('calibrated')),
        'gates': [{'id': g.get('id'), 'level': g.get('level'), 'name': g.get('name')}
                  for g in gates],
        'counts': counts,
        'stats_blocking_possible': stats_block,
        'fact_blocking_possible': fact_block,
        'blocking_possible': bool(stats_block or fact_block),
        'blocking_gates': [g.get('id') for g in flg if g.get('level') == 'B'],
        'fact_layer': {
            'runner': fl.get('runner'),
            'project_config': fl.get('project_config'),
            'gates': [g.get('id') for g in flg],
        },
    }


def selftest():
    """Prove-It：正文定位的四条规则必须有正负例；判定不得被洗绿。"""
    import tempfile
    global run, find_storyctl
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    with tempfile.TemporaryDirectory() as d:
        # 规则1：1–4 位章号 + 四种分隔符都能认；chNN_ 前缀一律忽略
        d1 = os.path.join(d, 'formats')
        os.makedirs(os.path.join(d1, '正文'))
        for name in ('第1章_开局.md', '第0003章_宽.md',
                     'ch02_第8章_前缀无关.md', 'ch03_第10章：全角冒号.md',
                     'ch03_第11章_下划线.md', 'ch03 第12章 空格.md'):
            open(os.path.join(d1, '正文', name), 'w', encoding='utf-8').write('内容\n')
        for n, want in ((1, '第1章'), (3, '第0003章'), (8, '前缀无关'),
                        (10, '全角冒号'), (11, '下划线'), (12, '空格')):
            p, e = find_body_file(d1, n)
            check(e is None and p and want in os.path.basename(p),
                  f'第{n}章应按标题定位到「{want}」，实际 p={p} e={e}')
        # 前缀与标题冲突时以标题为准：chNN_ 说 2，标题说 8 → 归第 8 章
        p, _ = find_body_file(d1, 2)
        check(p is None, 'ch02_第8章 不应被算成第 2 章（前缀只作辅助）')
        # 规则2：排除 _原稿_/.bak/_backup
        d2 = os.path.join(d, 'clean')
        os.makedirs(os.path.join(d2, '正文'))
        open(os.path.join(d2, '正文', '第002章_现役.md'), 'w', encoding='utf-8').write('现役\n')
        open(os.path.join(d2, '正文', '第002章_原稿_旧版.md'), 'w', encoding='utf-8').write('旧\n')
        p, e = find_body_file(d2, 2)
        check(e is None and p and '现役' in p, f'应排除 _原稿_ 并命中现役，实际 p={p} e={e}')
        # 规则3：排除 _pipeline 子树
        os.makedirs(os.path.join(d2, '正文', '_pipeline', 'snapshots'))
        open(os.path.join(d2, '正文', '_pipeline', 'snapshots', '第002章_快照.md'),
             'w', encoding='utf-8').write('快照\n')
        p, e = find_body_file(d2, 2)
        check(e is None and p and '现役' in p, f'应排除 _pipeline 快照，实际 p={p} e={e}')
        # 规则4：歧义报错、列候选、不猜
        open(os.path.join(d2, '正文', '第002章_另一份.md'), 'w', encoding='utf-8').write('B\n')
        p, e = find_body_file(d2, 2)
        check(p is None and e and '不猜' in e, f'两个现役文件必须报歧义，实际 p={p} e={e}')
        check(e and ('另一份' in e and '现役' in e), f'歧义错误必须列出候选：{e}')
        # 缺失：不得静默出数
        p, e = find_body_file(d2, 77)
        check(p is None and e is not None, '缺章必须报错而不是返回 None 继续')
        # describe_platform：七猫能阻断（事实层），纵横统计层不能阻断
        for plat in ('qimao', 'fanqie', 'zongheng'):
            desc = describe_platform(os.path.join(PLATFORMS_ROOT, plat))
            if not desc:
                continue
            c = desc['counts']
            check(c['total'] == c['level_A'] + c['level_B'] + c['other_level'],
                  f'{plat} counts 不自洽（少报式失真）：{c}')
            check(desc['blocking_possible'] ==
                  bool(desc['stats_blocking_possible'] or desc['fact_blocking_possible']),
                  f'{plat} blocking_possible 与两个分项不一致：{desc}')
        q = describe_platform(os.path.join(PLATFORMS_ROOT, 'qimao'))
        if q:
            check(q['stats_blocking_possible'] is False, f'七猫统计层应为不可阻断：{q}')
            check(q['fact_blocking_possible'] is True, f'七猫事实层应可阻断：{q}')
            check(q['blocking_possible'] is True, f'七猫合计应可阻断：{q}')
        zh = describe_platform(os.path.join(PLATFORMS_ROOT, 'zongheng'))
        if zh:
            check(zh['execution_mode'] == 'metrics_only', f'纵横应为 metrics_only：{zh}')
            check(zh['stats_blocking_possible'] is False, f'纵横统计层不可阻断：{zh}')
            check(zh['counts']['other_level'] == zh['counts']['total'],
                  f'纵横 level="advisory" 应全落在 other_level：{zh["counts"]}')

        # 默认 GBK 控制台下包装器会打印的警告符必须触发 UTF-8 回退。
        try:
            '⚠'.encode('gbk')
            check(False, '⚠ 应能复现为 GBK 不可编码字符')
        except UnicodeEncodeError:
            try:
                '═⚠'.encode('gbk')
            except UnicodeEncodeError:
                check(True, 'GBK 输出探测包含实际警告符号')
            else:
                check(False, '编码探测不得只检查 GBK 可编码的框线符')

        # 工具错误必须优先于其他阶段的内容阻断，否则部分复核会伪装成完整阻断结论。
        import json as _json
        original_check = globals()['check']
        original_run, original_find_storyctl = run, find_storyctl
        with tempfile.TemporaryDirectory() as temp:
            project = os.path.join(temp, 'project')
            body_dir = os.path.join(project, '正文')
            platform_dir = os.path.join(temp, 'platform')
            os.makedirs(body_dir)
            os.makedirs(os.path.join(platform_dir, 'harness'))
            with open(os.path.join(body_dir, '第001章_回归.md'), 'w', encoding='utf-8') as f:
                f.write('正文')
            with open(os.path.join(platform_dir, 'harness', 'gates.json'), 'w', encoding='utf-8') as f:
                _json.dump({'platform': 'test', 'gates': []}, f)

            scenario = ['tool-error']

            def fake_run(cmd):
                tool = os.path.basename(cmd[1])
                if tool == 'storyctl.py':
                    if scenario[0] == 'tool-error':
                        return 2, _json.dumps({'schema': 'story-chapter-error/v1', 'status': 'error'})
                    return 0, _json.dumps({'schema': 'story-chapter-check/v1', 'status': 'ready'})
                if tool == 'gate_runner.py':
                    if scenario[0] == 'gate-bad-rc':
                        return 3, 'simulated crash: non-JSON output'
                    if scenario[0] == 'blocked-rc1':
                        return 1, _json.dumps([{'status': 'blocked', 'has_error': False,
                                                'undetermined': False}])
                    return 0, _json.dumps([{'status': 'blocked', 'has_error': False,
                                            'undetermined': scenario[0] == 'uncertain-block'}])
                if tool == 'fact_gate.py':
                    if scenario[0] == 'tool-error':
                        return 1, _json.dumps({'status': 'blocked', 'blocking': [
                            {'gate': 'F1', 'chapter': '1', 'msg': 'fixture'}]})
                    return 0, _json.dumps({'status': 'pass', 'executed': {}})
                return 2, 'unexpected tool'

            run, find_storyctl = fake_run, lambda: 'storyctl.py'
            try:
                _results, combined = original_check(project, 1, platform_dir)
                check(combined == 'error',
                      f'storyctl 工具错误与事实阻断并存时应为 error，实际 {combined}')
                scenario[0] = 'uncertain-block'
                _results, combined = original_check(project, 1, platform_dir)
                check(combined == 'partial',
                      f'统计层同时 blocked 与 undetermined 时应为 partial，实际 {combined}')
                # gate_runner 崩溃（rc∉{0,1}）也必须把 gate 段记录留下——三段状态各自保留
                scenario[0] = 'gate-bad-rc'
                _results, combined = original_check(project, 1, platform_dir)
                check('gate' in _results and _results['gate'].get('note'),
                      f"gate_runner rc=3 时 gate 段必须保留故障说明，实际 keys={list(_results)}")
                check(combined == 'error',
                      f'gate_runner 崩溃应判 error，实际 {combined}')
                # fact 单独阻断（storyctl/gate 均无错）时 verdict=blocked，不得被洗成别的
                scenario[0] = 'blocked-rc1'
                _results, combined = original_check(project, 1, platform_dir)
                check(combined == 'blocked',
                      f'storyctl ready + gate blocked + fact pass 应为 blocked，实际 {combined}')
                check(_results.get('gate', {}).get('exit') == 1,
                      'gate 段应保留 exit=1')
            finally:
                run, find_storyctl = original_run, original_find_storyctl
    if ok:
        print('SELFTEST PASS：正文定位四条规则（宽章号/排除脏文件/排除快照/歧义报错列候选）'
              '与平台阻断能力实测一致')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', help='平台仓库目录，如 F:/小说/platforms/qimao'
                                       '（--selftest 时可省；--describe 需要）')
    ap.add_argument('--project', help='书目录')
    ap.add_argument('--chapter', type=int, help='章号')
    ap.add_argument('--genre', default=None)
    ap.add_argument('--file', default=None, help='显式指定正文 md；不指定则按共用规则定位')
    ap.add_argument('--extra', default='', help='透传给 storyctl 的参数，空格分隔')
    ap.add_argument('--describe', action='store_true', help='只输出本平台能否真阻断')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if a.describe:
        if not a.platform:
            ap.error('--describe 需要 --platform 指定平台仓库目录')
        info = describe_platform(a.platform)
        if info is None:
            print(f'[ERROR] 读不到 {a.platform}/harness/gates.json', file=sys.stderr)
            return 2
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 0

    if not a.project or a.chapter is None:
        ap.error('需要 --project 与 --chapter（或使用 --describe / --selftest）')
    if not a.platform:
        # 2026-11-07 修：原先缺 --platform 会走 os.path.abspath(None) 抛 TypeError（rc=1），
        # 调用方按契约会把参数错误误读成"内容阻断"。用法错误必须是 rc=2。
        ap.error('需要 --platform（或使用 --describe / --selftest）')

    platform_dir = os.path.abspath(a.platform)
    if not os.path.isfile(os.path.join(platform_dir, 'harness', 'gates.json')):
        print(f'[ERROR] --platform 必须指向含 harness/gates.json 的平台仓库根：{platform_dir}',
              file=sys.stderr)
        return 2

    results, verdict = check(a.project, a.chapter, platform_dir, a.genre, a.file, a.extra)
    desc = describe_platform(platform_dir) or {}

    if a.json:
        print(json.dumps({'verdict': verdict, 'platform': desc.get('platform'),
                          'blocking': desc, 'checks': results},
                         ensure_ascii=False, indent=1))
    else:
        print('═══ 章节复核（storyctl → gate_runner → fact_gate）═══')
        for k in ('storyctl', 'gate', 'fact'):
            entry = results.get(k) or {}
            print(f"-- {k}: exit={entry.get('exit', '-')} status={entry.get('status', '-')}"
                  + (f"  | {entry.get('note')}" if entry.get('note') else ''))
            out = entry.get('output')
            if out:
                print('   ' + out.replace('\n', '\n   ')[:900])
        print('═══ 合并结论 ═══')
        print(f'status: {verdict}')
        print('本平台可阻断性：统计层={} 事实层={} 合计={}（calibrated={}）'.format(
            desc.get('stats_blocking_possible'), desc.get('fact_blocking_possible'),
            bool(desc.get('stats_blocking_possible') or desc.get('fact_blocking_possible')),
            desc.get('calibrated')))
        if desc.get('stats_blocking_possible') is False:
            print('  ⚠ 文风闸门为**提示性**：跑过 ≠ 质量过关，只是没崩。')
        if verdict == 'blocked':
            print('存在质量或事实阻断项，请查看各段 findings 并结合正文复核。')
        elif verdict == 'needs_decision':
            print('篇幅待作者决定；不覆盖任何工具失败。')
        elif verdict in ('error', 'partial'):
            print('检查未完整完成（工具失败 / 正文歧义 / 事实层未验证），不得当作复核通过。')
        print('_detail_json: ' + json.dumps(results, ensure_ascii=False))
    return {'blocked': 1}.get(verdict, 0) if verdict not in ('error', 'partial') else 2


if __name__ == '__main__':
    sys.exit(main())
