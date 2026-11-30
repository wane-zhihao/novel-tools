"""P1 契约回归：N13 状态矩阵、N16 幂等、N21 不可投阻断。

由 server/tests/python-contracts.test.mjs 调用；所有数据在临时目录。
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_config(root: Path, story_status: str) -> Path:
    fake = root / "fake"
    fake.mkdir(parents=True, exist_ok=True)
    write(fake / "storyctl.py", """
import json, os
status = os.environ.get("FAKE_STORY_STATUS", "ready")
if status == "ready":
    doc = {"status": "ready", "quality": {"status": "pass", "blocking_findings": []},
           "length": {"status": "internal_pass", "actual": 2200, "target": 2200}}
elif status == "blocked":
    doc = {"status": "blocked",
           "quality": {"status": "fail", "blocking_findings": [
               {"type": "QUALITY", "message": "动作链流水账", "line": 3, "excerpt": "他走过去"}]},
           "length": {"status": "internal_pass", "actual": 2200, "target": 2200}}
elif status == "invalid":
    doc = {"status": "invalid", "error_code": "INVALID", "message": "章节结构无效"}
elif status == "tool_unavailable":
    doc = {"status": "tool_unavailable", "message": "质量工具缺失"}
else:
    doc = {"status": "error", "error_code": "CHECK_FAILED", "message": "boom"}
print(json.dumps(doc, ensure_ascii=False))
""")
    write(fake / "gate_runner.py", """
import json
print(json.dumps([{"file": "第001章_测试.md", "status": "pass",
                   "metrics": {"visible_chars": 2200}, "findings": []}], ensure_ascii=False))
""")
    write(fake / "style_probe.py", """
def probe(path):
    return {"dialog_ratio": 0.2}
""")
    write(fake / "check-outline.js", "process.exit(0);\n")
    write(fake / "ai-patterns.js", "console.log(JSON.stringify({findings: []}));\n")
    write(fake / "degeneration.js", "console.log(JSON.stringify({findings: []}));\n")
    write(fake / "tracking_commit.py", "print('{}')\n")
    write(fake / "genre.json", json.dumps({"baselines": {"niandai": {
        "sent_len_median": [15, 27], "paragraphs_per_1000": [33.1, 54.1],
        "dialog_ratio": [0.1, 0.4]}}}, ensure_ascii=False))
    write(fake / "style_anchor.json", json.dumps({"samples": []}, ensure_ascii=False))
    # 测试桩仍使用真实核心检测器；路径**从当前仓库的 config.json 读取**，
    # 不在测试或生产代码里写死。缺这项配置要显眼失败，不能静默换工具。
    live_cfg_file = SCRIPTS.parent / "config.json"
    live_cfg = (json.loads(live_cfg_file.read_text(encoding="utf-8"))
                if live_cfg_file.is_file() else {})
    core_tools = live_cfg.get("CORE_TOOLS_DIR") or os.environ.get("CORE_TOOLS_DIR")
    if not core_tools:
        raise RuntimeError(
            "测试配置缺少 CORE_TOOLS_DIR，且无法从仓库 config.json 读取。"
            "请显式设置 CORE_TOOLS_DIR 后重跑。")
    config = {
        "CORE_TOOLS_DIR": core_tools,
        "PYTHON": sys.executable,
        "NODE": os.environ.get("FAKE_NODE") or sys.executable,
        "STORY_LONG_WRITE": str(fake),
        "STORYCTL": str(fake / "storyctl.py"),
        "TRACKING_COMMIT": str(fake / "tracking_commit.py"),
        "CHECK_OUTLINE": str(fake / "check-outline.js"),
        "AI_PATTERNS_CHECK": str(fake / "ai-patterns.js"),
        "DEGENERATION_CHECK": str(fake / "degeneration.js"),
        "QIMAO_PLATFORM_DIR": str(fake),
        "QIMAO_GENRE_BASE": str(fake / "genre.json"),
        "GATE_RUNNER": str(fake / "gate_runner.py"),
        "STYLE_PROBE": str(fake / "style_probe.py"),
        "QIMAO_STYLE_ANCHOR": str(fake / "style_anchor.json"),
        "PLATFORMS": {
            "qimao": {
                "DIR": str(fake),
                "GENRE_BASE": str(fake / "genre.json"),
                "STYLE_ANCHOR": str(fake / "style_anchor.json"),
                "GENRES": ["niandai"],
            },
        },
    }
    path = root / "pipeline.json"
    write(path, json.dumps(config, ensure_ascii=False))
    return path


def make_book(root: Path, words: int = 2380) -> Path:
    book = root / "book"
    repeat = max(80, (words + 14) // 15)
    write(book / "正文" / "第001章_测试.md", "顶职名单今天换名字，换掉的正是他。" * repeat)
    write(book / "大纲" / "卷纲_第一卷.md", "- 主线：顶职名额与三天期限\n")
    write(book / "投稿包" / "全文.md", "# 全文\n" + "正文" * 100)
    write(book / "_pipeline" / "endgame_findings.json", '{"items": []}')
    write(book / "_pipeline" / "judgments_N20.json", '{"verdict": "pass", "items": []}')
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 1,
        "wordcount_records": {"1": {"actual": words}},
    }, ensure_ascii=False))
    return book


def test_body_file_rules_t2b(root: Path) -> None:
    """T-2/T-2b 的 Python 侧契约。

    - `_原稿_` 备份稿不算现役正文
    - 章号认 1–4 位（个人作者的「第1章_开局.md」不是隐形章）
    - 同章多候选全部返回，不替作者挑一个
    - 正文里声明的章号与文件名冲突 → 报歧义，不猜
    """
    from pipeline_spec import (body_files, chapter_number_in_body,
                               is_backup_body_file, parse_body_file_name)
    from commit_chapter import CommitError, _chapter_body

    book = root / "t2b"
    write(book / "正文" / "第001章_换名.md", "# 第001章 换名\n\n正文。\n")
    write(book / "正文" / "第2章_茶缸.md", "# 第2章 茶缸\n\n正文。\n")
    write(book / "正文" / "第002章_茶缸_原稿_20261028.md", "# 第002章 茶缸\n\n（旧稿）\n")
    write(book / "正文" / "第003章_名额.md", "# 第003章 名额\n\n正文。\n")
    write(book / "正文" / "第003章_名额_v2.md", "# 第003章 名额\n\n（改稿版本）\n")

    names = [p.name for p in body_files(book)]
    assert names == ["第001章_换名.md", "第2章_茶缸.md",
                     "第003章_名额.md", "第003章_名额_v2.md"], names
    assert is_backup_body_file("第002章_茶缸_原稿_20261028.md")
    assert not is_backup_body_file("第003章_名额_v2.md"), "改稿版本不是备份稿"
    assert parse_body_file_name("第2章_茶缸.md") == (2, "茶缸")
    assert parse_body_file_name("随手记.md") is None
    assert chapter_number_in_body("# 第005章 换名\n\n正文。\n") == 5
    assert chapter_number_in_body("# 榜上换了名\n\n正文。\n") is None

    # 同章多候选 → 定稿时报歧义，不猜
    try:
        _chapter_body(book, 3)
        raise AssertionError("同章多候选时定稿必须报歧义")
    except CommitError as exc:
        assert exc.code == "chapter_ambiguous", exc.code

    # 正文声明的章号与文件名冲突 → 定稿时报歧义，不猜
    conflict = root / "t2b-conflict"
    write(conflict / "正文" / "第001章_换名.md", "# 第005章 换名\n\n正文写的是第 5 章。\n")
    try:
        _chapter_body(conflict, 1)
        raise AssertionError("章号冲突时定稿必须报歧义")
    except CommitError as exc:
        assert exc.code == "chapter_ambiguous", exc.code


def test_outline_wordcount_contract(root: Path) -> None:
    config = make_config(root / "outline-contract-config", "ready")
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["NODE"] = os.environ.get("FAKE_NODE") or shutil.which("node")
    cfg["CHECK_OUTLINE"] = str(Path.home() / ".qoder" / "skills" / "story-long-write" / "scripts" / "check-outline-contract.js")
    write(config, json.dumps(cfg, ensure_ascii=False))
    previous_config = os.environ.get("WORKBENCH_CONFIG")
    os.environ["WORKBENCH_CONFIG"] = str(config)
    try:
        from inline_runner import _outline_gate

        book = root / "outline-contract-book"
        book.mkdir(parents=True, exist_ok=True)
        for filename, target, word_range, expected_rc, expected_id, detail_fragment in [
            ("目标低于正文硬下限.md", 1900, "2000-2300", 1, "outline.wordcount-contract", "目标须不低于 2000"),
            # 实现给出的是更精确的两条独立文案（目标 / 范围下限各一条，均带当前值），
            # 此处按实际文案断言——原先写的「范围须落在 2000-2400」是更早版本的措辞。
            ("范围低于正文硬下限.md", 2200, "1800-2400", 1, "outline.wordcount-contract", "范围下限须不低于 2000"),
            ("目标不在范围内.md", 2300, "2000-2200", 1, "outline.wordcount-contract", "目标 2300 不在明确字数范围"),
            ("目标范围有效.md", 2200, "2000-2400", 0, None, None),
            ("无明确范围目标有效.md", 2200, "", 0, None, None),
        ]:
            write(book / "大纲" / "细纲_第001章.md", f'''- 核心事件：测试事件
- 字数目标：{target}字
- 字数口径：visible_chars_v1
- 单元ID/位置：U01/第1章
- 目标情绪：紧张到释然
- 主角目标/关键选择：找到线索并决定追查
- 章首钩子：门外有人敲门
- 爽点：主角当面拆穿谎言
- 本章禁止提前释放：幕后身份
### 内容概括
- 起因：冲突开始
- 发展：线索出现
- 转折：证词矛盾
- 高潮：主角拿出证据
- 结尾：对方留下新线索
### 情节安排
### 人物关系和出场顺序
### 情节细化
| # | 情节点 | 功能标签 | 执行边界（禁＋放） |
| 1 | 找到证据 | 推进 | 禁：公布身份；放：当面质问 |
- 字数范围：{word_range}
''')
            rc, detail = _outline_gate(book, 1)
            report = json.loads(detail)
            assert rc == expected_rc, (filename, rc, detail)
            failures = report.get("failures") or []
            if expected_id:
                assert any(item.get("id") == expected_id for item in failures), report
                assert any(detail_fragment in item.get("detail", "") for item in failures), report
            else:
                assert report["ok"] is True, report
    finally:
        if previous_config is None:
            os.environ.pop("WORKBENCH_CONFIG", None)
        else:
            os.environ["WORKBENCH_CONFIG"] = previous_config


def test_next_exposes_node_attempt_budget(root: Path) -> None:
    config = make_config(root / "attempt-budget-config", "ready")
    book = make_state_book(root, "attempt-budget", cursor="C1.N12", current_chapter=0,
                           chapters_committed=0, plan=None, platform="zongheng",
                           run_started_at="2026-10-27T00:00:00+0800")
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 0,
        "wordcount_records": {},
    }, ensure_ascii=False))
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "autopilot.py"), "next", "--book", str(book)],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "WORKBENCH_CONFIG": str(config)}, check=False,
    )
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert payload["node"] == "C1.N12", payload
    assert payload["max_attempts"] == 4, payload


def test_next_renders_selected_platform_paths(root: Path) -> None:
    config = make_config(root / "platform-prompt-config", "ready")
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["PLATFORMS"]["zongheng"] = {
        "DIR": "F:/novel/zongheng",
        "GENRE_BASE": "F:/novel/zongheng/harness/genre-baselines.json",
        "STYLE_ANCHOR": "F:/novel/zongheng/harness/style-anchor.json",
        "GENRES": ["dushi"],
    }
    write(config, json.dumps(cfg, ensure_ascii=False))
    book = make_state_book(root, "platform-prompt", cursor="C1.N12", current_chapter=0,
                           chapters_committed=0, plan=None, platform="zongheng", genre="dushi")
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 0,
        "wordcount_records": {},
    }, ensure_ascii=False))
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "autopilot.py"), "next", "--book", str(book)],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "WORKBENCH_CONFIG": str(config)}, check=False,
    )
    assert proc.returncode == 0, (proc.returncode, proc.stdout, proc.stderr)
    payload = json.loads(proc.stdout)
    assert "F:/novel/zongheng/harness/style-anchor.json" in payload["subagent_prompt"], payload
    assert "fake/harness/style-anchor.json" not in payload["subagent_prompt"], payload


def test_manifest_uses_book_platform(root: Path) -> None:
    config = make_config(root / "manifest-config", "ready")
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["PLATFORMS"]["zongheng"] = {
        "DIR": "F:/novel/zongheng",
        "GENRE_BASE": "F:/novel/zongheng/harness/genre-baselines.json",
        "STYLE_ANCHOR": "F:/novel/zongheng/harness/style-anchor.json",
    }
    write(config, json.dumps(cfg, ensure_ascii=False))
    env = {**os.environ, "WORKBENCH_CONFIG": str(config)}
    script = SCRIPTS / "autopilot.py"
    book = root / "manifest-book"
    book.mkdir(parents=True, exist_ok=True)
    init = subprocess.run(
        [sys.executable, str(script), "init", "--title", "纵横 manifest 测试",
         "--genre", "dushi", "--target-words", "6000", "--max-chapters", "3",
         "--platform", "zongheng", "--vol-size", "3", "--book", str(book)],
        capture_output=True, text=True, encoding="utf-8", env=env, check=False,
    )
    assert init.returncode == 0, (init.returncode, init.stdout, init.stderr)
    manifest = json.loads((book / "_pipeline" / "workbench.json").read_text(encoding="utf-8"))
    assert manifest["platform"] == "F:/novel/zongheng", manifest


def test_n13(root: Path) -> None:
    from inline_runner import _chapter_check
    for status, expected in [
        ("ready", 0),
        ("blocked", 0),
        ("invalid", 2),
        ("tool_unavailable", 2),
        ("error", 2),
    ]:
        os.environ["FAKE_STORY_STATUS"] = status
        book = make_book(root / f"n13-{status}")
        rc, message = _chapter_check(book, 1, {"genre": "niandai"})
        assert rc == expected, f"N13 {status}: rc={rc}, {message}"
        if expected == 0:
            assert (book / "_pipeline" / "findings_C1.json").is_file()


def test_n16_idempotent(root: Path) -> None:
    from inline_runner import _commit_chapter
    book = make_book(root / "n16")
    state = {"words_total": 0, "chapters_committed": 0}
    rc, message = _commit_chapter(book, 1, state)
    assert rc == 0, message
    assert state["words_total"] == 2380, state


def test_n21_volume_shortfall_report(root: Path) -> None:
    from inline_runner import _package
    book = make_book(root / "n21-short-volume", words=20000)
    st = {"book": "短卷测试", "genre": "niandai", "chapters_committed": 1,
          "max_chapters": 3, "plan": {"vol_size": 3, "vol_llm_cap": 2},
          "degraded_volumes": [1], "current_chapter": 1}
    st["nodes"] = {"V1.N20": {"status": "done"}}
    write(book / "_pipeline" / "judgments_V1.N20.json", '{"verdict":"pass","items":[]}')
    write(book / "_pipeline" / "judgments_N20g.json", '{"verdict":"pass","items":[]}')
    rc, message = _package(book, st)
    assert rc == 0, message
    report = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
    assert "第1卷 1/3章" in report, report
    assert "全书汇总终审" in report, report
    write(book / "_pipeline" / "judgments_N20g.json",
          '{"verdict":"block","items":[{"id":"arc","criterion":"主线收束","verdict":"fail","level":"B"}]}')
    rc, message = _package(book, st)
    assert rc != 0 and "NOT_SUBMITTABLE" in message, message
    report = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
    assert "主线收束" in report, report
    book = make_book(root / "n21-advisory", words=20000)
    st["book"] = "卷末遗留测试"
    st["degraded_volumes"] = []
    st["nodes"] = {"V1.N20": {"status": "done", "advisory": True}}
    st["volume_advisories"] = {"V1.N20": {"summary": "主线收束不足", "items": [
        {"id": "arc", "criterion": "主线收束不足", "fix": "补足主角抉择后果"}]}}
    write(book / "_pipeline" / "judgments_V1.N20.json", json.dumps({
        "verdict": "block", "items": [{"id": "arc", "criterion": "主线收束不足",
                                           "verdict": "fail", "level": "B"}]},
        ensure_ascii=False))
    write(book / "_pipeline" / "judgments_N20g.json", '{"verdict":"pass","items":[]}')
    from inline_runner import _merge_global
    assert _merge_global(book, st)[0] == 0
    summary = (book / "投稿包" / "全书概要.md").read_text(encoding="utf-8")
    assert "V1.N20" in summary and "补足主角抉择后果" in summary, summary
    from autopilot import _write_relay
    relay = book / "_pipeline" / "relay.json"
    st.update({"current_chapter": 1, "chapters_committed": 1,
               "volume_shortfall": {"1": {"planned": 3, "actual": 1}},
               "nodes": {"V1.N07": {"status": "done", "at": "2026-10-26T12:00:00+0800"}}})
    _write_relay(book, st, "测试卷预算缺口")
    relay_doc = json.loads(relay.read_text(encoding="utf-8"))
    assert relay_doc["volume_shortfall"]["1"] == {"planned": 3, "actual": 1}
    assert relay_doc["last_node"]["id"] == "V1.N07", relay_doc
    assert relay_doc["last_volume"] == 1, relay_doc


def test_volume_n20_routes_through_global_gate_and_package(root: Path) -> None:
    """计划书完整走 V.N20 → N17g → N20g → N21，卷末遗留由全书审查收口。"""
    import contextlib
    import io
    from autopilot import load_state, write_token
    from commands import cmd_done
    from inline_runner import _merge_global, _mainline, _package
    from pipeline_spec import next_cursor

    config = make_config(root / "volume-route-config", "ready")
    previous_config = os.environ.get("WORKBENCH_CONFIG")
    os.environ["WORKBENCH_CONFIG"] = str(config)
    try:
        book = make_state_book(
            root, "volume-n20-route", max_chapters=3, current_chapter=3,
            chapters_committed=3, words_total=21000, cursor="V1.N20",
            plan={"vol_size": 3, "vol_llm_cap": 80},
            nodes={"V1.N17": {"status": "done"},
                   "V1.N18": {"status": "done"},
                   "V1.N19": {"status": "done"}},
        )
        for chapter in range(1, 4):
            write(book / "正文" / f"第{chapter:03d}章_测试.md", f"第{chapter}章内容。" * 400)
        write(book / "大纲" / "卷纲_第1卷.md", "- 主线：主角查清账目并追回损失\n")
        volume_full = "# 第一卷\n" + "卷末主线遗留问题仍未解决，需要后续审查。\n" * 20
        write(book / "投稿包" / "卷1_全文.md", volume_full)
        write(book / "_pipeline" / "judgments_V1.N20.json", json.dumps({
            "verdict": "block", "summary": "卷末主线收束仍有遗留。", "items": [{
                "id": "arc", "criterion": "主线收束不足", "quote": "卷末主线遗留问题仍未解决需要后续审查",
                "source": "投稿包/卷1_全文.md", "verdict": "fail", "level": "B",
                "fix": "概要应记录此遗留供全书终审。",
            }],
        }, ensure_ascii=False))
        write_token(book, "tok-v1n20-route", "V1.N20")
        with contextlib.redirect_stdout(io.StringIO()):
            assert cmd_done(Args(book=str(book), node="V1.N20", token="tok-v1n20-route",
                                 evidence=["_pipeline/judgments_V1.N20.json"])) == 0
        st = load_state(book)
        assert st["cursor"] == "N17g", st["cursor"]
        assert st["nodes"]["V1.N20"]["status"] == "done", st["nodes"]
        assert "V1.N20" in st["volume_advisories"], st["volume_advisories"]

        assert _merge_global(book, st)[0] == 0
        summary = (book / "投稿包" / "全书概要.md").read_text(encoding="utf-8")
        assert "V1.N20" in summary and "概要应记录此遗留" in summary, summary
        assert next_cursor(st) == "N20g"
        st["cursor"] = "N20g"
        write(book / "_pipeline" / "state.json", json.dumps(st, ensure_ascii=False))
        global_quote = "概要应记录此遗留供全书终审"
        write(book / "_pipeline" / "judgments_N20g.json", json.dumps({
            "verdict": "pass", "summary": "全书检查通过，已处理卷末遗留。", "items": [{
                "id": "arc-review", "criterion": "卷末遗留已纳入全书审查",
                "quote": global_quote, "source": "投稿包/全书概要.md",
                "verdict": "pass", "level": "A",
            }],
        }, ensure_ascii=False))
        write_token(book, "tok-n20g-route", "N20g")
        with contextlib.redirect_stdout(io.StringIO()):
            assert cmd_done(Args(book=str(book), node="N20g", token="tok-n20g-route",
                                 evidence=["_pipeline/judgments_N20g.json"])) == 0
        st = load_state(book)
        assert st["cursor"] == "N21", st["cursor"]

        tracking = {"last_committed_chapter": 3,
                    "wordcount_records": {str(n): {"actual": 7000} for n in range(1, 4)}}
        write(book / "追踪" / "_tracking-state.json", json.dumps(tracking, ensure_ascii=False))
        for chapter in range(1, 4):
            write(book / "正文" / f"第{chapter:03d}章_测试.md", f"第{chapter}章内容。" * 1800)
        rc, message = _package(book, st)
        assert rc == 0, message
        report = (book / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
        assert "第1卷：block （已转全书汇总终审）" in report and "全书 pass" in report, report
        assert _mainline(book, st) == "主角查清账目并追回损失"
        email = (book / "投稿包" / "投稿邮件.md").read_text(encoding="utf-8")
        assert "卷纲_第1卷.md" in email and "目录_第1卷.md" in email, email
        assert "主角查清账目并追回损失" in email, email
    finally:
        if previous_config is None:
            os.environ.pop("WORKBENCH_CONFIG", None)
        else:
            os.environ["WORKBENCH_CONFIG"] = previous_config


def test_status_exposes_volume_degradation(root: Path) -> None:
    import contextlib
    import io
    from autopilot import cmd_status
    book = make_state_book(root, "status-volume", plan={"vol_size": 3, "vol_llm_cap": 2},
                           degraded_volumes=[1],
                           volume_shortfall={"1": {"planned": 3, "actual": 1}})
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        assert cmd_status(Args(book=str(book))) == 0
    status = json.loads(output.getvalue())
    assert status["degraded_volumes"] == [1], status
    assert status["volume_shortfall"]["1"] == {"planned": 3, "actual": 1}, status


def test_n21_blocked(root: Path) -> None:
    from inline_runner import _package
    book = make_book(root / "n21-low", words=2380)
    st = {"book": "测试", "genre": "niandai", "chapters_committed": 1}
    rc, message = _package(book, st)
    assert rc != 0, message
    assert "NOT_SUBMITTABLE" in message, message
    assert (book / "投稿包" / "体检报告.md").is_file()

    book = make_book(root / "n21-ok", words=20000)
    rc, message = _package(book, st)
    assert rc == 0, message

    # DL-004 对齐：可见字符 >= 20000，但纯汉字 < 20000 且分歧率 > 10% 必须 fail-closed 阻断
    book_div = make_book(root / "n21-divergence-block", words=20500)
    body_text = ("汉字" * 8500) + ("abcde," * 700)  # CJK = 17000, visible = 21200, div = 19.8%
    write(book_div / "正文" / "第001章_测试.md", body_text)
    rc, message = _package(book_div, st)
    assert rc != 0, "Divergence > 10% and CJK < 20000 should block submission"
    assert "NOT_SUBMITTABLE" in message, message
    assert "分歧率" in message, message
    report = (book_div / "投稿包" / "体检报告.md").read_text(encoding="utf-8")
    assert "双口径分歧阻断（DL-004）" in report, report


def test_next_lock(root: Path) -> None:
    from autopilot import acquire_next_lock, release_next_lock
    book = root / "lockbook"
    (book / "_pipeline").mkdir(parents=True, exist_ok=True)
    first = acquire_next_lock(book)
    assert first is not None
    assert acquire_next_lock(book) is None
    release_next_lock(first)
    again = acquire_next_lock(book)
    assert again is not None
    release_next_lock(again)


# ─── 2026-10-25 P0/P1 波新增契约 ─────────────────────────────────────────────

class Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def make_state_book(root: Path, name: str, **overrides) -> Path:
    book = make_book(root / name)
    st = {
        "schema_version": 2, "book": "测试书", "genre": "niandai",
        "target_words": 20000, "max_chapters": 12,
        "created_at": "2026-10-25T00:00:00+0800",
        "current_chapter": 0, "chapters_committed": 0, "words_total": 0,
        "cursor": "N03", "nodes": {}, "decisions_taken": [],
        "pending_questions": [], "blocked_reason": None, "relay_count": 0,
    }
    st.update(overrides)
    write(book / "_pipeline" / "state.json", json.dumps(st, ensure_ascii=False))
    return book


def test_evidence_pattern_mismatch(root: Path) -> None:
    """审查 A2：持令牌者不能指认任意大文件冒充本节点产物。"""
    from commands import cmd_done
    from autopilot import write_token
    book = make_state_book(root, "a2")
    write_token(book, "tok-a2", "N03")
    # 尺寸够但不匹配 spec 期望模式（大纲/选题报告.md）
    write(book / "设定" / "冒充.md", "冒" * 800)
    rc = cmd_done(Args(book=str(book), node="N03", token="tok-a2",
                       evidence=["设定/冒充.md"]))
    assert rc == 2, "evidence 不匹配 spec 模式必须被拒"
    # 匹配模式 → 放行
    write(book / "大纲" / "选题报告.md", "选题" * 300)
    rc = cmd_done(Args(book=str(book), node="N03", token="tok-a2",
                       evidence=["大纲/选题报告.md"]))
    assert rc == 0, f"匹配模式的证据应放行：rc={rc}"


def test_done_token_via_env(root: Path) -> None:
    """审查 C1：令牌可经 WB_STEP_TOKEN 环境变量传递（不走 argv）。"""
    from commands import cmd_done
    from autopilot import write_token
    book = make_state_book(root, "c1")
    write_token(book, "tok-c1", "N03")
    write(book / "大纲" / "选题报告.md", "选题" * 300)
    os.environ["WB_STEP_TOKEN"] = "tok-c1"
    try:
        # 不传 --token，靠环境变量
        rc = cmd_done(Args(book=str(book), node="N03", token="",
                           evidence=["大纲/选题报告.md"]))
        assert rc == 0, f"env 令牌应放行：rc={rc}"
        # 环境变量错了仍然拒（--token 空 + env 错 = 空令牌）
        write_token(book, "tok-c1b", "N04")
        os.environ["WB_STEP_TOKEN"] = "wrong"
        rc = cmd_done(Args(book=str(book), node="N04", token="",
                           evidence=["大纲/选题报告.md"]))
        assert rc == 2, "错误的 env 令牌必须被拒"
    finally:
        os.environ.pop("WB_STEP_TOKEN", None)


def test_block_and_resume_need_token(root: Path) -> None:
    """审查 B5：在途 block 要令牌；人工阻断态 resume 要 --force。"""
    from commands import cmd_block, cmd_resume
    from autopilot import write_token, load_state, clear_token
    book = make_state_book(root, "b5")
    write_token(book, "tok-b5", "N03")
    rc = cmd_block(Args(book=str(book), reason="测试停机", token=""))
    assert rc == 2, "有节点在途时无令牌 block 必须被拒"
    rc = cmd_block(Args(book=str(book), reason="测试停机", token="tok-b5"))
    assert rc == 1, "持令牌 block 应生效"

    st = load_state(book)
    assert st["blocked_reason"] == "测试停机"
    # 令牌仍在途：无令牌/无 force 的 resume 被拒
    rc = cmd_resume(Args(book=str(book), token="", force=False))
    assert rc == 2, "有节点在途时无令牌 resume 必须被拒"
    # 清掉在途令牌（空闲态）后：人工阻断态仍需 --force
    clear_token(book)
    rc = cmd_resume(Args(book=str(book), token="", force=False))
    assert rc == 2, "人工阻断态无 --force 的 resume 必须被拒"
    rc = cmd_resume(Args(book=str(book), token="", force=True))
    assert rc == 0, f"--force resume 应放行：rc={rc}"
    st = load_state(book)
    assert st["blocked_reason"] is None


def test_resume_preserves_scoped_budget_reset(root: Path) -> None:
    """普通 resume 保留失败预算；显式按 scope 重置只清目标预算。"""
    from commands import cmd_resume
    from autopilot import load_state
    book = make_state_book(
        root, "b2", fix_rounds={"1": 2, "2": 1}, n20_rounds=2,
        global_fix_rounds={"V1.N08": 1, "N20g": 1},
        budget={"C1": {"rounds": 2}, "C2": {"rounds": 1},
                "V1.N08": {"rounds": 1}, "N20g": {"rounds": 1}},
        blocked_reason="终停待人工")
    rc = cmd_resume(Args(book=str(book), token="", force=True))
    assert rc == 0
    st = load_state(book)
    assert st["fix_rounds"] == {"1": 2, "2": 1}, st["fix_rounds"]
    assert st["n20_rounds"] == 2, st["n20_rounds"]
    assert st["budget"]["C1"]["rounds"] == 2, st["budget"]
    assert "run_started_at" in st

    st["blocked_reason"] = "再次终停"
    write(book / "_pipeline" / "state.json", json.dumps(st, ensure_ascii=False))
    rc = cmd_resume(Args(book=str(book), token="", force=True,
                         reset_budget=True, scope="C1"))
    assert rc == 0
    st = load_state(book)
    assert st["fix_rounds"] == {"2": 1}, st["fix_rounds"]
    assert "C1" not in st["budget"] and "C2" in st["budget"], st["budget"]
    assert st["fix_rounds"] == {"2": 1}, st["fix_rounds"]
    assert st["n20_rounds"] == 2, st["n20_rounds"]
    assert st["global_fix_rounds"] == {"V1.N08": 1, "N20g": 1}, st["global_fix_rounds"]

    st["blocked_reason"] = "无效范围不得改变预算"
    write(book / "_pipeline" / "state.json", json.dumps(st, ensure_ascii=False))
    # **用真正非法的值**（2026-11-29 改）：
    # 原来这里用 `N17g` 当「未知范围」，但 `N17g` 是**合法节点**
    # （它会产生 budget，白名单必须覆盖它，见 test_budget_scope_coverage）。
    # 旧断言「未知范围必须拒绝」在放宽白名单后失败——是**断言过时**，不是回归。
    rc = cmd_resume(Args(book=str(book), token="", force=True,
                         reset_budget=True, scope="NOT_A_NODE"))
    assert rc == 2, "非法预算范围必须拒绝"
    assert load_state(book)["budget"] == st["budget"]

    st["blocked_reason"] = "全局重置"
    write(book / "_pipeline" / "state.json", json.dumps(st, ensure_ascii=False))
    rc = cmd_resume(Args(book=str(book), token="", force=True,
                         reset_budget=True, scope="GLOBAL"))
    assert rc == 0
    st = load_state(book)
    assert st["fix_rounds"] == {}, st["fix_rounds"]
    assert st["budget"] == {}, st["budget"]
    assert st["global_fix_rounds"] == {}, st["global_fix_rounds"]
    assert st["n20_rounds"] == 0, st["n20_rounds"]


def test_resume_preserves_n14_recheck(root: Path) -> None:
    """resume 中断恢复不能丢弃 N14 改写后的 N13 复检标记。"""
    from commands import cmd_resume
    from autopilot import load_state
    book = make_state_book(root, "resume-recheck", cursor="C1.N13",
                           recheck_chapter=1)
    rc = cmd_resume(Args(book=str(book), token="", force=True))
    assert rc == 0
    st = load_state(book)
    assert st["cursor"] == "C1.N13", st["cursor"]
    assert st.get("recheck_chapter") == 1, st


def test_tracking_heal_routes_volume_boundary_to_audit(root: Path) -> None:
    """tracking 自愈发现卷末已封板时，必须先进入该卷 N17 审核。"""
    from autopilot import _heal_from_tracking, load_state
    book = make_state_book(root, "heal-volume-boundary", plan={"vol_size": 2},
                           max_chapters=4, current_chapter=1,
                           chapters_committed=1, words_total=0, cursor="C2.N16")
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 2,
        "wordcount_records": {"1": {"actual": 2000}, "2": {"actual": 2100}},
    }, ensure_ascii=False))
    st = load_state(book)
    _heal_from_tracking(book, st)
    st = load_state(book)
    assert st["cursor"] == "V1.N17", st["cursor"]

    final_book = make_state_book(root, "heal-final-volume-boundary",
                                 plan={"vol_size": 3}, max_chapters=3,
                                 current_chapter=2, chapters_committed=2,
                                 words_total=0, cursor="C3.N16")
    write(final_book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 3,
        "wordcount_records": {str(n): {"actual": 2000} for n in range(1, 4)},
    }, ensure_ascii=False))
    st = load_state(final_book)
    _heal_from_tracking(final_book, st)
    st = load_state(final_book)
    assert st["cursor"] == "V1.N17", st["cursor"]


def test_next_cursor_runs_final_volume_audit_before_global(root: Path) -> None:
    """计划书最后一章封板后仍须执行末卷 N17-N20，再进 N17g。"""
    from pipeline_spec import next_cursor
    st = {"cursor": "C4.N16", "current_chapter": 3,
          "chapters_committed": 3, "max_chapters": 4,
          "plan": {"vol_size": 2}, "words_total": 0, "target_words": 20000}
    assert next_cursor(st) == "V2.N17"
    st["cursor"] = "V2.N20"
    assert next_cursor(st) == "N17g"


def test_volume_budget_at_volume_terminal_uses_terminal_volume(root: Path) -> None:
    """卷末终审发令前应按节点所属卷检查预算，不应误读下一章所在卷。"""
    import contextlib
    import io
    from autopilot import cmd_next
    book = make_state_book(
        root, "budget-volume-terminal", cursor="V1.N20", current_chapter=2,
        chapters_committed=2, max_chapters=4,
        plan={"vol_size": 2, "vol_llm_cap": 2},
        nodes={"V1.N07": {"status": "done"}, "V1.N08": {"status": "done"}})
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        rc = cmd_next(Args(book=str(book)))
    assert rc == 0, output.getvalue()
    result = json.loads(output.getvalue())
    assert result["status"] == "volume_degraded", result
    assert result["cursor"] == "V1.N17", result


def test_block_budget_uses_chapter_scope() -> None:
    from commands import _record_block_budget
    st = {}
    rounds, total, _ = _record_block_budget(
        st, "C3.N15", [{"id": "continuity", "blocking": True}])
    assert (rounds, total) == (1, 1)
    assert st["budget"]["C3"]["rounds"] == 1, st["budget"]


def test_terminal_block_writes_relay_reason(root: Path) -> None:
    from commands import _terminal_block
    from autopilot import load_state
    book = make_state_book(root, "terminal-relay", cursor="N20")
    judgment = book / "_pipeline" / "judgments_N20.json"
    write(judgment, '{"verdict":"block","items":[]}')
    st = load_state(book)
    rc = _terminal_block(book, st, "N20", "预算停止测试", judgment)
    assert rc == 1
    relay = json.loads((book / "_pipeline" / "relay.json").read_text(encoding="utf-8"))
    assert relay["stop_reason"] == "预算停止测试", relay
    assert relay["blocked_reason"] == "预算停止测试", relay


def test_n14_done_rechecks_n13(root: Path) -> None:
    """审查 B1 / plan 5.2.2：N14 真实改写后必须先过 N13 复检。"""
    from commands import cmd_done
    from autopilot import write_token, load_state
    book = make_state_book(root, "b1", cursor="C1.N14")
    write_token(book, "tok-b1", "C1.N14")
    rc = cmd_done(Args(book=str(book), node="C1.N14", token="tok-b1",
                       evidence=["正文/第001章_测试.md"]))
    assert rc == 0, f"N14 done 应放行：rc={rc}"
    st = load_state(book)
    assert st["cursor"] == "C1.N13", st["cursor"]
    assert st.get("recheck_chapter") == 1


def test_n13_recheck_routes(root: Path) -> None:
    """复检通过 → N15；仍 blocking → 记一轮 fix_rounds 回 N14（有界）。"""
    from commands import cmd_done
    from autopilot import write_token, load_state, cmd_next
    from inline_runner import restore_best_snapshot

    # 通过路径：fake storyctl ready + gate 无 findings
    os.environ["FAKE_STORY_STATUS"] = "ready"
    book = make_state_book(root, "b1-pass", cursor="C1.N14")
    write_token(book, "tok-p", "C1.N14")
    assert cmd_done(Args(book=str(book), node="C1.N14", token="tok-p",
                         evidence=["正文/第001章_测试.md"])) == 0
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_next(Args(book=str(book)))
    assert rc == 0, buf.getvalue()
    st = load_state(book)
    assert st.get("recheck_chapter") is None, "复检标志必须被消费"
    assert st["cursor"] == "C1.N15", f"复检通过应进 N15：{st['cursor']}"

    # 仍 blocking：fake storyctl blocked → fix_rounds+1，回 N14
    # 注意：done 现在有正文预检（_text_preflight），连续拒 2 次后才放行，
    # 所以这里要按它文档化的行为循环，而不是假设一次就过。
    os.environ["FAKE_STORY_STATUS"] = "blocked"
    book = make_state_book(root, "b1-block", cursor="C1.N14")
    write_token(book, "tok-b", "C1.N14")
    released = False
    for _ in range(3):
        if cmd_done(Args(book=str(book), node="C1.N14", token="tok-b",
                         evidence=["正文/第001章_测试.md"])) == 0:
            released = True
            break
    assert released, "正文预检连续 2 次不过后必须放行，否则整条链会死锁"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cmd_next(Args(book=str(book)))
    assert rc == 0, buf.getvalue()
    st = load_state(book)
    assert st["cursor"] == "C1.N14", st["cursor"]
    assert st.get("fix_rounds", {}).get("1") == 1, st.get("fix_rounds")
    os.environ.pop("FAKE_STORY_STATUS", None)


def test_rollback_best_snapshot(root: Path) -> None:
    """审查 B3：终停时回滚 Blocker 最少的快照（plan 补丁4）。"""
    from inline_runner import restore_best_snapshot
    book = make_book(root / "b3")
    snaps = book / "_pipeline" / "snapshots"
    for tag, blocking in (("C1_before_N14_r1", 3), ("C1_before_N14_r2", 1)):
        (snaps / tag).mkdir(parents=True, exist_ok=True)
        write(snaps / tag / "第001章_测试.md", f"快照 {tag}")
    write(snaps / "manifest_C1.json", json.dumps({
        "C1_before_N14_r1": {"blocking_count": 3},
        "C1_before_N14_r2": {"blocking_count": 1},
    }, ensure_ascii=False))
    restored = restore_best_snapshot(book, 1)
    assert restored == "C1_before_N14_r2", restored
    assert "快照 C1_before_N14_r2" in (book / "正文" / "第001章_测试.md").read_text(encoding="utf-8")
    assert (book / "_pipeline" / "rollback_log.json").is_file()


STATEFUL_STORYCTL = r'''
import hashlib, json, os, sys
from pathlib import Path

args = sys.argv[1:]
status = os.environ.get("FAKE_STORY_STATUS", "ready")


def opt(name):
    return args[args.index(name) + 1] if name in args else None


if status != "ready":
    print(json.dumps({"status": "blocked",
                      "quality": {"status": "fail", "blocking_findings": [
                          {"type": "QUALITY", "message": "动作链流水账", "line": 3,
                           "excerpt": "他走过去"}]},
                      "length": {"status": "internal_pass", "actual": 2200, "target": 2200}},
                     ensure_ascii=False))
    sys.exit(0)

if "commit" not in args:
    print(json.dumps({"status": "ready", "quality": {"status": "pass", "blocking_findings": []},
                      "length": {"status": "internal_pass", "actual": 2200, "target": 2200}},
                     ensure_ascii=False))
    sys.exit(0)

project = Path(opt("--project"))
chapter = int(opt("--chapter"))
files = sorted((project / "正文").glob(f"第{chapter:03d}章_*.md"))
body = files[0].read_bytes()
state_path = project / "追踪" / "_tracking-state.json"
state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
records = state.setdefault("wordcount_records", {})
records[str(chapter)] = {"actual": len(body.decode("utf-8")), "target": 2200,
                         "body_sha256": hashlib.sha256(body).hexdigest()}
state["last_committed_chapter"] = max(int(state.get("last_committed_chapter") or 0), chapter)
state["state_revision"] = int(state.get("state_revision") or 0) + 1
state_path.parent.mkdir(parents=True, exist_ok=True)
state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps({"status": "ok",
                  "last_committed_chapter": state["last_committed_chapter"],
                  "state_revision": state["state_revision"]}, ensure_ascii=False))
'''

# 先写坏账本再失败：验证备份回滚是真的生效，而不是「没写所以没变」
FAILING_COMMIT_STORYCTL = STATEFUL_STORYCTL.replace(
    'print(json.dumps({"status": "ok",',
    'print(json.dumps({"status": "error", "error_code": "QUALITY_BLOCKED", "message": "boom"}))\n'
    'sys.exit(1)\nprint(json.dumps({"status": "ok",')


def _txn(chapter: int, revision: int) -> dict:
    return {
        "schema_version": 1, "mode": "append", "chapter": chapter,
        "chapter_title": "测试章", "expected_state_revision": revision,
        "delta": {"result": "测试结果摘要", "character_changes": [],
                  "foreshadow_changes": [], "timeline_events": [], "constraints": [],
                  "next_chapter_commitments": [], "retired_context_items": [],
                  "retired_characters": []},
        "context": {"position": {"volume": "第一卷", "volume_start_chapter": 1,
                                 "story_time": "1990 年", "scene": "厂办"},
                    "long_term_constraints": [], "active_character_names": [],
                    "continuity_risks": []},
        "character_snapshots": {},
    }


def make_commit_book(root: Path, name: str, *, last: int = 0, cursor: str | None = None,
                     with_txn: bool = True, chapters: int = 2) -> Path:
    book = root / name
    for n in range(1, chapters + 1):
        write(book / "正文" / f"第{n:03d}章_测试.md", f"第{n}章正文。" * 120)
    records = {}
    for n in range(1, last + 1):
        body = book / "正文" / f"第{n:03d}章_测试.md"
        records[str(n)] = {"actual": 2200, "target": 2200,
                           "body_sha256": hashlib.sha256(body.read_bytes()).hexdigest()}
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "schema_version": 1, "state_revision": last, "last_committed_chapter": last,
        "wordcount_records": records, "context": {}, "characters": {},
        "foreshadow": {}, "timeline": {},
    }, ensure_ascii=False))
    target = last + 1
    if with_txn:
        write(book / ".story" / "work" / f"第{target:03d}章" / "tracking.json",
              json.dumps(_txn(target, last), ensure_ascii=False))
    write(book / "_pipeline" / "state.json", json.dumps({
        "book": "测试", "genre": "niandai",
        "cursor": cursor or f"C{target}.N16",
        "current_chapter": last, "chapters_committed": last, "words_total": 0,
        "target_words": 20000, "max_chapters": 12,
        "blocked_reason": None, "pending_questions": [], "nodes": {},
    }, ensure_ascii=False))
    return book


def _ledger(book: Path) -> dict:
    return json.loads((book / "追踪" / "_tracking-state.json").read_text(encoding="utf-8"))


def test_commit_append(root: Path) -> None:
    """append 定稿成功：账本前进、state 记 N16、游标推到下一章。"""
    from commit_chapter import commit_chapter
    book = make_commit_book(root / "commit-append", "book", last=0)
    result = commit_chapter(book, 1)
    assert result["committed"] and not result["already"], result
    assert result["mode"] == "append", result
    assert _ledger(book)["last_committed_chapter"] == 1
    st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    assert st["cursor"] == "C2.N09", st["cursor"]
    assert st["nodes"]["C1.N16"]["source"] == "manual", st["nodes"]


def test_commit_already(root: Path) -> None:
    """同内容重复定稿：already 短路，revision 不前进。"""
    from commit_chapter import commit_chapter
    book = make_commit_book(root / "commit-already", "book", last=0)
    commit_chapter(book, 1)
    rev_before = _ledger(book)["state_revision"]
    second = commit_chapter(book, 1)
    assert second["already"] is True, second
    assert _ledger(book)["state_revision"] == rev_before


def test_commit_gap(root: Path) -> None:
    """跳章定稿被拒，账本不动。"""
    from commit_chapter import CommitError, commit_chapter
    book = make_commit_book(root / "commit-gap", "book", last=0)
    try:
        commit_chapter(book, 3)
    except CommitError as exc:
        assert exc.code == "chapter_gap", exc.code
    else:
        raise AssertionError("跳章定稿必须被拒")
    assert _ledger(book)["last_committed_chapter"] == 0


def test_commit_revision(root: Path) -> None:
    """已定稿章重新定稿：章数不变、dirty 归零、revision 前进。"""
    from commit_chapter import commit_chapter
    book = make_commit_book(root / "commit-revision", "book", last=1, with_txn=False)
    body = book / "正文" / "第001章_测试.md"
    body.write_text(body.read_text(encoding="utf-8") + "\n补一句。", encoding="utf-8")
    result = commit_chapter(book, 1)
    assert result["mode"] == "revision", result
    assert result["book"]["chapters_committed"] == 1, result["book"]
    assert result["book"]["dirty_count"] == 0, result["book"]


def test_commit_tracking_missing(root: Path) -> None:
    """手写章缺事务：必须拒绝，且绝不生成空事务文件。"""
    from commit_chapter import CommitError, commit_chapter
    book = make_commit_book(root / "commit-no-txn", "book", last=0, with_txn=False)
    try:
        commit_chapter(book, 1)
    except CommitError as exc:
        assert exc.code == "tracking_missing", exc.code
    else:
        raise AssertionError("缺事务必须拒绝")
    assert not (book / ".story" / "work" / "第001章" / "tracking.json").exists(), \
        "绝不能自动建空事务（会静默污染账本）"


def test_commit_gate_blocked(root: Path) -> None:
    """闸门阻断：拒绝且账本不动。"""
    from commit_chapter import CommitError, commit_chapter
    book = make_commit_book(root / "commit-blocked", "book", last=0)
    os.environ["FAKE_STORY_STATUS"] = "blocked"
    try:
        try:
            commit_chapter(book, 1)
        except CommitError as exc:
            assert exc.code == "gate_blocked", exc.code
        else:
            raise AssertionError("闸门阻断必须拒绝")
        assert _ledger(book)["last_committed_chapter"] == 0
    finally:
        os.environ.pop("FAKE_STORY_STATUS", None)


def test_commit_busy(root: Path) -> None:
    """持锁期间拒绝并发定稿。"""
    from autopilot import acquire_next_lock, release_next_lock
    from commit_chapter import CommitError, commit_chapter
    book = make_commit_book(root / "commit-busy", "book", last=0)
    lock = acquire_next_lock(book)
    try:
        try:
            commit_chapter(book, 1)
        except CommitError as exc:
            assert exc.code == "chapter_busy", exc.code
        else:
            raise AssertionError("持锁时必须拒绝")
    finally:
        release_next_lock(lock)


def test_commit_rollback(root: Path) -> None:
    """提交失败：备份回滚生效（坏工具先写账本再报错）。"""
    from commit_chapter import CommitError, commit_chapter
    book = make_commit_book(root / "commit-rollback", "book", last=0)
    before = (book / "追踪" / "_tracking-state.json").read_bytes()
    cfg_path = Path(os.environ["WORKBENCH_CONFIG"])
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    storyctl = Path(cfg["STORYCTL"])
    write(storyctl, FAILING_COMMIT_STORYCTL)
    try:
        try:
            commit_chapter(book, 1)
        except CommitError as exc:
            assert exc.code == "quality_blocked", exc.code
        else:
            raise AssertionError("提交失败必须抛错")
    finally:
        write(storyctl, STATEFUL_STORYCTL)
    assert (book / "追踪" / "_tracking-state.json").read_bytes() == before, "失败必须回滚账本"
    assert list((book / "_pipeline" / "snapshots").glob("C1_before_commit_*")), "提交前必须留备份"


FAKE_TRACKING_COMMIT = r'''
import argparse, json, sys
from pathlib import Path

ap = argparse.ArgumentParser()
sub = ap.add_subparsers(dest="cmd", required=True)
d = sub.add_parser("draft")
for x in ("--project", "--out"):
    d.add_argument(x, required=True)
d.add_argument("--chapter", type=int, required=True)
d.add_argument("--force", action="store_true")
c = sub.add_parser("commit")
for x in ("--project", "--input"):
    c.add_argument(x, required=True)
a = ap.parse_args()
if a.cmd == "draft":
    txn = {"schema_version": 1, "mode": "revision", "chapter": a.chapter,
           "chapter_title": "重建章", "expected_state_revision": 1,
           "delta": {"result": "重建摘要", "character_changes": [], "foreshadow_changes": [],
                     "timeline_events": [], "constraints": [], "next_chapter_commitments": [],
                     "retired_context_items": [], "retired_characters": []},
           "context": {"position": {"volume": "第一卷", "volume_start_chapter": 1,
                                    "story_time": "1990", "scene": "厂办"},
                       "long_term_constraints": [], "active_character_names": [],
                       "continuity_risks": []},
           "character_snapshots": {}}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(txn, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"status": "ok"}))
    sys.exit(0)
print(json.dumps({"status": "ok"}))
'''


def test_commit_suite(root: Path) -> None:
    cfg_path = make_config(root / "commitcfg", "ready")
    write(root / "commitcfg" / "fake" / "storyctl.py", STATEFUL_STORYCTL)
    write(root / "commitcfg" / "fake" / "tracking_commit.py", FAKE_TRACKING_COMMIT)
    prev = os.environ.get("WORKBENCH_CONFIG")
    os.environ["WORKBENCH_CONFIG"] = str(cfg_path)
    try:
        test_commit_append(root)
        test_commit_already(root)
        test_commit_gap(root)
        test_commit_revision(root)
        test_commit_tracking_missing(root)
        test_commit_gate_blocked(root)
        test_commit_busy(root)
        test_commit_rollback(root)
    finally:
        if prev is None:
            os.environ.pop("WORKBENCH_CONFIG", None)
        else:
            os.environ["WORKBENCH_CONFIG"] = prev




def test_init_persists_platform_volume_and_one_line(root: Path) -> None:
    """开书字段必须真的落进 state：platform / plan.vol_size / one_line。

    此前 JS 层从不传 --platform / --vol-size，Python 支持了也没人用；
    one_line 更是没有任何消费者，属于纯空转字段。
    """
    config = make_config(root / "init-fields-config", "ready")
    script = SCRIPTS / "autopilot.py"
    book = root / "init-fields-book"
    book.mkdir(parents=True, exist_ok=True)
    init = subprocess.run(
        # **`24000/12` 而不是 `20000/12`**（2026-11-30 修）：
        # `infeasible_plan` 现在按**区间**判（`mc×2000 ≤ target ≤ mc×2600`），
        # 而 12 章的可达区间是 24000–31200——`20000` 不在里面，被正确拒绝。
        # 本夹具只测「字段是否落盘」，用任意**合法**配比即可。
        [sys.executable, str(script), "init", "--title", "开书字段",
         "--genre", "shuangwen", "--target-words", "24000", "--max-chapters", "12",
         "--platform", "zongheng", "--vol-size", "20",
         "--one-line", "重回九零，从厂办开始", "--book", str(book)],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "WORKBENCH_CONFIG": str(config)}, check=False,
    )
    assert init.returncode == 0, (init.returncode, init.stdout, init.stderr)
    st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    assert st["platform"] == "zongheng", st.get("platform")
    assert (st.get("plan") or {}).get("vol_size") == 20, st.get("plan")
    assert st.get("one_line") == "重回九零，从厂办开始", st.get("one_line")


def test_render_prompt_injects_one_line(root: Path) -> None:
    """{ONE_LINE} 必须被替换：填了就带原话，没填也要给人话，不能漏出占位符或 None。"""
    config = make_config(root / "one-line-config", "ready")
    previous = os.environ.get("WORKBENCH_CONFIG")
    os.environ["WORKBENCH_CONFIG"] = str(config)
    try:
        from autopilot import render_prompt

        book = root / "one-line-book"
        filled = render_prompt("卖点：{ONE_LINE}", book, {"one_line": "重回九零，从厂办开始"})
        assert "重回九零，从厂办开始" in filled, filled

        empty = render_prompt("卖点：{ONE_LINE}", book, {})
        assert "{ONE_LINE}" not in empty, empty
        assert "None" not in empty, empty
        assert len(empty) > 4, empty
    finally:
        if previous is None:
            os.environ.pop("WORKBENCH_CONFIG", None)
        else:
            os.environ["WORKBENCH_CONFIG"] = previous


def test_tracking_fill_dry_run_then_apply(root: Path) -> None:
    """tracking-fill：默认预演不写盘，--apply 才把账本值校正进 state。

    背景：_heal_from_tracking 只在 next 时跑，而投稿预检读的是 state 里的
    words_total。漂移后、下次运行前，预检会拿错数字判断字数。
    """
    config = make_config(root / "tracking-fill-config", "ready")
    book = make_state_book(root, "tracking-fill", cursor="C1.N09",
                           current_chapter=0, chapters_committed=0, words_total=0)
    # 账本说 2 章已封板、共 4500 字；state 一无所知
    write(book / "追踪" / "_tracking-state.json", json.dumps({
        "last_committed_chapter": 2,
        "wordcount_records": {"1": {"actual": 2200}, "2": {"actual": 2300}},
    }, ensure_ascii=False))
    script = SCRIPTS / "autopilot.py"
    env = {**os.environ, "WORKBENCH_CONFIG": str(config)}

    dry = subprocess.run([sys.executable, str(script), "tracking-fill", "--book", str(book)],
                         capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    assert dry.returncode == 0, (dry.returncode, dry.stdout, dry.stderr)
    out = json.loads(dry.stdout)
    assert out["applied"] is False, out
    assert out["changed"] is True, out
    assert out["after"]["words_total"] == 4500, out
    # 预演绝不能写盘
    on_disk = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    assert on_disk["words_total"] == 0, "dry-run 竟然改了 state"

    applied = subprocess.run([sys.executable, str(script), "tracking-fill", "--book", str(book), "--apply"],
                             capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    assert applied.returncode == 0, (applied.returncode, applied.stdout, applied.stderr)
    st = json.loads((book / "_pipeline" / "state.json").read_text(encoding="utf-8"))
    assert st["words_total"] == 4500, st["words_total"]
    assert st["chapters_committed"] == 2, st["chapters_committed"]
    # 游标从第 1 章推进到第 3 章起点（账本说第 2 章已封板）
    assert st["cursor"].startswith("C3."), st["cursor"]

    # 幂等：再跑一次不该再产生变更
    again = subprocess.run([sys.executable, str(script), "tracking-fill", "--book", str(book)],
                           capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    assert again.returncode == 0
    assert json.loads(again.stdout)["changed"] is False, again.stdout


def test_mechanical_fix_contract() -> None:
    """机械修复器夹具必须全过（见 test_mechanical_fix.py）。

    为什么单独一个文件而不是内联：夹具里每条都带「期望产物 + 主语残缺检查」，
    放在这里会让本文件再长 100 行；而且它值得被单独运行来定位失败。
    """
    script = Path(__file__).resolve().parent / "test_mechanical_fix.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("机械修复器夹具未通过（MECHANICAL_FIX_FAILED）")


def test_trim_to_band_contract() -> None:
    """字数裁剪器夹具必须全过（见 test_trim_to_band.py）。

    裁剪器的失败模式很危险：它可能**删掉承载信息的段落**来凑字数
    （首版就删掉了「那张纸上有三个字：抚恤金。」）。夹具用
    MUST_SURVIVE 三处关键内容做守卫，任何一处丢失即失败。
    """
    script = Path(__file__).resolve().parent / "test_trim_to_band.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("字数裁剪器夹具未通过（TRIM_TO_BAND_FAILED）")


def test_context_md_guard_contract() -> None:
    """N11 产物防篡改守卫夹具必须全过（见 test_context_md_guard.py）。

    `追踪/上下文.md` 由脚本节点 N11 生成，是 writer 的**只读输入**。
    实测第 6 章的 writer 把它整个覆写成了另一种七栏结构，导致下一章
    读到缺 S2 上一章锚点 / S5 文风锚 / S7 事务说明的坏文件。
    """
    script = Path(__file__).resolve().parent / "test_context_md_guard.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("上下文防篡改守卫夹具未通过（CONTEXT_GUARD_FAILED）")


def test_foreshadow_due_contract() -> None:
    """到期伏笔显式标注夹具必须全过（见 test_foreshadow_due.py）。

    伏笔只写「埋第2章｜第6章」时，writer 看到「第6章」无法判断是本章到期
    还是已经过了。实测 F005/F008 计划回收章都是 6，第 6 章封板后仍未回收。
    修法：N11 把「计划回收章 ≤ 本章」且未回收的伏笔显式列进 S6，区分到期/逾期。
    """
    script = Path(__file__).resolve().parent / "test_foreshadow_due.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("到期伏笔标注夹具未通过（FORESHADOW_DUE_FAILED）")


def test_causal_diversity_contract() -> None:
    """因果词多样性检测夹具必须全过（见 test_causal_diversity.py）。

    因果**总量**指标测不出 AI 指纹：实测「果然」x44 时 causal_per_1000
    只报 3.07（区间内）、闸门全绿。只有占比看得出。
    阈值 0.60 来自 18 个七猫年代签约样本实测上界；**只报 advisory 不阻断**
    （没过配对判别验证，按项目不变式不进 gates.json 区间判定）。
    """
    script = Path(__file__).resolve().parent / "test_causal_diversity.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("因果词多样性夹具未通过（CAUSAL_DIVERSITY_FAILED）")


def test_partial_body_digest_contract() -> None:
    """断点续写 digest 夹具必须全过（见 test_partial_body_digest.py）。

    实测第 8 章的 writer 写到 1511 字卡死在高潮对峙戏，磁盘留下半截正文
    就再也动不了；新 subagent 从零重写会丢掉已有内容，编排者只能手工续写。
    修法：把已有正文尾部注入 N12 提示词，让接手者接着写。
    """
    script = Path(__file__).resolve().parent / "test_partial_body_digest.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("断点续写 digest 夹具未通过（PARTIAL_BODY_DIGEST_FAILED）")


def test_shrink_delta_contract() -> None:
    """delta 自动压缩器夹具必须全过（见 test_shrink_delta.py）。

    实测第 8 章事务写完 3087 字节、上限 3072——**差 15 字节**被打回，
    内容完全合格却要 writer 回来再改一轮。修法：超限时自动截断长度类字段，
    不碰 id / status / 枚举 / 必填结构。
    """
    script = Path(__file__).resolve().parent / "test_shrink_delta.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("delta 自动压缩夹具未通过（SHRINK_DELTA_FAILED）")


def test_ledger_integrity_contract() -> None:
    """账本完整性与封板后漂移夹具必须全过（见 test_ledger_integrity.py）。

    ① 旧压缩器用固定长度 +「…」后缀截断字段，「…」被 storyctl 当成**原文**
       写进账本——截断伪装成了原始内容。实测 E002–E005 被截成半句。
    ② sha256 此前只记录不比对：第 8 章 N16 封板后正文又被改（2383 字），
       账本仍记 2348 字，伏笔/漂移/字数基线全部错位。
    """
    script = Path(__file__).resolve().parent / "test_ledger_integrity.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("账本完整性夹具未通过（LEDGER_INTEGRITY_FAILED）")


def test_action_beat_contract() -> None:
    """动作节拍密度检测夹具必须全过（见 test_action_beat.py）。

    2026-11-17 拿到七猫侧第 2 个真实拒稿本后，action_beat_per_1000 的 AUC=0.972，
    只差「拒稿书≥3」这一条门槛 → 只能作定位线索、不能作改稿目标（判别力不变式）。

    **首版检测器自己实现了一遍口径，对两本真实拒稿样本都报 0 条**——
    口径错了等于没测。夹具用真实拒稿样本当断言基准：口径再错一次立刻失败。
    """
    script = Path(__file__).resolve().parent / "test_action_beat.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("动作节拍密度夹具未通过（ACTION_BEAT_FAILED）")


def test_shrink_delta_floor_contract() -> None:
    """压缩器保底长度夹具必须全过（见 test_shrink_delta_floor.py）。

    2026-11-17 实测：`cut = max(4, len-over-8)` 在 over 大于字段长度时下溢成负数，
    max 取 4 —— 一句 60 字的 result 被砍成「陆明用爹」四个字，然后原样写进账本与
    上下文.md。**这不是截断，是信息摧毁，且伪装成了原始内容。**
    """
    script = Path(__file__).resolve().parent / "test_shrink_delta_floor.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("压缩器保底长度夹具未通过（SHRINK_DELTA_FLOOR_FAILED）")


def test_relative_days_contract() -> None:
    """相对日互斥检查夹具必须全过（见 test_relative_days.py）。

    2026-11-18 第二轮红队挖出全书 7 处日期网断裂（同一份报告的落款日在
    相隔 ≥3 天的两章里都叫「前天」；父亲死亡时间三处互斥；顶职半年却写
    「这两年签字都落在他一人身上」；月产 87 件与停一天少交 24 件差 8 倍）。

    **这类缺陷是可计算的**，但当时工具查不出——账本 story_time 全是
    「1983年某日」，没有具体日期锚。
    """
    script = Path(__file__).resolve().parent / "test_relative_days.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("相对日互斥夹具未通过（RELATIVE_DAYS_FAILED）")


def test_cross_chapter_duplicate_contract() -> None:
    """跨章逐字重复检测夹具必须全过（见 test_cross_chapter_duplicate.py）。

    2026-11-18 三轮红队反复挖出「爽点只有一个模子」：
    第3↔4章 26 字逐字相同、第7↔9章塞尺句 18 字逐字相同。
    **我自己也制造过新的逐字重复**——为消除第9章的重复而改成与第7章一字不差。
    人工逐章比对抓不到这种自己制造的重复，必须靠最长公共子串检测。
    """
    script = Path(__file__).resolve().parent / "test_cross_chapter_duplicate.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("跨章逐字重复夹具未通过（CROSS_CHAPTER_DUP_FAILED）")


def test_daychain_contract() -> None:
    """日链一致性校验夹具必须全过（见 test_daychain.py）。

    2026-11-19：四轮红队最重的一类缺陷是**日期网断裂**（8+ 处）——
    同一份报告的落款日在相隔 3 天的两章里都叫「前天」；第5章「封条是事故
    前一天贴的」而第3/4章锁死封条于事故**后**一天；第9章「这两年…鉴定签字」
    而签字权 4 天前才拿到。

    **这些全部可计算**——把每章钉到绝对日（D0…D7）就能交叉校验。
    此前查不出，因为账本 story_time 全是「1983年某日」，没有绝对日锚。
    """
    script = Path(__file__).resolve().parent / "test_daychain.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("日链一致性夹具未通过（DAYCHAIN_FAILED）")


def test_coldstart_contract() -> None:
    """冷启动夹具必须全过（见 test_coldstart.py）。

    2026-11-19：四轮红队的「日期网断裂」检测可自动检出，但前提是书里有
    `追踪/时间线/日链.md` 与 `追踪/复沓锚句.md`——**此前这两样只在被调试过
    的书里手工长出来**，新书一开就没有，于是这些检测对新书全部失效
    （冷启动实测：日链检测对新书静默返回 0 条，既不报也不提示）。

    修法：`autopilot.py init` 生成两个骨架模板；缺基准文件时检测器
    **明确报出**而不是静默通过。
    """
    script = Path(__file__).resolve().parent / "test_coldstart.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("冷启动夹具未通过（COLDSTART_FAILED）")


def test_unattended_contract() -> None:
    """无人值守夹具必须全过（见 test_unattended.py）。

    2026-11-19：本会话 subagent 静默死亡 10+ 次，每次都要求人工发现 → resume → 重派。
    **一条每隔一次就断的流水线，不能声称「工具能完成目标」。**

    P2 运行时（server/cli.mjs run）由后端自己调模型、写证据、交令牌，
    **没有对话 subagent 这个失败模式**——实测一次无人值守推进 12 个节点。

    用 --mock（零成本）验证：状态机能无人值守前进，且守卫会在该拦的地方
    （mock 不填追踪事务 → tracking_incomplete）精确停下。拦不住才是缺陷。
    """
    script = Path(__file__).resolve().parent / "test_unattended.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("无人值守夹具未通过（UNATTENDED_FAILED）")


def test_wordcount_caliber_contract() -> None:
    """字数双口径夹具必须全过（见 test_wordcount_caliber.py）。

    2026-11-19 实测：同一套工具里两个检查器对**同一份稿子**给出相反结论——
    `体检报告.md` 说 20903 字可投，`qimao_check.py` 报 BLOCK Q01（纯汉字 17822）。

    根因：Q01 旧实现「判定仍按纯汉字（保持历史可比）」，而平台 api_words
    **实测与可见字符同口径、与纯汉字 0 章相等**（24 章实测）。拿汉字口径去
    BLOCK 一份平台会收的稿子，是**假 BLOCK**，会挡住合法投稿。

    修法：可见字符不达标才 BLOCK；仅汉字不足则降 CONFIRM（人工后台核对）。
    """
    script = Path(__file__).resolve().parent / "test_wordcount_caliber.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("字数双口径夹具未通过（WORDCOUNT_CALIBER_FAILED）")


def test_gate_prompt_schema_contract() -> None:
    """闸门提示词必须自带裁决结构（见 test_gate_prompt_schema.py）。

    2026-11-19 冷启动实测：`N06 设定校验` 的提示词只写「格式同 N04」，
    而 subagent **看不到 N04 的提示词**，于是自己发明键名（`checks` / 顶层 `quote`），
    `done` 以 `quote_check_failed: items 为空` 拒收——**任何书跑到 N06 都会卡住**。

    这类缺陷的特点：**提示词之间互相引用，但引用目标对执行者不可见。**
    写法上「格式同 N04」读起来自然，运行时等于没说。

    本夹具要求每个 verify 节点自带完整 JSON 结构、无跨节点引用、说明 items 不可为空。
    """
    script = Path(__file__).resolve().parent / "test_gate_prompt_schema.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("闸门提示词结构夹具未通过（GATE_SCHEMA_FAILED）")


def test_judgment_normalize_contract() -> None:
    """裁决归一化层必须全过（见 test_judgment_normalize.py）。

    2026-11-19 冷启动实测：judge 写了一份内容全对的裁决（5 个维度都查了、
    引文是从 `设定/文风.md` 逐字抄的），只因把裁决项放在 `checks` 而不是
    `items`、键名用 `name`/`result`/`detail`，就被 `done` 以
    `quote_check_failed: items 为空` **整份判废**。被废掉的是语义有效的工作，
    丢掉的只是接口约定；报错又不自解释（只说「items 为空」），
    加上对话路径没有 P2 那样的自愈回路，一轮好裁决就此空转。

    修法三层：① 提示词自带结构（test_gate_prompt_schema）
    ② 归一化层（键名/容器别名 → canonical；散文回捞逐字引文；引文命中但
    source 写错 → 改指）③ 报错自带结构/规则/允许清单/可抄示例，失败落盘
    state.last_failure 并在下次 `next` 回灌「上一轮失败反馈」。

    实质要求一条没放松：fail 项必须给命中源文件的逐字引文；整份裁决至少
    要有一条命中引文；引文不命中 / source 越界 / block 无 fail 项 一律拒。
    """
    script = Path(__file__).resolve().parent / "test_judgment_normalize.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("裁决归一化夹具未通过（JUDGMENT_NORMALIZE_FAILED）")


def test_stale_gate_contract() -> None:
    """过期绿灯必须被检出、阻断，且有可走的补救路径（见 test_stale_gate.py）。

    2026-11-20 实测：逆袭书 C1/C3/C6 的章级裁决共 10 条引文在当前正文里
    已经找不到——正文被微改过（「又添**了**一句」→「又添一句」）。
    **漂移检测看不见它**：revision 定稿把正文和账本 sha 一起更新，账本与磁盘
    一致，看不出「被合法修订但没重裁」。于是裁决的节点状态仍写着 done，
    是一份**过期绿灯**。

    修法三件套：① 检测（逐条验证引文是否仍命中当前正文）② 阻断（N21 打包
    判不可投）③ 补救（`autopilot.py rejudge` 带外重判，**不动流水线游标**——
    流水线是线性的，回退会把已完稿的书重新拉回写作链）。
    """
    script = Path(__file__).resolve().parent / "test_stale_gate.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("过期绿灯夹具未通过（STALE_GATE_FAILED）")


def test_auto_trim_contract() -> None:
    """自动裁剪必须真的发生（见 test_auto_trim.py）。

    2026-11-20 实测：`_text_preflight` 的自动裁剪写于 2026-11-17，用来替掉
    「超长章由人逐段读、逐段删」的手工活（实测第 2 章手工裁了 689 字）。
    但它**从来没跑起来过**：`from inline_runner import trim_to_band,
    CHAPTER_BODY_MAX_CHARS` 抛 ImportError（常量在 pipeline_spec 里），
    且 `wordcount_core`（平台字数口径的唯一实现）只在技能目录里、从没挂到
    sys.path——而裸 `except Exception` 把这两个错吞成「没什么可裁」。
    于是「工具坏了」和「没发现问题」变成同一件事。

    修法：常量从 pipeline_spec 导入；`inline_runner.visible_chars()` 按 config
    里的 STORY_LONG_WRITE 挂技能 scripts 目录（只挂路径不抄实现）；裁剪失败
    不再吞，原因写进返回载荷的 `auto_trim_error`。
    """
    script = Path(__file__).resolve().parent / "test_auto_trim.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("自动裁剪夹具未通过（AUTO_TRIM_FAILED）")


def test_causal_contract() -> None:
    """因果收尾率与因果密度上限不得互相矛盾（见 test_causal_contract.py）。

    2026-11-20 实测：写作契约同一页上写了两条互斥的规则——「收尾带因果词的段落
    应 60%–85%」与「因果密度 ≤6.0/千字」。算术：2200 字 ÷ 段/千字 33 ⇒ 73 段；
    60% ⇒ 44 段要带因果词；而 6.0/千字 × 2.2 ⇒ 全章只允许 13 个计分因果词。
    44 > 13，不可达。

    实测后果：一个 writer 直接向编排者报告「这两条规则互斥」；另一个只好用
    **闸门不统计**的词凑收尾率——达标了，但那些词不在 CAUSAL 词表里，等于用漏洞
    而不是用规则。

    修法：以标定过的密度区间为准（1.0–6.0/千字，14 本签约书，不能改），收尾率
    改成算得通的 1/4–1/3，并把算术写进契约。夹具会**自己算一遍**：从契约读出
    段/千字带与密度上限，算出收尾率可达上限，断言契约写下的目标 ≤ 该上限——
    以后谁再写死一个数，这个夹具会当场挂掉。
    """
    script = Path(__file__).resolve().parent / "test_causal_contract.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("因果契约夹具未通过（CAUSAL_CONTRACT_FAILED）")


def test_tracking_retired() -> None:
    """退役声明必须逐字原文（见 test_tracking_retired.py）。

    2026-11-20 实测：writer 明明在 delta.retired_context_items 里声明了被删的
    context 条目，`done` 仍报「context items were dropped without being
    declared」——**报错信息与真实原因完全对不上**。真因是工作台的规整器为了把
    delta 压到 3072 字节，把退役声明**截到 30 字**，而工具做的是精确集合比对，
    截断一个字就匹配不上。更深一层：预检的体积口径**排除** retired，
    压缩器的口径**包含**它，同一份事务两处口径不同 → 压缩被触发 → 截断。

    修法：压缩器口径与预检对齐（都排除 retired）；退役声明不截断（工具提交时
    会按账本重新生成）；规整器顺手还原历史上被截断过的声明。
    """
    script = Path(__file__).resolve().parent / "test_tracking_retired.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("退役声明夹具未通过（TRACKING_RETIRED_FAILED）")


def test_editor_criteria_scan_contract() -> None:
    """编辑口径自动化扫描夹具必须全过（见 test_editor_criteria_scan.py）。"""
    script = Path(__file__).resolve().parent / "test_editor_criteria_scan.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("编辑口径自动化扫描夹具未通过（EDITOR_CRITERIA_SCAN_FAILED）")


def test_causal_rotator_contract() -> None:
    """因果词多样性自动轮换器夹具必须全过（见 test_causal_rotator.py）。"""
    script = Path(__file__).resolve().parent / "test_causal_rotator.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-2000:])
        print(proc.stderr[-1000:])
        raise AssertionError("因果词多样性轮换夹具未通过（CAUSAL_ROTATOR_FAILED）")


def test_partial_outline_digest_contract() -> None:
    """细纲断点续写注入：当 writer 中途死掉留下半成品细纲时，必须生成断点摘要。"""
    from pipeline_spec import _partial_outline_digest
    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp)
        outline_dir = book / "大纲"
        outline_dir.mkdir(parents=True, exist_ok=True)
        st = {}
        assert _partial_outline_digest(st, book, 1) == ""

        draft_text = """# 第001章 细纲

- 核心事件：换名字引发冲突
- 字数目标：2200字
- 字数口径：visible_chars_v1
- 目标情绪：憋屈转震惊
### 内容概括
起因：名单被调换。
发展：陆明前去质问。
"""
        (outline_dir / "细纲_第001章.md").write_text(draft_text, encoding="utf-8")
        digest = _partial_outline_digest(st, book, 1)
        assert "【本章细纲已有草稿" in digest, digest
        assert "请基于已有结构补完" in digest, digest


def test_architecture_consistency_gate_contract() -> None:
    """架构因果门禁：细纲四拍节拍流执行率与提前释放禁令 fail-closed 阻断。"""
    from architecture_consistency_gate import verify_chapter_architecture
    with tempfile.TemporaryDirectory() as tmp:
        book = Path(tmp)
        outline_file = book / "细纲.md"
        text_file = book / "正文.md"
        outline_file.write_text("""# 第001章 细纲
- 核心事件：大伯逼主角放弃顶职名额按手印，陈砚当场掀桌撕毁协议断亲
- 本章禁止提前释放：禁止第一章让大伯全家提前下跪求饶
### 情节安排
- 第一拍（压抑危机）：前200字大伯陈富贵破门逼签协议。
- 第二拍（觉醒反击）：陈砚夺下协议撕成粉碎。
- 第三拍（抽翻立威）：陈砚反手抽翻堂弟立威。
- 第四拍（夜探厂办）：陈砚锁门夜奔厂办。
""", encoding="utf-8")
        good_text = """大伯陈富贵破门逼签协议，强扯重病妹妹按手印！
陈砚夺下协议撕成粉碎，冷眼看着贪婪的大伯。
堂弟还想逞凶，陈砚反手一巴掌抽翻堂弟！
陈砚锁好房门，收起底联，夜奔厂办！"""
        text_file.write_text(good_text, encoding="utf-8")
        res = verify_chapter_architecture(str(outline_file), str(text_file))
        assert res["ok"], res
        assert res["beat_execution"]["rate"] >= 0.75

        # 触犯禁止提前释放禁令
        bad_text = good_text + "\n大伯陈富贵吓得浑身发抖，当场跪地求饶！"
        text_file.write_text(bad_text, encoding="utf-8")
        res_bad = verify_chapter_architecture(str(outline_file), str(text_file))
        assert not res_bad["ok"], "Advance reveal violation must fail architecture gate!"
        assert len(res_bad["advance_reveal_violations"]) > 0


def test_persona_confidence_probe_contract() -> None:
    """人设置信度审查：主角主动性决策评分与被动降智屈服拦截。"""
    from persona_confidence_probe import probe_chapter_persona_confidence
    good_prose = """陈砚冷笑一声，反手夺过协议当场撕碎！
陈砚目光如刀，厉声喝道：“休想拿走我父亲的名额！”
随后陈砚果断锁门，直奔厂办。"""
    res = probe_chapter_persona_confidence(good_prose, protagonist_name="陈砚")
    assert res["ok"], res
    assert res["agency"]["proactive_actions"] >= 2

    # 被动降智屈服文本
    passive_prose = """陈砚委屈得直掉眼泪，面对大伯只能唯唯诺诺，心甘情愿让出顶职名额，毫无反抗之力任由摆布。"""
    res_passive = probe_chapter_persona_confidence(passive_prose, protagonist_name="陈砚")
    assert not res_passive["ok"], "Passive submission must fail agency check!"
    assert res_passive["agency"]["submission_hits"] >= 1


def test_fetch_positive_tags() -> None:
    """榜单题材标签必须抽得到（见 test_fetch_positive_tags.py）。

    2026-11-28 实测：`fetch_positive.py --trends` 的产物唯一的用途是喂
    `qimao_check` 的 Q21「题材与当期收稿方向匹配」，但旧实现的标签正则只抓到
    书页里的**第一个** qm-tag——那是状态徽章「连载中」，题材标签（嵌在 `<a>` 里）
    一个都抓不到。旧产物长这样：

        top_tags = [连载中(20), 连载中(20), ...]   ← 对 Q21 毫无用处

    修法：解析 tags-wrap 容器，剥掉嵌套标签，**状态徽章与题材标签分字段**，
    并给产物加 `top_genre_tags`；另加**空样本护栏**（抓不到书 / 只抓到 <50%
    → 抛错，不写空壳快照）与 SSL 失败的可执行提示。
    """
    script = Path(__file__).resolve().parent / "test_fetch_positive_tags.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("榜单标签夹具未通过（FETCH_TAGS_FAILED）")


def test_reopen() -> None:
    """已完稿的书改正文后，必须有正规路径重跑终审链（见 test_reopen.py）。

    2026-11-28 实测：三本书都已有投稿包（游标 `__done__`）。正文被改写后
    **没有任何合法路径**重跑 N17→N21：`next_cursor` 只往前走；
    `_heal_from_tracking` 的自愈只在游标是 `C{n}.` 节点且落后于账本时才拨回；
    `resume` 只清阻断态。于是「改完稿再体检」只能手改 state.json。

    `autopilot.py reopen` 补上这条路径，且**只动游标**——账本与正文一个字
    都不许碰（夹具逐项断言）。
    """
    script = Path(__file__).resolve().parent / "test_reopen.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("reopen 夹具未通过（REOPEN_FAILED）")


def test_gate_alignment() -> None:
    """同一份正文，两套检测器不得给出相反结论（见 test_gate_alignment.py）。

    2026-11-28 实测两处真缺陷：

    ① **同一份稿子两套结论**：`qimao_check` 的 Q10b（文笔套话）判 WARN，
       而 `commercial_tension_probe`（N19 走的路）对同一份正文判 BLOCK。
       N21 打包只信前者 → 出现「N19 说必改、N21 说可投」。《退婚神选》
       就是这么被判「可投」的，而它前 8 章在 N19 有 8 处阻断。

    ② **结论随检测器演进悄悄过期**：`commercial_tension_probe.py` 11-28 16:16
       改过，而《退婚神选》的 N19 结论生成于 11-23 17:19。同一份正文
       （第 4、8 章自 11-21 起未变），旧判「商业张力达标」，新判 3 条阻断。
       报告与代码不同源，却没有任何地方提示，人只看到体检报告里的「可投」。

    修法：Q10b 与 probe 同口径（真书规模 ≥3000 汉字、成章 ≥3、阻断 ≥3 才启用，
    避免误伤合成夹具）；findings 记录检测器指纹，N21 对不上即判「结论已过期」。
    """
    script = Path(__file__).resolve().parent / "test_gate_alignment.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("闸门口径对齐夹具未通过（GATE_ALIGNMENT_FAILED）")


def test_divergence_threshold() -> None:
    """双口径分歧阈值不得把正常中文小说判成异常（见 test_divergence_threshold.py）。

    2026-11-29 实测：`_package` 用「可见字符 vs 纯汉字分歧率 > 10%」阻断投稿，
    而项目自己的实测文档就写着「纯汉字口径下 2000 字章节约 1700 汉字
    （2098 → 1750，差 348 字，即 **16.6%**）」——
    **16.6% 是中文小说的正常分歧率**（标点占 10–17%）。
    拿 10% 当阻断线，等于把每一本正常中文小说都判成「分歧异常」。

    实测四本书：15.4% / 15.2% / 16.9% / 10.7%，全部超 10%。

    修法：阈值提到 22%（实测上限 16.9% + 5 个百分点余量）。
    修前《冷启动验收书》判「不可投（分歧率 15.4% > 10%）」，
    修后同一份正文（一字未改）判「**可投**」。
    """
    script = Path(__file__).resolve().parent / "test_divergence_threshold.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("双口径分歧阈值夹具未通过（DIVERGENCE_FAILED）")


def test_package_hints() -> None:
    """打包失败的报错必须告诉人「下一步做什么」（见 test_package_hints.py）。

    2026-11-29 实测：`_package` 遇到全文.md 缺失时只报「N17 未成功」——
    说了什么坏了，没说该怎么办。而《顶职》停在那个状态时**一切正常**
    （cursor=C10.N09、已封板 9 章、账本一致），只是流水线还没跑到合成。
    用户看到「未成功」会去查 N17 为什么失败，而真相是「还没跑到」。

    修法：按实际状态给三种指引（零封板 / 停在章节节点 / 产物缺失），
    各配一条具体命令。夹具断言三种分支都给出正确且可执行的下一步。
    """
    script = Path(__file__).resolve().parent / "test_package_hints.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("打包报错指引夹具未通过（PACKAGE_HINTS_FAILED）")


def test_genre_fit_probe() -> None:
    """检测器的关键词表不能只有爽文/玄幻（见 test_genre_fit_probe.py）。

    2026-11-29 实测：`commercial_tension_probe.py` 三条核心判据的关键词表
    几乎全是爽文/宅斗词，对年代文完全失效：

    | 判据 | 旧表里的词 | 年代文实际写法 |
    |---|---|---|
    | 开篇冲突 | 撕碎/退婚/跪下/抄家 | 「事故责任」单子拍在导轨上、逼签 |
    | 章末卡点 | 杀意/拔刀/嘴角勾起 | 「明早七点半，我挂轮试切」 |
    | 围观震惊（硬性） | 配角震惊/对手破防 | 年代文靠数据/程序说服人 |

    三本**已通过 N20 终审**的年代书被连环误判：
    缺卡点率 77.8% / 66.7% / 66.7%，商业阻断 3 / 3 / 2。

    修法：补年代/职场题材的开篇冲突词（事故责任/停职/清退/扣奖金/赔钱…）、
    章末卡点信号（时间承诺/行动姿态/决心预告/线索指向/认知缺口），
    并把「围观震惊流」从年代文的硬性要求降为 advisory（**爽文仍强制**）。

    修后：缺卡点 22% / 11% / 22%，商业阻断 0 / 0 / 0。
    """
    script = Path(__file__).resolve().parent / "test_genre_fit_probe.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("题材适配夹具未通过（GENRE_FIT_FAILED）")


def test_module_duplication() -> None:
    """同名模块不得在两个工具目录里各存一份（见 test_module_duplication.py）。

    2026-11-29 血案：`commercial_tension_probe.py` 在两个目录各有一份，
    `inline_runner` 在 `scripts/` 下 → **N19 一直加载 scripts 那份**。
    我改了 `tools/` 那份整整一轮，工具行为一点没变；而验证脚本因为先插了
    `tools` 路径，显示"修复成功"。最终清点时结果回退才暴露。

    这个假象比改错代码严重：**它让错误的修复看起来是成功的**。

    夹具断言：登记在案的重复必须**逻辑一致**（忽略注释/空行），
    只改一份就红。这是唯一能防住「改错文件」的机械手段。
    """
    script = Path(__file__).resolve().parent / "test_module_duplication.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("同名模块重复检查未通过（MODULE_DUP_FAILED）")


def test_stale_token() -> None:
    """陈旧令牌不得永久卡死一本书（见 test_stale_token.py）。

    2026-11-29 实测的真实死锁：《逆袭从掌控系统开始》的 `.step_token` 是
    **2026-11-21T10:22** 签发的（节点 N20），过期 8 天，`nodes` 里没有任何
    running 节点——就是个孤儿令牌。它让 `commit --revision` 永远返回
    `chapter_busy`，于是：

        N20 判 block（4 处复沓）→ 要改正文 → 改正文要先 commit 重封
          → commit 被孤儿令牌挡住 → **死锁，这本书无法修复**

    `autopilot.next` 早就有 `node_stale` 判定（默认 1800 秒），
    `commit_chapter` 完全没有——同一个问题两处判法不一致。

    修法：`commit_chapter` 也判陈旧（超龄，或节点非 running 且超龄 60 秒）
    → 清令牌放行。正在跑的流水线不受影响。

    夹具用**真实书**做基底（storyctl 复检对目录/细纲/字数目标有一整套要求，
    合成夹具每补一项就多一个待补项，测不到真正要测的东西）。
    """
    script = Path(__file__).resolve().parent / "test_stale_token.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("陈旧令牌夹具未通过（STALE_TOKEN_FAILED）")


def test_prose_pattern_single_source() -> None:
    """文笔正则只能有一份定义（见 test_prose_pattern_single_source.py）。

    2026-11-29：`qimao_check.py` 与 `commercial_tension_probe.py` 各自维护了
    「AI 副词癖 / 反应套话 / 直白情绪概括」正则，**逐字相同**。

    抄一份的后果已经出现过（第 50 节）：Q10b 与 N19 对同一份正文给出
    **相反结论**——Q10b 判 WARN、probe 判 BLOCK。N21 只信 Q10b，
    于是《退婚神选》被判「可投」，而它前 8 章在 N19 有 8 处阻断。

    修法：qimao_check 改为 import probe 的正则（单一真源），保留 fallback
    （它是命令行工具，不能因库不可用就瘫掉）。

    夹具断言「同一对象」而非「内容相同」——内容相同只是暂时没漂移。
    """
    script = Path(__file__).resolve().parent / "test_prose_pattern_single_source.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("文笔正则单一真源夹具未通过（PROSE_PAT_FAILED）")


def test_q10b_three_tier() -> None:
    """Q10b 三档判级必须与 probe 同源（见 test_q10b_three_tier.py）。

    2026-11-29，这一条修了三次才修对：

    ① 判级不同源（第 50 节）：Q10b 用 12.0/10.0 判 WARN，probe 用
       20.0+4处/5处+16.0 判 BLOCK —— 同一份正文两个结论。
    ② 只修了 BLOCK，WARN 还是自己的阈值 —— 同一行里两套阈值并存。
    ③ 改了 WARN 但**取错字段 + 吞异常**：`prose_advisory` 字段不存在（恒空）；
       对字符串调 `.get('chapter')` 抛 AttributeError 被 except 吞掉
       → `_probe_ok = False` → **整个 probe 分支作废**，静默退回本地阈值。

    讽刺的是：我在同一段代码注释里刚写完「吞异常把工具坏了和没发现问题
    混成一件事」，然后自己又犯了一次。

    夹具断言三档：BLOCK（有阻断）/ WARN（只有 advisory）/ INFO（都无），
    并要求 WARN 的理由来自 probe 而不是本地密度阈值。
    """
    script = Path(__file__).resolve().parent / "test_q10b_three_tier.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("Q10b 三档判级夹具未通过（Q10B_TIERS_FAILED）")


def test_coldstart_walk() -> None:
    """真冷启动：新书能否按协议从 init 推进（见 test_coldstart_walk.py）。

    2026-11-29：`test_coldstart.py` 只验证「init 生成了骨架文件」，
    **完全没有验证「新书能否按协议一路推进」**——而后者才是
    「工具能否完成目标」的核心判据。现有三本书都是历史遗留，不代表新书路径。

    这轮实测把协议契约摸清了（都是踩出来的）：

    | 契约 | 说明 |
    |---|---|
    | `next` 只签发一次令牌 | 连续两次 `next` 返回 `node_running`，必须先 `done` |
    | 令牌在 `done_cmd_for_orchestrator_only` 里 | **不是** `step_token` 字段 |
    | 证据有最小尺寸 | 小于 600B 报 `evidence_invalid` |
    | 裁决 quote 必须是源文件里连续的 12-30 字原文 | 占位过不了——防伪证的设计 |

    夹具断言：init 成功 → N03 → 连续 next 报 node_running（正确语义）→
    按协议推进到 **N05**，且不卡在同一个节点。
    """
    script = Path(__file__).resolve().parent / "test_coldstart_walk.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("真冷启动夹具未通过（COLDSTART_WALK_FAILED）")


def test_script_failure_output() -> None:
    """脚本失败时必须说得出原因（见 test_script_failure_output.py）。

    2026-11-29 实测：`_outline_gate()` 的失败分支只返回 stdout：

    ```python
    rc, sout, serr = run_script_capture(cmd, book)
    if rc != 0:
        return rc, sout        # ← stderr 里的原因丢了
    ```

    而 node 检查器的错误原因通常在 stderr。于是 `next` 报
    `{"error":"script_failed","node":"C10.N10","output":""}`——**空字符串**。

    实测《顶职》卡在 C10.N10，`output` 长度 = 0。修后同一节点返回 800 字节，
    精确指出「字数目标：未识别；字数口径 visible_chars_v1：false」——
    那是《顶职》第 10 章细纲**真实存在**的问题，但修复前看不到。

    夹具同时断言：失败分支引用 stderr、标明输出来源、两路都空时给可执行信息。
    """
    script = Path(__file__).resolve().parent / "test_script_failure_output.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("脚本失败输出夹具未通过（SCRIPT_FAILURE_FAILED）")


def test_probe_load_visible() -> None:
    """检测器加载失败不得等于「检测通过」（见 test_probe_load_visible.py）。

    2026-11-29，这是「吞异常」的第 4 次：

    ```python
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None            # ← 静默
    ```

    调用方 `if sp is not None: ...` —— **加载失败 = 检测静默跳过**。
    N19 会带着「零发现」报「风格稳定」，而它根本没测。

    同类事故已四次：`_ctp is None`（Q10b 退回本地阈值）、
    `probe_advisory` 取错字段（WARN 恒不触发）、
    `_outline_gate` 只返回 stdout（失败原因丢失）、本处。

    修法：加 `strict` 参数——默认仍返回 None（向后兼容），
    闸门路径用 `strict=True` 抛错，`_style_drift` 返回 `err=True` + 具体原因。

    夹具断言：正常配置不误伤、探针不可用时报错且点名路径与异常类型、
    「没测」（items 空 + err=True）与「没问题」（items 空 + err=False）可区分。
    """
    script = Path(__file__).resolve().parent / "test_probe_load_visible.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("探针加载可见性夹具未通过（PROBE_LOAD_FAILED）")


def test_repair_loop() -> None:
    """N20 判 block 后能否修好并重新打包（见 test_repair_loop.py）。

    2026-11-29：前面几轮验证的都是**单点**（阈值、判级、报错、令牌）。
    但「工具能否完成目标」的真正判据是：**被判 block 的书，能不能按裁决
    改好、重新打包成可投**。这条路径从来没被机械验证过，而它是所有
    修复工作的终点——N20f、rejudge、reopen 都是为它服务的。

    实测能走通（《逆袭从掌控系统开始》临时副本）：

        N20 block（1 条 B 级：跨章复沓 4 处）
          → 按 fix 逐行改（第 4/5/7/9 章）
            → 逐章 commit --revision（4 章 rc=0）
              → rejudge --node N20（返回 done_cmd）
                → judge 重写裁决 → done（rejudged=true）
                  → reopen N18 → next → N21 打包 → **rc=0，体检=可投**

    途中撞到两个真实约束，都写进了夹具：
    ① 改稿会撞字数带（第 7 章多 2 字 → `LENGTH_OVER`），闸门正确拦截；
    ② `rejudge` 不是「重新裁决」，是「签发令牌」——不跑 `done` 状态不变。
    """
    script = Path(__file__).resolve().parent / "test_repair_loop.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("修复闭环夹具未通过（REPAIR_LOOP_FAILED）")


def _run_fixture(script_name: str, label: str, ok_marker: str) -> None:
    """跑一个外部夹具脚本，失败即抛。

    **为什么需要这个统一入口**（2026-11-29）：
    磁盘上有 3 个夹具（`test_commercial_tension` / `test_prose_quality_gate`
    / `test_signed_corpus_anatomy`）**完全没被 main 调用**——它们单独跑都通过，
    但从未纳入全量回归，等于**测试存在但不设防**。
    而它们覆盖的正是核心闸门：商业张力探针、文笔质量门禁、签约语料基准。

    统一入口的好处：注册只需一行，不会再漏。
    """
    script = Path(__file__).resolve().parent / f"{script_name}.py"
    if not script.is_file():
        raise AssertionError(f"夹具文件不存在：{script}")
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError(f"{label}未通过（{ok_marker}）")


def test_commercial_tension_core() -> None:
    """商业张力探针与模板套件（见 test_commercial_tension.py）。

    覆盖：probe 自检、爆款模板解析、`init --template`、
    `_chapter_check` 集成、`_endgame_scan` 集成。
    **此前未纳入全量回归**（2026-11-29 发现）。
    """
    _run_fixture("test_commercial_tension", "商业张力探针套件", "COMMERCIAL_TENSION_FAILED")


def test_prose_quality_gate_core() -> None:
    """文笔质量门禁（见 test_prose_quality_gate.py）。

    核心证明：对 8 本真实签约书（24 章）**零误杀**；
    对被拒稿精确抓出孤立引号、0 对白、副词癖、套话堆砌、近距复述。
    **此前未纳入全量回归**（2026-11-29 发现）——而这是防误伤的最重要一道。
    """
    _run_fixture("test_prose_quality_gate", "文笔质量门禁", "PROSE_QUALITY_FAILED")


def test_signed_corpus_anatomy_core() -> None:
    """签约语料解构工具（见 test_signed_corpus_anatomy.py）。

    **此前未纳入全量回归**（2026-11-29 发现）。
    """
    _run_fixture("test_signed_corpus_anatomy", "签约语料解构", "SIGNED_CORPUS_FAILED")


def test_config_is_live() -> None:
    """配置写了就必须真的生效（见 test_config_is_live.py）。

    2026-11-29：`config.json` 的 `COMMERCIAL_TENSION_PROBE` 指向
    `platforms/_core/tools/commercial_tension_probe.py`，但代码是裸 import
    （靠 sys.path）→ **实际加载 `scripts/` 那份**。实测 `一致 = False`。

    **这正是第 54 节「改错文件」事故的根源**：配置键让人以为「改 tools
    那份就生效」，实际不是。更糟的是改配置指向不存在的文件，工具毫无反应——
    这个键是死的，却看起来像个开关。

    修法：`_load_commercial_probe(cfg)` 优先按配置路径加载，失败才退回 import。

    夹具断言：配置路径=实际路径 / 改配置跟着变（证明不是死键）/
    指向不存在文件优雅退回 / 两份 probe 行为一致。
    """
    script = Path(__file__).resolve().parent / "test_config_is_live.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("配置生效性夹具未通过（CONFIG_LIVE_FAILED）")


def test_relay_takeover() -> None:
    """接力口令必须真的能接管（见 test_relay_takeover.py）。

    `SKILL.md` 承诺：「每封板 3 章，`_pipeline/relay.md` 会写一份接力口令；
    新会话粘贴即可接管。」这是**无人值守的核心承诺**，但从没被机械验证过。

    2026-11-29 实测（《顶职》临时副本）：照抄 relay.md 的命令 → rc=0，
    node=C10.N09，与它声明的 cursor 一致。**能接管。**

    顺带发现死字段：`state.json` 的 `relay_count` 只在 init 写 0、从未被读
    （接力机制实际用 relay.json + relay.md）。同类还有 `uncontrollable`
    与 `created_at`。只记录不删——可能有外部脚本在用。

    夹具断言：relay.json 关键字段齐全 / relay.md 命令可执行 /
    **实际节点 = 声明的 cursor**（核心）/ relay.json 与 state.json 不分叉。
    """
    script = Path(__file__).resolve().parent / "test_relay_takeover.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("接力接管夹具未通过（RELAY_FAILED）")


def test_declaration_form() -> None:
    """开书申报单不得带着占位符交付（见 test_declaration_form.py）。

    2026-11-29 实测：《冷启动验收书》判「可投」，但申报单里：

        - **主角与核心角色名**：（请从 设定/角色.md 填入）
        - **作品简介**：…成组夹具改走专账，。      ← 标点错乱

    **两处投稿即废**——而申报单自己就写着「每部小说仅一次签约评估机会」。

    三个根因：
    ① 角色名正则要求标记后紧跟汉字，实际是 `## 1 陈铁生（主角）`（有数字空格）；
    ② 提取失败静默写占位提示，N21 照样判可投；
    ③ `one_line + mainline` 拼接产生 `，。`。

    修法：支持 5 种真实格式 + 按「纪律/关系/表/图」过滤章节标题；
    拼接先清尾标点再补句号并兜一道正则；简介长度加提示。
    """
    script = Path(__file__).resolve().parent / "test_declaration_form.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("开书申报单夹具未通过（DECLARATION_FAILED）")


def test_docx_titles() -> None:
    """交付的 .docx 里章标题不得是文件名（见 test_docx_titles.py）。

    2026-11-29 实测：docx 是编辑真正打开的文件，而《冷启动验收书》的 docx 里
    九个章标题全是**文件名**：

        第001章_三号床子趴窝第三天.md
        第002章_合同工填不上的申报表.md

    带 `.md` 后缀和下划线。根因：章文件**首行就是正文**，没有 `# 第N章 标题`
    这一行（标题只在文件名里），`parse_chapter` 拿不到 → 回退 `os.path.basename`。

    修法：`_title_from_filename()` 从文件名还原格式（下划线换空格、去 `.md`），
    不编造内容。

    夹具**现场生成 docx 验证**，不用仓库里的旧产物——旧产物是修复前生成的，
    拿它断言会误判成「修复没生效」。
    """
    script = Path(__file__).resolve().parent / "test_docx_titles.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("docx 标题夹具未通过（DOCX_TITLES_FAILED）")


def test_submission_email() -> None:
    """投稿邮件不得有重复题材名或病句（见 test_submission_email.py）。

    2026-11-29 实测，投稿邮件三处问题：

        主题：投稿｜铁饭碗｜题材定位 ·《铁饭碗》｜约 22366 字
        向您投稿一部题材定位 ·《铁饭碗》题材长篇《铁饭碗》…
        一句话主线：…成组夹具改走专账，。

    ① 题材名不是题材名（是文件标题）；② 题材名与书名重复；③ 主线结尾 `，。`。

    第 ③ 条尤其说明问题：**上一轮只修了申报单的简介拼接，而投稿邮件用的是
    同一个数据源**——同一个 bug 的第二个出口。教训：修一处拼接时必须把
    **所有消费同一数据的地方**一起修。

    修法：题材名优先读「2 题材坐标」表的「细分题材」行
    （`八十年代国营机械厂技改实业文`），读不到才退回标题并剥书名/前缀；
    主线清尾标点 + 补句号 + 正则兜底。
    """
    script = Path(__file__).resolve().parent / "test_submission_email.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("投稿邮件夹具未通过（EMAIL_FAILED）")


def test_verdict_consistency() -> None:
    """体检报告的结论不得与它自己的评分卡矛盾（见 test_verdict_consistency.py）。

    2026-11-29 实测：《冷启动验收书》的报告里，同一份文件两处自相矛盾——
    第三节评分卡标着 2 条 fail（含「字数·汉字口径 18911 → 不达标」），
    第六节结论却写「**可投**」。

    根因：`b_fail` 只统计 `level == "B"` 的 fail，而那两条是 A 级
    → `b_fail` 为空 → `can_submit=True`。

    A 级通常「只记录不阻断」，但**涉及硬门槛的不能这么算**：
    字数、内容安全、文件体例是平台明写的门槛，不是风格偏好。

    修法：按 criterion 关键词识别「硬门槛类 A 级 fail」一并阻断，
    并在结论与 N21 消息里**点名是哪几条**——否则人不知道该修哪条。
    """
    script = Path(__file__).resolve().parent / "test_verdict_consistency.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("结论一致性夹具未通过（VERDICT_FAILED）")


def test_no_internal_leak() -> None:
    """内部状态信息不得漏进交付物（见 test_no_internal_leak.py）。

    2026-11-29 实测：《重生七八赶山》判「可投」，但申报单的简介里写着：

        主角重生/觉醒在铁饭碗被抢的关键时刻，…步步登顶成为时代巨擘。
        （卷纲里未找到主线一句）。

    **「（卷纲里未找到主线一句）」是工具内部的诊断话，漏进了交给编辑的材料。**

    根因：`_mainline` 找不到主线时 `return "（卷纲里未找到主线一句）"`，
    调用方把它当 mainline 直接拼进简介。**内部状态和交付内容是两回事。**

    修法：找不到就返回空串，让调用方走 fallback（`_delivered_mainline`
    会从已封板章节合成）。夹具同时断言源码层与两本真书的交付物层。
    """
    script = Path(__file__).resolve().parent / "test_no_internal_leak.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("内部信息泄漏夹具未通过（NO_LEAK_FAILED）")


def test_deliverable_audit() -> None:
    """所有「可投」的书，六件交付物必须全部合格（见 test_deliverable_audit.py）。

    前面几节逐个修了交付物缺陷（角色名占位符、docx 章标题是文件名、
    邮件题材名重复、内部话术漏进简介），但**每次只查一本书**。
    没有一道闸门保证「**所有**判可投的书，交付物都合格」。

    本夹具就是那道闸门：扫所有 `cursor == "__done__"` 的书，
    重跑 N18/N19 后打包，若判可投则逐项验交付物（7 项检查，
    每项都对应一次真实事故）。

    一个刻意的精度：**只看「章标题形态」的节点**判断 docx 是否含 `.md`。
    第一版检查所有文本节点，把「作品大纲」里对设定文件的引用
    （`引自《设定/题材定位.md》`）也算成缺陷——那些是大纲内容，合理。
    检查要精确到「哪个位置」，不能一刀切。
    """
    script = Path(__file__).resolve().parent / "test_deliverable_audit.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("交付物批量审计未通过（DELIVERABLE_FAILED）")


def test_tool_suite() -> None:
    """跑 platforms/_core/tools 下的全部测试（见 test_tool_suite.py）。

    2026-11-29：第 61 节发现 `server/tests` 有 3 个夹具从未被调用。
    这轮查工具目录，发现更严重的——**30 个 `test_*.py` 从来没跑过**。

    跑了一遍，**2 个失败，都是真问题**：

    ① `test_qimao_benchmark.py` 的夹具自己不合格：
       `CLEAN_DIALOG` 因条件写错（`% 3` 为真时取 PARA，为 0 时才比 `== 1`）
       一次都没被选中，于是「干净正文」对话占比 0%，probe 判它
       「对话严重缺失」——而夹具用它断言「干净正文不应有 BLOCK」。

    ② `test_cli_contracts.py` 的 integrity 清单失配：本会话修了投稿包
       生成逻辑，`works/**` 变了。**这不是缺陷，是设计意图**
       （防止意外改 works）。按文档跑 `recalibrate.py --snapshot-integrity` 重建。

    夹具**遍历**而非列举——新增测试自动纳入。
    """
    script = Path(__file__).resolve().parent / "test_tool_suite.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("tools 目录测试未全过（TOOL_SUITE_FAILED）")


def test_tool_integrity_safe() -> None:
    """跑工具不得意外破坏 integrity 自证（见 test_tool_integrity_safe.py）。

    2026-11-29 实测：`recalibrate.py` 把 889 个文件列为受完整性保护，
    而 `submission_ledger.py` 旧实现**无条件写**
    `data/submission-calibration.json`——那正好是受保护文件之一。

    于是「跑一次台账工具」就让 integrity 变红：

        [✗] 8) integrity（与已登记清单比对） — rc=1
            变化 ['platforms/_core/data/submission-calibration.json']

    **两个工具对同一个文件的所有权认知冲突**：一个说要保护，一个说随便写。

    我是抽验孤儿工具时踩到的——跑了一次就弄红了。**这也说明 integrity 检查有效。**

    修法：`submission_ledger` 默认只打印，写盘必须显式
    （`--json <路径>` 或 `--write-default`，后者带警告）。
    """
    script = Path(__file__).resolve().parent / "test_tool_integrity_safe.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("工具 integrity 安全性夹具未通过（TOOL_INTEGRITY_FAILED）")


def test_anti_fabrication() -> None:
    """裁决必须真实引用源文件，占位无法绕过（见 test_anti_fabrication.py）。

    2026-11-29：我尝试「移植真书内容到 init 的新书，走完整链路」来验证
    「从零到可投稿」。走到 N04 被拦下：

        items = [{"reason": "quote 未在 source 中命中"},
                 {"reason": "整份裁决没有任何一条命中原文的 quote"}]

    我写的 quote 是自己造的，不在源文件里。**工具正确拒绝了。**

    这说明了三件事：
    ① 防伪证有效——judge 无法编造引文；
    ② **「移植测试」这条路走不通**——每份裁决都必须真实引用源文件，
       所以「从零到可投稿」的完整闭环不能靠移植+占位自动验证，
       它本质上需要真读真写；
    ③ **这是正确的边界，不是缺陷**——工具拒绝伪造是对的，我的测试方法错了。

    顺带摸清三个协议约束：`stale_evidence`（时间戳早于 token，可刷新绕过）、
    `evidence 过小`（2B < 200B，需真实内容）、`quote 未命中`（**不可绕过**）。

    夹具断言：伪造引文被拒 + 错误信息可执行 + **真实引文被接受**
    （证明检查不是「一律拒绝」）。
    """
    script = Path(__file__).resolve().parent / "test_anti_fabrication.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("防伪证夹具未通过（ANTI_FAB_FAILED）")


def test_prompt_tool_names() -> None:
    """prompt 里的工具名必须与 harness 一致（见 test_prompt_tool_names.py）。

    2026-11-29 实测：编排者把 `next` 返回的 `subagent_prompt` 原样交给 subagent。
    而 N03 的 prompt 写着「用 read_file / write_file」——
    **本 harness 的工具叫 `read` / `write`**。subagent 照着做会找不到工具。

    全仓 4 处（N03 两处 + 章节 writer 两处）。这些是**实际派活的指令**，
    名字错了 subagent 就卡住，而编排者不会知道为什么。

    修法：不硬编码某个 harness 的名字，而是说明当前名字 + 提示可能不同：

        用**读文件工具**（本 harness 里叫 `read`，别的 harness 可能叫 `read_file`）

    这样换 harness 时不用再改一遍。夹具**遍历所有节点**而不只查 N03。
    """
    script = Path(__file__).resolve().parent / "test_prompt_tool_names.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("prompt 工具名夹具未通过（PROMPT_TOOLS_FAILED）")


def test_evidence_covers_outputs() -> None:
    """prompt 要求的产物必须全被 evidence 覆盖（见 test_evidence_covers_outputs.py）。

    2026-11-29 实测：N05 的 prompt 要求产出 **5 个设定文件**：

        设定/题材定位.md  设定/文风.md  设定/角色.md  设定/世界观.md  设定/势力.md

    而 `evidence` 只写了一个 `设定/题材定位.md`。**实测只写 1 个文件 →
    `done rc=0` 放行**，`设定/` 下只有 `题材定位.md`，其余 4 个缺失——
    而下游 N07 卷纲、N09 细纲、N12 正文都要读它们。

    `_evidence_matches_spec()` 本来就支持列表（`if isinstance(patterns, str):
    patterns = [patterns]`，末尾还有「期望证据未提供」检查），只是这里没写。

    修法：N05 的 evidence 改成 5 个文件的列表。

    夹具还**遍历所有 llm 节点**，检查 prompt 里「产出/写入/落盘」的文件
    是否都在 evidence 里——verify 节点排除（它的产物是裁决文件，
    prompt 里出现的卷纲是读取对象）。
    """
    script = Path(__file__).resolve().parent / "test_evidence_covers_outputs.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("evidence 覆盖夹具未通过（EVIDENCE_COVER_FAILED）")


def test_fulltext_rebuild() -> None:
    """全文.md 被破坏时，N21 必须重建而不是放行（见 test_fulltext_rebuild.py）。

    2026-11-29 排查记录：查 `min_size` 时发现一处**看起来矛盾**的地方——

    | 节点 | evidence | min_size |
    |---|---|---|
    | N17（合成） | `投稿包/全文.md` | **2000** |
    | N21（打包） | `投稿包/全文.md` + 4 个 | **80** |

    同一文件两个门槛。而且 N21 的 `words_total` 来自**账本**，不读全文实际内容。

    **实测：不是漏洞。** 把全文从 71053B 改成 258B，N21 仍 `rc=0`——
    因为 `_package` 检测到「交付物与正文不一致」并**自动重建**
    （258B → 69232B，9 章齐全）。这是第 50 节修的机制在起作用。

    **教训：看到「门槛不一致」不要立刻改。** 先问「有没有别的机制在兜」。
    我差点把 N21 的 min_size 提到 2000——那会让 3.9KB 的投稿记录通过不了
    无意义的门槛，而真正该防的（全文被截断）已经有更好的机制。
    """
    script = Path(__file__).resolve().parent / "test_fulltext_rebuild.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("全文重建夹具未通过（FULLTEXT_REBUILD_FAILED）")


def test_length_under_gate() -> None:
    """正文写短了必须在 N12 就拦下（见 test_length_under_gate.py）。

    2026-11-29 实测：写 **603 可见字**（要求 2000–2600），`C1.N12` 的 done
    返回 **rc=0 放行**。三重漏洞叠加：

    | 层 | 情况 |
    |---|---|
    | `min_size=1800` | 是**字节**门槛，603 汉字 ≈ 1877 字节 → 过了 |
    | `_text_preflight` | 只处理超长裁剪，**没有下限检查** |
    | `_chapter_check` rc≠0 时 | 旧代码 `return None` **直接放行** |

    于是「写 600 字就交」能一路走到 N16 才被打回，白烧 3 轮。

    修法三处：① `_text_preflight` 加下限检查；② `trim_notes` 里的
    「字数不足」提升为 blocking（此前只进 `auto_trim` 信息字段）；
    ③ `_chapter_check` rc≠0 时也带出字数不足。

    夹具断言：短稿被拦 + 说明差多少字 + done 报 `text_preflight_failed`
    + **正常长度不误伤**（第 4 条最要紧，只测「拦住了」不够）。
    """
    script = Path(__file__).resolve().parent / "test_length_under_gate.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("字数下限闸门夹具未通过（LENGTH_UNDER_FAILED）")


def test_validation_messages() -> None:
    """校验失败必须说清「哪个值错了、该改成什么」（见 test_validation_messages.py）。

    2026-11-29 实测：`storyctl` 报

        context.recent_chapters cannot include future chapters

    **不说哪个章号越界、当前 last_chapter 是多少、该删到几。**
    同类还有 `must be ordered` / `contains duplicates`——都只报症状不给值。

    修法：`tracking_commit.py` 三条 `require` 全部带实际值与修法：

        含越界章号 [7, 8, 9]，但当前 last_committed_chapter=0。
        修法：把 recent_chapters 里 chapter > 0 的条目删掉。

    这是「报错可诊断性」的第四次（第 52/52/58 节之后）。
    夹具还断言 `recent_numbers` 在 `_bad_future` 之前定义——
    我改的时候删掉了它的定义行，引入了 NameError，被这条断言抓住。
    """
    script = Path(__file__).resolve().parent / "test_validation_messages.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("校验信息夹具未通过（VALIDATION_MSG_FAILED）")


def test_template_genre() -> None:
    """模板题材必须与 state.genre 一致且落在白名单内（见 test_template_genre.py）。

    2026-11-29 实测：`init --genre niandai --template xuanhuan_supreme_invincible`
    得到——策划方案写 `题材：xuanhuan`（模板的），`state.json` 写
    `genre: niandai`（命令行的）。**两处各用各的**。而 N03 的 prompt 读
    `state.genre`，于是整条链按「与**年代**题材基准兼容性」去评一本**玄幻**书。

    ### 修的时候又踩了一个坑

    第一版让 `state.genre` 直接跟随模板（`xuanhuan`），但**七猫白名单只有
    `shuangwen` / `niandai`**——init 立刻报 `unknown_genre` 失败。

    第二版加映射：模板题材不在白名单时映射到最接近项
    （`dushi`/`xuanhuan` → `shuangwen`），模板自带的节拍与书名候选仍全部生效。

    夹具断言 7 个模板各自：init 成功 / genre 在白名单 / next 能到 N03 /
    冲突时有 warning。**遍历所有模板**而不是挑一个测。
    """
    script = Path(__file__).resolve().parent / "test_template_genre.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("模板题材夹具未通过（TEMPLATE_GENRE_FAILED）")


def test_genre_bounds_injected() -> None:
    """题材基准必须注入 prompt（见 test_genre_bounds_injected.py）。

    2026-11-29 实测：N05 的 prompt 说「必须引用 genre-baselines.json 中
    **本书 genre 对应组**的实测区间」——但**从来没告诉 subagent 本书 genre 是什么**。
    `genre=shuangwen` 与 `genre=niandai` 的 N05 prompt **完全相同**
    （都 423 字，都不含任何题材词）。

    ### 一个讽刺

    `_genre_bounds_text()` + `{GENRE_BOUNDS}` 机制**早就存在且工作正常**，
    但它**只有 1 处使用**（N12 正文），N05 明明也需要却没接。

    **能力有、位置对，只是没接线**——与第 76 节（evidence 支持列表但配置没写）同型。

    修法：N05 改用 `{GENRE_BOUNDS}` 直接注入，并说明「已按本书 genre 选好组」。

    夹具最直接的判据：**两种 genre 的 prompt 必须不同**。
    再验本组数值（shuangwen 11–19 / niandai 15–27）不串组。
    """
    script = Path(__file__).resolve().parent / "test_genre_bounds_injected.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("题材基准注入夹具未通过（GENRE_BOUNDS_FAILED）")


def test_outline_chapters() -> None:
    """目录文件的章数必须跟随 max_chapters（见 test_outline_chapters.py）。

    2026-11-29 实测：`--max-chapters 20` 时

        C13.N09 的 prompt：读 目录_前12章.md 第 13 行
        而该文件只有 12 行

    **指令指向不存在的内容。** writer 要么卡住，要么自己编第 13 章。

    根因：`_outline_ref()` 无卷计划时硬编码 `目录_前12章.md`，注释写
    「老书本来就只能写 12 章」——但 `init` 默认 **`plan = None`**，
    所以**所有新书都走这条路**。而 `chapter_nodes()` 却按 `max_chapters`
    生成节点（C13…C20 都存在）。**两处各按各的算**。

    修法：抽出 `_outline_file_name(st)`，N09d 的产出与 `_outline_ref` 的读取
    **共用同一规则**；evidence 改通配 `大纲/目录_前*章.md`。

    夹具断言 12/20/24 三档：章数跟随、**产出与读取同一文件**、C13 不指向
    前12章、evidence 通配能匹配。
    """
    script = Path(__file__).resolve().parent / "test_outline_chapters.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("目录章数夹具未通过（OUTLINE_CHAPTERS_FAILED）")


def test_infeasible_plan() -> None:
    """字数与章数配比必须能完成（见 test_infeasible_plan.py）。

    2026-11-29 实测：`init` 旧实现完全不管 `target_words` 与 `max_chapters`
    的关系。6 种配比**全部 OK 且无警告**，其中三种根本无法完成：

    | target/max | 每章需 | 问题 |
    |---|---|---|
    | 20000/12 | 1667 | 低于单章下限 2000 → 12 章必然不足 2 万 |
    | 40000/12 | 3333 | 超单章上限 2600 → 12 章最多 31200 |
    | 20000/24 | 833 | 严重不足 |

    后果链：`next_cursor` 里 `n >= max_chapters` 就跳 `N17`（章数上限是硬约束），
    字数不足只能等 N21 体检报「不可投」——**那时 12 章 × 多轮 LLM 已经烧完**。

    修法：只拦「数学上不可能」——`max_chapters × 单章下限 < target_words`。

    **我最初还写了上限那道**（`mc × 单章上限 < target × 0.9` 就拒），想清楚后删了
    ——它误伤 `40000/18`（18×2600=46800 够）和 `22878/10`（10×2600=26000 够）。
    「章数偏少」不导致不可完成；真写不到时体检报「不可投」是**正确结果**。

    只拦不可能，不拦偏紧。
    """
    script = Path(__file__).resolve().parent / "test_infeasible_plan.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("配比可行性夹具未通过（INFEASIBLE_PLAN_FAILED）")


def test_vol_size_guard() -> None:
    """vol_size 不能为负；卷数过多要警告（见 test_vol_size_guard.py）。

    2026-11-29 实测：`init` 把 `--vol-size` 原样存进 plan。`--vol-size -1`：

        vol_size(st) = -1
        vol_of(st, 5) = -3          ← 负卷号
        span(st, 1) = (1, -1)       ← 结束章 < 起始章

    `next` 在 N03 时还看不出问题（还没进卷级节点），但一到 `V{v}.N07`
    就会用负卷号拼路径。**越晚发现越贵。**

    另一个极端：`vol_size=1` 让 24 章的书产生 **24 个卷**，
    每卷都要走 `V{v}.N07/N08/N09d/N17/N18/N19/N20` 一整套——
    不是错误，但 LLM 轮次约为单卷的 24 倍。

    阈值：`卷数 >= max(8, max_chapters // 2)` 才警告。
    **没有定得太低**——第 84 节的教训：过严的校验会误伤正常配比
    （`12章/每卷2 = 6 卷` 在常见范围内，不警告）。
    """
    script = Path(__file__).resolve().parent / "test_vol_size_guard.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("vol_size 夹具未通过（VOL_SIZE_FAILED）")


def test_init_arg_guards() -> None:
    """init 的三个参数必须有校验（见 test_init_arg_guards.py）。

    2026-11-29 实测三个真问题：

    ### ① `--target-words 0` 或负数

    终止条件是 `words_total >= target_words`。取 0 让它**恒真**——
    第 1 章写完就判定「已达字数」跳 N17 去打包。

    ### ② `--vol-llm-cap -1`

    实测 `next` 返回 **node=None**（预算为负被当成"已耗尽"，静默不推进）。
    编排者看到 `node=None` 完全不知道发生了什么。

    ### ③ `--platform nonexistent`

    `init` rc=0 存进 state，然后 `next` **rc=1 且不输出错误信息**。

    修法：三个参数在 init 就校验，错误带 `message`（为什么）+ `hint`（改成什么），
    且**不留下 state.json**（避免半成品书）。

    这是第 84/85 节的延续：`init` 是唯一适合做参数校验的地方——
    它是入口，此刻还没烧任何 LLM。
    """
    script = Path(__file__).resolve().parent / "test_init_arg_guards.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("init 参数校验夹具未通过（INIT_ARG_FAILED）")


def test_subcmd_arg_guards() -> None:
    """reopen 卷号与 block 理由必须有校验（见 test_subcmd_arg_guards.py）。

    2026-11-29 实测两个问题：

    ### ① `reopen --node V0.N17` / `V99.N17` 被接受

    旧实现只判 `startswith("V") and endswith(".N17")`，于是第 0 卷、
    第 99 卷都 rc=0——而 12 章 / 每卷 6 章的书只有 2 卷。游标被拨到
    不存在的卷级节点，`next` 之后走进空区间。

    ### ② `block --reason ""` 被接受

    `--reason` 是 `required=True` 但**空字符串能通过**。写入
    `blocked_reason=""` 后，`resume` 用 `bool(blocked_reason)` 判断——
    **空字符串是 falsy**，于是书被"阻断"了但 resume 认为没阻断。

    而阻断理由是人回来看的唯一线索。

    ### 一个不是缺陷的观察

    `block` 成功时返回 **rc=1** 且输出 `{"ok": true, "blocked": true}`。
    看起来矛盾，但 `rc=1` 在这里是「已阻断」的信号，不是失败。保留原样。
    """
    script = Path(__file__).resolve().parent / "test_subcmd_arg_guards.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("子命令参数夹具未通过（SUBCMD_ARG_FAILED）")


def test_n20f_loop() -> None:
    """N20 block 必须路由到 N20f，且 2 轮后终停（见 test_n20f_loop.py）。

    2026-11-29：穷举状态机可达性时发现 `N20f` **两种模式都到不了**——
    因为它不在线性序列里。查代码确认入口是 `commands.cmd_done`：

    ```python
    if node == "N20":
        rounds = int(st.get("n20_rounds", 0))
        if rounds >= 2 or total_rounds >= 4:
            → _terminal_block(...)          # 终停
        st["n20_rounds"] = rounds + 1
        st["cursor"] = "N20f"               # 路由到定点修复
    ```

    **设计正确**，但「BFS 走不到」意味着这条路**从未被自动验证过**。

    实测回路：N20 block → N20f(round=1) → N17 → N20 block →
    N20f(round=2) → N17 → **N20 终停 verify_blocked**。

    ### 一个易错点

    `n20_rounds` 在 done **之后**才自增，所以第 2 次 block 后读到的是 2，
    而那时**已经**路由过 N20f 了。终停发生在「第 3 次进入 N20 且 rounds>=2」。
    我第一版判定写错，被自己的夹具抓住。

    另外 N20 的 `allowed_sources` 是**章节文件**，不是 `投稿包/全文.md`。
    """
    script = Path(__file__).resolve().parent / "test_n20f_loop.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("N20f 回路夹具未通过（N20F_LOOP_FAILED）")


def test_volume_n20_advisory() -> None:
    """卷末 N20 判 block 必须降级为 advisory（见 test_volume_n20_advisory.py）。

    2026-11-29：上轮用 BFS 找到 `N20f` 是唯一走不到的节点。这轮把方法扩展——
    **找出其余「只在异常时走」的路径**。`commands.py` 里有 7 个 block 路由分支，
    这轮验证 `V{v}.N20`（L233），它的行为与 `N20` 完全不同：

    ```python
    if node.startswith("V") and node.endswith(".N20"):
        # 卷内章节已封板，不能用全书 N20f 去改写；记录为 advisory 并继续。
        st.setdefault("volume_advisories", {})[node] = {...}
        st["cursor"] = next_cursor(st)
        → rc=0（**不阻断**）
    ```

    **设计意图**：卷内章节都已封板，用全书级的 N20f 改写会破坏已定稿内容。

    实测：`done rc=0 routed_to=N17g advisory=True volume_advisories=['V1.N20']`。

    ### 一个易错点（连续两次踩）

    三个节点的 `allowed_sources` 各不同：

    | 节点 | allowed_sources |
    |---|---|
    | `C{n}.N15` | `正文/第NNN章_*.md` |
    | `N20` | `正文/第NNN章_*.md` |
    | `V{v}.N20` | `投稿包/卷{v}_全文.md` |

    用错立刻 `quote_check_failed`。
    """
    script = Path(__file__).resolve().parent / "test_volume_n20_advisory.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("卷末 N20 advisory 夹具未通过（VOL_N20_ADVISORY_FAILED）")


def test_n20g_loop() -> None:
    """N20g block 必须回 N17g 重合成，1 轮后终停（见 test_n20g_loop.py）。

    2026-11-29：上两轮已验 `N20`→`N20f`（八十八）与 `V{v}.N20`→advisory（八十九）。
    这轮补最后一条：`N20g` block → `N17g`（`commands.py` L266）。

    ```python
    if node == "N20g":
        rounds = int(st.get("global_fix_rounds", {}).get(node, 0))
        if rounds >= 1 or total_rounds >= 3:
            → _terminal_block(...)          # 终停
        st["cursor"] = "N17g"               # 回全书合成
    ```

    **与 N20 的差别**：N20 允许 2 轮定点修复，N20g 只允许 **1 轮**
    （`rounds >= 1` 而非 `>= 2`）——全书概要的修订代价高，再改不动就该人工判断。

    实测：round=1 路由 N17g；第 2 轮 block → `verify_blocked` 终停，
    且 **cursor 仍留在 N20g**（`_terminal_block` 只设 blocked_reason，
    不改 cursor —— 终停意味着需要人工介入，不该自动路由）。

    ### 测试方法上的一个坑

    `next` 是「推进到下一节点」，不是「执行当前节点」。所以
    「把 cursor 设成 N17g 然后 next」会**直接跳到 N20g，跳过 N17g 的执行**
    ——`全书概要.md` 根本没生成。

    正确做法：直接调 `run_node_script(book, st, GLOBAL_NODES["N17g"])`。
    注意签名是 `(book, st, spec)`，不是 `(node_id, book, st)`。
    """
    script = Path(__file__).resolve().parent / "test_n20g_loop.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("N20g 回路夹具未通过（N20G_LOOP_FAILED）")


def test_block_budget() -> None:
    """失败预算：指纹计数 + 总次数兜底（见 test_block_budget.py）。

    2026-11-29：`_record_block_budget` 是**防止无限循环的最后一道防线**。
    它的设计是「双计数」：

    ```python
    fp = sha1("\\n".join(sorted(ids)))[:12]
    rounds = old["rounds"] + 1 if old["fp"] == fp else 1   # 同一问题才算一轮
    total = old["total"] + 1                               # 总次数
    ```

    - **指纹计数**：同一组问题重复出现才递增——防止「改不动同一个问题」
    - **总次数**：每次 block 都递增——防止「问题总在变，永远改不完」

    ### 一个容易误判的地方

    `N20` 的终停条件有两套**独立**计数：

    ```python
    rounds = int(st.get("n20_rounds", 0))       # ← 独立计数
    if rounds >= 2 or total_rounds >= 4:        # ← 两条判据 or
    ```

    我第一版只盯 `budget` 里的 `total`，看到「`total=3` 就终停」以为是 bug。
    实际上第 5 轮时 `n20_rounds` 已经是 2，`rounds >= 2` 先成立。

    **同一个节点有两套独立的轮次计数，读代码时容易只看一套。**
    """
    script = Path(__file__).resolve().parent / "test_block_budget.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("失败预算夹具未通过（BLOCK_BUDGET_FAILED）")


def test_resume_reset_budget() -> None:
    """resume --reset-budget 的 scope 必须真的生效（见 test_resume_reset_budget.py）。

    2026-11-29 实测：`resume` 是解除阻断的**唯一出口**，`--reset-budget`
    是它的配套动作。节点级 scope **完全失效**：

    ```
    resume --force --reset-budget --scope C3.N09
    → budget / fix_rounds / n20_rounds 全都没变
    ```

    根因：

    ```python
    chapter = scope[1:]                    # "C3.N09" → "3.N09"  ← 错！
    st.get("fix_rounds", {}).pop(chapter, None)   # pop("3.N09") → 无效果
    ```

    `fix_rounds` 的键是 `"3"`。而代码注释明确写着「现在 `C{n}.Nxx` 合法，
    且额外清掉该节点的 attempts」——**承诺了却没实现**。僵死节点无法恢复，
    而这正是 `resume` 存在的理由。

    ### 修的时候我又过度清理了一次

    加「章级 scope 清该章所有节点」时没加 `"." not in scope` 判断，
    结果 `--scope C3.N09` 把 `C3.N13` 也清了——被自己的夹具抓住。

    **「修一个 bug」时最容易引入另一个**，尤其当新逻辑与旧逻辑共用分支。
    """
    script = Path(__file__).resolve().parent / "test_resume_reset_budget.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("resume 预算重置夹具未通过（RESUME_RESET_FAILED）")


def test_budget_scope_coverage() -> None:
    """scope 白名单必须覆盖所有会写预算的节点（见 test_budget_scope_coverage.py）。

    2026-11-29：`_budget_scope(node)` 对**任何**节点都返回自己
    （除 `C{n}.N15` → `C{n}`），而 `_handle_verify_block` 入口**无条件**调
    `_record_block_budget`，所以 `rejudge` 任何 verify 节点都会写
    `budget[该节点]`。

    但 `resume` 的 scope 白名单旧正则只认 `V{v}.N08` 一个卷级节点、
    全局节点只列了 5 个。**实测漏掉 10 个**：

    | 漏掉的 scope | 原因 |
    |---|---|
    | `V{v}.N07/N09d/N17/N18/N19/N20` | 旧正则只认 `V\\d+\\.N08` |
    | `N17` / `N17g` / `N20f` / `N09d` | 旧正则没列 |

    **后果**：这些节点的预算无法通过 `resume --reset-budget` 重置——
    一旦被 `rejudge` 记过 block，`total` 会一直累加，最后撞终停而人无法恢复。

    ### 修的时候第一版又写宽了

    改成 `N\\d+[a-z]?` 后，`N20x` 这类不存在的名字也被接受，
    被自己的探针发现，改成显式白名单 `_GLOBAL_SCOPES`。

    **「放宽以覆盖」与「收紧以防错」之间的度**——第 84 节的同一个教训。
    这次两边都要测：26 个真实节点全接受 + 10 个非法输入全拒绝。
    """
    script = Path(__file__).resolve().parent / "test_budget_scope_coverage.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("scope 覆盖夹具未通过（SCOPE_COVERAGE_FAILED）")


def test_set_genre_propagation() -> None:
    """set-genre 改题材后，下游 prompt 必须跟着变（见 test_set_genre_propagation.py）。

    2026-11-29：`set-genre` 是「已开书后修正题材」的入口（白名单报错时的
    提示就用它）。它的价值完全取决于**下游是否跟着变**。

    两个 `{GENRE_BOUNDS}` 消费者：

    | 节点 | 位置 | 用途 |
    |---|---|---|
    | `N05` | 全局（`GLOBAL_NODES`） | 写 `设定/文风.md` 要抄的实测区间 |
    | **`C{n}.N12`** | **章节节点（`chapter_nodes`）** | **每章正文的「生死线」** |

    **`C{n}.N12` 不在 `GLOBAL_NODES` 里**——第一版探针只扫了全局节点，
    于是只看到 N05 变了，误以为 N12 没跟上。实际上它也在用 `{GENRE_BOUNDS}`。

    实测：`niandai`（句长 15–27）→ `shuangwen`（11–19），两个节点都跟着变。

    这是第 82 节「能力有但没接线」的**反向验证**：接线之后要确认它真的通电。
    """
    script = Path(__file__).resolve().parent / "test_set_genre_propagation.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("set-genre 传播夹具未通过（SET_GENRE_FAILED）")


def test_genre_bounds_completeness() -> None:
    """题材基准必须包含契约要求的全部指标（见 test_genre_bounds_completeness.py）。

    2026-11-29 实测：`{GENRE_BOUNDS}` 渲染出来只有 **3 项**（段/千字、句长、对话占比），
    而 `references/writing-contract.md` 的「零、目标值」表要求 **5 项**
    （另有因果 1.0–6.0、动作 ≤41/54、问句 2.0–11.7）。

    **契约要求的三个指标没进 prompt**——writer 看不到，自然不会遵守。

    ### 根因：数据在两个不同的键下

    `baselines.<genre>` 只有 3 项；另 3 项在 `organization_metrics.<genre>`，
    而且键名也不同（`action_density` vs `narration_action_density`）。
    `_genre_bounds_text()` 只读 `baselines`，取不到就跳过。

    修法：从 `organization_metrics` 回退补齐 + 键名映射。修后 3 项 → **6 项**。

    ### 契约文档自己写过这句话

    > **契约里没写的约束，AI 一定不会遵守——这条已经实测过两次了。**

    这次是它的变体：**写了但没传到 prompt**，效果一样。
    """
    script = Path(__file__).resolve().parent / "test_genre_bounds_completeness.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("题材基准完整性夹具未通过（GENRE_BOUNDS_FULL_FAILED）")


def test_contract_coverage() -> None:
    """契约文档的要求必须落到某个节点的 prompt 里（见 test_contract_coverage.py）。

    2026-11-29：第 96 节发现「契约要求 5 项指标，prompt 只有 3 项」。这轮系统核查
    `references/writing-contract.md` 的每一块要求是否有**承接节点**。

    | 契约内容 | 承接节点 | 状态 |
    |---|---|---|
    | 5 项目标值 | `N05` + `C{n}.N12` 的 `{GENRE_BOUNDS}` | ✅（第 96 节修） |
    | 4 类禁用句式 | `C{n}.N12` | ✅ |
    | 手法 1–6 | `C{n}.N12` | ✅ |
    | **手法 7：删除测试** | **`C{n}.N15`（judge）** | ✅ **分工合理** |

    **删除测试不在 writer 的 prompt 里，是刻意的**：它是写后检查，
    而 `C{n}.N15` 用 `_action_chain_block()` 拿**探针实测数据**
    （`action_chain_max` + 真实链摘录），judge 逐句判 removable 比例。

    让 writer 自己判「我写的是白描还是流水账」不可靠——
    **同一段文字，作者和读者的判断经常相反**。

    ### 一个易错点

    我一开始把「N12 prompt 里没有『删除测试』」当成缺陷，准备补进去。
    查了 N15 才发现它在那里，而且实现得比我想的更严谨。

    **「某处没有」不等于「系统没有」**——第 96 节的教训在这里反向应验。
    """
    script = Path(__file__).resolve().parent / "test_contract_coverage.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("契约覆盖夹具未通过（CONTRACT_COVERAGE_FAILED）")


def test_probe_cli() -> None:
    """探针脚本的 CLI 必须可诊断（见 test_probe_cli.py）。

    2026-11-29 实测：`clarity_org_probe.py --help` 与 `style_probe.py --help`
    都抛原始 traceback：

    ```
    FileNotFoundError: [Errno 2] No such file or directory: '--help'
    ```

    它们把 `sys.argv[1:]` 直接当文件列表；`clarity_org_probe` 连**空参数**都不检查。

    探针是给 judge / 编排者调的——**报错必须是「怎么用」，不是 traceback**。

    ### 修的时候踩了两个坑

    **① 两个文件都没 import `Path`**：旧代码只用 `open(path, 'rb')`，
    加 `Path(f).is_file()` 时才需要。**加新逻辑要检查它依赖的 import。**

    **② `main()` 的返回值没被传递**：`if __name__ == '__main__': main()`
    丢弃返回值，于是「文件不存在 → return 2」在 shell 里仍是 exit 0。
    必须 `sys.exit(main())`。

    第 2 个坑是夹具抓的——我第一版只测「输出里有『不存在』」，
    没测「退出码非 0」，差点漏过去。
    """
    script = Path(__file__).resolve().parent / "test_probe_cli.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("探针 CLI 夹具未通过（PROBE_CLI_FAILED）")


def test_selftest_discovery() -> None:
    """recalibrate 必须跑到所有带 --selftest 的工具（见 test_selftest_discovery.py）。

    2026-11-29 实测：`recalibrate.py` 的第 7b 步**硬编码了 13 个**工具，
    而实际有 **37 个**带 `--selftest`。

    **28 个 selftest 从来没被 recalibrate 跑到**，包括：

    | 漏掉的工具 | 为什么重要 |
    |---|---|
    | `commercial_tension_probe` | N19 的核心探针 |
    | `qimao_check` | 投稿体检 |
    | `build_submission_docx` | 交付物生成 |
    | `style_drift` | N19 漂移检测 |

    修法：改成 `glob('*.py')` 遍历发现。

    ### 这是「列举 vs 遍历」的第三次

    | 节 | 列举 | 遍历后发现 |
    |---|---|---|
    | 六十一 | 3 个夹具没被调用 | 需要遍历 `test_*.py` |
    | 七十一 | 30 个工具测试从没跑过 | 需要遍历 tools 下测试 |
    | **一百** | **13 个 selftest 硬编码** | **实际 37 个** |

    **「列举」的清单会过时，「遍历」不会。**
    """
    script = Path(__file__).resolve().parent / "test_selftest_discovery.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("selftest 发现夹具未通过（SELFTEST_DISCOVERY_FAILED）")


def test_mechanical_ids() -> None:
    """机械判据 id 必须与真实产出对得上（见 test_mechanical_ids.py）。

    2026-11-29 实测：`MECHANICAL_N20_IDS` 决定「哪些判据可以只给 metric、
    不给 quote」，判据是 `item_id in policy["mechanical_ids"]`。

    旧值是一组**纯数字**：

    ```python
    MECHANICAL_N20_IDS = {"5", "6", "7", "12", "13", "17", "18", "19"}
    ```

    而实测 N18/N19 产出的 id **全是字符串名**：
    `outline.wordcount-contract` / `LENGTH_OVER` / `QUALITY` / `STORY_*` /
    `COMMERCIAL_TENSION` / `PROSE_QUALITY` / `ARC_DRIFT` / `SCENE_*` /
    `garbled-fffd` / `orphan-close-quote` / `PERSONA_*`。

    而 `endgame_findings.json` 里的条目**根本没有 id 字段**。

    **旧值一个都匹配不上**——「机械项可以只给 metric」这条路从来没生效过。

    ### 为什么这是个实质问题

    N20 的 prompt 明确写着「纯机械项可 quote 留空，但必须写 metric」。
    **它承诺了一条路，而这条路被一个错误的白名单堵死了。**

    judge 写机械项（段/千字、动作密度）会被要求提供 quote 与 source，
    而机械指标本来就没有可引用的原文——于是它只能编一段，或者放弃这项检查。

    ### 夹具的一个精度

    `f"LENGTH_{status.upper()}"` 与 `f"STORY_{status.upper()}"` 的后缀集合
    取决于 status 的取值。我第一版把所有后缀组合都当成「真实产出」，
    误报了 6 个不存在的 id（`LENGTH_BLOCK` 等）。
    """
    script = Path(__file__).resolve().parent / "test_mechanical_ids.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("机械判据 id 夹具未通过（MECHANICAL_IDS_FAILED）")


def test_judgment_aliases() -> None:
    """裁决别名字典必须真的能归一（见 test_judgment_aliases.py）。

    2026-11-29：第 136 轮扫「字符串常量里有没有凭空写的元素」，
    `judgment_norm.py` 报了 7 处未命中（`aspect` / `citation` / `check_id` /
    `risk_level` / `fix_instruction` / `remark` 等）。

    **但这不一定是缺陷。** 别名表的用途正是「收录 judge 可能写出的各种键名」，
    包括**目前还没出现过的**——它防的是未来。

    ### 这修正了上一轮的判据

    上一轮我用「字符串是否在语料里出现」当判据，对**别名表**这类
    「面向未来」的常量会误报。

    **判据要匹配常量的语义**：

    | 常量类型 | 例子 | 判据 |
    |---|---|---|
    | 枚举型 | `MECHANICAL_N20_IDS`、`GLOBAL_SEQ` | 元素必须**真实存在** |
    | 别名型 | `*_KEYS` | 别名必须**能生效**，不必已出现 |

    实测 13 种别名全部生效（容器 → items、aspect → criterion、
    citation → quote、check_id → id、risk_level → level、
    fix_instruction → fix），且标准形状 `repairs` 为空（不 gratuitously 改写）。
    """
    script = Path(__file__).resolve().parent / "test_judgment_aliases.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("裁决别名夹具未通过（JUDGMENT_ALIAS_FAILED）")


def test_genre_label_deliverable() -> None:
    """交付物里的题材名必须是真实题材词（见 test_genre_label_deliverable.py）。

    2026-11-29 实测：磁盘上《重生七八赶山》的 `投稿包/体检报告.md`（11-27 生成）写着：

    ```
    - 题材：题材定位
    ```

    **「题材定位」不是题材词**——它是文件名 `设定/题材定位.md` 的残留。

    而 `设定/题材定位.md` 里明明有 `- **一级/二级分类**：都市现实 / 年代重生（…）`。

    根因：`genre_label` 的第 3 路解析（「一级/二级分类」列表行）是 **11-29 才加的**，
    所以 11-27 生成的报告里题材名是坏的。**重新生成就正确**（实测 `都市现实`）。

    ### 本夹具不重写磁盘上的投稿包

    `works/**` 在 integrity 清单里，且用户明确要求不动现有内容。
    所以在**临时副本**上重新生成，验证生成逻辑——
    **验证的是「现在生成会得到什么」，不是「磁盘上那份对不对」**。

    这两件事要分开：旧产物坏了不等于代码坏了，但也不能因此认为旧产物能用。
    """
    script = Path(__file__).resolve().parent / "test_genre_label_deliverable.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("题材名交付物夹具未通过（GENRE_LABEL_FAILED）")


def test_detector_stale_refresh() -> None:
    """检测器改过后，reopen N18 必须能刷新交付物（见 test_detector_stale_refresh.py）。

    2026-11-29：我这些轮修改了 `commercial_tension_probe.py` 与 `qimao_check.py`，
    于是所有已完稿的书在打包时报：

    ```
    "error_code": "NOT_SUBMITTABLE",
    "message": "… **结论已过期**（2 个检测器改过、0 章正文改过）",
    "stale_detectors": ["commercial_tension_probe.py", "qimao_check.py"]
    ```

    **这是正确的保护**——检测器变了，存档结论不代表当前规则。

    但缺一条明确的「一键刷新」路径。实测：

    | 路径 | 结果 |
    |---|---|
    | `reopen --node N21` → `next` | **rc=1**（只重跑打包，不重跑检测器，指纹仍旧） |
    | `reopen --node N18` → `next` | **rc=0，自动重跑 N18→N19→N20→N21，最终 `__done__`** |

    ### 一个输出结构的坑

    `next` 的错误载荷是**嵌套的**：

    ```json
    {"error": "script_failed", "node": "N21", "output": "<内层 json 字符串>"}
    ```

    `stale_detectors` 在内层，要 `json.loads(outer["output"])` 才拿得到。
    我第一版直接在外层字符串里找，误判了状态。
    """
    script = Path(__file__).resolve().parent / "test_detector_stale_refresh.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("检测器刷新夹具未通过（STALE_REFRESH_FAILED）")


def test_stale_hint_accuracy() -> None:
    """「结论已过期」的报错指引必须准确（见 test_stale_hint_accuracy.py）。

    2026-11-29：第 105 轮发现「改检测器锁死所有书」，解药是 `reopen --node N18`。
    这轮验**报错里的指引是否准确**。

    报错说「请重跑 N18/N19（`autopilot.py reopen --book <书> --node N18`）」——
    但只让 reopen N18。**如果 N18 之后不经过 N19，这句指引就是错的。**

    实测路径：`N18 → N19 → N20 → N21` ✅

    ### 另外验的三件事

    | 检查 | 结果 |
    |---|---|
    | 指纹覆盖 | 6 个检测器 |
    | 时间戳兜底 | 只报 mtime 晚于 `generated_at` 的（实测 2/6） |
    | 报告含命令 | ✅（还说明「reopen 只拨游标，不动账本与正文」） |

    最后一条值得记：它把「这个命令会不会动我的稿子」这个疑虑直接回答了。
    **可执行的指引 = 命令 + 副作用说明。**
    """
    script = Path(__file__).resolve().parent / "test_stale_hint_accuracy.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("过期指引准确性夹具未通过（STALE_HINT_FAILED）")


def test_crash_recovery() -> None:
    """崩溃窗口必须按账本自愈，且章号正确（见 test_crash_recovery.py）。

    2026-11-29 实测：模拟崩溃（账本已封 9 章，但 `state.json` 落后：
    `chapters_committed=7`、`current_chapter=7`、`words_total=0`，cursor 在 `C9.N16`）。

    ### 修复前的两个问题

    **① 章号算错**

    `run_node_script` 里 `ch = st["current_chapter"] + 1`——**只信 state**。
    state 说 7，于是对 `C9.N16` 算出 `ch=8`，报「第8章已封板」。
    **说 8，实际操作 9。** 节点 id 本身就带章号，从 id 取才可靠。

    **② 幂等分支没修派生状态**

    ```python
    if last_committed >= chapter:
        st["words_total"] = ...      # 修了
        # ← chapters_committed / current_chapter 没修
        return 0, "已封板，跳过重复提交"
    ```

    返回成功但 `state.chapters_committed` 仍是 7——后续所有依赖它的判断全错。

    **账本是唯一事实源**（第 41 节结论）：state 落后了就按账本往前推。

    ### 修复后

    ```
    chapters_committed: 7 → 9    words_total: 0 → 22366
    cursor: C9.N16 → C10.N09
    ```

    ### 一个测试方法的坑

    第一版探针**直接调 `run_node_script`**，看到 state 没更新，误判成缺陷。
    实际上 `save_state` 在 `cmd_next` 里，**不在 `run_node_script` 里**。

    **测状态机要测入口，不要测内部函数。**
    """
    script = Path(__file__).resolve().parent / "test_crash_recovery.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("崩溃恢复夹具未通过（CRASH_RECOVERY_FAILED）")


def test_heal_from_tracking() -> None:
    """state 自愈必须双向对齐，且能推进到终审（见 test_heal_from_tracking.py）。

    2026-11-30 实测：穷举 9 种漂移组合，发现两个缺陷。

    ### ① 只处理「落后」，不处理「超前」

    ```python
    if last > int(st.get("chapters_committed") or 0):    # ← 只有账本领先才修
    ```

    把 `chapters_committed` 设成 11（账本 9）→ 自愈返回**空 notes**，state 仍是 11。
    而它参与 `n >= max_chapters` 的终止判定（会提前跳 N17）、卷内进度、章号推进。

    ### ② 最后一章封板后游标永远不前进

    ```python
    if n <= last:                    # n = 游标里的章号
    ```

    最后一章封板后 `current_chapter == last`，游标停在 `C{last+1}.N09`。
    此时 `n = last+1 > last`，**条件不成立**。

    实测 `max_chapters=9`、账本 9 章、游标 `C10.N09` → 自愈空转，
    而 C10 不存在，`cursor_spec` 返回 None，`next` 直接报 done——
    **全书终审（N17→N21）被整段跳过**。

    ### 两个缺陷的共同形状

    都是「**只考虑了正常方向**」：
    - 字段只会落后，不会超前
    - 游标只会停在已写章，不会停在「下一章」

    而崩溃恢复恰恰会产生这两种「反向」状态。

    第 107 轮的两个缺陷也是这个形状（章号从派生状态取、幂等只修一半）。

    **异常路径的价值：它产生正常流程里不可能出现的状态组合。**
    """
    script = Path(__file__).resolve().parent / "test_heal_from_tracking.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("state 自愈夹具未通过（HEAL_TRACKING_FAILED）")


def test_evidence_path_format() -> None:
    """evidence 路径必须统一用 `/`（见 test_evidence_path_format.py）。

    2026-11-30 实测：`resolve_evidence()` 里 `str(hits[0].relative_to(book))`
    在 Windows 上给反斜杠，于是 `done_cmd` 里出现：

    ```
    --evidence "正文\\第010章_测试章节标题.md"
    ```

    ### 能跑，但两种写法

    `_evidence_matches_spec()` 做了归一，所以**功能上没问题**——实测 `done`
    能正常执行（走到 `text_preflight_failed`，说明 evidence 已通过）。

    但项目里其他地方全是 `/`：evidence 模式、报错信息、体检报告路径。

    **同一个概念两种写法**会在跨平台、日志比对、人工阅读时制造麻烦。

    修法：`str(...).replace("\\\\", "/")`，与 `_evidence_matches_spec` 的归一一致。

    夹具第 5 条最关键：**改完路径后 `done` 仍要能工作**——
    否则「统一格式」就变成了「破坏功能」。
    """
    script = Path(__file__).resolve().parent / "test_evidence_path_format.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("evidence 路径格式夹具未通过（EVIDENCE_PATH_FAILED）")


def test_blurb_not_template() -> None:
    """申报单简介不能是模板卖点（见 test_blurb_not_template.py）。

    2026-11-30 实测：`init` 在作者没填 `--one-line` 时用**模板自带的**
    `one_line` 填进 state（合理——模板带卖点是它的价值）。

    但申报单的「作品简介」是**编辑第一眼看的位置**，而模板卖点描述的是
    **模板的示例作品**。实测《重生七八赶山》（赶山打猎）的申报单：

    ```
    主角重生/觉醒在铁饭碗被抢的关键时刻，凭借过目不忘神算账与百宝空间，
    当场分家断亲，掀翻厂办假账反杀恶毒亲戚…
    ```

    **「厂办假账」与赶山打猎毫无关系。**

    判据：`one_line` 与模板的 `one_line` **完全相同** → 作者没改过 → 改用
    选题报告的结论（为这本书专门写的）。作者真改过的保留。

    ### 第 3 条断言最重要

    「作者填的 one_line 未被覆盖」——**修复不能过头**。
    一个「总是用选题报告覆盖」的修法会让作者的输入失效，
    那是另一种缺陷。
    """
    script = Path(__file__).resolve().parent / "test_blurb_not_template.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("申报单简介夹具未通过（BLURB_NOT_TEMPLATE_FAILED）")


def test_template_fill_warning() -> None:
    """模板填默认值必须留痕（见 test_template_fill_warning.py）。

    2026-11-30 实测：`init --template X` 在作者没填 `--title` / `--one-line`
    时用模板默认值填。**填是合理的**——模板带卖点是它的价值。

    但旧实现**静默填充**，于是：

    ```
    书1: book='重回七九：抢我顶职名额，反手掀翻全厂假账'
    书2: book='重回七九：抢我顶职名额，反手掀翻全厂假账'    ← 完全相同
    ```

    而 `book` 会一路进入：申报单标题、邮件主题、docx 文件名、卷纲引用……
    **整条链都在用一个作者没选过的书名。**

    修法：填 + 明确告警（哪些字段 / 为什么 / 怎么办 / 不改的后果）。

    ### 第 6-7 条断言

    「自己填了 → 无 warning」+「自己填的书名被采用」——
    **修复不能变成打扰用户**。和第 110 轮的「作者填的不被覆盖」同类。
    """
    script = Path(__file__).resolve().parent / "test_template_fill_warning.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("模板填充留痕夹具未通过（TEMPLATE_FILL_FAILED）")


def test_docx_name_fallback() -> None:
    r"""docx 文件名兜底必须留痕（见 test_docx_name_fallback.py）。

    2026-11-30 实测：`safe_t = re.sub(...) or book.name` —— 书名里的非法文件名字符
    被换掉；如果**全被换光**（书名是 `///` 或纯空白），静默退回 `book.name`（目录名）。

    实测书名 `///` → `投稿包已生成：… / 七猫投稿包_book.docx；体检=可投`。
    **没人知道文件名不对。** 编辑拿到 `七猫投稿包_book.docx` 会觉得是草稿。

    ### 这是「静默兜底」的第三次

    | 节 | 静默兜底 | 后果 |
    |---|---|---|
    | 一百一十 | 模板 `one_line` | 申报单简介写错内容 |
    | 一百一十一 | 模板 `title` | 两本书同名 |
    | **一百一十二** | **docx 文件名 → 目录名** | **交付物名像草稿** |

    三次都是「有个值就填，不告诉用户」。

    ### 实现时的一个坑

    我第一版把 `_docx_warn` 加进了 `_package`，但它实际定义在
    `_write_qimao_declaration_and_docx` 里（两个不同函数），于是 `NameError`。
    改成把警告并入该函数返回的 `docx_note`，由 `_package` 带到最终消息里。
    """
    script = Path(__file__).resolve().parent / "test_docx_name_fallback.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-3000:])
        print(proc.stderr[-1000:])
        raise AssertionError("docx 文件名兜底夹具未通过（DOCX_NAME_FAILED）")


def test_e2e_simulated_run() -> None:
    """端到端：新书从 init 走到投稿包（见 e2e_simulated_run.py）。

    2026-11-30：仓库里 **88 个夹具**全在测「某个组件对不对」，
    但**没有一个测「整条链能不能走完」**。

    而这条链有 21+ 个节点、多次状态迁移、多个闸门。单点都对，
    组合起来仍可能走不通——第 107/108 轮的两个缺陷就是例子。

    ### 用脚本模拟 subagent

    对每个 llm/verify 节点，生成满足该节点 evidence 要求的最小文件，然后调 `done`。

    ### 跑通过程中暴露的 6 个「模拟器自己不合格」的地方

    | # | 问题 | 真相 |
    |---|---|---|
    | 1 | `infeasible_plan` 拒了 6600/3 | **校验过严**（已修，见第 113 节） |
    | 2 | N03 evidence 太小 | 模拟器造得太小 |
    | 3 | N04 `quote_check_failed` | 模拟器没给真实引文 |
    | 4 | N06 引文选错源 | 模拟器没按 `judgment_policy.sources` 选 |
    | 5 | C1.N10 `plotpoint-release` | 细纲表格缺「放：」 |
    | 6 | C1.N12 `tracking_incomplete` | 字段名不对（`mood`/`status`/`active_characters` 都不收） |

    **第 6 个值得记**：`character_snapshots` 只收
    `identity/location/goal/state` + 四个 list 字段。我连试三个错名才查源码。

    ### 通过判据不是 `__done__`

    N21 的体检按**内容质量**判可投/不可投，而模拟器造的是「最小合规」文本。
    实测三项 BLOCK（字数不够 / 直角引号 / 文笔阻断）——
    **这不是缺陷，是闸门在干活。**

    端到端要验的是「链路能不能走到这一步」，不是「模拟文本能不能签约」。
    """
    script = Path(__file__).resolve().parent / "e2e_simulated_run.py"
    # **不要传 `cwd`**（2026-11-30 修）：`script` 已是绝对路径，
    # 传 `cwd=script.parent` 会让 Python 把相对路径再拼一次 →
    # `server\tests\server\tests\e2e_simulated_run.py` 找不到。
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script), "--chapters", "3"],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("端到端夹具未通过（E2E_FAILED）")


def test_e2e_multivolume() -> None:
    """端到端：多卷（plan）模式（见 e2e_multivolume.py）。

    2026-11-30：上一轮建了单卷端到端。但**磁盘上 7 本书全部 `plan=False`**——
    多卷模式**从未被真实使用过**，也从未被端到端测过。

    而多卷走的是**完全不同的代码路径**：

    | 单卷 | 多卷 |
    |---|---|
    | `N07` 卷纲_第一卷 | `V{v}.N07` 每卷一份 |
    | `N09d` 目录 | `V{v}.N09d` 每卷一份 |
    | 章节后直接 `N17` | 卷末 `V{v}.N17/N18/N19/N20` |
    | `N17` 全书合成 | `N17g` 全书合成 |
    | 无 `N20g` | `N20g` 全书汇总终审 |

    **这 16 个节点从没被任何夹具跑到过。**

    实测：2 卷 × 2 章，**16/16 多卷节点全部走到**，五件交付物齐全。

    ### 一个记录方法的坑

    我第一版用脚本内维护的 `visited` 列表，只记到 6 个。
    因为 `V1.N17/N18/N19`、`N17g` 都是 **script 节点**——
    `next` 内部跑完就写进 `state.nodes`，**不经过我的循环**。

    **测「走过哪些节点」要读 `state.nodes`，不要自己在外面记。**
    """
    script = Path(__file__).resolve().parent / "e2e_multivolume.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("多卷端到端夹具未通过（E2E_MULTIVOL_FAILED）")


def test_e2e_block_recovery() -> None:
    """端到端：终审判 block 后的补丁回路（见 e2e_block_recovery.py）。

    2026-11-30：前两轮验了单卷/多卷**顺利路径**（一路 pass）。
    但真实写作里终审常判 block，那时走另一条路：

    ```
    N20 判 block
      ├─ 第 1 次 → cursor = N20f（定点修复）
      │             N20f 改正文 → 重封 → N17 重合成 → N20 复核
      ├─ 第 2 次 → 同上
      └─ 超预算 → blocked_reason 停机
    ```

    **这条回路从没被端到端测过。**

    ### 实测

    ```
    ✅ [#13] N20 判 block → 路由到 N20f
    ✅ [#15] N20 判 block → 路由到 N20f
    ✅ [#17] 预算耗尽停机：N20 终审连续 3 轮仍 block
    ```

    预算判据是 `fingerprint_rounds >= 2 or total_rounds >= 4`
    （`_record_block_budget` 按「失败项集合的指纹」计轮）。
    我的模拟裁决内容固定 → 指纹相同 → 3 轮后停机，**这是正确行为**：
    同一问题反复出现 = 该人工介入。

    ### 一个对照

    `V{v}.N20` 判 block 是 **advisory**，不进回路——
    因为卷内章节已封板，不能用全书 `N20f` 去改写。
    """
    script = Path(__file__).resolve().parent / "e2e_block_recovery.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("阻塞恢复夹具未通过（BLOCK_RECOVERY_FAILED）")


def test_e2e_quality_gates() -> None:
    """端到端：闸门必须真的拦下劣质内容（见 e2e_quality_gates.py）。

    2026-11-30：前三轮验的都是「链路能走通」（单卷/多卷/block 回路）。
    但**没有一轮验「闸门会不会该拦的拦下」**——
    一个「什么都能过」的流水线也能走通全链，那不是能力，是失能。

    往合格正文里注入六类缺陷，每类单独一本：

    | # | 缺陷 | 应由谁抓 |
    |---|---|---|
    | 1 | 字数不足（800 字） | `LENGTH_UNDER` |
    | 2 | 字数超上限（3400 字） | `LENGTH_OVER` |
    | 3 | 直角引号 `「」` | `Q06b-corner-quote` |
    | 4 | 长句复读（同句 8 次） | `verbatim-repeat` |
    | 5 | 破折号 `——` 滥用 | **`em-dash`（本轮新加）** |
    | 6 | 「不是X，是Y」句式 | `not-is-comparison` |

    ### 第 5 项是本轮发现的真实缺口

    N12 的 prompt 写着「**破折号「——」—— 一律不用**」，
    自查清单也列了「□ 全文无破折号」；
    `ai_tell_probe.py` 把 `dash_per_10k` 称作「**最稳健的单一指标**」。

    **但闸门从来不查它。** 实测往 2000 字正文里塞 8 处「——」，
    `_text_preflight` 返回 None（放行），`gate_runner` 也没这一项。

    **要求写在 prompt 里、指标写在探针里、判定却不存在。**

    ### 修的时候踩了两个坑

    **① `visible_chars` 是局部 import**（L533/L596 各一次），
    我在 L702 处直接调用 → `NameError` → 被外层 `except` 吞掉 → 不生效。

    **② 位置必须在 `_chapter_check` 之前**：
    `_chapter_check` 返回 `rc=2 + str`（闸门工具硬失败）时，
    代码走 `if rc != 0` 分支只处理字数，**其它检查全被跳过**。
    破折号检查不依赖闸门工具（纯文本计数），必须排在前面。
    """
    script = Path(__file__).resolve().parent / "e2e_quality_gates.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("质量闸门夹具未通过（QUALITY_GATES_FAILED）")


def test_no_false_positive() -> None:
    """新增的句式检查不能误伤真书（见 test_no_false_positive.py）。

    2026-11-30：第 116/117 轮往 `text_preflight` 加了四类禁用检查，
    但**没验它们会不会误伤真书**——而「过严误伤」已经发生过 5 次。

    实测扫全部真书 68 章：

    ```
    边镇小吏 第1/2/6/7章：['ellipsis']   ← 误伤
    边镇小吏 第8/9章：['em-dash']        ← 误伤
    共扫 68 章，误伤 6 章
    ```

    ### 误伤的是什么

    ```
    “……您不让叫人。”疤脸低下头      ← 对话内停顿
    “大半夜的——”  沈括已经抓起账册    ← 对话被打断
    “不过——”  “别跟我说不过。”      ← 对话未说完
    ```

    **对话里的停顿/打断是正常的中文标点**，不是 AI 腔。
    契约禁的是「用破折号做插入说明、用省略号做省略交代」——**叙述层面**的事。

    ### 修法：只数叙述

    ```python
    _narr_txt = re.sub(r"“[^”]{0,200}”", lambda m: "□" * len(m.group(0)), _body_txt)
    ```

    成对引号内容替换成等长占位符——位置不变、长度不变，不影响密度计算。

    修后：**68 章零误伤**，叙述里四类全拦，对话里全放行。

    ### 这条夹具的意义

    它是**唯一一条用全部真书做输入**的夹具。
    之前的夹具都用临时造的书——**造的书不会踩到真书里的合法写法**。
    """
    script = Path(__file__).resolve().parent / "test_no_false_positive.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("误伤检查夹具未通过（NO_FALSE_POSITIVE_FAILED）")


def test_dual_wordcount() -> None:
    """两个字数口径必须自洽且都算对（见 test_dual_wordcount.py）。

    2026-11-30：七猫的字数有两个口径，**判定可能相反**：

    | 口径 | 定义 | 《冷启动验收书》实测 |
    |---|---|---|
    | 平台口径（`api_words`） | 去空白可见字符 | 22366 → **达标** |
    | 汉字口径（`qimao_check` Q01） | 纯汉字 | 18911 → **不达标** |

    这是**真实的业务歧义**：平台原文是「需上传 2万字 正文」，没说「2 万汉字」。

    工具的正确行为是：**两个都算、都报、判定相反时明确说明**，
    而不是挑一个对自己有利的。

    ### 一个我自己造的假 bug

    我第一版拿 `visible_chars(全文)` = 22494 与 qimao 报的 22366 比，
    差 128，判 FAIL。

    查下来：`全文.md` 含 9 个 `# 第NNN章 xxx` 标题行（134 字），
    而 **qimao_check 的两个口径都去标题**——22366 与「逐章累加」完全一致。

    **是夹具的基准选错了，不是工具错了。**

    这是第 117 轮那条教训的又一次：**基准必须与比较对象同口径**。
    """
    script = Path(__file__).resolve().parent / "test_dual_wordcount.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("双口径夹具未通过（DUAL_WORDCOUNT_FAILED）")


def test_submittable_verdict() -> None:
    """「可投/不可投」的判定必须有完整证据链（见 test_submittable_verdict.py）。

    2026-11-30：工具的终极目标不是「跑完流程」，是**判出一本书能不能投**。
    这轮验证磁盘上 5 本的判定是否都站得住。

    | 书 | 平台口径 | 汉字口径 | blocking | 判定 | 原因 |
    |---|---|---|---|---|---|
    | 重生七八赶山 | 22878 | 20969 | 0 | 可投 | — |
    | 真龙出狱 | 22438 | 20007 | 0 | 可投 | — |
    | 冷启动验收书 | 22366 | **18911** | 1 | 不可投 | 汉字不足 |
    | 退婚神选 | 22985 | 20542 | **1** | 不可投 | 文笔 BLOCK |
    | 逆袭从掌控系统开始 | 20940 | **17764** | 1 | 不可投 | 汉字不足 |

    **五本全部站得住**，不可投的两种原因都有具体证据。

    ### 判定区分度的证据

    | 书 | AI副词/万字 | 反应套话/万字 | 判定 |
    |---|---|---|---|
    | 重生七八赶山 | **0.0** | **0.0** | 可投 |
    | 退婚神选 | **12.1** | **23.3** | 不可投 |

    签约均值上限是 7.5 / 3.7。`退婚神选` 远超上限，判 BLOCK 是对的——
    它是已知的拒稿样本。

    **工具不只看字数，还判文笔。** 这是它能区分「字数够了但写坏了」的地方。
    """
    script = Path(__file__).resolve().parent / "test_submittable_verdict.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("可投判定夹具未通过（SUBMITTABLE_VERDICT_FAILED）")


def test_fix_loop() -> None:
    """「判定不可投 → 给改稿清单 → 安全改稿」闭环必须完整（见 test_fix_loop.py）。

    2026-11-30：前十五轮验了「能跑通」「会拦」「判定对」。
    这轮问最后一个问题：**判出「不可投」之后，工具能不能告诉人怎么改？**

    ### 三件套

    | 工具 | 职责 |
    |---|---|
    | `revision_priorities.py` | 排「先改哪一维」的优先级清单 |
    | `apply_text_edits.py` | 按结构化清单改稿，**每条先验证再改** |
    | `_backup_before_edits/` | 改前整份备份 |

    ### revision_priorities 对《退婚神选》给出 12 个维度

    ```
    维度                      当前     签约中位   归一差距  效应ΔP   优先级
    avg_emotion_pct          78.90    56.35     1.05     0.061   0.0644
    idiom_per_1000           76.64   105.03     2.04     0.024   0.0492
    question_per_1000         1.70     7.55     1.48     0.031   0.0454
    ```

    并明确标注边界：

    > 这是 signed vs unsigned 的定位线索，**不是达标线**；
    > 改稿后必须人工读一遍——模型分不清「真吵起来」和「把句号改成感叹号」。

    ### apply_text_edits 的安全机制

    | 场景 | 结果 |
    |---|---|
    | 正常替换 | rc=0，写入 + 备份 |
    | `old_text` 不存在 | **rc=1，整批拒绝** |
    | `old_text` 出现 2 次 | **rc=1，整批拒绝**（歧义） |

    **「整批拒绝」是关键**：一条不合法就全不改，不会留下半改状态。
    夹具的第 ③④ 条断言「文件未变」——拒绝必须真的不写。
    """
    script = Path(__file__).resolve().parent / "test_fix_loop.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("改稿闭环夹具未通过（FIX_LOOP_FAILED）")


def test_stale_unlock() -> None:
    """subagent 死亡后的解锁路径必须可用（见 test_stale_unlock.py）。

    2026-11-30：真实运行里最常见的故障不是「闸门判 block」，而是
    **subagent 中途死亡**：节点停在 `running` + 持有令牌，但没有人会再调 `done`。
    于是 `next` 一直回「先调 done 完成当前节点」——**死锁**。

    工具给了两条提示：

    ```
    node_stale: 该节点已 running N 秒（超过阈值），判定为僵死。
                用 `autopilot.py resume --book <书> --force` 解锁，
                并用 `--reset-budget --scope <节点>` 重置该节点预算。
    ```

    **这条路径从没被端到端测过。**

    实测：

    ```
    节点 N03 已发令牌
    已把 N03 的 started_at 拨到 2 小时前
    PASS [next 报 node_stale]
    PASS [hint 给出 resume --force]
    PASS [hint 给出 --reset-budget --scope]
    PASS [resume --force 成功]
    PASS [解锁后节点不再是 running]
    PASS [解锁后令牌已清]
    PASS [解锁后 next 能继续推进]
    ```

    ### 为什么这条比 block 回路更重要

    `block` 是**设计内的正常分支**（闸门判不合格，路由回改写）。
    `node_stale` 是**故障**（进程死了），而故障路径最容易腐烂——
    因为正常运行时它永远不会被走到。

    第 107/108 轮的崩溃恢复教训同样适用：**异常路径要单独测**。
    """
    script = Path(__file__).resolve().parent / "test_stale_unlock.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("僵死解锁夹具未通过（STALE_UNLOCK_FAILED）")


def test_stale_report_doctor() -> None:
    """doctor 必须发现过期的体检报告（见 test_stale_report_doctor.py）。

    2026-11-30：实测《真龙出狱》的 `投稿包/体检报告.md` 是 **11-23** 生成的，写着
    「**可投**」；按当前检测器重新生成则判「**不可投**」（2 项 BLOCK：
    孤立引号 11 处、AI 副词 30.0/万字）。

    **旧报告是个危险的假阳性。** 而当时 `doctor` 报 `ok: true, issues: []`——
    它只查节点表配置，**完全没看交付物是否过期**。

    人看到 `doctor` 通过 + 报告「可投」就会去投一本该拒的书。

    ### 修法

    `doctor` 增加「交付物新鲜度」：比对报告「生成时间」与
    ① 检测器代码 mtime、② 正文各章 mtime，任一更晚 → `stale_report` + 重跑命令。

    实测：真龙出狱 / 重生七八赶山 被抓出过期；其余 3 本新鲜未误报。

    ### 顺带确认

    《重生七八赶山》虽然报告过期，但**重新生成后仍判可投**（0 BLOCK）——
    说明它的「可投」结论是有效的，只是需要刷新。而《真龙出狱》是**真的该拒**。
    """
    script = Path(__file__).resolve().parent / "test_stale_report_doctor.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("过期报告 doctor 夹具未通过（STALE_REPORT_DOCTOR_FAILED）")


def test_genre_formats() -> None:
    """三种「题材定位」写法都要能解析（见 test_genre_formats.py）。

    2026-11-30：`设定/题材定位.md` 的内容格式**每本书都不一样**：

    | 书 | 写法 | 修前 |
    |---|---|---|
    | 冷启动验收书 | `| 细分题材 | ... |` 表格 | ✅ |
    | 重生七八赶山 | `- **一级/二级分类**：...` | ✅ |
    | 真龙出狱 | `- **题材定位**：都市生活 / ...` | ❌ 输出「与商业策略」 |

    《真龙出狱》标题是 `# 题材定位与商业策略`，前两路不命中就退回标题行——
    剥掉「题材定位」后剩「与商业策略」，**一个不是题材词的串**。

    修法：① 加第三路；② 标题兜底拒绝「与/及/和/、」开头的结果。

    修后三本分别得到：八十年代国营机械厂技改实业文 / 都市现实 / 都市生活。
    """
    script = Path(__file__).resolve().parent / "test_genre_formats.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("题材格式夹具未通过（GENRE_FORMATS_FAILED）")


def test_integrity_scope() -> None:
    """integrity 必须区分「创作内容」与「运行时产物」（见 test_integrity_scope.py）。

    2026-11-30：`recalibrate.py` 的完整性清单里有 **618 个 `works/` 条目**：

    | 子目录 | 数量 | 每次运行都会变吗 |
    |---|---|---|
    | `_pipeline/` | 148 | **是**（state.json / findings / judgments） |
    | `追踪/` | 168 | **是**（账本每次 commit 都写） |
    | `投稿包/` | 30 | **是**（N21 每次重生成） |
    | `大纲/` `正文/` `设定/` | 193 | 否（人工写） |
    | `.backup` / `.story` / `_记录` | 78 | 是（事务/备份） |

    **而「跑小说流水线」正是这套工具的核心工作。**
    于是：跑一次流水线 → `state.json` 变 → integrity 变红 → **自检永远报失败**。

    「完成一本书之后自检 FAIL」意味着自检失去意义。

    ### 分界

    | 类别 | 路径 | 受保护？ |
    |---|---|---|
    | 创作内容 | `正文/` `大纲/` `设定/` `简介.md` | **是** |
    | 运行时产物 | `_pipeline/` `投稿包/` `追踪/` `.backup/` `.story/` `_记录/` | 否 |

    这样 integrity 的含义变成「**创作内容没有被静默改动**」，
    而不是「跑完流水线后一切照旧」（后者与工具的目的矛盾）。

    ### 关键是「两侧都要对」

    只放宽不收紧 = 静默改稿漏检；只收紧不放宽 = 自检永远红。
    夹具的第 ② 组（创作内容受保护）和第 ④ 组（模拟改稿仍判失败）
    就是防止修过头。
    """
    script = Path(__file__).resolve().parent / "test_integrity_scope.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("integrity 范围夹具未通过（INTEGRITY_SCOPE_FAILED）")


def test_maintenance_cmds() -> None:
    """三个运维命令必须可用且安全（见 test_maintenance_cmds.py）。

    2026-11-30：主链路已验得很充分，但还有三个**真实会用到的运维命令**
    从没被测过：

    | 命令 | 用途 | 风险 |
    |---|---|---|
    | `set-genre` | 修正已开书的题材 | 写错会污染整条链的基线 |
    | `tracking-fill` | 用账本校正 state 派生字段 | **默认必须只预演** |
    | `ledger-repair` | 查出账本里被截断的字符串 | 只读检查 |

    实测 9 项全过：

    ```
    PASS [set-genre 拒绝白名单外题材]
    PASS [被拒时 genre 未变]
    PASS [set-genre 接受白名单内题材（niandai → shuangwen）]
    PASS [set-genre 留下审计痕迹]
    PASS [tracking-fill 不加 --apply 不写盘]
    PASS [tracking-fill --apply 按账本修正 words_total（0 → 22366）]
    PASS [tracking-fill --apply 修正 chapters_committed]
    PASS [ledger-repair 对干净账本不误报]
    PASS [ledger-repair 能检出截断字符串]
    ```

    ### 两个安全设计值得记

    **① `tracking-fill` 默认只预演**——不加 `--apply` 绝不写盘。
    这是对的：它的作用是「按账本修正 state」，而账本本身也可能有问题，
    先看预演结果再决定是否落盘。

    **② `set-genre` 被拒时 genre 未变**——不是「先写再校验」。
    如果先写后校验，一旦校验失败就留下半个状态。
    """
    script = Path(__file__).resolve().parent / "test_maintenance_cmds.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("运维命令夹具未通过（MAINTENANCE_CMDS_FAILED）")


def test_review_regressions() -> None:
    """code-review 双轴发现项必须全部转绿（见 test_review_regressions.py）。

    覆盖：导入失败不得静默回退、style_drift 失败必须上报、阈值文案与实际一致、
    「十法」标题、契约自检比例、无 .bak 残留、无 SyntaxWarning、真书扫描不截断。
    """
    script = Path(__file__).resolve().parent / "test_review_regressions.py"
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)],
        text=True, encoding="utf-8", capture_output=True, check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout[-4000:])
        print(proc.stderr[-1000:])
        raise AssertionError("code-review 回归夹具未通过（REVIEW_REGRESSIONS_FAILED）")


def main() -> int:
    # 真书语料是多项夹具的必要输入。**缺失时必须显眼失败**，不能让几十个
    # `SKIP [真书不在]` 把整套测试伪装成通过。
    required_corpus = [
        Path(r"F:\小说\works\冷启动验收书\正文"),
        Path(r"F:\小说\works\重生七八赶山\正文"),
        Path(r"F:\小说\works\边镇小吏\正文"),
    ]
    missing_corpus = [str(p) for p in required_corpus if not p.is_dir()]
    if missing_corpus:
        raise AssertionError(
            "真书语料缺失，契约测试不能空转："
            + "；".join(missing_corpus)
            + "。请恢复 works/ 语料或显式跳过整个套件（不要用单个测试的 SKIP 冒充通过）。")
    with tempfile.TemporaryDirectory(prefix="wb-py-contracts-") as tmp:
        root = Path(tmp)
        os.environ["WORKBENCH_CONFIG"] = str(make_config(root, "ready"))
        test_outline_wordcount_contract(root)
        test_next_exposes_node_attempt_budget(root)
        test_next_renders_selected_platform_paths(root)
        test_manifest_uses_book_platform(root)
        test_n13(root)
        test_n16_idempotent(root)
        test_n21_volume_shortfall_report(root)
        test_n21_blocked(root)
        test_next_lock(root)
        test_evidence_pattern_mismatch(root)
        test_done_token_via_env(root)
        test_block_and_resume_need_token(root)
        test_resume_preserves_scoped_budget_reset(root)
        test_resume_preserves_n14_recheck(root)
        test_tracking_heal_routes_volume_boundary_to_audit(root)
        test_next_cursor_runs_final_volume_audit_before_global(root)
        test_volume_budget_at_volume_terminal_uses_terminal_volume(root)
        test_volume_n20_routes_through_global_gate_and_package(root)
        test_block_budget_uses_chapter_scope()
        test_n14_done_rechecks_n13(root)
        test_n13_recheck_routes(root)
        test_rollback_best_snapshot(root)
        test_commit_suite(root)
        test_init_persists_platform_volume_and_one_line(root)
        test_render_prompt_injects_one_line(root)
        test_tracking_fill_dry_run_then_apply(root)
        # 下面两条 2026-10-28 定义后一直未注册进 main()，等于从未执行过。
        # 覆盖的是「卷预算降级要在 status 里说出来」与「终停要写 relay 原因」——
        # 后者正是 relay 那条被列为「从未实测」的路径。
        test_status_exposes_volume_degradation(root)
        test_terminal_block_writes_relay_reason(root)
        # T-2/T-2b：正文文件判定（备份排除 / 章号解析 / 歧义报错）的 Python 侧契约
        test_body_file_rules_t2b(root)
        # 2026-11-17：机械修复器夹具。这四类句式被 check-ai-patterns.js 登记为
        # mechanical+blocking（「不需判断、必须清零」），但 mechanical_fix 此前
        # 一次都没修过它们，全靠 N14 烧 LLM 轮次、还会漏。
        # 这里调子进程跑夹具，避免把断言逻辑复制两份。
        test_mechanical_fix_contract()
        # 2026-11-17：字数裁剪器夹具。storyctl 只报「该删多少字」却不实现压缩，
        # 每章超长都靠人手工裁（第2章 689 字、第4章 500 字）。裁剪器的危险失败模式
        # 是「删掉承载信息的段落来凑字数」，夹具用三处关键内容做守卫。
        test_trim_to_band_contract()
        # 2026-11-17：N11 产物防篡改守卫。writer 实测把脚本生成的
        # 追踪/上下文.md 覆写成了另一种结构，下一章会读到缺栏的坏文件。
        test_context_md_guard_contract()
        # 2026-11-17：到期伏笔显式标注。此前伏笔逾期没有任何机制拦住，
        # 实测 F005/F008 计划回收章都是 6、第 6 章封板后仍未回收。
        test_foreshadow_due_contract()
        # 2026-11-17：因果词多样性检测。总量指标测不出「同一词刷满全章」这种
        # AI 指纹（实测「果然」x44 时 causal_per_1000 只报 3.07、闸门全绿）。
        test_causal_diversity_contract()
        # 2026-11-17：断点续写 digest。writer 写到一半卡死时，新 subagent 要能
        # 接着写而不是从头重来——此前只能靠编排者手工续写。
        test_partial_body_digest_contract()
        # 2026-11-17：delta 自动压缩器。事务差 15 字节就被打回太浪费，
        # 改成超限时自动截断长度类字段。
        test_shrink_delta_contract()
        # 2026-11-17：账本完整性 + 封板后漂移。旧压缩器把「…」当原文写进账本；
        # sha256 此前只记录不比对，封板后偷改正文无人发现。
        test_ledger_integrity_contract()
        # 2026-11-17：动作节拍密度检测。判别力只差「拒稿书≥3」，故只作定位线索。
        # 夹具用真实拒稿样本当基准——口径再错一次立刻失败。
        test_action_beat_contract()
        # 2026-11-17：压缩器保底长度。result 曾被砍成 4 个字后原样写进账本。
        test_shrink_delta_floor_contract()
        # 2026-11-17：相对日互斥检查。全书日期网断裂是可计算的，
        # 但账本没有具体日期锚，此前完全查不出。
        test_relative_days_contract()
        # 2026-11-18：跨章逐字重复检测。「爽点只有一个模子」，
        # 且我自己也制造过新的逐字重复——人工比对抓不到。
        test_cross_chapter_duplicate_contract()
        # 2026-11-19：日链一致性校验。日期网断裂是四轮红队最重的一类缺陷，
        # 全部可计算——此前查不出是因为账本没有绝对日锚。
        test_daychain_contract()
        # 2026-11-19：冷启动。新书开箱即具备检测能力（init 生成日链/锚句骨架）。
        test_coldstart_contract()
        # 2026-11-19：无人值守。subagent 死亡 10+ 次是操作面最大问题，
        # P2 运行时没有这个失败模式。
        test_unattended_contract()
        # 2026-11-19：字数双口径。两个检查器不得对同一份稿子给出相反结论。
        test_wordcount_caliber_contract()
        # 2026-11-19：闸门提示词必须自带裁决结构（「格式同 N04」对执行者不可见）。
        test_gate_prompt_schema_contract()
        # 2026-11-19：裁决归一化层 + 自解释报错 + 失败反馈回灌。
        # judge 键名写错就整份判废，一轮好裁决白费；报错还不自解释。
        test_judgment_normalize_contract()
        # 2026-11-20：过期绿灯。章被改写后裁决依据失效，漂移检测看不见
        # （revision 把正文和账本 sha 一起更新）。检测/阻断/补救三件套。
        test_stale_gate_contract()
        # 2026-11-20：自动裁剪此前是死代码（常量 import 错 + wordcount_core
        # 不在 sys.path + 裸 except 吞掉）。超长章只会判 over 打回，由人裁。
        test_auto_trim_contract()
        # 2026-11-20：因果收尾率 60%–85% 与因果密度 ≤6.0/千字 在数学上互斥，
        # writer 实测撞上并报告。以标定区间为准，收尾率改成 1/4–1/3 并写清算术。
        test_causal_contract()
        # 2026-11-20：退役声明被压缩器截到 30 字 → 工具的精确比对失败，
        # 报错信息与真实原因对不上。压缩器口径与预检对齐 + 不截断 + 自动还原。
        test_tracking_retired()
        # 2026-11-22：编辑口径自动化扫描（开篇冲突/单章场景切换）
        test_editor_criteria_scan_contract()
        # 2026-11-22：因果词多样性保义自动轮换
        test_causal_rotator_contract()
        # 2026-11-22：细纲断点续写注入（防止 subagent 死亡后从头重写超时）
        test_partial_outline_digest_contract()
        # 2026-11-22：架构因果与细纲节拍/禁止提前释放门禁
        test_architecture_consistency_gate_contract()
        # 2026-11-22：人设核心动机与主动性置信度审查
        test_persona_confidence_probe_contract()
        # 2026-11-28：榜单题材标签抽不到（旧正则只抓状态徽章「连载中」），
        # 空快照会被当成实时数据引用。
        test_fetch_positive_tags()
        # 2026-11-28：已完稿的书改正文后没有正规路径重跑 N17→N21 终审链。
        test_reopen()
        # 2026-11-28：qimao_check 的 Q10b 判 WARN、commercial_tension_probe 判 BLOCK，
        # 同一份稿子两套结论；且检测器改过之后旧结论不会自动失效。
        test_gate_alignment()
        # 2026-11-29：双口径分歧阈值 10% 低于中文小说的正常分歧率（16.6%），
        # 把每一本正常小说都判成「分歧异常」。
        test_divergence_threshold()
        # 2026-11-29：打包失败只报「N17 未成功」，不说下一步该干什么。
        test_package_hints()
        # 2026-11-29：检测器关键词表只有爽文/玄幻，对年代文三条判据全部误判。
        test_genre_fit_probe()
        # 2026-11-29：同名模块双份并存，改了不生效那份 → 修复看起来成功了。
        test_module_duplication()
        # 2026-11-29：孤儿令牌让 commit 永久 chapter_busy → 书无法修复（死锁）。
        test_stale_token()
        # 2026-11-29：文笔正则被抄成两份 → Q10b 与 N19 对同一稿给出相反结论。
        test_prose_pattern_single_source()
        # 2026-11-29：Q10b 三档判级与 probe 同源（修了三次，每次一个新坑）。
        test_q10b_three_tier()
        # 2026-11-29：原有 coldstart 只验骨架文件，没验「新书能否推进」。
        test_coldstart_walk()
        # 2026-11-29：脚本失败只返回 stdout，stderr 里的原因丢失 → output 为空串。
        test_script_failure_output()
        # 2026-11-29：探针加载失败静默返回 None → 「没测」看起来像「没问题」。
        test_probe_load_visible()
        # 2026-11-29：block → 改稿 → 复判 → 打包，修复闭环的完整验证。
        test_repair_loop()
        # 2026-11-29：以下三个夹具一直在磁盘上、单独跑都通过，
        # 但**从未被 main 调用**——测试存在但不设防。
        # 它们覆盖的正是核心闸门：商业张力、文笔质量、签约语料基准。
        test_commercial_tension_core()
        test_prose_quality_gate_core()
        test_signed_corpus_anatomy_core()
        # 2026-11-29：配置键指向 tools 那份，实际却加载 scripts 那份——
        # 配置在说谎，而这正是「改错文件」事故的根源。
        test_config_is_live()
        # 2026-11-29：SKILL.md 承诺「粘贴接力口令即可接管」——从未验证过。
        test_relay_takeover()
        # 2026-11-29：判「可投」的书，申报单里角色名是占位符、简介结尾是「，。」
        test_declaration_form()
        # 2026-11-29：docx 是编辑真正打开的文件，而章标题是带 .md 的文件名。
        test_docx_titles()
        # 2026-11-29：投稿邮件题材名重复、主线结尾「，。」——同一个 bug 的第二出口。
        test_submission_email()
        # 2026-11-29：报告评分卡标着 fail，结论却说「可投」——A 级硬门槛被漏算。
        test_verdict_consistency()
        # 2026-11-29：工具内部诊断话「（卷纲里未找到主线一句）」漏进作品简介。
        test_no_internal_leak()
        # 2026-11-29：前面每次只查一本书，没有「所有可投的书交付物都合格」的闸门。
        test_deliverable_audit()
        # 2026-11-29：tools 目录下 30 个测试从来没跑过（其中 2 个失败是真问题）。
        test_tool_suite()
        # 2026-11-29：submission_ledger 默认写受保护文件 → 跑一次就弄红 integrity。
        test_tool_integrity_safe()
        # 2026-11-29：裁决防伪证有效——占位引文无法绕过，真实引文才放行。
        test_anti_fabrication()
        # 2026-11-29：prompt 要求 subagent 用 read_file/write_file，而 harness 叫 read/write。
        test_prompt_tool_names()
        # 2026-11-29：N05 要求产出 5 个设定文件，evidence 只验 1 个 → 缺 4 个也放行。
        test_evidence_covers_outputs()
        # 2026-11-29：min_size 门槛看似矛盾，但 _package 的重建机制兜住了。
        test_fulltext_rebuild()
        # 2026-11-29：正文 603 字（要求 2000+）在 N12 就放行，三重漏洞叠加。
        test_length_under_gate()
        # 2026-11-29：校验报错只报症状不给值（「cannot include future chapters」）。
        test_validation_messages()
        # 2026-11-29：--template 的题材与 --genre 冲突时，策划方案与 state 各写各的。
        test_template_genre()
        # 2026-11-29：N05 prompt 说「按本书 genre 选组」但从没说 genre 是什么。
        test_genre_bounds_injected()
        # 2026-11-29：max_chapters=20 时 C13 让 writer 读「目录_前12章.md 第 13 行」。
        test_outline_chapters()
        # 2026-11-29：20000 字 / 12 章 = 1667/章 < 单章下限 2000，必然凑不够。
        test_infeasible_plan()
        # 2026-11-29：--vol-size -1 会产生负卷号与空区间，到卷级节点才炸。
        test_vol_size_guard()
        # 2026-11-29：target_words=0 让终止条件恒真；cap=-1 让 next 静默返空；
        # platform=nonexistent 让 next rc=1 且不说明原因。
        test_init_arg_guards()
        # 2026-11-29：reopen V0/V99 被接受；block 空理由让 resume 误判未阻断。
        test_subcmd_arg_guards()
        # 2026-11-29：N20f 不在线性序列里，BFS 到不了 —— 这条路从未被验证过。
        test_n20f_loop()
        # 2026-11-29：V{v}.N20 block 走 advisory 降级（与 N20 的 N20f 路由完全不同）。
        test_volume_n20_advisory()
        # 2026-11-29：N20g block 只允许 1 轮（N20 允许 2 轮），终停不自动路由。
        test_n20g_loop()
        # 2026-11-29：失败预算是防无限循环的最后防线；N20 有两套独立计数。
        test_block_budget()
        # 2026-11-29：resume --scope C3.N09 完全无效（scope[1:] 切错章号）。
        test_resume_reset_budget()
        # 2026-11-29：10 个节点的预算无法通过 resume 重置（scope 白名单太窄）。
        test_budget_scope_coverage()
        # 2026-11-29：set-genre 后 N05 与 C{n}.N12 的题材基准都要跟着变。
        test_set_genre_propagation()
        # 2026-11-29：GENRE_BOUNDS 只渲染 3 项，契约要求 5 项（因果/动作/问句缺失）。
        test_genre_bounds_completeness()
        # 2026-11-29：契约的每一块要求都要有承接节点（删除测试在 N15 不是 N12）。
        test_contract_coverage()
        # 2026-11-29：探针 --help 抛 traceback；main() 返回值没被 sys.exit 传递。
        test_probe_cli()
        # 2026-11-29：recalibrate 硬编码 13 个 selftest，实际有 37 个。
        test_selftest_discovery()
        # 2026-11-29：MECHANICAL_N20_IDS 是纯数字，而真实 id 全是字符串名。
        test_mechanical_ids()
        # 2026-11-29：别名表「未命中语料」是正常的——判据是「别名能否生效」。
        test_judgment_aliases()
        # 2026-11-29：交付物题材名是「题材定位」（文件名残留）而非真实题材词。
        test_genre_label_deliverable()
        # 2026-11-29：改检测器后所有已完稿书报「结论已过期」——reopen N18 是解药。
        test_detector_stale_refresh()
        # 2026-11-29：报错说「重跑 N18/N19」但只给 reopen N18——要验 N19 真的会经过。
        test_stale_hint_accuracy()
        # 2026-11-30：崩溃窗口里章号算错、幂等分支不修派生状态。
        test_crash_recovery()
        # 2026-11-30：自愈只处理「落后」不处理「超前」；末章封板后游标不前推。
        test_heal_from_tracking()
        # 2026-11-30：evidence 路径在 Windows 上是反斜杠，与其他地方不一致。
        test_evidence_path_format()
        # 2026-11-30：申报单简介是模板卖点（「厂办假账」），与赶山打猎无关。
        test_blurb_not_template()
        # 2026-11-30：模板静默填 title/one_line，两本书得到完全相同的书名。
        test_template_fill_warning()
        # 2026-11-30：书名全非法字符时 docx 静默退回目录名（七猫投稿包_book.docx）。
        test_docx_name_fallback()
        # 2026-11-30：仓库没有端到端测试——新书能否从 init 走到投稿包？
        test_e2e_simulated_run()
        # 2026-11-30：磁盘上 7 本书全 plan=False——多卷模式从没被端到端测过。
        test_e2e_multivolume()
        # 2026-11-30：终审判 block 后的 N20f 补丁回路从没被端到端测过。
        test_e2e_block_recovery()
        # 2026-11-30：破折号要求写在 prompt 里、指标在探针里、判定却不存在。
        test_e2e_quality_gates()
        # 2026-11-30：新加的句式检查误伤《边镇小吏》6 章（对话里的合法标点）。
        test_no_false_positive()
        # 2026-11-30：双字数口径（平台 22366 达标 / 汉字 18911 不达标）必须都算对。
        test_dual_wordcount()
        # 2026-11-30：五本书的「可投/不可投」判定都要站得住且有具体证据。
        test_submittable_verdict()
        # 2026-11-30：判出「不可投」之后，要给清单 + 安全改稿。
        test_fix_loop()
        # 2026-11-30：subagent 死亡 → node_stale → resume --force 解锁。
        test_stale_unlock()
        # 2026-11-30：旧报告写着「可投」而实际该拒；doctor 以前完全不查交付物新鲜度。
        test_stale_report_doctor()
        # 2026-11-30：`- **题材定位**：` 这种写法解析不出来（剩「与商业策略」）。
        test_genre_formats()
        # 2026-11-30：manifest 含 618 个 works/ 条目，跑一次流水线 integrity 就变红。
        test_integrity_scope()
        # 2026-11-30：set-genre / tracking-fill / ledger-repair 从没被测过。
        test_maintenance_cmds()
        # 2026-11-30：code-review 双轴发现项的回归守卫。
        test_review_regressions()
    print("PY_CONTRACTS_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
