#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_testkit.py — 夹具共用的最小断言装置

**为什么要有**：`server/tests/` 下 70 余个夹具此前各自复制同一段 5 行代码

```python
FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'} [{name}]" + ("" if ok else f" —— {detail}"))
    if not ok:
        FAILS.append(name)
```

复制粘贴的直接代价不是行数，而是**改一处要改 70 余处**：输出格式（PASS/FAIL
对齐、失败详情前缀）只要想调一次，就得挨个文件改，实际结果是谁都不敢动。
把装置收成一份，格式改动只发生在这里。

### 为什么是 `make_check()` 而不是共享的 `FAILS`

第一版写的是 `from _testkit import FAILS, check`，让所有夹具共用同一个 list。
**这是错的**，而且比原样复制更危险：原实现每个文件一个 `FAILS`，
互不可见；共享之后，同一进程内先跑失败的那个夹具会把名字留在表里，
后跑的夹具读到非空表就报失败——**一个夹具的真失败会伪造出第二个假失败**，
而且看上去像后者自己坏了。

实际执行模型是每个夹具单独起进程，所以这个洞当时没被触发。但
「现在不会走到」不等于「安全」：只要有人加一句 `unittest discover` 指向
`server/tests`，或者把两个夹具 import 进同一个进程做联调，就会中招。
审查时这条被点出来，是因为它把**构造上安全**改成了**靠调用方式才安全**。

现在每个夹具拿到的是**自己独占的 list**：

```python
from _testkit import make_check

FAILS, check = make_check()
```

实现只有一份，状态各归各的——两头都占。

### 不收什么

**不要**在这里放 `write()` / `make_book()` 之类的建库助手：各夹具的默认
字数、章节数、占位文本都不一样，强行统一会把这些差异藏进参数默认值里，
反而更难读。只收「行为完全一致」的那一段。
"""
from __future__ import annotations

from typing import Callable


def make_check() -> tuple[list[str], Callable[..., None]]:
    """返回 `(FAILS, check)`，两者绑定，且为该调用方独占。"""
    fails: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        """打印一行 PASS/FAIL；失败时把名字记进本夹具的 `FAILS`。"""
        print(f"  {'PASS' if ok else 'FAIL'} [{name}]" + ("" if ok else f" —— {detail}"))
        if not ok:
            fails.append(name)

    return fails, check
