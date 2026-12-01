"""客户侧的粗放估段基线：字数除以固定长度。

这正是账单纠纷里客户自己算账的方式——不知道 UDH 头部开销、不知道签名/退订
也会计费、不知道一个弯引号会让整条降级、Python len() 还把 emoji 算成 1 个字。
"""

from __future__ import annotations

import math


def naive_estimate(body: str) -> int:
    """纯 ASCII 按 160 字一条，其余按 70 字一条，向上取整，不看其他规则。"""
    if not body:
        return 0
    if all(ord(ch) < 128 for ch in body):
        cap = 160
    else:
        cap = 70
    return math.ceil(len(body) / cap)
