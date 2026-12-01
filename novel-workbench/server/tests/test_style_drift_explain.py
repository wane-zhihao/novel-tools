#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_style_drift_explain.py — 漂移定位必须指得到具体段落，且不改变判定

**为什么要有**（2026-12-01）：

`style_drift.py` 原本只输出一个标量：「第8→9章距离 3.899」。
作者看到这个数仍然不知道该改哪一句——《边镇小吏》的编辑原话正是
「文笔在风格上不够统一」，而工具只给了个数字。

`--explain` 把维度贡献落回具体段落 + 原文摘录。本夹具守三件事：

① **向后兼容**：不传 `--explain` 时输出与旧版一致（不多字段、不改数值）；
② **定位有效**：`--explain` 给出的段落，其摘录必须能在原文里找到；
③ **不越权**：`--explain` 不得改变距离计算与任何判定。

跑法：
  python -X utf8 server/tests/test_style_drift_explain.py
  → 全过打印 STYLE_DRIFT_EXPLAIN_OK 并 exit 0
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
TOOLS = Path(r"F:\小说\platforms\_core\tools")
sys.path.insert(0, str(SCRIPTS))

from _testkit import make_check

FAILS, check = make_check()

DRIFT = TOOLS / "style_drift.py"

# 两章风格刻意拉开：A 全是短句+感叹号，B 全是长句+逗号
CH_A = (
    "他站住了！\n\n"
    "刀在手上！\n\n"
    "血流下来！\n\n"
    "他没退！\n\n"
) * 25
CH_B = (
    "他缓缓地站住，把刀握在手里，看着远处那条路，心里想着很多过去的事情，"
    "觉得一切都已经远了，也许再也回不去了。\n\n"
    "风从山谷里吹过来，带着草木的气味，还有一点湿润的凉意，"
    "让人想起很多年以前的某个傍晚，那时候一切都还没有发生。\n\n"
) * 25

# 双侧定位用例：两章都是**成段叙述**（单段汉字数远超 20），
# 保证 explain_pair 的 chapter_a / chapter_b 两条分支都被走到。
# C 用大量感叹号，D 一个都没有——excl_per_1000 必然成为主因。
CH_C = (
    "他一步跨进门，把刀重重拍在桌上，屋里所有人都愣住了，"
    "连茶碗里的水都晃出来！\n\n"
    "账房先生脸色发白，手里的笔掉在地上，"
    "他从来没有见过这样的阵仗！\n\n"
) * 25
CH_D = (
    "他走进门，把刀放在桌上，屋里的人都安静下来，"
    "茶碗里的水纹丝不动，只有窗外的风声。\n\n"
    "账房先生放下笔，抬头看了他一眼，"
    "然后把账本合上，推到桌子中间。\n\n"
) * 25


def write_book(root: Path) -> Path:
    book = root / "book"
    body = book / "正文"
    body.mkdir(parents=True)
    (body / "第001章_甲.md").write_text(CH_A, encoding="utf-8")
    (body / "第002章_乙.md").write_text(CH_B, encoding="utf-8")
    return book


def run(*args):
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(DRIFT), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace")


def main() -> int:
    print("== 漂移定位：指得到段落，且不改变判定 ==")
    if not DRIFT.is_file():
        print(f"  FAIL [style_drift.py 不在：{DRIFT}]")
        print("STYLE_DRIFT_EXPLAIN_FAILED")
        return 1

    root = Path(tempfile.mkdtemp(prefix="sdx_"))
    try:
        book = write_book(root)

        # ① 不带 --explain：JSON 里不应有 explain 字段
        j_plain = root / "plain.json"
        r1 = run("--book", str(book), "--json", str(j_plain))
        check("不带 --explain 正常退出", r1.returncode == 0,
              (r1.stdout or "")[-200:] + (r1.stderr or "")[-200:])
        plain = json.loads(j_plain.read_text(encoding="utf-8"))
        check("旧版字段仍在（chapters/pairs/max）",
              {"chapters", "pairs", "max"} <= set(plain),
              str(set(plain)))
        check("不带 --explain 时不产生 explain 字段",
              "explain" not in (plain["pairs"][0] if plain["pairs"] else {}),
              "未加参数却多出了 explain")

        # ② 带 --explain：每对都要有 explain，且段落摘录可回原文核对
        j_exp = root / "exp.json"
        r2 = run("--book", str(book), "--explain", "--json", str(j_exp))
        check("带 --explain 正常退出", r2.returncode == 0,
              (r2.stdout or "")[-200:] + (r2.stderr or "")[-200:])
        exp = json.loads(j_exp.read_text(encoding="utf-8"))
        pair = exp["pairs"][0]
        check("带 --explain 时产生 explain 字段", "explain" in pair, str(set(pair)))

        located = pair.get("explain") or []
        check("至少定位到 1 个维度", len(located) >= 1, f"只有 {len(located)} 条")

        # **真实边界**：本例 A 章是 4 字短句堆叠，单段汉字数低于
        # `para_value` 的 8 字下限，算不出任何维度值 → chapter_a 为 None。
        # 这是**诚实的行为**：宁可说「这一侧指不出段」，也不拿 3 字片段
        # 冒充「代表段」。所以这里不要求两侧都有，而是要求
        # 「至少有一侧给出，且给不出的一侧不伪造」。
        sides = [(e, s) for e in located for s in ("chapter_a", "chapter_b")]
        present = [(e, s) for e, s in sides if e.get(s)]
        check("至少有一侧定位到段落", bool(present), "两侧都指不出")
        for e, s in sides:
            if e.get(s):
                continue
            # 指不出就必须是 None，不能是空 dict 冒充
            check(f"{e['dim']} {s} 指不出时为 None（不伪造空壳）",
                  e.get(s) is None,
                  f"给了一个假条目：{e.get(s)}")

        originals = {
            "第001章_甲.md": CH_A,
            "第002章_乙.md": CH_B,
        }
        found_any = False
        for e in located:
            for side in ("chapter_a", "chapter_b"):
                info = e.get(side)
                if not info:
                    continue
                ex = info.get("excerpt") or ""
                check(f"{e['dim']} {side} 摘录非空", bool(ex), "摘录为空")
                check(f"{e['dim']} {side} 摘录长度合理",
                      12 <= len(ex) <= 40, f"长度 {len(ex)}：{ex!r}")
                # 摘录必须真的来自原文（去空白后子串匹配）
                hit = any(ex.replace(" ", "") in t.replace(" ", "").replace("\n", "")
                          for t in originals.values())
                check(f"{e['dim']} {side} 摘录能在原文中找到", hit,
                      f"摘录不在原文里：{ex!r}")
                found_any = True
        check("确实定位到了段落（不是空壳）", found_any, "所有维度都没有 chapter_a/b")

        # ③ 不越权：距离与 per_dim 必须与不带 --explain 时完全一致
        same_dist = (plain["pairs"][0]["distance"] == pair["distance"])
        check("--explain 不改变距离计算", same_dist,
              f"plain={plain['pairs'][0]['distance']} exp={pair['distance']}")
        same_dims = (plain["pairs"][0]["per_dim"] == pair["per_dim"])
        check("--explain 不改变各维贡献", same_dims, "per_dim 被改动了")
        check("median 也不受影响",
              plain["median_distance"] == exp["median_distance"],
              f"{plain['median_distance']} vs {exp['median_distance']}")

        # ④ 边界声明必须在 JSON 里，不能只印在 stdout
        check("JSON 带 explain_note（说明只定位不判定）",
              "explain_note" in exp, str(set(exp)))
        check("explain_note 明说不评价段落好坏",
              "不评价" in (exp.get("explain_note") or ""), exp.get("explain_note"))

        # ⑤ 双侧定位：两章都是**成段叙述**时，两侧都必须给出段落。
        #    上一组 A 章是 4 字短句堆叠，算不出单段值（见上面的边界说明）；
        #    这一组保证 `chapter_a` 那条分支真的被走到。
        book2 = root / "book2"
        body2 = book2 / "正文"
        body2.mkdir(parents=True)
        (body2 / "第001章_丙.md").write_text(CH_C, encoding="utf-8")
        (body2 / "第002章_丁.md").write_text(CH_D, encoding="utf-8")
        j2 = root / "exp2.json"
        r3 = run("--book", str(book2), "--explain", "--json", str(j2))
        check("双侧用例正常退出", r3.returncode == 0, (r3.stderr or "")[-200:])
        exp2 = json.loads(j2.read_text(encoding="utf-8"))
        loc2 = (exp2["pairs"][0].get("explain") or [])
        both = [e for e in loc2 if e.get("chapter_a") and e.get("chapter_b")]
        check("成段叙述时两侧都能定位到段落", bool(both),
              f"两侧齐全的只有 {len(both)} 条 / 共 {len(loc2)} 条")
        for e in both:
            for side in ("chapter_a", "chapter_b"):
                ex = e[side]["excerpt"]
                check(f"{e['dim']} {side} 摘录来自成段原文",
                      len(ex) >= 12, f"太短：{ex!r}")

    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("STYLE_DRIFT_EXPLAIN_FAILED")
        return 1
    print("STYLE_DRIFT_EXPLAIN_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
