#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""autopilot.py — 一键小说工作台状态机 + 内联驱动器

设计要点（见 references/ 与 C:\\Users\\Wane-\\.workbuddy-ai\\plans\\cosmic-nebula-babbage-MnzvwCoC.md）：
  1. 瘦主控：主会话只调本脚本，禁读正文；next 输出含路径的 subagent_prompt
  2. 脚本内联：所有 script 节点由本脚本内部 subprocess.run 执行，LLM 物理上无法篡改参数
  3. step_token：一次性握手令牌（存 _pipeline/.step_token，与 state.json 分离），
     拦截无令牌调用；能读 state 的 agent 拿不到令牌（安全审查 A1 修复）
  4. 先审后封：commit 必须是单章生命周期的最后一个动作
  5. 进度只信磁盘：resume 重新扫盘重建，不信任内存

用法:
  autopilot.py init    --title 《xxx》 --genre niandai --target-words 20000 --book <dir>
  autopilot.py next    --book <dir>
  autopilot.py done    --book <dir> --node <id> --token <t> --evidence <path> [--evidence <path>...]
  autopilot.py skip    --book <dir> --node <id> --token <t> --reason "..."
  autopilot.py block   --book <dir> --reason "..."
  autopilot.py status  --book <dir>
  autopilot.py resume  --book <dir>
退出码: 0 正常 / 1 有阻断 / 2 用法或状态错误
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# 主控进程的 stdout 直接交给宿主读取（subagent_prompt 全是中文）。
# Windows 管道默认按 locale(cp936) 编码，宿主按 UTF-8 解码就会乱码，必须强制。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# ─── 路径与配置 ───────────────────────────────────────────────────────────────

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
CONFIG_PATH = SKILL_DIR / "config.json"
STATE_REL = "_pipeline/state.json"
# 令牌熵（审查 C1）：secrets 生成 8 hex（32bit）——random 可预测、原 24bit 爆破
# 成本低。注意令牌语义是"速度 bump"不是隔离（审查 A1），别再写成机械隔离。
TOKEN_HEX_LEN = 8

IRON_RULES = [
    "禁止向用户提问或请求确认——分歧按 references/decisions.md 默认决策表处理，记入 pending_questions 后继续",
    "每步必须调 autopilot.py next 拿指令，不许自行决定下一步",
    "只把 subagent_prompt 转交 subagent；done_cmd 与 step_token 绝不出现在 subagent 可见内容里",
    "subagent 只准返回 ≤100 字回执，禁止返回大段正文",
    "只有脚本硬失败 / 闸门 BLOCK / 用户明确喊停 三种情况允许停",
    "spawn subagent 必须按 subagent_model 传 model 参数——writer 用 default/lite，judge 用 reasoning，不得统一用默认值",
]


def config_path() -> Path:
    """发版时由 Node 写入 <dataDir>/pipeline.json，并通过 WORKBENCH_CONFIG 指定。"""
    override = os.environ.get("WORKBENCH_CONFIG")
    return Path(override) if override else CONFIG_PATH


def load_config() -> dict:
    path = config_path()
    if not path.is_file():
        sys.exit(f"ERROR: 找不到配置文件 {path}（可用 WORKBENCH_CONFIG 指定）")
    data = json.loads(path.read_text(encoding="utf-8"))
    required = ("PYTHON", "NODE", "STORY_LONG_WRITE", "QIMAO_PLATFORM_DIR",
                "STORYCTL", "TRACKING_COMMIT", "CHECK_OUTLINE", "GATE_RUNNER")
    missing = [key for key in required if not data.get(key)]
    if missing:
        sys.exit(f"ERROR: {path} 缺少配置键：{', '.join(missing)}")
    return data


CFG = load_config()
PYTHON = CFG["PYTHON"]
NODE_BIN = CFG.get("NODE", "")


def _genre_bounds_text(st: dict, plats: dict, name: str) -> str:
    """把本书 genre 的 p05-p95 区间格式化成 prompt 文字。

    为什么要有：N12 的「生死线」此前写死七猫年代文数字
    （因果 1.0-6.0 / 动作 <=41 / 段 33-54 / 字数 >=2000），
    而纵横都市实测是因果 0.05-7.49 / 动作 12.83-46.53 / 段 24.79-74.78 / 中位 1925 字。
    writer 冲七猫的目标、闸门按纵横查，必然对不上。
    """
    genre = (st or {}).get("genre") or ""
    gb = ((plats.get(name) or {}).get("GENRE_BASE")) or ""
    try:
        doc = json.loads(Path(gb).read_text(encoding="utf-8")) if gb else {}
    except Exception:
        doc = {}
    blk = ((doc.get("baselines") or {}).get(genre)) or {}
    if not blk:
        return "  （未取到题材基准，按 N13 闸门实测反馈调整）"
    labels = [("visible_chars", "单章字数"),
              ("paragraphs_per_1000", "段/千字"),
              ("sent_len_median", "句长中位"),
              ("dialog_ratio", "对话占比"),
              ("causal_per_1000", "因果连接/千字"),
              ("narration_action_density", "叙述动作词/千字"),
              ("question_per_1000", "问句/千字")]
    out = []
    for k, cn in labels:
        v = blk.get(k)
        if isinstance(v, list) and len(v) == 2:
            out.append(f"  \u00b7 {cn} **{v[0]}\u2013{v[1]}**")
    if not out:
        return "  （题材基准缺字段）"
    return f"（{name} / {genre}，p05\u2013p95 实测）\n" + "\n".join(out)


def render_prompt(template: str, book: Path, st: dict | None = None) -> str:
    """渲染 prompt 模板里的路径占位符。

    节点表只存模板（与具体书无关）；{QIMAO} / {STORY_LONG_WRITE} / {BOOK}
    在 next 输出时才替换成真实绝对路径——换一本书跑，同一份节点表不用改。

    **{QIMAO} 按书所属平台解析**（2026-10-25 修）：
    此前无论什么书都替换成七猫目录，导致纵横书读七猫的判据文档、跑七猫的闸门。
    {PLATFORM} 给平台名（用于文案里的「七猫/纵横」），{PLATFORM_DIR} 同 {QIMAO}。
    """
    st = st or {}
    name = st.get("platform") or "qimao"
    plats = CFG.get("PLATFORMS") or {}
    pdir = (plats.get(name) or {}).get("DIR") or CFG["QIMAO_PLATFORM_DIR"]
    label = {"qimao": "七猫", "zongheng": "纵横"}.get(name, name)
    # 归一成 / 分隔，避免 "F:////小说////platforms/zongheng" 这类混合斜杠
    pdir = str(pdir).replace("\\", "/")
    bounds = _genre_bounds_text(st, plats, name)
    # **目录文件与章数按 max_chapters 填**（2026-11-29 加）。
    #
    # 此前 N09d 的 prompt 硬编码「产出 目录_前12章.md / 生成 12 章」，
    # 而 `_outline_ref` 也无卷计划时读「目录_前12章.md 第 n 行」。
    # `--max-chapters 20` 时 C13.N09 让 writer 读第 13 行——**该文件只有 12 行**。
    #
    # 现在两处都按 max_chapters 算，且共用 `_outline_file_name` 的规则。
    # `_outline_file_name` 在模块级导入；**不要在调用时捕获导入失败并回退
    # 到「目录_前12章」**——那会把本次修掉的断链静默复活。
    _outline_file = _outline_file_name(st)
    try:
        _mc = int((st or {}).get("max_chapters") or 12)
    except (TypeError, ValueError):
        _mc = 12
    _outline_chapters = max(12, _mc)
    return (template
            .replace("{QIMAO}", pdir)
            .replace("{PLATFORM_DIR}", pdir)
            .replace("{PLATFORM}", label)
            .replace("{OUTLINE_FILE}", _outline_file)
            .replace("{OUTLINE_CHAPTERS}", str(_outline_chapters))
            .replace("{GENRE_BOUNDS}", bounds)
            .replace("{ONE_LINE}", _one_line_text(st))
            .replace("{STORY_LONG_WRITE}", CFG["STORY_LONG_WRITE"])
            .replace("{SKILL}", str(SKILL_DIR))
            .replace("{BOOK}", str(book).replace("\\", "/")))


def _one_line_text(st: dict) -> str:
    """把作者的一句话卖点渲染成 prompt 里的一句话。

    为什么要有：开书表单收了这个字段，但此前 Python 侧没有任何消费者——
    字段存了等于没存。这里给它一个真实出口（N05 设定），并明确「冲突时以
    选题报告为准」，避免一句话卖点和已通过的选题结论打架时没人裁决。
    """
    value = (st or {}).get("one_line")
    if not value:
        return "（作者没填一句话卖点，按选题报告的结论自行确定题材定位。）"
    return (f"作者的一句话卖点：「{value}」。题材定位与角色动机都要能对上这句话；"
            "若与选题报告冲突，以选题报告为准，并在回执里说明冲突点。")


def _genre_bounds_text(st: dict, plats: dict, name: str) -> str:
    """把本书 genre 的 p05-p95 区间格式化成 prompt 文字。

    为什么要有：N12 的「生死线」此前写死七猫年代文数字
    （因果 1.0-6.0 / 动作 <=41 / 段 33-54 / 字数 >=2000），
    而纵横都市实测是因果 0.05-7.49 / 动作 12.83-46.53 / 段 24.79-74.78 / 中位 1925 字。
    writer 冲七猫的目标、闸门按纵横查，必然对不上。
    """
    genre = (st or {}).get("genre") or ""
    gb = ((plats.get(name) or {}).get("GENRE_BASE")) or ""
    try:
        doc = json.loads(Path(gb).read_text(encoding="utf-8")) if gb else {}
    except Exception:
        doc = {}
    blk = ((doc.get("baselines") or {}).get(genre)) or {}
    if not blk:
        return "  （未取到题材基准，按 N13 闸门实测反馈调整）"
    # **三个指标要从 `organization_metrics` 回退取**（2026-11-29 修）。
    #
    # `baselines.<genre>` 只有 `paragraphs_per_1000` / `sent_len_median` /
    # `dialog_ratio` 三项；而 `causal_per_1000` / `narration_action_density` /
    # `question_per_1000` 在 `organization_metrics.<genre>` 里
    # （键名也不同：`action_density` vs `narration_action_density`）。
    #
    # 实测渲染结果只有 3 行，而 `references/writing-contract.md` 的
    # 「零、目标值」表要求 **5 项**（含因果 1.0–6.0、动作 ≤41/54、问句 2.0–11.7）。
    #
    # **契约要求的指标没进 prompt**——writer 看不到，自然不会遵守。
    # 第 94 节的教训在这里第二次应验：「契约里没写的约束，AI 一定不会遵守」，
    # 而这次是「写了但没传到 prompt」。
    _om = ((doc.get("organization_metrics") or {}).get(genre)) or {}
    _OM_KEYS = {
        "causal_per_1000": "causal_per_1000",
        "narration_action_density": "action_density",
        "question_per_1000": "question_per_1000",
    }
    merged = dict(blk)
    for dst, src in _OM_KEYS.items():
        if not isinstance(merged.get(dst), list) and isinstance(_om.get(src), list):
            merged[dst] = _om[src]
    labels = [("visible_chars", "单章字数"),
              ("paragraphs_per_1000", "段/千字"),
              ("sent_len_median", "句长中位"),
              ("dialog_ratio", "对话占比"),
              ("causal_per_1000", "因果连接/千字"),
              ("narration_action_density", "叙述动作词/千字"),
              ("question_per_1000", "问句/千字")]
    out = []
    for k, cn in labels:
        v = merged.get(k)
        if isinstance(v, list) and len(v) == 2:
            out.append(f"  · {cn} **{v[0]}–{v[1]}**")
    if not out:
        return "  （题材基准缺字段）"
    return f"（{name} / {genre}，p05–p95 实测）\n" + "\n".join(out)


def utf8_env() -> dict:
    """暗坑7：Windows 下 Python 默认 stdio 用 GBK，遇中文必崩。"""
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# ─── 状态读写 ─────────────────────────────────────────────────────────────────

def state_path(book: Path) -> Path:
    return book / STATE_REL


def load_state(book: Path) -> dict:
    p = state_path(book)
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"ERROR: state.json 损坏：{e}")


def save_state(book: Path, st: dict, reason: str = "自动检查点") -> None:
    p = state_path(book)
    p.parent.mkdir(parents=True, exist_ok=True)
    # 旧版把令牌写在 state 里；现在令牌在 _pipeline/.step_token，落盘时清掉残留字段
    st.pop("step_token", None)
    st.pop("step_token_node", None)
    _atomic_write(p, json.dumps(st, ensure_ascii=False, indent=1) + "\n")
    # state 与 relay 是同一检查点：runtime 随后耗尽预算或进程中断，
    # 下次启动也能读到最新 cursor / last node。_write_relay 不回写 state，避免递归。
    try:
        _write_relay(book, st, reason)
    except Exception as exc:
        # relay 属于恢复提示，不允许它的 IO 错误破坏主状态提交。
        st["relay_write_error"] = str(exc)[:300]
        _atomic_write(p, json.dumps(st, ensure_ascii=False, indent=1) + "\n")


def _atomic_write(p: Path, text: str) -> None:
    """原子写：临时文件 + replace，避免中断写出半截文件（C 级：manifest/relay 同理）。"""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(p)


def write_workbench_manifest(book: Path) -> None:
    """给 Dashboard 留一份可执行路径清单：它不读 config.json，只认这本书的清单。"""
    st = load_state(book)
    platform = st.get("platform") or "qimao"
    platform_cfg = (CFG.get("PLATFORMS") or {}).get(platform) or {}
    manifest = {
        "schema_version": 1,
        "python": CFG["PYTHON"],
        "autopilot": str(HERE / "autopilot.py"),
        "gate_runner": CFG.get("GATE_RUNNER", ""),
        "platform": platform_cfg.get("DIR") or CFG.get("QIMAO_PLATFORM_DIR", ""),
    }
    p = book / "_pipeline" / "workbench.json"
    if p.is_file():
        try:
            if json.loads(p.read_text(encoding="utf-8")) == manifest:
                return
        except json.JSONDecodeError:
            pass
    _atomic_write(p, json.dumps(manifest, ensure_ascii=False, indent=1) + "\n")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def norm_cjk(s: str) -> str:
    """暗坑6：原文引用归一化——只留中英文字符与数字，避免标点差异误杀。"""
    return re.sub(r"[^\u4e00-\u9fa5a-zA-Z0-9]", "", s)


# ─── 令牌 ─────────────────────────────────────────────────────────────────────
# 令牌与 state.json 分离：安全审查（adversarial-review A1）实证，subagent 读
# state.json 即可拿到明文令牌并越权 done。令牌改存 _pipeline/.step_token 独立
# 文件，state.json 不再含任何令牌字段。

def new_token() -> str:
    return secrets.token_hex(TOKEN_HEX_LEN // 2)


def token_path(book: Path) -> Path:
    return book / "_pipeline" / ".step_token"


def write_token(book: Path, token: str, node: str) -> None:
    p = token_path(book)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{time.time_ns()}.tmp")
    tmp.write_text(json.dumps({"token": token, "node": node, "issued_at": now()},
                              ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def read_token(book: Path) -> dict:
    p = token_path(book)
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def clear_token(book: Path) -> None:
    try:
        token_path(book).unlink()
    except FileNotFoundError:
        pass


def token_ok(book: Path, node: str, token: str) -> bool:
    held = read_token(book)
    return bool(token) and held.get("token") == token and held.get("node") == node


NEXT_LOCK_TTL = 600


def acquire_next_lock(book: Path) -> Path | None:
    """跨驱动互斥：UI 与对话编排者同时 next 时只放行一个。"""
    path = book / "_pipeline" / ".next.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return path
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age <= NEXT_LOCK_TTL:
                return None
            try:
                path.unlink()
            except FileNotFoundError:
                pass
    return None


def release_next_lock(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


# ─── 节点表（PART 3 填充） ────────────────────────────────────────────────────

from pipeline_spec import (          # noqa: E402
    GLOBAL_NODES, chapter_nodes, volume_nodes, next_cursor, first_cursor, milestones, vol_of, span, vol_size,
    judgment_policy, _outline_file_name,
)

# ─── 内联脚本执行（PART 2 填充） ──────────────────────────────────────────────

from inline_runner import (          # noqa: E402
    run_node_script, verify_quote, chapter_has_blocking, append_chapter_findings,
    snapshot_chapter, snapshot_body, extract_json,
    record_snapshot_manifest, restore_best_snapshot,
)
from pipeline_spec import body_files, body_files_in  # noqa: E402  (正文文件判定的单一事实源)


# ─── 子命令 ───────────────────────────────────────────────────────────────────

def _scaffold_book_files(book: Path) -> list[str]:
    """新书开箱即具备「检测能力」所需的基准文件（2026-11-19 加）。

    **为什么要有**：四轮红队挖出 28 项 B 级缺陷，其中「日期网断裂」占 8+ 项，
    而它**可自动检出**——前提是书里有两样东西：
      1. `追踪/时间线/日链.md`：把每章钉到绝对日 + 逐字锚句（校验基准）
      2. `追踪/复沓锚句.md`：登记**刻意**的跨章呼应（白名单）
    此前这两样只在被调试过的书里手工长出来——**新书一开就没有**，
    于是这些检测对新书全部失效（冷启动实测：日链检测静默返回 0 条）。

    修法：init 时生成骨架模板。模板里日链表是空的（等正文写出来再填），
    但**校验器立刻生效**——一旦填了锚句，改日期就会被检出。
    """
    made: list[str] = []
    daychain = book / "追踪" / "时间线" / "日链.md"
    if not daychain.exists():
        daychain.parent.mkdir(parents=True, exist_ok=True)
        daychain.write_text(
            "# 日链（绝对日锚）\n\n"
            "> **怎么用**：正文每写完一章，就在下表补一行——\n"
            "> `| 章 | 绝对日 | 该章锚句（逐字） | 该章发生了什么 |`\n"
            ">\n"
            "> 锚句必须是**正文里的原句**（12 字以上，能唯一标定这一天的位置）。\n"
            "> 校验脚本会逐条核对；任何一条被改写而没同步本表 → 报 fail。\n"
            ">\n"
            "> **为什么必须有**：2026-11-18 四轮红队挖出 28 项缺陷，其中「日期网断裂」\n"
            "> 占 8+ 项——同一份单据的落款日在相隔数天的两章里都叫「前天」；\n"
            "> 封条贴于「事故前一天」而实际是「事故后一天」；签字权 4 天前才拿到却写成\n"
            "> 「这两年」。这些**全部可计算**，前提是每章钉到一个绝对日。\n\n"
            "## 日链\n\n"
            "| 章 | 绝对日 | 该章锚句（逐字） | 该章发生了什么 |\n"
            "|---|---|---|---|\n\n"
            "## 绝对参照点（不可改）\n\n"
            "| 绝对日 | 事件 | 依据 |\n"
            "|---|---|---|\n"
            "| （待填） | | |\n\n"
            "## 校验脚本\n\n"
            "```\n"
            "python -X utf8 \"F:\\\\小说\\\\platforms\\\\_core\\\\tools\\\\daychain_check.py\" "
            f"--book \"{book}\"\n```\n",
            encoding="utf-8")
        made.append("追踪/时间线/日链.md")
    anchors = book / "追踪" / "复沓锚句.md"
    if not anchors.exists():
        anchors.write_text(
            "# 复沓锚句登记\n\n"
            "> **复沓锚句**是**刻意**的跨章呼应——同一句话（或同一动作）在不同章出现，\n"
            "> 第二次有升级、回响或对照。这类重复是手法，不是缺陷。\n"
            ">\n"
            "> 跨章逐字重复检测会读本文件，命中白名单的片段不报为缺陷。\n"
            ">\n"
            "> **登记标准**：① 细纲「复沓锚句」明确指定；② 同一技术动作的必然重复\n"
            "> （同一故障现象两次出现，且第二次有升级）；③ 跨章照应同一句台词。\n"
            ">\n"
            "> **不登记**：纯粹的无意识复制（同一段落两次出现且第二次无升级）——那是缺陷。\n\n"
            "## 锚句\n\n"
            "- （待填）\n\n"
            "## 相对日锚句\n\n"
            "> 同一件事在不同章用**不同措辞**表达同一个相对日时，字面可能相同但语义\n"
            "> 不冲突。相对日互斥检测只比字面，会误报——这类锚句登记在这里，检查时跳过。\n\n"
            "- （待填）\n\n"
            "## 登记规范\n\n"
            "新增锚句时写清：① 引文（逐字）；② 出现在哪几章；③ 为什么是刻意的。\n",
            encoding="utf-8")
        made.append("追踪/复沓锚句.md")
    return made


def cmd_init(a) -> int:
    book = Path(a.book).resolve()
    if load_state(book):
        print(json.dumps({"error": "already_initialized",
                          "hint": "用 resume 续跑，或删除 _pipeline/ 后重来"}, ensure_ascii=False))
        return 2
    # genre 必须在 init 时就校验（2026-11-15 修）：
    # genre 决定 N11 上下文组装时的题材基准区间，而 inline_runner.genre_baseline()
    # 对「平台白名单里没有的 genre」是**硬报错**。此前 init 不校验，坏 genre 能一路
    # 跑到 C1.N11 才炸（RuntimeError: GENRE_BASELINE_MISSING），此时设定、卷纲、
    # 细纲都已产出，只能靠手改 state.json 补救——正是铁律禁止的动作。
    platform = getattr(a, "platform", None) or "qimao"
    allowed = ((CFG.get("PLATFORMS") or {}).get(platform) or {}).get("GENRES") or []
    if allowed and a.genre not in allowed:
        print(json.dumps({"error": "unknown_genre", "genre": a.genre,
                          "platform": platform, "allowed": allowed,
                          "hint": f"用 set-genre 子命令改成白名单内的题材，或删掉 _pipeline/ 重新 init"},
                         ensure_ascii=False))
        return 2
    template_id = getattr(a, "template", "") or ""
    tmpl_data = None
    _tmpl_warn = None          # 模板填充留痕（2026-11-30 加）
    if template_id:
        tmpl_paths = [
            Path(CFG.get("QIMAO_TEMPLATES_DIR") or r"F:\小说\platforms\qimao\templates") / f"{template_id}.json",
            Path(__file__).resolve().parent.parent / "templates" / f"{template_id}.json",
        ]
        for tp in tmpl_paths:
            if tp.is_file():
                try:
                    tmpl_data = json.loads(tp.read_text(encoding="utf-8"))
                    break
                except Exception:
                    pass
        if tmpl_data:
            # **模板填充必须留痕**（2026-11-30 修）。
            #
            # 旧实现静默把模板的 `one_line` / `recommended_titles[0]` 填进 state，
            # 于是**两本不同的书会得到完全相同的书名与卖点**（实测）：
            #
            #   书1: book='重回七九：抢我顶职名额，反手掀翻全厂假账'
            #   书2: book='重回七九：抢我顶职名额，反手掀翻全厂假账'
            #
            # 而 `book` 会一路进入：申报单标题、邮件主题、docx 文件名、
            # 卷纲/细纲的引用……**整条链都在用一个作者没选过的书名**。
            #
            # 填是合理的（模板带卖点是它的价值），但**不提示就等于默认它被接受**。
            _filled = []
            if not getattr(a, "one_line", None) and tmpl_data.get("one_line"):
                a.one_line = tmpl_data["one_line"]
                _filled.append("one_line（一句话卖点）")
            if not getattr(a, "title", None) and tmpl_data.get("recommended_titles"):
                a.title = tmpl_data["recommended_titles"][0]
                _filled.append(f"title（书名 → {a.title}）")
            if _filled:
                _tmpl_warn = (
                    f"以下字段来自模板 `{template_id}` 的默认值，**不是你的选择**："
                    f"{'；'.join(_filled)}。"
                    f"它们是示例作品的设定，与你的书可能不符——"
                    f"请在 N03 选题阶段按本书实际内容改写（`大纲/_商业策划方案.md` "
                    f"里有模板的 4 个书名候选供参考）。"
                    f"若不改，申报单标题 / 邮件主题 / docx 文件名都会沿用它。")

    for sub in ("正文", "大纲", "设定", "追踪", "投稿包", "_pipeline"):
        (book / sub).mkdir(parents=True, exist_ok=True)
    _scaffold_book_files(book)

    if tmpl_data:
        plan_file = book / "大纲" / "_商业策划方案.md"
        plan_content = [
            f"# 商业策划方案（{tmpl_data.get('name', template_id)}）",
            f"- 题材：{tmpl_data.get('genre', a.genre)}",
            f"- 一句话主线：{tmpl_data.get('one_line', '')}",
            "\n## 吸量书名候选：",
            "\n".join(f"{i}. 《{t}》" for i, t in enumerate(tmpl_data.get("recommended_titles", []), 1)),
            "\n## 核心爽点与压迫设定：",
            f"- 开篇受辱压迫：{tmpl_data.get('core_hooks', {}).get('opening_injustice', '')}",
            f"- 金手指机制：{tmpl_data.get('core_hooks', {}).get('gold_finger', '')}",
            f"- 首次反杀兑现：{tmpl_data.get('core_hooks', {}).get('immediate_catharsis', '')}",
            "\n## 黄金三章生死节拍：",
        ]
        for ch_key, ch_val in (tmpl_data.get("golden_three_chapters") or {}).items():
            plan_content.append(f"### {ch_key}：{ch_val.get('title', '')}")
            for k, v in ch_val.items():
                if k != "title":
                    plan_content.append(f"- {k}: {v}")
        plan_file.write_text("\n".join(plan_content) + "\n", encoding="utf-8")

    # **模板题材与命令行题材冲突时，以模板为准并警告**（2026-11-29 修）。
    #
    # 旧实现两处各用各的：
    #   · 策划方案写 `tmpl_data.get('genre', a.genre)`（模板的）
    #   · state.json 写 `a.genre`（命令行的）
    # 于是 `--genre niandai --template xuanhuan_supreme_invincible` 会得到
    # **策划方案说玄幻、state 说年代**——而 N03 的 prompt 读 state，
    # 整条链按「与年代题材基准兼容性」去评一本玄幻书。
    #
    # 模板比命令行更具体（它自带 core_hooks / 节拍 / 书名候选），
    # 所以冲突时**以模板为准**，并明确告警让人知道。
    _tpl_genre = (tmpl_data or {}).get("genre") if tmpl_data else None
    _genre_warn = None
    if _tpl_genre and _tpl_genre != a.genre:
        # **模板 genre 必须落在平台白名单内**（2026-11-29 二次修）。
        #
        # 第一版直接 `a.genre = _tpl_genre`，但七猫白名单只有
        # `shuangwen` / `niandai`——而模板里有 `dushi` / `xuanhuan`。
        # 实测 `--template xuanhuan_supreme_invincible` 会让 init
        # 报 `unknown_genre` **直接失败**。
        #
        # 现在：模板 genre 在白名单内才跟随；不在则**映射到最接近的**，
        # 并说明映射理由。模板的具体设定（core_hooks / 节拍 / 书名候选）
        # 仍然全部生效——genre 只是给闸门选基准用的标签。
        try:
            from inline_runner import platform_cfg as _pcfg
            _allowed = list((_pcfg({"platform": platform}).get("GENRES") or []))
        except Exception:
            _allowed = []
        _GENRE_FALLBACK = {
            # 模板题材 → 白名单题材。依据：爽文模板（打脸/逆袭/系统）
            # 走 shuangwen 基准；年代/厂区/军婚走 niandai。
            "dushi": "shuangwen",
            "xuanhuan": "shuangwen",
            "xuanyi": "shuangwen",
            "yanqing": "shuangwen",
            "niandai": "niandai",
            "shuangwen": "shuangwen",
        }
        if not _allowed or _tpl_genre in _allowed:
            _target_genre = _tpl_genre
        else:
            _target_genre = _GENRE_FALLBACK.get(_tpl_genre, _allowed[0])
        _genre_warn = (f"题材冲突：命令行 --genre {a.genre!r} 与模板自带 "
                       f"{_tpl_genre!r} 不一致。已按模板开书，"
                       f"state.genre 设为 {_target_genre!r}"
                       + (f"（模板题材 {_tpl_genre!r} 不在平台白名单 {_allowed}，"
                          f"按最接近项映射；模板自带节拍与书名候选仍全部生效）"
                          if _target_genre != _tpl_genre else "")
                       + f"。若要按 {a.genre!r} 写，请不指定 --template。")
        a.genre = _target_genre

    # **字数与章数的配比必须能完成**（2026-11-29 修）。
    #
    # 旧实现完全不管这两个参数的关系。实测 6 种配比**全部 OK 且无警告**，
    # 其中三种根本无法完成：
    #
    # | target/max | 每章需 | 问题 |
    # |---|---|---|
    # | 20000/12 | 1667 | **低于单章下限 2000** → 12 章必然不足 2 万 |
    # | 40000/12 | 3333 | **超单章上限 2600** → 12 章最多 31200 |
    # | 20000/24 | 833 | 严重不足 |
    # | 20000/6  | 3333 | 超上限 |
    #
    # 后果：整本书**写到最后一章才发现凑不够字数**，白烧 12 章 × 多轮 LLM。
    # 而 `n >= max_chapters` 就直接跳 N17（章数上限是硬约束），
    # 字数不足只能等 N21 体检报「不可投」——那时已经烧完了。
    #
    # 这里在 init 就拦住：`max_chapters × 单章下限` 必须够 `target_words`，
    # 且 `max_chapters × 单章上限` 不该大幅超出（说明章数设少了）。
    try:
        from pipeline_spec import (CHAPTER_BODY_MIN_WORDS as _MINW,
                                   CHAPTER_BODY_MAX_CHARS as _MAXW)
    except Exception:
        _MINW, _MAXW = 2000, 2600
    _tw, _mc = int(a.target_words), int(a.max_chapters)
    _need_ch = -(-_tw // _MINW)          # 向上取整
    # **`target_words <= 0` 要先拦**（2026-11-30 修）。
    #
    # 顺序问题：`infeasible_plan` 在 L673，`bad_target_words` 原本在 L743。
    # 于是 `--target-words 0` 先撞上 `infeasible_plan`，报的是
    # 「配比无法完成：N 章的可达区间是 …，目标 0 字不在此区间内」——
    # 而真正的病因是**目标值本身非法**。
    #
    # **更具体的错误要先报。** 「0 不是正数」比「0 不在区间里」更直接。
    if _tw <= 0:
        print(json.dumps({
            "error": "bad_target_words",
            "target_words": _tw,
            "message": (f"--target-words 必须为正（收到 {_tw}）。"
                        f"它是**终止条件** `words_total >= target_words` 的右值，"
                        f"取 0 或负数会让第 1 章就判定「已达字数」跳去打包。"),
            "hint": "七猫内投最低 20000 字，建议 --target-words 20000~40000",
        }, ensure_ascii=False))
        return 2
    # **判据必须是区间，不是单边**（2026-11-30 修）。
    #
    # 旧判据 `_mc * _MINW < _tw` 只问「章数够不够撑住下限」，
    # 于是把**大量合法配比判成不可行**：
    #
    #   target  mc   下限和  上限和   真可行  旧判据
    #    22878  10   20000   26000    True   **False**   ← 磁盘上真书
    #    20940   9   18000   23400    True   **False**   ← 磁盘上真书
    #    20500  10   20000   26000    True   **False**   ← 磁盘上真书
    #    40000  18   36000   46800    True   **False**
    #     6600   3    6000    7800    True   **False**
    #
    # 可达区间是 `[mc × 下限, mc × 上限]`——只要 target 落在里面就可行。
    # 旧判据只检查了左端点，等于要求「target 必须 ≤ 下限和」，
    # 那会否掉几乎所有「每章略多于下限」的正常配比。
    #
    # **注意**：这正是第 84 节记过的「过严校验误伤正常值」，同一个字段。
    _lo, _hi = _mc * _MINW, _mc * _MAXW
    if not (_lo <= _tw <= _hi):
        print(json.dumps({
            "error": "infeasible_plan",
            "target_words": _tw, "max_chapters": _mc,
            "per_chapter_min": _MINW, "per_chapter_max": _MAXW,
            "reachable_range": [_lo, _hi],
            "message": (f"配比无法完成：{_mc} 章的可达区间是 "
                        f"{_lo}–{_hi} 字（每章 {_MINW}–{_MAXW}），"
                        f"目标 {_tw} 字不在此区间内。"
                        f"至少需要 {_need_ch} 章，"
                        f"或把目标改到 {_lo}–{_hi} 之间。"
                        f"（单章 {_MINW}–{_MAXW} 是闸门硬区间，写超/写短都会被 N12 打回）"),
            "hint": (f"建议：--max-chapters {_need_ch + 2}（留 2 章冗余）"
                     f" 或 --target-words {min(max(_tw, _lo), _hi)}"),
        }, ensure_ascii=False))
        return 2
    # **上限那道判据不加**（2026-11-29 想清楚后删掉）：
    #
    # 我最初还写了「`mc × 单章上限 < target × 0.9` 就拒绝」，理由是
    # 「章数太少写不到目标」。但那条会误伤合法配比：
    #   · 40000/18：18 × 2600 = 46800 ≥ 40000，本来可行
    #   · 22878/10：10 × 2600 = 26000 ≥ 22878，本来可行
    #
    # 而且「章数偏少」不导致**不可完成**——只要 `mc × 下限 ≥ target`，
    # 每章写在区间内就能达标。真写不到时 N21 体检会报「不可投」，
    # 那是**正确的结果**，不该在 init 就拒绝。
    #
    # 只拦「数学上不可能」的配比，不拦「偏紧但可行」的。

    # **vol_size 必须是正整数或 0**（2026-11-29 修）。
    #
    # 旧实现把 `--vol-size` 原样存进 plan。实测 `--vol-size -1`：
    #
    #     vol_size(st) = -1
    #     vol_of(st, 5) = -3          ← 负卷号
    #     span(st, 1) = (1, -1)       ← 结束章 < 起始章
    #
    # `next` 在 N03 时还看不出问题（还没进卷级节点），但一到 `V{v}.N07`
    # 就会用负卷号拼路径、算出空区间。**越晚发现越贵**。
    #
    # 同时提醒极端值：`vol_size=1` 会让 24 章的书产生 24 个卷，
    # 每卷都要走 V{v}.N07/N08/N09d/N17/N18/N19/N20 一整套——
    # 不是错误，但代价远超预期，值得警告。
    _vs_raw = int(getattr(a, "vol_size", 0) or 0)
    if _vs_raw < 0:
        print(json.dumps({
            "error": "bad_vol_size",
            "vol_size": _vs_raw,
            "message": (f"--vol-size 不能为负（收到 {_vs_raw}）。"
                        f"0 表示不分卷，正整数表示每卷章数。"),
            "hint": f"建议 --vol-size {max(6, int(a.max_chapters) // 2)}"
                    f"（12 章书分 2 卷是常见配比）",
        }, ensure_ascii=False))
        return 2
    _vol_warn = None
    if _vs_raw > 0:
        _nvol = -(-int(a.max_chapters) // _vs_raw)
        if _nvol >= max(8, int(a.max_chapters) // 2):
            _vol_warn = (f"卷数偏多：{a.max_chapters} 章 ÷ 每卷 {_vs_raw} 章 = "
                         f"**{_nvol} 卷**，每卷都要走一遍卷纲/合成/扫描/终审，"
                         f"LLM 轮次约为单卷的 {_nvol} 倍。"
                         f"除非确实需要，建议 --vol-size 取 "
                         f"{max(6, int(a.max_chapters) // 2)} 左右。")

    # **target_words / vol_llm_cap 必须是正数**（2026-11-29 修）。
    #
    # 实测两个问题：
    #   · `--vol-llm-cap -1` → 存进 plan。实测 `next` 返回 **node=None**
    #     （预算为负时被当成"已耗尽"，静默不推进）。
    #   · `--vol-llm-cap 0` → 被 `or 80` 兜住了，实际是 80，但不该靠兜底。
    # （`--target-words <= 0` 的检查已上移到 `infeasible_plan` 之前，
    #   那里报 `bad_target_words`——更具体的错误要先报。）
    _cap_raw = int(getattr(a, "vol_llm_cap", 0) or 0)
    if _cap_raw < 0:
        print(json.dumps({
            "error": "bad_vol_llm_cap",
            "vol_llm_cap": _cap_raw,
            "message": (f"--vol-llm-cap 不能为负（收到 {_cap_raw}）。"
                        f"负数会让卷预算被当成「已耗尽」，next 静默返回空节点。"),
            "hint": "默认 80（约够 22 章），一般不用改",
        }, ensure_ascii=False))
        return 2

    # **platform 必须是已知平台**（2026-11-29 修）。
    #
    # 实测 `--platform nonexistent`：init rc=0 存进 state，
    # 然后 `next` rc=1 **且不输出错误信息**——完全不知道为什么失败。
    #
    # **白名单不能从 CFG["PLATFORMS"] 取**：假 config 下它只有 `qimao`，
    # 会误拒真环境下合法的 `zongheng`（第 84 节教训：过严的校验误伤正常值）。
    # 用固定的已知平台名，与 `render_prompt` 里 `{"qimao": "七猫", "zongheng": "纵横"}`
    # 的映射保持一致。
    _KNOWN_PLATFORMS = ("qimao", "zongheng")
    if platform not in _KNOWN_PLATFORMS:
        print(json.dumps({
            "error": "unknown_platform",
            "platform": platform,
            "allowed": list(_KNOWN_PLATFORMS),
            "message": (f"未知平台 {platform!r}。"
                        f"可用：{list(_KNOWN_PLATFORMS)}。"
                        f"（空字符串会默认 qimao，但显式给错名字必须报错——"
                        f"否则 next 会 rc=1 且不说明原因）"),
        }, ensure_ascii=False))
        return 2

    st = {
        "schema_version": 2,
        "book": a.title or book.name,
        "genre": a.genre,
        "template": template_id if tmpl_data else None,
        "target_words": int(a.target_words),
        "max_chapters": int(a.max_chapters),
        # 平台与卷计划：老书没有这两个键，代码里一律用 .get() 回落（七猫兼容）
        "platform": platform,
        "plan": ({"vol_size": int(a.vol_size), "vol_llm_cap": int(getattr(a, "vol_llm_cap", 0) or 80)} if getattr(a, "vol_size", 0) else None),
        # 作者原话，N05 通过 {ONE_LINE} 拿到；空字符串一律存 null，避免 prompt 里
        # 出现「卖点：」后面什么都没有
        "one_line": (getattr(a, "one_line", "") or "").strip() or None,
        "uncontrollable": [],
        "created_at": now(),
        "current_chapter": 0,
        "chapters_committed": 0,
        "words_total": 0,
        "cursor": first_cursor(),
        "nodes": {},
        "budget": {},
        "fix_rounds": {},
        "global_fix_rounds": {},
        "n20_rounds": 0,
        "degraded_volumes": [],
        "volume_advisories": {},
        "decisions_taken": [],
        "pending_questions": [],
        "blocked_reason": None,
        "relay_count": 0,
        "run_started_at": now(),
    }
    save_state(book, st)
    write_workbench_manifest(book)
    _out = {"ok": True, "book": st["book"], "genre": st.get("genre"),
            "cursor": st["cursor"], "nodes_total": len(GLOBAL_NODES)}
    if _genre_warn:
        _out["warning"] = _genre_warn
    if _vol_warn:
        _out["warning"] = ((_out.get("warning") or "") + " / " + _vol_warn).lstrip(" /")
    if _tmpl_warn:
        _out["warning"] = ((_out.get("warning") or "") + " / " + _tmpl_warn).lstrip(" /")
    print(json.dumps(_out, ensure_ascii=False))
    return 0


def cmd_set_genre(a) -> int:
    """修正已开书的题材（2026-11-15 新增）。

    **为什么要有**：init 曾不校验 genre，坏 genre（如 urban 不在七猫白名单
    shuangwen/niandai 内）会一路跑到 C1.N11 才以 GENRE_BASELINE_MISSING 硬报错，
    此时设定/卷纲/细纲已产出，唯一补救是手改 state.json——违反「不许手改 state」
    铁律。本命令提供受控的修正入口：只改 genre 一个字段，校验白名单，留痕。
    """
    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False))
        return 2
    platform = st.get("platform") or "qimao"
    allowed = ((CFG.get("PLATFORMS") or {}).get(platform) or {}).get("GENRES") or []
    if allowed and a.genre not in allowed:
        print(json.dumps({"error": "unknown_genre", "genre": a.genre,
                          "platform": platform, "allowed": allowed},
                         ensure_ascii=False))
        return 2
    old = st.get("genre")
    if old == a.genre:
        print(json.dumps({"ok": True, "changed": False, "genre": a.genre},
                         ensure_ascii=False))
        return 0
    st["genre"] = a.genre
    st.setdefault("decisions_taken", []).append({
        "at_node": st.get("cursor") or "set-genre",
        "issue": f"genre {old!r} 不在平台 {platform} 白名单 {allowed} 内",
        "applied_rule": f"set-genre 修正为 {a.genre!r}",
    })
    save_state(book, st, f"set-genre：{old} → {a.genre}")
    print(json.dumps({"ok": True, "changed": True, "old": old, "genre": a.genre},
                     ensure_ascii=False))
    return 0


def _heal_from_tracking(book: Path, st: dict, apply: bool = True) -> list[str]:
    """以 追踪/_tracking-state.json 为账本，修正 state.json 里的派生字段。

    **为什么要有**：words_total 和 chapters_committed 都是 tracking 账本的派生值，
    但写回 state 的路径不止一条（N16 封板、崩溃窗口重跑、人工 resume）。
    端到端实跑时出现过「封板 1 章但 words_total=0」——状态漂移后
    字数检查、卷预算、里程碑判定全部失真。

    账本是真值，state 是缓存。这里单向以账本覆盖，并返回修正说明。
    """
    notes: list[str] = []
    try:
        tk = json.loads((book / "追踪" / "_tracking-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return notes
    if not isinstance(tk, dict):
        return notes

    records = tk.get("wordcount_records") or {}
    expected_words = sum(int(v.get("actual") or 0) for v in records.values()
                         if isinstance(v, dict))
    if expected_words != int(st.get("words_total") or 0):
        notes.append(f"words_total {st.get('words_total')} → {expected_words}")
        st["words_total"] = expected_words

    try:
        last = int(tk.get("last_committed_chapter") or 0)
    except (TypeError, ValueError):
        last = 0
    # **超前也要修正**（2026-11-30 修）。
    #
    # 旧实现只处理 `last > chapters_committed`（账本领先）。但反向也可能发生：
    # 手工改过 state、或某个分支提前写了 chapters_committed。
    # 实测把 `chapters_committed` 设成 11（账本 9）→ 自愈返回**空 notes**，
    # state 仍是 11。而 `chapters_committed` 参与：
    #   · `n >= max_chapters` 的终止判定（会提前跳 N17）
    #   · 卷内进度 / 里程碑
    #   · `next_cursor` 的章号推进
    #
    # 账本是唯一事实源，**双向对齐**才叫对齐。
    _prev_committed = int(st.get("chapters_committed") or 0)
    if _prev_committed != last:
        notes.append(f"chapters_committed {_prev_committed} → {last}")
        st["chapters_committed"] = last
        # **不要动 current_chapter**：它是游标派生的（C{n} 节点用 current_chapter+1），
        # 由 next_cursor 推进。这里改它会让 C1.N14 解析成 C2.N14 而失效。
        # 2026-10-25 实测踩过：自愈把 current_chapter 从 0 改成 1，
        # cursor 仍是 C1.N14，cursor_spec 返回 None，next 直接报 done。

    # 游标落后于账本：第 n 章已经封板（账本有记录），游标却还在改它。
    # 这是崩溃/人工 resume 留下的悬空态，按账本往前推。
    # **例外**：N14 改写后的复检态（recheck_chapter 已置位）必须保留——那时
    # 账本里 last 仍是上一章，游标 C{n}.N13 是正常的「改完待复检」，前推会把
    # 平台闸门复检整段吞掉（python_contracts.test_n13_recheck_routes 回归）。
    cur = st.get("cursor") or ""
    m = re.match(r"C(\d+)\.", cur)
    if m and last >= 1 and st.get("recheck_chapter") is None:
        n = int(m.group(1))
        # **`n <= last` 不够**（2026-11-30 修）：最后一章封板后
        # `current_chapter` 已等于 `last`，游标仍停在 `C{last+1}.N09`
        # ——此时 `n = last+1 > last`，条件不成立，游标**永远不前进**。
        #
        # 实测：`max_chapters=9`、账本 9 章、游标 `C10.N09` →
        # 自愈返回空 notes，游标停在 C10.N09。而 C10 不存在（只有 9 章），
        # `cursor_spec` 会返回 None，`next` 直接报 done——
        # **全书终审（N17→N21）被整段跳过**。
        #
        # 正确判据：只要「游标指向的章已经封板」就该前推，
        # 即 `n <= last + 1`（`last+1` 是「下一章」，它还没开始写，
        # 但如果已经达 max_chapters 就该转 N17）。
        _at_end = last >= int(st.get("max_chapters") or 0)
        if n <= last or (n == last + 1 and _at_end):
            st["current_chapter"] = last
            if _at_end:
                st["cursor"] = ("N17" if not st.get("plan") else
                                 f"V{vol_of(st, last)}.N17")
            elif st.get("plan") and last % vol_size(st) == 0:
                st["cursor"] = f"V{vol_of(st, last)}.N17"
            else:
                st["cursor"] = f"C{last + 1}.N09"
            notes.append(f"游标 {cur} 落后于已封板第 {last} 章 → {st['cursor']}")

    # apply=False 供 dry-run 用：只算出「会改什么」，不动盘上的 state
    if notes and apply:
        save_state(book, st)
    return notes


_NODE_ID_RE = re.compile(r"^(?:N\d+[a-z]?|V\d+\.N\d+[a-z]?|C\d+\.N\d+)$")
_BOOK_SUBDIRS = ("正文", "大纲", "设定", "追踪", "投稿包", "_pipeline", ".story")


def cmd_tracking_fill(a) -> int:
    """以 tracking 账本校正 state 的派生字段，**不推进流水线**。

    为什么需要独立命令：`_heal_from_tracking` 只在 `next` 时执行，而投稿预检
    （preflight）和界面读的都是 state 里的 words_total / chapters_committed。
    漂移发生后、下一次运行之前，预检会拿错数字判断字数是否达标。
    实测：《顶职》正文 9 章 20,066 字，state 记 4 章 9,288 字——
    明明过了 2 万字，预检会报「还差」。

    默认 dry-run（只报会改什么），`--apply` 才落盘。
    保守边界：chapters_committed 只向上修（账本 > state 时才改），不因账本缺失而回退，
    避免把已封板进度改小。
    """
    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False))
        return 2
    keys = ("words_total", "chapters_committed", "current_chapter", "cursor")
    before = {k: st.get(k) for k in keys}
    apply = bool(getattr(a, "apply", False))
    if apply:
        notes = _heal_from_tracking(book, st, apply=True)
    else:
        # **dry-run 必须幂等，且绝不写盘**（2026-11-28 修）。
        # 旧实现 dry-run 对内存 st 算 notes 但不落盘，于是**每次**都算出同一批
        # notes（state 永远"落后"），`changed` 恒为 true——调用方无法用 changed
        # 判断"还需要不要修"。实测 `test_tracking_fill_dry_run_then_apply`
        # 期望第二次 changed=False，实际恒 true。
        # 修法：在**深拷贝**上用 apply=False 预演（_heal_from_tracking 在
        # apply=False 时只算 notes 不落盘），再用算出的差异判断 changed。
        # 注意**不能用 apply=True**：那会在内部 save_state，dry-run 就变成真写盘
        # （我第一版就是这么错的，被 test 当场抓住）。
        import copy as _copy
        probe = _copy.deepcopy(st)
        notes = _heal_from_tracking(book, probe, apply=False)
        st = probe          # after 报"如果落盘会变成什么"，与 apply 的结论一致
    after = {k: st.get(k) for k in keys}
    changed = any(before[k] != after[k] for k in keys)
    print(json.dumps({
        "ok": True,
        "applied": apply,
        "changed": changed,
        "notes": notes,
        "before": before,
        "after": after,
        "hint": None if apply else ("这是预演，磁盘未改动；确认无误后加 --apply 落盘"),
    }, ensure_ascii=False))
    return 0


def cmd_doctor(a) -> int:
    """静态契约自检：节点表的配置漂移不该靠人肉发现。

    **为什么要有**（2026-10-26）：发现两个**确定性死路**——
    `V{v}.N20` 的 prompt 要求 `source 填 投稿包/卷{v}_全文.md`，
    而 `judgment_policy` 只允许 `正文/`；`N20g` 的 prompt 要求
    `source 填 投稿包/全书概要.md`，而 policy 落到 `sources: []`。
    两者都会让该节点**永远**过不了 done，但单测和端到端都只在跑到那一步才暴露。

    这里把「prompt 说的」和「policy 允许的」做机械比对，同类漂移以后跑一次就能抓。
    """
    from commands import _source_allowed

    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False))
        return 2

    issues: list[dict] = []
    checked = skipped = 0

    specs = list(GLOBAL_NODES.values())
    vs = vol_size(st) or 0
    total = int(st.get("max_chapters") or 0)
    nvol = max(1, (total + vs - 1) // vs) if vs else 1
    # 老书没有 plan（也就没有 max_chapters），正常流程里根本不走卷结构，
    # doctor 也照同样条件跳过，否则会把「老书没这个键」误报成节点表坏了。
    if st.get("plan"):
        for v in range(1, nvol + 1):
            try:
                specs.extend(volume_nodes(st, book, v).values())
            except Exception as exc:                   # 节点表本身构造不出来也是问题
                issues.append({"node": f"V{v}.*", "kind": "volume_nodes_failed",
                               "detail": str(exc)[:200]})
    try:
        specs.extend(chapter_nodes(st, book, 1).values())
    except Exception as exc:
        issues.append({"node": "C1.*", "kind": "chapter_nodes_failed",
                       "detail": str(exc)[:200]})

    seen: dict[str, str] = {}
    for spec in specs:
        nid = spec.get("id") or ""
        checked += 1
        if not _NODE_ID_RE.match(nid):
            issues.append({"node": nid, "kind": "bad_node_id",
                           "detail": "节点 id 不符合 N / V{v}.N / C{n}.N 形态"})
            continue
        if nid in seen:
            issues.append({"node": nid, "kind": "duplicate_node_id",
                           "detail": f"与「{seen[nid]}」重名"})
        seen[nid] = spec.get("name") or ""

        ev = spec.get("evidence") or ""
        if ev and "/" in ev:
            head = ev.split("/", 1)[0]
            if head not in _BOOK_SUBDIRS:
                issues.append({"node": nid, "kind": "bad_evidence_dir",
                               "detail": f"evidence 前缀 {head!r} 不是书的子目录"})

        if spec.get("kind") != "verify":
            continue

        srcs = (judgment_policy(nid).get("sources") or [])
        if not srcs:
            issues.append({"node": nid, "kind": "empty_policy",
                           "detail": "verify 节点没有任何允许的 source，任何文本项都会被拒"})
            continue
        m = re.search(r"source\s*填\s*([^\s，。；,;）)]+)", spec.get("prompt") or "")
        if not m:
            skipped += 1
            continue
        declared = m.group(1)
        # 只校验「像路径」的：含 / 或以 .md 结尾。像 N06/N20 那样写
        # 「source 填具体文件名」的是给模型的说明，不是字面路径，跳过不误报。
        if "/" not in declared and not declared.endswith(".md"):
            skipped += 1
            continue
        if not _source_allowed(declared, srcs):
            issues.append({"node": nid, "kind": "source_mismatch",
                           "detail": f"prompt 要求 source={declared!r}，"
                                     f"但 policy 只允许 {srcs} → 该节点永远过不了 done"})

    # **交付物新鲜度**（2026-11-30 加）。
    #
    # 实测《真龙出狱》的 `投稿包/体检报告.md` 是 11-23 生成的，写着「**可投**」；
    # 而按当前检测器重新生成，判「**不可投**」（2 项 BLOCK：孤立引号 11 处、
    # AI 副词 30.0/万字）。**旧报告是个危险的假阳性。**
    #
    # 而 `doctor` 当时报 `ok: true, issues: []`——它只查节点表配置，
    # **完全没看交付物是否过期**。人看到 doctor 通过 + 报告「可投」就会去投。
    #
    # 这里补上：比对报告里记的「生成时间」与
    #   ① 检测器代码 mtime（工具演进）
    #   ② 正文各章 mtime（人工改稿）
    # 任一晚于报告 → 报告过期，必须重跑 N21。
    rep = book / "投稿包" / "体检报告.md"
    if rep.is_file():
        try:
            _rep_txt = rep.read_text(encoding="utf-8", errors="replace")
            _m = re.search(r"生成时间[：:]\s*(\d{4}-\d{2}-\d{2})", _rep_txt)
            if _m:
                from datetime import datetime as _dt
                _rep_day = _dt.strptime(_m.group(1), "%Y-%m-%d").timestamp()
                # ① 检测器
                from inline_runner import (detector_fingerprint as _dfp,
                                           _cfg as _icfg, _core_tools_dir)
                _core = _core_tools_dir(_icfg())
                _newer_det = []
                for _name in _dfp():
                    _p = _core / _name
                    try:
                        if _p.stat().st_mtime > _rep_day + 86400:
                            _newer_det.append(_name)
                    except OSError:
                        continue
                # ② 正文
                _newer_body = []
                for _f in body_files(book):
                    try:
                        if _f.stat().st_mtime > _rep_day + 86400:
                            _newer_body.append(_f.name)
                    except OSError:
                        continue
                if _newer_det or _newer_body:
                    _why = []
                    if _newer_det:
                        _why.append(f"{len(_newer_det)} 个检测器改过"
                                    f"（{'、'.join(_newer_det[:3])}）")
                    if _newer_body:
                        _why.append(f"{len(_newer_body)} 章正文改过")
                    issues.append({
                        "node": "N21",
                        "kind": "stale_report",
                        "detail": (f"投稿包/体检报告.md 生成于 {_m.group(1)}，"
                                   f"但{'；'.join(_why)}——报告结论已过期。"
                                   f"修法：`autopilot.py reopen --book <书> --node N18` "
                                   f"再 `next` 重跑 N18→N21。"),
                    })
        except Exception as _exc:            # 自检本身失败不该让 doctor 崩
            issues.append({"node": "N21", "kind": "stale_check_failed",
                           "detail": f"{type(_exc).__name__}: {_exc}"[:200]})

    print(json.dumps({"book": st.get("book"), "checked": checked,
                      "skipped_no_source": skipped,
                      "ok": not issues, "issues": issues},
                     ensure_ascii=False, indent=1))
    return 0 if not issues else 1


def _ledger_truncated(book: Path) -> list[str]:
    """账本里被静默截断的字符串（以「…」结尾）。见 commands._ledger_integrity。"""
    try:
        from commands import _ledger_integrity
    except ImportError:
        return []
    return _ledger_integrity(book)


def cmd_status(a) -> int:
    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False))
        return 2
    write_workbench_manifest(book)
    nodes = st["nodes"]
    done = sum(1 for v in nodes.values() if v.get("status") == "done")
    # 审查 B7：words_total 与 tracking 账本漂移时显式报告（旧书的 state 可能
    # 是修复前数据），不静默。
    drift = None
    try:
        tracking = json.loads((book / "追踪" / "_tracking-state.json").read_text(encoding="utf-8"))
        records = tracking.get("wordcount_records") or {}
        expected = sum(int(v.get("actual") or 0) for v in records.values()
                       if isinstance(v, dict))
        if expected != st["words_total"]:
            drift = {"state": st["words_total"], "tracking": expected}
    except (OSError, ValueError):
        pass
    print(json.dumps({
        "book": st["book"], "genre": st["genre"],
        "cursor": st["cursor"], "current_chapter": st["current_chapter"],
        "chapters_committed": st["chapters_committed"], "words_total": st["words_total"],
        "target_words": st["target_words"], "max_chapters": st["max_chapters"],
        "nodes_done": done, "nodes_recorded": len(nodes),
        "blocked_reason": st["blocked_reason"],
        "pending_questions": len(st["pending_questions"]),
        "fix_rounds": st.get("fix_rounds") or {},
        "global_fix_rounds": st.get("global_fix_rounds") or {},
        "n20_rounds": st.get("n20_rounds", 0),
        "llm_rounds": st.get("llm_rounds", 0),
        "degraded_volumes": st.get("degraded_volumes") or [],
        "volume_shortfall": st.get("volume_shortfall") or {},
        "words_total_drift": drift,
        # 账本完整性（2026-11-17）：被静默截断的字符串（以「…」结尾）。
        # 封板前的旧压缩器用固定长度 +「…」后缀截断 objective_fact / summary，
        # 「…」被当成原文写进账本——**截断伪装成了原始内容**。新写入不再有这问题，
        # 但历史遗留还在，需要能一眼看见。
        "ledger_truncated": _ledger_truncated(book),
    }, ensure_ascii=False))
    return 0


def evidence_hits(book: Path, pattern: str) -> list[Path]:
    if "*" not in pattern:
        return [book / pattern] if (book / pattern).is_file() else []
    return sorted(book.glob(pattern))


def resolve_evidence(book: Path, patterns: list[str]) -> tuple[list[str], list[str]]:
    """done 前的严格解析：通配符必须唯一命中；返回（相对路径, 错误）。"""
    out: list[str] = []
    errors: list[str] = []
    for pattern in patterns:
        if "*" not in pattern:
            out.append(pattern)
            continue
        hits = evidence_hits(book, pattern)
        if len(hits) == 1:
            # **统一用 `/`**（2026-11-30 修）。`str(relative_to())` 在 Windows
            # 上给反斜杠，而 evidence 模式、报错信息、体检报告里的路径全是 `/`。
            # 实测 done_cmd 里会出现 `--evidence "正文\第010章_xxx.md"`——
            # 能跑（`_evidence_matches_spec` 做了归一），但**同一个概念两种写法**
            # 会在跨平台 / 日志比对 / 人工阅读时制造麻烦。
            out.append(str(hits[0].relative_to(book)).replace("\\", "/"))
        elif not hits:
            errors.append(f"证据通配符无匹配：{pattern}")
        else:
            # 2026-11-17 改：列出**具体文件名**。此前只说「匹配到 2 个文件」，
            # 编排者得自己去翻目录才知道是哪两个（实测第 4 章因此多花一轮）。
            names = "、".join(sorted(h.name for h in hits))
            errors.append(
                f"证据通配符匹配到 {len(hits)} 个文件（应唯一）：{pattern}"
                f"；实际命中：{names}。"
                "同一章只能有一个正文文件——把废弃草稿删掉或改名后再提交。")
    return out, errors


def _resolve_evidence(book: Path, patterns: list[str]) -> list[str]:
    """next 时的宽松解析：尚无产出时保留模式串，交给 writer；唯一命中则展开。"""
    out: list[str] = []
    for pattern in patterns:
        hits = evidence_hits(book, pattern) if "*" in pattern else []
        if len(hits) == 1:
            # 同上：统一 `/` 分隔符
            out.append(str(hits[0].relative_to(book)).replace("\\", "/"))
        else:
            out.append(pattern)
    return out


def _auto_skip_reason(book: Path, st: dict, spec: dict) -> str | None:
    """确定性跳过：N14 无 B 级 findings、N15 非里程碑章。"""
    nid = spec["id"]
    if nid.endswith(".N14"):
        ch = st["current_chapter"] + 1
        if not chapter_has_blocking(book, ch):
            return "N13 无 B 级 findings，无需定点改写"
    if nid.endswith(".N15"):
        ch = st["current_chapter"] + 1
        _ms = milestones(st)
        if ch not in _ms:
            return f"第{ch}章非里程碑章（只在 {_ms} 做阶段审查）"
    return None


# 计入预算的节点类型（llm 创作 + judge 审查；script 节点不花 chat 轮）
_BILLABLE = {"N07", "N08", "N09d", "N09", "N12", "N14", "N15", "N20", "N20f", "N20g"}


def _vol_llm_used(st: dict, volume: int | None = None) -> int:
    """指定卷已消耗的 llm/verify 节点数（近似 chat 轮消耗）。"""
    if not st.get("plan"):
        return 0
    v = volume if volume is not None else vol_of(st, st["current_chapter"] + 1)
    n = 0
    for nid, rec in (st.get("nodes") or {}).items():
        if not isinstance(rec, dict) or rec.get("status") != "done":
            continue
        stage = nid.split(".", 1)[-1]
        if stage not in _BILLABLE:
            continue
        if nid.startswith("V"):
            if int(nid[1:].split(".", 1)[0]) == v:
                n += 1
        elif nid.startswith("C"):
            if vol_of(st, int(nid[1:].split(".", 1)[0])) == v:
                n += 1
    return n


def vol_budget(st: dict) -> int:
    return int((st.get("plan") or {}).get("vol_llm_cap", 80))


def _node_volume(st: dict, node: str) -> int | None:
    match = re.match(r"^V(\d+)\.N", node)
    if match:
        return int(match.group(1))
    match = re.match(r"^C(\d+)\.N", node)
    if match:
        return vol_of(st, int(match.group(1)))
    return None


def _write_relay(book: Path, st: dict, reason: str = "定期接力",
                 run_id: str | None = None) -> None:
    """每个持久化检查点写机读 relay.json，并从它渲染 relay.md。"""
    cursor = st.get("cursor") or "__done__"
    done_nodes = [(nid, rec) for nid, rec in (st.get("nodes") or {}).items()
                  if isinstance(rec, dict) and rec.get("status") in ("done", "skipped")]
    last_node = None
    if done_nodes:
        nid, rec = max(done_nodes, key=lambda x: x[1].get("at", ""))
        last_node = {"id": nid, "at": rec.get("at"),
                     "evidence": rec.get("evidence") or [], "sha256": rec.get("sha256") or []}

    vol_info = None
    if st.get("plan"):
        done_volume = _node_volume(st, last_node["id"]) if last_node else None
        ch = int(st.get("current_chapter") or 0) + 1
        v = done_volume or (int(cursor.split(".", 1)[0][1:]) if cursor.startswith("V")
                            else vol_of(st, min(ch, int(st.get("max_chapters") or ch))))
        start, end = span(st, v)
        vol_info = {"vol": v, "start": start, "end": end,
                    "used": _vol_llm_used(st, v), "cap": vol_budget(st)}

    open_findings = []
    if cursor.startswith("C"):
        m = re.match(r"C(\d+)\.", cursor)
        if m:
            fp = book / "_pipeline" / f"findings_C{int(m.group(1))}.json"
            try:
                fd = json.loads(fp.read_text(encoding="utf-8"))
                open_findings = [x for x in (fd.get("items") or [])
                                 if isinstance(x, dict) and x.get("blocking")][:5]
            except (OSError, ValueError):
                pass

    relay = {
        "schema": 1, "at": now(), "run_id": run_id or st.get("run_id"),
        "book": st.get("book"), "cursor": cursor,
        "next_node": None if cursor == "__done__" else cursor,
        "current_chapter": st.get("current_chapter", 0),
        "chapters_committed": st.get("chapters_committed", 0),
        "words_total": st.get("words_total", 0),
        "stop_reason": reason, "blocked_reason": st.get("blocked_reason"),
        "volume_shortfall": st.get("volume_shortfall") or {},
        "last_node": last_node, "vol_budget": vol_info,
        "last_volume": vol_info["vol"] if vol_info else None,
        "degraded_volumes": st.get("degraded_volumes") or [],
        "budgets": st.get("budget") or {}, "open_findings": open_findings,
        "next_hint": f"继续执行 {cursor}" if cursor != "__done__" else "流水线已完成",
    }
    _atomic_write(book / "_pipeline" / "relay.json",
                  json.dumps(relay, ensure_ascii=False, indent=1) + "\n")

    vol_text = ""
    if vol_info:
        vol_text = (f"- 当前卷：第 {vol_info['vol']} 卷（第 {vol_info['start']}–"
                    f"{vol_info['end']} 章），本卷预算 {vol_info['used']}/{vol_info['cap']} 预算\n")
    last_text = f"- 上一节点：`{last_node['id']}` ({last_node.get('at')})\n" if last_node else ""
    block_text = f"- 阻断：{relay['blocked_reason']}\n" if relay["blocked_reason"] else ""
    shortfall_text = ""
    if relay["volume_shortfall"]:
        shortfall_text = "- 卷章数缺口：" + "；".join(
            f"第{v}卷 {data.get('actual', '?')}/{data.get('planned', '?')}章"
            for v, data in sorted(relay["volume_shortfall"].items())) + "\n"
    content = (
        "# 接力口令\n\n"
        f"- 书：{relay['book']}\n"
        f"- 已封板：{relay['chapters_committed']} 章 / {relay['words_total']} 字\n"
        f"- 当前 cursor：`{cursor}`\n"
        f"- 停止原因：{reason}\n"
        f"{last_text}{block_text}{vol_text}{shortfall_text}"
        f"- 下一步：{relay['next_hint']}\n"
        f"- 续跑命令：`\"{PYTHON}\" \"{HERE / 'autopilot.py'}\" next --book \"{book}\"`\n\n"
        "> 机读状态见同目录 relay.json；不要手动改 state.json。\n"
    )
    _atomic_write(book / "_pipeline" / "relay.md", content)

def _recoverable_commit_error(out: str) -> bool:
    """N16 封板失败是否可由 N14 修正文/事务解决。

    事务缺失是 writer 没在 N12 按 shapes 写 tracking.json，属于可定点修复；
    工具不可用（node 缺失等）与环境相关，重试再多次也没用。
    """
    if "TOOL_UNAVAILABLE" in out or "NODE_REQUIRED" in out or "tool_unavailable" in out:
        return False
    data = extract_json(out)
    if isinstance(data, dict) and data.get("status") == "error":
        return data.get("error_code") != "TOOL_UNAVAILABLE"
    return "找不到追踪事务" in out


def cmd_relay(a) -> int:
    """只写接力口令并打印，不推进游标。runtime 停机时调它。"""
    book = Path(a.book).resolve()
    st = load_state(book)
    _write_relay(book, st, getattr(a, "reason", None) or "手动/预算耗尽",
                 getattr(a, "run_id", None) or None)
    print((book / "_pipeline" / "relay.md").read_text(encoding="utf-8"))
    return 0


def _evidence_ready(book: Path, spec: dict) -> list[str]:
    """该节点的证据文件是否**已经产出**（subagent 干完了，只是没人调 done）。

    2026-11-19 实测：冷启动书的 N04 闸门 judge 已经把裁决写进
    `judgments_N04.json`，但编排者没调 `done`，状态机就一直停在 N04，
    直到僵死检测报出来——**闸门明明产出了结论，流水线却当没这回事**。
    这个字段让「产出已在盘上、只差提交」变成机器可判的事实。
    """
    ev = spec.get("evidence")
    ev = ev if isinstance(ev, list) else [ev]
    ready = []
    for e in ev:
        if not e:
            continue
        for cand in (book / e, book / "_pipeline" / Path(e).name):
            try:
                if cand.is_file() and cand.stat().st_size > 0:
                    ready.append(str(e))
                    break
            except OSError:
                pass
    return ready


def _running_hint(book: Path, spec: dict, age_s, stale_after: int) -> str:
    """node_running 时的提示：区分「subagent 还在跑」与「产出已在盘上、只差提交」。"""
    ready = _evidence_ready(book, spec)
    if ready:
        return (f"证据已在盘上（{', '.join(ready)}）——subagent 很可能已完成，"
                "只是没人调 done。请直接调 `autopilot.py done --node "
                f"{spec['id']} --token <token> --evidence ...` 提交它。"
                "（提交时会做证据新鲜度检查：文件早于本轮 token 会被拒，"
                "那就让 subagent 重跑一遍再提交。）")
    if age_s is not None and age_s > stale_after * 0.6:
        return (f"该节点已 running {int(age_s)} 秒（僵死阈值 {stale_after}）。"
                "若磁盘上确认没有产出，用 "
                f"`autopilot.py resume --book <书> --force --reset-budget --scope {spec['id']}` 解锁。")
    return "先调 done 完成当前节点"


def cmd_rejudge(a) -> int:
    """带外重判裁决闸门——**不动流水线游标**。

    两种目标：
      · `--chapter N` → C{N}.N15（章级裁决）
      · `--node N20`  → 全局裁决（N20 / N20g / V{v}.N20）

    为什么需要它（2026-11-20/21 实测）：
    裁决的依据是 judge 在裁决当时引用的原文。若这章在裁决之后被改写
    （revision 定稿把正文和账本 sha 一起更新，漂移检测看不见），
    裁决的依据就作废了，但节点状态仍写着 done——一份**过期绿灯**。
    同理适用于全书终审：改了某章之后，N20 裁决里的引文同样会失效。

    流水线是线性的，没法回头重跑某一章的 N15（游标一动就会重跑后面所有章），
    更没法回头重跑 N20（那会重跑全书合成）。所以重判必须是**带外操作**：
    单独签一枚令牌，judge 重写裁决文件，`done` 接受它但不推进游标。
    """
    from pipeline_spec import GLOBAL_NODES, chapter_nodes, volume_nodes

    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False)); return 2
    if st.get("blocked_reason"):
        print(json.dumps({"error": "blocked", "reason": st["blocked_reason"],
                          "hint": "修复后调 resume"}, ensure_ascii=False)); return 2

    node = None
    spec = None
    if getattr(a, "node", None):
        node = str(a.node)
        if node in GLOBAL_NODES:
            spec = GLOBAL_NODES[node]
        elif node.startswith("V") and node.endswith(".N20"):
            try:
                v = int(node[1:].split(".", 1)[0])
            except ValueError:
                v = 0
            if v:
                spec = volume_nodes(st, book, v).get(node)
        if spec is None:
            print(json.dumps({"error": "no_such_node", "node": node,
                              "hint": "该节点不是可重判的裁决闸门"},
                             ensure_ascii=False))
            return 2
    else:
        ch = int(a.chapter)
        if ch < 1:
            print(json.dumps({"error": "invalid_chapter"}, ensure_ascii=False)); return 2
        node = f"C{ch}.N15"
        spec = chapter_nodes(st, book, ch).get(node)
        if spec is None:
            print(json.dumps({"error": "no_such_node", "node": node,
                              "hint": "该章没有裁决闸门节点"}, ensure_ascii=False))
            return 2

    token = new_token()
    write_token(book, token, node)
    st["rejudge_node"] = node
    save_state(book, st, f"带外重判 {node} 裁决闸门")

    evidence = spec["evidence"]
    evidence = evidence if isinstance(evidence, list) else [evidence]
    evidence = _resolve_evidence(book, evidence)
    done_cmd = (f'"{PYTHON}" "{HERE / "autopilot.py"}" done --book "{book}" '
                f'--node {node} --token {token} '
                + " ".join(f'--evidence "{e}"' for e in evidence))
    prompt = render_prompt(spec["prompt"], book, st)
    failure = st.get("last_failure")
    if isinstance(failure, dict) and failure.get("node") == node:
        detail = str(failure.get("detail") or "").strip()
        if detail:
            prompt = f"【上一轮失败反馈】\n{detail}\n\n{prompt}"
    print(json.dumps({
        "node": node,
        "kind": spec["kind"],
        "rejudge": True,
        "chapter": (int(node.split(".")[0][1:]) if node.startswith("C") else None),
        "evidence": evidence,
        "_iron_rules": IRON_RULES,
        "done_cmd_for_orchestrator_only": done_cmd,
        "subagent_role": spec["role"],
        "subagent_model": spec.get("model", "default"),
        "subagent_prompt": prompt,
    }, ensure_ascii=False))
    return 0


def cmd_reopen(a) -> int:
    """把游标拨回终审链的某个节点，让**已完稿的书**能重跑 N17→N21。

    为什么需要它（2026-11-28 实测）：
    三本书都已有投稿包（游标 `__done__`）。正文被改写之后（人工润色是常态，
    《退婚神选》前 8 章就刚被改过），**没有任何合法路径**重跑
    N17 合成 → N18 AI味 → N19 漂移/商业张力 → N20 终审 → N21 打包：
      · `next_cursor` 只往前走；
      · `_heal_from_tracking` 的自愈只在游标是 `C{n}.` 节点、且落后于账本时才拨回；
      · `resume` 只清阻断态，不动游标。

    于是「改完稿再体检」这件事**没有正规走法**——只能手改 state.json，
    或者在临时副本上跑一遍（之前的沙箱演练就是这么做的，改不到原书）。

    本命令补上这条路径：**只改游标与阻断态**，不动账本、不动正文、
    不动任何裁决文件。改稿 → 逐章 `commit --revision` 重封 → `reopen` →
    `next` 就能把整条终审链重跑一遍。
    """
    from pipeline_spec import GLOBAL_NODES

    book = Path(a.book).resolve()
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False)); return 2
    if read_token(book).get("token"):
        print(json.dumps({"error": "node_running",
                          "hint": "流水线正卡在一个节点上，先完成或 resume 它再重开"},
                         ensure_ascii=False))
        return 2

    node = str(a.node or "N17")
    valid = {"N17", "N18", "N19", "N20", "N21"}
    # **卷号也要校验**（2026-11-29 修）。
    #
    # 旧实现只判 `startswith("V") and endswith(".N17")`——于是
    # `--node V0.N17` 和 `--node V99.N17` **都被接受**（rc=0），
    # 而这本书可能根本没有第 0 卷或第 99 卷。游标被拨到一个不存在的
    # 卷级节点，`next` 之后会走进空区间。
    #
    # 现在按实际卷数校验：`1 <= v <= ceil(max_chapters / vol_size)`。
    _vol_err = None
    if node.startswith("V") and node.endswith(".N17"):
        try:
            _v = int(node[1:].split(".", 1)[0])
        except ValueError:
            _v = None
        if _v is None or _v < 1:
            _vol_err = f"卷号必须 ≥ 1（收到 {node}）"
        else:
            try:
                from pipeline_spec import vol_size as _vsz
                _size = _vsz(st)
                _nvol = -(-int(st.get("max_chapters") or 0) // _size) if _size > 0 else 1
            except Exception:
                _nvol = None
            if _nvol is not None and _v > _nvol:
                _vol_err = (f"第 {_v} 卷不存在——本书 {st.get('max_chapters')} 章、"
                            f"每卷 {_size} 章，共 {_nvol} 卷")
    if _vol_err:
        print(json.dumps({"error": "invalid_reopen_node", "node": node,
                          "message": _vol_err,
                          "hint": "卷号范围见 state.json 的 max_chapters / plan.vol_size"},
                         ensure_ascii=False))
        return 2
    if node not in valid and not (node.startswith("V") and node.endswith(".N17")):
        print(json.dumps({"error": "invalid_reopen_node", "node": node,
                          "hint": "可重开的节点：" + "、".join(sorted(valid))
                                  + "（有卷计划时也可指定 V1.N17）"},
                         ensure_ascii=False))
        return 2
    if node in GLOBAL_NODES and GLOBAL_NODES[node].get("kind") != "script" \
            and node not in ("N20", "N21"):
        print(json.dumps({"error": "invalid_reopen_node", "node": node},
                         ensure_ascii=False))
        return 2

    before = st.get("cursor")
    st["cursor"] = node
    st["blocked_reason"] = None
    save_state(book, st, f"重开终审链：{before} → {node}")
    try:
        from commands import _control_log
        _control_log(book, {"action": "reopen", "from": before, "to": node})
    except Exception:
        pass
    print(json.dumps({
        "ok": True,
        "reopened": node,
        "from": before,
        "cursor": node,
        "note": ("下一步：调 `autopilot.py next`，它会连跑 N17 合成 / N18 AI味 / "
                 "N19 漂移与商业张力，停在 N20（终审，需派 judge 写裁决）→ "
                 "done → next 跑 N21 打包。若改正文过，**先逐章 "
                 "`autopilot.py commit --book <书> --chapter N --mode revision` 重封**，"
                 "否则账本 sha 与字数仍停在改写前。"),
    }, ensure_ascii=False))
    return 0


def cmd_next(a) -> int:
    book = Path(a.book).resolve()
    # 每次推进前先以账本校正派生字段（漂移会让字数检查/卷预算/里程碑全失真）
    _st0 = load_state(book)
    if _st0:
        _heal_from_tracking(book, _st0)
    st = load_state(book)
    if not st:
        print(json.dumps({"error": "not_initialized"}, ensure_ascii=False)); return 2
    write_workbench_manifest(book)
    if st["blocked_reason"]:
        print(json.dumps({"error": "blocked", "reason": st["blocked_reason"],
                          "hint": "修复后调 resume"}, ensure_ascii=False)); return 2

    # 内联顺延：把所有连续 script 节点一次跑完，直到撞上下一个 llm/verify
    guard = 0
    while True:
        guard += 1
        if guard > 200:
            print(json.dumps({"error": "inline_loop_guard"}, ensure_ascii=False)); return 2
        ch = st["current_chapter"] + 1
        spec = cursor_spec(st, book)
        if spec is None:
            print(json.dumps({"done": True, "chapters_committed": st["chapters_committed"],
                              "words_total": st["words_total"]}, ensure_ascii=False))
            return 0
        if spec["kind"] != "script":
            reason = _auto_skip_reason(book, st, spec)
            if reason:
                clear_token(book)
                st["nodes"][spec["id"]] = {"status": "skipped", "at": now(), "reason": reason}
                st["cursor"] = next_cursor(st)
                save_state(book, st)
                continue
            break
        rc, out = run_node_script(book, st, spec)
        if rc != 0:
            # N16 封板复检失败（质量/字数/事务）→ 退章内定点改写，而不是整条链停死
            if spec["id"].endswith(".N16") and _recoverable_commit_error(out):
                ch = st["current_chapter"] + 1
                data = extract_json(out) or {}
                code = data.get("error_code") or "COMMIT_FAILED"
                append_chapter_findings(book, ch, [{
                    "id": code, "criterion": code,
                    "name": data.get("message") or "封板复检失败",
                    "level": "B", "blocking": True, "source": "N16",
                    "note": data.get("message") or out[-300:],
                }], "N16")
                rounds = int(st.get("fix_rounds", {}).get(str(ch), 0))
                if rounds >= 2:
                    st["blocked_reason"] = f"N16 连续 {rounds + 1} 轮封板失败：{code}"
                    st["nodes"][spec["id"]] = {"status": "failed", "at": now(), "output": out[-2000:]}
                    save_state(book, st)
                    print(json.dumps({"error": "script_failed", "node": spec["id"],
                                      "output": out[-800:]}, ensure_ascii=False))
                    return 1
                st["fix_rounds"] = {**(st.get("fix_rounds") or {}), str(ch): rounds + 1}
                st["nodes"][spec["id"]] = {"status": "failed", "at": now(), "output": out[-2000:]}
                st["cursor"] = f"C{ch}.N14"
                save_state(book, st)
                continue
            st["blocked_reason"] = f"{spec['id']} 内联脚本失败：{out[-400:]}"
            st["nodes"][spec["id"]] = {"status": "failed", "at": now(), "output": out[-2000:]}
            save_state(book, st)
            print(json.dumps({"error": "script_failed", "node": spec["id"],
                              "output": out[-800:]}, ensure_ascii=False))
            return 1
        st["nodes"][spec["id"]] = {"status": "done", "at": now(), "output": out[-1500:]}
        if spec["id"].endswith(".N13") and st.get("recheck_chapter") == ch:
            # 审查 B1：N14 改写后的复检。通过 → N15；仍 blocking → 记一轮
            # fix_rounds 回 N14（与 N15/N16 失败路径同一预算），超预算则回滚
            # Blocker 最少的快照后终停（plan 5.2.2 + 补丁4）。
            st.pop("recheck_chapter", None)
            if chapter_has_blocking(book, ch):
                rounds = int(st.get("fix_rounds", {}).get(str(ch), 0))
                if rounds >= 2:
                    restored = restore_best_snapshot(book, ch)
                    note = f"；已回滚至快照 {restored}" if restored else ""
                    st["blocked_reason"] = f"C{ch}.N14 复检第 {rounds + 1} 轮仍 blocking{note}"
                    st["nodes"][spec["id"]] = {"status": "failed", "at": now(),
                                                "output": out[-2000:]}
                    save_state(book, st)
                    print(json.dumps({"error": "recheck_blocked", "node": spec["id"],
                                      "reason": st["blocked_reason"]}, ensure_ascii=False))
                    return 1
                st["fix_rounds"] = {**(st.get("fix_rounds") or {}), str(ch): rounds + 1}
                st["cursor"] = f"C{ch}.N14"
                save_state(book, st)
                continue
            st["cursor"] = f"C{ch}.N15"
        elif spec["id"].startswith("V") and spec["id"].endswith(".N17"):
            volume_head = spec["id"].split(".", 1)[0]
            st["cursor"] = f"{volume_head}.N18"
        elif spec["id"].startswith("V") and spec["id"].endswith(".N18"):
            volume_head = spec["id"].split(".", 1)[0]
            st["cursor"] = f"{volume_head}.N19"
        elif spec["id"].startswith("V") and spec["id"].endswith(".N19"):
            volume_head = spec["id"].split(".", 1)[0]
            st["cursor"] = f"{volume_head}.N20"
        elif spec["id"].startswith("V") and spec["id"].endswith(".N20"):
            volume = int(spec["id"][1:].split(".", 1)[0])
            _, volume_end = span(st, volume)
            st["cursor"] = "N17g" if volume_end >= st["max_chapters"] else f"V{volume + 1}.N07"
        else:
            st["cursor"] = next_cursor(st)
        if spec["id"].endswith(".N16") and st.get("plan"):
            _done = st["chapters_committed"]
            if _done and _done % vol_size(st) == 0:
                _write_relay(book, st, f"第 {vol_of(st, _done)} 卷写完")
        save_state(book, st)

    # 卷预算闸门：超了就在卷内停下，写接力口令，不发令牌
    if st.get("plan") and spec and spec.get("kind") in ("llm", "verify"):
        current_vol = _node_volume(st, spec["id"]) or vol_of(st, st["current_chapter"] + 1)
        used, cap = _vol_llm_used(st, current_vol), vol_budget(st)
        degraded = set(int(v) for v in (st.get("degraded_volumes") or []))
        if used >= cap and current_vol not in degraded:
            degraded.add(current_vol)
            st["degraded_volumes"] = sorted(degraded)
            volume_start, volume_end = span(st, current_vol)
            planned_chapters = max(0, volume_end - volume_start + 1)
            committed_in_volume = max(0, min(volume_end, st["chapters_committed"]) - volume_start + 1)
            actual_chapters = min(committed_in_volume,
                                   len([p for p in body_files_in(book, volume_start, volume_end)]))
            st["volume_degradation"] = {**(st.get("volume_degradation") or {}),
                                         str(current_vol): {"at": now(), "used": used,
                                                            "cap": cap, "skipped_to": f"V{current_vol}.N17"}}
            st["volume_shortfall"] = {**(st.get("volume_shortfall") or {}),
                                       str(current_vol): {"planned": planned_chapters,
                                                          "actual": actual_chapters}}
            st["cursor"] = f"V{current_vol}.N17"
            save_state(book, st, f"第 {current_vol} 卷预算用尽，降级进入卷末审查（{used}/{cap}）")
            print(json.dumps({"status": "volume_degraded", "from_node": spec["id"],
                              "cursor": st["cursor"], "vol_used": used, "vol_cap": cap,
                              "relay": str(book / "_pipeline" / "relay.md")},
                             ensure_ascii=False))
            return 0

    # llm / verify 节点：发令牌，交还控制权
    spec = cursor_spec(st, book)
    if spec is None:
        print(json.dumps({"done": True}, ensure_ascii=False)); return 0
    if st["nodes"].get(spec["id"], {}).get("status") == "running" and read_token(book).get("token"):
        # 僵死检测（2026-11-17 加）。
        # **为什么要有**：subagent 中途死掉时，节点会永远停在 running + 持有 token，
        # 于是 `next` 一直回「先调 done 完成当前节点」——但**没有任何人会再调 done**，
        # 因为那个 subagent 已经死了。实测第 8 章细纲的 subagent 直接死亡后，
        # 整个流程卡死在这个提示上，编排者只能靠猜去调 `resume --force`。
        # 现在：节点 running 超过阈值就明确报 stale，并给出可执行的下一步。
        node_rec = st["nodes"].get(spec["id"]) or {}
        started = node_rec.get("started_at")
        age_s = None
        if started:
            try:
                age_s = (datetime.now(timezone.utc) -
                         datetime.strptime(started, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)
                         ).total_seconds()
            except (TypeError, ValueError):
                age_s = None
        stale_after = int(os.environ.get("WB_NODE_STALE_SECONDS", "1800"))
        if age_s is not None and age_s > stale_after:
            print(json.dumps({
                "error": "node_stale",
                "node": spec["id"],
                "attempts": node_rec.get("attempts", 0),
                "running_seconds": int(age_s),
                "stale_after": stale_after,
                "hint": (f"该节点已 running {int(age_s)} 秒（超过 {stale_after} 秒阈值），"
                         "判定为僵死：上一个 subagent 中途死亡，没有人会再调 done。"
                         "确认磁盘上确实没有产出后，用 "
                         f"`autopilot.py resume --book <书> --force` 解锁，"
                         "并用 `--reset-budget --scope " + spec["id"] + "` 重置该节点预算。"),
            }, ensure_ascii=False))
            return 2
        print(json.dumps({"error": "node_running", "node": spec["id"],
                          "attempts": node_rec.get("attempts", 0),
                          "running_seconds": int(age_s) if age_s is not None else None,
                          "evidence_ready": _evidence_ready(book, spec),
                          "hint": _running_hint(book, spec, age_s, stale_after)},
                         ensure_ascii=False))
        return 2

    ch = st["current_chapter"] + 1
    if spec["id"].endswith(".N14"):
        tag = f"C{ch}_before_N14_r{st.get('fix_rounds', {}).get(str(ch), 0) + 1}"
        snapshot_chapter(book, ch, tag)
        record_snapshot_manifest(book, ch, tag)
    if spec["id"] == "N20f":
        snapshot_body(book, f"N20f_round{st.get('n20_rounds', 1)}")

    token = new_token()
    write_token(book, token, spec["id"])
    prev_attempts = st["nodes"].get(spec["id"], {}).get("attempts", 0)
    max_attempts = spec.get("max_attempts")
    # 重试预算（2026-11-17 加）。此前 `max_attempts` 只是**输出给编排者看的一个数字**，
    # 没有任何代码在 subagent 失败后消费它——失败后重新调 next 会无限重来，
    # 而且看不出"这是第几次重试、还剩几次"。实测第 8 章细纲的 subagent 直接死掉，
    # 磁盘上什么都没有，状态机却仍停在 C8.N09 静默等待。
    # 现在：达到上限时明确报 node_exhausted，把「该人工介入」变成机器可判的事实。
    if isinstance(max_attempts, int) and prev_attempts >= max_attempts:
        print(json.dumps({
            "error": "node_exhausted",
            "node": spec["id"],
            "attempts": prev_attempts,
            "max_attempts": max_attempts,
            "hint": ("该节点已重试到上限仍未产出。请检查 subagent 是否在写盘前就失败"
                     "（常见于 prompt 过长 / 工具调用被中断）。修好后用 "
                     "`autopilot.py resume --book <书> --reset-budget --scope "
                     f"{spec['id']}` 重置该节点预算再跑。"),
        }, ensure_ascii=False))
        return 1
    st["nodes"][spec["id"]] = {"status": "running", "attempts": prev_attempts + 1,
                               "started_at": now()}
    save_state(book, st)

    evidence = spec["evidence"] if isinstance(spec["evidence"], list) else [spec["evidence"]]
    evidence = _resolve_evidence(book, evidence)
    done_cmd = (f'"{PYTHON}" "{HERE / "autopilot.py"}" done --book "{book}" '
                f'--node {spec["id"]} --token {token} '
                + " ".join(f'--evidence "{e}"' for e in evidence))
    # 上一轮失败反馈回灌（2026-11-19 加）。P2 无人值守运行时本来就有这条回路
    # （server/agent/runtime.mjs 把 done 被拒的理由作为「上一轮失败反馈」拼到
    # subagent_prompt 前面）；对话路径此前没有——执行方看不到自己上一轮为什么
    # 被拒，只能靠人肉转述，于是同一份坏裁决反复重派。
    # 这里用与 P2 相同的抬头与格式，两条路径行为一致。
    prompt = render_prompt(spec["prompt"], book, st)
    failure = st.get("last_failure")
    if isinstance(failure, dict) and failure.get("node") == spec["id"]:
        detail = str(failure.get("detail") or "").strip()
        if detail:
            prompt = f"【上一轮失败反馈】\n{detail}\n\n{prompt}"
    print(json.dumps({
        "node": spec["id"],
        "kind": spec["kind"],
        "chapter": ch if spec["id"].startswith("C") else None,
        "evidence": evidence,
        "resolved_evidence": evidence,
        "_iron_rules": IRON_RULES,
        "done_cmd_for_orchestrator_only": done_cmd,
        "max_attempts": spec.get("max_attempts"),
        "subagent_role": spec["role"],
        "subagent_model": spec.get("model", "default"),
        "subagent_prompt": prompt,
    }, ensure_ascii=False))
    return 0


def cursor_spec(st: dict, book: Path):
    """按 cursor 取节点定义；章节循环节点动态生成。"""
    cur = st["cursor"]
    if cur == "__done__":
        return None
    if cur.startswith("C"):
        n = st["current_chapter"] + 1
        return chapter_nodes(st, book, n).get(cur)
    if cur.startswith("V"):
        v = int(cur.split(".", 1)[0][1:])
        return volume_nodes(st, book, v).get(cur)
    return GLOBAL_NODES.get(cur)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init")
    for x in ("--title", "--genre", "--target-words", "--max-chapters", "--book"):
        p.add_argument(x, required=(x != "--title"))
    # 平台与卷：不传则 platform=qimao、plan=None（完全走老路径）
    p.add_argument("--platform", default="qimao", help="qimao | zongheng")
    p.add_argument("--vol-size", type=int, default=0, help="每卷章数，0=不分卷")
    p.add_argument("--vol-llm-cap", type=int, default=80,
                   help="每卷 llm 节点预算上限（默认 80，约够 22 章）")
    # 作者的一句话卖点：进 state 并由 {ONE_LINE} 注入 N05 设定 prompt。
    # 不落 设定/题材定位.md——那是 N05 的 evidence 文件（min_size 300），
    # 开书时种一个 20 字的文件会让证据校验误判为已产出。
    p.add_argument("--one-line", default="", help="一句话卖点（可空）")
    p.add_argument("--template", default="", help="七猫商业模版 ID (如 niandai_regret_counterattack)")

    for name in ("next", "status", "doctor"):
        p = sub.add_parser(name); p.add_argument("--book", required=True)

    rl = sub.add_parser("relay", help="只写接力口令，不推进游标（预算耗尽时调）")
    rl.add_argument("--book", required=True)
    rl.add_argument("--reason", default="")
    rl.add_argument("--run-id", default="")

    d = sub.add_parser("done")
    d.add_argument("--book", required=True)
    d.add_argument("--node", required=True)
    # --token 可省略：运行时经 WB_STEP_TOKEN 环境变量传递（审查 C1，argv 对本机
    # 进程管理器可见）；编排者按 next 输出的 done_cmd 显式传 --token。
    d.add_argument("--token", required=False, default="")
    d.add_argument("--evidence", action="append", required=True)

    s = sub.add_parser("skip")
    for x in ("--book", "--node", "--token", "--reason"):
        s.add_argument(x, required=True)

    b = sub.add_parser("block")
    b.add_argument("--book", required=True)
    b.add_argument("--reason", required=True)
    b.add_argument("--token", required=False, default="")

    r = sub.add_parser("resume")
    r.add_argument("--book", required=True)
    r.add_argument("--token", required=False, default="")
    r.add_argument("--force", action="store_true",
                   help="确认恢复处于人工阻断态的书（blocked 且无在途令牌时必须）")
    r.add_argument("--reset-budget", action="store_true",
                   help="显式重置失败预算；可用 --scope 指定范围，操作会写入 control_log")
    r.add_argument("--scope", default="",
                   help="重置范围：C{n}、V{v}.N08、N04/N06/N08/N20/N20g；省略表示全局")

    cm = sub.add_parser("commit", help="单章定稿（append/revision 自动分流）")
    cm.add_argument("--book", required=True)
    cm.add_argument("--chapter", type=int, required=True)
    cm.add_argument("--mode", choices=("auto", "append", "revision"), default="auto")
    cm.add_argument("--accept-current-length", action="store_true",
                    help="字数不在带内时按当前长度定稿")
    cm.add_argument("--no-verify", action="store_true",
                    help="跳过闸门复检（仅排障用）")

    tf = sub.add_parser("tracking-fill",
                        help="用 tracking 账本校正 state 派生字段（默认预演，不推进流水线）")
    tf.add_argument("--book", required=True)
    tf.add_argument("--apply", action="store_true", help="真正写盘（不加则只预演）")

    sg = sub.add_parser("set-genre",
                        help="修正已开书的题材（校验平台白名单，留痕 decisions_taken）")
    sg.add_argument("--book", required=True)
    sg.add_argument("--genre", required=True)

    lr = sub.add_parser("ledger-repair",
                        help="查出账本里被截断的字符串（封板旧压缩器留下的「…」）")
    lr.add_argument("--book", required=True)

    rj = sub.add_parser(
        "rejudge",
        help="带外重判裁决闸门（正文改写后，裁决依据已失效时用）")
    rj.add_argument("--book", required=True)
    rj.add_argument("--chapter", type=int)
    rj.add_argument("--node", help="全局裁决节点（N20 / N20g / V1.N20）")
    rj.add_argument("--force", action="store_true",
                    help="目标节点已有在途令牌时也强制签发")

    ro = sub.add_parser(
        "reopen",
        help="把游标拨回终审链（已完稿的书改正文后重跑 N17→N21 用）")
    ro.add_argument("--book", required=True)
    ro.add_argument("--node", default="N17",
                    help="重开到哪个节点：N17/N18/N19/N20/N21 或 V1.N17（默认 N17）")

    a = ap.parse_args()
    os.environ.update(utf8_env())

    if a.cmd == "init":
        return cmd_init(a)
    if a.cmd == "status":
        return cmd_status(a)
    if a.cmd == "doctor":
        return cmd_doctor(a)
    if a.cmd == "tracking-fill":
        return cmd_tracking_fill(a)
    if a.cmd == "ledger-repair":
        from commands import _cmd_ledger_repair
        return _cmd_ledger_repair(a)
    if a.cmd == "set-genre":
        return cmd_set_genre(a)
    if a.cmd == "next":
        book = Path(a.book).resolve()
        lock = acquire_next_lock(book)
        if lock is None:
            print(json.dumps({"error": "driver_locked",
                              "hint": "另一个驱动正在执行 next，稍后重试或先 resume"},
                             ensure_ascii=False))
            return 2
        try:
            return cmd_next(a)
        finally:
            release_next_lock(lock)
    if a.cmd == "relay":
        return cmd_relay(a)
    if a.cmd == "rejudge":
        lock = acquire_next_lock(Path(a.book).resolve())
        if lock is None:
            print(json.dumps({"error": "driver_locked",
                              "hint": "另一个驱动正在执行 next，稍后重试或先 resume"},
                             ensure_ascii=False))
            return 2
        try:
            return cmd_rejudge(a)
        finally:
            release_next_lock(lock)
    if a.cmd == "reopen":
        lock = acquire_next_lock(Path(a.book).resolve())
        if lock is None:
            print(json.dumps({"error": "driver_locked",
                              "hint": "另一个驱动正在执行 next，稍后重试"},
                             ensure_ascii=False))
            return 2
        try:
            return cmd_reopen(a)
        finally:
            release_next_lock(lock)
    if a.cmd == "commit":
        # 锁由 commit_chapter 自己取（它要在锁内做备份/回滚，粒度比这里更细）
        from commit_chapter import CommitError, commit_chapter
        try:
            result = commit_chapter(Path(a.book), a.chapter, mode=a.mode,
                                    verify=not a.no_verify,
                                    accept_current_length=a.accept_current_length)
        except CommitError as exc:
            payload = {"error": exc.code, "message": exc.message, **exc.detail}
            print(json.dumps(payload, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False))
        return 0
    if a.cmd in ("done", "skip", "block", "resume"):
        from commands import cmd_done, cmd_skip, cmd_block, cmd_resume
        handlers = {"done": cmd_done, "skip": cmd_skip,
                    "block": cmd_block, "resume": cmd_resume}
        # 审查 B4：done/skip 也要跨驱动锁——next 持锁内联可跑数分钟，期间另一
        # 驱动 done 推进会用陈旧 state 覆盖游标。block/resume 不推进游标，不加锁。
        if a.cmd in ("done", "skip"):
            book = Path(a.book).resolve()
            lock = acquire_next_lock(book)
            if lock is None:
                print(json.dumps({"error": "driver_locked",
                                  "hint": "另一个驱动正在执行，稍后重试"},
                                 ensure_ascii=False))
                return 2
            try:
                return handlers[a.cmd](a)
            finally:
                release_next_lock(lock)
        return handlers[a.cmd](a)
    return 2


if __name__ == "__main__":
    sys.exit(main())
