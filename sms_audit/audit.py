"""单条文案的全流程审计：拼接签名/退订 → 编码判定 → 拆段 → 计费 → 替换测算。"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional

from .carriers import CarrierProfile, Payload, bill
from .encoding import GSM_7BIT, UCS2, detect_encoding, ucs2_units
from .naive import naive_estimate
from .offenders import Offender, apply_replacements, describe_impact, find_offenders
from .segmentation import SplitResult, split_payload


@dataclass
class Message:
    id: str
    msisdn: str
    body: str
    is_marketing: bool = False
    signature: Optional[str] = None
    note: str = ""


@dataclass
class FixedScenario:
    payload: str
    encoding: str
    segment_count: int
    bill: Decimal
    savings_per_send: Decimal
    savings_per_10000: Decimal
    impact_text: str


@dataclass
class CarrierAudit:
    carrier: CarrierProfile
    payload: Payload
    encoding: str
    body_encoding: str                 # 不含签名/退订时的编码，用于识别“签名拖累”
    split: SplitResult
    offenders: List[Offender]
    bill_amount: Decimal
    naive_segments: int
    naive_bill: Decimal
    reasons: List[str]
    fixed: Optional[FixedScenario]
    signature_downgrade: bool


def _build_reasons(
    audit_encoding: str,
    body_encoding: str,
    payload: Payload,
    split: SplitResult,
    carrier: CarrierProfile,
    offenders: List[Offender],
    naive_segments: int,
) -> List[str]:
    reasons: List[str] = []
    has_sig = any(s.kind == "signature" for s in payload.spans)
    has_optout = any(s.kind == "optout" for s in payload.spans)

    if audit_encoding == UCS2:
        actionable = [o for o in offenders if o.kind == "encoding_downgrade"]
        if actionable:
            names = "、".join(
                f"{o.char!r}(U+{ord(o.char):04X})" for o in actionable[:5]
            )
            reasons.append(
                f"正文含非 GSM 字符 {names}，整条降级 UCS-2：单段容量 160→70，"
                "长短信 153→67"
            )
        if body_encoding == GSM_7BIT and audit_encoding == UCS2:
            reasons.append(
                "文案正文本身可走 GSM-7bit，但平台自动拼接的中文签名/退订"
                "把整条拖成 UCS-2"
            )
    double = [o for o in offenders if o.kind == "double_septet"]
    if double:
        names = "、".join(f"{o.char!r}" for o in double[:5])
        reasons.append(f"GSM 扩展表字符 {names} 每个占 2 septet，临界长度会多拆段")
    if split.is_concatenated:
        reasons.append(
            f"长短信每段带 {split.udh_octets} 字节 UDH 拆段头，"
            f"单段容量降为 {split.capacity_per_segment}（无 UDH 时"
            f"{'160' if audit_encoding == GSM_7BIT else '70'}）"
        )
    if carrier.ref_bits == 16:
        reasons.append(
            "联通 16bit 参考号 UDH 比 8bit 多 1 字节，每段容量再少 1 个单位"
            "（GSM 152 / UCS2 66），临界文案可能比移动/电信多拆一段"
        )
    if has_sig:
        pos = next(s for s in payload.spans if s.kind == "signature")
        where = "前置" if pos.start == 0 else "后置"
        reasons.append(
            f"平台自动拼接的签名 {payload.signature}（{where}）按正文一并计费，"
            f"占 {ucs2_units(payload.signature)} 个 UCS-2 码元"
        )
    if has_optout:
        span = next(s for s in payload.spans if s.kind == "optout")
        reasons.append(
            f"电信网关对营销短信强制拼接 {payload.optout!r}，占 "
            f"{span.utf16_end - span.utf16_start} 码元并计入段数"
        )
    if not reasons and naive_segments != split.segment_count:
        reasons.append("估段口径与网关 PDU 拆段口径不一致")
    return reasons


def audit_message(
    msg: Message,
    carrier: CarrierProfile,
    signature_position: Optional[str] = None,
) -> CarrierAudit:
    payload = carrier.build_payload(
        body=msg.body,
        signature=msg.signature,
        is_marketing=msg.is_marketing,
        signature_position=signature_position,
    )
    encoding = detect_encoding(payload.text)
    body_encoding = detect_encoding(msg.body)
    split = split_payload(payload.text, encoding, carrier.ref_bits)
    offenders = find_offenders(payload.text, encoding, spans=payload.spans)
    amount = bill(carrier, split.segment_count)

    naive_segments = naive_estimate(msg.body)
    naive_bill = carrier.price_per_segment * naive_segments

    fixed: Optional[FixedScenario] = None
    actionable = [o for o in offenders if o.actionable]
    if actionable:
        new_text = apply_replacements(payload.text, offenders)
        new_enc = detect_encoding(new_text)
        new_split = split_payload(new_text, new_enc, carrier.ref_bits)
        new_amount = bill(carrier, new_split.segment_count)
        savings = amount - new_amount
        if savings > 0 or new_enc != encoding:
            fixed = FixedScenario(
                payload=new_text,
                encoding=new_enc,
                segment_count=new_split.segment_count,
                bill=new_amount,
                savings_per_send=savings,
                savings_per_10000=savings * 10000,
                impact_text=describe_impact(split.segment_count, new_split.segment_count),
            )

    sig_downgrade = body_encoding == GSM_7BIT and encoding == UCS2
    reasons = _build_reasons(
        encoding, body_encoding, payload, split, carrier, offenders, naive_segments
    )

    return CarrierAudit(
        carrier=carrier,
        payload=payload,
        encoding=encoding,
        body_encoding=body_encoding,
        split=split,
        offenders=offenders,
        bill_amount=amount,
        naive_segments=naive_segments,
        naive_bill=naive_bill,
        reasons=reasons,
        fixed=fixed,
        signature_downgrade=sig_downgrade,
    )


def audit_all(
    messages: List[Message],
    carriers: Dict[str, CarrierProfile],
) -> Dict[str, List[CarrierAudit]]:
    """返回 {消息 id: [三家运营商各自的审计结果]}。"""
    result: Dict[str, List[CarrierAudit]] = {}
    for msg in messages:
        result[msg.id] = [audit_message(msg, p) for p in carriers.values()]
    return result
