#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""adapter_guard.py — 注册适配层守护测试

审查依据（review-2026-10-27 §一②）：adapter 是注册外壳（绝对路径+路由 description），
repo 是源文档，两者**本来就不该全文同文**；真正的风险是没有任何测试检查：
  1. adapter 里的每条绝对路径是否仍然存在（仓库搬家 → 技能静默失效）
  2. adapter 与 repo 的 frontmatter description 是否仍同文（不同文 → 两套触发行为）

2026-11-15 扩展：
  3. 覆盖 **DSH 注册层**（~/.dsh/skills）。此前只守 ~/.workbuddy-ai/skills，
     而 DSH 会话实际加载的是 ~/.dsh/skills——那一层无人守护，写坏了不会报错。
     未在 DSH 注册的技能记 dsh_registered=false（不判失败，DSH 注册是可选的）。
  4. 路径提取改为**优先取反引号内的完整路径**。旧正则用 [^\\s...] 排除空白，
     遇到 `F:\\WorkBuddy AI\\...` 会在空格处截断成 `F:\\WorkBuddy AI\\Novel`，
     于是把存在的目录误报为 missing（假阳性），也让带空格的路径根本得不到校验。

退出码：0 = 全部通过；1 = 有失败项（JSON 里逐条列出）。
"""
import json, os, re, sys, argparse

ADAPTERS = {
    'fanqie-write': os.path.expanduser(r'~\.workbuddy-ai\skills\fanqie-write\SKILL.md'),
    'qimao-write': os.path.expanduser(r'~\.workbuddy-ai\skills\qimao-write\SKILL.md'),
    'zongheng-write': os.path.expanduser(r'~\.workbuddy-ai\skills\zongheng-write\SKILL.md'),
}
DSH_ADAPTERS = {
    'fanqie-write': os.path.expanduser(r'~\.dsh\skills\fanqie-write\SKILL.md'),
    'qimao-write': os.path.expanduser(r'~\.dsh\skills\qimao-write\SKILL.md'),
    'zongheng-write': os.path.expanduser(r'~\.dsh\skills\zongheng-write\SKILL.md'),
}
REPOS = {
    'fanqie-write': r'F:\小说\platforms\fanqie\skills\fanqie-write\SKILL.md',
    'qimao-write': r'F:\小说\platforms\qimao\skills\qimao-write\SKILL.md',
    'zongheng-write': r'F:\小说\platforms\zongheng\skills\zongheng-write\SKILL.md',
}

# 反引号内的路径是适配层的权威写法，允许内部空格（WorkBuddy AI）。
BACKTICK_PATH_RE = re.compile(r'`((?:F:\\|C:\\)[^`\n]+?)`')
# 裸路径兜底：仍排除空白，避免把正文句子误当路径。
PATH_RE = re.compile(r'F:\\小说\\[^\s`|)（，。"\'」』\n]*[^\s`|)，。"\'」』\n]')


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def get_description(text):
    m = re.match(r'^---\r?\n(.*?)\r?\n---', text, re.S)
    if not m:
        return None
    for ln in m.group(1).splitlines():
        if ln.startswith('description:'):
            return ln[len('description:'):].strip().strip('"')
    return None


def get_name(text):
    m = re.match(r'^---\r?\n(.*?)\r?\n---', text, re.S)
    if not m:
        return None
    for ln in m.group(1).splitlines():
        if ln.startswith('name:'):
            return ln[len('name:'):].strip()
    return None


def split_path(candidate):
    """返回 (检查用路径, 展示用原文)。逐段解析，不赌正则。"""
    parts = candidate.split('\\')
    n = len(parts)
    while n > 1:
        cand = '\\'.join(parts[:n])
        if os.path.exists(cand):
            # 目录命中时，若剩余部分像路径续写，把整条原文返回以便人工判读
            return cand, candidate
        n -= 1
    return candidate, candidate


def extract_paths(text):
    """反引号优先（允许内部空格），裸路径兜底。返回去重后的候选路径列表。"""
    seen, out = set(), []
    for m in BACKTICK_PATH_RE.finditer(text):
        cand = m.group(1).strip().rstrip('\\')
        # 反引号里可能是命令而非路径（含空格+参数），只收看起来像文件/目录的
        if not re.search(r'\.(md|py|json|js|mjs|txt)$', cand) and '\\' not in cand:
            continue
        if cand not in seen:
            seen.add(cand); out.append(cand)
    for m in PATH_RE.finditer(text):
        cand = m.group(0)
        if cand not in seen:
            seen.add(cand); out.append(cand)
    return out


def check_adapter(skill, adapter_path, layer):
    """校验单个适配层文件。返回 (item, failed)。"""
    item = {'skill': skill, 'layer': layer, 'adapter': adapter_path,
            'adapter_exists': False, 'missing_paths': [],
            'description_same': None, 'checked_paths': 0}
    if not os.path.isfile(adapter_path):
        item['error'] = 'adapter 文件不存在'
        return item, True
    item['adapter_exists'] = True
    text = read(adapter_path)

    # 1) 绝对路径存在性
    for cand in extract_paths(text):
        real, disp = split_path(cand)
        item['checked_paths'] += 1
        if not os.path.exists(cand):
            item['missing_paths'].append(disp)
    failed = bool(item['missing_paths'])

    # 2) description 与 repo 同文
    repo_path = REPOS[skill]
    if os.path.isfile(repo_path):
        da = get_description(text)
        dr = get_description(read(repo_path))
        item['description_same'] = (da is not None and da == dr)
        if not item['description_same']:
            failed = True
    else:
        item['description_same'] = None
        item['error_repo'] = f'repo 不存在: {repo_path}'
        failed = True
    return item, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()

    report = []
    failures = 0
    for layer, registry in (('workbuddy', ADAPTERS), ('dsh', DSH_ADAPTERS)):
        for skill, adapter_path in registry.items():
            # DSH 注册是可选的：未注册只记录，不判失败（避免把「没装」当「装坏」）
            if layer == 'dsh' and not os.path.isfile(adapter_path):
                report.append({'skill': skill, 'layer': layer,
                               'adapter': adapter_path, 'adapter_exists': False,
                               'dsh_registered': False, 'missing_paths': [],
                               'description_same': None, 'checked_paths': 0})
                continue
            item, failed = check_adapter(skill, adapter_path, layer)
            if layer == 'dsh':
                item['dsh_registered'] = True
            report.append(item)
            if failed:
                failures += 1

    result = {'ok': failures == 0, 'adapters': report}
    if a.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        for it in report:
            tag = f"{it['layer']}/{it['skill']}"
            if it.get('dsh_registered') is False:
                print(f"{tag}: 未在 DSH 注册（跳过）")
                continue
            print(f"{tag}: adapter={it['adapter_exists']} "
                  f"paths={it['checked_paths']} missing={len(it['missing_paths'])} "
                  f"desc_same={it['description_same']}")
            for p in it['missing_paths']:
                print('   MISSING', p)
        print('OVERALL', 'PASS' if result['ok'] else 'FAIL')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
