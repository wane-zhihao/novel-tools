#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集七猫榜单作品的前 N 章与公开榜单元数据（风向参照/正例语料）
接口: /qimaoapi/api/book/chapter-list?book_id=N  （无需登录）
正文: /shuku/{book_id}-{chapter_id}/ 的 .chapter-detail-article
用法:
  python fetch_positive.py [书数] [章数] [分类URL] [输出子目录]
  python fetch_positive.py --trends [--nbooks 10] [--list-url URL] [--out rank-trends.json]
  python fetch_positive.py --selftest
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.request

try:
    '⚠·—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36'
HERE = os.path.dirname(os.path.abspath(__file__))
QIMAO_ROOT = os.path.dirname(HERE)
ROOT = os.path.join(QIMAO_ROOT, 'corpus', 'positive')
DEFAULT_TRENDS_OUT = os.path.join(QIMAO_ROOT, 'harness', 'rank-trends.json')


def _explain_fetch_error(exc, url):
    """把裸的网络异常翻译成**可执行的**提示（2026-11-28 加）。

    实测：本环境直连 qimao.com 报 `SSL: UNEXPECTED_EOF_WHILE_READING`，
    裸异常看不出「这是网络/代理问题，还是解析问题」——执行方只能干瞪眼。
    这里把三种可能都写清：
      · 代理：urllib 默认 opener 含 ProxyHandler，**HTTP_PROXY / HTTPS_PROXY
        环境变量本来就生效**，不需要改代码；
      · 换机器跑同一条命令；
      · 离线自检（不联网）。
    """
    import ssl
    text = f'{type(exc).__name__}: {exc}'
    blob = f'{text} {url}'
    if isinstance(exc, ssl.SSLError) or 'SSL' in blob or 'UNEXPECTED_EOF' in blob:
        return RuntimeError(
            f'直连 {url} 失败（{text}）。\n'
            '  · 本环境可能无法直连 qimao.com：urllib 默认读取 HTTP_PROXY / HTTPS_PROXY '
            '环境变量，设好代理后重跑同一条命令即可（无需改代码）；\n'
            '  · 或在可直连的机器上执行：'
            'python platforms/qimao/tools/fetch_positive.py --trends\n'
            '  · 只想做离线自检（解析与聚合，不联网）：'
            'python platforms/qimao/tools/fetch_positive.py --selftest')
    return exc


def get(url, tries=3, timeout=25):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as exc:
            if i == tries - 1:
                raise _explain_fetch_error(exc, url) from exc
            time.sleep(1.5 * (i + 1))


def rank_books(list_url='https://www.qimao.com/paihang/'):
    page = get(list_url)
    return parse_rank_book_ids(page)


def parse_rank_book_ids(page_html):
    ids, seen = [], set()
    for m in re.finditer(r'/shuku/(\d+)/', page_html):
        b = m.group(1)
        if b not in seen:
            seen.add(b)
            ids.append(b)
    return ids


# 状态/属性徽章（不是题材标签）：单列出来，避免混进 top_tags 把题材分布搅浑
STATUS_TAGS = {'连载中', '已完结', '完结', '签约作品', '完结作品', '免费', '会员作品'}


def _extract_tags(page_html):
    """从书页抽出 (状态徽章, 题材标签) 两个列表。

    页面结构（2026-11-28 实测）：
        <div class="tags-wrap">
          <em class="qm-tag tag orange middle">连载中</em>
          <em class="qm-tag tag border middle"><em>签约作品</em></em>
          <em class="qm-tag tag border middle"><a href=".../shuku/a-203-...">都市</a></em>
        </div>

    **旧实现只抓到第一个** qm-tag（状态徽章「连载中」）——题材标签是嵌在
    `<a>` 里的，正则 `>([^<]{1,16})<` 遇到 `<a` 就断了。
    结果：`rank-trends.json` 的 `top_tags` 全是「连载中」，
    而这份文件唯一的用途是喂 `qimao_check` 的 Q21「题材与当期收稿方向匹配」——
    等于**采集工具采回来的东西对它要回答的问题一点用都没有**（实测确认）。

    做法：切出 tags-wrap 容器，按 `<em class="qm-tag` 切段，逐段剥标签取内文；
    命中 STATUS_TAGS 的算状态徽章，其余算题材标签。
    找不到容器时退回旧正则（页面改版也不至于完全失效）。
    """
    status, genre = [], []
    blocks = re.findall(r'<div class="tags-wrap"[^>]*>(.*?)</div>', page_html, re.S)
    for blk in blocks:
        for part in re.split(r'(?=<em class="qm-tag)', blk)[1:]:
            txt = html.unescape(re.sub(r'<[^>]+>', '', part)).split('<')[0]
            txt = re.sub(r'\s+', ' ', txt).strip()
            if not txt or len(txt) > 12:
                continue
            bucket = status if txt in STATUS_TAGS else genre
            if txt not in bucket:
                bucket.append(txt)
    if not status and not genre:
        for m in re.finditer(r'class="[^"]*(?:tag|label)[^"]*"[^>]*>([^<]{1,16})<', page_html):
            val = html.unescape(m.group(1)).strip()
            if not val:
                continue
            bucket = status if val in STATUS_TAGS else genre
            if val not in bucket:
                bucket.append(val)
    return status, genre


def parse_book_detail(page_html, bid=''):
    """从七猫公开作品页提取书名、标签、简介公式与字数状态（不做未观察到的签约推断）。"""
    t = re.search(r'<title>([^<]*)</title>', page_html)
    title = t.group(1).split('免费阅读')[0].split('_')[0].strip() if t else str(bid)
    status_tags, genre_tags = _extract_tags(page_html)
    tags = status_tags + [g for g in genre_tags if g not in status_tags]
    blurb_m = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)["\']', page_html, re.I)
    if not blurb_m:
        blurb_m = re.search(r'class="[^"]*(?:intro|desc|summary)[^"]*"[^>]*>(.*?)</(?:p|div)>', page_html, re.S)
    blurb = html.unescape(re.sub(r'<[^>]+>', '', blurb_m.group(1))).strip()[:240] if blurb_m else ''
    return {
        'book_id': str(bid),
        'title': title,
        'title_len': len(title),
        'tags': tags[:8],
        'status_tags': status_tags,
        'genre_tags': genre_tags,
        'blurb_preview': blurb,
        'url': f'https://www.qimao.com/shuku/{bid}/' if bid else '',
    }


def book_meta(bid):
    page = get(f'https://www.qimao.com/shuku/{bid}/')
    return parse_book_detail(page, bid)['title']


def book_meta_detail(bid):
    page = get(f'https://www.qimao.com/shuku/{bid}/')
    return parse_book_detail(page, bid)


def chapters(bid):
    d = json.loads(get(f'https://www.qimao.com/qimaoapi/api/book/chapter-list?book_id={bid}'))
    return (d.get('data') or {}).get('chapters') or []


P_RE = re.compile(r'<p[^>]*>(.*?)</p>', re.S)
TAG = re.compile(r'<[^>]+>')
ART_RE = re.compile(r'class="chapter-detail-article[^"]*"[^>]*>(.*?)</div>', re.S)


def chapter_text(bid, cid):
    page = get(f'https://www.qimao.com/shuku/{bid}-{cid}/')
    m = ART_RE.search(page)
    if not m:
        return ''
    out = []
    for p in P_RE.findall(m.group(1)):
        t = html.unescape(TAG.sub('', p)).replace('\u00a0', ' ').strip()
        if t:
            out.append(t)
    return '\n\n'.join(out)


def slug(s, n=30):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', s or '').strip('_')[:n]


def build_trends_doc(items, list_url, live=True, fetched_at=None, requested=None, failed=None):
    from collections import Counter
    tag_counter = Counter()
    genre_counter = Counter()
    for it in items:
        for tg in it.get('tags') or []:
            tag_counter[tg] += 1
        for tg in it.get('genre_tags') or []:
            genre_counter[tg] += 1
    return {
        'platform': 'qimao',
        'updated': time.strftime('%Y-%m-%d'),
        'fetched_at': fetched_at or time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        # live=True 表示这是**实时抓取**的榜单快照；离线语料快照必须写 False，
        # 否则下游会把它当成当期收稿方向（Q21 就要靠这个字段说明来源）。
        'live': bool(live),
        'list_url': list_url,
        'sample_count': len(items),
        'requested': requested if requested is not None else len(items),
        'failed': failed if failed is not None else 0,
        # top_tags 保持原语义（全部标签），top_genre_tags 是**题材标签**——
        # Q21「题材与当期收稿方向匹配」真正要看的是它。
        'top_tags': [{'tag': k, 'count': v} for k, v in tag_counter.most_common(15)],
        'top_genre_tags': [{'tag': k, 'count': v} for k, v in genre_counter.most_common(15)],
        'title_samples': [it['title'] for it in items[:20] if it.get('title')],
        'items': items,
    }


def _assert_trends_sample(items, bids, failures, out_path):
    """**空样本护栏**（2026-11-28 加）：榜单页解析成功但逐本抓取全失败时，
    旧实现会写出一份 sample_count=0 的文件——下游（qimao_check 的 Q21）
    会把它当真实快照引用。宁可**不写**，也不要写一份看起来像数据的空壳。

    拆成独立函数是为了能离线自检（collect_trends 要联网）。
    """
    if not items:
        raise RuntimeError(
            f'榜单风向采集失败：{len(bids)} 本全部抓取失败，未写出 {out_path}'
            + (f'（首个错误 {failures[0]}）' if failures else '')
            + '。不要用空快照冒充当期榜单。')
    if len(bids) and len(items) < len(bids) * 0.5:
        raise RuntimeError(
            f'榜单风向采集失败：{len(bids)} 本只抓到 {len(items)} 本（<50%），未写出 {out_path}。'
            + (f'失败 {failures[:3]}' if failures else '')
            + '。宁可缺数据，也不要半份数据。')


def collect_trends(nbooks=10, list_url='https://www.qimao.com/paihang/', out_path=DEFAULT_TRENDS_OUT):
    bids = rank_books(list_url)[:nbooks]
    items = []
    failures = []
    for bid in bids:
        try:
            meta = book_meta_detail(bid)
            chs = chapters(bid)
            free_chs = [c for c in chs if str(c.get('is_vip')) == '0'][:3]
            meta['free_sample_chapters'] = [c.get('title') for c in free_chs if c.get('title')]
            items.append(meta)
            time.sleep(0.35)
        except Exception as exc:
            failures.append(f'{bid}:{type(exc).__name__}')
            continue
    _assert_trends_sample(items, bids, failures, out_path)
    doc = build_trends_doc(items, list_url, live=True, requested=len(bids), failed=len(failures))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    genres = ', '.join(f"{t['tag']}({t['count']})" for t in doc['top_genre_tags'][:6])
    print(f'完成榜单风向采集: {len(items)} 本 -> {out_path}')
    print(f'  题材标签 TOP: {genres or "（未抽到）"}')
    if failures:
        print(f'  失败 {len(failures)} 本: {failures[:5]}')
    return doc


def selftest():
    fake_rank = '<a href="/shuku/12345/">书A</a><a href="/shuku/12345/">重复</a><a href="/shuku/67890/">书B</a>'
    ids = parse_rank_book_ids(fake_rank)
    assert ids == ['12345', '67890'], ids
    fake_detail = (
        '<title>退婚当天，我反手迎娶她小姑免费阅读_七猫</title>'
        '<meta name="description" content="订婚宴被撕毁婚书，冷艳小姑出手护短。"/>'
        '<span class="book-tag">都市</span><span class="book-tag">爽文</span>'
    )
    det = parse_book_detail(fake_detail, '12345')
    assert det['title'] == '退婚当天，我反手迎娶她小姑', det
    assert det['tags'] == ['都市', '爽文'], det
    doc = build_trends_doc([det], 'https://www.qimao.com/paihang/')
    assert doc['top_tags'][0]['tag'] == '都市' and doc['sample_count'] == 1

    # ---- 真实页面结构（2026-11-28 实测）--------------------------------
    # 题材标签是嵌在 <a> 里的，状态徽章是 <em> 直接内文；旧正则只抓到第一个。
    real_detail = (
        '<title>盖世神医免费阅读_七猫</title>'
        '<meta name="description" content="神医下山。"/>'
        '<div class="tags-wrap" data-v-571c9e1d>'
        '<em class="qm-tag tag orange middle" data-v-7edf0d87>连载中</em>'
        '<em class="qm-tag tag border middle" data-v-7edf0d87>'
        '<em data-v-7edf0d87>签约作品</em></em>'
        '<em class="qm-tag tag border middle" data-v-7edf0d87>'
        '<a href="https://www.qimao.com/shuku/a-203-a-a-a-a-a-click-1/" '
        'data-v-7edf0d87>都市</a></em>'
        '<em class="qm-tag tag border middle" data-v-7edf0d87>'
        '<a href="https://www.qimao.com/shuku/a-204-a-a-a-a-a-click-1/" '
        'data-v-7edf0d87>都市高武</a></em>'
        '</div>'
    )
    det2 = parse_book_detail(real_detail, '195958')
    assert det2['status_tags'] == ['连载中', '签约作品'], det2
    assert det2['genre_tags'] == ['都市', '都市高武'], det2
    assert '都市' in det2['tags'] and '连载中' in det2['tags'], det2
    doc2 = build_trends_doc([det2], 'https://www.qimao.com/paihang/')
    assert doc2['top_genre_tags'][0]['tag'] == '都市', doc2
    assert doc2['live'] is True and doc2['top_genre_tags'][0]['count'] == 1, doc2

    # ---- 空样本护栏（离线可测）--------------------------------------------
    raised = False
    try:
        _assert_trends_sample([], ['1', '2'], ['1:SSLError'], '/tmp/x.json')
    except RuntimeError as exc:
        raised = '全部抓取失败' in str(exc)
    assert raised, '空样本必须被护栏拦下'
    raised = False
    try:
        _assert_trends_sample([{'title': 'A'}], ['1', '2', '3', '4'], [], '/tmp/x.json')
    except RuntimeError as exc:
        raised = '<50%' in str(exc)
    assert raised, '半份样本必须被护栏拦下'

    print('SELFTEST PASS: fetch_positive rank_ids + detail + 题材标签 + 空样本护栏 + trends aggregation')
    return 0


def main():
    if '--selftest' in sys.argv:
        sys.exit(selftest())
    if '--trends' in sys.argv:
        ap = argparse.ArgumentParser()
        ap.add_argument('--trends', action='store_true')
        ap.add_argument('--nbooks', type=int, default=12)
        ap.add_argument('--list-url', default='https://www.qimao.com/paihang/')
        ap.add_argument('--out', default=DEFAULT_TRENDS_OUT)
        a = ap.parse_args()
        collect_trends(a.nbooks, a.list_url, a.out)
        return

    nbooks = int(sys.argv[1]) if len(sys.argv) > 1 else 8
    nchap = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    list_url = sys.argv[3] if len(sys.argv) > 3 else 'https://www.qimao.com/paihang/'
    subdir = sys.argv[4] if len(sys.argv) > 4 else 'positive'
    root = os.path.join(os.path.dirname(ROOT), subdir)
    os.makedirs(root, exist_ok=True)

    bids = rank_books(list_url)[:nbooks]
    print(f'榜单取 {len(bids)} 本')
    index = []
    trend_items = []
    for i, bid in enumerate(bids, 1):
        try:
            meta = book_meta_detail(bid)
            title = meta['title']
            chs = chapters(bid)
            trend_items.append(meta)
        except Exception as e:
            print(f'  [{i}] {bid} 元数据失败 {e}')
            continue
        free = [c for c in chs if str(c.get('is_vip')) == '0'][:nchap]
        if not free:
            print(f'  [{i}] {title} 无免费章')
            continue
        d = os.path.join(root, slug(title))
        os.makedirs(d, exist_ok=True)
        got = 0
        for c in free:
            try:
                txt = chapter_text(bid, c['id'])
            except Exception as e:
                print(f'    {c["title"]} 失败 {e}')
                continue
            if len(re.sub(r'\s', '', txt)) < 800:
                print(f'    {c["title"]} 太短，跳过')
                continue
            fn = f'ch{int(c["index"]):02d}_{slug(c["title"])}.md'
            with open(os.path.join(d, fn), 'w', encoding='utf-8', newline='\n') as f:
                f.write(f'---\ntitle: {c["title"]}\nbook: {title}\nbook_id: {bid}\n'
                        f'chapter_id: {c["id"]}\nplatform: qimao\nsource: rank_positive\n'
                        f'api_words: {c.get("words")}\nfetched: {time.strftime("%Y-%m-%d")}\n---\n\n'
                        f'# {c["title"]}\n\n{txt}\n')
            n = len(re.sub(r'\s', '', txt))
            index.append({'book': title, 'chapter': c['title'], 'chars': n,
                          'api_words': c.get('words'), 'file': f'{slug(title)}/{fn}'})
            got += 1
            time.sleep(0.35)
        print(f'  [{i}] {title}: {got} 章')
        time.sleep(0.4)

    with open(os.path.join(root, '_index.json'), 'w', encoding='utf-8') as f:
        json.dump({'platform': 'qimao', 'list_url': list_url, 'books': len(bids),
                   'chapters': len(index), 'items': index},
                  f, ensure_ascii=False, indent=1)
    if trend_items:
        trends_doc = build_trends_doc(trend_items, list_url)
        os.makedirs(os.path.dirname(DEFAULT_TRENDS_OUT), exist_ok=True)
        with open(DEFAULT_TRENDS_OUT, 'w', encoding='utf-8') as f:
            json.dump(trends_doc, f, ensure_ascii=False, indent=2)
    print(f'\n完成: {len(index)} 章 -> {root}')


if __name__ == '__main__':
    main()
