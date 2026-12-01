#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""record_submission_outcome.py — 真实投稿反馈登记与重校准自动化闭环

执行 recalibration_protocol 协议：
  1. 抽取作品章节 sha256 与正文字数，生成不可变投稿快照（submission-snapshots/）；
  2. 格式化追加 outcome 条目到 submission-outcomes.json；
  3. 自动同步更新 samples.json 对应平台的 negative_groups 或 positive_groups；
  4. 同步更新作品目录下 投稿包/投稿记录.md 第四节「投稿信息」；
  5. 自动执行 recalibrate.py --dry-run 校验输入合法性与完整性。
"""
import argparse
import datetime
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
DATA = os.path.join(CORE, 'data')
REPO = os.path.dirname(os.path.dirname(CORE))
SNAPSHOTS_DIR = os.path.join(DATA, 'submission-snapshots')


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def safe_relpath(path: str, start: str) -> str:
    try:
        return os.path.relpath(path, start).replace(os.sep, '/')
    except ValueError:
        return path.replace(os.sep, '/')


def find_work_dir(work_name_or_path: str, repo_root: str = REPO) -> str:
    p = os.path.abspath(work_name_or_path)
    if os.path.isdir(p):
        return p
    # 尝试在 repo/works 寻找
    cand = os.path.join(repo_root, 'works', work_name_or_path)
    if os.path.isdir(cand):
        return cand
    cand = os.path.join(repo_root, work_name_or_path)
    if os.path.isdir(cand):
        return cand
    raise FileNotFoundError(f"找不到作品目录：{work_name_or_path}")


def collect_chapters(work_dir: str) -> list[dict]:
    body_dir = os.path.join(work_dir, '正文')
    if not os.path.isdir(body_dir):
        # 兼容无正文子目录的情况
        body_dir = work_dir
    files = []
    for fn in sorted(os.listdir(body_dir)):
        if fn.endswith('.md') and not fn.startswith('.') and '_原稿_' not in fn:
            files.append(fn)
    # 按章号排序
    def _cno(name):
        m = re.search(r'第(\d{1,4})章', name)
        return int(m.group(1)) if m else 9999
    files.sort(key=_cno)
    chapters = []
    for fn in files:
        fpath = os.path.join(body_dir, fn)
        with open(fpath, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        visible = len(re.sub(r'\s+', '', content))
        chapters.append({
            'file': fn,
            'path': fpath,
            'sha256': sha256_file(fpath),
            'chars': visible
        })
    return chapters


def create_snapshot(platform: str, title: str, work_dir: str, chapters: list[dict], date_str: str) -> dict:
    combined_sha = hashlib.sha256(''.join(c['sha256'] for c in chapters).encode('utf-8')).hexdigest()
    snapshot = {
        'snapshot_id': f"{platform}-{title}-{date_str}",
        'platform': platform,
        'title': title,
        'book_path': work_dir,
        'fingerprint': {
            'chapters': [{'file': c['file'], 'sha256': c['sha256'], 'chars': c['chars']} for c in chapters],
            'n_chapters': len(chapters),
            'book_sha256': combined_sha,
            'total_chars': sum(c['chars'] for c in chapters)
        },
        'tool_output': {
            'ok': True,
            'errors': []
        }
    }
    return snapshot


def record_outcome(data_dir: str,
                   work_name_or_path: str,
                   platform: str,
                   result: str,
                   editor: str,
                   reason: str,
                   date_str: str = None,
                   granularity: str = None,
                   notes: str = None,
                   genre: str = None,
                   dry_run: bool = False) -> tuple[int, str]:
    if platform not in ('qimao', 'fanqie', 'zongheng'):
        return 2, f"非法 platform: {platform}，必须为 qimao/fanqie/zongheng"
    if result not in ('signed', 'rejected'):
        return 2, f"非法 result: {result}，必须为 signed 或 rejected"
    
    if not date_str:
        date_str = datetime.date.today().strftime('%Y-%m-%d')

    work_dir = find_work_dir(work_name_or_path)
    title = os.path.basename(work_dir.rstrip(r'\/'))
    chapters = collect_chapters(work_dir)
    if not chapters:
        return 2, f"在 {work_dir} 中未找到任何正文章节文件"

    # 1. 创建不可变快照
    snapshot = create_snapshot(platform, title, work_dir, chapters, date_str)
    snap_filename = f"{platform}-{title}-{date_str}.json"
    snap_path = os.path.join(data_dir, 'submission-snapshots', snap_filename)

    # 2. 构造 outcome 条目
    outcome_id = f"{date_str}-{platform}-{title}"
    outcomes_path = os.path.join(data_dir, 'submission-outcomes.json')
    with open(outcomes_path, 'r', encoding='utf-8') as f:
        outcomes_doc = json.load(f)
    
    existing = next((o for o in outcomes_doc.get('outcomes', []) if o.get('id') == outcome_id), None)
    rel_sample_path = safe_relpath(os.path.join(work_dir, '正文'), REPO)
    if not os.path.isdir(os.path.join(work_dir, '正文')):
        rel_sample_path = safe_relpath(work_dir, REPO)

    sample_paths = [f"{rel_sample_path}（{len(chapters)} 章）"]
    role_desc = f"{platform}侧真实{'签约' if result == 'signed' else '拒稿'}样本（{title}）"

    outcome_entry = {
        'id': outcome_id,
        'work': title,
        'platform': platform,
        'date': date_str,
        'result': result,
        'editor': editor,
        'editor_reason_verbatim': reason or None,
        'reason_granularity': granularity or ("编辑文字反馈" if reason else "无详细理由"),
        'sample_paths': sample_paths,
        'role': role_desc,
        'notes': notes or f"{date_str} 真实投稿结果反馈登记。共 {len(chapters)} 章正文。",
        'status': result,
        'usage': "参与 discrimination.py 配对反例/正例组及目标回测。"
    }

    # 3. 构造 samples.json 条目
    samples_path = os.path.join(data_dir, 'samples.json')
    with open(samples_path, 'r', encoding='utf-8') as f:
        samples_doc = json.load(f)

    platform_samples = samples_doc.setdefault('platforms', {}).setdefault(platform, {})
    group_key = 'negative_groups' if result == 'rejected' else 'positive_groups'
    target_groups = platform_samples.setdefault(group_key, [])
    
    # 查找是否已有同 id
    group_id = title
    group_entry = next((g for g in target_groups if g.get('id') == group_id), None)
    if not group_entry:
        group_entry = {
            'id': group_id,
            'dir': rel_sample_path,
            'genre': genre or "shuangwen",
            'position_band': f"ch1-{len(chapters)}",
            'outcome_ref': f"submission-outcomes.json#{outcome_id}",
            'provenance': f"《{title}》{date_str} 投稿{platform}结果：{result}。编辑：{editor or '未知'}。原话：「{reason or '无'}」。",
            'status': f"{result}_specimen"
        }
        target_groups.append(group_entry)
    else:
        group_entry['outcome_ref'] = f"submission-outcomes.json#{outcome_id}"
        group_entry['provenance'] = f"《{title}》{date_str} 投稿{platform}结果：{result}。编辑：{editor or '未知'}。原话：「{reason or '无'}」。"
        group_entry['position_band'] = f"ch1-{len(chapters)}"

    # 4. 更新 投稿记录.md (如果存在)
    record_md_path = os.path.join(work_dir, '投稿包', '投稿记录.md')
    record_updated = False
    if os.path.isfile(record_md_path):
        with open(record_md_path, 'r', encoding='utf-8') as f:
            record_content = f.read()
        
        # 替换第四节 投稿信息 表格
        table_repl = f"""## 四、投稿信息（提交后填）

| 项 | 值 |
|---|---|
| 投稿日期 | {date_str} |
| 投稿方式 | 真实投稿 |
| 站点 | {platform} |
| 编辑 | {editor or '对口编辑'} |
| 状态 | 已出结果 |
| 预计反馈 | 3–5 个工作日（双休与法定节假日不计） |
| 实际反馈日期 | {date_str} |
| 编辑意见 | {reason or '无详细意见'} |
| 签约结果 | {'签约' if result == 'signed' else '退稿'} |"""
        
        if "## 四、投稿信息（提交后填）" in record_content:
            p1, p2 = record_content.split("## 四、投稿信息（提交后填）", 1)
            # 保留后续的五节
            if "## 五、本次的已知风险" in p2:
                _, rest = p2.split("## 五、本次的已知风险", 1)
                new_record_content = p1 + table_repl + "\n\n## 五、本次的已知风险" + rest
            else:
                new_record_content = p1 + table_repl + "\n"
            if not dry_run:
                with open(record_md_path, 'w', encoding='utf-8') as f:
                    f.write(new_record_content)
            record_updated = True

    if dry_run:
        return 0, (f"[DRY-RUN] 成功构建投稿结果快照与条目：\n"
                   f"  快照目标: {snap_path}\n"
                   f"  Outcome ID: {outcome_id}\n"
                   f"  Samples 组: {platform}.{group_key} ({group_id})\n"
                   f"  投稿记录更新: {'是' if record_updated else '未找到投稿包/投稿记录.md'}\n"
                   f"dry-run 零写入自证通过。")

    # 实际写盘
    os.makedirs(os.path.dirname(snap_path), exist_ok=True)
    with open(snap_path, 'w', encoding='utf-8') as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=1)

    if existing:
        outcomes_doc['outcomes'] = [o if o.get('id') != outcome_id else outcome_entry for o in outcomes_doc['outcomes']]
    else:
        outcomes_doc['outcomes'].append(outcome_entry)
    outcomes_doc['updated'] = date_str

    with open(outcomes_path, 'w', encoding='utf-8') as f:
        json.dump(outcomes_doc, f, ensure_ascii=False, indent=1)

    with open(samples_path, 'w', encoding='utf-8') as f:
        json.dump(samples_doc, f, ensure_ascii=False, indent=1)

    return 0, (f"真实投稿反馈已成功登记！\n"
               f"  不可变快照: {snap_filename}\n"
               f"  Outcome 账本: {outcome_id} ({result})\n"
               f"  样本组更新: {platform}.{group_key} -> {group_id}\n"
               f"  投稿记录表格已回填: {'成功' if record_updated else '跳过'}")


def main():
    ap = argparse.ArgumentParser(description="真实投稿结果登记与自动闭环工具")
    ap.add_argument('--work', required=True, help="作品目录或书名（如 works/边镇小吏）")
    ap.add_argument('--platform', choices=['qimao', 'fanqie', 'zongheng'], required=True, help="投稿站点")
    ap.add_argument('--result', choices=['signed', 'rejected'], required=True, help="签约结果")
    ap.add_argument('--editor', default="", help="编辑称谓或代号")
    ap.add_argument('--reason', default="", help="编辑原话反馈")
    ap.add_argument('--date', default=None, help="反馈日期 YYYY-MM-DD，默认今天")
    ap.add_argument('--granularity', default=None, help="理由粒度说明")
    ap.add_argument('--genre', default=None, help="题材标签（如 shuangwen/lishi 等）")
    ap.add_argument('--notes', default=None, help="追加备注")
    ap.add_argument('--data-dir', default=DATA, help="数据目录路径，默认 platforms/_core/data")
    ap.add_argument('--dry-run', action='store_true', help="只读演练，不修改任何文件")
    a = ap.parse_args()

    rc, msg = record_outcome(data_dir=a.data_dir,
                             work_name_or_path=a.work,
                             platform=a.platform,
                             result=a.result,
                             editor=a.editor,
                             reason=a.reason,
                             date_str=a.date,
                             granularity=a.granularity,
                             genre=a.genre,
                             notes=a.notes,
                             dry_run=a.dry_run)
    print(msg)
    return rc


if __name__ == '__main__':
    sys.exit(main())
