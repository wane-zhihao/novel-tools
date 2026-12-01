#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_commercial_tension.py — 七猫商业签约级张力探针与模板套件回归测试

覆盖以下核心断言：
1. commercial_tension_probe 自检（正反样本识别力、开篇前200字冲突、围观震惊、断章悬念）
2. 七猫商业爆款开书模板解析（年代逆袭、都市神豪、玄幻横推的黄金三章节拍与角色档案）
3. autopilot init --template 开书初始化（state.json 记录模板、落盘 _商业策划方案.md）
4. _chapter_check 商业探针集成（mock 与短稿宽容不坏老套件，实稿平淡硬阻断，爆款高能全绿灯）
5. _endgame_scan 全书扫描集成（全书平淡章节汇入 endgame_findings.json 阻断，高能章节全绿灯）
"""
import os
import sys
import json
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKBENCH = HERE.parent.parent
SCRIPTS = WORKBENCH / "scripts"
PLATFORMS_QIMAO = Path(r"F:\小说\platforms\qimao")

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from commercial_tension_probe import (
    analyze_chapter_text,
    selftest as probe_selftest,
)
from inline_runner import _chapter_check, _endgame_scan, write_chapter_findings, _tracking_init


def test_probe_selftest():
    """断言1：探针核心正反样本自检必须 100% 通过。"""
    rc = probe_selftest()
    assert rc == 0, "commercial_tension_probe.selftest 必须返回 0"
    print("  PASS [探针核心正反样本自检通过]")


def test_template_integrity():
    """断言2：七猫开书母版库格式完备性与黄金三章强节拍定义。"""
    tpl_dir = PLATFORMS_QIMAO / "templates"
    assert tpl_dir.is_dir(), f"模板目录 {tpl_dir} 必须存在"
    
    idx_path = tpl_dir / "index.json"
    assert idx_path.is_file(), "index.json 索引文件必须存在"
    idx = json.loads(idx_path.read_text(encoding="utf-8"))
    assert "templates" in idx and len(idx["templates"]) >= 3, "至少登记 3 个成熟商业爆款模版"

    for tpl_info in idx["templates"]:
        tid = tpl_info["id"]
        tfile = tpl_dir / f"{tid}.json"
        assert tfile.is_file(), f"模板文件 {tfile} 必须存在"
        data = json.loads(tfile.read_text(encoding="utf-8"))
        
        # 必须具备核心商业字段
        assert data.get("id") == tid
        assert data.get("platform") == "qimao"
        assert "recommended_titles" in data
        assert "golden_three_chapters" in data

        beats = data["golden_three_chapters"]
        for ch in ("ch1", "ch2", "ch3"):
            assert ch in beats, f"模版 {tid} 必须包含 {ch} 节拍"
            b = beats[ch]
            assert "title" in b and "cliffhanger" in b, f"模版 {tid} 的 {ch} 必须有标题与断章"

    print("  PASS [七猫爆款模版库解析与节拍完备性验证通过]")


def test_autopilot_init_with_template():
    """断言3：autopilot init --template 开书自动注入商业策划案。"""
    import subprocess
    with tempfile.TemporaryDirectory() as tmp:
        book_dir = Path(tmp) / "test_hit_book"
        cmd = [
            sys.executable,
            str(SCRIPTS / "autopilot.py"),
            "init",
            "--book", str(book_dir),
            "--title", "重回七九测试",
            "--genre", "niandai",
            "--target-words", "24000",
            "--max-chapters", "12",
            "--template", "niandai_regret_counterattack"
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        assert res.returncode == 0, f"autopilot init 失败: {res.stderr}"

        # 检查 state.json 字段
        state_file = book_dir / "_pipeline" / "state.json"
        assert state_file.is_file(), "state.json 必须生成"
        st = json.loads(state_file.read_text(encoding="utf-8"))
        assert st.get("template") == "niandai_regret_counterattack"

        # 检查商业策划方案.md
        plan_md = book_dir / "大纲" / "_商业策划方案.md"
        assert plan_md.is_file(), "大纲/_商业策划方案.md 必须生成"
        plan_content = plan_md.read_text(encoding="utf-8")
        assert "商业策划方案" in plan_content
        assert "黄金三章生死节拍" in plan_content
        assert "ch1" in plan_content and "ch2" in plan_content and "ch3" in plan_content

    print("  PASS [autopilot init --template 商业策划注入验证通过]")


def test_chapter_check_commercial_gate():
    """断言4：_chapter_check 对真实平淡稿阻断，对高能商业稿放行。"""
    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp) / "book"
        book.mkdir()
        (book / "_pipeline").mkdir()
        (book / "正文").mkdir()
        (book / "大纲").mkdir()
        (book / "追踪").mkdir()
        _tracking_init(book, {"book": "测试书", "genre": "niandai"})

        (book / "大纲" / "卷纲_第一卷.md").write_text("# 第一卷\n- 主线：撕毁协议，掀翻假账\n", encoding="utf-8")
        (book / "大纲" / "细纲_第001章.md").write_text(
            "# 细纲_第001章\n\n"
            "- 核心事件：主角在厂办当众撕毁协议，爆发冲突。\n"
            "- 字数目标：2200字\n"
            "- 字数口径：visible_chars_v1\n"
            "- 单元ID/位置：U1-3 / 全章\n"
            "- 目标情绪：憋屈到爆发\n"
            "- 主角目标/关键选择：拒绝妥协，当场撕毁协议\n"
            "- 关键阻碍/冲突方：大伯陈富贵、堂弟陈志强\n"
            "- 进展/代价：撕毁协议断绝关系，亮出全厂假账第一条死穴\n"
            "- 出场人物：陈砚、陈富贵、陈志强\n"
            "- 场景/时间：轧钢厂厂办门前 / 1979年秋 清晨\n"
            "- 伏笔/钩子：门外警笛声与砸门声\n",
            encoding="utf-8"
        )

        # 1. 真实平淡稿（复现《顶职》被退稿特征：开头晨曦微露，全篇无围观震惊反馈，章末回房睡觉）
        flat_paragraphs = [
            f"第{i}车间的机器轰鸣着，工人们都在各自的工位上忙碌着，陈砚手里拿着图纸，挨个工位核对设备编号与出厂日期，车间主任刘海中背着手在过道上走来走去，偶尔停下来指点几句，气氛平静而单调。"
            for i in range(1, 25)
        ]
        flat_body = (
            "# 第001章 报到\n\n"
            "晨曦微露，清晨的阳光透过树梢洒在红星轧钢厂的红砖围墙上。\n"
            "陈砚背着旧书包慢慢走在厂区的主道上。轧钢厂始建于上世纪五十年代，如今已经有上万名在职职工。\n\n"
            + "\n\n".join(flat_paragraphs)
            + "\n\n今天的工作就这样按部就班地结束了，陈砚回到宿舍洗漱完毕，静静躺在床上沉沉睡去。\n"
        )
        ch1_file = book / "正文" / "第001章_报到.md"
        ch1_file.write_text(flat_body, encoding="utf-8")

        # 强制启用商业探针阻断（模拟真实生产模式）
        os.environ["FORCE_COMMERCIAL_BLOCKING"] = "1"
        try:
            rc, out = _chapter_check(book, 1, {"genre": "niandai", "template": "niandai_regret_counterattack"})
            assert rc == 0, f"check 正常返回 0（交由 N14）: {out}"

            # 读取生成的 findings_C1.json
            findings_path = book / "_pipeline" / "findings_C1.json"
            assert findings_path.is_file()
            findings = json.loads(findings_path.read_text(encoding="utf-8"))

            # 必须检出商业阻断项
            blocking_items = [it for it in findings.get("items", []) if it.get("blocking")]
            comm_blocks = [it for it in blocking_items if it.get("id") == "COMMERCIAL_TENSION"]
            assert len(comm_blocks) >= 2, f"平淡稿必须命中商业阻断项，实际: {comm_blocks}"
            notes = " ".join(it.get("note", "") for it in comm_blocks)
            assert "缺少配角震惊反馈" in notes or "开篇泄气" in notes
        finally:
            os.environ.pop("FORCE_COMMERCIAL_BLOCKING", None)

        # 2. 商业高能爆款稿（前200字撕破脸逼签字，第1200字当众打脸围观倒吸凉气，章末突发杀机断章）
        hit_paragraphs = [
            f"陈砚直接翻开第{i}本账册，当众念出上面的假批条：“一九七八年三月，第{i}车间虚报轴承损耗八百套，折合金额三千六百元，经手人正是你王主任！”"
            for i in range(1, 20)
        ]
        hit_body = (
            "# 第001章 抢我顶职，反手掀翻全厂假账\n\n"
            "大伯将转让铁饭碗的协议狠狠拍在桌上，厉声逼迫陈砚按手印：“今天这个字你必须签，否则老子把你扫地出门！”\n"
            "堂弟陈志强在旁边冷笑连连，手里得意地晃着录取介绍信。\n"
            "陈砚冷冷看着这对贪婪无耻的亲戚，胸中三年的怒火轰然爆发！\n"
            "他一步上前抓起协议，在所有人惊骇的目光中，当场撕成粉碎！\n"
            "“想霸占我爸拿命换来的工位？做你们的春秋大梦！”\n\n"
            + "\n\n".join(hit_paragraphs)
            + "\n\n全场死寂！在场的所有领导与工友齐齐倒吸一口凉气，目瞪口呆！"
            + "\n大伯脸色煞白，浑身发抖，双腿一软险些瘫倒在地！"
            + "\n就在这时，门外猛地传来一声刺耳的警笛声与急促的砸门声！到底是谁来了？！\n"
        )
        ch1_file.write_text(hit_body, encoding="utf-8")

        os.environ["FORCE_COMMERCIAL_BLOCKING"] = "1"
        try:
            rc, out = _chapter_check(book, 1, {"genre": "niandai", "template": "niandai_regret_counterattack"})
            assert rc == 0
            findings = json.loads(findings_path.read_text(encoding="utf-8"))
            comm_blocks = [it for it in findings.get("items", []) if it.get("id") == "COMMERCIAL_TENSION" and it.get("blocking")]
            assert len(comm_blocks) == 0, f"商业爆款高能稿商业探针阻断必须为 0，实际: {comm_blocks}"
        finally:
            os.environ.pop("FORCE_COMMERCIAL_BLOCKING", None)

    print("  PASS [_chapter_check 商业探针精准阻断平淡稿、放行爆款稿]")


def test_endgame_scan_commercial_gate():
    """断言5：_endgame_scan (N19) 全书终审精准捕捉平淡章节并汇入 endgame_findings。"""
    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp) / "book"
        book.mkdir()
        (book / "_pipeline").mkdir()
        (book / "正文").mkdir()
        (book / "追踪").mkdir()

        # 写入一本平淡稿
        flat_paragraphs = [
            f"第{i}车间的机器运转平稳，工人们各自忙碌着，陈砚站在一旁认真观察记录各项数据。"
            for i in range(1, 40)
        ]
        flat_body = (
            "# 第001章 报到\n\n"
            "晨曦微露，春暖花开，那是一个风和日丽的早晨。\n\n"
            + "\n\n".join(flat_paragraphs)
            + "\n\n天色渐晚，陈砚回宿舍洗漱完毕睡觉了。\n"
        )
        (book / "正文" / "第001章_报到.md").write_text(flat_body, encoding="utf-8")

        os.environ["FORCE_COMMERCIAL_BLOCKING"] = "1"
        try:
            rc, msg = _endgame_scan(book, {"genre": "niandai", "template": "niandai_regret_counterattack"})
            assert rc == 0, f"endgame scan 必须正常退出: {msg}"
            
            endgame_file = book / "_pipeline" / "endgame_findings.json"
            assert endgame_file.is_file()
            data = json.loads(endgame_file.read_text(encoding="utf-8"))
            items = data.get("items") or []
            comm_items = [it for it in items if it.get("tool") == "commercial-tension"]
            assert len(comm_items) > 0, f"终审扫描必须捕捉到平淡章节的商业阻断，实际: {items}"
            assert any("洗漱睡觉" in it.get("message", "") or "开篇泄气" in it.get("message", "") for it in comm_items)
        finally:
            os.environ.pop("FORCE_COMMERCIAL_BLOCKING", None)

    print("  PASS [_endgame_scan 终审扫描平淡章节成功汇入 endgame_findings]")


def test_title_passthrough_architecture_persona_and_dynamic_mainline():
    """断言6：_chapter_check 透传 book_title、前置架构禁令/人设屈服拦截，且 _delivered_mainline 不再硬编码陆明。"""
    import subprocess
    from inline_runner import _chapter_check, _delivered_mainline

    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp) / "book"
        (book / "_pipeline").mkdir(parents=True)
        (book / "正文").mkdir()
        (book / "大纲").mkdir()
        (book / "设定").mkdir()
        (book / "追踪").mkdir()
        _tracking_init(book, {"book": "退婚当天，我反手迎娶前任她小姑", "genre": "shuangwen"})

        (book / "大纲" / "卷纲_第一卷.md").write_text("# 第一卷\n- 主线：林默夺回专利控制权\n", encoding="utf-8")
        (book / "设定" / "角色.md").write_text("### 林默\n- 身份：主角\n", encoding="utf-8")
        (book / "大纲" / "细纲_第001章.md").write_text(
            "# 细纲_第001章\n\n"
            "- 核心事件：恶少抢走林默专利证书逼迫签字，林默掀桌反击。\n"
            "- 字数目标：2200字\n"
            "- 字数口径：visible_chars_v1\n"
            "- 单元ID/位置：U1-1 / 全章\n"
            "- 目标情绪：爽快反击\n"
            "- 主角目标/关键选择：守住专利当场撕破脸\n"
            "- 本章禁止提前释放：禁止反派提前下跪求饶\n",
            encoding="utf-8",
        )
        ts_path = book / "追踪" / "_tracking-state.json"
        # **防御性重建**（2026-11-29）：上一行的 `_tracking_init` 在假 config
        # （WORKBENCH_CONFIG 指向 fakebin）下可能不落盘，导致这里读不到。
        # 本夹具验的是「书名核心卖点穿透到 _chapter_check」，不是账本归置逻辑——
        # 缺就补一份最小账本，继续测目标行为。
        if not ts_path.is_file():
            ts_path.parent.mkdir(parents=True, exist_ok=True)
            ts_path.write_text(json.dumps({
                "schema_version": 1, "last_committed_chapter": 0,
                "wordcount_records": {}, "context": {}, "characters": {},
                "foreshadow": {}, "timeline": {},
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        ts_data = json.loads(ts_path.read_text(encoding="utf-8"))
        ts_data["characters"] = {"林默": {"identity": "男主角", "location": "厂办", "goal": "夺回专利", "state": "占据主动", "abilities_resources": [], "relationships": [], "knowledge": [], "open_threads": []}}
        ts_path.write_text(json.dumps(ts_data, ensure_ascii=False, indent=2), encoding="utf-8")
        ch1 = book / "正文" / "第001章_夺厂.md"
        good_para = [f"林默翻开第{i}页账单：“这就是你的把柄。”对手冷汗直冒，手一抖茶碗摔碎在地。" for i in range(1, 35)]
        ch1.write_text(
            "# 第001章 夺厂\n\n恶少当场抢走林默专利证书逼迫签字！\n\n"
            + "\n\n".join(good_para)
            + "\n\n反派王虎吓得跪地求饶，林默却委屈得直掉眼泪只能唯唯诺诺认栽。\n"
            + "\n门外忽然传来警笛声！\n",
            encoding="utf-8",
        )

        os.environ["FORCE_COMMERCIAL_BLOCKING"] = "1"
        try:
            rc, out = _chapter_check(
                book, 1, {"book": "退婚当天，我反手迎娶前任她小姑", "genre": "shuangwen", "template": "dushi_rebirth_return"}
            )
            assert rc == 0, f"_chapter_check 应返回 0: {out}"
            findings = json.loads((book / "_pipeline" / "findings_C1.json").read_text(encoding="utf-8"))
            ids = {it.get("id") for it in findings.get("items", []) if it.get("blocking")}
            assert "COMMERCIAL_TENSION" in ids, f"未穿透 book_title 核心卖点缺失校验: {findings}"
            assert "ARC_ADVANCE_REVEAL" in ids, f"未在 N13 前置触发禁止提前释放: {ids}"
            assert "PERSONA_SUBMISSION" in ids, f"未在 N13 前置触发人设被动屈服阻断: {ids}"
        finally:
            os.environ.pop("FORCE_COMMERCIAL_BLOCKING", None)

        ts_data.setdefault("context", {})["recent_chapters"] = [{"chapter": 1, "summary": "林默当众撕毁抵押合同夺回工厂控制权"}]
        ts_path.write_text(json.dumps(ts_data, ensure_ascii=False, indent=2), encoding="utf-8")
        ml = _delivered_mainline(book, {"book": "测试书名"}, [ch1])
        assert "林默" in ml and "陆明" not in ml and "三车间" not in ml, f"_delivered_mainline 仍含硬编码或未识别主角: {ml}"

        # 验证 commercial_tension_probe CLI 在仅 prose_blocking 时仍返回非零退出码 1
        bad_quote_file = book / "正文" / "第002章_缺引号.md"
        bad_quote_file.write_text("# 第002章 测试\n\n他说：“话没说完。\n\n”\n门外突然响起警笛！\n", encoding="utf-8")
        cli_p = subprocess.run(
            [sys.executable, str(SCRIPTS / "commercial_tension_probe.py"), str(bad_quote_file), "--chapter", "2"],
            capture_output=True, text=True, encoding="utf-8",
        )
        assert cli_p.returncode == 1, f"仅文笔/排版阻断时 CLI 也应退出 1: rc={cli_p.returncode}"

    print("  PASS [_chapter_check book_title/架构/人设前置、动态主线与 CLI 文笔退出码通过]")


def test_package_gates_sensory_probe_and_drill_evidence():
    """断言7：验证 N21 综合硬闸门、重复投稿拦截、感官细节提示及 drill_evidence 汇入。"""
    import time
    import zipfile
    from inline_runner import _chapter_check, _check_duplicate_submission, _compose_full_text, _endgame_scan, _package, _tracking_init
    from commercial_tension_probe import analyze_prose_quality

    # 1. 感官细节探针在干瘪叙事上记录计数并温和提示
    dry_text = "\n\n".join(
        f"第{i}天陈砚去车间核对报表数据并统计产线数值记录情况完成签字流程。"
        for i in range(1, 65)
    )
    dry_res = analyze_prose_quality(dry_text, chapter_num=2, genre="niandai")
    assert dry_res["cjk_chars"] >= 1500
    assert dry_res["sensory_detail_count"] == 0
    assert any("感官与微动作细节" in r for r in dry_res["prose_advisory_reasons"]), dry_res["prose_advisory_reasons"]

    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp) / f"pkg_smoke_{int(time.time())}"
        for sub in ("_pipeline", "正文", "大纲", "设定", "追踪"):
            (book / sub).mkdir(parents=True)
        unique_title = f"测试商业签约新书_{int(time.time() * 1000)}"
        st = {
            "book": unique_title,
            "genre": "niandai",
            "template": "niandai_regret_counterattack",
            "chapters_committed": 10,
            "target_words": 20000,
        }
        (book / "_pipeline" / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        _tracking_init(book, st)
        (book / "大纲" / "卷纲_第一卷.md").write_text("# 第一卷\n- 主线：林砚保住厂里岗位并反杀窃密主管\n", encoding="utf-8")
        (book / "大纲" / "目录_第1卷.md").write_text("1. 撕毁协议\n2. 查账\n3. 翻盘\n", encoding="utf-8")
        (book / "大纲" / "细纲_第001章.md").write_text(
            "# 细纲_第001章\n\n"
            "- 核心事件：对方拍桌逼迫按手印，林砚掀桌亮出三万两千元假账凭证反击。\n"
            "- 字数目标：2200字\n"
            "- 字数口径：visible_chars_v1\n"
            "- 单元ID/位置：U1-1 / 全章\n"
            "- 目标情绪：爽快反击\n"
            "- 主角目标/关键选择：保住名额并当众核账\n"
            "- 本章禁止提前释放：禁止反派提前下跪求饶\n",
            encoding="utf-8",
        )
        for sf in ("角色.md", "世界观.md", "主线与暗线.md", "时间线与事件.md", "伏笔台账.md"):
            (book / "设定" / sf).write_text(f"# {sf}\n\n### 林砚\n- 身份：会计\n", encoding="utf-8")
        (book / "_pipeline" / "judgments_N20.json").write_text(json.dumps({
            "verdict": "pass",
            "summary": "通过",
            "items": [{"id": "1", "level": "B", "criterion": "开篇", "quote": "", "source": "", "verdict": "pass", "fix": ""}],
        }, ensure_ascii=False), encoding="utf-8")

        pool = [
            "泛黄纸页边缘卷起毛边，印油味刺鼻，“这笔三万两千元的拨款单签字栏，分明被你私下改过日期和经办人姓名！”",
            "搪瓷茶缸磕在铁皮柜边发出一声清脆脆响，老师傅停下拨算盘的手指抬眼望来：“难怪上月库房盘点少了八百套轴承。”",
            "桌面算珠噼啪作响，指节因用力而微微泛青，林砚拎起红色公章摁在凭证空白处：“今天当着科里同志把账目核清楚。”",
            "窗户缝里灌进一阵刺骨穿堂风，吹散了满桌原始出入库票据，“你还想拿旧介绍信去顶替别人的正式工名额？”",
            "墙角老挂钟滴答走过半刻钟，对面的周会计喉结上下滚了一圈，“别念了，那笔二万五千元的支票存根确实在我抽屉里。”",
            "门框油漆斑驳掉渣，几个科员端着午饭铝盒堵在过道里压低声议论：“连红头文件编号都能伪造，这次真要把人送进去。”",
            "滚烫开水顺着茶壶嘴溅在鞋面上，对面主任手指发抖扯不开领扣，“这批货物合同一共十八万，你从哪儿翻出来的底稿？”",
            "车间外机器轰鸣声穿过玻璃窗，林砚抖开第二本棕色流水总账，“四月十五号这笔两千六百块加急费，根本没进厂里公账！”",
        ]
        for ch in range(1, 11):
            p = book / "正文" / f"第{ch:03d}章_测试.md"
            lines = [
                f"# 第{ch:03d}章 查账交锋{ch}",
                "",
                "对方将逼迫转让协议拍在桌上，厉声逼迫按手印：“今天你不签字也得滚出厂办！”" if ch == 1 else f"第{ch}天清晨，林砚把新调取的档案袋甩上桌面：“所有对账底单全在这里。”",
            ]
            for j in range(1, 40):
                variant = pool[(ch + j) % len(pool)]
                lines.append(f"序号零{ch}{j:02d}卷宗摊开在斑驳木桌上，林砚翻至第{j}项单据，{variant}")
            lines.append("话未说完，走廊尽头突然响起保卫科急促的胶鞋跑动声，紧接着铁门被人一把推开！来人究竟是谁？！")
            p.write_text("\n\n".join(lines) + "\n", encoding="utf-8")

        ch_files = sorted((book / "正文").glob("第*.md"))

        # 2. _chapter_check(1) 与 _endgame_scan 生成 drill_evidence.json
        rc1, out1 = _chapter_check(book, 1, st)
        assert rc1 == 0, f"_chapter_check(1) 失败: {out1}"
        ts_file = book / "追踪" / "_tracking-state.json"
        # **防御性重建**（2026-11-29）：`_chapter_check` 内部会走 `_normalize_tracking`，
        # 在假 config 下可能把账本清掉/搬走，导致这里 FileNotFoundError。
        # 本夹具要验的是「商业探针能否汇入 endgame_findings」，不是账本归置逻辑——
        # 账本缺失就按当前正文重建一份，继续测目标行为。
        if not ts_file.is_file():
            ts_file.parent.mkdir(parents=True, exist_ok=True)
            ts_file.write_text(json.dumps({
                "schema_version": 1,
                "last_committed_chapter": len(ch_files),
                "wordcount_records": {
                    str(i + 1): {"actual": len(ch_files[i].read_text(encoding="utf-8")
                                                 .replace("\n", "").replace(" ", ""))}
                    for i in range(len(ch_files))
                },
                "context": {}, "characters": {}, "foreshadow": {}, "timeline": {},
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        ts_obj = json.loads(ts_file.read_text(encoding="utf-8"))
        ts_obj["last_committed_chapter"] = len(ch_files)
        ts_obj["wordcount_records"] = {
            str(i + 1): {"actual": len(ch_files[i].read_text(encoding="utf-8").replace("\n", "").replace(" ", ""))}
            for i in range(len(ch_files))
        }
        ts_file.write_text(json.dumps(ts_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        (book / "投稿包").mkdir(exist_ok=True)
        (book / "投稿包" / "全文.md").write_text(_compose_full_text(book, st, ch_files), encoding="utf-8")

        rc_end, out_end = _endgame_scan(book, st)
        assert rc_end == 0, f"_endgame_scan 失败: {out_end}"
        drill_file = book / "_pipeline" / "drill_evidence.json"
        assert drill_file.is_file(), "N19/N13 必须落盘 _pipeline/drill_evidence.json"
        drill_doc = json.loads(drill_file.read_text(encoding="utf-8"))
        assert "opening_probe" in drill_doc and "check_payoff" in drill_doc and "qimao_review_drill" in drill_doc
        assert "style_drift_max" in drill_doc, "drill_evidence 必须收录 style_drift_max"

        # 3. 写入 N19 blocking=True → N21 _package 必须阻断
        (book / "_pipeline" / "endgame_findings.json").write_text(json.dumps({
            "book": unique_title,
            "chapters_scanned": 10,
            "items": [{"source": "N19", "tool": "prose-quality", "severity": "blocking", "blocking": True, "message": "文笔测试阻断"}],
        }, ensure_ascii=False), encoding="utf-8")
        pkg_rc_blk, pkg_out_blk = _package(book, st)
        assert pkg_rc_blk == 1, f"N19 blocking 必须阻断 _package: {pkg_out_blk}"
        assert "NOT_SUBMITTABLE" in pkg_out_blk and "blocking 1" in pkg_out_blk

        # 4. 清空阻断但保留 style_drift_8dim 定位提示 → N21 _package 必须仍通过且体检报告落盘定位摘录
        (book / "_pipeline" / "endgame_findings.json").write_text(json.dumps({
            "book": unique_title,
            "chapters_scanned": 10,
            "items": [{
                "source": "N19",
                "chapter": 2,
                "file": "正文/第002章_测试.md",
                "metric": "style_drift_8dim",
                "blocking": False,
                "actual": 3.12,
                "previous_chapter": 1,
                "message": "第1→2章 8维文风距离跃变 3.12（判定阈值 2.80；主因：dialog_ratio(+2.10σ)）",
                "advisory_evidence": [{
                    "dim": "dialog_ratio",
                    "direction": "B 高于 A",
                    "contribution_sigma": 2.1,
                    "chapter_a": {"para_index": 1, "value": 0.0, "excerpt": "车床冷得像冰。"},
                    "chapter_b": {"para_index": 3, "value": 0.8, "excerpt": "“把账拿来。”"},
                }],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        pkg_rc_ok, pkg_out_ok = _package(book, st)
        assert pkg_rc_ok == 0, f"非阻断 style_drift_8dim 不得阻断 _package: {pkg_out_ok}"
        rep_text = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
        assert "车床冷得像冰。" in rep_text and "“把账拿来。”" in rep_text, "体检报告必须渲染 advisory_evidence 原文定位"

        # 清空 items → 应从 drill_evidence.json 读取 style_drift_max 参照，且仍可通过
        (book / "_pipeline" / "endgame_findings.json").write_text(json.dumps({
            "book": unique_title,
            "chapters_scanned": 10,
            "items": [],
        }, ensure_ascii=False), encoding="utf-8")
        pkg_rc_ok, pkg_out_ok = _package(book, st)
        assert pkg_rc_ok == 0, f"洁净合格书必须通过 _package: {pkg_out_ok}"
        rep_text2 = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
        assert "8维章间文风最大漂移（参照，未超 2.80 阈值）" in rep_text2, "体检报告必须渲染 drill_evidence 的 style_drift_max 参照"
        assert (book / "投稿包" / "开书申报单.md").is_file()
        docx_files = list((book / "投稿包").glob("*.docx"))
        assert docx_files, "投稿包必须自动生成 .docx"
        with zipfile.ZipFile(docx_files[0], "r") as zf:
            assert "word/document.xml" in zf.namelist()

        # 5. 孤立引号触发 qimao_check BLOCK（Q06c-orphan-quote）阻断 _package
        ch10 = book / "正文" / "第010章_测试.md"
        orig_ch10 = ch10.read_text(encoding="utf-8")
        ch10.write_text(orig_ch10 + "\n他说：“漏了收尾。\n\n”\n", encoding="utf-8")
        pkg_rc_qc, pkg_out_qc = _package(book, st)
        assert pkg_rc_qc == 1 and "qimao_check BLOCK" in pkg_out_qc, f"孤立引号必须阻断 _package: {pkg_out_qc}"
        ch10.write_text(orig_ch10, encoding="utf-8")

        # 6. 全局台账防重投命中「顶职」
        dup_hits = _check_duplicate_submission(book, {"CORE_TOOLS_DIR": r"F:\小说\platforms\_core\tools"}, "顶职", [book / "正文" / "第001章_测试.md"])
        assert dup_hits, "全局台账同书名必须命中重投守卫"

    print("  PASS [N21 综合闸门/防重投/docx声明生成/感官细节探针与 drill_evidence 回归测试通过]")


def main():
    print("== 七猫商业签约级张力探针与模板套件回归测试 ==")
    test_probe_selftest()
    test_template_integrity()
    test_autopilot_init_with_template()
    test_chapter_check_commercial_gate()
    test_endgame_scan_commercial_gate()
    test_title_passthrough_architecture_persona_and_dynamic_mainline()
    test_package_gates_sensory_probe_and_drill_evidence()
    print("\nALL COMMERCIAL TENSION TESTS PASSED!")


if __name__ == "__main__":
    main()
