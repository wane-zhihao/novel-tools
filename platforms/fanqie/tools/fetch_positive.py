#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""采集番茄榜单作品的前 N 章，作为文风锚的正例样本
用法: python fetch_positive.py <平台: fanqie> <书数> <章数>
输出: <repo>/corpus/positive/<书名>/chNN_<章名>.md
"""
import json, os, re, sys, time, html, urllib.request

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36'


def get(url, tries=3, timeout=25):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))


def rank_books():
    d = json.loads(get('https://fanqienovel.com/api/rank/list'))
    out = []
    for it in (d.get('data') or {}).get('list') or []:
        if it.get('bookId') and it.get('bookName'):
            out.append((it['bookId'], it['bookName']))
    return out


TAG = re.compile(r'<[^>]+>')
P_RE = re.compile(r'<p[^>]*>(.*?)</p>', re.S)
CONTENT_RE = re.compile(r'class="muye-reader-content[^"]*"[^>]*>(.*?)</div>', re.S)


def chapter_text(page):
    m = CONTENT_RE.search(page)
    body = m.group(1) if m else page
    paras = []
    for p in P_RE.findall(body):
        t = html.unescape(TAG.sub('', p)).replace('\u00a0', ' ').strip()
        if t:
            paras.append(t)
    return '\n\n'.join(paras)


def slug(s, n=28):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', s or '').strip('_')[:n]


def main():
    platform = sys.argv[1] if len(sys.argv) > 1 else 'fanqie'
    nbooks = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    nchap = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    root = os.path.join(r'F:\小说\platforms', platform, 'corpus', 'positive')

    books = rank_books()[:nbooks]
    print(f'榜单取 {len(books)} 本')
    index = []
    for bi, (bid, bname) in enumerate(books, 1):
        try:
            page = get(f'https://fanqienovel.com/page/{bid}')
        except Exception as e:
            print(f'  [{bi}] {bname} 书页失败 {e}')
            continue
        links = []
        seen = set()
        for m in re.finditer(r'/reader/(\d+)', page):
            cid = m.group(1)
            if cid not in seen:
                seen.add(cid)
                links.append(cid)
        # 章名（按出现顺序）
        names = re.findall(r'>第[一二三四五六七八九十百零0-9]{1,6}章[^<]{0,20}<', page)
        names = [re.sub(r'[><]', '', x).strip() for x in names]

        d = os.path.join(root, slug(bname))
        os.makedirs(d, exist_ok=True)
        got = 0
        for ci, cid in enumerate(links[:nchap]):
            try:
                txt = chapter_text(get(f'https://fanqienovel.com/reader/{cid}'))
            except Exception as e:
                print(f'    ch{ci+1} 失败 {e}')
                continue
            if len(txt) < 300:
                print(f'    ch{ci+1} 太短 {len(txt)} 字，跳过')
                continue
            name = names[ci] if ci < len(names) else f'第{ci+1}章'
            fn = f'ch{ci+1:02d}_{slug(name)}.md'
            with open(os.path.join(d, fn), 'w', encoding='utf-8', newline='\n') as f:
                f.write(f'---\ntitle: {name}\nbook: {bname}\nbook_id: {bid}\nchapter_id: {cid}\n'
                        f'platform: fanqie\nsource: rank_positive\nfetched: {time.strftime("%Y-%m-%d")}\n---\n\n'
                        f'# {name}\n\n{txt}\n')
            got += 1
            index.append({'book': bname, 'chapter': name, 'chars': len(re.sub(r'\s', '', txt)), 'file': f'{slug(bname)}/{fn}'})
            time.sleep(0.4)
        print(f'  [{bi}] {bname}: {got} 章')
        time.sleep(0.5)

    with open(os.path.join(root, '_index.json'), 'w', encoding='utf-8') as f:
        json.dump({'platform': platform, 'books': len(books), 'chapters': len(index), 'items': index}, f,
                  ensure_ascii=False, indent=1)
    print(f'\n完成: {len(index)} 章 -> {root}')


if __name__ == '__main__':
    main()
