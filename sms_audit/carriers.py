"""运营商网关画像与计费规则（仿真模型，规则差异均显式可配置）。

建模的三家运营商规则（行业常见做法的仿真，非某家官方报价）：

| 画像   | 签名位置        | 长短信参考号 | 段容量 GSM/UCS2 | 营销退订        | 单价(元/段) |
|--------|-----------------|--------------|-----------------|-----------------|-------------|
| 中国移动 | 强制前置【】     | 8bit  (6B UDH) | 153 / 67        | 不自动加        | 0.045       |
| 中国联通 | 前置或后置可选   | 16bit (7B UDH) | 152 / 66        | 不自动加        | 0.040       |
| 中国电信 | 强制前置【】     | 8bit  (6B UDH) | 153 / 67        | 营销强制"回T退订" | 0.042       |

注意：同一段文案在联通 16bit UDH 下每段容量小 1 个单位，临界长度可能比
移动/电信多拆一段——这是真实的网关差异，不是计费错误。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from .encoding import ucs2_units


@dataclass
class Span:
    """自动拼接部分在最终正文中的位置（char 为 Python 索引，utf16 供页面用）。"""

    kind: str            # "signature" | "optout" | "body"
    start: int
    end: int
    utf16_start: int
    utf16_end: int


@dataclass
class Payload:
    text: str
    spans: list
    signature: str
    optout: str


@dataclass
class CarrierProfile:
    code: str
    name: str
    ref_bits: int
    signature_positions: tuple          # 允许的签名位置
    default_signature_position: str
    force_optout_for_marketing: bool
    optout_text: str
    price_per_segment: Decimal

    def build_payload(
        self,
        body: str,
        signature: Optional[str] = None,
        is_marketing: bool = False,
        signature_position: Optional[str] = None,
    ) -> Payload:
        position = signature_position or self.default_signature_position
        if position not in self.signature_positions:
            raise ValueError(
                f"{self.name} 网关只支持签名位置 {self.signature_positions}，"
                f"不支持 {position!r}"
            )
        sig = f"【{signature}】" if signature else ""
        optout = self.optout_text if (is_marketing and self.force_optout_for_marketing) else ""

        spans: list = []
        parts = []
        cursor_char = 0
        cursor_u16 = 0

        def push(kind: str, piece: str):
            nonlocal cursor_char, cursor_u16
            if not piece:
                return
            spans.append(
                Span(
                    kind,
                    cursor_char,
                    cursor_char + len(piece),
                    cursor_u16,
                    cursor_u16 + ucs2_units(piece),
                )
            )
            parts.append(piece)
            cursor_char += len(piece)
            cursor_u16 += ucs2_units(piece)

        if sig and position == "prefix":
            push("signature", sig)
        push("body", body)
        if sig and position == "suffix":
            push("signature", sig)
        if optout:
            push("optout", optout)

        return Payload("".join(parts), spans, sig, optout)


CMCC = CarrierProfile(
    code="CMCC",
    name="中国移动",
    ref_bits=8,
    signature_positions=("prefix",),
    default_signature_position="prefix",
    force_optout_for_marketing=False,
    optout_text="",
    price_per_segment=Decimal("0.045"),
)

CUCC = CarrierProfile(
    code="CUCC",
    name="中国联通",
    ref_bits=16,
    signature_positions=("prefix", "suffix"),
    default_signature_position="suffix",
    force_optout_for_marketing=False,
    optout_text="",
    price_per_segment=Decimal("0.040"),
)

CTCC = CarrierProfile(
    code="CTCC",
    name="中国电信",
    ref_bits=8,
    signature_positions=("prefix",),
    default_signature_position="prefix",
    force_optout_for_marketing=True,
    optout_text="回T退订",
    price_per_segment=Decimal("0.042"),
)

CARRIERS = {p.code: p for p in (CMCC, CUCC, CTCC)}


def bill(profile: CarrierProfile, segment_count: int) -> Decimal:
    """一条消息的实际网关费用 = 段数 × 每段单价。"""
    return profile.price_per_segment * segment_count
