#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""test_review_regressions.py — 固化 code-review 发现的可复现缺陷

这些测试分别对应一项明确行为，不合并「看起来相似」的假设。
运行：python -X utf8 server/tests/test_review_regressions.py
"""
import builtins
import json
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
TESTS = ROOT / "server" / "tests"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(TESTS))
AUT = str(SCRIPTS / "autopilot.py")
ENV = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def test_outline_import_failure_does_not_resurrect_old_filename() -> None:
    """max_chapters=20 时，导入失败也不能悄悄退回「目录_前12章」。"""
    import autopilot as ap

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "pipeline_spec":
            raise ImportError("simulated pipeline_spec import failure")
        return real_import(name, *args, **kwargs)

    with mock.patch("builtins.__import__", side_effect=blocked):
        rendered = ap.render_prompt("{OUTLINE_FILE}", Path(tempfile.mkdtemp()),
                                    {"max_chapters": 20, "platform": "qimao"})
    assert "目录_前20章.md" in rendered, rendered
    assert "目录_前12章.md" not in rendered, rendered


def test_missing_core_tools_dir_fails_loudly() -> None:
    """配置缺 CORE_TOOLS_DIR 时必须报错，不能回退到写死的本机路径。"""
    import inline_runner as ir

    with mock.patch.object(ir, "_cfg", return_value={}):
        try:
            ir.detector_fingerprint()
        except RuntimeError as exc:
            assert "CORE_TOOLS_DIR_MISSING" in str(exc), str(exc)
        else:
            raise AssertionError("缺配置时静默回退到了硬编码 tools 路径")


def test_style_drift_loader_failure_is_reported() -> None:
    """可选的 style_drift 探针坏掉时，第三项错误标志必须为 True。"""
    import inline_runner as ir

    root = Path(tempfile.mkdtemp())
    try:
        book = root / "book"
        (book / "正文").mkdir(parents=True)
        files = []
        for i in (1, 2):
            f = book / "正文" / f"第{i:03d}章_试车.md"
            f.write_text("陈铁生把工装挂在门后。\n" * 40, encoding="utf-8")
            files.append(f)
        (root / "style_probe.py").write_text("# fixture\n", encoding="utf-8")
        (root / "style_drift.py").write_text(
            'raise RuntimeError("boom-style-drift")\n', encoding="utf-8")
        cfg = dict(ir._cfg())
        cfg["STYLE_PROBE"] = str(root / "style_probe.py")
        st = {"genre": "niandai", "platform": "qimao"}
        rows = [{"file": f.name, "metrics": {"paragraphs_per_1000": 40.0}}
                for f in files]
        with mock.patch.object(ir, "run_script_capture",
                               return_value=(0, json.dumps(rows, ensure_ascii=False), "")), \
             mock.patch.object(ir, "_style_probe_module",
                               return_value=mock.Mock(probe=lambda p: {"dialog_ratio": 0.2})), \
             mock.patch.object(ir, "_load_genre_baselines", return_value={}):
            items, message, failed = ir._style_drift(book, cfg, st, files)
        assert failed is True, (items, message, failed)
        assert "style_drift" in message and "boom-style-drift" in message, message
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _preflight_with_body(body: str):
    """在真实现里造一章指定正文并执行 N12 预检。"""
    from commands import _text_preflight
    from autopilot import load_state

    root = Path(tempfile.mkdtemp())
    try:
        book = root / "b"
        r = subprocess.run(
            [sys.executable, "-X", "utf8", AUT, "init", "--book", str(book),
             "--title", "T", "--genre", "niandai", "--target-words", "4400",
             "--max-chapters", "2"], capture_output=True, env=ENV)
        assert r.returncode == 0, r.stdout
        (book / "大纲" / "细纲_第001章.md").write_text(
            "# 细纲 第001章\n- 字数目标：2200字\n- 字数口径：visible_chars_v1\n",
            encoding="utf-8")
        (book / "正文" / "第001章_试车.md").write_text(body, encoding="utf-8")
        return _text_preflight(book, "C1.N12", load_state(book))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _preflight_for(extra: str):
    """在合格正文末尾追加指定内容后执行 N12 预检。"""
    from e2e_quality_gates import good_body
    return _preflight_with_body(good_body(1, 2050) + "\n" + extra)


def _first_blocking_id_and_text(result):
    assert result and result.get("blocking"), result
    item = result["blocking"][0]
    return item["id"], item["name"]


def test_not_is_message_matches_its_threshold() -> None:
    """不是X是Y 的报文必须写它实际使用的 1.0/千字阈值。"""
    result = _preflight_for("\n".join(["这不是技术问题，是人心问题。"] * 8))
    bid, text = _first_blocking_id_and_text(result)
    assert bid == "not-is-comparison", (bid, text)
    assert "阈值 1.0" in text, text


def test_volume_contrast_message_matches_its_threshold() -> None:
    """声音不大却 的报文必须写它实际使用的 1.0/千字阈值。"""
    result = _preflight_for("\n".join(["他声音不大，却让全场安静。"] * 8))
    bid, text = _first_blocking_id_and_text(result)
    assert bid == "volume-contrast", (bid, text)
    assert "阈值 1.0" in text, text


def test_em_dash_message_matches_its_threshold() -> None:
    """破折号报文保持与实际一致的 0.5/千字。"""
    result = _preflight_for("\n".join(["他停了一下——又走了。"] * 8))
    bid, text = _first_blocking_id_and_text(result)
    assert bid == "em-dash", (bid, text)
    assert "阈值 0.5" in text, text


def test_style_drift_message_uses_actual_limit() -> None:
    """8维文风提示不得把 2.80 的判定阈值写成 2.54。

    断言的是**阈值与文案**，不是某个局部变量叫什么名字——此前这里写死
    `_d["distance"] > 2.80`，把变量名一起钉住了，改个更可读的名字就会
    假红。夹具要守的是「判定用 2.80、提示也写 2.80」，与命名无关。
    """
    text = (SCRIPTS / "inline_runner.py").read_text(encoding="utf-8")
    block = text[text.index("def _style_drift"):text.index("def _foreshadow_items")]
    assert re.search(r">\s*2\.80\b", block), "8维漂移的判定阈值不是 2.80"
    assert "2.54" not in block, "该块内仍出现 2.54（旧阈值残留）"


def test_ten_methods_heading_matches_count() -> None:
    """标题必须说「十法」，不能实列十条却叫「八法」。"""
    text = (SCRIPTS / "pipeline_spec.py").read_text(encoding="utf-8")
    assert "必达十法" in text, text[text.find("必达八法") - 50:text.find("必达八法") + 80]
    assert "必达八法" not in text


def test_contract_selfcheck_matches_current_ratio() -> None:
    """自检清单不能再保留已被数学推翻的 60%–85%。"""
    text = (ROOT / "references" / "writing-contract.md").read_text(encoding="utf-8")
    bad = [line for line in text.splitlines()
           if line.lstrip().startswith("□") and "60%" in line]
    assert not bad, bad


def test_no_backup_artifacts_in_scripts() -> None:
    """源码树不保留 .bak 文件。"""
    bad = [p.name for p in (ROOT / "scripts").glob("*.bak*")]
    assert not bad, bad


def test_real_chapter_scan_has_no_twelve_chapter_cap() -> None:
    """误伤夹具不得用 [:12] 截断第 13 章以后的真实章节。"""
    text = (TESTS / "test_no_false_positive.py").read_text(encoding="utf-8")
    assert 'sorted(bd.glob("第*章_*.md"))[:12]' not in text


def test_no_syntax_warnings_in_python_sources() -> None:
    """全部 Python 源码必须无 SyntaxWarning（包括无效转义）。"""
    bad = []
    for directory in (SCRIPTS, TESTS):
        for path in directory.glob("*.py"):
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("error", SyntaxWarning)
                try:
                    compile(path.read_text(encoding="utf-8"), str(path), "exec")
                except (SyntaxWarning, SyntaxError) as exc:
                    bad.append(f"{path.name}: {exc}")
    assert not bad, bad


def test_length_preflight_blocks_under_and_over() -> None:
    """字数重构前后的行为锚点：短文 LENGTH_UNDER，长文 LENGTH_OVER。"""
    from e2e_quality_gates import good_body, inject_long

    under = _preflight_with_body(good_body(1, 2350)[:800])
    bid, _ = _first_blocking_id_and_text(under)
    assert bid == "LENGTH_UNDER", bid

    over = _preflight_with_body(inject_long(1))
    bid, _ = _first_blocking_id_and_text(over)
    assert bid == "LENGTH_OVER", bid


def main() -> int:
    tests = [(name, fn) for name, fn in list(globals().items())
             if name.startswith("test_") and callable(fn)]
    failures = []
    for name, fn in tests:
        try:
            fn()
        except AssertionError as exc:
            print(f"  FAIL [{name}] {str(exc)[:240]}")
            failures.append(name)
        except Exception as exc:
            print(f"  ERROR [{name}] {type(exc).__name__}: {str(exc)[:240]}")
            failures.append(name)
        else:
            print(f"  PASS [{name}]")
    print(f"\n{len(tests) - len(failures)}/{len(tests)} 通过")
    if failures:
        print("REVIEW_REGRESSIONS_FAILED")
        return 1
    print("REVIEW_REGRESSIONS_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
