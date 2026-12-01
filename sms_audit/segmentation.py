"""按真实网关规则拆段。

容量规矩（单条 PDU 净荷 140 字节）：
- 单条（无 UDH）：GSM 160 septet，UCS-2 70 个 16-bit 码元
- 长短信 8-bit 参考号 UDH（6 字节）：GSM 153 septet，UCS-2 67 码元
- 长短信 16-bit 参考号 UDH（7 字节）：GSM 152 septet，UCS-2 66 码元

贪心装箱，任何原子（扩展 GSM 字符 / emoji 代理对 / ZWJ 字形簇）都不会被
劈到两段；若一个原子本身超过整段容量直接抛错而不是静默写坏。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .encoding import GSM_7BIT, Atom, atoms_for, detect_encoding

SINGLE_GSM_CAP = 160
SINGLE_UCS2_CAP = 70
MULTI_GSM_CAP = {8: 153, 16: 152}
MULTI_UCS2_CAP = {8: 67, 16: 66}

# UDH 长度（字节），8bit 参考号 IEI=00 长度 5，加 UDHL 共 6；16bit 共 7
UDH_OCTETS = {8: 6, 16: 7}


@dataclass
class Segment:
    index: int            # 段号，从 1 开始
    text: str             # 该段承载的原文
    units_used: int       # 实际占用单位数
    capacity: int         # 该段容量


@dataclass
class SplitResult:
    encoding: str
    ref_bits: int
    is_concatenated: bool
    udh_octets: int
    capacity_per_segment: int
    segments: List[Segment]

    @property
    def segment_count(self) -> int:
        return len(self.segments)


def _capacities(encoding: str, ref_bits: int):
    if encoding == GSM_7BIT:
        return SINGLE_GSM_CAP, MULTI_GSM_CAP[ref_bits]
    return SINGLE_UCS2_CAP, MULTI_UCS2_CAP[ref_bits]


def split_payload(text: str, encoding: str = None, ref_bits: int = 8) -> SplitResult:
    """把已完成签名/退订拼接的最终正文拆成计费段。"""
    if encoding is None:
        encoding = detect_encoding(text)
    if ref_bits not in (8, 16):
        raise ValueError("ref_bits 只能是 8 或 16")

    single_cap, multi_cap = _capacities(encoding, ref_bits)
    atoms = atoms_for(text, encoding)
    total_units = sum(a.units for a in atoms)

    if total_units <= single_cap:
        return SplitResult(
            encoding=encoding,
            ref_bits=ref_bits,
            is_concatenated=False,
            udh_octets=0,
            capacity_per_segment=single_cap,
            segments=[Segment(1, text, total_units, single_cap)],
        )

    segments: List[Segment] = []
    current: List[Atom] = []
    used = 0
    for atom in atoms:
        if atom.units > multi_cap:
            raise ValueError(
                f"不可拆分字形簇 {atom.text!r} 占 {atom.units} 单位，"
                f"超过单段容量 {multi_cap}，无法下发"
            )
        if used + atom.units > multi_cap:
            segments.append(
                Segment(
                    len(segments) + 1,
                    "".join(a.text for a in current),
                    used,
                    multi_cap,
                )
            )
            current = []
            used = 0
        current.append(atom)
        used += atom.units

    if current:
        segments.append(
            Segment(
                len(segments) + 1,
                "".join(a.text for a in current),
                used,
                multi_cap,
            )
        )

    return SplitResult(
        encoding=encoding,
        ref_bits=ref_bits,
        is_concatenated=True,
        udh_octets=UDH_OCTETS[ref_bits],
        capacity_per_segment=multi_cap,
        segments=segments,
    )
