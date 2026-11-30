#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_prose_quality_gate.py — 验证「文笔防AI八股与排版质量门禁」能精确分离真实签约样本与被拒败稿

核心证明：
  1. 对七猫榜单 8 本真实签约书（24 章）零误杀：prose_blocking_reasons 必须全部为 0；
  2. 对《真龙出狱》被拒稿（第 2/5/7/9/10 章，先复制到临时目录不污染原件）：
     - 精确抓出孤立闭合引号、0 对白摘要体、AI 副词癖过载、高频反应套话堆砌、近距事件复述；
     - _endgame_scan (N19) 必须汇入 prose-quality blocking，绝不允许再以 0 findings 放行；
  3. mechanical_fix 确定性缝合孤立闭合引号；
  4. 无 AI 套话、靠生活化动作与对话推动的高能爽文章节可同时通过张力探针与文笔探针。
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKBENCH = HERE.parent.parent
SCRIPTS = WORKBENCH / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from commercial_tension_probe import analyze_chapter_text, analyze_book_dir, analyze_prose_quality  # noqa: E402
from inline_runner import _chapter_check, _endgame_scan, mechanical_fix      # noqa: E402


def test_signed_corpus_zero_false_positives():
    """断言1：8 本七猫真实榜单样本（24 章）必须 0 误杀。"""
    corpus = Path(r"F:\小说\platforms\qimao\corpus\positive")
    assert corpus.is_dir(), f"找不到语料目录: {corpus}"

    checked = 0
    for book_dir in sorted(corpus.iterdir()):
        if not book_dir.is_dir():
            continue
        slop_rates = []
        cliche_rates = []
        for idx, ch_file in enumerate(sorted(book_dir.glob("*.md")), 1):
            raw = ch_file.read_text(encoding="utf-8", errors="replace")
            if raw.startswith("---"):
                parts = raw.split("---", 2)
                if len(parts) == 3:
                    raw = parts[2]
            res = analyze_chapter_text(raw, chapter_num=idx, genre="shuangwen")
            pb = res.get("prose_blocking_reasons") or []
            assert not pb, f"签约样本被误杀 {book_dir.name}/{ch_file.name}: {pb}"
            pq = res["prose_quality"]
            slop_rates.append(pq["slop_adverb_per_10k"])
            cliche_rates.append(pq["reaction_cliche_per_10k"])
            checked += 1
        mean_adv = sum(slop_rates) / max(len(slop_rates), 1)
        mean_cli = sum(cliche_rates) / max(len(cliche_rates), 1)
        assert mean_adv < 12.0, f"签约样本全书副词均值异常 {book_dir.name}: {mean_adv}"
        assert mean_cli < 10.0, f"签约样本全书套话均值异常 {book_dir.name}: {mean_cli}"

    assert checked == 24, f"应测试 24 章签约正例，实际 {checked}"
    print(f"  PASS [8 本七猫榜单签约书 {checked} 章文笔闸门零误杀]")


def test_rejected_book_symptoms_caught():
    """断言2：真实被拒稿《真龙出狱》的文笔/排版缺陷必须被全部阻断（在临时副本运行，不动原书）。"""
    src_book = Path(r"F:\小说\works\真龙出狱")
    assert (src_book / "正文").is_dir()

    # 单章直测
    ch2 = (src_book / "正文" / "第002章_神针起死回生.md").read_text(encoding="utf-8")
    r2 = analyze_chapter_text(ch2, chapter_num=2, genre="shuangwen")
    assert r2["prose_quality"]["orphan_close_quotes"] >= 3
    assert any("孤立闭合引号" in x for x in r2["prose_blocking_reasons"])

    ch4 = (src_book / "正文" / "第004章_御气成罡徒手碎铁.md").read_text(encoding="utf-8")
    r4 = analyze_chapter_text(ch4, chapter_num=4, genre="shuangwen")
    assert r4["prose_quality"]["adjacent_repeat_blocking"], "第4章近距插段复述必须被捕获并阻断"
    assert any("近距事件复述" in x for x in r4["prose_blocking_reasons"])

    ch7 = (src_book / "正文" / "第007章_一脚踏碎王族重甲.md").read_text(encoding="utf-8")
    r7 = analyze_chapter_text(ch7, chapter_num=7, genre="shuangwen")
    assert r7["prose_quality"]["adjacent_repeat_hits"], "第7章近距复述（烧封杀令两遍）必须被捕获"
    assert any("套话堆砌" in x for x in r7["prose_blocking_reasons"])

    ch9 = (src_book / "正文" / "第009章_拍卖盛宴假卡现形.md").read_text(encoding="utf-8")
    r9 = analyze_chapter_text(ch9, chapter_num=9, genre="shuangwen")
    assert r9["prose_quality"]["dialog_ratio"] == 0.0
    assert any("对话严重缺失" in x for x in r9["prose_blocking_reasons"])
    assert any("套话堆砌" in x for x in r9["prose_blocking_reasons"])

    ch10 = (src_book / "正文" / "第010章_神龙破境怒斩强敌.md").read_text(encoding="utf-8")
    r10 = analyze_chapter_text(ch10, chapter_num=10, genre="shuangwen")
    assert any("副词癖过载" in x for x in r10["prose_blocking_reasons"])
    assert any("对话严重缺失" in x for x in r10["prose_blocking_reasons"])

    # 复制到临时目录跑完整 _endgame_scan (N19)
    with tempfile.TemporaryDirectory() as tmp:
        copy_book = Path(tmp) / "book"
        shutil.copytree(src_book, copy_book)
        rc, msg = _endgame_scan(copy_book, {"genre": "shuangwen", "template": "urban_dragon_healer"})
        assert rc == 0, msg
        eg = json.loads((copy_book / "_pipeline" / "endgame_findings.json").read_text(encoding="utf-8"))
        prose_blocks = [
            it for it in (eg.get("items") or [])
            if it.get("tool") == "prose-quality" and it.get("blocking")
        ]
        assert len(prose_blocks) >= 8, f"N19 终审必须批量拦截败稿文笔缺陷，实际: {len(prose_blocks)}"

    print(f"  PASS [真实被拒稿《真龙出狱》全部文笔缺陷在单章+N19全书终审中 100% 被阻断]")


def test_mechanical_fix_orphan_quote():
    """断言3：mechanical_fix 确定性缝合孤立闭合引号，不伤及正常段落。"""
    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp) / "book"
        (book / "正文").mkdir(parents=True)
        (book / "_pipeline").mkdir(parents=True)
        f = book / "正文" / "第002章_测试.md"
        broken = (
            "薛神医摆手叹气：“节哀顺变吧。\n\n”\n\n"
            "楚明辉把协议拍在床上。”\n"
        )
        # 构造只有前面那处孤立引号
        broken = "薛神医摆手叹气：“节哀顺变吧。\n\n”\n\n楚明辉把协议拍在床上：“按手印。”\n"
        f.write_text(broken, encoding="utf-8")
        fixed_n, notes = mechanical_fix(book, 2, items=[{"id": "orphan-close-quote"}])
        assert fixed_n == 1, f"应修 1 类: {notes}"
        after = f.read_text(encoding="utf-8")
        assert "节哀顺变吧。”\n\n楚明辉" in after, f"产物不对: {after!r}"
        res = analyze_chapter_text(after, chapter_num=2)
        assert res["prose_quality"]["orphan_close_quotes"] == 0

    print("  PASS [mechanical_fix 孤立闭合引号缝合自证通过]")


def test_grounded_no_cliche_chapter_passes():
    """断言4：不用任何「倒吸凉气/全场死寂/缓缓/骤然」的接地气高能爽章可同时通过两探针。"""
    sample = (
        "# 第001章 退婚砸账本\n\n"
        "岳母蒋玉琴把一盒鲜红印泥狠狠拍在酒店转盘上，指着叶天逼迫：“三千万亏空认罪书，今天按手印也得按，不按也得按，签完滚出去！”\n\n"
        "苏清雪挽着赵天宇站在主桌旁，从包里抽出婚书扯成两半，纸片纷纷扬扬落进叶天茶碗里。\n\n"
        "“叶天，你里头蹲了三年，外头早变天了。”苏清雪下巴微抬，打量着他洗得泛白的旧夹克，“看在两家旧情份上，天宇答应你爬过去叫三声哥，这十万块支票算赏你的。”\n\n"
        "叶天没动，只抬眼扫了赵天宇一圈，开口问了一句：“苏氏前年五月转去海外那两千八百万，签的是你的字，还是苏清雪的字？”\n\n"
        "赵天宇举杯往嘴边送的动作突然停住，手腕一抖，红酒哗地泼了半杯在雪白衬衫上，笑意僵在嘴角没收回来。\n\n"
        "大厅边上端着热汤碗的侍应生听见这话，手一滑，瓷碗咣当摔碎在红毯上，几桌刚动筷子的老总纷纷停手对视，低声交头接耳起来。\n\n"
    )
    # 填充真实对话与生活化交锋至 1300+ 字以触发全部文笔阈值
    dialogues = [
        f"“第{i}页流水单写得明明白白，经手人印鉴清清楚楚，赵少打算怎么解释这笔钱的去向？”叶天翻过下一页复印件，指腹按在签名栏上。\n\n赵天宇强撑着干笑两声，偷偷把右手往西装内袋摸去，嘴里支支吾吾往后退了半步：“你少拿假复印件糊弄人，保安呢！”\n\n"
        for i in range(1, 14)
    ]
    body = (
        sample
        + "".join(dialogues)
        + "主宾席帷幕后转出一位坐轮椅的女子，竟是省府楚家千金楚倾城，她将赵楚联姻合同撕成两截扔在桌面上：“从现在起，这门亲事作废。叶天，这十亿合作案，换你站到我身边。”\n\n"
        "正当全场议论炸开，大厅厚重侧门外忽然传来几记急促沉闷的砸门声，保安队长对着对讲机脸色惨白地大喊：“拦不住了！省城审计组的人带队封锁楼下了！”\n"
    )
    res = analyze_chapter_text(body, chapter_num=1, book_title="真龙出狱：开局退婚迎娶省府千金", genre="shuangwen")
    assert res["status"] == "pass", f"张力未过: {res['blocking_reasons']}"
    assert res["prose_blocking_reasons"] == [], f"文笔未过: {res['prose_blocking_reasons']}"
    pq = res["prose_quality"]
    assert pq["reaction_cliche_count"] == 0 and pq["slop_adverb_count"] == 0
    assert pq["dialog_ratio"] >= 0.30 and pq["dialogue_turns"] >= 20
    print(f"  PASS [去AI八股接地气爽章全指标通关: dialog_ratio={pq['dialog_ratio']}, cliche=0, adv=0]")


def test_cjk_total_prevents_early_stop_before_20k_pure_cjk():
    """断言5：可见字数达 20500 但纯汉字 cjk_total=18900 (< target_words) 时不得提前跳转 N17。"""
    from pipeline_spec import next_cursor

    st_early = {
        "cursor": "C9.N16",
        "current_chapter": 8,
        "chapters_committed": 8,
        "max_chapters": 10,
        "words_total": 20634,
        "cjk_total": 18900,
        "target_words": 20500,
        "plan": None,
    }
    assert next_cursor(st_early) == "C10.N09", f"不应在纯汉字不足时提前跳 N17: {next_cursor(st_early)}"

    st_ready = dict(st_early, cjk_total=21000)
    assert next_cursor(st_ready) == "N17"
    print("  PASS [pure CJK 防提前停跳闸门自证通过]")


def test_emotion_telling_and_bare_dialogue_streak_gates():
    """断言6：直白情绪概括（Tell-don't-show）与超长纯裸对话无动作节拍均被精准阻断。"""
    tell_body = (
        "# 第002章 情绪直说测试\n\n"
        "陈砚感到非常愤怒，内心十分伤心，觉得非常绝望，哭得很伤心。\n\n"
        + "\n\n".join(f"陈砚拿着第{i}页文件走近门边，桌面上茶渍斑斑。" for i in range(60))
    )
    tell_res = analyze_prose_quality(tell_body, chapter_num=2)
    assert tell_res["emotion_telling_count"] >= 4
    assert any("直白情绪概括" in r for r in tell_res["prose_blocking_reasons"]), tell_res

    bare_dlg = "# 第002章 纯对话测试\n\n" + "\n\n".join(
        f"“第{i}句话你怎么还不明白呢？”" for i in range(10)
    ) + "\n\n" + "\n\n".join(f"屋檐滴水落在第{j}级石阶上，陈砚盯着他袖口。" for j in range(65))
    bare_res = analyze_prose_quality(bare_dlg, chapter_num=2)
    assert bare_res["bare_dialogue_streak_max"] >= 10
    assert any("纯对话" in r for r in bare_res["prose_blocking_reasons"]), bare_res
    print("  PASS [直白情绪概括与超长纯裸对话双闸门精准拦截]")


def main():
    print("== 文笔防 AI 八股与排版门禁回归测试 ==")
    test_signed_corpus_zero_false_positives()
    test_rejected_book_symptoms_caught()
    test_mechanical_fix_orphan_quote()
    test_grounded_no_cliche_chapter_passes()
    test_cjk_total_prevents_early_stop_before_20k_pure_cjk()
    test_emotion_telling_and_bare_dialogue_streak_gates()
    print("\nALL PROSE QUALITY GATE TESTS PASSED!")


if __name__ == "__main__":
    main()
