#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""editor_criteria_scan.py — 编辑公开口径自动化探测器

将投稿前的人工通读项转化为自动化确定性指标：
  1. 开篇 200 字冲突与动作定位（开篇抓人度）；
  2. 单章场景切换频次统计（单章场景切换 ≤3 次，切换处有过渡）；
  3. 未建档人物与设定偏差探测。
"""
import re
from pathlib import Path


CONFLICT_WORDS = [
    # 动作与对抗
    "抢", "顶", "占", "夺", "撤", "砸", "摔", "换", "逼", "辞", "赶", "追", "围",
    "拦", "封", "扣", "查", "翻", "抽", "掐", "压", "喝", "吼", "撕", "废", "踢", "杀",
    # 权利、财产与利益对抗
    "名额", "抚恤金", "工位", "工牌", "资格", "开除", "处分", "违纪", "降职", "停职",
    "抵押", "欠条", "退婚", "废除", "剥夺", "绝路", "断粮", "换掉", "顶职", "认命", "逼迫",
    "除名", "夺走", "查封", "封杀", "滚蛋", "滚出", "还钱", "要账", "催债", "交出"
]

SCENE_BREAK_PATTERNS = [
    r"^\s*#\s*场景",
    r"^\s*(\*\s*){3,}$",
    r"^\s*(-\s*){3,}$",
    r"^\s*(_\s*){3,}$",
    r"^\s*[◆◇■□▲△▼▽]{1,3}\s*$",
    r"^\s*（[^\n）]{2,20}）\s*$",
    r"^\s*【[^\n】]{2,20}】\s*$",
    r"^(第二天|次日|翌日|三天后|当晚|夜里|半小时后|转眼|一小时后|与此同时|数日后|午后|傍晚)[，,。\s]"
]

MAX_SCENE_TRANSITIONS = 3

HARD_BREAK_PATTERNS = [
    re.compile(r"^\s*#\s*场景"),
    re.compile(r"^\s*(\*\s*){3,}$"),
    re.compile(r"^\s*(-\s*){3,}$"),
    re.compile(r"^\s*(_\s*){3,}$"),
    re.compile(r"^\s*[◆◇■□▲△▼▽]{1,3}\s*$"),
]

TRANSITION_ANCHOR_RE = re.compile(
    r"^(?:第二天|次日|翌日|几天后|三天后|数日后|半小时后|一小时后|半晌|当晚|夜里|深夜|黎明|清晨|上午|中午|午后|傍晚|此时|与此同时|同一时间|回到|刚进|来到|推开门|走进|走出|电梯|走廊|车间|办公室|院子里|家里|病房|门口|楼下|街上|书房|客厅|厨房|大堂|酒店|包厢)"
)

_SURNAME_PREFIXES = (
    "陈李张王刘杨黄赵吴周徐孙马朱胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程魏苏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
)
_NAME_STOP_CHARS = "说问叫笑喊道看站在坐走来去进出拿递拍抢撕抽甩砸骂哭冷哼皱咬盯瞪听转低抬伸掀夺扯和与跟对向给从把被的了着过"
_CHAR_NAME_RE = re.compile(
    rf"(?<![\u4e00-\u9fff])([{_SURNAME_PREFIXES}][^\W\d_{_NAME_STOP_CHARS}，。！？：；、“”\"「」『』（）()\s]{{1,2}})(?=[{_NAME_STOP_CHARS}，。！？：；、“”\"「」『』（）()\s]|$)"
)
_COMMON_NON_NAMES = {
    "之后", "之前", "之间", "之上", "之下", "之中", "以外", "以上", "以下", "以内",
    "于是", "只是", "只有", "只要", "不知", "不能", "不是", "不会", "不过", "不仅",
    "自己", "这里", "那里", "这么", "那么", "怎么", "什么", "方才", "方向", "方面",
    "方式", "方法", "石桌", "石头", "高跟", "高兴", "高中", "高级", "高官", "江南",
    "江湖", "江边", "马上", "马路", "马车", "白衣", "白天", "白色", "明白", "明确",
    "黄金", "金子", "金色", "金钱", "苏醒", "陈旧", "许多", "许久", "也许", "任何",
    "任务", "史书", "历史", "顾忌", "照顾", "严厉", "严重", "武功", "武者", "夏天",
    "莫非", "莫名", "林中", "林子", "叶子", "黄昏", "孙子", "王国", "王爷", "王子",
    "万一", "万分", "万年", "张嘴", "张口", "张望", "张开", "胡说", "胡闹", "胡乱",
    "唐突", "谢天", "谢谢", "陆地", "周遭", "周围", "周身", "周末", "钱财", "钱包",
}


def scan_opening_conflict(chapter_text: str) -> dict:
    """扫描开篇前 200 个正文字符内的冲突与对抗点。"""
    # 剥离 markdown 标题
    lines = chapter_text.splitlines()
    body_lines = [l for l in lines if not l.strip().startswith("#")]
    body = "".join(body_lines).strip()
    
    first_200 = body[:200]
    matched_word = None
    pos = -1
    for word in CONFLICT_WORDS:
        p = first_200.find(word)
        if p != -1:
            if pos == -1 or p < pos:
                pos = p
                matched_word = word
                
    if pos != -1 and matched_word:
        start = max(0, pos - 10)
        end = min(len(first_200), pos + 15)
        excerpt = first_200[start:end]
        return {
            "ok": True,
            "pos": pos,
            "keyword": matched_word,
            "excerpt": excerpt,
            "detail": f"第 {pos} 字符处检出核心冲突动作「{matched_word}」（引文：「…{excerpt}…」）"
        }
    else:
        return {
            "ok": False,
            "pos": None,
            "keyword": None,
            "excerpt": "",
            "detail": "前 200 字未检出明显冲突/对抗动作词，可能偏向背景说明铺垫，需人工确认"
        }


def scan_scene_transitions(chapter_text: str) -> int:
    """统计单章内的场景切换次数。"""
    count = 0
    lines = chapter_text.splitlines()
    compiled = [re.compile(p) for p in SCENE_BREAK_PATTERNS]
    
    # 连续空行也是典型场景切换
    empty_streak = 0
    for l in lines:
        stripped = l.strip()
        if not stripped:
            empty_streak += 1
            if empty_streak == 3:  # 连续 3 个空行视作转场
                count += 1
            continue
        else:
            empty_streak = 0
            
        for pat in compiled:
            if pat.search(stripped):
                count += 1
                break
    return count


def scan_unmarked_scene_breaks(chapter_text: str) -> list[str]:
    """检测显式硬转场分隔符（*** / --- / 连续3空行）后是否缺少时空过渡锚点。"""
    lines = chapter_text.splitlines()
    issues: list[str] = []
    n = len(lines)
    empty_streak = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        is_break = False
        if not stripped:
            empty_streak += 1
            if empty_streak == 3:
                is_break = True
        else:
            empty_streak = 0
            if any(p.search(stripped) for p in HARD_BREAK_PATTERNS):
                is_break = True
        if not is_break:
            continue
        nxt = ""
        for j in range(idx + 1, n):
            cand = lines[j].strip()
            if cand and not any(p.search(cand) for p in HARD_BREAK_PATTERNS):
                nxt = cand
                break
        if nxt and not TRANSITION_ANCHOR_RE.search(nxt):
            issues.append(nxt[:24])
    return issues


def _load_registered_characters(settings_path: Path | None) -> set[str]:
    """从 设定/角色.md 中提取已建档人物姓名。"""
    if not settings_path or not settings_path.is_file():
        return set()
    txt = settings_path.read_text(encoding="utf-8", errors="replace")
    names: set[str] = set()
    for line in txt.splitlines():
        s = line.strip()
        # 匹配 ### 张三 / **张三** / - 姓名：张三 / - 张三（...） / | 张三 |
        for m in re.finditer(
            r"(?:^#+\s*|^\s*[-*]\s*(?:\*\*|姓名[：:]\s*)?|\*\*)([\u4e00-\u9fff]{2,4})(?=[（(：:\s\*\|]|$)",
            s,
        ):
            cand = m.group(1)
            if cand not in {"人物", "角色", "设定", "主角", "男主", "女主", "反派", "配角", "简介", "关系", "性格", "动机", "备注", "核心", "姓名", "身份", "外貌", "台词"}:
                names.add(cand)
        m_tbl = re.match(r"^\|\s*([\u4e00-\u9fff]{2,4})\s*\|", s)
        if m_tbl:
            cand = m_tbl.group(1)
            if cand not in {"姓名", "人物", "角色", "身份"}:
                names.add(cand)
    return names


def scan_character_drift(chapters: list[Path], settings_path: Path | None = None) -> dict:
    """探测高频未建档人物，以及同姓差一字的人名错别字变体（人名错乱）。"""
    from collections import Counter

    if settings_path is None and chapters:
        cand_settings = chapters[0].parent.parent / "设定" / "角色.md"
        if cand_settings.is_file():
            settings_path = cand_settings

    registered = _load_registered_characters(settings_path)
    counts: Counter[str] = Counter()
    for f in chapters:
        txt = f.read_text(encoding="utf-8", errors="replace")
        body = "\n".join(l for l in txt.splitlines() if not l.strip().startswith("#"))
        for m in _CHAR_NAME_RE.finditer(body):
            w = m.group(1)
            if w not in _COMMON_NON_NAMES:
                counts[w] += 1

    unregistered = []
    if registered:
        for name, cnt in counts.most_common():
            if cnt < 3:
                continue
            if name in registered or any(name in r or r in name for r in registered):
                continue
            unregistered.append({"name": name, "count": cnt})

    suspected_typos = []
    majors = [(n, c) for n, c in counts.items() if c >= 5]
    for n, nc in majors:
        for o, oc in counts.items():
            if o == n or oc > 2 or len(o) != len(n) or o[0] != n[0]:
                continue
            if sum(a != b for a, b in zip(n, o)) == 1:
                suspected_typos.append({"major": n, "major_count": nc, "variant": o, "variant_count": oc})

    ok = len(unregistered) == 0 and len(suspected_typos) == 0
    return {
        "ok": ok,
        "registered_count": len(registered),
        "unregistered_frequent": unregistered[:8],
        "suspected_typos": suspected_typos[:8],
    }


def scan_book_editor_criteria(chapters: list[Path], settings_path: Path | None = None) -> dict:
    """对全书各章进行编辑口径自动化扫描。"""
    if not chapters:
        return {
            "opening_conflict": {"ok": False, "detail": "无章节正文"},
            "scene_transitions": {"ok": True, "detail": "无章节正文", "over_limit": [], "unmarked_breaks": []},
            "character_drift": {"ok": True, "registered_count": 0, "unregistered_frequent": [], "suspected_typos": []},
            "summary_lines": []
        }
        
    first_text = chapters[0].read_text(encoding="utf-8", errors="replace")
    op_res = scan_opening_conflict(first_text)
    
    scene_counts = {}
    over_limit = []
    unmarked_breaks = []
    for f in chapters:
        text = f.read_text(encoding="utf-8", errors="replace")
        cnt = scan_scene_transitions(text)
        scene_counts[f.name] = cnt
        if cnt > MAX_SCENE_TRANSITIONS:
            over_limit.append((f.name, cnt))
        for snip in scan_unmarked_scene_breaks(text):
            unmarked_breaks.append({"file": f.name, "snippet": snip})
            
    scene_ok = len(over_limit) == 0
    if scene_ok:
        max_cnt = max(scene_counts.values()) if scene_counts else 0
        scene_detail = f"全书各章场景切换均 ≤3 次（单章最高 {max_cnt} 次）"
    else:
        over_desc = "、".join(f"{name}({cnt}次)" for name, cnt in over_limit)
        scene_detail = f"存在场景切换过多章节（>3 次）：{over_desc}"

    if unmarked_breaks:
        scene_detail += f"；另检出 {len(unmarked_breaks)} 处硬转场缺少时空过渡锚点"

    char_drift = scan_character_drift(chapters, settings_path=settings_path)
    drift_desc_parts = []
    if char_drift["unregistered_frequent"]:
        drift_desc_parts.append(
            "高频未建档人物：" + "、".join(f"{x['name']}({x['count']}次)" for x in char_drift["unregistered_frequent"][:4])
        )
    if char_drift["suspected_typos"]:
        drift_desc_parts.append(
            "疑似错字变体：" + "、".join(f"{x['variant']}→{x['major']}" for x in char_drift["suspected_typos"][:4])
        )
    drift_detail = "；".join(drift_desc_parts) if drift_desc_parts else f"已建档 {char_drift['registered_count']} 人，未见未建档/同名异字错乱"
        
    summary_lines = [
        f"- [{'x' if op_res['ok'] else ' '}] 前 200 字有冲突（{op_res['detail']}）",
        f"- [{'x' if (scene_ok and not unmarked_breaks) else ' '}] 单章场景切换 ≤3 次且过渡自然（{scene_detail}）",
        f"- [{'x' if char_drift['ok'] else ' '}] 人物建档与人名一致性（{drift_detail}）",
    ]
    
    return {
        "opening_conflict": op_res,
        "scene_transitions": {
            "ok": scene_ok,
            "counts": scene_counts,
            "over_limit": over_limit,
            "unmarked_breaks": unmarked_breaks,
            "detail": scene_detail
        },
        "character_drift": char_drift,
        "summary_lines": summary_lines
    }
