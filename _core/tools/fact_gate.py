#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""fact_gate.py — 事实层闸门（gate_runner 的缺失另一半）

## 为什么需要它

`gate_runner.py` 只测**文风指标**：段落密度、句长中位、对话占比、因果词密度、
AI 句式正则。这些指标全部建立在「文本已经写好」的前提上，**结构上不可能发现**：

    「昨天该是今天」「不合格是 3 个字却写 4 个」
    「两个前任 vs 前头三个」「同一个监控缺口两章日期不同」

2026-10-28《顶职》栽过一次：门禁 9/9 PASS、advisory 0、sha 全吻合，
据此宣布"可投稿"，之后连查五轮又挖出 17 个硬错，其中 9 个是修复时自造的。
根因不是不认真，是**工具只测了能测的那一半**。

本文件补上另一半，与 gate_runner 平级。

## 闸门清单

  F1 字数断言   「X个字」与实际被指对象长度是否相符        BLOCK
  F2 违禁标点   台账声明的违禁标点（默认空，须显式声明）    BLOCK（级别可配）
  F3 日期链     相对时间按章内偏移换算，与显式断言比对      BLOCK（有断言时）
  F4 数字事实   token 出现 + 可选 value/countdown 数值校验  BLOCK
  F5 人名连续性 角色是否只出现两章且中间断开               ADVISORY
  F6 段落重复   同一章内是否重复同一句                     ADVISORY

## 契约（对调用方，2026-10-28 与 novel-workbench 约定）

  退出码: 0 = 非阻断（pass / advisory / unverified）
          1 = blocked        —— 文本与台账不一致，需要改稿
          2 = 配置或用法错误  —— 台账本身不可执行，需要改台账
        边界（2026-11-01 定稿）：
          exit 1 = 「稿子错了」；exit 2 = 「闸门的输入坏了」。
          未知日期 token、非法 ISO 日期、缺必填键、显式 --config 路径不存在 → 一律 exit 2；
          自动探测不到台账（新书）→ status=unverified + exit 0，不是 2。
        断言 token 必须属于 REL 可换算词表；不在表内**不降级为阻断**（那是稿子的问题），
        因为断言从未被执行——报 exit 2 逼作者要么改用表内说法，要么把词表补齐。
        扩展词表请改 REL 与由它派生的 REL_PAT，不要另写第二份正则（2026-10-28 审计 FG-03）。
  判定必须读 --json 顶层 status，不得只看退出码：
  unverified 的 rc 与 pass 相同，区别只在 status 字段。

  --json 顶层键:
    status            "pass" | "advisory" | "unverified" | "blocked"
    executed          {"F1": true, "F3": false, ...}   哪些门真的跑了
    not_executed_reason {"F3": "no-config", ...}        没跑的原因
    assertion_stats   {"date_total": n, "date_judged": n,
                       "value_total": n, "value_judged": n}
    blocking / advisory  finding 列表（gate/level/chapter/line/msg）
    date_mode / date_table / chapters / count_claims_checked

## 已知硬假设（不再静默）

  * F3 假设**一章覆盖一天**：整章锚定在 base_date + offset 上。章内出现
    显式日期（「十月十四日」式）且又有相对时间时，降一条 ADVISORY 提示
    人工核对，不装作能算对。
  * F2 默认**不禁任何标点**。违禁表必须由项目台账 forbidden_punct 显式声明
    （2026-10-28 审计 AGT-04：_core 不得把单书排版偏好强加给所有平台）。
    级别可用 forbidden_punct_level 配置，默认 "B"。

## 配置

项目侧：`<book>/追踪/_fact-assertions.json`

    {
      "base_date": "2026-10-16",
      "chapter_offsets": {"001": 0, "002": 0, "003": 1},
      "date_assertions": [
        {"chapter": "007", "token": "昨晚", "expect": "2026-10-20", "why": "…"}
      ],
      "value_assertions": [
        {"id": "保证金金额", "token": "两万四", "chapters": ["002", "003"],
         "value": 24000},
        {"id": "倒计时第6天", "token": "五十五天", "chapters": ["007"],
         "value": 55, "countdown": {"base_chapter": "001", "base_value": 60}}
      ],
      "name_continuity": ["沈砚"],
      "forbidden_punct": ["「", "」", "——"],
      "forbidden_punct_level": "B"
    }

  * 有 base_date + chapter_offsets 但 date/value 断言**全为空** → status=unverified
    （2026-10-28 审计 FG-02：空台账不得报 pass）。
  * value 字段可选：token 的数值化结果必须等于它（抓台账 typo）。
  * countdown 字段可选：本章 token 数值必须等于 base_value - 本章 offset
    （跨章算术一致，抓「60 天与 55 天对不上章偏移」这类错）。

## 用法

    python fact_gate.py <正文目录> [--config <json>] [--json]
                        [--allow-no-config]   # 无台账时抑制 F0 提示（新书首跑用）
    python fact_gate.py --selftest            # Prove-It：正负例全覆盖
"""
import argparse
import json
import os
import re
import sys
from datetime import date, timedelta

# ---------- 基础表 ----------

CN_DIGIT = {'零': 0, '一': 1, '二': 2, '两': 2, '三': 3, '四': 4, '五': 5,
            '六': 6, '七': 7, '八': 8, '九': 9}
CN_UNIT = {'十': 10, '百': 100, '千': 1000}

# 相对时间词表（唯一权威；F3 的正则从它派生，见 audit FG-03）
REL = {'昨天': -1, '昨晚': -1, '今天': 0, '今晚': 0, '明天': 1, '明晚': 1,
       '前天': -2, '前晚': -2, '后天': 2, '后晚': 2,
       '大前天': -3, '次日': 1, '第二天': 1}
# 长词在前，避免「大前天」被「前天」截走
REL_PAT = re.compile('|'.join(map(re.escape, sorted(REL, key=len, reverse=True))))

STRIP = '。，、；：！？…“”‘’'
EXPLICIT_DATE_PAT = re.compile(
    r'[一二三四五六七八九十]{1,3}月[一二三四五六七八九十]{1,3}[日号]')
NUM_RUN_PAT = re.compile(r'[零一二两三四五六七八九十百千万0-9]+')
CH_KEY_PAT = re.compile(r'第(\d+)章')

# F1 断言线索：数字+「字」要么带「个」，要么前面有指认词
F1_PAT = re.compile(r'([零一二两三四五六七八九十]+)\s*个字'
                    r'|((?:这|那|就|只|共|还|落|数|写|标)\s*[零一二两三四五六七八九十]+)\s*字')


def cn_to_int(s):
    """中文/阿拉伯数字混合 → int。支持口语尾数：两万四=24000、三万五=35000。
    解析不了的返回 None，调用方必须判空，不许当 0 用。"""
    m = NUM_RUN_PAT.search(s)
    if not m:
        return None
    run = m.group()
    # 纯阿拉伯数字直接转
    if re.fullmatch(r'[0-9]+', run):
        try:
            return int(run)
        except ValueError:
            return None
    total, section, num = 0, 0, None
    last_unit_mult = None      # 万之后的尾数按千算，类推
    for ch in run:
        if ch in CN_DIGIT:
            num = CN_DIGIT[ch]
        elif ch == '万':
            section = (section + (num or 0)) * 10000
            total += section
            section, num = 0, None
            last_unit_mult = 1000
        elif ch in CN_UNIT:
            section += (num if num is not None else 1) * CN_UNIT[ch]
            num = None
            last_unit_mult = CN_UNIT[ch] // 10
        elif ch.isdigit():
            num = (num or 0) * 10 + int(ch)
    if num is not None:
        section += num * (last_unit_mult or 1)
    return total + section


def parse_chapter_key(fname):
    """文件名 → ('001', ok)。非「第N章」命名返回 (None, False)。"""
    m = CH_KEY_PAT.search(fname)
    if not m:
        return None, False
    return f'{int(m.group(1)):03d}', True


def load_chapters(d):
    files = sorted((f for f in os.listdir(d) if f.startswith('第') and f.endswith('.md')),
                   key=lambda f: (parse_chapter_key(f)[0] or f))
    if not files:
        print(f'未找到章节：{d}', file=sys.stderr)
        sys.exit(2)
    out, skipped = [], []
    for f in files:
        key, ok = parse_chapter_key(f)
        if not ok:
            skipped.append(f)
            continue
        path = os.path.join(d, f)
        try:
            with open(path, encoding='utf-8') as fh:
                content = fh.read()
        except UnicodeDecodeError:
            with open(path, encoding='gb18030', errors='replace') as fh:
                content = fh.read()
        out.append((key, content))
    if not out:
        print(f'目录里没有「第N章_*.md」命名的章节：{d}', file=sys.stderr)
        sys.exit(2)
    return out, skipped


class ConfigError(Exception):
    """配置不合法。main 捕获后 exit 2，绝不静默降级（audit FG-12/FG-13）。"""


def load_config(path, explicit):
    """explicit=True 时路径必须存在且合法；自动探测失败才允许 no-config。"""
    if explicit:
        if not path or not os.path.isfile(path):
            raise ConfigError(f'--config 指定的文件不存在：{path}')
        try:
            with open(path, encoding='utf-8') as f:
                cfg = json.load(f)
        except (OSError, ValueError) as e:
            raise ConfigError(f'配置无法解析（{path}）：{e}')
        if not isinstance(cfg, dict):
            raise ConfigError(f'配置顶层必须是对象：{path}')
        validate_config(cfg)
        return cfg
    if path and os.path.isfile(path):
        try:
            with open(path, encoding='utf-8') as f:
                cfg = json.load(f)
        except (OSError, ValueError) as e:
            raise ConfigError(f'配置无法解析（{path}）：{e}')
        validate_config(cfg)
        return cfg
    return {}


def validate_config(cfg):
    for k, v in (cfg.get('chapter_offsets') or {}).items():
        if not isinstance(v, int):
            raise ConfigError(f'chapter_offsets["{k}"] 必须是整数天数，实际 {v!r}')
    for i, a in enumerate(cfg.get('date_assertions') or []):
        for k in ('chapter', 'token', 'expect'):
            if k not in a:
                raise ConfigError(f'date_assertions[{i}] 缺必填键 {k}')
        if a['token'] not in REL:
            raise ConfigError(
                f'date_assertions[{i}].token "{a["token"]}" 不在可换算词表 '
                f'{sorted(REL)}；写进台账的断言必须能被执行（audit FG-03）')
        try:
            date.fromisoformat(a['expect'])
        except ValueError:
            raise ConfigError(f'date_assertions[{i}].expect 不是 ISO 日期：{a["expect"]!r}')
    for i, a in enumerate(cfg.get('value_assertions') or []):
        for k in ('id', 'token', 'chapters'):
            if k not in a:
                raise ConfigError(f'value_assertions[{i}] 缺必填键 {k}')
        if not isinstance(a['chapters'], list) or not a['chapters']:
            raise ConfigError(f'value_assertions[{i}].chapters 必须是非空章号列表')
        if 'countdown' in a:
            cd = a['countdown']
            if not isinstance(cd, dict) or 'base_value' not in cd:
                raise ConfigError(
                    f'value_assertions[{i}].countdown 必须含 base_value')
    fp = cfg.get('forbidden_punct')
    if fp is not None and not isinstance(fp, list):
        raise ConfigError('forbidden_punct 必须是字符串列表')
    lvl = cfg.get('forbidden_punct_level', 'B')
    if lvl not in ('A', 'B'):
        raise ConfigError(f'forbidden_punct_level 只能是 "A" 或 "B"，实际 {lvl!r}')


# ---------- F1 字数断言 ----------
def gate_count_claims(chapters):
    """返回 (found, resolved, findings)。found=命中数，resolved=实际核了数；
    对不上目标的命中不再静默跳过，计入 unresolved 上报（audit FG-05）。"""
    findings = []
    found = resolved = 0
    for ch, text in chapters:
        for i, line in enumerate(text.split('\n'), 1):
            for m in F1_PAT.finditer(line):
                digits = m.group(1) or re.search(
                    r'[零一二两三四五六七八九十]+', m.group(2) or '').group()
                claimed = cn_to_int(digits)
                if claimed is None or claimed <= 0 or claimed > 99:
                    continue
                found += 1
                # 模板一：X个字：目标   （冒号后）
                mt = re.match(r'^[：:]\s*“?([^。！？，、；：\s”]{1,10})',
                              line[m.end():])
                if mt:
                    target = mt.group(1).strip(STRIP)
                else:
                    # 模板二：前面最近的引号内容
                    qs = re.findall(r'“([^”]{1,14})”', line[:m.start()])
                    if not qs:
                        continue          # unresolved：计入 found，不核
                    target = qs[-1].strip(STRIP)
                resolved += 1
                if len(target) != claimed:
                    findings.append({
                        'gate': 'F1', 'level': 'B', 'chapter': ch, 'line': i,
                        'msg': f'称{claimed}个字，实际「{target}」为{len(target)}个字'})
    return found, resolved, findings


# ---------- F2 违禁标点（默认空表；须台账显式声明，audit AGT-04） ----------
def gate_punct(chapters, cfg):
    forbidden = cfg.get('forbidden_punct') or []
    level = cfg.get('forbidden_punct_level', 'B')
    if not forbidden:
        return []
    findings = []
    for ch, text in chapters:
        for i, line in enumerate(text.split('\n'), 1):
            hit = {b for b in forbidden if b in line}   # 每行每种只报一次
            for bad in sorted(hit):
                findings.append({
                    'gate': 'F2', 'level': level, 'chapter': ch, 'line': i,
                    'msg': f'出现违禁标点「{bad}」'})
    return findings


# ---------- F3 日期链 ----------
def gate_dates(chapters, cfg):
    """返回 (findings, table, mode, stats, advisories)
    mode: 'no-config' | 'ok'
    stats: (total, judged) —— 断言总数 vs 实际判定数"""
    base = cfg.get('base_date')
    offsets = cfg.get('chapter_offsets') or {}
    asserts = {(a['chapter'], a['token']): a
               for a in (cfg.get('date_assertions') or [])}
    findings, table, advisories = [], [], []
    if not base or not offsets:
        for ch, text in chapters:
            for i, line in enumerate(text.split('\n'), 1):
                for m in REL_PAT.finditer(line):
                    table.append(f'{ch}:{i} {m.group()}')
        return findings, table, 'no-config', (len(asserts), 0), advisories

    b = date.fromisoformat(base)
    judged = 0
    chmap = dict(chapters)
    for ch, text in chapters:
        if ch not in offsets:
            # 章不在 offsets：有断言必须阻断，没断言给提示（audit FG-08）
            has_assert = any(a_ch == ch for a_ch, _ in asserts)
            if has_assert:
                for (a_ch, tok), a in asserts.items():
                    if a_ch == ch:
                        findings.append({
                            'gate': 'F3', 'level': 'B', 'chapter': ch, 'line': 0,
                            'msg': f'断言要求 {tok}={a["expect"]}，但 chapter_offsets '
                                   f'没有第 {ch} 章的偏移，断言无法执行'})
            else:
                advisories.append({
                    'gate': 'F3', 'level': 'A', 'chapter': ch, 'line': 0,
                    'msg': f'第 {ch} 章不在 chapter_offsets 内，该章相对时间未换算'})
            continue
        chd = b + timedelta(days=offsets[ch])
        rel_hits = 0
        for i, line in enumerate(text.split('\n'), 1):
            for m in REL_PAT.finditer(line):
                rel_hits += 1
                tok = m.group()
                got = (chd + timedelta(days=REL[tok])).isoformat()
                table.append(f'{ch}:{i} {tok}={got}')
                a = asserts.get((ch, tok))
                if a:
                    judged += 1
                    if a['expect'] != got:
                        findings.append({
                            'gate': 'F3', 'level': 'B', 'chapter': ch, 'line': i,
                            'msg': f'{tok} 换算为 {got}，断言要求 {a["expect"]}'
                                   f'（{a.get("why", "")}）'})
        # 跨天章节提示（audit FG-14）：显式日期 + 相对时间并存时按章首算可能错
        if rel_hits and EXPLICIT_DATE_PAT.search(text):
            advisories.append({
                'gate': 'F3', 'level': 'A', 'chapter': ch, 'line': 0,
                'msg': '本章同时含显式日期与相对时间；F3 按章首单日假设换算，'
                       '跨天章节需人工核对换算表'})
    # 断言里写了但正文找不到的：时间线被改写，阻断（原逻辑保留）
    for (ch, tok), a in asserts.items():
        text = chmap.get(ch, '')
        if ch in offsets and tok not in text:
            findings.append({
                'gate': 'F3', 'level': 'B', 'chapter': ch, 'line': 0,
                'msg': f'断言要求 {tok}={a["expect"]}，正文中已找不到「{tok}」'
                       f'（时间线被改？）'})
    return findings, table, 'ok', (len(asserts), judged), advisories


# ---------- F4 数字事实 ----------
def gate_values(chapters, cfg):
    """三级检查（audit FG-01：不再只查出现）：
    1. token 出现（原有）
    2. value：token 数值化 == 声明值
    3. countdown：token 数值 == base_value - 本章 offset
    返回 (findings, (total, judged))"""
    findings = []
    vas = cfg.get('value_assertions') or []
    offsets = cfg.get('chapter_offsets') or {}
    # 2026-11-08 修：章节键是字符串（'001'），而台账 chapters 写整数（1），
    # chmap.get(1) 永远取不到 → 每条断言都误报「本章未出现」。
    # 统一按整数章号取，并保留原字符串键以兼容旧配置。
    chmap = {int(k): v for k, v in chapters}
    judged = 0
    for a in vas:
        tok = a['token']
        for ch in a.get('chapters', []):
            text = chmap.get(int(ch), '') if str(ch).isdigit() else ''
            if tok not in text:
                findings.append({
                    'gate': 'F4', 'level': 'B', 'chapter': ch, 'line': 0,
                    'msg': f'「{a["id"]}」应为「{tok}」，本章未出现'})
                continue
            did_check = False       # 每对(条目,章)只计一次 judged
            if 'value' in a:
                got = cn_to_int(tok)
                if got is None:
                    findings.append({
                        'gate': 'F4', 'level': 'B', 'chapter': ch, 'line': 0,
                        'msg': f'「{a["id"]}」token「{tok}」无法数值化，'
                               f'但声明了 value={a["value"]}'})
                else:
                    did_check = True
                    if got != a['value']:
                        findings.append({
                            'gate': 'F4', 'level': 'B', 'chapter': ch, 'line': 0,
                            'msg': f'「{a["id"]}」token「{tok}」数值化为 {got}，'
                                   f'台账声明 value={a["value"]}'})
            if 'countdown' in a:
                cd = a['countdown']
                off = offsets.get(ch)
                if off is None:
                    findings.append({
                        'gate': 'F4', 'level': 'B', 'chapter': ch, 'line': 0,
                        'msg': f'「{a["id"]}」声明了 countdown，但 chapter_offsets '
                               f'没有第 {ch} 章，算术校验无法执行'})
                else:
                    did_check = True
                    got = cn_to_int(tok)
                    expect = cd['base_value'] - off
                    if got is None or got != expect:
                        findings.append({
                            'gate': 'F4', 'level': 'B', 'chapter': ch, 'line': 0,
                            'msg': f'「{a["id"]}」倒计时算术不一致：本章 offset={off}，'
                                   f'按 base={cd["base_value"]} 应为 {expect}，'
                                   f'token「{tok}」数值化为 {got}'})
            if did_check:
                judged += 1
    return findings, (len(vas), judged)


# ---------- F5 人名连续性 ----------
def gate_names(chapters, cfg):
    findings = []
    for n in cfg.get('name_continuity', []):
        chs = [ch for ch, t in chapters if n in t]
        if len(chs) == 2:
            gap = int(chs[1]) - int(chs[0])
            if gap > 1:
                findings.append({
                    'gate': 'F5', 'level': 'A', 'chapter': chs[0], 'line': 1,
                    'msg': f'「{n}」只在 {chs[0]}、{chs[1]} 出现，'
                           f'中间断 {gap - 1} 章'})
    return findings


# ---------- F6 段落重复 ----------
def gate_dup(chapters):
    findings = []
    for ch, text in chapters:
        seen = {}          # 句 → [次数, 首现行]
        for i, line in enumerate(text.split('\n'), 1):
            for s in re.split(r'(?<=[。！？])', line):
                s = s.strip()
                if len(s) >= 12:
                    if s in seen:
                        seen[s][0] += 1
                    else:
                        seen[s] = [1, i]
        for s, (c, i) in seen.items():
            if c >= 2:
                findings.append({
                    'gate': 'F6', 'level': 'A', 'chapter': ch, 'line': i,
                    'msg': f'同句重复 {c} 次：{s[:30]}'})
    return findings


# ---------- 主流程 ----------
def run(chapter_dir, cfg_path, allow_no_config=False, explicit_config=False):
    chapters, skipped = load_chapters(chapter_dir)
    cfg = load_config(cfg_path, explicit_config)

    found, resolved, f1 = gate_count_claims(chapters)
    f2 = gate_punct(chapters, cfg)
    f3, date_table, date_mode, (date_total, date_judged), f3_adv = \
        gate_dates(chapters, cfg)
    f4, (value_total, value_judged) = gate_values(chapters, cfg)
    f5 = gate_names(chapters, cfg)
    f6 = gate_dup(chapters)

    executed = {'F1': True, 'F2': True, 'F5': True, 'F6': True,
                'F3': date_mode == 'ok', 'F4': bool(cfg)}
    reason = {}
    if date_mode == 'no-config':
        reason['F3'] = 'no-config'
    if not cfg:
        reason['F4'] = 'no-config'
    elif not (cfg.get('value_assertions') or []):
        reason['F4'] = 'no-assertions'

    has_cfg = bool(cfg)
    has_asserts = bool(cfg.get('date_assertions') or cfg.get('value_assertions'))
    missing_cfg = []
    if date_mode == 'no-config' and not allow_no_config:
        # 2026-11-08 修：区分「根本没有台账」与「有台账但没有日期基准」。
        # 原措辞一律说「缺少 _fact-assertions.json」，在显式给了 config 的情况下
        # 会误导作者去建台账（而台账其实已在）。
        if has_cfg:
            missing_cfg.append({
                'gate': 'F0', 'level': 'A', 'chapter': '-', 'line': 1,
                'msg': '台账未提供 base/chapter_offsets：日期链(F3)无法执行。'
                       '数值一致(F4)已按 value_assertions 执行；'
                       'F3 未执行部分不得当作已核对。'})
        else:
            missing_cfg.append({
                'gate': 'F0', 'level': 'A', 'chapter': '-', 'line': 1,
                'msg': '缺少 追踪/_fact-assertions.json：日期链(F3)与数值一致(F4)未执行。'
                       '状态记为 unverified，不得当作已核对。'})
    elif has_cfg and not has_asserts:
        missing_cfg.append({
            'gate': 'F0', 'level': 'A', 'chapter': '-', 'line': 1,
            'msg': '台账有日期/偏移但没有任何断言：F3/F4 判定 0 条，'
                   '状态记为 unverified，不得当作已核对。'})
    elif has_cfg and date_mode == 'no-config':
        # 2026-11-08 修：显式给了 --config 但日期链没执行时，原逻辑仍按「缺台账」措辞
        # 报 F0，把「有台账但没写日期断言」误报成「没台账」。
        missing_cfg.append({
            'gate': 'F0', 'level': 'A', 'chapter': '-', 'line': 1,
            'msg': '台账未提供 date_assertions：日期链(F3)未执行。'
                   '数值一致(F4)已按 value_assertions 执行；'
                   'F3 未执行部分不得当作已核对。'})

    all_f = f1 + f2 + f3 + f4 + f5 + f6 + f3_adv + missing_cfg
    blocking = [f for f in all_f if f['level'] == 'B']
    advisory = [f for f in all_f if f['level'] == 'A']
    if blocking:
        status = 'blocked'
    elif (date_mode == 'no-config') or (has_cfg and not has_asserts) or not has_cfg:
        status = 'unverified'      # 关键：不是 pass
    elif advisory:
        status = 'advisory'
    else:
        status = 'pass'
    return {
        'chapters': len(chapters),
        'skipped_files': skipped,
        'count_claims_found': found,
        'count_claims_checked': resolved,
        'date_mode': date_mode,
        'date_table': date_table,
        'executed': executed,
        'not_executed_reason': reason,
        'assertion_stats': {
            'date_total': date_total, 'date_judged': date_judged,
            'value_total': value_total, 'value_judged': value_judged,
        },
        'blocking': blocking,
        'advisory': advisory,
        'status': status,
    }


# ---------- selftest：正负例全覆盖（audit FG-10） ----------
def selftest():
    import tempfile
    ok = True

    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    with tempfile.TemporaryDirectory() as d:
        def w(name, body):
            with open(os.path.join(d, name), 'w', encoding='utf-8') as f:
                f.write(body)

        # ---- 负例 1：字数断言错（F1）----
        w('第001章_a.md', '评定结论四个字：不合格。\n\n他说“好”。\n')
        r = run(d, None)
        check('F1' in {f['gate'] for f in r['blocking']},
              f'F1 应抓「四个字：不合格(3字)」，blocking={r["blocking"]}')
        check(r['status'] == 'blocked',
              f'有 B 级阻断时即使无台账也应 blocked（阻断优先于 unverified），'
              f'实际 {r["status"]}')

        # ---- 正例 1：干净样本 + 完整台账 → pass ----
        d2 = os.path.join(d, 'clean')
        os.makedirs(d2)
        w2 = lambda n, b: open(os.path.join(d2, n), 'w', encoding='utf-8').write(b)
        w2('第001章_a.md', '他在纸上写下三个字：不合格。\n\n“沈砚”两个字念得清楚。\n')
        w2('第002章_b.md', '昨天的事翻篇了。保证金两万四，今天就说到这。\n')
        w2('第003章_c.md', '明天再谈。倒计时还剩五十九天。\n')
        cfg_path = os.path.join(d, 'clean.json')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'001': 0, '002': 0, '003': 1},
                'date_assertions': [
                    {'chapter': '002', 'token': '昨天', 'expect': '2026-10-15'},
                    {'chapter': '003', 'token': '明天', 'expect': '2026-10-18'},
                ],
                'value_assertions': [
                    {'id': '保证金', 'token': '两万四', 'chapters': ['002'],
                     'value': 24000},
                    {'id': '倒计时', 'token': '五十九天', 'chapters': ['003'],
                     'value': 59, 'countdown': {'base_value': 60}},
                ],
            }, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check(r['status'] == 'pass',
              f'干净样本应为 pass，实际 {r["status"]}；'
              f'blocking={r["blocking"]} advisory={r["advisory"]}')
        check(r['assertion_stats'] == {'date_total': 2, 'date_judged': 2,
                                       'value_total': 2, 'value_judged': 2},
              f'assertion_stats 不符：{r["assertion_stats"]}')

        # ---- 负例 2：日期断言错（F3）----
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'002': 0},
                'date_assertions': [
                    {'chapter': '002', 'token': '昨天', 'expect': '2026-10-20'},
                ],
            }, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check('F3' in {f['gate'] for f in r['blocking']} and r['status'] == 'blocked',
              f'F3 日期断言错应 blocked：{r["blocking"]}')
        # 非法日期（10-99）必须被 schema 校验拦下，exit 2（FG-12）
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'002': 0},
                'date_assertions': [
                    {'chapter': '002', 'token': '昨天', 'expect': '2026-10-99'},
                ],
            }, f, ensure_ascii=False)
        try:
            run(d2, cfg_path)
            check(False, 'expect=2026-10-99 必须抛 ConfigError')
        except ConfigError:
            pass

        # ---- 负例 3：断言 token 从正文消失（F3）----
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'001': 0},
                'date_assertions': [
                    {'chapter': '001', 'token': '后天', 'expect': '2026-10-18'},
                ],
            }, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check('F3' in {f['gate'] for f in r['blocking']},
              f'断言词消失应被 F3 抓：{r["blocking"]}')

        # ---- 负例 4：倒计时算术（F4）----
        # 先正向：offset=1，base=60 → 59 应通过
        w2('第003章_c.md', '明天再谈。倒计时还剩五十九天。\n')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'003': 1},
                'value_assertions': [
                    {'id': '倒计时', 'token': '五十九天', 'chapters': ['003'],
                     'countdown': {'base_value': 60}},
                ],
            }, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check(r['status'] in ('pass', 'advisory'),
              f'倒计时 60-1=59 应通过，实际 {r["status"]}：{r["blocking"]}')
        # 再负向：58 ≠ 59 必抓
        w2('第003章_c.md', '明天再谈。倒计时还剩五十八天。\n')
        r = run(d2, cfg_path)
        check('F4' in {f['gate'] for f in r['blocking']},
              f'倒计时 58≠59 应被 F4 抓：{r["blocking"]}')

        # ---- 负例 5：token 数值与 value 声明不符（F4）----
        w2('第003章_c.md', '明天再谈。保证金两万三。\n')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'value_assertions': [
                    {'id': '保证金', 'token': '两万三', 'chapters': ['003'],
                     'value': 24000},
                ],
            }, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check('F4' in {f['gate'] for f in r['blocking']},
              f'两万三≠24000 应被 F4 抓：{r["blocking"]}')

        # ---- 负例 6：未知断言 token → ConfigError（FG-03）----
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({
                'base_date': '2026-10-16',
                'chapter_offsets': {'001': 0},
                'date_assertions': [
                    {'chapter': '001', 'token': '大后天', 'expect': '2026-10-19'},
                ],
            }, f, ensure_ascii=False)
        try:
            run(d2, cfg_path)
            check(False, '未知 token「大后天」必须抛 ConfigError，不能静默')
        except ConfigError:
            pass

        # ---- 负例 7：空断言台账 → unverified（FG-02）----
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({'base_date': '2026-10-16',
                       'chapter_offsets': {'001': 0}}, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        check(r['status'] == 'unverified',
              f'空断言台账应 unverified，实际 {r["status"]}')
        check(r['not_executed_reason'].get('F4') == 'no-assertions',
              f'F4 未执行原因应为 no-assertions：{r["not_executed_reason"]}')

        # ---- 负例 8：F5 人名断线 / F6 重复句（ADVISORY）----
        # 「沈砚」在 001 与 004 出现、002/003 缺席 → 断线 2 章
        w2('第004章_d.md',
           '沈砚没在这一章里说话。这一段重复的句子至少十二个字才算数。'
           '这一段重复的句子至少十二个字才算数。\n')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({'name_continuity': ['沈砚']}, f, ensure_ascii=False)
        r = run(d2, cfg_path)
        adv = {f['gate'] for f in r['advisory']}
        check('F5' in adv, f'「沈砚」只出现在 001/004 应被 F5 抓：{r["advisory"]}')
        check('F6' in adv, f'重复句应被 F6 抓：{r["advisory"]}')

        # ---- F1 防误报：十字路口/三字经 不得触发 ----
        d3 = os.path.join(d, 'falsepos')
        os.makedirs(d3)
        w3 = lambda n, b: open(os.path.join(d3, n), 'w', encoding='utf-8').write(b)
        w3('第001章_x.md', '十字路口人来人往。三字经没人读了。一字之师是成语。\n')
        r = run(d3, None)
        check('F1' not in {f['gate'] for f in r['blocking']},
              f'十字路口/三字经不得触发 F1：{r["blocking"]}')

        # ---- F2 默认不禁标点；声明后才拦（AGT-04）----
        w3('第002章_y.md', '他说——走吧。「直角引号」也在。\n')
        r = run(d3, None)
        check('F2' not in {f['gate'] for f in r['blocking']},
              f'未声明 forbidden_punct 时 F2 不得拦截：{r["blocking"]}')
        with open(cfg_path, 'w', encoding='utf-8') as f:
            json.dump({'forbidden_punct': ['「', '——']}, f, ensure_ascii=False)
        r = run(d3, cfg_path)
        check('F2' in {f['gate'] for f in r['blocking']},
              f'声明后 F2 应拦截：{r["blocking"]}')

    if ok:
        print('SELFTEST PASS：F1 正负例、F2 声明启用、F3 断言/消失/未知token、'
              'F4 数值/倒计时、F5/F6、空台账 unverified、防误报 全部通过')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('chapter_dir', nargs='?')
    ap.add_argument('--config')
    ap.add_argument('--json', action='store_true')
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--allow-no-config', action='store_true',
                    help='无台账时抑制 F0 提示（新书首跑/临时校验）；'
                         '状态仍为 unverified，退出码不变')
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.chapter_dir:
        ap.error('需要章节目录，或使用 --selftest')

    if not a.config:
        cand = os.path.join(os.path.dirname(os.path.abspath(a.chapter_dir)),
                            '追踪', '_fact-assertions.json')
        a.config = cand if os.path.isfile(cand) else None
        explicit = False
    else:
        explicit = True

    try:
        r = run(a.chapter_dir, a.config,
                allow_no_config=a.allow_no_config, explicit_config=explicit)
    except ConfigError as e:
        print(f'[CONFIG ERROR] {e}', file=sys.stderr)
        return 2

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 1 if r['status'] == 'blocked' else 0

    mark = {'pass': 'PASS', 'unverified': 'UNVERIFIED',
            'advisory': 'WARN', 'blocked': 'BLOCK'}[r['status']]
    st = r['assertion_stats']
    print(f'[{mark}] 事实层闸门  ({r["chapters"]} 章)')
    print(f'  F1 字数断言 命中{r["count_claims_found"]} 核{r["count_claims_checked"]}'
          f'  F3 日期 {st["date_judged"]}/{st["date_total"]}'
          f'  F4 数值 {st["value_judged"]}/{st["value_total"]}'
          f'  模式={r["date_mode"]}')
    for f in r['blocking']:
        print(f'  BLOCK {f["gate"]} {f["chapter"]}:{f["line"]} {f["msg"]}')
    for f in r['advisory']:
        print(f'  WARN  {f["gate"]} {f["chapter"]}:{f["line"]} {f["msg"]}')
    if r['date_table']:      # unverified 也打印，供人工比对（audit FG-17）
        print('  日期换算：' + ' '.join(r['date_table'][:16]) +
              (' …' if len(r['date_table']) > 16 else ''))
    if r['status'] == 'unverified':
        print('  ⚠ 事实台账缺失或无断言：F3/F4【没有执行】，不得当作已核对。')
    print('  注意：F3 按一章一天假设换算；跨天章节看 WARN 提示，人工核对换算表。')
    return 1 if r['status'] == 'blocked' else 0


if __name__ == '__main__':
    sys.exit(main())
