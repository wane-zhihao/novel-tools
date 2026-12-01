#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commercial_tension_probe.py — 七猫商业张力与文笔质量联合探针

基于七猫官方编辑桑葚《什么样的稿子会被一眼拒》与实测多轮签约/拒稿对比校准，
机械量化网文商业过签的核心指标与「文笔有待提升」高频硬伤：
  1. 开篇危机紧迫度（opening_urgency）：第 1 章前 200 字直入极端矛盾，前 500 字不可调和危机。
  2. 围观震惊与对手失态（crowd_reaction）：支持具象动作失态与生活化群像反应，避免硬凑单一成语。
  3. 章末断章悬念（cliffhanger_tension）：每章末尾卡在矛盾高潮或突发变故，严禁泄气收尾。
  4. 利益与痛感具体化（tangible_stakes）：具体数字、凭证、现实收益。
  5. 文笔防 AI 八股与排版硬伤（prose_quality）：
     - 孤立闭合引号换行（orphan_close_quotes）：禁止 `”` / `」` 单独占行；
     - AI 副词癖密度（slop_adverb_per_10k）：签约榜均值 1.6-7.5，超标即提示/阻断；
     - AI 反应套话轰炸（cliche_per_10k）：签约榜均值 0-3.7，严禁满篇“倒吸凉气/全场死寂/面如死灰”；
     - 对话占比与轮次底线（dialog_ratio / dialogue_turns）：防止退化为整章零对白的提纲转述体；
     - 章内相邻复述（adjacent_repeat_hits）：防补字数盲插造成前后几行重复同一事件；
     - 都市初期卡通失真（cartoon_hyperbole_hits）：防止早期都市文乱入武装直升机/战车索降。

用法:
  python commercial_tension_probe.py <正文文件或目录> [--json] [--chapter N]
  python commercial_tension_probe.py --selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# ─── 商业张力模式库 ────────────────────────────────────────────────────────────

# 极端危机与冲突信号（第 1 章前 200-500 字）
# 开篇冲突信号。
#
# **2026-11-29 补年代/职场题材**：原表几乎全是爽文/宅斗词
# （撕碎/退婚/跪下/扇耳光/抄家/休书…）。实测《冷启动验收书》第 1 章开篇：
#
#     三号床子又冒烟了。他把一张油印纸拍在床身导轨上，纸头四个字：事故责任。
#     “签了。”赵老三说，“吃刀过猛，闷车，你自己写清楚。”
#
# 这是**教科书级的强冲突**（逼签责任书 + 当众指控 + 清退压力），
# 却因为「事故责任」「签了」「赔钱」都不在旧表里，被判「前 500 字无直接危机」。
# 年代/职场题材的冲突靠**责任、程序、饭碗、赔偿**，不靠打脸爆点。
OPENING_CONFLICT_PAT = re.compile(
    # ---- 通用爽文/宅斗 ----
    r"撕碎|撕破|按手印|签字|抢走|逼迫|逐出|退婚|顶替|冒名|撤销|除名|"
    r"换名|跪下|扇|耳光|滚出去|陷害|克扣|打死|绝境|剥离|抽骨|废掉|"
    r"假账|亏空|死账|夺走|霸占|断绝关系|扫地出门|分家|毒打|砸烂|抄家|"
    r"离婚|休书|绿帽|喘息|抓奸|踹开|抵押|赔偿|认罪"
    # ---- 年代/职场/现实题材（2026-11-29 补）----
    r"|事故责任|责任认定|责任书|处分|停职|记过|清退|辞退|开除|下岗|待岗"
    r"|扣(?:奖金|工资|工分|口粮)|罚(?:款|钱|工)|赔钱|赔(?:偿|付)|摊派|背锅|顶罪"
    r"|签了|签个字|摁手印|画押|写检查|检讨书|通报|点名|问责|追责|追究"
    r"|不认|凭什么|谁认|赖账|翻脸|闹到|告到|厂部|车间主任|设备科|工艺卡"
    r"|调岗|降级|停发|不发|压着|卡着|不给|不给办|没资格|没编制|合同工"
)

# 泄气平淡式开篇信号（扣分项：环境、天气、历史漫长铺垫，不局限于首句第 0 字）
OPENING_FLAT_SETUP_PAT = re.compile(
    r"(?:^|\n|\s)(?:晨曦微露|阳光透过|那是一个|清晨的阳光|微风拂过|春暖花开|群山连绵|"
    r"在浩瀚的大陆|故事要从|众所周知|话说当年|历史悠久|这是一个关于|要说起这|"
    r"故事发生在|大千世界|天地玄黄|宇宙洪荒)"
)

# 对手失态与负面情绪破防信号（优先鼓励具象动作破防，兼容传统心理失态）
OPPONENT_BREAKDOWN_PAT = re.compile(
    r"手里.{0,8}(?:掉|滑|抖|洒|碎|捏)|筷子.{0,6}掉|茶杯.{0,6}摔|酒杯.{0,6}摔|"
    r"笑.{0,6}僵在|话卡在|话说到一半|支支吾吾|强撑.{0,4}笑|赔笑.{0,4}僵|"
    r"张了张嘴|喉咙发紧|后退了?半步|把手缩回|猛地站起|拍桌|摔门|泼了一裤腿|"
    r"脸色(?:煞白|惨白|铁青|骤变|铁黑|僵住|挂不住|难看|阴沉)|"
    r"双腿一软|面如死灰|冷汗涔涔|额头冒汗|瘫倒在地|浑身发抖|气急败坏|"
    r"难以置信|不敢置信|目眦欲裂|瞠目结舌|神色大变|吓得倒退|声音发颤|"
    r"如遭雷击|心头巨震|脑海嗡的一声|当场僵在原地|说不出话来|哑口无言|惊恐"
)

# 低幼陈旧老套切入点信号
LOW_STAKES_CLICHE_PAT = re.compile(
    r"(?:加(?:收)?(?:彩礼|要钱)|替(?:弟弟|小舅子)买(?:车|房)|还赌债)"
)

# 高概念利益与阶级绞杀痛感
HIGH_STAKES_CONFLICT_PAT = re.compile(
    r"专利|芯片|架构|自白|坏账|顶职|截留|涉贪|做空|断手|封杀|性命|生死|铁饭碗|亏空|暗账|认罪"
)

# 围观群众震惊反馈信号（兼容具体物理/行动反应，避免逼迫作者刷单一成语）
CROWD_SHOCK_PAT = re.compile(
    r"端着.{0,8}顿住|筷子悬在|交头接耳|低声议论|目光齐刷刷|看傻了|瞪大眼|愣在原地|"
    r"停下手里的|悄悄拿(?:出)?手机|倒吸一?口凉气|全场死寂|鸦雀无声|一片哗然|所有人惊呆|"
    r"满场惊骇|目瞪口呆|窃窃私语|炸开了锅|纷纷侧目|屏住呼吸|如见鬼魅|倒吸冷气|"
    r"满脸骇然|震动全场|无不骇然|惊呼出声|所有人都在看着|投去惊愕的目光|"
    r"惊骇的目光|满脸惊骇|惊愕|倒吸一口气|不敢相信自己的眼睛|倒吸凉气"
)

# 章末断章悬念信号（最后 160 字紧邻行动/变故/质问，以及末句未尽收束标点）
#
# **2026-11-29 补年代文信号**：原表几乎全是爽文/玄幻套路词
# （杀意/拔刀/嘴角勾起/魂飞魄散…），对年代文完全失效。实测三本年代书
# （冷启动验收书/逆袭/顶职）缺卡点率 77.8%/66.7%/66.7%——全部超 60% 阻断线，
# 而它们的章末明明有卡点：
#   · 「明早七点半，我挂轮试切。」        ← 行动承诺（时间+动作）
#   · 「转身回床子跟前站住。」            ← 行动姿态
#   · 「这床子的病，得一寸一寸刮出来。」  ← 决心宣言
# 一个都不在旧表里。年代文的悬念靠**未完成的行动与承诺**，不靠爆点词。
CLIFFHANGER_PAT = re.compile(
    r"[？！\?!]\s*[」”\"']?\s*$|"
    r"(?:……|\.\.\.)\s*[」”\"']?\s*$|"
    # ---- 通用爆点（爽文/玄幻）----
    r"(?:就在这时|恰在此时|猛然间?|骤然间?|突然间?|赫然|话音未落|话音刚落|下一刻|下一秒|"
    r"门外传来|门外猛地|屋里传来|一道冰冷的声音|身后|耳畔|脚步声骤停|轰然|"
    r"怎么可能|难道是|到底是谁|休想|找死|出事了|快跑|松手|你敢|竟敢|走着瞧|"
    r"嘴角勾起|冷笑一声|杀意|杀机|推门而入|踹开|破门|快步冲|脸色剧变|急促的|"
    r"一把抓住|一把按住|停在半空|悬在头顶|拔出|拔刀|拔枪|当啷一声|电话那头|"
    r"含恨闭眼|断了气息|头破血流|他可不是|赶紧前往|不知.{0,8}事|为什么那么兴奋)"
    # ---- 年代/现实题材：未完成的行动与承诺（2026-11-29 补）----
    r"|(?:明早|明天|明日|明儿|今晚|今夜|下午|后天|下个月|月底|年底|开春|明年)"
    r"[^。！？\n]{0,18}(?:[，,。]|$)"                 # 时间点 + 待办（「明早七点半，我挂轮试切」）
    r"|(?:转身|回头|站住|走过去|推开门|走出去|抬起头|蹲下|坐下|走进|回到)"
    r"[^。！？\n]{0,12}(?:跟前|面前|门口|床边|工位|床子|台前|院里)"  # 行动姿态收尾
    r"|(?:得一寸一寸|一点点|一步一步|早晚|迟早|总要|非.{0,6}不可|不能就这么)"
    r"[^。！？\n]{0,16}"                              # 决心/预告（「得一寸一寸刮出来」）
    r"|(?:还没|没有|尚未|等|待)[^。！？\n]{0,14}(?:完|到|来|定|核|查|说|答)"
    r"[^。！？\n]{0,10}$"                             # 悬而未决（「还没数出来」「等他核完」）
    r"|(?:谁|没人|有人)[^。！？\n]{0,12}(?:答|知道|说|敢|看见)"   # 无人应答/知情
    # ---- 线索指向 / 未解之谜（2026-11-29 再补）----
    r"|(?:还有|另有|剩下)[^。！？\n]{0,14}(?:手|人|事|条|笔|份|张)"  # 「还有一只他没看清的手」
    r"|(?:没看清|看不清|没见过|不认识|不明白|想不通|不对劲|不对头)"    # 认知缺口
    r"|(?:也是|同样是|同样是这|正是)[^。！？\n]{0,10}(?:月|日|年|天|人)"  # 线索指向（「日期也是这个月」）
)
TAIL_TERMINAL_PUNCT_RE = re.compile(r"[？！\?!…—][」”\"']?\s*$")

# 章末泄气平淡收尾信号（要求具体主角/当前场景入睡收尾，避免误伤对白中的“我娘睡了”）
FLAT_DROPOFF_PAT = re.compile(
    r"(?:上床|倒头|躺下|躺在床上|回房|回宿舍|合衣|关灯)[^。！？\n]{0,14}(?:睡了|睡觉|入睡|睡去|合眼|沉沉睡去)|"
    r"一切归于平静|各自散去|洗漱完毕|静静看着天花板|"
    r"今天先这样|事情总算办完|舒了一口气|明天再说"
)

# 具体利益/财物/凭证信号
TANGIBLE_REWARD_PAT = re.compile(
    r"\d+\s*(?:元|块|万|两|文|斤|尺|亩|株|阶|张|条|本|间|座)|"
    r"大团结|存折|支票|黑卡|房本|地契|借条|印章|公章|红头文件|"
    r"任命书|工牌|介绍信|调令|灵石|神丹|仙草|法宝|至尊骨|重瞳|股权|合同|协议"
)

# ─── 文笔与排版反 AI 味检测库 ─────────────────────────────────────────────────

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DIALOG_SPAN_RE = re.compile(r"[“\"「][^”\"\n」]{1,400}[”\"」]")
ORPHAN_CLOSE_QUOTE_RE = re.compile(r"^\s*[”」]\s*$", re.MULTILINE)
REPEAT_PUNCT_RE = re.compile(r"([。，、；：]{2,}|[！!]{4,}|[？\?]{4,}|—{4,})")

# 实测对比：《警报！真龙出狱！》1.59/万字，《盖世神医》3.75/万字，败稿高达 30.07/万字
PROSE_SLOP_ADVERB_PAT = re.compile(
    r"(?:猛地|骤然|缓缓|渗出|纹丝不动|若有若无|咬紧牙关|化作|踉跄|扑面而来)"
)

# 实测对比：8 本签约榜全在 0.00–3.78/万字（每章 <=2 处），败稿达 29.49/万字（每章高达 11 处）
PROSE_REACTION_CLICHE_PAT = re.compile(
    r"(?:全场死寂|倒吸一?口凉气|眼珠子|冷汗|如死狗|筛糠|瞳孔骤|嘴角勾起|"
    r"轰然|五雷轰顶|面如死灰|魂飞魄散|戛然而止|落针可闻)"
)

# 直白情绪概括（Tell don't show：直接说“感到十分愤怒/哭得很伤心”而非展示生理动作或言行）
EMOTION_TELL_PAT = re.compile(
    r"(?:感到|觉得|内心|心里|心中)(?:一阵|十分|非常|极其|格外|无比|莫名)?(?:愤怒|悲伤|伤心|难过|委屈|害怕|恐惧|紧张|高兴|开心|兴奋|绝望|沮丧|焦急|欣慰|感动)|"
    r"(?:哭|笑|怒|悲|喜|怕)得(?:很|非常|十分|极其)?(?:伤心|难过|惨|开心|大声|厉害)|"
    r"(?:内心|心中|心里)充满了(?:愤怒|恐惧|希望|绝望|感激|怨恨|喜悦|悲痛|敬畏|愧疚)"
)

# 都市现实感失真（早期现代都市文乱入重装军械与玄幻卡通战车）
URBAN_CARTOON_HYPERBOLE_PAT = re.compile(
    r"(?:武装直升机|重型装甲|黄金战车|黑龙战机|机枪扫射|钛合金战车)"
)

# 具象感官与微动作细节（用于温和识别干瘪提纲化叙事，只做提示不直接硬阻断）
SENSORY_DETAIL_PAT = re.compile(
    r"冰凉|滚烫|发烫|刺骨|灼热|潮湿|粗糙|黏腻|发粘|干涩|酸痛|发麻|发紧|发酸|"
    r"铁锈|焦糊|霉味|油烟|汗臭|茶香|血腥|刺鼻|沙哑|嘶哑|低沉|清脆|吱呀|咯吱|哐当|咔嚓|啪嗒|"
    r"泛黄|斑驳|龟裂|昏暗|刺眼|苍白|涨红|发青|发颤|攥紧|指节|咽了?口?唾?沫|喉结|吞咽|"
    r"渗血|血丝|汗珠|青筋|颤抖|微颤|发白|凉意|热气|腥甜|苦涩|呛咳|抽搐|"
    r"脚步声|呼吸|心跳|眉头|指尖|掌心|冷风|雨水|茶水|灯光|烟味|酒气|汗水"
)

_COMMON_SURNAMES = (
    "陈李张王刘杨黄赵吴周徐孙马朱胡郭何林高罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程魏苏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤"
)
_OPENING_STOP_CHARS = "说问叫笑喊道看站在坐走来去进出拿递拍抢撕抽甩砸骂哭冷哼皱咬盯瞪听转低抬伸掀夺扯和与跟对向给从把被的了着过"
_OPENING_NAME_RE = re.compile(
    rf"(?<![\u4e00-\u9fff])([{_COMMON_SURNAMES}][^\W\d_{_OPENING_STOP_CHARS}，。！？：；、“”\"「」『』（）()\s]{{1,2}})(?=[{_OPENING_STOP_CHARS}，。！？：；、“”\"「」『』（）()\s]|$)"
)
_OPENING_NON_NAMES = {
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


def _detect_adjacent_repeats(clean_text: str) -> dict:
    """检测相邻 6 段内非对话叙述层的近距事件复述（如盲插补字导致同段意思重说两遍）。"""
    from difflib import SequenceMatcher

    paras = [p.strip() for p in re.split(r"\n\s*\n+", clean_text) if p.strip()]
    norm_paras: list[str] = []
    for p in paras:
        narr = DIALOG_SPAN_RE.sub("", p).strip()
        narr = re.sub(r"[^\u4e00-\u9fff]", "", narr)
        norm_paras.append(narr)

    blocking_repeats: list[str] = []
    advisory_repeats: list[str] = []
    seen: set[str] = set()
    for i, a in enumerate(norm_paras):
        if len(a) < 16 or re.search(r"^[第][一二三四五六七八九十百千]", a):
            continue
        sub5 = a[:5]
        if sum(1 for np in norm_paras if sub5 in np) > 3:
            continue
        window_end = min(len(norm_paras), i + 7)
        for j in range(i + 1, window_end):
            b = norm_paras[j]
            if len(b) < 16:
                continue
            sm = SequenceMatcher(None, a, b, autojunk=False)
            b2 = [a[bl.a:bl.a + bl.size] for bl in sm.get_matching_blocks() if bl.size >= 2]
            b4 = [x for x in b2 if len(x) >= 4]
            max_blk = max((len(x) for x in b2), default=0)
            tot2 = sum(len(x) for x in b2)
            ratio = tot2 / max(min(len(a), len(b)), 1)
            gap = j - i
            label = "、".join(b4[:2]) if b4 else (b2[0] if b2 else "")
            if not label or label in seen:
                continue
            if max_blk >= 10:
                seen.add(label)
                blocking_repeats.append(label)
            elif gap <= 5 and len(b4) >= 2 and tot2 >= 12:
                if ratio >= 0.55:
                    seen.add(label)
                    blocking_repeats.append(label)
                elif ratio >= 0.40:
                    seen.add(label)
                    advisory_repeats.append(label)
    return {"blocking": blocking_repeats, "advisory": advisory_repeats}


def _max_bare_dialogue_streak(clean_text: str) -> int:
    """统计连续无动作/神态描写的纯裸对话段最大长度。"""
    paras = [p.strip() for p in re.split(r"\n+", clean_text) if p.strip()]
    best = 0
    cur = 0
    for p in paras:
        if re.match(r'^[「“"][^」”"\n]+[」”"][。！？…\.\?!]?$', p):
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def _opening_preamble_cjk(clean_text: str) -> int:
    """计算开篇进入首个对话或具体冲突/动作动词前的纯旁白中文字数。"""
    paras = [p.strip() for p in re.split(r"\n+", clean_text) if p.strip()]
    chars = 0
    for p in paras:
        if "“" in p or "「" in p or '"' in p:
            break
        if re.search(r"[说道喊问骂笑哭冷哼嗤拍甩砸踹抓抽瞪跪撕逼抢]", p):
            break
        chars += len(CJK_RE.findall(p))
    return chars


def _opening_named_characters(snippet: str) -> list[str]:
    """统计开篇片段中的非重复人名候选，过滤常见双字词与后缀动词误抓。"""
    seen: set[str] = set()
    names: list[str] = []
    for m in _OPENING_NAME_RE.finditer(snippet):
        w = m.group(1)
        if w in _OPENING_NON_NAMES:
            continue
        if w not in seen:
            seen.add(w)
            names.append(w)
    return names


def analyze_prose_quality(text: str, chapter_num: int = 1, genre: str = "") -> dict:
    """分析单章正文的文笔、对白质感、AI 套话密度、情绪直说、乱码与排版完整度。"""
    clean = re.sub(r"^#.*$", "", text, flags=re.MULTILINE).strip()
    cjk_chars = len(CJK_RE.findall(clean))

    orphan_quotes = len(ORPHAN_CLOSE_QUOTE_RE.findall(clean))
    fffd_count = clean.count("\ufffd")
    rep_punct_hits = [m.group(0) for m in REPEAT_PUNCT_RE.finditer(clean)]

    dialog_spans = DIALOG_SPAN_RE.findall(clean)
    dialog_cjk = sum(len(CJK_RE.findall(s)) for s in dialog_spans)
    dialog_ratio = round(dialog_cjk / max(cjk_chars, 1), 3)
    dialogue_turns = len(dialog_spans)
    bare_dlg_streak = _max_bare_dialogue_streak(clean)

    slop_adv_hits = [m.group(0) for m in PROSE_SLOP_ADVERB_PAT.finditer(clean)]
    slop_adv_per_10k = round(len(slop_adv_hits) / max(cjk_chars, 1) * 10000, 2)

    cliche_hits = [m.group(0) for m in PROSE_REACTION_CLICHE_PAT.finditer(clean)]
    cliche_per_10k = round(len(cliche_hits) / max(cjk_chars, 1) * 10000, 2)

    emo_tell_hits = [m.group(0) for m in EMOTION_TELL_PAT.finditer(clean)]
    emo_tell_per_10k = round(len(emo_tell_hits) / max(cjk_chars, 1) * 10000, 2)

    cartoon_hits = [m.group(0) for m in URBAN_CARTOON_HYPERBOLE_PAT.finditer(clean)]
    rep_res = _detect_adjacent_repeats(clean)
    adjacent_repeats = rep_res["blocking"]
    adjacent_repeat_advisories = rep_res["advisory"]

    paras = [p.strip() for p in re.split(r"\n\s*\n+", clean) if p.strip()]
    one_line_narr = sum(
        1 for p in paras
        if not DIALOG_SPAN_RE.search(p) and len(CJK_RE.findall(p)) <= 32 and p.count("，") <= 1
    )
    choppy_ratio = round(one_line_narr / max(len(paras), 1), 3)

    prose_blocking: list[str] = []
    prose_advisory: list[str] = []

    # 1. 孤立闭合引号换行 & U+FFFD 乱码：客观排版/编码硬伤，任何长度下零容忍
    if orphan_quotes > 0:
        prose_blocking.append(
            f"第{chapter_num}章存在 {orphan_quotes} 处孤立闭合引号（”/」单独占行），属于排版断句硬伤"
        )
    if fffd_count > 0:
        prose_blocking.append(
            f"第{chapter_num}章存在 {fffd_count} 处 U+FFFD () 乱码字符，投稿必被技术退回"
        )
    if len(rep_punct_hits) >= 5:
        prose_blocking.append(
            f"第{chapter_num}章存在 {len(rep_punct_hits)} 处异常连续重复标点（{', '.join(rep_punct_hits[:3])}）"
        )
    elif len(rep_punct_hits) >= 2:
        prose_advisory.append(
            f"第{chapter_num}章存在 {len(rep_punct_hits)} 处疑似误输入重复标点（{', '.join(rep_punct_hits[:3])}）"
        )

    # 统计阈值仅对成章正本（cjk >= 1000）生效，避免误伤短测样本
    if cjk_chars >= 1000:
        # 2. 对白缺失退化成纲要转述体
        if dialog_ratio < 0.07 or dialogue_turns < 6:
            prose_blocking.append(
                f"第{chapter_num}章对话严重缺失（对话占比 {dialog_ratio:.1%}，共 {dialogue_turns} 轮；"
                f"签约样本≥12%且≥19轮），已退化为大纲式干瘪转述"
            )
        # 2b. 连续纯裸对话段（无动作/神态/心理细节描写）
        if bare_dlg_streak >= 9:
            prose_blocking.append(
                f"第{chapter_num}章连续 {bare_dlg_streak} 段为纯对话且无任何动作/神态节拍，"
                f"极易被编辑点名「纯对话、毫无细节描写」"
            )
        elif bare_dlg_streak >= 7:
            prose_advisory.append(
                f"第{chapter_num}章连续 {bare_dlg_streak} 段纯对话，建议每隔 3–5 句穿插人物微动作与环境反应"
            )
        # 3. AI 副词癖过载（签约样本 1.6–7.5/万字，仅单个别玄幻达 18.1）
        if slop_adv_per_10k >= 20.0 and len(slop_adv_hits) >= 4:
            prose_blocking.append(
                f"第{chapter_num}章 AI 副词癖过载（骤然/缓缓/猛地/化作等 {len(slop_adv_hits)} 处，"
                f"密度 {slop_adv_per_10k}/万字 ≥ 20.0；签约样本均值 1.6–7.5），需改为具体人物动作"
            )
        elif slop_adv_per_10k >= 12.0 and len(slop_adv_hits) >= 3:
            prose_advisory.append(
                f"第{chapter_num}章 AI 副词偏密（{slop_adv_per_10k}/万字），建议删去「缓缓/骤然/猛地」"
            )
        # 4. 反应套话轰炸（签约样本 0–2 处/章；5 处及以上且 >=16/万字阻断）
        if len(cliche_hits) >= 5 and cliche_per_10k >= 16.0:
            prose_blocking.append(
                f"第{chapter_num}章高频反应套话堆砌（{len(cliche_hits)} 处，{cliche_per_10k}/万字；"
                f"命中 {', '.join(list(dict.fromkeys(cliche_hits))[:4])}），"
                f"请改用生活化动作与神态反应（如手抖泼茶、笑声僵住、赔笑发颤）"
            )
        elif len(cliche_hits) >= 3:
            prose_advisory.append(
                f"第{chapter_num}章反应套话达 {len(cliche_hits)} 处（建议 ≤2 处）"
            )
        # 4b. Tell-don't-show 直白情绪概括
        if len(emo_tell_hits) >= 4 or (len(emo_tell_hits) >= 3 and emo_tell_per_10k >= 10.0):
            prose_blocking.append(
                f"第{chapter_num}章直白情绪概括过多（{len(emo_tell_hits)} 处，命中 {', '.join(list(dict.fromkeys(emo_tell_hits))[:3])}），"
                f"请用生理反应、动作或反问代替「感到非常愤怒/哭得很伤心」"
            )
        elif len(emo_tell_hits) >= 2:
            prose_advisory.append(
                f"第{chapter_num}章出现 {len(emo_tell_hits)} 处直白情绪概括（{', '.join(emo_tell_hits[:2])}），建议改为 Show-don't-tell 动作细节"
            )
        # 5. 相邻段盲插复述
        if adjacent_repeats:
            prose_blocking.append(
                f"第{chapter_num}章存在近距事件复述（相邻段落出现重复片段「{adjacent_repeats[0]}」），"
                f"疑似生硬插段导致重复或时序倒错"
            )
        elif adjacent_repeat_advisories:
            prose_advisory.append(
                f"第{chapter_num}章存在疑似近距同义复述（{adjacent_repeat_advisories[0]}），建议复核是否重复表达"
            )
        # 6. 都市初期卡通化军械失真
        if genre in ("shuangwen", "niandai", "dushi", "") and len(cartoon_hits) >= 2 and chapter_num <= 10:
            prose_advisory.append(
                f"第{chapter_num}章前期都市场景出现浮夸军械词（{', '.join(cartoon_hits[:3])}），"
                f"易触发七猫编辑「夸张失真无法代入」评语，建议改用现代商战/人脉/医术实感压迫"
            )
        # 7. 一句一行碎段提纲体警告
        if choppy_ratio >= 0.72 and dialogue_turns < 15:
            prose_advisory.append(
                f"第{chapter_num}章碎段独行占比过高（{choppy_ratio:.0%}）且缺少对话交锋，呈现明显提纲感"
            )

    sensory_hits = [m.group(0) for m in SENSORY_DETAIL_PAT.finditer(clean)]
    sensory_per_10k = round(len(sensory_hits) / max(cjk_chars, 1) * 10000, 2)
    if cjk_chars >= 1500 and len(sensory_hits) == 0 and (
        dialog_ratio < 0.12 or choppy_ratio >= 0.55 or slop_adv_per_10k >= 8.0
    ):
        prose_advisory.append(
            f"第{chapter_num}章缺乏具象感官与微动作细节（感官词 0 处），"
            f"建议补充触觉/声音/气味或人物微动作以防叙事干瘪"
        )

    return {
        "cjk_chars": cjk_chars,
        "orphan_close_quotes": orphan_quotes,
        "fffd_count": fffd_count,
        "repeat_punct_count": len(rep_punct_hits),
        "dialog_ratio": dialog_ratio,
        "dialogue_turns": dialogue_turns,
        "bare_dialogue_streak_max": bare_dlg_streak,
        "slop_adverb_count": len(slop_adv_hits),
        "slop_adverb_per_10k": slop_adv_per_10k,
        "reaction_cliche_count": len(cliche_hits),
        "reaction_cliche_per_10k": cliche_per_10k,
        "emotion_telling_count": len(emo_tell_hits),
        "emotion_telling_per_10k": emo_tell_per_10k,
        "sensory_detail_count": len(sensory_hits),
        "sensory_detail_per_10k": sensory_per_10k,
        "adjacent_repeat_hits": adjacent_repeats + adjacent_repeat_advisories,
        "adjacent_repeat_blocking": adjacent_repeats,
        "cartoon_hyperbole_hits": cartoon_hits,
        "choppy_outline_ratio": choppy_ratio,
        "prose_blocking_reasons": prose_blocking,
        "prose_advisory_reasons": prose_advisory,
    }


def analyze_chapter_text(
    text: str,
    chapter_num: int = 1,
    book_title: str = "",
    genre: str = "",
) -> dict:
    """分析单章正文的商业张力、情绪反差、断章留存与文笔质量。"""
    clean = re.sub(r"^#.*$", "", text, flags=re.MULTILINE).strip()

    # 1. 开篇危机检测（主要针对第 1 章）
    opening_500 = clean[:500]
    opening_350 = clean[:350]

    conflict_pos = -1
    conflict_match = OPENING_CONFLICT_PAT.search(opening_500)
    if conflict_match:
        conflict_pos = conflict_match.start()

    flat_setup_match = OPENING_FLAT_SETUP_PAT.search(opening_350)
    preamble_cjk = _opening_preamble_cjk(clean) if chapter_num == 1 else 0
    opening_chars = _opening_named_characters(opening_500) if chapter_num == 1 else []

    opening_urgency = {
        "conflict_pos": conflict_pos,
        "conflict_in_200": conflict_pos != -1 and conflict_pos <= 200,
        "conflict_in_500": conflict_pos != -1 and conflict_pos <= 500,
        "flat_setup_detected": bool(flat_setup_match),
        "opening_preamble_cjk": preamble_cjk,
        "opening_character_count": len(opening_chars),
        "opening_characters": opening_chars[:10],
        "score": 100 if (conflict_pos != -1 and conflict_pos <= 200 and not flat_setup_match and preamble_cjk < 150) else (
            70 if (conflict_pos != -1 and conflict_pos <= 500 and preamble_cjk < 220) else 30
        )
    }

    # 2. 围观群众与对手失态检测
    opponent_hits = [m.group(0) for m in OPPONENT_BREAKDOWN_PAT.finditer(clean)]
    crowd_hits = [m.group(0) for m in CROWD_SHOCK_PAT.finditer(clean)]
    reaction_total = len(opponent_hits) + len(crowd_hits)

    crowd_reactions = {
        "opponent_count": len(opponent_hits),
        "crowd_count": len(crowd_hits),
        "total_reactions": reaction_total,
        "sample_hits": (opponent_hits + crowd_hits)[:5],
        "ok": reaction_total >= (1 if chapter_num <= 3 else 0)
    }

    # 3. 章末断章悬念检测（聚焦最后 160 字高潮/突发变故 + 末尾未尽语气标点）
    tail_250 = clean[-250:] if len(clean) >= 250 else clean
    tail_160 = clean[-160:] if len(clean) >= 160 else clean
    tail_120 = clean[-120:] if len(clean) >= 120 else clean
    tail_last90 = clean[-90:] if len(clean) >= 90 else clean

    cliffhanger_hits = [m.group(0) for m in CLIFFHANGER_PAT.finditer(tail_160)]
    if TAIL_TERMINAL_PUNCT_RE.search(tail_last90) and "末句悬停标点" not in cliffhanger_hits:
        cliffhanger_hits.append("末句悬停标点")
    flat_dropoff_hit = FLAT_DROPOFF_PAT.search(tail_120)

    has_cliffhanger = len(cliffhanger_hits) > 0 and not flat_dropoff_hit
    cliffhanger = {
        "has_cliffhanger": has_cliffhanger,
        "flat_dropoff": bool(flat_dropoff_hit),
        "cliffhanger_hits": cliffhanger_hits[:3],
        "tail_snippet": tail_250[-80:].strip()
    }

    # 4. 具象利益与财物奖励
    reward_hits = [m.group(0) for m in TANGIBLE_REWARD_PAT.finditer(clean)]
    tangible = {
        "reward_count": len(reward_hits),
        "sample_rewards": reward_hits[:5]
    }

    # 5. 文笔防 AI 八股与排版硬伤分析
    prose = analyze_prose_quality(text, chapter_num=chapter_num, genre=genre)

    # 综合评估评级
    blocking_reasons = []
    advisory_reasons: list[str] = []
    if chapter_num == 1:
        if not opening_urgency["conflict_in_500"]:
            blocking_reasons.append("第1章前500字无直接危机/矛盾冲突（七猫开篇大忌：平铺叙事）")
        if opening_urgency["flat_setup_detected"]:
            blocking_reasons.append("第1章开头存在大段天气/风景/背景说明套话（开篇泄气）")
        if preamble_cjk >= 220:
            blocking_reasons.append(f"第1章开篇连续 {preamble_cjk} 字纯旁白未进入对话或人物动作（开篇切入过慢）")
        if len(opening_chars) >= 7:
            advisory_reasons.append(
                f"第1章前500字出场人物候选达 {len(opening_chars)} 个（{', '.join(opening_chars[:6])}），警惕开篇人名过载导致读者脸盲"
            )
        if LOW_STAKES_CLICHE_PAT.search(clean[:600]) and not HIGH_STAKES_CONFLICT_PAT.search(clean[:1500]):
            blocking_reasons.append("第1章切入点涉嫌低幼同质化老梗（单纯加彩礼买车还赌债），缺少高概念利益绞杀与致命痛感（七猫编辑一眼拒）")
        if book_title:
            for hook_role in ["小姑", "白月光", "女帝", "师尊", "千金", "女总裁"]:
                if hook_role in book_title and hook_role not in clean:
                    blocking_reasons.append(f"书名核心买点人物「{hook_role}」未在第1章登场（编辑大忌：核心看点严重滞后）")

    # **围观震惊流只对爽文硬性要求**（2026-11-29 修）。
    # 原实现无条件要求「前 3 章必须有配角震惊/对手破防」，而这是**爽文模板**
    # 的判据（打脸要有围观者震惊，爽感才落地）。
    # 年代文（niandai）的反击靠**数据、程序、记录**说服人——
    # 实测《冷启动验收书》《顶职》都因此被判阻断（第 1/2/3 章），
    # 而它们的爽点是「卡尺三测报出包角不足」「拿记录本对账」，
    # 本来就不该有围观震惊。
    # 现在：爽文（shuangwen）仍硬性要求；年代文降为 advisory（提示有则更好，
    # 没有不阻断）；其它题材沿用原判定。
    if chapter_num <= 3 and reaction_total == 0:
        if genre == "niandai":
            advisory_reasons.append(
                f"第{chapter_num}章没有配角反应或对手失态（年代文不强制围观震惊流；"
                f"若想增强爽感，可加一句现场反应，如「几个人同时停了手」）")
        else:
            blocking_reasons.append(f"第{chapter_num}章缺少配角震惊反馈或对手破防描写（围观震惊流缺失，爽感不落地）")

    if cliffhanger["flat_dropoff"]:
        blocking_reasons.append(f"第{chapter_num}章章末出现日常化洗漱睡觉等泄气收尾（读者流失毒点：章末无悬念）")
    elif not has_cliffhanger:
        advisory_reasons.append(f"第{chapter_num}章章末缺少明确卡点或突发悬念钩子，建议停在反转/危机/对峙节拍上")

    status = "pass" if not blocking_reasons else "block"
    prose_status = "pass" if not prose["prose_blocking_reasons"] else "block"

    return {
        "chapter": chapter_num,
        "words": len(clean.replace(" ", "").replace("\n", "")),
        "status": status,
        "prose_status": prose_status,
        "opening_urgency": opening_urgency,
        "crowd_reactions": crowd_reactions,
        "cliffhanger": cliffhanger,
        "tangible_stakes": tangible,
        "prose_quality": prose,
        "blocking_reasons": blocking_reasons,
        "advisory_reasons": advisory_reasons,
        "prose_blocking_reasons": prose["prose_blocking_reasons"],
        "prose_advisory_reasons": prose["prose_advisory_reasons"],
    }


def _detect_cross_chapter_repeats(chapter_entries: list[tuple[int, str]]) -> list[str]:
    """检测全书跨章套路复读（>=3章末段重复同句式、或章节副标题重复）。"""
    warnings: list[str] = []
    if len(chapter_entries) < 3:
        return warnings

    gram_chapters: dict[str, set[int]] = {}
    title_chapters: dict[str, list[int]] = {}
    for ch_num, raw_text in chapter_entries:
        first_line = next((ln.strip() for ln in raw_text.splitlines() if ln.strip().startswith("#")), "")
        tm = re.search(r"第\s*\d+\s*章\s*[：:·\s]+([^\n#]{2,24})", first_line)
        if tm:
            tname = re.sub(r"\s+", "", tm.group(1))
            if len(tname) >= 2:
                title_chapters.setdefault(tname, []).append(ch_num)

        clean = re.sub(r"^#.*$", "", raw_text, flags=re.MULTILINE).strip()
        tail = re.sub(r"[^\u4e00-\u9fff]", "", clean[-200:])
        if len(tail) < 12:
            continue
        for g in {tail[i:i + 7] for i in range(0, len(tail) - 6)}:
            gram_chapters.setdefault(g, set()).add(ch_num)

    for tname, chs in sorted(title_chapters.items()):
        if len(chs) >= 2:
            warnings.append(f"章节标题「{tname}」在第 {','.join(str(c) for c in chs[:5])} 章重复出现")

    rep_grams = sorted(
        [(g, sorted(chs)) for g, chs in gram_chapters.items() if len(chs) >= 3],
        key=lambda x: (-len(x[1]), x[0]),
    )
    kept: list[tuple[str, list[int]]] = []
    for g, chs in rep_grams:
        if any(g in prev_g or prev_g in g for prev_g, _ in kept):
            continue
        kept.append((g, chs))
        if len(kept) >= 3:
            break
    for g, chs in kept:
        warnings.append(
            f"第 {','.join(str(c) for c in chs[:6])} 章结尾反复使用相同卡点句式（「{g}」），警惕套路疲劳"
        )
    return warnings


def analyze_book_dir(book_dir: Path, genre: str = "", book_title: str = "") -> dict:
    """批量扫描某本书的全部正文章节。"""
    body_dir = book_dir / "正文" if (book_dir / "正文").is_dir() else book_dir
    files = sorted(body_dir.glob("第*.md"))
    if not files:
        files = sorted(body_dir.glob("*.md"))

    st_file = book_dir / "_pipeline" / "state.json"
    if st_file.is_file():
        try:
            st_data = json.loads(st_file.read_text(encoding="utf-8"))
            book_title = book_title or (st_data.get("book") or "")
            genre = genre or (st_data.get("genre") or "")
        except Exception:
            pass

    results = []
    chapter_entries: list[tuple[int, str]] = []
    overall_blocking = []
    prose_blocking = []
    advisories: list[str] = []
    cliff_miss_chs: list[int] = []

    for f in files:
        if f.name.startswith("_") or f.name in {"relay.md", "简介.md"}:
            continue
        if "_原稿_" in f.name or f.name.endswith("~"):
            continue
        m = re.search(r"(?:ch|第)\s*0*(\d{1,4})", f.name, re.I)
        if not m:
            continue
        ch_num = int(m.group(1))
        try:
            content = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            content = f.read_text(encoding="gb18030", errors="replace")

        chapter_entries.append((ch_num, content))
        res = analyze_chapter_text(content, ch_num, book_title=book_title, genre=genre)
        res["file"] = f.name
        results.append(res)
        if not res["cliffhanger"]["has_cliffhanger"]:
            cliff_miss_chs.append(ch_num)
        for r in res["blocking_reasons"]:
            overall_blocking.append({"chapter": ch_num, "file": f.name, "reason": r})
        for r in res["prose_blocking_reasons"]:
            prose_blocking.append({"chapter": ch_num, "file": f.name, "reason": r})
        for a in (res.get("advisory_reasons") or []) + (res.get("prose_advisory_reasons") or []):
            advisories.append(a)

    trope_repeat_warnings = _detect_cross_chapter_repeats(chapter_entries)
    advisories.extend(trope_repeat_warnings)

    total_chs = len(results)
    cliff_miss_rate = round(len(cliff_miss_chs) / max(total_chs, 1), 3)
    if total_chs >= 4 and cliff_miss_rate >= 0.6:
        overall_blocking.append({
            "chapter": cliff_miss_chs[0],
            "file": "(book)",
            "reason": (
                f"全书 {len(cliff_miss_chs)}/{total_chs} 章（{cliff_miss_rate:.0%}）章末缺少明确卡点悬念"
                f"（第 {','.join(str(x) for x in cliff_miss_chs[:6])} 章），极易被编辑判定为「卡点不足/缺乏期待感」"
            ),
        })

    return {
        "status": "pass" if not overall_blocking else "block",
        "prose_status": "pass" if not prose_blocking else "block",
        "total_chapters": total_chs,
        "cliffhanger_miss_rate": cliff_miss_rate,
        "cliffhanger_miss_chapters": cliff_miss_chs,
        "blocking_count": len(overall_blocking),
        "prose_blocking_count": len(prose_blocking),
        "blocking": overall_blocking,
        "prose_blocking": prose_blocking,
        "trope_repeat_warnings": trope_repeat_warnings,
        "advisory_reasons": advisories,
        "chapters": results
    }


def selftest() -> int:
    """自检函数：验证正反样本、断章严格卡点及防 AI 套话文笔检测能力。"""
    bad_sample = """# 第001章 阳光正好

晨曦微露，春暖花开，那是一个风和日丽的早晨。
陈砚走在青石板小路上，呼吸着新鲜的空气。
红星轧钢厂有着上万名工人，始建于上世纪五十年代。
陈砚走进厂区，领了表格，坐在椅子上开始登记。
一天的时间很快过去了，陈砚回到宿舍洗漱完毕，躺在床上沉沉睡去。
"""
    bad_res = analyze_chapter_text(bad_sample, 1)
    assert bad_res["status"] == "block", f"坏样本必须被阻断，实际结果: {bad_res}"
    assert bad_res["opening_urgency"]["flat_setup_detected"] is True
    assert bad_res["cliffhanger"]["flat_dropoff"] is True
    assert len(bad_res["blocking_reasons"]) >= 2

    good_sample_1 = """# 第001章 撕毁协议

大伯将那份转让铁饭碗的协议狠狠拍在桌上，指着陈砚的鼻子厉声逼迫：“今天这个手印你按也得按，不按也得按！否则老子砸烂你的铺盖，把你和那个病秧子妹妹一起扫地出门！”
堂弟陈志强在一旁冷笑不止，手里玩弄着原本属于陈砚的录取介绍信。
陈砚没接话，伸手一把攥住协议边缘，在众人愕然的视线里当场扯成两半。
“想霸占我爸拿命换来的工位？下辈子吧。”
大伯握着茶缸的手一抖，滚烫的茶水全泼在了自己裤腿上，笑声彻底僵在了脸上。
门外风声急促，保卫科几道手电光柱直直晃了进来！
"""
    good_res_1 = analyze_chapter_text(good_sample_1, 1)
    assert good_res_1["status"] == "pass", f"好样本1必须通过，实际: {good_res_1['blocking_reasons']}"
    assert good_res_1["opening_urgency"]["conflict_in_200"] is True
    assert good_res_1["crowd_reactions"]["ok"] is True
    assert good_res_1["cliffhanger"]["has_cliffhanger"] is True

    good_sample_3 = """# 第003章 当众翻盘

全厂几百名工友里三层外三层围在厂办门口。
大伯的茶碗咣当掉在水泥地上摔得粉碎，王主任话卡在半截，支支吾吾抬不起头来。
陈砚三分钟心算直接报出三万两千元假账亏空，铁证如山。
门口端着搪瓷缸的老师傅手一顿，围观的工友们瞬间交头接耳起来，目光齐刷刷钉在王主任身上！
厂长当场拍板，补发安家费五百元！
陈砚接过红头任命书，正要离开，门外猛地传来一声凄厉的尖叫：“杀人啦！保卫科出事了！”
"""
    good_res_3 = analyze_chapter_text(good_sample_3, 3)
    assert good_res_3["status"] == "pass", f"好样本3必须通过，实际: {good_res_3['blocking_reasons']}"
    assert good_res_3["crowd_reactions"]["ok"] is True
    assert good_res_3["cliffhanger"]["has_cliffhanger"] is True

    cliche_bad_sample = """# 第001章 订婚加彩礼
丈母娘将茶杯砸在陆鸣脚边，厉声逼迫：“今天你必须加收彩礼三十万给小舅子买车还赌债，否则立刻滚出去！”
富二代赵少在旁边得意冷笑。陆鸣咬牙切齿，心底满是怒火。
门外来了一辆豪车……
"""
    cliche_res = analyze_chapter_text(cliche_bad_sample, 1)
    assert cliche_res["status"] == "block", f"低幼老梗样本必须被阻断，实际: {cliche_res}"
    assert any("低幼同质化老梗" in r for r in cliche_res["blocking_reasons"])

    missing_role_sample = """# 第001章 订婚退婚
大伯抢走录取通知书逼迫签字，陈砚果断撕毁协议，当众将两千万坏账证据甩出！
门口工友交头接耳，大伯茶碗摔碎在地！
门外突然传来急促的警笛声……
"""
    missing_role_res = analyze_chapter_text(missing_role_sample, 1, book_title="退婚当天，我反手迎娶前任她小姑")
    assert missing_role_res["status"] == "block", f"核心卖点人物缺席必须被阻断，实际: {missing_role_res}"
    assert any("书名核心买点人物" in r for r in missing_role_res["blocking_reasons"])

    # 对白中提及“睡了”不应误触发平淡睡眠收尾
    quoted_sleep = good_sample_1 + "\n王勇压低声音：“我趁我娘睡了才偷溜出来的，到底是谁告的密？”"
    qs_res = analyze_chapter_text(quoted_sleep, 2)
    assert qs_res["cliffhanger"]["flat_dropoff"] is False, "对白提及他人睡了不应误判"
    assert qs_res["cliffhanger"]["has_cliffhanger"] is True

    # 文笔防 AI 味、情绪直说与孤立引号自检
    broken_quote_sample = "他说：“这就对了。\n\n”\n"
    bq_res = analyze_chapter_text(broken_quote_sample, 2)
    assert bq_res["prose_quality"]["orphan_close_quotes"] == 1
    assert any("孤立闭合引号" in r for r in bq_res["prose_blocking_reasons"])

    tell_sample = ("陈砚心里十分愤怒，感到非常伤心，内心充满了绝望，哭得很伤心。\n" + "他说着话，站起身看着桌面。\n" * 110)
    tell_res = analyze_prose_quality(tell_sample, 2)
    assert tell_res["emotion_telling_count"] >= 4
    assert any("直白情绪概括" in r for r in tell_res["prose_blocking_reasons"])

    rep_warn = _detect_cross_chapter_repeats([
        (1, "# 第1章 风波\n\n说完，门外突然传来一阵急促的脚步声，众人脸色大变。"),
        (2, "# 第2章 风波\n\n随后，门外突然传来一阵急促的脚步声，全场静了下来。"),
        (3, "# 第3章 对峙\n\n话音刚落，门外突然传来一阵急促的脚步声，所有人抬头看去。"),
    ])
    assert any("门外突然传来一阵急促" in w or "章节标题「风波」" in w for w in rep_warn), rep_warn

    print("commercial_tension_probe: SELFTEST_OK")
    return 0


def main():
    parser = argparse.ArgumentParser(description="七猫商业张力与文笔质量联合探针")
    parser.add_argument("target", nargs="?", help="正文文件或目录")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--chapter", type=int, default=1, help="章节序号")
    parser.add_argument("--title", default="", help="作品书名（用于第1章核心卖点核验）")
    parser.add_argument("--genre", default="", help="题材标识")
    parser.add_argument("--selftest", action="store_true", help="自检")
    args = parser.parse_args()

    if args.selftest:
        sys.exit(selftest())

    if not args.target:
        parser.print_help()
        sys.exit(2)

    target_path = Path(args.target).resolve()
    if not target_path.exists():
        print(json.dumps({"error": f"Path not found: {target_path}"}))
        sys.exit(2)

    if target_path.is_file():
        content = target_path.read_text(encoding="utf-8", errors="replace")
        report = analyze_chapter_text(content, args.chapter, book_title=args.title, genre=args.genre)
    else:
        report = analyze_book_dir(target_path, genre=args.genre, book_title=args.title)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Status: {report['status']} | Prose: {report.get('prose_status', 'pass' if not report.get('prose_blocking_reasons') else 'block')}")
        if report.get("blocking_reasons"):
            for b in report["blocking_reasons"]:
                print(f"  BLOCK: {b}")
        if report.get("prose_blocking_reasons"):
            for b in report["prose_blocking_reasons"]:
                print(f"  PROSE BLOCK: {b}")
        if report.get("blocking"):
            for b in report["blocking"]:
                print(f"  BLOCK [Ch{b['chapter']}]: {b['reason']}")
        if report.get("prose_blocking"):
            for b in report["prose_blocking"]:
                print(f"  PROSE BLOCK [Ch{b['chapter']}]: {b['reason']}")
        if report.get("advisory_reasons") or report.get("prose_advisory_reasons"):
            for a in (report.get("advisory_reasons") or []) + (report.get("prose_advisory_reasons") or []):
                print(f"  WARN: {a}")

    has_prose_block = bool(report.get("prose_blocking_reasons")) or report.get("prose_status", "pass") != "pass"
    sys.exit(0 if (report["status"] == "pass" and not has_prose_block) else 1)


if __name__ == "__main__":
    main()
