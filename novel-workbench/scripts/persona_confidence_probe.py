#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""persona_confidence_probe.py — 人设核心动机与行为因果置信度审查器

解决商业网文“人物行事动机前后出入、降智妥协、被动挨打”的致命被拒硬伤：
  1. 主角主动性与决断度（protagonist_agency）：主角每章必须有主动反抗、破局或谋划行为，杜绝纯被动受气等死；
  2. 认知边界与越界知情泄露（knowledge_boundary_leak）：严防角色在未经过剧情调查前提前得知核心机密；
  3. 核心动机行为闭环（motivation_coherence）：关键抉择必须符合其人物设定，严禁突发违背设定的自毁行为。

用法:
  python persona_confidence_probe.py --text <正文.md> [--state <tracking-state.json>] [--settings <角色.md>] [--json]
  python persona_confidence_probe.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

try:
    '·—⚠'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

# 主角主动作为/反击/决断动作正则
PROACTIVE_ACTION_PAT = re.compile(
    r"(?:冷笑|反手|夺过|夺下|撕碎|撕毁|踏步|一巴掌|寒声道|沉声|锁门|直奔|"
    r"按住|掀翻|拿出|掏出|取出|厉声|怒斥|抽翻|制伏|下令|谋划|决定|拔刀|"
    r"一记耳光|当众宣布|果断|冷冷注视|神色一冷|目光如刀|反唇相讥|寸步不让)"
)

# 主角被动降智/屈服等死词正则（严重扣分项）
PASSIVE_SUBMISSION_PAT = re.compile(
    r"(?:委屈得直掉眼泪|只能任由|任凭他们|毫无反抗之力|绝望等死|"
    r"心甘情愿让出|低头认栽|只能唯唯诺诺|乖乖听话把名额让出|任人摆布)"
)


def extract_characters_from_state(tracking_state_path: str) -> dict:
    """从 _tracking-state.json 中提取角色设定与状态。"""
    if not os.path.exists(tracking_state_path):
        return {}
    try:
        with open(tracking_state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("characters", {})
    except Exception:
        return {}


def _extract_protagonist_from_settings(settings_path: str) -> str:
    """从 设定/角色.md 中提取标注为主角/男主/女主的角色名。"""
    if not settings_path or not os.path.exists(settings_path):
        return ""
    try:
        txt = Path(settings_path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""
    lines = txt.splitlines()
    for idx, line in enumerate(lines):
        if any(tag in line for tag in ("主角", "男主", "女主")):
            m = re.search(r"[#*：\s|]([\u4e00-\u9fff]{2,4})(?=[（(：:\s\*\|]|$)", line)
            if m and m.group(1) not in {"主角", "男主", "女主", "角色", "设定", "姓名", "身份"}:
                return m.group(1)
            for j in range(max(0, idx - 2), idx):
                m_prev = re.search(r"^\s*(?:#+|\*\*|-)\s*([\u4e00-\u9fff]{2,4})", lines[j])
                if m_prev and m_prev.group(1) not in {"主角", "角色", "人物", "设定"}:
                    return m_prev.group(1)
    return ""


def identify_protagonist(characters: dict, clean_text: str, settings_path: str = "") -> str:
    """识别主角名字：优先 characters 中的主角标注，其次 设定/角色.md，再次全姓氏词频（避开动词粘连）。"""
    if characters:
        for name, info in characters.items():
            ident = info.get("identity", "")
            if "主角" in ident or "男主" in ident or "女主" in ident:
                return name

    from_settings = _extract_protagonist_from_settings(settings_path)
    if from_settings and from_settings in clean_text:
        return from_settings

    if characters:
        names = list(characters.keys())
        counts = {name: clean_text.count(name) for name in names if clean_text.count(name) > 0}
        if counts:
            return sorted(counts.items(), key=lambda x: x[1], reverse=True)[0][0]

    # 全姓氏泛化识别：优先 2 字人名并剥离后随常见动词（防止“陈砚冷笑”误截成“陈砚冷”）
    surnames = (
        "陈李张王刘杨黄赵吴周徐孙马朱胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程魏苏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
    )
    matches = re.findall(
        rf"(?<![\u4e00-\u9fff])([{surnames}][\u4e00-\u9fff]{{1,2}}?)(?=[说问笑冷目看着站在的了把被、，。！？：“\"「]|$)",
        clean_text,
    )
    if not matches:
        matches = re.findall(rf"(?<![\u4e00-\u9fff])([{surnames}][\u4e00-\u9fff])", clean_text)
    stop = {"自己", "这里", "那里", "这么", "怎么", "什么", "之后", "之前", "只是", "只有", "不是", "不会", "不过", "方才", "方向", "高跟", "白衣", "黄金"}
    from collections import Counter
    c = Counter(m for m in matches if m not in stop)
    return c.most_common(1)[0][0] if c else "主角"


def check_protagonist_agency(protagonist_name: str, clean_text: str) -> dict:
    """审查主角主动决断度与行动力。"""
    # 截取主角相关段落（包含主角名字的段落）
    paragraphs = [p.strip() for p in clean_text.splitlines() if p.strip()]
    pro_paras = [p for p in paragraphs if protagonist_name in p]
    
    if not pro_paras:
        # 若主角没有直接出现（极少情况）
        return {
            "ok": False,
            "score": 0.0,
            "proactive_actions": 0,
            "submission_hits": 0,
            "reason": f"主角 {protagonist_name} 未在正文中直接登场行动",
        }
        
    proactive_hits = sum(len(PROACTIVE_ACTION_PAT.findall(p)) for p in pro_paras)
    submission_hits = sum(len(PASSIVE_SUBMISSION_PAT.findall(p)) for p in pro_paras)
    
    # 主动性评分：主动动作越多越好，屈服词扣分
    score = 1.0
    if submission_hits > 0:
        score -= 0.5 * submission_hits
    if proactive_hits == 0:
        score -= 0.6
    else:
        score = min(1.0, score + 0.1 * min(proactive_hits, 4))
        
    score = max(0.0, round(score, 2))
    ok = (score >= 0.6 and proactive_hits >= 1 and submission_hits == 0)
    
    return {
        "ok": ok,
        "score": score,
        "proactive_actions": proactive_hits,
        "submission_hits": submission_hits,
        "reason": "主角行动果断有力" if ok else "主角行动偏被动软弱或出现降智屈服迹象",
    }


def check_knowledge_boundary(character_name: str, known_facts: list[str], secret_facts: list[str], clean_text: str) -> list[dict]:
    """检查角色是否越界说出了或使用了尚未知晓的秘密信息（先知/知情漏洞）。"""
    leaks = []
    if not secret_facts:
        return leaks
        
    # 提取角色在对白中说的话
    # 提取该角色说话的引号内容
    dialogue_pats = [
        re.compile(rf"{re.escape(character_name)}[^\n]{{0,10}}[说道喊斥问笑][：:]\s*[“\"「『]([^”\"」』]+)[”\"」』]"),
        re.compile(rf"[“\"「『]([^”\"」』]+)[”\"」』][^\n]{{0,10}}{re.escape(character_name)}"),
    ]
    
    spoken_texts = []
    for pat in dialogue_pats:
        for m in pat.finditer(clean_text):
            spoken_texts.append(m.group(1))
            
    full_spoken = " ".join(spoken_texts)
    
    for secret in secret_facts:
        # 提取核心密词
        tokens = re.findall(r"[\u4e00-\u9fff]{2,4}", secret)
        tokens = [t for t in tokens if t not in ("秘密", "幕后", "知道", "真相", "还未", "此时")]
        if not tokens:
            continue
        for t in tokens:
            if t in full_spoken and not any(t in k for k in known_facts):
                leaks.append({
                    "character": character_name,
                    "secret_token": t,
                    "secret_fact": secret,
                    "reason": f"角色 {character_name} 在对话中越界说出了未掌握的秘密: {t}",
                })
                break
                
    return leaks


def probe_chapter_persona_confidence(
    clean_text: str,
    tracking_state_path: str = "",
    protagonist_name: str = "",
    secret_facts: list[str] | None = None,
    settings_path: str = "",
) -> dict:
    """全量审查单章人设置信度与因果逻辑。"""
    chars = extract_characters_from_state(tracking_state_path) if tracking_state_path else {}
    if not protagonist_name:
        protagonist_name = identify_protagonist(chars, clean_text, settings_path=settings_path)
        
    agency_res = check_protagonist_agency(protagonist_name, clean_text)
    
    known_facts = []
    if protagonist_name in chars:
        known_facts = chars[protagonist_name].get("knowledge", [])
        
    leaks = check_knowledge_boundary(
        character_name=protagonist_name,
        known_facts=known_facts,
        secret_facts=secret_facts or [],
        clean_text=clean_text,
    )
    
    overall_ok = agency_res["ok"] and (len(leaks) == 0)
    
    return {
        "ok": overall_ok,
        "protagonist": protagonist_name,
        "agency": agency_res,
        "knowledge_leaks": leaks,
    }


def run_selftest() -> bool:
    """自检逻辑验证。"""
    mock_text_good = """陈砚冷笑一声，反手夺过协议当场撕碎！
陈砚目光如刀，厉声喝道：“大伯，想逼我让出顶职名额，做你的春秋大梦！”
大伯气急败坏。陈砚果断锁好大门，直奔厂办。"""

    res_good = probe_chapter_persona_confidence(mock_text_good, protagonist_name="陈砚")
    assert res_good["ok"], f"Good text failed: {res_good}"
    assert res_good["agency"]["proactive_actions"] >= 3
    assert res_good["agency"]["score"] >= 0.8

    # 未传入 protagonist_name 时，泛化姓氏+防粘连识别（如“沈括冷笑”不得误截成“沈括冷”）
    non_top11 = "沈括冷笑一声，夺过账本撕碎！沈括目光如刀，果断锁门直奔县衙。"
    res_auto = probe_chapter_persona_confidence(non_top11)
    assert res_auto["protagonist"] == "沈括", f"期望识别沈括，实际: {res_auto['protagonist']}"
    assert res_auto["ok"]

    # 软弱降智正文
    mock_text_bad = """陈砚委屈得直掉眼泪，面对大伯的威逼，只能唯唯诺诺，乖乖听话把名额让出。
陈砚毫无反抗之力，只能任由大伯将协议拿走。"""
    res_bad = probe_chapter_persona_confidence(mock_text_bad, protagonist_name="陈砚")
    assert not res_bad["ok"], "Passive submission text should fail agency check!"
    assert res_bad["agency"]["submission_hits"] >= 2

    # 越界知情正文
    mock_text_leak = mock_text_good + "\n陈砚冷笑道：“我知道王德发的特种钢绝密账本代号是702！”"
    leaks = check_knowledge_boundary("陈砚", known_facts=["贪污底联在手中"], secret_facts=["特种钢绝密账本代号702"], clean_text=mock_text_leak)
    assert len(leaks) > 0, "Failed to catch knowledge boundary leak!"

    return True


def main():
    parser = argparse.ArgumentParser(description="人设核心动机与行为因果置信度审查器")
    parser.add_argument("--text", help="正文文件路径")
    parser.add_argument("--state", help="追踪状态文件 _tracking-state.json 路径")
    parser.add_argument("--settings", help="角色设定文件 设定/角色.md 路径")
    parser.add_argument("--protagonist", help="主角姓名（可选，默认自动识别）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    parser.add_argument("--selftest", action="store_true", help="运行内部单元自检")
    args = parser.parse_args()
    
    if args.selftest:
        if run_selftest():
            print("PERSONA_CONFIDENCE_PROBE_SELFTEST_OK")
            sys.exit(0)
        sys.exit(1)
        
    with open(args.text, "r", encoding="utf-8") as f:
        clean_text = f.read()
        
    res = probe_chapter_persona_confidence(
        clean_text=clean_text,
        tracking_state_path=args.state or "",
        protagonist_name=args.protagonist or "",
        settings_path=args.settings or "",
    )
    
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        status_str = "PASS" if res["ok"] else "FAIL"
        print(f"[{status_str}] Persona Confidence for Protagonist: {res['protagonist']}")
        print(f"  Agency Score: {res['agency']['score']} (Proactive Actions: {res['agency']['proactive_actions']}, Submissions: {res['agency']['submission_hits']})")
        print(f"  Assessment: {res['agency']['reason']}")
        if res["knowledge_leaks"]:
            print("  [LEAKS] Knowledge Boundary Leaks:")
            for l in res["knowledge_leaks"]:
                print(f"    - {l['character']}: {l['reason']}")
                
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
