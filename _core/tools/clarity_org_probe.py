#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""clarity_org_probe.py — 信息组织探针
测的不是排版粒度，而是「读者要费多少力才能搞清楚发生了什么」。
对应平台评语「文笔表述的清晰度不足」。
"""
import re, sys, os, json, statistics as st
from pathlib import Path
from collections import Counter

CJK = re.compile(r'[\u4e00-\u9fff]')
SENT = re.compile(r'[^。！？\n]{1,200}[。！？]')
QUOTE = re.compile(r'[“"「][^”"」]{0,200}[”"」]')

# 常见姓氏（覆盖绝大多数中文人名首字）
SURNAME = set('赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜'
              '戚谢邹喻柏水窦章云苏潘葛奚范彭郎鲁韦昌马苗凤花方俞任袁柳鲍史唐费廉'
              '岑薛雷贺倪汤滕殷罗毕郝邬安常乐于时傅皮卞齐康伍余元卜顾孟平黄和穆萧'
              '尹姚邵湛汪祁毛禹狄米贝明臧计伏成戴谈宋茅庞熊纪舒屈项祝董梁杜阮蓝闵'
              '席季麻强贾路娄危江童颜郭梅盛林刁钟徐邱骆高夏蔡田樊胡凌霍虞万支柯昝'
              '管卢莫房裘缪干解应宗丁宣邓郁单杭洪包诸左石崔吉钮龚程嵇邢裴陆荣翁荀'
              '羊於惠甄曲家封芮羿储靳汲邴糜松井段富巫乌焦巴弓牧隗山谷车侯宓蓬全郗'
              '班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘景詹束龙叶幸司韶郜黎蓟薄印宿白'
              '怀蒲邰从鄂索咸籍赖卓蔺屠蒙池乔阴胥能苍双闻莘党翟谭贡劳逄姬申扶堵冉'
              '宰郦雍却璩桑桂濮牛寿通边扈燕冀郏浦尚农温别庄晏柴瞿阎充慕连茹习宦艾'
              '鱼容向古易慎戈廖庾终暨居衡步都耿满弘匡国文寇广禄阙东欧殳沃利蔚越夔'
              '隆师巩厍聂晁勾敖融冷訾辛阚那简饶空曾毋沙乜养鞠须丰巢关蒯相查后荆红'
              '游竺权逯盖益桓公')

# 代称主语（不是名字，读者要靠上下文推断是谁）
ALIAS = ['他', '她', '它', '他们', '她们', '那人', '这人', '对方', '众人',
         '几个人', '有人', '车上的人', '男人', '女人', '老人', '少年', '青年',
         '中年人', '那人影', '黑影', '声音', '所有人', '众人']

# 心理/认知词——动作链的"打断器"。含这些词的句子不算纯动作句。
PSY = ['想', '觉得', '感到', '以为', '知道', '明白', '清楚', '疑', '猜',
       '怕', '希望', '愿意', '记得', '忘了', '意识到', '发现']

CAUSAL = ['因为', '所以', '于是', '因此', '结果', '这才', '可见', '原来',
          '怪不得', '难怪', '既然', '要是', '如果', '否则', '不然', '为此']

# 写作提示词要求 writer 使用的因果收尾词（novel-workbench N12「段落收尾法」）。
# 2026-11-15 加：CAUSAL 原本不含这些词，于是 writer 按提示词把它们当「因果」写，
# 探针却不计入——causal_per_1000 系统性偏低，而「同一个词刷 44 次」这种 AI 指纹
# （实测第3章「果然」x44，因果密度反而只报 3.07）完全测不出来。
# 两个词表**故意分开**：causal_per_1000 的区间是用 CAUSAL 标定的，把新词并进去
# 会让已标定区间失效，所以新词只进 diversity 检查，不改 causal_per_1000 的定义。
ROTATION_CAUSAL = CAUSAL + ['果然', '正因为', '偏偏', '以至于']

# 动作/事件动词（判断段落是否"发生了事"）
ACTION = ['走', '跑', '站', '坐', '拿', '放', '推', '拉', '拽', '抬', '按', '翻',
          '看', '盯', '说', '问', '答', '喊', '叫', '笑', '哭', '打', '踢', '抓',
          '扔', '递', '接', '转身', '点头', '摇头', '开门', '关门', '上车', '下车',
          '进去', '出来', '抬头', '低头', '回头', '伸手', '起身', '坐下', '站起来']


def cjk(s):
    return len(CJK.findall(s))


def find_names(text, min_freq=3):
    """从文本里找高频专名：姓氏开头 + 2-3 字 + 出现 ≥min_freq 次"""
    cand = Counter()
    for m in re.finditer(r'[\u4e00-\u9fff]{2,3}', text):
        w = m.group(0)
        if w[0] in SURNAME and 2 <= len(w) <= 3:
            cand[w] += 1
    names = {w for w, c in cand.items() if c >= min_freq}
    # 去掉明显不是名字的（以姓氏开头但属常用词）
    stop = {'于是', '因为', '所以', '可是', '但是', '然后', '虽然', '如果', '已经',
            '还是', '就是', '不是', '没有', '什么', '这样', '那样', '现在', '时候',
            '知道', '觉得', '看到', '听到', '起来', '出来', '进来', '过来'}
    return {n for n in names if n not in stop}


def probe(path):
    import style_probe as _sp
    raw, _enc = _sp.read_text(path)
    body = re.sub(r'^---.*?---', '', raw, flags=re.S)
    body = re.sub(r'^#.*$', '', body, flags=re.M)
    paras = [p.strip() for p in body.split('\n') if p.strip()]
    total = sum(cjk(p) for p in paras)
    if not total:
        return None

    names = find_names(body)
    alias_set = set(ALIAS)

    sents = [s.strip() for s in SENT.findall(body) if cjk(s) > 0]

    # 1) 句内主语切换：一句里出现 ≥2 个不同的施动者标记
    multi = 0
    for s in sents:
        actors = set()
        for n in names:
            if n in s:
                actors.add(n)
        for a in alias_set:
            if a in s:
                actors.add(a)
        if len(actors) >= 2:
            multi += 1

    # 2) 段首主语是代称而非人名
    alias_head = 0
    for p in paras:
        head = re.split(r'[。！？，]', p)[0]
        if any(head.startswith(a) for a in ALIAS):
            alias_head += 1
        elif head and not any(n in head[:6] for n in names):
            # 既非人名也非代称，可能是指物/状语开头
            pass

    # 3) 前 100 字信息完整度（人名 + 动作 + 利害词，0-3）
    head100 = body[:200]
    score = 0
    if any(n in head100 for n in names):
        score += 1
    if any(v in head100 for v in ACTION):
        score += 1
    if re.search(r'\d|[一二三四五六七八九十百千万]+[块元人年口天]', head100):
        score += 1

    # 叙述部分（剔除对话）的动作词密度 —— 这才是「动作流水账」的正确度量
    narration = QUOTE.sub('', body)
    narr_cjk = cjk(narration)
    narr_action = sum(narration.count(v) for v in ACTION)

    # ── 动作链：最长连续「纯动作句」段 ──────────────────────────────
    # 判定依据（联网检索到的文学标准）：
    #   白描 = 每一笔都参与叙事，动作之间夹着因果/判断/心理
    #   流水账 = 一连串纯动作，每笔等重、互不依赖
    # 所以「连续纯动作句的长度」比「动词总数」更接近"流水账"这个结构特征。
    narr_sents = [s.strip() for s in SENT.findall(narration)]
    chains, cur_start, cur_len = [], 0, 0
    for i, s in enumerate(narr_sents):
        if cjk(s) < 3:
            continue
        is_action = (any(v in s for v in ACTION)
                     and not any(c in s for c in CAUSAL)
                     and not any(x in s for x in PSY))
        if is_action:
            if cur_len == 0:
                cur_start = i
            cur_len += 1
        else:
            if cur_len >= 2:
                chains.append((cur_len, cur_start))
            cur_len = 0
    if cur_len >= 2:
        chains.append((cur_len, cur_start))
    chains.sort(reverse=True)
    action_chain_max = chains[0][0] if chains else 0
    action_chains = [
        {'length': L, 'start_sent': st_i,
         'excerpt': ''.join(narr_sents[st_i:st_i + L])[:120]}
        for L, st_i in chains[:3]
    ]

    per1000 = lambda x: round(x / total * 1000, 2)

    # 因果词多样性：单个连接词占全部因果词的比例。
    # 这是「定位线索」，不是合格线（未过配对判别，见 qimao/harness/gates.json 的
    # calibration_status=descriptive_advisory_only）。它回答的是一个真出过事的问题：
    # 因果密度达标 ≠ 写法自然。writer 把同一个词刷满全章时，总量指标看不出来。
    counts = {c: body.count(c) for c in ROTATION_CAUSAL if body.count(c)}
    counts = {k: v for k, v in counts.items() if v}
    causal_total = sum(counts.values())
    if counts:
        top_word = max(counts, key=counts.get)
        top_share = round(counts[top_word] / causal_total, 3)
        top_count = counts[top_word]
    else:
        top_word, top_share, top_count = '', 0.0, 0

    return {
        'file': os.path.basename(path)[:30],
        'visible': total,
        'paras': len(paras),
        'names_found': len(names),
        'multi_actor_sent_ratio': round(multi / max(len(sents), 1), 3),
        'alias_head_ratio': round(alias_head / max(len(paras), 1), 3),
        'causal_per_1000': per1000(sum(body.count(c) for c in CAUSAL)),
        'question_per_1000': per1000(body.count('？')),
        'number_per_1000': per1000(len(re.findall(r'\d', body))),
        'head100_completeness': score,
        'action_density': per1000(sum(body.count(v) for v in ACTION)),
        'narration_action_density': round(narr_action / narr_cjk * 1000, 2) if narr_cjk else 0,
        'narration_ratio': round(narr_cjk / total, 3),
        'action_chain_max': action_chain_max,
        'action_chains': action_chains,
        'causal_top_share': top_share,
        'causal_top_word': top_word,
        'causal_top_count': top_count,
        'causal_total': causal_total,
        'causal_per_1000_rotation': per1000(causal_total),
    }


def main():
    files = sys.argv[1:]
    # **参数校验**（2026-11-29 修）。
    #
    # 旧实现直接 `files = sys.argv[1:]` 然后逐个 probe——于是：
    #   · 无参数 → `rows` 为空，打印表头后崩（`r['file']` 无元素不崩，
    #     但 `max()` 或后续访问会崩）
    #   · `--help` → 被当成文件名，`FileNotFoundError: '--help'` + 原始 traceback
    #
    # 探针是给 judge/编排者调的，报错必须是「怎么用」而不是 traceback。
    _usage = ("usage: python clarity_org_probe.py <file.md> [...]\n"
              "输出：每章的可见字数 / 多主体句比 / 因果密度 / 问句密度 / "
              "动作密度 / 动作链（action_chain_max + 链摘录）")
    if not files or any(a in ("-h", "--help") for a in files):
        print(_usage)
        return 0
    _missing = [f for f in files if not Path(f).is_file()]
    if _missing:
        print(f"错误：文件不存在 {_missing[:3]}\n{_usage}")
        return 2
    rows = [r for r in (probe(f) for f in files) if r]
    if not rows:
        print(f"错误：没有可分析的内容（{len(files)} 个文件都解析失败）\n{_usage}")
        return 2
    keys = ['visible', 'multi_actor_sent_ratio', 'alias_head_ratio', 'causal_per_1000',
            'question_per_1000', 'number_per_1000', 'head100_completeness', 'action_density']
    print(f'{"指标":<26}' + ''.join(r['file'][:16].ljust(18) for r in rows[:6]))
    for k in keys:
        print(k.ljust(26) + ''.join(str(r[k]).ljust(18) for r in rows[:6]))
    print('\n--- JSON ---')
    print(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    # **必须用 `sys.exit()` 传递返回值**（2026-11-29 修）。
    # 旧写法 `main()` 丢弃返回值，于是「文件不存在 → return 2」
    # 在 shell 里仍是 exit 0，调用方无法判断失败。
    sys.exit(main())
