#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch_positive.py — 抓纵横签约作品正例语料

流程（每步都已 curl 实测可行）：
  1. 榜单 /rank 的 Nuxt SSR 数据 → bookId 列表
  2. 详情页 book.zongheng.com/book/{id}.html → 判「已签约」+ 取分类/总字数
  3. 章节 API POST bookapi.zongheng.com/api/chapter/getChapterList → chapterViewList
     含 chapterId / chapterName / wordNums / price（price>0 为付费章）
  4. 正文页 read.zongheng.com/chapter/{bid}/{cid}.html
     **必须带 UA + Referer**，否则返回 5738B 错误页
     正文在 <div class="content"> 的 <p> 里，明文无混淆

用法:
  python fetch_positive.py --platform <zongheng 根> [--per-genre 8] [--chapters 3]

产物:
  <platform>/corpus/positive_<genre>/<书名>/ch01_<章名>.md
  <platform>/corpus/_index.json   记录 bookId/chapterId/wordNums/实际字数
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

RANK_URL = "https://www.zongheng.com/rank"
DETAIL_URL = "https://book.zongheng.com/book/{bid}.html"
CHAPTER_API = "https://bookapi.zongheng.com/api/chapter/getChapterList"
READ_URL = "https://read.zongheng.com/chapter/{bid}/{cid}.html"

# cateName 是细分分类（奇门秘术 / 东方玄幻 / 幻想修真 …），用关键词归到三个大类
GENRE_KEYWORDS = {
    "dushi":    ("都市", "奇门", "异能", "官场", "职场", "娱乐", "商战", "校园", "青春", "现实"),
    "xuanhuan": ("玄幻", "修真", "仙侠", "异世", "王朝", "奇幻", "神话", "东方", "幻想"),
    "lishi":    ("历史", "架空", "军事"),
}
GENRE_CN = {"dushi": "都市", "xuanhuan": "玄幻", "lishi": "历史"}


def classify(cate_name: str) -> str | None:
    for g, kws in GENRE_KEYWORDS.items():
        if any(k in (cate_name or "") for k in kws):
            return g
    return None

CJK = re.compile(r"[\u4e00-\u9fff]")
CONTENT_DIV = re.compile(r'<div[^>]*class="[^"]*\bcontent\b[^"]*"[^>]*>(.*?)</div>', re.S)
P_TAG = re.compile(r"<p[^>]*>(.*?)</p>", re.S)


def get(url: str, referer: str = "", timeout: int = 25) -> str:
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    req = Request(url, headers=h)
    with urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def post_form(url: str, data: dict, timeout: int = 25) -> str:
    body = urlencode(data).encode()
    req = Request(url, data=body, headers={
        "User-Agent": UA,
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": "https://book.zongheng.com/",
    })
    with urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def cjk_len(s: str) -> int:
    return len(CJK.findall(s))


# ─── 1. 榜单取 bookId ─────────────────────────────────────────────────────────

def fetch_rank_ids(limit: int = 400) -> list[str]:
    """榜单 SSR（20 个）+ 书库分页（每页 ~50 个）合并去重。

    只靠榜单不够：榜单固定 20 个，按题材一分就不足 8 本/题材。
    书库 book.zongheng.com/store/... 每页 50 本，翻页可扩大候选池。
    """
    ids = re.findall(r"bookId:(\d+)", get(RANK_URL))
    for page in range(1, 9):
        try:
            html = get(f"https://book.zongheng.com/store/c0/c0/b0/u0/p{page}/v9/s9/t0/ALL.html")
            ids += re.findall(r"/book/(\d+)\.html", html)
        except Exception:
            break
        time.sleep(0.3)
    seen, out = set(), []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out[:limit]


# ─── 2. 详情页 ────────────────────────────────────────────────────────────────

def fetch_detail(bid: str) -> dict | None:
    try:
        html = get(DETAIL_URL.format(bid=bid), referer="https://www.zongheng.com/")
    except Exception as e:
        print(f"    detail 失败 {bid}: {e}", file=sys.stderr)
        return None
    signed = "已签约" in html
    # 书名：<title>齐天(日落红尘)最新章节全本在线阅读-纵横中文网官方正版</title>
    m_title = re.search(r"<title>([^<(]+)", html)
    title = m_title.group(1).strip() if m_title else ""
    # 分类：Nuxt payload 里的 cateName":"东方玄幻"
    m_cate = re.search(r'cateName\W{0,4}([\u4e00-\u9fff]{2,8})', html)
    cate = m_cate.group(1) if m_cate else ""
    # 字数不在此页（JS 加载），由章节 API 的 tomeTotalWords 提供
    return {"bookId": bid, "title": title, "signed": signed,
            "totalWords": 0, "category": cate}


# ─── 3. 章节列表 ──────────────────────────────────────────────────────────────

def fetch_chapters(bid: str) -> tuple[list[dict], int]:
    """返回 (chapterViewList, tomeTotalWords)。字数以此为准——详情页是 JS 加载的。"""
    try:
        raw = post_form(CHAPTER_API, {"bookId": bid})
        d = json.loads(raw)
    except Exception as e:
        print(f"    chapters 失败 {bid}: {e}", file=sys.stderr)
        return [], 0
    cl = ((d.get("result") or {}).get("chapterList") or [])
    if not cl:
        return [], 0
    return (cl[0].get("chapterViewList") or []), (cl[0].get("tomeTotalWords") or 0)


# ─── 4. 正文 ──────────────────────────────────────────────────────────────────

def fetch_chapter_text(bid: str, cid: str) -> str:
    try:
        html = get(READ_URL.format(bid=bid, cid=cid),
                   referer=DETAIL_URL.format(bid=bid))
    except Exception as e:
        print(f"      正文失败 {cid}: {e}", file=sys.stderr)
        return ""
    # 不能用「<div class="content">…</div>」非贪婪匹配——页面前部有别的含 content 的 div，
    # 会在第一个 </div> 处截断（实测 inner 仅 133 字且无 <p>）。
    # 改为：定位 content 容器起点，从其后提取全部 <p>。
    i = html.find('class="content"')
    if i < 0:
        return ""
    tail = html[i:]
    # 到正文结束标记为止（下一页导航/版权区）
    for end_mark in ('</div>\n<div class="reader-line', 'class="chapter-nav"', 'id="footer"'):
        j = tail.find(end_mark)
        if j > 0:
            tail = tail[:j]
            break
    paras = P_TAG.findall(tail)
    if not paras:
        return ""
    lines = [re.sub(r"<[^>]+>", "", x).replace("&nbsp;", " ").strip() for x in paras]
    return "\n\n".join(x for x in lines if x)


# ─── 主流程 ───────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    ap.add_argument("--per-genre", type=int, default=8)
    ap.add_argument("--chapters", type=int, default=3)
    ap.add_argument("--min-words", type=int, default=300000)
    a = ap.parse_args()

    root = Path(a.platform)
    corpus = root / "corpus"
    index = {"platform": "zongheng", "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
             "source": "榜单 SSR + 详情页签约标记 + 章节 API + 正文页",
             "books": []}

    print("① 取榜单 bookId …")
    ids = fetch_rank_ids()
    print(f"   拿到 {len(ids)} 个候选")

    got = {g: 0 for g in GENRE_KEYWORDS}
    for bid in ids:
        if all(got[g] >= a.per_genre for g in GENRE_KEYWORDS):
            break
        meta = fetch_detail(bid)
        if not meta:
            continue
        if not meta["signed"]:
            continue
        gname = classify(meta["category"])
        if not gname or got[gname] >= a.per_genre:
            continue

        chs, total_words = fetch_chapters(bid)
        meta["totalWords"] = total_words
        if total_words < a.min_words:
            continue
        allfree = [c for c in chs if (c.get("price") or 0) == 0]
        # 至少 2 章免费：纵横有大量书只免费「给读者的心里话」一章（作者的话，非正文）
        if len(allfree) < 2:
            continue
        free = allfree[: a.chapters]

        safe = re.sub(r'[\\/:*?"<>|]', "_", meta["title"] or bid)[:40]
        outdir = corpus / f"positive_{gname}" / safe
        outdir.mkdir(parents=True, exist_ok=True)
        rec = {"bookId": bid, "title": meta["title"], "genre": gname,
               "category": meta["category"], "totalWords": meta["totalWords"],
               "chapters": []}
        ok = True
        for i, c in enumerate(free, 1):
            cid = str(c.get("chapterId"))
            cname = c.get("chapterName") or f"第{i}章"
            text = fetch_chapter_text(bid, cid)
            want = c.get("wordNums") or 0
            # wordNums = 含标点总字符数（实测误差 0.7–0.9%），不是纯汉字数
            have = len(re.sub(r"\s", "", text))
            if not text or (want and abs(have - want) / want > 0.05):
                print(f"      ✗ {cname} 字数异常 want={want} have={have}")
                ok = False
                break
            fn = outdir / f"ch{i:02d}_{re.sub(r'[\\\\/:*?\"<>|]', '_', cname)[:30]}.md"
            fn.write_text(f"# {cname}\n\n{text}\n", encoding="utf-8")
            rec["chapters"].append({"chapterId": cid, "name": cname,
                                    "wordNums": want, "actual": have,
                                    "file": str(fn.relative_to(root))})
            time.sleep(0.4)
        if ok and len(rec["chapters"]) >= 2:
            got[gname] += 1
            index["books"].append(rec)
            print(f"   ✓ [{gname}] {meta['title']}  {len(rec['chapters'])} 章")
        time.sleep(0.3)

    corpus.mkdir(parents=True, exist_ok=True)
    (corpus / "_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")

    print()
    total = sum(len(b["chapters"]) for b in index["books"])
    for g, n in got.items():
        print(f"  {GENRE_CN.get(g, g)}: {n} 本 / {n * a.chapters} 章")
    print(f"  合计 {len(index['books'])} 本 / {total} 章")
    return 0 if total > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
