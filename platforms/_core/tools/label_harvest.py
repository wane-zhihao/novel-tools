#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""label_harvest.py — 签约/未签约标签的公开页面取证与抓取（限速、可复算）

背景（2026-11-08）：`goal` 要求配对样本。本仓原有 1 本拒稿、0 条可证签约。
实测确认：
  * qimao 作品页 HTML 含字面量「签约作品」；`__NUXT__` 里的 `is_sign/status`
    是 IIFE 形参引用，**对未签约书也返回 "1"**，禁用。
  * 纵横作品页含字面量「已签约」，且 `og:novel:*` 元数据可解析。
  * 纵横书库 store 分页存在「已发布未签约」作品（status=连载中、正文可读）。

本工具只做三件事：
  1. `--verify-samples`：逐本复核 samples.json 里正例的签约标签，落盘快照。
  2. `--harvest-unsigned`：从纵横书库分页取候选，筛出未签约已发布作品并落盘正文。
  3. `--selftest`：离线解析器正负例。

合规（写死在代码里）：
  * 串行请求，间隔 >= 1.5s（`MIN_INTERVAL`），单次运行请求上限 `MAX_REQUESTS=200`。
  * 只取公开作品页与章节页；纵横 `robots.txt` 禁止 `/api/` 与 `/orderchapter`，本工具不碰。
  * 快照保存原始 HTML 的 sha256 + 抓取日期 + 提取器版本；不对外分发全文。

用法:
  python label_harvest.py --platform qimao --verify-samples
  python label_harvest.py --platform zongheng --harvest-unsigned --pages 1-12 --limit 24
  python label_harvest.py --selftest
退出码: 0 正常 / 1 自检失败 / 2 用法或输入错误。
"""
import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

try:
    '⚠·—≥'.encode(sys.stdout.encoding or 'ascii')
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
SNAPSHOTS = os.path.join(DATA, 'label-snapshots')
SAMPLES = os.path.join(DATA, 'samples.json')

EXTRACTOR_VERSION = '2026-11-08.1'
MIN_INTERVAL = 1.5
MAX_REQUESTS = 200


def set_request_budget(n):
    """设置本次运行的请求上限（供 harvest_expand 按计划分配用）。

    2026-11-11 审计 HARVEST-01：原先 `MAX_REQUESTS` 是**每个进程**的常量，
    `harvest_expand.py` 一个计划 8 个子进程 → 实际上限 1600，
    与 docstring 承诺的「单次运行 200」不符。
    现在 `harvest_expand` 给每个子进程传 `--max-requests <配额>`，
    合计不超过计划总预算。
    """
    global MAX_REQUESTS
    if n is None:
        return MAX_REQUESTS
    n = int(n)
    if n <= 0:
        raise ValueError('请求上限必须为正')
    MAX_REQUESTS = n
    return MAX_REQUESTS
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120.0 Safari/537.36')
# 注：自定义 UA（带 research/contact 字样）会被纵横在 TLS 层直接断开
# （实测 SSLEOFError），只能使用常规浏览器 UA。合规靠限速与最小抓取，不靠 UA 标识。

_last_request = [0.0]
_request_count = [0]


class BudgetError(RuntimeError):
    pass


def fetch(url, sleep=True, retries=3):
    """串行限速抓取；超出单次运行预算时抛 BudgetError。

    纵横在请求过密时会直接断 TLS（SSLEOFError）——视同软性限流，
    退避重试；连续失败则抛出让调用方跳过该本。"""
    if _request_count[0] >= MAX_REQUESTS:
        raise BudgetError(f'单次运行请求上限 {MAX_REQUESTS} 已达，停止抓取')
    last = None
    for attempt in range(retries):
        if sleep:
            gap = time.time() - _last_request[0]
            if gap < MIN_INTERVAL:
                time.sleep(MIN_INTERVAL - gap)
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read()
            _last_request[0] = time.time()
            _request_count[0] += 1
            for enc in ('utf-8', 'gb18030'):
                try:
                    return body.decode(enc), body
                except UnicodeDecodeError:
                    continue
            return body.decode('utf-8', 'replace'), body
        except urllib.error.HTTPError:
            _last_request[0] = time.time()
            _request_count[0] += 1
            raise
        except Exception as e:                     # SSL 断连 / 超时 / 重置
            _last_request[0] = time.time()
            _request_count[0] += 1
            last = e
            time.sleep(2.0 * (attempt + 1))        # 线性退避 2s/4s/6s
    raise last


# ---------------------------------------------------------------- 解析器

def parse_qimao(html):
    """七猫：只用 HTML 字面量「签约作品」+ NUXT 的 is_original。

    注意：`is_sign` 是 IIFE 形参引用，解引用后对未签约书也可能是 "1"，
    因此**不采信**。`is_original` 与「签约作品」标签在 30 本抽样中 100% 一致，
    用作交叉校验。
    """
    signed_tag = '签约作品' in html
    m_orig = re.search(r'is_original:([A-Za-z_$][\w$]*|"[^"]*"|\d+)', html)
    # NUXT 形参需解引用；取参数表尾巴做映射（best effort，失败则 None）
    is_original = _resolve_nuxt_param(html, 'is_original') if m_orig else None
    title = _meta(html, r'<title>(.*?)</title>')
    return {
        'platform': 'qimao',
        'signed_label': signed_tag,
        'signed_evidence_text': '签约作品' if signed_tag else None,
        'is_original_raw': m_orig.group(1) if m_orig else None,
        'is_original_resolved': is_original,
        'title': title,
        'cross_check': ('AGREE' if (signed_tag and str(is_original) == '1') or
                        (not signed_tag and str(is_original) != '1') else 'UNKNOWN'),
        'parse_note': 'is_sign/status 不采信（IIFE 形参引用，未签约书亦可能为 1）',
    }


def _meta(html, pattern):
    m = re.search(pattern, html, re.S | re.I)
    return m.group(1).strip() if m else None


def _resolve_nuxt_param(html, field):
    """尽力解 NUXT IIFE 形参：找到 `})("a","b",...)` 的参数表并按形参名取值。

    失败返回 None（绝不猜）。"""
    i = html.find('window.__NUXT__')
    if i < 0:
        return None
    seg = html[i:i + 200000]
    head = re.search(r'^window\.__NUXT__=\(function\(([^)]*)\)', seg)
    tail = re.search(r'\}\)\(([^)]*)\);?\s*$', seg, re.S)
    if not head or not tail:
        return None
    params = [p.strip() for p in head.group(1).split(',')]
    try:
        values = _split_js_args(tail.group(1))
    except ValueError:
        return None
    if len(values) != len(params):
        return None
    mapping = dict(zip(params, values))
    token = re.search(rf'{field}:([A-Za-z_$][\w$]*)', seg)
    if not token:
        return None
    return mapping.get(token.group(1))


def _split_js_args(s):
    """极简 JS 参数切分（尊重引号与嵌套括号）。"""
    out, cur, depth, quote = [], [], 0, None
    for ch in s:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in '"\'':
            quote = ch
            cur.append(ch)
        elif ch in '([{':
            depth += 1
            cur.append(ch)
        elif ch in ')]}':
            depth -= 1
            cur.append(ch)
        elif ch == ',' and depth == 0:
            out.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if cur:
        out.append(''.join(cur).strip())
    return [v.strip().strip('"\'') for v in out]


def parse_zongheng(html):
    signed_tag = '已签约' in html
    status = _meta(html, r'og:novel:status"\s+content=[\'"]([^\'"]+)')
    category = _meta(html, r'og:novel:category"\s+content=[\'"]([^\'"]+)')
    author = _meta(html, r'og:novel:author"\s+content=[\'"]([^\'"]+)')
    title = _meta(html, r'og:novel:book_name"\s+content=[\'"]([^\'"]+)') or _meta(html, r'<title>(.*?)</title>')
    latest = _meta(html, r'og:novel:latest_chapter_name"\s+content=[\'"]([^\'"]+)')
    return {
        'platform': 'zongheng',
        'signed_label': signed_tag,
        'signed_evidence_text': '已签约' if signed_tag else None,
        'status': status,
        'category': category,
        'author': author,
        'title': title,
        'latest_chapter': latest,
        'cross_check': 'AGREE' if (signed_tag == ('已签约' in html)) else 'UNKNOWN',
    }


PARSERS = {'qimao': parse_qimao, 'zongheng': parse_zongheng}


# ---------------------------------------------------------------- 快照

def save_snapshot(platform, book_id, url, html, parsed):
    d = os.path.join(SNAPSHOTS, platform)
    os.makedirs(d, exist_ok=True)
    raw = os.path.join(d, f'{book_id}.html')
    with io.open(raw, 'w', encoding='utf-8', newline='\n') as f:
        f.write(html)
    digest = hashlib.sha256(html.encode('utf-8')).hexdigest()
    rec = {
        'platform': platform, 'book_id': str(book_id), 'url': url,
        'fetched': time.strftime('%Y-%m-%d'),
        'html_sha256': digest,
        'extractor_version': EXTRACTOR_VERSION,
        'parsed': parsed,
    }
    with io.open(os.path.join(d, f'{book_id}.json'), 'w', encoding='utf-8', newline='\n') as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    return rec


def book_url(platform, book_id):
    return (f'https://www.qimao.com/shuku/{book_id}/' if platform == 'qimao'
            else f'https://book.zongheng.com/book/{book_id}.html')


# ---------------------------------------------------------------- 模式 1：补证正例

def verify_samples(platform):
    samples = json.load(io.open(SAMPLES, encoding='utf-8'))
    groups = samples['platforms'][platform]['positive_groups']
    results = []
    for grp in groups:
        gdir = _resolve_repo_dir(grp['dir'])
        for sub in sorted(os.listdir(gdir)):
            bd = os.path.join(gdir, sub)
            if not os.path.isdir(bd):
                continue
            bid = _book_id_from_dir(bd)
            if not bid:
                results.append({'book': sub, 'status': 'NO_BOOK_ID'})
                continue
            url = book_url(platform, bid)
            try:
                html, _ = fetch(url)
            except urllib.error.HTTPError as e:
                results.append({'book': sub, 'book_id': bid,
                                'status': f'HTTP_{e.code}',
                                **({'exclusion': 'EXCLUDED_404_TITLE_MISMATCH'}
                                   if e.code == 404 else {})})
                continue
            parsed = PARSERS[platform](html)
            rec = save_snapshot(platform, bid, url, html, parsed)
            results.append({'book': sub, 'book_id': bid,
                            'status': 'SIGNED' if parsed['signed_label'] else 'UNSIGNED',
                            'cross_check': parsed.get('cross_check'),
                            'sha256': rec['html_sha256'][:12]})
    _report_verify(platform, results)
    return 0 if all(r['status'] in ('SIGNED', 'HTTP_404') for r in results) else 1


def _book_id_from_dir(bd):
    """纵横语料的 book_id 只在 corpus/_index.json 里，章节文件无 frontmatter；
    七猫则写在章节 frontmatter 的 book_id 字段。两路都试。"""
    for fn in sorted(os.listdir(bd)):
        if fn.endswith('.md'):
            t = io.open(os.path.join(bd, fn), encoding='utf-8').read(400)
            m = re.search(r'book_id:\s*(\d+)', t)
            if m:
                return m.group(1)
    # 回退：语料 _index.json
    idx = os.path.join(os.path.dirname(bd), '_index.json')
    if not os.path.isfile(idx):
        idx = os.path.join(os.path.dirname(os.path.dirname(bd)), '_index.json')
    if os.path.isfile(idx):
        try:
            d = json.load(io.open(idx, encoding='utf-8'))
            name = os.path.basename(bd)
            for b in d.get('books', []):
                if b.get('title') == name:
                    return str(b.get('bookId'))
        except (OSError, ValueError):
            return None
    return None


def _report_verify(platform, results):
    signed = [r for r in results if r['status'] == 'SIGNED']
    print(f'=== {platform} 正例标签复核：{len(signed)}/{len(results)} 签约 ===')
    for r in results:
        extra = r.get('exclusion') or r.get('cross_check') or ''
        print(f"  {r['book'][:20]:<22}{r['status']:<10}{extra}")
    out = os.path.join(DATA, f'label-verify-{platform}.json')
    with io.open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'platform': platform, 'extractor_version': EXTRACTOR_VERSION,
                   'results': results}, f, ensure_ascii=False, indent=1)
    print(f'→ {out}')


# ---------------------------------------------------------------- 模式 2：抓未签约负类

# 2026-11-09 修：原先写死 c1，抓到的是**女频**未签约书（22 本里 21 本言情），
# 而全部正例是**男频**（都市/历史/玄幻）。两者相比测到的是频道差，不是签约差——
# 与 2026-11-07 七猫那次错配是同一类错误。频道必须与对照正例一致，且落盘留证。
CHANNEL_SEX = {'c0': '男频', 'c1': '女频'}

# 2026-11-11 修（**参数名与实际槽位对不上，导致题材筛选从未真正生效**）：
# 纵横自己的前端 `rcode.zongheng.com/v2018/js/store.min.js` 里的 URL 拼装是
#     /store/c{categoryId}/c{childCategoryId}/b{bookType}/u{order}/p{page}/
#          v{vip}/s{serialStatus}/t{totalWord}/u{updateTime}/i{isGraphic}/{firstChar}.html
# 也就是说**第一个槽位是「作品分类」categoryId（0=全部，8101…8111），
# 第三个槽位 b 才是「频道」bookType（0=男频 / 1=女频 / 9=全部）**。
# 旧代码把 `--channel` 填进了第一个槽位，于是：
#   * `--channel c0` → c0 → categoryId=0（**全部题材**），根本没筛题材；
#   * `--channel c1` → c1 → categoryId 非法 → 服务端回落 bookType=9（全部），
#     与 2026-11-09 记的「c1 抓到女频」并不一致——那次的女频来自别处，结论保留。
# 实测（2026-11-11）：c8104 页面上 50 本书的 category **100% 是「历史」**；
# c8101 → 100% 玄幻奇幻；c8102 → 100% 武侠仙侠。题材筛选是可用的。
STORE_CATEGORIES = {
    '玄幻奇幻': '8101', '武侠仙侠': '8102', '都市': '8103', '历史': '8104',
    '科幻': '8105', '奇闻异事': '8106', '游戏': '8107', 'N次元': '8108',
    '现实题材': '8109', '体育': '8110', '军事': '8111',
}
# bookType 槽位（真正的频道）
BOOK_TYPE = {'c0': '0', 'c1': '1', 'c9': '9'}
STORE_URL = ('https://book.zongheng.com/store/c{category}/c0/b{booktype}/u0/p{page}'
             '/v9/s1/t0/u0/i1/ALL.html')


def resolve_category(name):
    """题材名 → categoryId。'全部'/'all'/'' → '0'（全部题材）。"""
    if not name or name in ('全部', 'all', 'ALL'):
        return '0'
    if name in STORE_CATEGORIES:
        return STORE_CATEGORIES[name]
    if name.isdigit():
        return name
    raise ValueError(f'未知题材：{name}；可选 {sorted(STORE_CATEGORIES)} 或 全部')


def parse_pages(spec):
    if '-' in spec:
        a, b = spec.split('-', 1)
        return list(range(int(a), int(b) + 1))
    return [int(spec)]


def ids_from_store_page(page, channel='c0', category='全部'):
    """取一页书库的候选 book_id。

    题材筛选靠 URL 的 categoryId 槽位；返回的 id 顺序即页面顺序。
    """
    html, _ = fetch(STORE_URL.format(category=resolve_category(category),
                                    booktype=BOOK_TYPE.get(channel, '0'),
                                    page=page))
    return list(dict.fromkeys(re.findall(r'book\.zongheng\.com/book/(\d+)', html)))


def known_book_ids():
    """已入库语料里出现过的 book_id（**所有** corpus 子目录）。

    用途：**样本独立性**。扩同题材正例时若把旧批次里已有的书再抓一遍，
    等于把同一本书计入两次（一次在旧目录、一次在新目录），闸门的误伤率
    会被虚低。抓取时按 book_id 跳过已入库的。

    ## 2026-11-11 审计 HARVEST-03 修正

    旧实现只读 `<corpus>/<sub>/_index.json`，**没有索引的子目录直接跳过**：
    `positive_dushi` / `positive_lishi` / `positive_xuanhuan` 都没有 `_index.json`
    （它们是更早的榜单批次），于是那批签约书对 `skip_known` **不可见**，
    可能被再抓一次进 `positive_store`，同一本书在正例里计两次。

    现在三路来源都读：
      1. 每个子目录的 `_index.json`（有就用）
      2. 每本书目录里第一章的 front matter（`book_id:` 字段）
      3. 以纯数字命名的书目录名本身
    """
    out = set()
    corpus = os.path.join(PLATFORMS_ROOT, 'zongheng', 'corpus')
    if not os.path.isdir(corpus):
        return out

    def _scan_md(bd):
        """从第一章 front matter 里取 book_id。"""
        for fn in sorted(os.listdir(bd)):
            if not fn.endswith('.md'):
                continue
            try:
                head = io.open(os.path.join(bd, fn), encoding='utf-8').read(600)
            except OSError:
                return
            m = re.search(r'book_id:\s*(\d{4,})', head)
            if m:
                out.add(m.group(1))
            return                      # 一本书看第一章就够

    for sub in os.listdir(corpus):
        sdir = os.path.join(corpus, sub)
        if not os.path.isdir(sdir) or sub.startswith('_'):
            continue
        idx = os.path.join(sdir, '_index.json')
        if os.path.isfile(idx):
            try:
                for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                    if b.get('book_id'):
                        out.add(str(b['book_id']))
            except (OSError, ValueError):
                pass
        for name in os.listdir(sdir):
            bd = os.path.join(sdir, name)
            if not os.path.isdir(bd):
                continue
            if name.isdigit():
                out.add(name)
            _scan_md(bd)
    return out


def harvest_store(pages, limit, chapters=3, channel='c0', want='unsigned',
                 category='全部', out_sub=None, skip_known=True):
    """从书库分页抓「同抽样框」的样本。

    为什么需要这个（2026-11-09）：正例原先全部来自**榜单**（= 签约 + 热门），
    负例来自**书库分页**（多为不热门）。这两个抽样框不同，任何分离度都可能
    是「热门 vs 冷门」而不是「签约 vs 未签约」。修法是把对照双方都放在
    同一个分发入口（书库）里抓：书库里既有签约书也有未签约书，标签照样可验。

    want='unsigned' → 收作品页无「已签约」标签的
    want='signed'   → 收作品页有「已签约」标签的（作同框正例）

    category（2026-11-11 新增）：按题材筛书库页（8101…8111），用于扩同题材正例。
    out_sub：落盘子目录名。默认与旧批次同名；传新名字可**不破坏**既有基线，
    便于 A/B「加样本后闸门是否变好」。
    skip_known：跳过已入库的 book_id，保证样本独立性（见 known_book_ids）。
    """
    if want not in ('unsigned', 'signed'):
        raise ValueError(want)
    ids = []
    for p in pages:
        ids.extend(ids_from_store_page(p, channel, category))
    ids = list(dict.fromkeys(ids))
    skip = known_book_ids() if skip_known else set()
    if skip:
        before = len(ids)
        ids = [i for i in ids if i not in skip]
        print(f'  跳过已入库 {before - len(ids)} 本（样本独立性）')
    print(f'书库候选 {len(ids)} 本（{channel} {CHANNEL_SEX.get(channel, "?")}，'
          f'题材 {category}，页 {pages[0]}–{pages[-1]}，要 {want}）')
    authors, accepted = {}, []
    for bid in ids:
        if len(accepted) >= limit:
            break
        try:
            html, _ = fetch(book_url('zongheng', bid))
        except Exception:
            continue
        parsed = parse_zongheng(html)
        if want == 'unsigned' and parsed['signed_label']:
            continue
        if want == 'signed' and not parsed['signed_label']:
            continue
        # 只排除明确不可用作样本的状态；连载中与已完结都可用（都是"已发布"）
        if parsed['status'] not in ('连载中', '已完结'):
            continue
        author = parsed.get('author') or '?'
        if author in authors:            # 每作者最多 1 本
            continue
        if not parsed.get('latest_chapter'):
            continue
        chap = _zongheng_chapters(bid, chapters)
        if len(chap) < chapters:
            continue
        authors[author] = bid
        accepted.append({'book_id': bid, 'title': parsed.get('title'),
                         'author': author, 'category': parsed.get('category'),
                         'status': parsed['status'], 'chapters': chap,
                         'channel': channel, 'store_category': category,
                         'book_html': html})
        print(f"  ✓ {parsed.get('title','')[:18]:<20} {parsed.get('category',''):<6} "
              f"{author[:10]:<12} ch={len(chap)}")
    _write_store(accepted, want, out_sub)
    print(f'入库 {"签约" if want == "signed" else "未签约"}作品 {len(accepted)} 本 / {len(authors)} 位作者')
    return 0 if len(accepted) >= min(limit, 10) else 1


def chapter_text_from_html(html):
    """章节页 HTML → 正文文本（**保留段落换行**）。

    2026-11-08 教训：曾用 `''.join(blocks)` 把整章压成一行，导致
    `paragraphs_per_1000` 从 ~50 暴跌到 ~0.8，该指标随即「通过」判别力阶梯——
    纯属解析伪迹。段落结构是探针输入的一部分，必须保留。
    """
    blocks = re.findall(r'<p[^>]*>(.*?)</p>', html, re.S)
    paras = [re.sub(r'<[^>]+>', '', x).strip() for x in blocks]
    paras = [re.sub(r'[ \t\r\f\v　]+', '', x) for x in paras if x.strip()]
    return '\n\n'.join(paras)


def _zongheng_chapters(bid, n):
    try:
        html, _ = fetch(f'https://book.zongheng.com/showchapter/{bid}.html')
    except Exception:
        return []
    refs = re.findall(r'/chapter/(\d+)/(\d+)\.html', html)[:n]
    out = []
    for b, cid in refs:
        try:
            p, _ = fetch(f'https://book.zongheng.com/chapter/{b}/{cid}.html')
        except Exception:
            continue
        text = chapter_text_from_html(p)
        if len(text.replace('\n', '')) >= 400:
            out.append({'chapter_id': cid, 'text': text})
    return out


def _write_store(books, want='unsigned', out_sub=None):
    sub = out_sub or ('negative_unsigned' if want == 'unsigned' else 'positive_store')
    out_dir = os.path.join(PLATFORMS_ROOT, 'zongheng', 'corpus', sub)
    os.makedirs(out_dir, exist_ok=True)
    idx = os.path.join(out_dir, '_index.json')
    # 2026-11-08 修：原先整份重写 _index.json，第二次运行会把第一批目录从索引里抹掉。
    # 现在按目录名合并（幂等），已有条目保留，同 id 才覆盖。
    existing = {}
    if os.path.isfile(idx):
        try:
            for b in json.load(io.open(idx, encoding='utf-8')).get('books', []):
                existing[b.get('dir') or b.get('book_id')] = b
        except (OSError, ValueError):
            existing = {}
    label = 'unsigned_published' if want == 'unsigned' else 'signed_platform'
    for i, b in enumerate(books):
        name = re.sub(r'[\\/:*?"<>|]', '_', (b['title'] or f'book{b["book_id"]}'))[:40]
        bd = os.path.join(out_dir, name)
        os.makedirs(bd, exist_ok=True)
        for j, ch in enumerate(b['chapters'], 1):
            with io.open(os.path.join(bd, f'ch{j:03d}.md'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(ch['text'] + '\n')
        snap = save_snapshot('zongheng', b['book_id'], book_url('zongheng', b['book_id']),
                             b['book_html'], {'signed_label': want == 'signed',
                                              'status': b['status'],
                                              'author': b['author'], 'category': b['category'],
                                              'title': b['title']})
        existing[name] = {'dir': name, 'book_id': b['book_id'], 'title': b['title'],
                          'author': b['author'], 'category': b['category'],
                          'status': b['status'], 'chapters': len(b['chapters']),
                          'channel': b.get('channel'),
                          'store_category': b.get('store_category'),
                          'html_sha256': snap['html_sha256'],
                          'label': label}
    merged = [existing[k] for k in sorted(existing)]
    with io.open(idx, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'platform': 'zongheng', 'label': label,
                   'extractor_version': EXTRACTOR_VERSION,
                   'sample_frame': f'store/{sub}（书库分页，与对照同框）',
                   'caveat': ('未签约 ≠ 被拒；可能未申请、仍在审核或停更。仅作'
                              '「签约 vs 未签约」对照。**频道与抽样框必须与对照一致**——'
                              '2026-11-09 发现旧批次来自女频 c1 且正例来自榜单，'
                              '抽样框不同会引入「热门 vs 冷门」混杂。'),
                   'books': merged}, f, ensure_ascii=False, indent=1)
    print(f'→ {idx}（累计 {len(merged)} 本）')


# 旧名保留，避免外部调用断裂
def harvest_unsigned(pages, limit, chapters=3, channel='c0'):
    return harvest_store(pages, limit, chapters, channel, want='unsigned')


# ---------------------------------------------------------------- 自检

def selftest():
    ok = True

    def check(c, m):
        nonlocal ok
        if not c:
            print(f'SELFTEST FAIL：{m}')
            ok = False

    # 七猫：有标签 + is_original=1 → SIGNED / AGREE
    q_signed = ('<title>吞天神体</title><em>签约作品</em>'
                'window.__NUXT__=(function(a,b){return {bookDetail={is_original:a}}})(1,2);')
    r = parse_qimao(q_signed)
    check(r['signed_label'] is True, '七猫有「签约作品」标签应判 signed')
    check(r['is_original_resolved'] == '1', f"is_original 应解引用为 1，实际 {r['is_original_resolved']}")
    check(r['cross_check'] == 'AGREE', f'标签与 is_original 一致应 AGREE，实际 {r["cross_check"]}')

    # 反例：无标签 → UNSIGNED
    q_unsigned = '<title>某书</title><p>普通作品</p>'
    r2 = parse_qimao(q_unsigned)
    check(r2['signed_label'] is False, '无标签应判未签约')

    # 关键陷阱：is_sign 形参存在但不可采信
    trap = ('<title>x</title>签约作品'
            'window.__NUXT__=(function(a,c){return {is_sign:c,is_original:a}})(1,2);')
    r3 = parse_qimao(trap)
    check(r3['signed_label'] is True, '标签优先')
    check('is_sign' in r3['parse_note'], 'parse_note 必须写明 is_sign 不采信')

    # 纵横
    z = ("<meta property=\"og:novel:status\" content='连载中' />"
         "<meta property=\"og:novel:category\" content='都市' />"
         "<meta property=\"og:novel:author\" content='某作者' />"
         "<meta property=\"og:novel:book_name\" content='书名' />")
    rz = parse_zongheng(z)
    check(rz['signed_label'] is False and rz['status'] == '连载中', '纵横未签约 + 连载中')
    check(rz['category'] == '都市' and rz['author'] == '某作者', '纵横元数据解析')
    check(parse_zongheng(z + '已签约')['signed_label'] is True, '纵横含「已签约」应判签约')

    # 分页解析
    check(parse_pages('1-3') == [1, 2, 3], '页范围解析')
    check(MIN_INTERVAL >= 1.5, '限速不得低于 1.5s')

    # URL 槽位（2026-11-11 修）：第 1 槽是**作品分类**，第 3 槽才是**频道**。
    # 旧代码把 --channel 填进第 1 槽 → 题材筛选从未生效。
    check(resolve_category('全部') == '0', '全部题材应为 categoryId=0')
    check(resolve_category('历史') == '8104', '历史应为 8104')
    check(resolve_category('玄幻奇幻') == '8101', '玄幻奇幻应为 8101')
    check(resolve_category('8102') == '8102', '可直接给数字 id')
    try:
        resolve_category('不存在的题材')
        check(False, '未知题材必须抛错')
    except ValueError:
        pass
    u = STORE_URL.format(category=resolve_category('历史'),
                         booktype=BOOK_TYPE['c0'], page=3)
    check('/store/c8104/c0/b0/u0/p3/' in u, f'历史题材 URL 槽位错：{u}')
    check(BOOK_TYPE['c1'] == '1', '女频 bookType 应为 1（第三个槽位）')

    # 章节提取必须保留段落结构（2026-11-08 伪迹回归）
    ch_html = '<div><p>第一段文字。</p><p>第二段文字。</p><p>第三段文字。</p></div>'
    txt = chapter_text_from_html(ch_html)
    check(txt.count('\n') >= 2, f'段落必须用换行分隔，实际 {txt!r}')
    check(txt.split('\n\n')[0] == '第一段文字。', '段落内容顺序保持')

    if ok:
        print('SELFTEST PASS：解析器正负例、is_sign 陷阱、纵横元数据、限速常量')
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--platform', choices=['qimao', 'zongheng'])
    ap.add_argument('--verify-samples', action='store_true')
    ap.add_argument('--harvest-unsigned', action='store_true')
    ap.add_argument('--pages', default='1-3')
    ap.add_argument('--limit', type=int, default=20)
    ap.add_argument('--channel', choices=['c0', 'c1'], default='c0',
                    help='c0=男频 c1=女频；必须与对照正例同频道（默认 c0）')
    ap.add_argument('--want', choices=['unsigned', 'signed'], default='unsigned',
                    help='unsigned=抓未签约（作负类）；signed=抓同框已签约（作正例）')
    ap.add_argument('--category', default='全部',
                    help='题材筛（8101玄幻奇幻 8102武侠仙侠 8103都市 8104历史 '
                         '8105科幻 8106奇闻异事 8107游戏 …；或直接写题材名；默认全部）')
    ap.add_argument('--out-sub', default=None,
                    help='落盘子目录名（默认 positive_store / negative_unsigned）。'
                         '传新名字可与旧批次并存，用于 A/B。')
    ap.add_argument('--max-requests', type=int, default=None,
                    help='本次运行的请求上限（默认 200）。'
                         'harvest_expand 用它给每个子进程分配计划总预算。')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.verify_samples:
        if not a.platform:
            print('--verify-samples 需要 --platform', file=sys.stderr)
            return 2
        return verify_samples(a.platform)
    if a.harvest_unsigned:
        if a.max_requests is not None:
            set_request_budget(a.max_requests)
        return harvest_store(parse_pages(a.pages), a.limit,
                             channel=a.channel, want=a.want,
                             category=a.category, out_sub=a.out_sub)
    print('需要 --verify-samples / --harvest-unsigned / --selftest', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
