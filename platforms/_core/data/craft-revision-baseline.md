# 改稿基线（改前，2026-11-10）

> 用于改后对比。所有数字可复跑；命令写在每节末尾。

## 一、文本指标（改前）

| 指标 | 值 |
|---|---|
| 章数 | 9 |
| 汉字数 | 17,030 |
| `emotion_intensity_percent` 章均 | **39.58** |
| `avg_emotion_pct`（totals） | **39.70** |
| 逐章 | 33.3 / 44.3 / 45.9 / 36.2 / 35.3 / 46.0 / 41.0 / 34.0 / 40.2 |

参考点：同框操作点 37.1（FPR 95% 上界 0.28，**未通过晋级门槛**）。
按用户决定：允许改后跌破 37.1，但必须在改稿报告里解释原因与幅度。

## 二、判据命中（第一遍盲测，34 处）

| 严重度 | 数量 |
|---|---|
| 致命 | 3 |
| 重要 | 13 |
| 可议 | 18 |

分布最密：动作有账 5 处；复现必变义 4 处；威胁有价 4 处。

完整清单：`craft-review-blind1-2026-11-10.md`

## 三、机械探测器命中（改前）

| 判据 | 命中 |
|---|---|
| 复现必变义（同章同物 ≥3 次） | 15 |
| 形容词换物 | 11 |
| TEXT_CORRUPTION | 1 |

完整结果：`craft-review-demo.json`

## 四、已知文本硬伤（与判据无关）

1. 第008章 L67：`「沈粮曹，」吴账房抬起头，` 重复出现两次
2. 第008章 L89：`我拿崔明的命换` 被标给吴账房，实际是沈括的话
3. 第007章 L155：`刘三喊完自己先抖了一下` 之前没有对应的喊话
4. 第006章 L73→L91：`他把门关上` 紧接 `一把把门推开`，动作矛盾

## 五、复跑命令

```bash
cd F:/小说/platforms/_core/tools
python -X utf8 craft_review.py --book "F:/小说/_sandbox/边镇小吏" --json <out>.json
python -X utf8 -c "import importlib.util,statistics as st; s=importlib.util.spec_from_file_location('mp','mood_probe.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); r=m.probe_chapter(r'F:\小说\_sandbox\边镇小吏\正文'); v=[c['emotion_intensity_percent'] for c in r['results'] if c.get('emotion_intensity_percent') is not None]; print('mean', round(st.mean(v),2))"
```
