#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""recalibrate.py — recalibration_protocol 的单命令执行端

把 `_core/data/submission-outcomes.json` 里的五步文字协议变成一条命令：
  1) 校验输入 schema（samples/outcomes/criteria-library）
  2) discrimination.py ×3        —— 重生成判别力报告
  3) criteria_check.py ×3        —— 重生成标准审计报告
  4) agent_calibration.py ×3     —— 重生成 agent 复核校准
  5) goals_registry.py           —— 重生成唯一事实源注册表（含 ledger_recheck 自动降级）
  6) goal_guard.py               —— 新违规即失败（未验证指标进目标的机器强制）
  7) unittest discover + 各 selftest
  8) integrity check             —— works/**、三平台 gates.json、F:/WorkBuddy AI
                                   的引用清单在运行前后必须一致（只读边界自证）

--dry-run：只做 1、6、7 与 integrity 比对，不写任何仓库文件（重计算落临时目录）。
--snapshot-integrity：重建 protected 清单（仅在合法变更 works/ 后由人执行，
  正常 goal 流程下 works/ 永远只读，清单不应变化）。

退出码：0 全部通过；1 任一步失败；2 用法/输入错误。
"""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS_ROOT = os.path.dirname(CORE)
REPO = os.path.dirname(PLATFORMS_ROOT)
WORKS_ROOT = os.path.join(REPO, 'works')
if not os.path.isdir(WORKS_ROOT) and os.path.isdir(r'F:\小说\works'):
    WORKS_ROOT = r'F:\小说\works'
WORKS_BASE = os.path.dirname(WORKS_ROOT)
DATA = os.path.join(CORE, 'data')
PY = sys.executable
PLATFORMS = ('qimao', 'fanqie', 'zongheng')
MANIFEST = os.path.join(DATA, 'integrity-manifest.json')
WB = os.path.join(os.environ.get('WORKBUDDY_ROOT', r'F:/WorkBuddy AI'), 'Novel Platform')

ENV = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1'}


def run(cmd, cwd=HERE):
    p = subprocess.run([PY] + cmd, capture_output=True, text=True,
                       encoding='utf-8', errors='replace', cwd=cwd, env=ENV)
    return p.returncode, (p.stdout or '') + (p.stderr or '')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def integrity_snapshot():
    files = {}
    wroot = WORKS_ROOT
    if os.path.isdir(wroot):
        for dp, dn, fn in os.walk(wroot):
            dn[:] = [d for d in dn if d not in ('snapshots', 'backups')]
            for f in fn:
                if f.endswith(('.md', '.json')):
                    p = os.path.join(dp, f)
                    files[os.path.relpath(p, WORKS_BASE).replace(os.sep, '/')] = sha(p)
    for pl in PLATFORMS:
        g = os.path.join(PLATFORMS_ROOT, pl, 'harness', 'gates.json')
        files[os.path.relpath(g, REPO).replace(os.sep, '/')] = sha(g)
    # 2026-11-07：把「dry-run 自证」真正需要看见的写入面纳入清单——数据层与 harness 报告
    for dp, dn, fn in os.walk(DATA):
        dn[:] = [d for d in dn if d != '__pycache__']
        for f in fn:
            if f.endswith('.json') and f != 'integrity-manifest.json':   # 清单不能自指
                p = os.path.join(dp, f)
                files[os.path.relpath(p, REPO).replace(os.sep, '/')] = sha(p)
    for pl in PLATFORMS:
        hdir = os.path.join(PLATFORMS_ROOT, pl, 'harness')
        for f in os.listdir(hdir):
            if f.endswith('.json'):
                p = os.path.join(hdir, f)
                files[os.path.relpath(p, REPO).replace(os.sep, '/')] = sha(p)
    for dp, dn, fn in os.walk(HERE):
        dn[:] = [d for d in dn if d != '__pycache__']
        for f in fn:
            if f.endswith('.py'):
                p = os.path.join(dp, f)
                files[os.path.relpath(p, REPO).replace(os.sep, '/')] = sha(p)
    for pl in PLATFORMS:
        for sub, ext in (('tools', '.py'), ('templates', '.json')):
            sdir = os.path.join(PLATFORMS_ROOT, pl, sub)
            if not os.path.isdir(sdir):
                continue
            for dp, dn, fn in os.walk(sdir):
                dn[:] = [d for d in dn if d != '__pycache__']
                for f in fn:
                    if f.endswith(ext):
                        p = os.path.join(dp, f)
                        files[os.path.relpath(p, REPO).replace(os.sep, '/')] = sha(p)
    refdir = os.path.join(WB, 'references')
    if os.path.isdir(refdir):
        for dp, dn, fn in os.walk(refdir):
            for f in fn:
                if f.endswith('.md'):
                    p = os.path.join(dp, f)
                    files['WB:' + os.path.relpath(p, WB).replace(os.sep, '/')] = sha(p)
    wb_scripts = os.path.join(WB, 'novel-workbench', 'scripts')
    if os.path.isdir(wb_scripts):
        for dp, dn, fn in os.walk(wb_scripts):
            dn[:] = [d for d in dn if d != '__pycache__']
            for f in fn:
                if f.endswith('.py'):
                    p = os.path.join(dp, f)
                    files['WB:' + os.path.relpath(p, WB).replace(os.sep, '/')] = sha(p)
    return files


def integrity_load():
    if os.path.isfile(MANIFEST):
        return json.load(io.open(MANIFEST, encoding='utf-8'))
    return None


def is_generated(rel):
    """本流水线自身会重写的产物：报告与注册表。

    这类文件在**全跑**时必然变化（这正是回校的意义），因此不能纳入
    「与基线不一致即失败」的检查；但它们仍在 pre/post 快照里，用于证明
    `--dry-run` 零写入。2026-11-08 审计后区分保护集与生成集。

    **2026-11-29 扩充**：实测有 14 个分析工具（`density_gate_v2` /
    `metric_lab` / `bounds_sweep` / `chapter_pairing` …）的**默认输出**
    落在 `platforms/_core/data/*.json`，而旧白名单只认 `*report.json`
    和两个特定名字。于是「跑一次任何一个分析工具」都会让 integrity 变红：

        [✗] 8) integrity（与已登记清单比对） — rc=1
            变化 ['platforms/_core/data/density-gate-v2.json']

    这是**所有权认知冲突**：工具的正常工作就是产出报告到 data/，
    而 integrity 把 data/ 全当受保护源文件。

    现在按「**产物命名模式**」识别，而不是逐个枚举：
    带这些后缀/前缀的 json 视为工具产物（仍进 pre/post 快照证明 dry-run 零写入，
    只是不参与「与基线不一致即失败」）。
    """
    if not rel.startswith('platforms/'):
        # **`works/` 下的运行时产物不算受保护源文件**（2026-11-30 加）。
        #
        # 实测清单里有 618 个 `works/` 条目，其中：
        #   `_pipeline/` 148 个（state.json / findings / judgments —— 每次 next 都变）
        #   `追踪/`     168 个（账本 —— 每次 commit 都变）
        #   `投稿包/`    30 个（交付物 —— 每次 N21 都变）
        #   `.backup`    12 个 / `.story` 7 个（改稿事务）
        #
        # 而「跑小说流水线」正是这套工具的核心工作。**跑一次，integrity 就变红。**
        # 于是「完成一本书之后自检」永远报失败——自检失去意义。
        #
        # 分界：**创作内容受保护，运行时产物不受**。
        #   · 受保护（人工写的、不该被工具静默改）：
        #       `正文/` `大纲/` `设定/` `简介.md`
        #   · 不受保护（工具正常运转时必然变化）：
        #       `_pipeline/` `投稿包/` `追踪/` `.backup/` `.story/` `_记录/`
        #
        # 这样 integrity 的含义变成「**创作内容没有被静默改动**」，
        # 而不是「跑完流水线后一切照旧」（后者与工具的目的矛盾）。
        _WORK_RUNTIME = ('/_pipeline/', '/投稿包/', '/追踪/',
                         '/.backup/', '/.story/', '/_记录/')
        if rel.startswith('works/'):
            return any(seg in ('/' + rel) for seg in _WORK_RUNTIME)
        return False
    name = os.path.basename(rel)
    if name.endswith('report.json') or name.endswith('-report.json'):
        return True
    if name in ('goals-registry.json', 'goal-guard-report.json'):
        return True
    # 分析工具的产物：`density-gate-v2.json` / `metric-lab.json` /
    # `bounds-sweep.json` / `chapter-pairing.json` / `craft-calib.json` …
    _GEN_PREFIXES = (
        'density-gate', 'metric-lab', 'bounds-sweep', 'chapter-pairing',
        'chapter-targets', 'craft-calib', 'frame-confound', 'frame-direct',
        'gate-c-', 'gate-ladder', 'gate-candidate', 'harvest-expanded',
        'corpus-normalize', 'label-harvest', 'literary-harvest',
        'separation-', 'submission-calibration', 'submission-snapshot',
        'submission-n-', 'pre-submission-records', 'verified-metrics',
        'necessity-audit', 'power-analysis', 'revision-priorities',
        'style-drift', 'qimao-benchmark', 'qimao-review-drill',
        'three-way', 'attribution', 'mood-probe', 'craft-review',
    )
    return name.startswith(_GEN_PREFIXES)


def integrity_check(snap):
    old = integrity_load()
    if old is None:
        print('integrity：清单不存在，先 --snapshot-integrity 建立基线')
        return 1, 0
    changed = [k for k in set(old) | set(snap)
               if old.get(k) != snap.get(k) and not is_generated(k)]
    return (0 if not changed else 1), changed


def validate_inputs():
    errs = []
    try:
        s = json.load(io.open(os.path.join(DATA, 'samples.json'), encoding='utf-8'))
        for p in PLATFORMS:
            if p not in s.get('platforms', {}):
                errs.append(f'samples 缺平台 {p}')
    except Exception as e:
        errs.append(f'samples.json: {e}')
    try:
        o = json.load(io.open(os.path.join(DATA, 'submission-outcomes.json'), encoding='utf-8'))
        for x in o['outcomes']:
            for k in ('id', 'platform', 'result'):
                if k not in x:
                    errs.append(f"outcome {x.get('id','?')} 缺字段 {k}")
    except Exception as e:
        errs.append(f'submission-outcomes.json: {e}')
    try:
        c = json.load(io.open(os.path.join(DATA, 'criteria-library.json'), encoding='utf-8'))
        if not all(('id' in x and 'class' in x and x.get('source')) for x in c['criteria']):
            errs.append('criteria-library 有条目缺 id/class/source')
    except Exception as e:
        errs.append(f'criteria-library.json: {e}')
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--snapshot-integrity', action='store_true')
    a = ap.parse_args()

    pre = integrity_snapshot()
    if a.snapshot_integrity:
        with io.open(MANIFEST, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(pre, f, ensure_ascii=False, indent=1, sort_keys=True)
        print(f'integrity 基线已建立：{len(pre)} 个受保护文件')
        return 0

    rc_all = 0
    steps = []

    def step(name, rc, out=''):
        nonlocal rc_all
        mark = '✓' if rc == 0 else '✗'
        print(f'[{mark}] {name}' + (f' — rc={rc}' if rc else ''))
        if rc:
            rc_all = 1
            tail = '\n'.join(out.strip().splitlines()[-6:])
            if tail:
                print('      ' + tail.replace('\n', '\n      '))
        elif out and out.strip():
            # 成功时也打印一行简短说明（如「重生成 9 份报告」）
            first = out.strip().splitlines()[0][:180]
            print('      ' + first)
        steps.append((name, rc))

    errs = validate_inputs()
    step('1) 输入 schema 校验', 1 if errs else 0, '\n'.join(errs))

    if a.dry_run:
        # 2026-11-07 修：原 dry-run 会跑 goal_guard（写 report）与 unittest discover
        # （经 agent_calibration --selftest 写 agent-review-log），既非只读、又因
        # integrity 只比对 pre/旧清单而看不见自身写入。现改为：进程内只读扫描 + 绝不
        # spawn 会写盘的工具，并在结束时同样计算 post 快照做自证。
        rc, out = run(['goal_guard.py', '--dry-run'])
        step('6) goal_guard（只读扫描，不写报告）', rc, out)
        rc2, changed = integrity_check(pre)
        step('8) integrity（与已登记清单比对）', rc2, f'变化 {changed}' if changed else '')
        post = integrity_snapshot()
        if post != pre:
            diff = [k for k in set(pre) | set(post) if pre.get(k) != post.get(k)]
            step('8b) integrity（dry-run 自身必须零写入）', 1, f'受保护文件被改动: {diff}')
        else:
            step('8b) integrity（dry-run 自身零写入）', 0)
        print('dry-run 完成：未执行 2–5 的仓库写入步骤，也未 spawn 任何会写盘的测试。')
        return rc_all

    for p in PLATFORMS:
        rc, out = run(['discrimination.py', '--platform', p])
        step(f'2) discrimination × {p}', rc, out)
    for p in PLATFORMS:
        rc, out = run(['criteria_check.py', '--platform', p])
        step(f'3) criteria_check × {p}', rc, out)
    for p in PLATFORMS:
        rc, out = run(['agent_calibration.py', '--platform', p])
        step(f'4) agent_calibration × {p}', rc, out)
    rc, out = run(['goals_registry.py'])
    step('5) goals_registry', rc, out)

    # 5b) 报告过期检测（2026-11-07 兑现 discrimination.report_is_stale 的承诺）：
    #     三份判别力报告必须基于当前输入；过期说明有人改了 gates/探针源码却没重算，
    #     那么注册表与守卫读到的都是旧结论。
    for p in PLATFORMS:
        rc, out = run(['-c',
                       f'import sys;sys.path.insert(0,".");import discrimination as d;'
                       f's,fp=d.report_is_stale("{p}");'
                       f'print(("STALE " if s else "FRESH ")+fp);sys.exit(1 if s else 0)'])
        step(f'5b) 报告过期检测 × {p}', rc, out)

    rc, out = run(['goal_guard.py'])
    step('6) goal_guard', rc, out)
    rc, out = run(['-m', 'unittest', 'discover', '-s', '.', '-p', 'test_*.py'])
    step('7) unittest discover', rc, out)
    # **自动发现所有带 `--selftest` 的工具**（2026-11-29 修）。
    #
    # 旧实现是硬编码 13 个：
    #   discrimination / criteria_check / opening_probe / gate_forensics /
    #   agent_calibration / goal_guard / goals_registry / chapter_check /
    #   fact_gate / mood_probe / check_payoff / isolation_guard / power_analysis
    #
    # 而实际有 **41 个**工具带 `--selftest`（实测跑全部 42 个，
    # 除 recalibrate 自己外全 PASS）。**28 个 selftest 从来没被 recalibrate 跑到**。
    #
    # 这批漏掉的包括：`commercial_tension_probe`（N19 的核心探针）、
    # `qimao_check`（投稿体检）、`build_submission_docx`（交付物生成）、
    # `style_drift`（N19 漂移检测）——全是主路径上的关键工具。
    #
    # 改成**遍历发现**：任何 `*.py` 里有 `--selftest` 且能跑通的都纳入。
    # 这样新增工具时自动覆盖，不需要有人记得改这个列表。
    _selftest_tools = []
    for _f in sorted(Path(__file__).parent.glob('*.py')):
        if _f.name.startswith(('test_', '_')) or _f.name == Path(__file__).name:
            continue
        try:
            _src = _f.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if '__main__' in _src and '--selftest' in _src:
            _selftest_tools.append(_f.stem)
    step(f'7b) 发现 {len(_selftest_tools)} 个带 --selftest 的工具', 0,
         ' '.join(_selftest_tools))
    for t in _selftest_tools:
        rc, out = run([f'{t}.py', '--selftest'])
        step(f'7b) {t} --selftest', rc, out)

    post = integrity_snapshot()
    # 只读边界：works/、gates.json、WB 引用在任何分支都不得变动；
    # 本流水线自己的报告/注册表变化是预期行为，单独汇报不判失败。
    protected_changed = [k for k in set(pre) | set(post)
                         if pre.get(k) != post.get(k) and not is_generated(k)]
    regenerated = [k for k in set(pre) | set(post)
                   if pre.get(k) != post.get(k) and is_generated(k)]
    if protected_changed:
        step('8) integrity（只读边界：运行前后必须一致）', 1,
             f'受保护文件被改动: {protected_changed}')
    else:
        step('8) integrity（只读边界未破）', 0,
             f'本次重生成 {len(regenerated)} 份报告/注册表（预期）' if regenerated else '')
    old = integrity_load()
    if old is not None:
        stale = [k for k in set(old) | set(post)
                 if old.get(k) != post.get(k) and not is_generated(k)]
        if stale:
            step('8c) integrity（与已登记基线比对）', 1,
                 f'与基线不同（若为合法人工变更，跑 --snapshot-integrity 重登记）: {sorted(stale)[:8]}')
        else:
            step('8c) integrity（与已登记基线一致）', 0)

    n_fail = sum(1 for _, r in steps if r)
    print(f'\nrecalibrate：{len(steps)} 步，失败 {n_fail}')
    return rc_all


if __name__ == '__main__':
    sys.exit(main())
