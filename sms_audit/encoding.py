"""GSM 03.38 与 UCS-2 编码判定、码元计数、不可拆分字形簇。

真实规矩：
- GSM 7-bit 基本表字符占 1 个 septet；扩展表字符（ESC + 字符）占 2 个 septet。
- 文本中只要出现一个 GSM 字符表以外的字符，整条消息降级为 UCS-2（每个 BMP
  字符 2 字节 = 1 个 16-bit 码元，星平面字符用代理对，占 2 个码元）。
- UCS-2 拆段时代理对、ZWJ 字形簇、旗标、肤色修饰、组合记号不能被劈开。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import List, Optional

# ---------------------------------------------------------------------------
# GSM 03.38 基本字符表（单 septet）。含 LF/CR/FF 三个控制字符。
# ---------------------------------------------------------------------------
_GSM_BASIC_STR = (
    "@£$¥èéùìòÇ\nØøÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ "
    "!\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM_BASIC = frozenset(_GSM_BASIC_STR + "\r\x0c")  # 0x0D CR, 0x0A FF

# ---------------------------------------------------------------------------
# GSM 扩展表：编码时先发 ESC(0x1B) 再发字符，所以占 2 septet。
# value 为审计时建议的基本表替代字符（无法体面替代时给空串）。
# 0x65 同时映射希腊大写字母 ALPHA 与反斜杠，两个都收进来。
# ---------------------------------------------------------------------------
GSM_EXTENSION = {
    "^": "",
    "{": "(",
    "}": ")",
    "[": "(",
    "]": ")",
    "€": "EUR",
    "~": "-",
    "|": "/",
    "\\": "/",
    "Α": "A",
}

GSM_7BIT = "GSM_7BIT"
UCS2 = "UCS2"


@dataclass
class Atom:
    """不可拆分的最小片段。

    text:  原始字符片段
    units: 占用的计费单位数（GSM 下为 septet，UCS-2 下为 16-bit 码元）
    utf16_start / utf16_len: 在整段文本中的 UTF-16 码元偏移，供页面标红
    """

    text: str
    units: int
    utf16_start: int
    utf16_len: int


def gsm_char_cost(ch: str) -> Optional[int]:
    """单个字符的 GSM septet 代价；不在 GSM 表内返回 None。"""
    if ch in GSM_BASIC:
        return 1
    if ch in GSM_EXTENSION:
        return 2
    return None


def detect_encoding(text: str) -> str:
    """整条文案的编码：出现任何非 GSM 字符即降级 UCS-2。"""
    for ch in text:
        if ch not in GSM_BASIC and ch not in GSM_EXTENSION:
            return UCS2
    return GSM_7BIT


def gsm_septets(text: str) -> int:
    """GSM 7-bit 编码后的 septet 总数；非 GSM 字符抛错。"""
    total = 0
    for ch in text:
        cost = gsm_char_cost(ch)
        if cost is None:
            raise ValueError(f"字符 {ch!r} 无法用 GSM 03.38 表示")
        total += cost
    return total


def ucs2_units(text: str) -> int:
    """UCS-2 码元数（星平面字符按代理对算 2）。"""
    return sum(1 if ord(ch) <= 0xFFFF else 2 for ch in text)


def gsm_atoms(text: str) -> List[Atom]:
    """GSM 文本切原子：基本字符 1 单位，扩展字符整颗 2 单位不可拆。"""
    atoms: List[Atom] = []
    utf16_pos = 0
    for ch in text:
        cost = gsm_char_cost(ch)
        if cost is None:
            raise ValueError(f"字符 {ch!r} 无法用 GSM 03.38 表示")
        atoms.append(Atom(ch, cost, utf16_pos, 1))
        utf16_pos += 1
    return atoms


# --- UCS-2 字形簇判定 -------------------------------------------------------

def _is_regional_indicator(cp: int) -> bool:
    return 0x1F1E6 <= cp <= 0x1F1FF


def _is_skin_tone(cp: int) -> bool:
    return 0x1F3FB <= cp <= 0x1F3FF


def _is_variation_selector(cp: int) -> bool:
    return 0xFE00 <= cp <= 0xFE0F


def _is_combining(cp: int) -> bool:
    return unicodedata.combining(chr(cp)) != 0


def ucs2_atoms(text: str) -> List[Atom]:
    """把 UCS-2 文本切成不可跨段的字形簇。

    吸收规则：
    - 代理对整体（星平面字符 2 码元）
    - 组合记号、变体选择符、emoji 肤色修饰、键帽包围符 U+20E3
    - ZWJ(U+200D) 连同其后的基字符（家庭/职业 emoji 连字）
    - 两个区域指示符组成的国旗
    """
    cps = [ord(ch) for ch in text]
    atoms: List[Atom] = []
    i = 0
    utf16_pos = 0
    n = len(cps)

    while i < n:
        start = i
        cluster = [cps[i]]
        i += 1

        # 国旗：区域指示符必须两两配对
        if _is_regional_indicator(cps[start]):
            if i < n and _is_regional_indicator(cps[i]):
                cluster.append(cps[i])
                i += 1
        else:
            # 不断吸收附着在基字符上的修饰/连字部分
            while i < n:
                cp = cps[i]
                if cp == 0x200D:  # ZWJ + 下一个基字符
                    cluster.append(cp)
                    i += 1
                    if i < n:
                        cluster.append(cps[i])
                        i += 1
                    continue
                if (
                    _is_combining(cp)
                    or _is_variation_selector(cp)
                    or _is_skin_tone(cp)
                    or cp == 0x20E3  # combining enclosing keycap
                ):
                    cluster.append(cp)
                    i += 1
                    continue
                break

        cluster_text = "".join(chr(cp) for cp in cluster)
        units = sum(1 if cp <= 0xFFFF else 2 for cp in cluster)
        utf16_len = sum(1 if cp <= 0xFFFF else 2 for cp in cluster)
        atoms.append(Atom(cluster_text, units, utf16_pos, utf16_len))
        utf16_pos += utf16_len

    return atoms


def atoms_for(text: str, encoding: str) -> List[Atom]:
    if encoding == GSM_7BIT:
        return gsm_atoms(text)
    return ucs2_atoms(text)
