#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_fetch_positive_tags.py — 榜单题材标签必须抽得到，且不能被状态徽章污染

**为什么要有**（2026-11-28 实测）：

`fetch_positive.py --trends` 的产物 `platforms/qimao/harness/rank-trends.json`
唯一的用途是喂 `qimao_check.py` 的 Q21「题材与当期收稿方向匹配」。
但旧实现的标签正则只抓到书页里的**第一个** `qm-tag`——那是状态徽章
「连载中」，题材标签（嵌在 `<a>` 里）一个都抓不到：

    旧：top_tags = [连载中(20), 连载中(20), ...]        ← 对 Q21 毫无用处
    新：top_genre_tags = [玄幻奇幻(9), 东方玄幻(8), 都市(6), ...]

题材标签抓不到，等于**采集工具采回来的东西对它要回答的问题一点用都没有**。

本夹具用**离线 HTML 夹具**（不联网）覆盖：
  ① 真实页面结构 → 状态徽章与题材标签**分字段**；
  ② `tags` 保持向后兼容（状态 + 题材）；
  ③ `build_trends_doc` 的 `top_genre_tags` 是**题材**聚合，不是状态；
  ④ **空样本护栏**：抓不到书 / 只抓到 <50% → 抛错，**不写空壳快照**。

跑法：
  python -X utf8 server/tests/test_fetch_positive_tags.py
  → 全过打印 FETCH_TAGS_OK 并 exit 0
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOL = Path(r"F:\小说\platforms\qimao\tools\fetch_positive.py")



def load():
    spec = importlib.util.spec_from_file_location("_fp_tags", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# 2026-11-28 实测的书页结构：题材标签是 qm-tag 内嵌 <a>，状态徽章是直接内文
REAL_PAGE = (
    '<html><head><title>盖世神医免费阅读_七猫</title>'
    '<meta name="description" content="神医下山，医绝症。"/></head><body>'
    '<div class="wrap-txt" data-v-571c9e1d><div class="title clearfix">'
    '<span class="txt">盖世神医</span>'
    '<span class="score">9.3<em>分</em></span></div>'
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
    '</div></div></body></html>'
)


def main() -> int:
    print("== 榜单题材标签抽取 ==")
    if not TOOL.is_file():
        print(f"  FAIL [找不到 {TOOL}]")
        print("FETCH_TAGS_FAILED")
        return 1
    m = load()

    # ① 状态徽章与题材标签分字段
    det = m.parse_book_detail(REAL_PAGE, "195958")
    check("状态徽章被单独识别",
          det.get("status_tags") == ["连载中", "签约作品"], str(det.get("status_tags")))
    check("题材标签被抽到（嵌在 <a> 里的那两个）",
          det.get("genre_tags") == ["都市", "都市高武"], str(det.get("genre_tags")))
    check("tags 保持向后兼容（状态 + 题材都在）",
          "连载中" in det.get("tags", []) and "都市" in det.get("tags", []),
          str(det.get("tags")))
    check("书名与简介照旧抽得到",
          det.get("title") == "盖世神医" and det.get("blurb_preview"),
          f"{det.get('title')!r} {det.get('blurb_preview')!r}")

    # ② 聚合：top_genre_tags 必须是题材，不是状态
    doc = m.build_trends_doc([det], "https://www.qimao.com/paihang/")
    genres = [t["tag"] for t in doc.get("top_genre_tags") or []]
    check("top_genre_tags 是题材标签", "都市" in genres and "都市高武" in genres, str(genres))
    check("top_genre_tags 不含状态徽章",
          "连载中" not in genres and "签约作品" not in genres, str(genres))
    check("live 标记存在（区分实时/离线）", doc.get("live") is True, str(doc.get("live")))

    # ③ 空样本护栏
    raised = False
    try:
        m._assert_trends_sample([], ["1", "2"], ["1:SSLError"], "/tmp/x.json")
    except RuntimeError as exc:
        raised = "全部抓取失败" in str(exc)
    check("空样本被护栏拦下（不写空壳快照）", raised)

    raised = False
    try:
        m._assert_trends_sample([{"title": "A"}], ["1", "2", "3", "4"], [], "/tmp/x.json")
    except RuntimeError as exc:
        raised = "<50%" in str(exc)
    check("半份样本被护栏拦下", raised)

    # ④ 护栏通过时正常放行
    try:
        m._assert_trends_sample([{"title": "A"}], ["1", "2"], [], "/tmp/x.json")
        ok = True
    except RuntimeError:
        ok = False
    check("正常样本通过护栏", ok)

    # ⑤ 网络失败要给可执行提示（不是裸异常）
    import ssl
    msg = str(m._explain_fetch_error(
        ssl.SSLError("UNEXPECTED_EOF_WHILE_READING"),
        "https://www.qimao.com/paihang/"))
    check("SSL 失败提示里给出代理用法",
          "HTTPS_PROXY" in msg and "fetch_positive.py --trends" in msg, msg[:200])

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("FETCH_TAGS_FAILED")
        return 1
    print("FETCH_TAGS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
