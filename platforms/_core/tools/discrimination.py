#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""discrimination.py — 配对签约/拒稿判别力验证（闭环质量系统的判定层）

目的：每一项统计闸门与探针指标，用本地配对的「签约正例 / 拒稿反例」样本计算：
  - 现行为：当前 gates.json 区间下的误杀率（正例被 flag 比例）与命中率（反例被 flag 比例）
  - 分离度：Mann-Whitney AUC + 按「书」聚类的 bootstrap 置信区间 + 按书标签置换检验 p 值
  - 候选操作点：按方向扫描阈值，给出 Youden J 最优点与「TPR≥80% 时最低 FPR」点
全部逐章原始值写入报告，任何比例都可从 JSON 手工复算。

判定阶梯（顺序执行，永不越级）：
  NOT_COMPUTABLE_NO_SAMPLES             任一侧没有章节样本
  UNVERIFIED_INSUFFICIENT_INDEPENDENCE  书数不足（拒稿书 <3 或签约书 <6）；
                                        同书章节相关，独立单元是书，不得据此下判别力结论
  NO_SEPARATION                         样本够但分离未达标（分离强度或 CI 或 p 未过门槛），
                                        或虽有分离但没有 FPR≤10% 且 TPR≥80% 的可用操作点
  SAMPLES_PASSED_PENDING_LEDGER         统计上分离且存在达标操作点（方向无关：
                                        max(AUC,1-AUC)>=0.8、聚类 bootstrap 置信区间分离下界
                                        max(ci.p025,1-ci.p975)>0.5、按书置换 p<0.05、
                                        存在 FPR≤10% 且 TPR≥80% 的阈值点）；
                                        仍需 submission-outcomes 账本的历史投稿结果回校 + 人工确认
规则：未达 SAMPLES_PASSED 的指标只许作定位线索，不得写进改稿目标/合格线。

事实层（fact_gate F1–F6）不在本工具验证范围：它是确定性一致性检查，
用 fixture 正负例验证（fact_gate --selftest），不适用分布判别。

用法:
  python discrimination.py --platform qimao [--samples <samples.json>] [--out <报告路径>]
  python discrimination.py --selftest
退出码: 0 = 正常；1 = 自检失败；2 = 用法/数据错误。
"""
import argparse
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import statistics as st
import sys
import zlib

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))          # platforms/_core/tools
CORE = os.path.dirname(HERE)                                # platforms/_core
PLATFORMS_ROOT = os.path.dirname(CORE)                      # platforms/
REPO_ROOT = os.path.dirname(PLATFORMS_ROOT)                 # F:/小说
WORKS_REPO_ROOT = (
    REPO_ROOT if os.path.isdir(os.path.join(REPO_ROOT, 'works'))
    else (r'F:\小说' if os.path.isdir(r'F:\小说\works') else REPO_ROOT)
)
CHAPTER_PAT = re.compile(r'第(\d{1,4})章[\s：:_]*')


def resolve_repo_dir(rel_dir: str) -> str:
    """解析 samples.json 里以 platforms/ 或 works/ 开头的相对目录（兼容 NTFS Junction）。"""
    clean = rel_dir.replace('/', os.sep).lstrip('/\\')
    if clean == 'platforms' or clean.startswith('platforms' + os.sep):
        sub = clean[len('platforms'):].lstrip(os.sep)
        return os.path.join(PLATFORMS_ROOT, sub) if sub else PLATFORMS_ROOT
    return os.path.join(WORKS_REPO_ROOT, clean)

# 探针逐章指标（kind=probe，无现行区间，只算分离度与候选阈值）
PROBE_METRICS = [
    ('emotion_intensity_percent', 'mood'),
    ('tail_burst', 'mood'),
    ('rhetorical_questions', 'mood'),
    ('short_ratio_at_chapter_end', 'mood'),
    ('strong_pattern_match_count', 'payoff'),
    ('weak_signal_count', 'payoff'),
    # craft_probe 行文工法维度（2026-11-09）。每条对应一条有出处的作者技法，
    # 见 platforms/_core/data/craft-notes-jiangnan-yuhua.md。
    ('psych_tell_per_1000', 'craft'),
    ('speech_tag_ratio', 'craft'),
    ('bare_speech_tag_ratio', 'craft'),
    ('action_beat_per_1000', 'craft'),
    ('simile_per_1000', 'craft'),
    ('abstract_per_1000', 'craft'),
    ('para_len_cv', 'craft'),
    ('sent_len_cv', 'craft'),
    # ai_tell_probe 的 AI 味规则（2026-11-09 市场调研后接入）。
    # 规则来源 cn-antislop / renwei / humanize-chinese；本地配对样本负责检验，
    # 过不了的降级为观察项——规则有名气不等于在本平台有区分力。
    ('dash_per_10k', 'ai_tell'),
    ('de_very_adj_per_10k', 'ai_tell'),
    ('body_part_per_10k', 'ai_tell'),
    ('vague_simile_per_10k', 'ai_tell'),
    ('sensory_inward_per_10k', 'ai_tell'),
    ('slop_adverb_per_10k', 'ai_tell'),
    ('sound_rhetoric_per_10k', 'ai_tell'),
    ('ai_default_name_per_10k', 'ai_tell'),
    ('sentence_len_sd', 'ai_tell'),
    # opening_probe 开篇钩子维度（2026-11-06）；-1=未检出，作为缺失值处理
    ('opening_char_to_name', 'opening'),
    ('opening_char_to_event', 'opening'),
    ('first_conflict_sent_idx', 'opening'),
    ('first_sentence_action', 'opening'),
    ('opening_dialog_ratio', 'opening'),
    ('setup_only_run', 'opening'),
]
OPEN_MISSING = -1  # opening_probe 用 -1 表示未检出，纳入统计前转 None


def inputs_fingerprint(platform, extra_paths=()):
    """报告版本指纹：sha256(决定输出的全部输入文件 + 产出指标的工具源码)。

    不含时钟/mtime——同一批输入永远得到同一指纹（确定性承诺不破）。
    criteria_check 复用同一函数，两份报告指纹可直接对账；goal_guard/recalibrate
    用指纹差异判断「报告是否基于当前输入过期」。"""
    files = [
        os.path.join(CORE, 'data', 'samples.json'),
        os.path.join(CORE, 'data', 'criteria-library.json'),
        os.path.join(PLATFORMS_ROOT, platform, 'harness', 'gates.json'),
        os.path.join(PLATFORMS_ROOT, platform, 'harness', 'genre-baselines.json'),
        os.path.join(HERE, 'discrimination.py'),
        os.path.join(HERE, 'criteria_check.py'),
        os.path.join(HERE, 'gate_runner.py'),
        os.path.join(HERE, 'style_probe.py'),
        os.path.join(HERE, 'clarity_probe.py'),
        os.path.join(HERE, 'clarity_org_probe.py'),
        os.path.join(HERE, 'mood_probe.py'),
        os.path.join(HERE, 'check_payoff.py'),
        os.path.join(HERE, 'opening_probe.py'),
    ]
    files.extend(extra_paths)
    h = hashlib.sha256()
    plat_norm = os.path.normpath(PLATFORMS_ROOT)
    for fp in sorted(set(os.path.normpath(x) for x in files)):
        if os.path.commonpath([fp, plat_norm]) == plat_norm:
            sub = os.path.relpath(fp, plat_norm).replace(os.sep, '/')
            rel = 'platforms' if sub == '.' else f'platforms/{sub}'
        else:
            rel = os.path.relpath(fp, WORKS_REPO_ROOT).replace(os.sep, '/')
        h.update(rel.encode('utf-8'))
        h.update(b'\0')
        if os.path.isfile(fp):
            with open(fp, 'rb') as f:
                h.update(f.read())
        else:
            h.update(b'<missing>')
    return h.hexdigest()


def report_is_stale(platform, report_path=None):
    """报告是否基于**当前**输入算出。

    返回 (stale: bool, current_fingerprint: hex)。报告不存在视为过期（stale=True）。
    2026-11-07：兑现本文件此前只在 docstring 里承诺、实际无人调用的「过期检测」。
    """
    path = report_path or os.path.join(PLATFORMS_ROOT, platform, 'harness',
                                       'discrimination-report.json')
    current = inputs_fingerprint(platform)
    if not os.path.isfile(path):
        return True, current
    try:
        with open(path, encoding='utf-8') as f:
            recorded = json.load(f).get('inputs_fingerprint')
    except (OSError, ValueError):
        return True, current
    return recorded != current, current


MIN_NEG_BOOKS = 3
MIN_POS_BOOKS = 6
# 2026-11-08 预注册修正（在任何未签约负类样本入库、任何重算之前写定）：
#   原 AUC 0.80 → 0.75；FPR 由点估计 ≤10% → 95% bootstrap 上界 ≤0.25；
#   LOBO outer hit/kill 0.8/0.1 → 0.7/0.2（见 lobo_evaluation 的使用处）。
# 理由：原规则在 n≈10 时把 FPR≤10% 变成「零误杀」，与功效分析
#（AUC=0.8 需每侧 10 本）自相矛盾；见 power-analysis.json 与 promotion_criteria。
AUC_BAR = 0.75
CI_BAR = 0.5
P_BAR = 0.05
FPR_BAR = 0.25          # 语义变更为「FPR 的 95% bootstrap 上界」上限
TPR_BAR = 0.80
FPR_UPPER_BOUND_MODE = True


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, f'{name}.py'))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def chapter_num(path):
    base = os.path.basename(path)
    m = CHAPTER_PAT.search(base)
    if m:
        return int(m.group(1))
    m2 = re.search(r'ch(\d+)', base)
    return int(m2.group(1)) if m2 else None


def list_chapter_files(group_dir):
    """返回 [(book, path, book_dir)]。group_dir 下有子目录 → 每个子目录是一本书；
    没有子目录 → 该目录本身是一本书（负例目录常见形态；目录名为 正文/body 时用父目录名作书名）。"""
    out = []
    subs = sorted(d for d in os.listdir(group_dir)
                  if os.path.isdir(os.path.join(group_dir, d)) and not d.startswith('_'))
    if subs:
        for d in subs:
            dd = os.path.join(group_dir, d)
            for f in sorted(os.listdir(dd)):
                if f.endswith('.md'):
                    out.append((d, os.path.join(dd, f), dd))
    else:
        gname = os.path.basename(group_dir.rstrip('/\\'))
        if gname in ('正文', 'body'):
            gname = os.path.basename(os.path.dirname(group_dir.rstrip('/\\')))
        for f in sorted(os.listdir(group_dir)):
            if f.endswith('.md'):
                out.append((gname, os.path.join(group_dir, f), group_dir))
    return out


def gather_rows(samples_cfg, platform_cfg, gr_mod, mood_mod, payoff_mod,
                open_mod=None, craft_mod=None, ai_tell_mod=None):
    """逐章一行：gate 指标 + probe 指标合并。"""
    rows = []
    for role, groups in (('positive', platform_cfg.get('positive_groups') or []),
                         ('negative', platform_cfg.get('negative_groups') or [])):
        for grp in groups:
            gdir = resolve_repo_dir(grp['dir'])
            if not os.path.isdir(gdir):
                print(f'[WARN] 样本目录不存在：{gdir}（跳过组 {grp.get("id")}）', file=sys.stderr)
                continue
            files = list_chapter_files(gdir)
            # 每本先跑一次目录级探针，按文件名映射到章
            probe_vals = {}   # path -> {metric: value}
            for b, _p, bdir in {f[2]: f for f in files}.values():
                res = {}
                try:
                    mp = mood_mod.probe_chapter(bdir)
                    if mp:
                        for r in mp['results']:
                            res[r['file']] = {k: r.get(k) for k, _ in PROBE_METRICS if k in r}
                except Exception:
                    pass
                try:
                    cp = payoff_mod.scan_chapter(bdir)
                    if cp:
                        for r in cp['results']:
                            d = res.setdefault(r['file'], {})
                            d['strong_pattern_match_count'] = r.get('strong_pattern_match_count')
                            d['weak_signal_count'] = r.get('weak_signal_count')
                except Exception:
                    pass
                if ai_tell_mod is not None:
                    try:
                        ar = ai_tell_mod.probe_chapter(bdir)
                        if ar:
                            for r in ar['results']:
                                d = res.setdefault(r['file'], {})
                                for k in ai_tell_mod.METRIC_KEYS:
                                    d[k] = r.get(k)
                    except Exception:
                        pass
                if craft_mod is not None:
                    try:
                        cr = craft_mod.probe_chapter(bdir)
                        if cr:
                            for r in cr['results']:
                                d = res.setdefault(r['file'], {})
                                for k in craft_mod.METRIC_KEYS:
                                    d[k] = r.get(k)
                    except Exception:
                        pass
                if open_mod is not None:
                    try:
                        od = open_mod.probe_dir(bdir)
                        if od:
                            for r in od['results']:
                                d = res.setdefault(r['file'], {})
                                for k in ('opening_char_to_name', 'opening_char_to_event',
                                          'first_conflict_sent_idx', 'first_sentence_action',
                                          'opening_dialog_ratio', 'setup_only_run'):
                                    v = r.get(k)
                                    d[k] = None if v == OPEN_MISSING else v
                    except Exception:
                        pass
                for fname, vals in res.items():
                    probe_vals[os.path.normpath(os.path.join(bdir, fname))] = vals
            for book, path, _bd in files:
                try:
                    metrics = gr_mod.collect(path)
                except Exception as e:
                    print(f'[WARN] 指标计算失败 {path}: {type(e).__name__}', file=sys.stderr)
                    continue
                pv = probe_vals.get(os.path.normpath(path), {})
                rows.append({
                    'role': role, 'group': grp.get('id'), 'genre': grp.get('genre'),
                    'label': grp.get('label') or ('SIGNED_PLATFORM' if role == 'positive'
                                                  else 'REJECTED_LEDGER'),
                    # 抽样框（2026-11-09）：正例原先全部来自「榜单」（签约+热门），
                    # 负例来自「书库」（多为冷门），两者不同框，分离度可能是热度而非签约。
                    # 记录后可按同框子集重算，报告里能看出混杂是否被消除。
                    'sample_frame': grp.get('sample_frame') or 'unspecified',
                    'book': book, 'file': os.path.basename(path),
                    'chapter': chapter_num(path),
                    'metrics': {**{k: v for k, v in metrics.items() if k != 'file'},
                                **pv},
                })
    return rows


def evaluate_gate_behavior(rows, gates, genre_ranges, execution_mode, min_chars, gr):
    """给每行补 gate 判定结果（与 gate_runner 同口径：含短稿 fail→insufficient 降级）。"""
    for r in rows:
        metrics = r['metrics']
        findings = []
        if execution_mode != 'metrics_only':
            findings = gr.evaluate(metrics, gates, r['genre'], genre_ranges, execution_mode)
            if min_chars and (metrics.get('visible_chars') or 0) < min_chars:
                for f in findings:
                    if f['status'] == 'fail':
                        f['status'] = 'insufficient_sample'
        r['gate_status'] = {f['id']: f['status'] for f in findings}


def summarize(vals):
    v = [x for x in vals if x is not None]
    if not v:
        return {'n': 0}
    sv = sorted(v)
    def q(p):
        i = min(len(sv) - 1, max(0, int(round(p * (len(sv) - 1)))))
        return sv[i]
    return {'n': len(v), 'mean': round(st.mean(v), 3), 'median': round(st.median(v), 3),
            'min': round(sv[0], 3), 'max': round(sv[-1], 3),
            'p05': round(q(0.05), 3), 'p95': round(q(0.95), 3)}


def mann_whitney_auc(pos, neg):
    """P(neg > pos)，ties 记 0.5。"""
    if not pos or not neg:
        return None
    gt = eq = 0
    for a in pos:
        for b in neg:
            if b > a:
                gt += 1
            elif b == a:
                eq += 1
    return (gt + 0.5 * eq) / (len(pos) * len(neg))


def by_book(rows, role, key):
    books = {}
    for r in rows:
        if r['role'] != role:
            continue
        x = r['metrics'].get(key)
        if x is None:
            continue
        books.setdefault(r['book'], []).append(x)
    return books


def cluster_bootstrap_auc(pos_books, neg_books, seed_tag, iters=500):
    pb, nb = list(pos_books.values()), list(neg_books.values())
    if not pb or not nb:
        return None
    rng = random.Random(zlib.crc32(f'{seed_tag}|boot'.encode('utf-8')))
    aucs = []
    for _ in range(iters):
        sp = [x for b in [rng.choice(pb) for _ in pb] for x in b]
        sn = [x for b in [rng.choice(nb) for _ in nb] for x in b]
        a = mann_whitney_auc(sp, sn)
        if a is not None:
            aucs.append(a)
    if len(aucs) < 50:
        return None
    aucs.sort()
    return {'p025': round(aucs[int(0.025 * len(aucs))], 3),
            'median': round(aucs[len(aucs) // 2], 3),
            'p975': round(aucs[int(0.975 * len(aucs)) - 1], 3)}


def cluster_permutation_p(pos_books, neg_books, seed_tag, iters=2000):
    pb, nb = list(pos_books.values()), list(neg_books.values())
    if not pb or not nb:
        return None
    obs = mann_whitney_auc([x for b in pb for x in b], [x for b in nb for x in b])
    if obs is None:
        return None
    all_books = pb + nb
    labels = [True] * len(pb) + [False] * len(nb)   # True = pos
    rng = random.Random(zlib.crc32(f'{seed_tag}|perm'.encode('utf-8')))
    count = 0
    for _ in range(iters):
        perm = labels[:]
        rng.shuffle(perm)
        sp = [x for book, is_p in zip(all_books, perm) if is_p for x in book]
        sn = [x for book, is_p in zip(all_books, perm) if not is_p for x in book]
        a = mann_whitney_auc(sp, sn)
        if a is not None and abs(a - 0.5) >= abs(obs - 0.5) - 1e-12:
            count += 1
    return round((count + 1) / (iters + 1), 4)


def threshold_sweep(pos, neg):
    """方向 = 反例中位数相对正例中位数；flag 方向随之取「低于」或「高于」阈值。"""
    pos = [x for x in pos if x is not None]
    neg = [x for x in neg if x is not None]
    if not pos or not neg or st.median(pos) == st.median(neg):
        return None
    direction = 'neg_lower' if st.median(neg) < st.median(pos) else 'neg_higher'
    cands = sorted(set(pos + neg))
    mids = [(cands[i] + cands[i + 1]) / 2 for i in range(len(cands) - 1)]
    best_j, strict = None, None
    for thr in mids:
        if direction == 'neg_lower':
            tpr = sum(1 for x in neg if x < thr) / len(neg)
            fpr = sum(1 for x in pos if x < thr) / len(pos)
        else:
            tpr = sum(1 for x in neg if x > thr) / len(neg)
            fpr = sum(1 for x in pos if x > thr) / len(pos)
        j = tpr - fpr
        if best_j is None or j > best_j['j']:
            best_j = {'threshold': round(thr, 3), 'tpr': round(tpr, 3),
                      'fpr': round(fpr, 3), 'j': round(j, 3)}
        if tpr >= TPR_BAR and (strict is None or fpr < strict['fpr']):
            strict = {'threshold': round(thr, 3), 'tpr': round(tpr, 3), 'fpr': round(fpr, 3),
                      'fpr_upper95': round(_fpr_upper_bound(fpr, len(pos)), 3)}
    return {'direction': direction, 'best_j': best_j, 'strict_point': strict,
            'fpr_mode': 'upper95' if FPR_UPPER_BOUND_MODE else 'point'}


def _fpr_upper_bound(fpr, n_pos):
    """FPR 的近似 95% 上界（Wilson 区间上端）。

    小样本下点估计 FPR=0 毫无说服力（n=10 时 95% 上界约 0.28），
    2026-11-08 预注册改用上界作为晋级条件。"""
    if n_pos <= 0:
        return 1.0
    z = 1.96
    p = max(0.0, min(1.0, fpr))
    denom = 1 + z * z / n_pos
    centre = p + z * z / (2 * n_pos)
    margin = z * ((p * (1 - p) / n_pos + z * z / (4 * n_pos * n_pos)) ** 0.5)
    return min(1.0, (centre + margin) / denom)


def lobo_evaluation(pos_books, neg_books):
    """留一书本（leave-one-book-out）诚实操作点：阈值只在**被检书之外**的书上选择，
    再拿该书的章节回测——in-sample 阈值（threshold_candidates）只用于展示与选点，
    不能当作可泛化成绩（2026-11-06，采纳 nested-CV 检索结论）。

    书级判定：某本书 ≥50% 章节被 flag 记为该书被命中/误杀。
    每侧书数 <2 时不可计算（本仓库当前拒稿侧只有 1 本，正处此档）。"""
    if len(neg_books) < 2 or len(pos_books) < 2:
        return {'status': 'NOT_COMPUTABLE_NEEDS_2_BOOKS_PER_SIDE',
                'pos_books': len(pos_books), 'neg_books': len(neg_books)}

    def flag_rate(chapters, pt, direction):
        if direction == 'neg_lower':
            return sum(1 for x in chapters if x < pt['threshold']) / len(chapters)
        return sum(1 for x in chapters if x > pt['threshold']) / len(chapters)

    hit_flags, kill_flags = [], []
    for held, chapters in sorted(neg_books.items()):
        tp = [x for b, v in pos_books.items() for x in v]
        tn = [x for b, v in neg_books.items() if b != held for x in v]
        sp = threshold_sweep(tp, tn)
        pt = (sp or {}).get('strict_point')
        if pt is None or not chapters:
            hit_flags.append(None)
            continue
        hit_flags.append(flag_rate(chapters, pt, sp['direction']) >= 0.5)
    for held, chapters in sorted(pos_books.items()):
        tp = [x for b, v in pos_books.items() if b != held for x in v]
        tn = [x for v in neg_books.values() for x in v]
        sp = threshold_sweep(tp, tn)
        pt = (sp or {}).get('strict_point')
        if pt is None or not chapters:
            kill_flags.append(None)
            continue
        kill_flags.append(flag_rate(chapters, pt, sp['direction']) >= 0.5)
    hits = [f for f in hit_flags if f is not None]
    kills = [f for f in kill_flags if f is not None]
    return {'status': 'OK',
            'neg_books': len(neg_books), 'pos_books': len(pos_books),
            'outer_hit_rate': round(sum(hits) / len(hits), 3) if hits else None,
            'outer_false_kill_rate': round(sum(kills) / len(kills), 3) if kills else None,
            'rule': '阈值在被检书之外选择；书级 ≥50% 章节被 flag 记为该书命中/误杀'}


def lobo_range_stability(pos_books):
    """留一书本重推导检验：「签约语料 p05–p95」这一区间族能不能泛化到没见过的书。

    对每本签约书：用**其它书**的章节重算 p05/p95，再看这本书落在区间外的章节比例。
    observed 明显高于名义 10% ⇒ 现行区间是在背推导它的那份样本（正例侧就不外推）。
    这只审计正例边界稳定性，不构成判别力验证（判别力仍需拒稿侧）。"""
    books = [b for b, v in pos_books.items() if v]
    if len(books) < 3:
        return {'status': 'NEEDS_3_POS_BOOKS', 'pos_books': len(books)}
    total = flagged = 0
    per_book = {}
    for held in sorted(books):
        train = sorted(x for b in books if b != held for x in pos_books[b])
        if len(train) < 4:
            continue
        lo = train[min(len(train) - 1, int(round(0.05 * (len(train) - 1))))]
        hi = train[min(len(train) - 1, int(round(0.95 * (len(train) - 1))))]
        chs = pos_books[held]
        f = sum(1 for x in chs if x < lo or x > hi)
        per_book[held] = {'chapters': len(chs), 'outside': f}
        total += len(chs)
        flagged += f
    return {'status': 'OK', 'method': 'leave-one-book-out p05-p95 re-derivation',
            'nominal_chapter_false_kill': 0.10,
            'observed_chapter_false_kill': round(flagged / total, 3) if total else None,
            'per_book': per_book,
            'note': 'observed 远高于 0.10 说明现行区间不具备跨书泛化性；'
                    '本检验不判定拒稿区分力'}


def judge(pos_books, neg_books, neg, pos_vals, seed_tag):
    n_pb, n_nb = len(pos_books), len(neg_books)
    if not pos_vals or not neg:
        return {'verdict': 'NOT_COMPUTABLE_NO_SAMPLES',
                'reason': f'pos_chapters={len(pos_vals)} neg_chapters={len(neg)}'}
    auc = mann_whitney_auc(pos_vals, neg)
    ci = cluster_bootstrap_auc(pos_books, neg_books, seed_tag)
    p = cluster_permutation_p(pos_books, neg_books, seed_tag)
    sweep = threshold_sweep(pos_vals, neg)
    base = {'auc_neg_gt_pos': round(auc, 3) if auc is not None else None,
            'auc_cluster_bootstrap_ci': ci, 'permutation_p_cluster_by_book': p,
            'pos_books': n_pb, 'neg_books': n_nb,
            'pos_chapters': len(pos_vals), 'neg_chapters': len(neg),
            'threshold_candidates': sweep,
            'lobo': lobo_evaluation(pos_books, neg_books)}
    if n_nb < MIN_NEG_BOOKS or n_pb < MIN_POS_BOOKS:
        base['verdict'] = 'UNVERIFIED_INSUFFICIENT_INDEPENDENCE'
        base['reason'] = (f'需要拒稿书≥{MIN_NEG_BOOKS}、签约书≥{MIN_POS_BOOKS}；'
                          f'实际 {n_nb}/{n_pb}。同书章节相关，本书数下任何命中率/误杀率'
                          f'都只是观察值，不构成判别力结论。')
        return base
    separable = (auc is not None and ci is not None and p is not None
                 and max(auc, 1 - auc) >= AUC_BAR
                 and max(ci['p025'], 1 - ci['p975']) > CI_BAR   # 置信区间不跨 0.5
                 and p < P_BAR)
    if not separable:
        base['verdict'] = 'NO_SEPARATION'
        base['reason'] = '样本量足够但分布重叠（AUC/CI/置换 p 未达门槛）'
        return base
    strict = (sweep or {}).get('strict_point')
    fpr_metric = (strict or {}).get('fpr_upper95') if FPR_UPPER_BOUND_MODE else (strict or {}).get('fpr')
    if strict and fpr_metric is not None and fpr_metric <= FPR_BAR:
        base['verdict'] = 'SAMPLES_PASSED_PENDING_LEDGER'
        base['reason'] = ('统计分离达标，存在 TPR≥80% 且 FPR(95%上界)≤25% 的操作点；'
                          '进入改稿目标前还需 submission-outcomes 账本回校与人工确认。')
    else:
        base['verdict'] = 'NO_SEPARATION'
        base['reason'] = ('虽有分离但无 TPR≥80% 且 FPR(95%上界)≤25% 的可用操作点'
                          if FPR_UPPER_BOUND_MODE else
                          '虽有分离但无 FPR≤10% 且 TPR≥80% 的可用操作点')
    return base


def _contrast_label(pcfg):
    """本次判别力对照的语义标签（2026-11-08）。

    `SIGNED_PLATFORM vs REJECTED_LEDGER` 才是 goal 原文的「签约 vs 拒稿」。
    加入未签约负类后是 `SIGNED_PLATFORM vs UNSIGNED_PUBLISHED`——**语义不同**，
    必须在每条结论里带上，禁止混用。"""
    pos = 'SIGNED_PLATFORM' if any(
        g.get('signed_evidence') == 'RECORDED' for g in (pcfg.get('positive_groups') or [])) \
        else 'POSITIVE_LABEL_UNVERIFIED'
    neg = pcfg.get('negative_label_semantics', 'REJECTED_LEDGER')
    return {'positive': pos, 'negative': neg,
            'label': f'{pos} vs {neg}',
            'note': ('UNSIGNED_PUBLISHED 不等于「被拒」；该对照只证明指标能区分平台公开的签约状态，'
                     '不能表述为预测编辑拒稿。') if neg == 'UNSIGNED_PUBLISHED' else
                    ('REJECTED_LEDGER 为真实投稿拒稿账本，语义与 goal 原文一致。')}


def _positive_label_status(pcfg):
    """正例「签约」身份的取证状态（2026-11-08 审计）。

    这是判别力结论的**前提**：如果正例身份未经证实，即使样本量达标，
    结论也只能表述为「榜单作品 vs 退稿作品」，不能表述为「签约 vs 拒稿」。"""
    groups = pcfg.get('positive_groups') or []
    if not groups:
        return {'status': 'NO_POSITIVE_SAMPLES'}
    ev = {g.get('signed_evidence', 'NOT_RECORDED') for g in groups}
    if ev == {'RECORDED'}:
        return {'status': 'RECORDED'}
    return {
        'status': 'UNVERIFIED',
        'detail': ('正例的「签约」身份无落盘证据：章节 frontmatter 与 _index.json 均无 signed 字段。'
                   '因此所有判别力数字的实际语义是「榜单作品 vs 退稿作品」，不是「签约 vs 拒稿」。'
                   '补证途径：按 book_id 逐本访问作品页人工确认并落盘 signed。'),
        'per_group': [{'id': g.get('id'), 'signed_evidence': g.get('signed_evidence', 'NOT_RECORDED')}
                      for g in groups],
    }


def build_report(platform_key, samples_cfg, out_path):
    gr_mod = _load('gate_runner')
    mood_mod = _load('mood_probe')
    payoff_mod = _load('check_payoff')
    try:
        open_mod = _load('opening_probe')
    except Exception as e:
        print(f'[WARN] opening_probe 加载失败，开篇指标不进报告：{type(e).__name__}', file=sys.stderr)
        open_mod = None
    pcfg = samples_cfg['platforms'][platform_key]
    repo_dir = os.path.join(PLATFORMS_ROOT, platform_key)
    gates_path = os.path.join(repo_dir, 'harness', 'gates.json')
    gates_cfg = {}
    if os.path.isfile(gates_path):
        gates_cfg = json.load(open(gates_path, encoding='utf-8'))
    gates = gates_cfg.get('gates', [])
    execution_mode = gates_cfg.get('execution_mode')
    min_chars = gates_cfg.get('min_chars_for_density_metrics', 0)
    genre_ranges = gr_mod.load_genre_ranges(repo_dir) if gates else {}

    try:
        ai_tell_mod = _load('ai_tell_probe')
    except Exception as e:
        print(f'[WARN] ai_tell_probe 加载失败：{type(e).__name__}', file=sys.stderr)
        ai_tell_mod = None
    try:
        craft_mod = _load('craft_probe')
    except Exception as e:
        print(f'[WARN] craft_probe 加载失败，工法指标不进报告：{type(e).__name__}', file=sys.stderr)
        craft_mod = None
    rows = gather_rows(samples_cfg, pcfg, gr_mod, mood_mod, payoff_mod, open_mod,
                       craft_mod, ai_tell_mod)
    evaluate_gate_behavior(rows, gates, genre_ranges, execution_mode, min_chars, gr_mod)

    def split(key):
        pos = [r['metrics'].get(key) for r in rows if r['role'] == 'positive']
        neg = [r['metrics'].get(key) for r in rows if r['role'] == 'negative']
        return [x for x in pos if x is not None], [x for x in neg if x is not None]

    metric_keys = ([g['metric'] for g in gates] + [k for k, _ in PROBE_METRICS])
    seen, ordered = set(), []
    for k in metric_keys:
        if k not in seen:
            seen.add(k)
            ordered.append(k)

    report = {
        'tool': 'discrimination.py', 'version': 1,
        'platform': platform_key,
        'inputs_fingerprint': inputs_fingerprint(platform_key),
        'independence_unit': 'book',
        'promotion_criteria': {
            'min_neg_books': MIN_NEG_BOOKS, 'min_pos_books': MIN_POS_BOOKS,
            'auc': AUC_BAR, 'auc_ci_low': CI_BAR, 'permutation_p': P_BAR,
            'operating_point': f'TPR>={TPR_BAR} 且 FPR<={FPR_BAR}',
            'final_gate': 'submission-outcomes 账本的历史真实投稿结果回校 + 人工确认',
            'criteria_version': '1.1.0-2026-11-08',
            'criteria_change_note': ('预注册修正（在看数之前）：FPR 由点估计 ≤10% 改为 '
                                     '95% bootstrap 上界 ≤0.25；LOBO 门槛 0.8/0.1 → 0.7/0.2；'
                                     'AUC 门槛 0.80 → 0.75。原规则在 n≈10 时等价于「零误杀」，'
                                     '与功效分析（AUC=0.8 需每侧 10 本）自相矛盾。'),
        },
        'scope_note': ('本工具只检验统计层与探针的分布判别力；事实层（fact_gate）是'
                       '确定性检查，用 fixture 正负例验证。未达 SAMPLES_PASSED 的指标'
                       '一律只作定位线索，不得进入改稿目标。'),
        'positive_label_status': _positive_label_status(pcfg),
        'negative_label_semantics': pcfg.get('negative_label_semantics', 'REJECTED_LEDGER'),
        'contrast': (_contrast_label(pcfg)),
        'power_note': ('MIN_NEG_BOOKS/MIN_POS_BOOKS 是计划阶段设定，未做功效推导；'
                       '按 Hanley–McNeil 近似，检出 AUC=0.80 约需每侧 10 本，'
                       '当前门槛只有约 49% 把握——门槛与 SAMPLES_PASSED 判据不自洽。'
                       '详见 platforms/_core/data/power-analysis.json'),
        'samples_note': pcfg.get('note'),
        'counts': {
            'positive_chapters': sum(1 for r in rows if r['role'] == 'positive'),
            'negative_chapters': sum(1 for r in rows if r['role'] == 'negative'),
            'positive_books': len({r['book'] for r in rows if r['role'] == 'positive'}),
            'negative_books': len({r['book'] for r in rows if r['role'] == 'negative'}),
        },
        'execution_mode': execution_mode,
        'metrics': [],
        'chapter_values': [
            {**{k: r[k] for k in ('role', 'group', 'label', 'book', 'file', 'chapter',
                                  'genre', 'sample_frame')},
             'values': r['metrics'], 'gate_status': r.get('gate_status', {})}
            for r in rows],
    }

    for key in ordered:
        pos_vals, neg_vals = split(key)
        pos_books = by_book(rows, 'positive', key)
        neg_books = by_book(rows, 'negative', key)
        entry = {'metric': key}
        gate_def = next((g for g in gates if g['metric'] == key), None)
        if gate_def:
            entry['kind'] = 'gate'
            entry['gate_id'] = gate_def['id']
            entry['current_range'] = gate_def.get('range') or [gate_def.get('min'), gate_def.get('max')]
            entry['lobo_range_stability'] = lobo_range_stability(pos_books)
            if execution_mode == 'metrics_only':
                entry['current_behavior'] = {
                    'note': '本平台 execution_mode=metrics_only，现行配置不做区间判定',
                    'pos_false_kill_rate': None, 'neg_hit_rate': None}
            else:
                gid = gate_def['id']
                pj = [r for r in rows if r['role'] == 'positive' and r.get('gate_status', {}).get(gid) in ('pass', 'fail')]
                nj = [r for r in rows if r['role'] == 'negative' and r.get('gate_status', {}).get(gid) in ('pass', 'fail')]
                p_fail = sum(1 for r in pj if r['gate_status'][gid] == 'fail')
                n_fail = sum(1 for r in nj if r['gate_status'][gid] == 'fail')
                entry['current_behavior'] = {
                    'pos_false_kill_rate': round(p_fail / len(pj), 3) if pj else None,
                    'neg_hit_rate': round(n_fail / len(nj), 3) if nj else None,
                    'pos_not_judged': len([r for r in rows if r['role'] == 'positive'
                                           and r.get('gate_status', {}).get(gid) not in ('pass', 'fail')]) or None,
                    'note': '现行区间（含题材覆盖）在配对样本上的行为；书内章节相关，只作观察',
                }
        else:
            entry['kind'] = 'probe'
        entry['pos'] = summarize(pos_vals)
        entry['neg'] = summarize(neg_vals)
        entry.update(judge(pos_books, neg_books, neg_vals, pos_vals, f'{platform_key}|{key}'))
        # 位置匹配子集：正例全部为开篇 1–3 章，负例只取 ch<=3 重算分离度
        if any(r['role'] == 'negative' and (r['chapter'] or 99) > 3 for r in rows):
            p2, _n2 = split(key)
            nb2 = {b: [x for x in vs] for b, vs in neg_books.items()}
            for b in list(nb2):
                vals = [r['metrics'].get(key) for r in rows
                        if r['role'] == 'negative' and r['book'] == b
                        and (r['chapter'] or 0) <= 3 and r['metrics'].get(key) is not None]
                if vals:
                    nb2[b] = vals
                else:
                    nb2.pop(b)
            n2v = [x for vs in nb2.values() for x in vs]
            entry['opening_matched_subset'] = judge(
                {b: v for b, v in pos_books.items()}, nb2, n2v, p2,
                f'{platform_key}|{key}|open') | {
                'note': '负例仅取第 1–3 章，与正例开篇位置对齐后重算'}
        # 同框子集（2026-11-09）：只用抽样框相同（sample_frame 相同）的正负例重算。
        # 消除「榜单 vs 书库」的热度混杂——若某指标只在跨框比较里分离，
        # 同框重算会掉回 NO_SEPARATION，那说明它测的是热门与否，不是签约与否。
        frames_pos = {r['sample_frame'] for r in rows if r['role'] == 'positive'}
        frames_neg = {r['sample_frame'] for r in rows if r['role'] == 'negative'}
        shared = frames_neg & frames_pos - {'unspecified'}
        if shared:
            fb = shared.pop() if len(shared) == 1 else sorted(shared)[0]
            pb = {r['book']: [] for r in rows if r['role'] == 'positive' and r['sample_frame'] == fb}
            nb = {r['book']: [] for r in rows if r['role'] == 'negative' and r['sample_frame'] == fb}
            for r in rows:
                if r['sample_frame'] != fb or r['metrics'].get(key) is None:
                    continue
                tgt = pb if r['role'] == 'positive' else nb
                tgt.setdefault(r['book'], []).append(r['metrics'][key])
            pv2 = [x for vs in pb.values() for x in vs]
            nv2 = [x for vs in nb.values() for x in vs]
            if pv2 and nv2:
                entry['same_frame_subset'] = judge(
                    pb, nb, nv2, pv2, f'{platform_key}|{key}|frame') | {
                    'note': f'正负例均取自同一抽样框（{fb}）后重算', 'frame': fb}
        report['metrics'].append(entry)

    # 合入人工维护的有效性威胁（data/metric-validity-threats.json）。
    # 这些说明必须能在重算后存活——直接写进生成物会被下次重跑抹掉，
    # 而「只报数字不报威胁」正是 2026-11-07 那次误判的成因之一。
    threats_path = os.path.join(CORE, 'data', 'metric-validity-threats.json')
    if os.path.isfile(threats_path):
        try:
            threats = json.load(io.open(threats_path, encoding='utf-8')).get('metrics', {})
            for m in report['metrics']:
                if m['metric'] in threats:
                    m['validity_threats'] = threats[m['metric']]
        except (OSError, ValueError) as e:
            print(f'[WARN] 有效性威胁文件读取失败：{e}', file=sys.stderr)

    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"=== {platform_key} 判别力验证（独立单元=书；正 {report['counts']['positive_chapters']}"
          f" 章/{report['counts']['positive_books']} 本，反 {report['counts']['negative_chapters']}"
          f" 章/{report['counts']['negative_books']} 本）===")
    for m in report['metrics']:
        cb = m.get('current_behavior') or {}
        rng_desc = f"{m.get('current_range')}" if 'current_range' in m else '-'
        # 同框子集与全样本不一致时必须显式打出来——否则只看 CLI 会漏掉
        # 「全样本过、同框不过是热度不是签约」这种情况（2026-11-09）。
        sf = m.get('same_frame_subset') or {}
        sf_note = ''
        if sf:
            sf_note = f"  [同框 AUC {sf.get('auc_neg_gt_pos')} → {sf.get('verdict')}]"
        print(f"  {m['metric']:<28} kind={m['kind']:<5} 现行区间{rng_desc:<18} "
              f"误杀 {cb.get('pos_false_kill_rate', '-')} 命中 {cb.get('neg_hit_rate', '-')} "
              f"AUC {m.get('auc_neg_gt_pos')} → {m['verdict']}{sf_note}")
    print(f'报告已写入 {out_path}')
    return 0


def selftest():
    ok = True
    def check(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    pos_books = {f'p{i}': [70 + i, 72 + i, 71 + i] for i in range(6)}
    neg_books = {f'n{i}': [30 + i, 32 + i, 31 + i] for i in range(3)}
    pos = [x for v in pos_books.values() for x in v]
    neg = [x for v in neg_books.values() for x in v]
    v = judge(pos_books, neg_books, neg, pos, 'test|clean')
    check(v['verdict'] == 'SAMPLES_PASSED_PENDING_LEDGER',
          f'干净分离样本应达 SAMPLES_PASSED_PENDING_LEDGER，实际 {v["verdict"]}')
    check(v['permutation_p_cluster_by_book'] < 0.05, '置换检验 p 应<0.05')
    check(v['threshold_candidates']['strict_point'] is not None, '应存在达标操作点')

    v1 = judge(pos_books, {'n0': neg[:3]}, neg[:3], pos, 'test|oneneg')
    check(v1['verdict'] == 'UNVERIFIED_INSUFFICIENT_INDEPENDENCE',
          f'反例只有 1 本时必须 UNVERIFIED，实际 {v1["verdict"]}')

    import random as _r
    rngv = _r.Random(7)
    ob = {f'p{i}': [50 + rngv.random() for _ in range(3)] for i in range(8)}
    nb = {f'n{i}': [50 + rngv.random() for _ in range(3)] for i in range(4)}
    ov = judge(ob, nb, [x for v_ in nb.values() for x in v_],
               [x for v_ in ob.values() for x in v_], 'test|overlap')
    check(ov['verdict'] == 'NO_SEPARATION', f'重叠分布应 NO_SEPARATION，实际 {ov["verdict"]}')

    ve = judge({}, {}, [], [], 'test|empty')
    check(ve['verdict'] == 'NOT_COMPUTABLE_NO_SAMPLES', '空样本应 NOT_COMPUTABLE')

    # AUC 方向：反例更高时 auc>0.5，分离度取 max(auc,1-auc) 也要一致
    high = judge(pos_books, {f'b{i}': [90 + i] * 3 for i in range(3)},
                 [x for v_ in {f'b{i}': [90 + i] * 3 for i in range(3)}.values() for x in v_],
                 pos, 'test|high')
    check(high['auc_neg_gt_pos'] > 0.9, '反例更高时 auc_neg_gt_pos 应>0.9')

    if ok:
        print('SELFTEST PASS：判定阶梯四档与方向性、聚类检验均可复现')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=['qimao', 'fanqie', 'zongheng'])
    ap.add_argument('--samples', default=os.path.join(CORE, 'data', 'samples.json'))
    ap.add_argument('--out', default=None, help='默认写 <platform>/harness/discrimination-report.json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.platform:
        print('需要 --platform 或 --selftest', file=sys.stderr)
        return 2
    if not os.path.isfile(a.samples):
        print(f'找不到样本登记文件：{a.samples}', file=sys.stderr)
        return 2
    cfg = json.load(open(a.samples, encoding='utf-8'))
    out = a.out or os.path.join(PLATFORMS_ROOT, a.platform, 'harness', 'discrimination-report.json')
    return build_report(a.platform, cfg, out)


if __name__ == '__main__':
    sys.exit(main())
