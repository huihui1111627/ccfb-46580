"""把全部审计结果序列化为前端可用的 JSON 模型。"""

from __future__ import annotations

import random
from decimal import Decimal
from typing import Dict, List

from .audit import CarrierAudit, Message, audit_message
from .carriers import CARRIERS
from .concat import avoidance_recommendations, simulate
from .data import DENSE_BODY, build_scenarios
from .encoding import detect_encoding, ucs2_units
from .segmentation import split_payload


def _money(d: Decimal) -> float:
    return float(d.quantize(Decimal("0.000001")))


def _offender_dict(o) -> dict:
    return {
        "char": o.char,
        "codepoint": f"U+{ord(o.char):04X}",
        "name": o.unicode_name,
        "kind": o.kind,
        "count": o.count,
        "replacement": o.replacement,
        "actionable": o.actionable,
        "note": o.note,
        "spanKind": o.span_kind,
        "utf16Offset": o.utf16_offset,
        "utf16Len": o.utf16_len,
    }


def _segment_ranges(payload_text: str, encoding: str, segments: List) -> List[dict]:
    """根据每段原文反推它在最终正文中的 UTF-16 区间，供页面分块渲染。"""
    ranges = []
    cursor = 0
    for seg in segments:
        start = cursor
        cursor += ucs2_units(seg.text) if encoding == "UCS2" else len(seg.text)
        ranges.append({
            "index": seg.index,
            "text": seg.text,
            "utf16Start": start,
            "utf16End": cursor,
            "unitsUsed": seg.units_used,
            "capacity": seg.capacity,
        })
    return ranges


def serialize_carrier_audit(a: CarrierAudit) -> dict:
    return {
        "carrierCode": a.carrier.code,
        "carrierName": a.carrier.name,
        "refBits": a.carrier.ref_bits,
        "pricePerSegment": _money(a.carrier.price_per_segment),
        "payload": a.payload.text,
        "spans": [
            {
                "kind": s.kind,
                "start": s.start,
                "end": s.end,
                "utf16Start": s.utf16_start,
                "utf16End": s.utf16_end,
            }
            for s in a.payload.spans
        ],
        "encoding": a.encoding,
        "bodyEncoding": a.body_encoding,
        "signatureDowngrade": a.signature_downgrade,
        "isConcatenated": a.split.is_concatenated,
        "udhOctets": a.split.udh_octets,
        "capacityPerSegment": a.split.capacity_per_segment,
        "segmentCount": a.split.segment_count,
        "segments": _segment_ranges(
            a.payload.text, a.encoding, a.split.segments
        ),
        "offenders": [_offender_dict(o) for o in a.offenders],
        "bill": _money(a.bill_amount),
        "naiveSegments": a.naive_segments,
        "naiveBill": _money(a.naive_bill),
        "reasons": a.reasons,
        "fixed": None
        if a.fixed is None
        else {
            "payload": a.fixed.payload,
            "encoding": a.fixed.encoding,
            "segmentCount": a.fixed.segment_count,
            "bill": _money(a.fixed.bill),
            "savingsPerSend": _money(a.fixed.savings_per_send),
            "savingsPer10000": _money(a.fixed.savings_per_10000),
            "impactText": a.fixed.impact_text,
        },
    }


def _dense_segment_count() -> int:
    payload = "【云购商城】" + DENSE_BODY
    enc = detect_encoding(payload)
    return split_payload(payload, enc, 8).segment_count


def build_model(messages: List[Message], seed: int = 42) -> dict:
    per_message = []
    # 汇总
    totals = {
        code: {
            "auditedSegments": 0,
            "naiveSegments": 0,
            "auditedBill": Decimal("0"),
            "naiveBill": Decimal("0"),
        }
        for code in CARRIERS
    }

    for msg in messages:
        audits = [audit_message(msg, p) for p in CARRIERS.values()]
        for a in audits:
            t = totals[a.carrier.code]
            t["auditedSegments"] += a.split.segment_count
            t["naiveSegments"] += a.naive_segments
            t["auditedBill"] += a.bill_amount
            t["naiveBill"] += a.naive_bill
        per_message.append({
            "id": msg.id,
            "msisdn": msg.msisdn,
            "body": msg.body,
            "isMarketing": msg.is_marketing,
            "signature": msg.signature,
            "note": msg.note,
            "audits": [serialize_carrier_audit(a) for a in audits],
        })

    carrier_summary = []
    for code, t in totals.items():
        carrier_summary.append({
            "carrierCode": code,
            "carrierName": CARRIERS[code].name,
            "auditedSegments": t["auditedSegments"],
            "naiveSegments": t["naiveSegments"],
            "segmentGap": t["auditedSegments"] - t["naiveSegments"],
            "gapPct": round(
                100.0 * (t["auditedSegments"] - t["naiveSegments"])
                / t["naiveSegments"], 2
            ),
            "auditedBill": _money(t["auditedBill"]),
            "naiveBill": _money(t["naiveBill"]),
            "overcharge": _money(t["auditedBill"] - t["naiveBill"]),
        })

    # 拼接冲突仿真
    scenarios = build_scenarios(segments_per_msg=_dense_segment_count())
    scenario_results = []
    for key, sc in scenarios.items():
        r = simulate(
            key,
            sc["schedule"],
            bits=sc["bits"],
            per_phone=sc["per_phone"],
            loss_rate=sc["loss_rate"],
            jitter=sc["jitter"],
            rng=random.Random(seed),
        )
        scenario_results.append({
            "key": key,
            "title": sc["title"],
            "bits": r.bits,
            "perPhone": r.per_phone,
            "messagesSent": r.messages_sent,
            "segmentsSent": r.segments_sent,
            "segmentsLost": r.segments_lost,
            "clean": r.clean,
            "mixed": r.mixed,
            "dropped": r.dropped,
            "misjoinRatePct": round(100.0 * r.mixed / r.messages_sent, 2),
            "misjoinEvents": r.misjoin_events,
            "safeInterval": round(r.safe_interval, 3),
            "safeRate": round(r.safe_rate, 2),
            "timeout": r.timeout,
            "avgSegments": round(r.avg_segments, 2),
            "recommendations": avoidance_recommendations(r),
            "timeline": [
                {
                    "t": round(e.t, 2),
                    "level": e.level,
                    "kind": e.kind,
                    "msisdn": e.msisdn,
                    "ref": e.ref,
                    "msgId": e.msg_id,
                    "seq": e.seq,
                    "total": e.total,
                    "detail": e.detail,
                }
                for e in r.timeline
            ],
            "statuses": [
                {
                    "msgId": s.msg_id,
                    "msisdn": s.msisdn,
                    "ref": s.ref,
                    "status": s.status,
                    "mixedWith": s.mixed_with,
                    "missingSeqs": s.missing_seqs,
                }
                for s in r.statuses
                if s.status != "clean"
            ],
        })

    return {
        "messages": per_message,
        "carrierSummary": carrier_summary,
        "scenarios": scenario_results,
        "rules": {
            "singleGsmCap": 160,
            "singleUcs2Cap": 70,
            "multiGsmCap": {"8": 153, "16": 152},
            "multiUcs2Cap": {"8": 67, "16": 66},
            "reassemblyTimeoutSec": 30,
        },
    }
