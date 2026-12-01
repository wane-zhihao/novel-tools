#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""literary_harvest.py — 公版华语文学语料抓取（工艺参照，不是签约标签）

为什么要有这个语料（2026-11-09，用户指示）：
  此前所有对照都是「签约网文 vs 未签网文」。两组都是网文，共享同一套
  网文语法——所以任何差异都只能说明「网文内部谁更讨平台喜欢」，
  说明不了「写作水平的高线在哪」。

  用户要求「多去看看文学作品是怎么写的，比如历年的文学奖、村上春树的作品」。
  做法：抓**公版**华语文学作品，作为「高工艺参照组」。

**这不是标签语料。** 鲁迅、老舍、萧红没有在七猫签过约，也不是这个时代的人。
它只能回答一个问题：「这本书的写法更接近哪一边」，不能回答「能不能签约」。
任何把这组当正例塞进 discrimination 的行为都是错的。

版权边界（写死在代码里）：
  * 只收**保护期已届满**的作者作品（中国著作权法：去世后第 50 年的
    12 月 31 日届满；截至 2026-11-09，即 1975 年及以前去世者）。
  * 来源仅限 Wikisource 中文站（公有领域文库）。
  * 每篇记录 pageid / 修订时间 / sha256 / 抓取日期，可复算。
  * 不下载、不分发作者在世或未满 50 年的作品（村上春树等一律不抓文本，
    只参考公开的写作方法评论）。

用法:
  python literary_harvest.py --list          # 打印预注册书目
  python literary_harvest.py --harvest       # 抓取并落盘
  python literary_harvest.py --repair-existing --root <dir>  # 原地修复（需显式授权）
  python literary_harvest.py --repair-to <new-dir> --root <source-dir>  # 不覆盖地生成候选库
  python literary_harvest.py --selftest
"""
import argparse
from datetime import date
import hashlib
import html as HTML
from html.parser import HTMLParser
import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse

try:
    '·⚠—'.encode(sys.stdout.encoding or 'ascii')
except (UnicodeEncodeError, LookupError):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)
PLATFORMS = os.path.dirname(CORE)
OUT_ROOT = os.path.join(PLATFORMS, '_core', 'corpus', 'literary_pd')
INDEX = os.path.join(OUT_ROOT, '_index.json')

API = 'https://zh.wikisource.org/w/api.php'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36'
MIN_INTERVAL = 1.0
MAX_REQUESTS = 200
COPYRIGHT_TERM_YEARS = 50


def public_domain_cutoff(today=None):
    """自然人作品在去世后第 50 年的 12 月 31 日届满，次年才可收录。"""
    today = today or date.today()
    return today.year - COPYRIGHT_TERM_YEARS - 1


def is_public_domain(author_died, today=None):
    return isinstance(author_died, int) and author_died <= public_domain_cutoff(today)


# 预注册书目：作者 + 去世年份 + 篇目 + 体裁。只收保护期已在当年届满前结束者。
# form 只用于分层报告（小说 / 叙事散文 / 随笔）；它不是质量标签，也不是签约标签。
BOOKS = [
    {'author': '魯迅', 'died': 1936, 'book': '吶喊', 'form': 'fiction',
     'works': ['狂人日記', '孔乙己', '藥', '明天', '一件小事', '頭髮的故事',
               '風波', '故鄉', '阿Ｑ正傳', '端午節', '白光', '兔和貓',
               '鴨的喜劇', '社戲']},
    {'author': '魯迅', 'died': 1936, 'book': '彷徨', 'form': 'fiction',
     'works': ['祝福', '弟兄', '離婚', '幸福的家庭', '傷逝 (魯迅)', '長明燈',
               '孤獨者', '高老夫子', '示衆', '肥皂', '在酒樓上']},
    {'author': '魯迅', 'died': 1936, 'book': '故事新編', 'form': 'fiction',
     'works': ['補天', '奔月', '理水', '采薇 (鲁迅)', '鑄劍', '出關', '非攻', '起死']},
    {'author': '郁達夫', 'died': 1945, 'book': '沉淪', 'form': 'fiction',
     'works': ['沉淪 (郁達夫)', '春風沉醉的晚上', '過去 (郁達夫)', '薄奠 (郁達夫)',
               '銀灰色的死 (郁達夫)']},
    {'author': '郁達夫', 'died': 1945, 'book': '散文', 'form': 'prose',
     'works': ['北平的四季', '城裡的吳山', '感傷的行旅', '懷鄉病者',
               '屐痕處處', '寒灰集', '西溪的晴雨', '花塢']},
    # 蕭紅《生死場》是目录页，正文按章分页，不适合单篇抓取；改收散篇。
    {'author': '蕭紅', 'died': 1942, 'book': '商市街', 'form': 'prose',
     'works': ['一個南方的姑娘', '他的上唇挂霜了', '借', '公園', '初冬',
               '又是冬天', '十元鈔票', '剧团', '手', '小黑狗']},
    {'author': '老舍', 'died': 1966, 'book': '短篇', 'form': 'fiction',
     'works': ['上任', '不成問題的問題 (老舍)', '八太爺', '一筒炮台烟',
               '且說屋裏', '五九 (老舍)', '黑白李', '微神',
               '月牙兒', '斷魂槍', '犧牲 (老舍)', '善人', '柳屯的', '抱孫',
               '老字號', '聽來的故事', '鄰居們', '末一塊錢', '新韓穆烈德']},
    # 2026-11-09 扩样：补足作者与体裁分层。每位作者均先核对卒年与篇目可读。
    {'author': '朱自清', 'died': 1948, 'book': '散文', 'form': 'prose',
     'works': ['背影', '荷塘月色', '匆匆', '槳聲燈影裏的秦淮河',
               '兒女', '冬天', '一封信', '不知道', '溫州的蹤跡', '南京',
               '春 (朱自清)', '阿河', '給亡婦', '擇偶記', '女人', '白采',
               '看花 (朱自清)', '航船中的文明', '執政府大屠殺記',
               '哀韋杰三君', '回來雜記', '旅行雜記', '海行雜記']},
    {'author': '許地山', 'died': 1941, 'book': '小說', 'form': 'fiction',
     'works': ['命命鳥', '商人婦 (許地山)', '春桃', '海角底孤星',
               '海世間', '落花生']},
    {'author': '徐志摩', 'died': 1931, 'book': '散文', 'form': 'prose',
     'works': ['我所知道的康橋', '翡冷翠山居閒話', '再剖', '吸煙與文化',
               '想飛', '天目山中筆記', '北戴河海濱的幻想']},
    {'author': '廬隱', 'died': 1934, 'book': '小說', 'form': 'fiction',
     'works': ['海濱故人', '異國秋思']},
    {'author': '廢名', 'died': 1967, 'book': '短篇', 'form': 'fiction',
     'works': ['冬夜 (廢名)', '小孩 (廢名)', '長日 (廢名)']},
    {'author': '王統照', 'died': 1957, 'book': '短篇', 'form': 'fiction',
     'works': ['星光 (王統照)']},
    {'author': '張恨水', 'died': 1967, 'book': '水滸新傳', 'form': 'fiction',
     'works': ['水滸新传']},
    {'author': '劉吶鷗', 'died': 1939, 'book': '短篇', 'form': 'fiction',
     'works': ['兩個時間的不感症者', '遊戲 (劉吶鷗)', '熱情之骨', '流',
               '殘留', '方程式', '風景']},
    {'author': '蘇曼殊', 'died': 1918, 'book': '小說', 'form': 'fiction',
     'works': ['斷鴻零雁記', '碎簪記', '慘世界', '佳人 (蘇曼殊)']},
    {'author': '周作人', 'died': 1967, 'book': '散文', 'form': 'prose',
     'works': ['兩株樹', '一幅畫', '中年 (周作人)', '二草原', '丁初我',
               '三沈二馬', '介孚公', '初戀', '喝茶']},
]
# 已核查但暂不入库：吳趼人《九命奇冤》、李寶嘉《官場現形記》、曾樸《孽海花》、
# 文康《兒女英雄傳》、劉鶚《老殘遊記》在 Wikisource 只有「回目目录页」
# （每页 400–1,300 字），正文按回分页未建立索引，抓下来只是目录而不是小说。
# 把它们记在这里，避免后人误以为漏抓。
CATALOG_ONLY = [
    {'author': '吳趼人', 'died': 1910, 'work': '九命奇冤', 'reason': '目录页，无正文'},
    {'author': '李寶嘉', 'died': 1906, 'work': '官場現形記', 'reason': '目录页，无正文'},
    {'author': '曾樸', 'died': 1935, 'work': '孽海花', 'reason': '目录页，无正文'},
    {'author': '文康', 'died': 1880, 'work': '兒女英雄傳', 'reason': '目录页，无正文'},
    {'author': '劉鶚', 'died': 1909, 'work': '老殘遊記', 'reason': '目录页，无正文'},
]

_last = [0.0]
_count = [0]


def api(params, sleep=True, retries=4):
    """带退避重试。2026-11-09 实测：连续 20+ 次请求后 Wikisource 会返回空体/
    截断 JSON，直接 json.loads 会抛 JSONDecodeError。退避后恢复。"""
    last_err = None
    for attempt in range(retries):
        if _count[0] >= MAX_REQUESTS:
            raise RuntimeError(f'单次运行请求上限 {MAX_REQUESTS} 已达')
        if sleep:
            gap = time.time() - _last[0]
            wait = MIN_INTERVAL * (1 + attempt * 2)
            if gap < wait:
                time.sleep(wait - gap)
        _count[0] += 1
        _last[0] = time.time()
        url = API + '?' + urllib.parse.urlencode(params)
        out = subprocess.run(['curl', '-sS', '-L', '--max-time', '60',
                              '-A', UA, url], capture_output=True)
        body = out.stdout.decode('utf-8', errors='replace')
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            last_err = e
            time.sleep(MIN_INTERVAL * (attempt + 1) * 3)
    raise last_err


class _WikisourceBodyParser(HTMLParser):
    """只收 `mw-parser-output` 正文容器，并剔除页眉/授权/导航子树。

    Wikisource 有两种正文版式：
      * 校对页（prp-pages-output）——页眉、授权模板都在容器内，需要剔除；
      * 直接录入页——正文 `<p>` 直接挂在 mw-parser-output 下。
    两种版式的共同边界都是 mw-parser-output；DOM 边界缺失即让调用方跳过。
    """
    BLOCK_TAGS = frozenset({'p', 'div', 'li', 'tr', 'blockquote', 'section',
                            'h1', 'h2', 'h3', 'h4', 'h5', 'h6'})
    IGNORE_TAGS = frozenset({'script', 'style', 'noscript'})
    IGNORE_CLASSES = frozenset({
        'pagenum', 'ws-pagenum', 'ws-noexport', 'noprint', 'mw-editsection',
        'licenseContainer', 'licenseBanner', 'licensetpl', 'headerContainer',
        'wst-right', 'variant-tooltip', 'plainSister', 'sisitem',
    })

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.body_depth = 0
        self.ignore_depth = 0
        self.seen_body = False

    def _boundary(self):
        if self.parts and not self.parts[-1].endswith('\n\n'):
            self.parts.append('\n\n')

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get('class') or '').split())
        element_id = attrs.get('id') or ''
        starts_body = 'mw-parser-output' in classes
        if starts_body:
            self.seen_body = True
            self.body_depth += 1
        in_body = self.body_depth > 0
        ignored = self.ignore_depth > 0 or (
            in_body and (tag in self.IGNORE_TAGS
                         or bool(classes & self.IGNORE_CLASSES)
                         or element_id in self.IGNORE_CLASSES)
        )
        self.stack.append((tag, starts_body, ignored))
        if ignored:
            self.ignore_depth += 1
        if in_body and not ignored:
            if tag in self.BLOCK_TAGS:
                self._boundary()
            elif tag == 'br':
                self.parts.append('\n')

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if not self.stack:
            return
        _, starts_body, ignored = self.stack.pop()
        in_body = self.body_depth > 0
        if in_body and not ignored and tag in self.BLOCK_TAGS:
            self._boundary()
        if ignored:
            self.ignore_depth -= 1
        if starts_body:
            self.body_depth -= 1

    def handle_data(self, data):
        if self.body_depth > 0 and self.ignore_depth == 0:
            self.parts.append(data)


def extract_wikisource_body(raw_html):
    """提取 `mw-parser-output` 正文；包装器缺失即返回 None。"""
    parser = _WikisourceBodyParser()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        return None
    if not parser.seen_body:
        return None
    return ''.join(parser.parts)


def fetch_work(title):
    """返回 {title, pageid, revision, chars, text, sha256}。

    2026-11-09 修两处解析缺陷：
      1. 原先 `re.sub(r'<[^>]+>', '\n', ...)` 把**行内标签**也换成换行，
         导致「魯鎮的酒店的格局」被拆成「魯鎮」+「的酒店的格局」两段——
         正文被切碎，句长与段落指标全部失真。
      2. 未做模板污染清理与引号归一，对话占比恒为 0。
    """
    d = api({'action': 'parse', 'format': 'json', 'page': title,
             'prop': 'text|revid', 'redirects': 1})
    p = d.get('parse') or {}
    if not p.get('text'):
        return None
    raw = p['text']['*']
    txt = extract_wikisource_body(raw)
    if txt is None:
        return None            # 结构漂移时 fail closed，不能退回整页扁平化
    lines = []
    for l in txt.splitlines():
        l = re.sub(r'\s+', '', l).strip()
        l = re.sub(r'^[\d\.\^\[\]]+', '', l)
        if len(re.findall(r'[一-鿿]', l)) >= 4:
            lines.append(l)
    body = clean_literary('\n\n'.join(lines), title=title)
    n = len(re.findall(r'[一-鿿]', body))
    if n < 300:
        return None
    pageid = p.get('pageid')
    return {'title': title, 'pageid': pageid,
            'revision': p.get('revid'), 'chars': n, 'text': body,
            'source_url': f'https://zh.wikisource.org/w/index.php?curid={pageid}',
            'sha256': hashlib.sha256(body.encode('utf-8')).hexdigest()}


# 维基文库页脚/协议模板污染。这些不是作品正文，必须剔除，
# 否则「比喻密度」「句长」这类指标会被法务文本带偏。
_BOILER = re.compile(
    r'(本作品|本作品在|维基百科|維基百科|维基文库|維基文庫|姊妹计划|姊妹計劃|'
    r'公有领域|公有領域|版权|版權|许可|許可|CC BY|Creative Commons|'
    r'知识共享|知識共享|分类[：:]|分類[：:]|作者[：:]|Author[：:]|'
    r'检索自|檢索自|此页面|此頁面|本页面|本頁面|编辑|編輯|'
    r'原始文献|原始文獻)')

# 这三类前缀在维基文库解析页中是结构性元数据，不会是小说叙事。
# 必须无条件删除：版权说明经常很长，不能再靠「短行」启发式判断。
_STRONG_BOILER_LINE = re.compile(
    r'^(?:作者|Author)\s*[：:].*$'
    r'|^(?:此版本取自|本版本取自|本頁版本取自|本页版本取自).*$'
    r'|^本作品(?:現時|现时|的作者|在).*(?:公有領域|公有领域|版權|版权).*$'
    r'|^(?:分類|分类)[：:].*$'
    r'|^(?:檢索自|检索自).*$'
)
# 「更多资料：X」「参见：X」是维基 See-also 模板行，前缀和链接词都不是正文。
SEE_ALSO = re.compile(r'^(?:更多[资資]料|參見|参见|另見|另见)\s*[：:]\s*')

# 繁体本用「」作引号；现代网文用 “”。不归一化的话，
# prose_metrics 会把整本书的对话都算成 0（实测老舍/鲁迅全为 0）。
_QUOTE_MAP = str.maketrans({'「': '“', '」': '”',
                            '『': '‘', '』': '’'})

# 校对页（prp-pages-output）会在换页处留下零宽空格；它们是排版残留，
# 不属于正文，且会让格式化指标读到不可见字符。只删除 Unicode Cf 类中
# 已知的零宽排版字符，不做全局 Cf 清理（会误删其他有意格式标记）。
_TYPESET_ARTIFACTS = str.maketrans({'​': None, '‌': None,
                                    '‍': None, '﻿': None})


def _title_key(value):
    """用于比对维基页面标题；只规范比对键，不改写正文。"""
    value = unicodedata.normalize('NFKC', value or '')
    value = re.sub(r'\s*[（(][^（）()]+[）)]\s*$', '', value)
    return re.sub(r'\s+', '', value)


def clean_literary(body, title=None):
    """去掉维基模板污染、已知页面标题并统一引号；不改正文用词。"""
    keep = []
    heading = _title_key(title)
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        if len(re.findall(r'[一-鿿]', s)) < 4:
            continue
        if _STRONG_BOILER_LINE.search(s):
            continue          # 页面元数据 / 版权段落，不受长度限制
        if SEE_ALSO.match(s):
            continue          # 「更多资料：X」See-also 模板行整行剔除
        if _BOILER.search(s) and len(re.findall(r'[一-鿿]', s)) < 60:
            continue          # 其余短法律/导航行整行删；长正文里的偶然命中保留
        if not keep and heading and _title_key(s) == heading:
            continue          # 仅删除正文开始前、且与请求标题完全一致的页面题头
        keep.append(s.translate(_QUOTE_MAP).translate(_TYPESET_ARTIFACTS))
    return '\n\n'.join(keep)


def _source_url(pageid):
    return f'https://zh.wikisource.org/w/index.php?curid={pageid}'


def _prepare_repair(root):
    """验证并准备全部清理结果；成功时不落盘。"""
    root = os.fspath(root)
    index_path = os.path.join(root, '_index.json')
    try:
        with io.open(index_path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        return None, None, [f'读不到索引：{type(exc).__name__}']

    pending = []
    errors = []
    for book in data.get('books') or []:
        book_dir = os.path.join(root, str(book.get('dir') or ''))
        if not os.path.isdir(book_dir):
            errors.append(f'缺目录：{book.get("dir")!r}')
            continue
        total = 0
        for work in book.get('works') or []:
            path = os.path.join(book_dir, str(work.get('file') or ''))
            pageid = work.get('pageid')
            if not os.path.isfile(path):
                errors.append(f'缺文件：{path}')
                continue
            if not isinstance(pageid, int):
                errors.append(f'缺 pageid：{path}')
                continue
            try:
                with io.open(path, encoding='utf-8') as f:
                    old = f.read()
            except OSError as exc:
                errors.append(f'读失败：{path} ({type(exc).__name__})')
                continue
            body = clean_literary(old, title=work.get('title'))
            chars = len(re.findall(r'[一-鿿]', body))
            if chars < 300:
                errors.append(f'清理后过短：{path} ({chars} 字)')
                continue
            pending.append((path, os.path.relpath(path, root), body))
            work['chars'] = chars
            work['sha256'] = hashlib.sha256(body.encode('utf-8')).hexdigest()
            work['source_url'] = _source_url(pageid)
            total += chars
        book['chars'] = total
    return data, pending, errors


def _print_repair_errors(errors):
    for message in errors:
        print(f'[ERROR] {message}', file=sys.stderr)
    print('[ABORT] 未写入任何修复结果。', file=sys.stderr)
    return 1


def _stamp_repair(data):
    data['extractor'] = 'literary_harvest.py v2'
    data['repaired'] = time.strftime('%Y-%m-%d')


def repair_existing(root=OUT_ROOT):
    """原地离线清理已入库派生文本；仅在全部篇目可修复时写入。"""
    root = os.fspath(root)
    data, pending, errors = _prepare_repair(root)
    if errors:
        return _print_repair_errors(errors)
    for path, _, body in pending:
        with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(body + '\n')
    _stamp_repair(data)
    index_path = os.path.join(root, '_index.json')
    with io.open(index_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f'[repaired] {len(pending)} 篇 → {index_path}')
    return 0


def repair_to(source_root, candidate_root):
    """从现有语料生成全新候选库，不覆盖源目录或已有目标目录。"""
    source_root = os.fspath(source_root)
    candidate_root = os.fspath(candidate_root)
    if os.path.exists(candidate_root):
        print(f'[ERROR] 候选目录已存在，拒绝覆盖：{candidate_root}', file=sys.stderr)
        return 1
    data, pending, errors = _prepare_repair(source_root)
    if errors:
        return _print_repair_errors(errors)

    try:
        os.makedirs(candidate_root)
        for _, relative, body in pending:
            path = os.path.join(candidate_root, relative)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with io.open(path, 'w', encoding='utf-8', newline='\n') as f:
                f.write(body + '\n')
        _stamp_repair(data)
        data['derived_from'] = os.path.abspath(source_root)
        index_path = os.path.join(candidate_root, '_index.json')
        with io.open(index_path, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except OSError as exc:
        print(f'[ERROR] 候选库写入失败：{type(exc).__name__}', file=sys.stderr)
        return 1
    print(f'[candidate] {len(pending)} 篇 → {candidate_root}')
    return 0


def harvest(today=None, out_root=None):
    out_root = os.fspath(out_root or OUT_ROOT)
    index_path = os.path.join(out_root, '_index.json')
    os.makedirs(out_root, exist_ok=True)
    existing = {}
    if os.path.isfile(index_path):
        try:
            for b in json.load(io.open(index_path, encoding='utf-8')).get('books', []):
                existing[b['dir']] = b
        except (OSError, ValueError):
            existing = {}

    added = 0
    skipped = []
    for spec in BOOKS:
        if not is_public_domain(spec['died'], today):
            print(f"[SKIP] {spec['author']} 去世于 {spec['died']}，保护期未届满，不抓")
            continue
        dname = f"{spec['author']}_{spec['book']}"
        bdir = os.path.join(out_root, dname)
        os.makedirs(bdir, exist_ok=True)
        old_works = {w.get('title'): w for w in
                     ((existing.get(dname) or {}).get('works') or [])}
        works = []
        for i, w in enumerate(spec['works'], 1):
            try:
                r = fetch_work(w)
            except Exception as e:
                skipped.append({'title': w, 'group': dname, 'reason': type(e).__name__})
                print(f'  ✗ {w}: {type(e).__name__}')
                r = None
            if not r:
                if not any(s['title'] == w for s in skipped):
                    skipped.append({'title': w, 'group': dname,
                                    'reason': 'MISSING_OR_TOO_SHORT'})
                    print(f'  ✗ {w}: 找不到或太短')
                # 已入库的旧篇目必须保留：重抓失败不等于作品不存在。
                if w in old_works and os.path.isfile(
                        os.path.join(bdir, old_works[w].get('file', ''))):
                    works.append(old_works[w])
                continue
            fn = os.path.join(bdir, f'ch{i:03d}_{re.sub(r"[^0-9A-Za-z一-鿿]", "_", w)}.md')
            with io.open(fn, 'w', encoding='utf-8', newline='\n') as f:
                f.write(r['text'] + '\n')
            works.append({'title': w, 'file': os.path.basename(fn),
                          'pageid': r['pageid'], 'revision': r['revision'],
                          'source_url': r['source_url'], 'chars': r['chars'],
                          'chars_scope': 'CJK U+4E00-U+9FFF after extraction',
                          'sha256': r['sha256'],
                          'sha256_scope': 'normalized body text, UTF-8, no trailing newline'})
            print(f"  ✓ {w:<12}{r['chars']:>6} 字")
        if works:
            added += 1
            existing[dname] = {
                'dir': dname, 'author': spec['author'], 'book': spec['book'],
                'form': spec.get('form'), 'author_died': spec['died'], 'works': works,
                'chars': sum(w['chars'] for w in works),
                'is_selection': len(works) < len(spec['works']),
                'label': 'PUBLIC_DOMAIN_LITERARY',
                'usable_as': '工艺参照组（非签约标签，禁止作为 discrimination 正例）',
            }
        time.sleep(MIN_INTERVAL)

    merged = [existing[k] for k in sorted(existing)]
    with io.open(index_path, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({
            'platform': None,
            'label': 'PUBLIC_DOMAIN_LITERARY',
            'source': 'zh.wikisource.org（公有领域文库）',
            'extractor': 'literary_harvest.py v2',
            'fetched': time.strftime('%Y-%m-%d'),
            'fetched_at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            'license_note': ('仅收录保护期已届满的作品（中国著作权法，去世后第 50 年年底）。'
                             '作者在世或保护期未届满的一律不抓文本。'),
            'usage_note': ('这组**不是签约标签**。它只作「高工艺参照」：'
                           '用来问「我们的写法更接近文学还是更接近网文」，'
                           '不能回答「能不能签约」。'),
            'skipped': skipped,
            'books': merged,
        }, f, ensure_ascii=False, indent=1)
    print(f'\n入库 {added} 部 / 累计 {len(merged)} 部 → {index_path}')
    return 0


def expanded_bibliography():
    """已由 --harvest --root 补齐的条目。各次独立会话受请求上限约束，
    清单随扩样分批追加；此函数只返回书目特徵，供 QA 门槛跨批次检查。"""
    return {
        'authors': sorted({b['author'] for b in BOOKS}),
        'forms': sorted({b['form'] for b in BOOKS if b.get('form')}),
        'collection_count': len(BOOKS),
    }


def selftest():
    ok = True

    def c(cond, msg):
        nonlocal ok
        if not cond:
            print(f'SELFTEST FAIL：{msg}')
            ok = False

    c(all(is_public_domain(b['died']) for b in BOOKS), '只应收录保护期已届满的作者')
    c(MIN_INTERVAL >= 1.0, '限速不得低于 1s')
    c(len({(b['author'], b['book']) for b in BOOKS}) == len(BOOKS), '书目不应重复')
    c(sum(1 for b in BOOKS if b.get('form') == 'fiction') >= 3, '需覆盖小说分层')
    c(sum(1 for b in BOOKS if b.get('form') == 'prose') >= 2, '需覆盖叙事散文分层')
    c(len({b['author'] for b in BOOKS}) >= 10, '作者数不足 10')
    if ok:
        print('SELFTEST PASS：版权边界、限速、书目唯一性')
        return 0
    return 1
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', action='store_true')
    ap.add_argument('--harvest', action='store_true')
    ap.add_argument('--repair-existing', action='store_true',
                    help='离线清理既有文学语料并重建哈希/来源元数据')
    ap.add_argument('--repair-to', help='生成新候选库；拒绝覆盖已有目录')
    ap.add_argument('--root', help='--repair-existing 的目标或 --repair-to / --harvest 的目录')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.list:
        for b in BOOKS:
            print(f"{b['author']}（卒 {b['died']}）《{b['book']}》 {len(b['works'])} 篇")
        return 0
    if a.harvest:
        return harvest(out_root=a.root or OUT_ROOT)
    if a.repair_existing:
        return repair_existing(a.root or OUT_ROOT)
    if a.repair_to:
        if not a.root:
            ap.error('--repair-to 需要 --root 指定源语料目录')
        return repair_to(a.root, a.repair_to)
    ap.error('需要 --list / --harvest / --repair-existing / --repair-to / --selftest')


if __name__ == '__main__':
    sys.exit(main())
