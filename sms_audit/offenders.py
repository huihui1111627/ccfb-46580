"""定位导致段数变多的字符，给出可落地的替换建议与替换后的收益。

两类“问题字符”：
1. encoding_downgrade：GSM 表外字符，一个就逼整条降级 UCS-2（容量 160→70）。
   - 弯引号、全角标点、em dash、省略号等大多有 ASCII 安全替代（NFKC 或映射表）
   - emoji、星平面生僻字（代理对，占 2 码元）建议删除/换文字描述
   - 普通 BMP 汉字若出现在“本可全 GSM”的消息里（如英文验证码被汉字签名
     污染），列为信息项，标明来自正文还是平台自动拼接部分
2. double_septet：GSM 扩展表字符，每个占 2 septet，临界长度时会多拆一段。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional

from .encoding import (
    GSM_BASIC,
    GSM_EXTENSION,
    GSM_7BIT,
    UCS2,
)

# 显式替换表；其余优先尝试 NFKC 兼容分解。
_EXPLICIT_REPLACE = {
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
    "—": "-",
    "–": "-",
    "…": "...",
    "　": " ",          # 全角空格
    "，": ",",
    "。": ".",
    "！": "!",
    "？": "?",
    "：": ":",
    "；": ";",
    "（": "(",
    "）": ")",
    "【": "[",
    "】": "]",
    "《": "<",
    "》": ">",
    "、": ",",
}


@dataclass
class Offender:
    char: str
    unicode_name: str
    kind: str                       # encoding_downgrade | double_septet | cjk_info
    first_char_offset: int          # Python str 偏移
    utf16_offset: int               # UTF-16 偏移（页面 JS 用）
    utf16_len: int
    count: int
    replacement: Optional[str]
    note: str
    actionable: bool                # 是否纳入“一键替换后”测算
    span_kind: str = "body"         # body | signature | optout —— 字符来自哪部分


def _safe_replacement(ch: str) -> Optional[str]:
    if ch in _EXPLICIT_REPLACE:
        return _EXPLICIT_REPLACE[ch]
    nfkc = unicodedata.normalize("NFKC", ch)
    if nfkc != ch and all(c in GSM_BASIC or c in GSM_EXTENSION for c in nfkc):
        return nfkc
    return None


def _char_note(ch: str, kind: str, replacement: Optional[str]) -> str:
    cp = ord(ch)
    if kind == "double_septet":
        return "GSM 扩展表字符，编码需 ESC 转义，占 2 个 septet"
    if cp > 0xFFFF:
        return (
            "星平面字符，UCS-2 下占 2 个码元且不可跨段；"
            + ("建议删除或改用文字描述" if replacement is None else f"可替换为 {replacement!r}")
        )
    # 表情符号（BMP 内也有少量，如 ☎）
    if unicodedata.category(ch).startswith("So"):
        return "符号/emoji 不在 GSM 表内，逼整条降级 UCS-2；建议删除或换文字"
    if replacement is not None:
        return f"非 GSM 字符，一个即逼整条降级 UCS-2（160→70）；可替换为 {replacement!r}"
    return "非 GSM 字符，逼整条降级 UCS-2；无 ASCII 安全替代，需保留或改写"


def _span_at(spans, char_offset: int) -> str:
    for sp in spans:
        if sp.start <= char_offset < sp.end:
            return sp.kind
    return "body"


def find_offenders(text: str, encoding: str, spans=None) -> List[Offender]:
    """扫描最终正文（含签名/退订），按首次出现顺序去重输出问题字符。"""
    seen: Dict[str, Offender] = {}
    utf16_cursor = 0

    for idx, ch in enumerate(text):
        u16len = 1 if ord(ch) <= 0xFFFF else 2

        if encoding == GSM_7BIT and ch in GSM_EXTENSION:
            if ch not in seen:
                repl = GSM_EXTENSION[ch] or None
                seen[ch] = Offender(
                    char=ch,
                    unicode_name=unicodedata.name(ch, f"U+{ord(ch):04X}"),
                    kind="double_septet",
                    first_char_offset=idx,
                    utf16_offset=utf16_cursor,
                    utf16_len=u16len,
                    count=1,
                    replacement=repl,
                    note=_char_note(ch, "double_septet", repl),
                    actionable=repl is not None,
                    span_kind=_span_at(spans, idx) if spans else "body",
                )
            else:
                seen[ch].count += 1

        elif encoding == UCS2 and ch not in GSM_BASIC and ch not in GSM_EXTENSION:
            if ch not in seen:
                repl = _safe_replacement(ch)
                is_cjk = "CJK" in unicodedata.name(ch, "")
                # BMP 常用汉字且无替代：信息项（可能是正常中文内容）
                kind = "cjk_info" if (is_cjk and repl is None and cp_is_bmp(ch)) else "encoding_downgrade"
                seen[ch] = Offender(
                    char=ch,
                    unicode_name=unicodedata.name(ch, f"U+{ord(ch):04X}"),
                    kind=kind,
                    first_char_offset=idx,
                    utf16_offset=utf16_cursor,
                    utf16_len=u16len,
                    count=1,
                    replacement=repl,
                    note=_char_note(ch, kind, repl),
                    actionable=repl is not None and kind == "encoding_downgrade",
                    span_kind=_span_at(spans, idx) if spans else "body",
                )
            else:
                seen[ch].count += 1

        utf16_cursor += u16len

    return list(seen.values())


def cp_is_bmp(ch: str) -> bool:
    return ord(ch) <= 0xFFFF


def apply_replacements(text: str, offenders: List[Offender]) -> str:
    """对所有 actionable 的问题字符执行替换，返回新正文（保持其余字符不变）。"""
    mapping = {
        o.char: o.replacement
        for o in offenders
        if o.actionable and o.replacement is not None
    }
    if not mapping:
        return text
    return "".join(mapping.get(ch, ch) for ch in text)


def describe_impact(before_segments: int, after_segments: int) -> str:
    if after_segments < before_segments:
        return f"{before_segments} 段 → {after_segments} 段，少拆 {before_segments - after_segments} 段"
    if after_segments == before_segments:
        return (
            f"仍为 {before_segments} 段（编码可能已回到 GSM-7bit，单段容量恢复，"
            "后续加字不再轻易多拆）"
        )
    return f"{before_segments} 段 → {after_segments} 段"
