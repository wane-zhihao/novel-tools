#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_genre_fit_probe.py — 检测器的关键词表不能只有爽文/玄幻

**为什么要有**（2026-11-29 实测）：

`commercial_tension_probe.py` 的三条核心判据，关键词表**几乎全是爽文/宅斗词**，
对年代文（顶职、铁饭碗这类）完全失效：

| 判据 | 旧表里的词 | 年代文实际写法 | 后果 |
|---|---|---|---|
| `OPENING_CONFLICT_PAT` | 撕碎/退婚/跪下/扇耳光/抄家/休书 | 「事故责任」单子拍在导轨上、逼签、被指控 | **判「前 500 字无冲突」** |
| `CLIFFHANGER_PAT` | 杀意/拔刀/嘴角勾起/魂飞魄散 | 「明早七点半，我挂轮试切」「得一寸一寸刮出来」 | **判「章末缺卡点」** |
| 围观震惊流（硬性） | 配角震惊/对手破防 | 年代文靠数据/程序/记录说服人，没有围观震惊 | **判「爽感不落地」** |

实测三本年代书（**都已通过 N20 终审**）被这三条连环误判：

    冷启动验收书   缺卡点 77.8%   商业阻断 3
    逆袭           缺卡点 66.7%   商业阻断 3
    顶职           缺卡点 66.7%   商业阻断 2

修后：

    冷启动验收书   缺卡点 22%     商业阻断 0
    逆袭           缺卡点 11%     商业阻断 0
    顶职           缺卡点 22%     商业阻断 0

本夹具断言：
  ① 年代文的开篇冲突能被识别（「事故责任」「签了」「赔钱」…）
  ② 年代文的章末卡点能被识别（时间承诺 / 行动姿态 / 决心预告）
  ③ 年代文不强制「围观震惊流」（降 advisory），但**爽文仍强制**
  ④ 真正的弱开篇/弱章末仍被判出来（阈值不能变成永不报警）

跑法：
  python -X utf8 server/tests/test_genre_fit_probe.py
  → 全过打印 GENRE_FIT_OK 并 exit 0
"""
import sys
from pathlib import Path
from _testkit import make_check
FAILS, check = make_check()

TOOLS = Path(r"F:\小说\platforms\_core\tools")
sys.path.insert(0, str(TOOLS))



# 年代文真实开篇（《冷启动验收书》第 1 章前 500 字，实测判「无冲突」的那段）
ERA_OPENING = (
    "三号床子又冒烟了。\n\n"
    "“陈铁生。”\n\n"
    "他把一张油印纸拍在床身导轨上，纸头四个字：事故责任。\n\n"
    "陈铁生手里的扳手还没放下，机油蹭到了纸角。\n\n"
    "“签了。”赵老三说，“吃刀过猛，闷车，你自己写清楚。”\n\n"
    "二十几台床子的嗡嗡声矮了半截，靠得近的青工于是都停了手。\n\n"
    "陈铁生没捡那张纸，先看皮带罩。罩边一圈焦痕，主动轮面三道擦痕。\n\n"
    "“我昨天下午没上这台。”\n\n"
    "“没上？”赵老三笑了一声，“你前天值的那班，吃刀吃到一点二毫米，当没人看见？”\n\n"
    "厂里养人是干活的。赔钱的事，总得有人认。\n\n"
    "清退两个字压下来，家里那本药费账谁填？\n"
)

# 年代文真实章末（实测判「缺卡点」的那几种写法）
ERA_ENDINGS = [
    "他抬头看了眼屋里的灯。\n“明早七点半，我挂轮试切。”",       # 时间承诺
    "陈铁生按了按手背。\n他没去医务室，把千分尺摆到工位上，转身回床子跟前站住。",  # 行动姿态
    "奖金扣就扣，明早的活还得有人干。\n这床子的病，得一寸一寸刮出来。",  # 决心预告
    "他把本子合上。\n审批链上还有一只他没看清的手。",              # 线索指向
    "那半张纸上的日期，也是这个月。",                              # 认知缺口
]

# 真正弱的开篇/章末（用于验证阈值没有变成"永不报警"）
WEAK_OPENING = "清晨的阳光透过窗帘照进来。\n\n他起床刷牙，吃了早饭，出门上班。\n\n" * 5
WEAK_ENDING = "三个人一起下楼，脚步声顺着铁楼梯一路往下。"


def main() -> int:
    print("== 检测器题材适配 ==")
    try:
        import commercial_tension_probe as p
    except Exception as exc:
        print(f"  FAIL [导入 probe：{type(exc).__name__}: {exc}]")
        print("GENRE_FIT_FAILED")
        return 1

    # ① 年代文开篇冲突能被识别
    m = p.OPENING_CONFLICT_PAT.search(ERA_OPENING)
    check("年代文开篇（事故责任/逼签）能识别为冲突",
          bool(m), f"未命中；开篇前 60 字={ERA_OPENING[:60]!r}")
    if m:
        check("冲突位置在前 500 字内", m.start() <= 500, f"pos={m.start()}")

    # ② 年代文章末卡点能被识别
    hit_count = 0
    for i, ending in enumerate(ERA_ENDINGS, 1):
        hit = bool(p.CLIFFHANGER_PAT.search(ending))
        check(f"年代文章末写法 {i} 能识别为卡点", hit, ending[-30:])
        if hit:
            hit_count += 1
    check("五种年代文章末写法全部命中", hit_count == len(ERA_ENDINGS),
          f"{hit_count}/{len(ERA_ENDINGS)}")

    # ③ 年代文不强制围观震惊流
    res_era = p.analyze_chapter_text(ERA_OPENING * 3, 1, genre="niandai")
    era_blockers = [r for r in res_era["blocking_reasons"]
                    if "围观震惊流" in r]
    check("年代文不因缺围观震惊被阻断",
          not era_blockers, str(era_blockers))
    # 爽文仍强制
    res_shuang = p.analyze_chapter_text(ERA_OPENING * 3, 1, genre="shuangwen")
    shuang_blockers = [r for r in res_shuang["blocking_reasons"]
                       if "围观震惊流" in r]
    check("爽文仍强制围观震惊（不能把规则整个关掉）",
          bool(shuang_blockers), "爽文也没报，规则被关掉了")

    # ④ 真正弱的开篇/章末仍要报警
    check("弱开篇（天气+日常）仍判无冲突",
          not p.OPENING_CONFLICT_PAT.search(WEAK_OPENING),
          "弱开篇被误判为有冲突")
    check("弱章末（纯陈述）仍判缺卡点",
          not p.CLIFFHANGER_PAT.search(WEAK_ENDING),
          "弱章末被误判为有卡点")

    print(f"\n{'全部通过' if not FAILS else '失败: ' + ', '.join(FAILS)}")
    if FAILS:
        print("GENRE_FIT_FAILED")
        return 1
    print("GENRE_FIT_OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
