"""长短信 UDH 参考号分配与手机端重组仿真。

真实机制：
- 每条长短信的每一段都带同一个参考号（CSMP reference），段内带段号与总段数，
  手机按（发送方，参考号）收集，集齐后拼接展示。
- 参考号位数有限：8bit 网关 0..255 循环，16bit 0..65535 循环。
- 手机重组有超时窗口（本仿真取行业常见 30 秒），超时丢弃未集齐的段。
- 真实空口可能丢段、乱序、抖动。参考号在窗口内被第二条消息复用且第一条
  未集齐时，后一条的段会被手机拼进前一条的槽位——这就是用户看到的
  “长短信中间串进另一条内容”。

仿真采用常见手机固件的重组策略：槽位按参考号持有到超时；新消息复用同一
参考号时，缺失槽位直接被新消息的段填掉，集齐后作为一条混合内容展示。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

DEFAULT_TIMEOUT = 30.0


class RefAllocator:
    """参考号分配器。per_phone=False 即网关全局计数器（最危险的真实配置）。"""

    def __init__(self, bits: int, per_phone: bool = False):
        if bits not in (8, 16):
            raise ValueError("bits 只能是 8 或 16")
        self.bits = bits
        self.modulus = 1 << bits
        self.per_phone = per_phone
        self._global = 0
        self._per_phone: Dict[str, int] = {}

    def next_ref(self, msisdn: str) -> int:
        if self.per_phone:
            ref = self._per_phone.get(msisdn, 0) % self.modulus
            self._per_phone[msisdn] = ref + 1
            return ref
        ref = self._global % self.modulus
        self._global += 1
        return ref


@dataclass
class TimelineEvent:
    t: float
    level: str                 # info | warn | bad
    kind: str                  # send | arrive | reuse | misjoin | drop | deliver
    msisdn: str
    ref: int
    msg_id: str
    seq: Optional[int]
    total: Optional[int]
    detail: str


@dataclass
class MessageStatus:
    msg_id: str
    msisdn: str
    ref: int
    total: int
    send_time: float
    status: str                # clean | mixed | dropped
    mixed_with: List[str] = field(default_factory=list)
    missing_seqs: List[int] = field(default_factory=list)
    finish_time: Optional[float] = None


@dataclass
class SimulationResult:
    scenario: str
    bits: int
    per_phone: bool
    messages_sent: int
    segments_sent: int
    segments_lost: int
    clean: int
    mixed: int
    dropped: int
    misjoin_events: int
    statuses: List[MessageStatus]
    timeline: List[TimelineEvent]
    safe_interval: float
    safe_rate: float
    timeout: float
    avg_segments: float


@dataclass
class _Slot:
    msg_id: str
    total: int
    deadline: float
    received: Dict[int, Tuple[str, float]] = field(default_factory=dict)
    created_at: float = 0.0


def critical_rate(segments_per_msg: float, timeout: float, bits: int) -> Tuple[float, float]:
    """返回（安全最小发送间隔秒, 临界发送速率 条/秒）。

    参考号在重组窗口内不被复用才安全：
        窗口内发出的长短信条数 ≤ 2^bits / 每条段数
    => 间隔 Δt ≥ timeout × 每条段数 / 2^bits
    """
    modulus = 1 << bits
    interval = timeout * segments_per_msg / modulus
    return interval, 1.0 / interval if interval > 0 else float("inf")


def simulate(
    scenario: str,
    schedule: List[Tuple[str, str, float, int]],   # (msg_id, msisdn, send_time, segment_count)
    bits: int,
    per_phone: bool = False,
    loss_rate: float = 0.0,
    jitter: float = 0.0,
    timeout: float = DEFAULT_TIMEOUT,
    rng: Optional[random.Random] = None,
) -> SimulationResult:
    rng = rng or random.Random(42)
    allocator = RefAllocator(bits, per_phone)

    # 1) 分配参考号并生成段到达事件（模拟丢段与抖动乱序）
    arrivals: List[Tuple[float, str, str, int, int, int]] = []
    segments_sent = 0
    segments_lost = 0
    refs: Dict[str, int] = {}
    timeline: List[TimelineEvent] = []

    for msg_id, msisdn, t0, total in sorted(schedule, key=lambda x: x[2]):
        ref = allocator.next_ref(msisdn)
        refs[msg_id] = ref
        timeline.append(
            TimelineEvent(t0, "info", "send", msisdn, ref, msg_id, None, total,
                          f"{msg_id} 下发，共 {total} 段，参考号 {ref}")
        )
        for seq in range(1, total + 1):
            segments_sent += 1
            if rng.random() < loss_rate:
                segments_lost += 1
                timeline.append(
                    TimelineEvent(t0, "warn", "drop", msisdn, ref, msg_id, seq, total,
                                  f"{msg_id} 第 {seq}/{total} 段空口丢失")
                )
                continue
            arrive_t = t0 + rng.uniform(0, jitter)
            arrivals.append((arrive_t, msisdn, msg_id, ref, seq, total))

    arrivals.sort(key=lambda x: x[0])

    # 2) 手机端重组
    inbox: Dict[Tuple[str, int], _Slot] = {}
    statuses: Dict[str, MessageStatus] = {
        msg_id: MessageStatus(msg_id, msisdn, refs[msg_id], total, t0, "dropped")
        for msg_id, msisdn, t0, total in schedule
    }
    misjoin_events = 0
    delivered_mixed = 0

    def expire_slots(now: float):
        dead = [k for k, slot in inbox.items() if slot.deadline <= now]
        for k in dead:
            slot = inbox.pop(k)
            missing = [s for s in range(1, slot.total + 1) if s not in slot.received]
            st = statuses[slot.msg_id]
            if st.status == "dropped":
                st.missing_seqs = missing
                st.finish_time = now
                timeline.append(
                    TimelineEvent(now, "warn", "drop", k[0], k[1], slot.msg_id, None,
                                  slot.total,
                                  f"重组超时 {timeout}s，槽位回收，缺失段 {missing}")
                )

    for arrive_t, msisdn, msg_id, ref, seq, total in arrivals:
        expire_slots(arrive_t)
        key = (msisdn, ref)
        slot = inbox.get(key)

        if slot is None:
            slot = _Slot(
                msg_id=msg_id, total=total,
                deadline=arrive_t + timeout, created_at=arrive_t,
            )
            inbox[key] = slot
        elif slot.msg_id != msg_id:
            # 参考号在重组窗口内被复用 —— 冲突的根源
            timeline.append(
                TimelineEvent(
                    arrive_t, "bad", "reuse", msisdn, ref, msg_id, seq, total,
                    f"参考号 {ref} 仍被 {slot.msg_id} 占用（未集齐），"
                    f"{msg_id} 复用该参考号",
                )
            )

        if seq in slot.received:
            timeline.append(
                TimelineEvent(arrive_t, "warn", "misjoin", msisdn, ref, msg_id, seq,
                              total, f"第 {seq} 段槽位已有内容，手机丢弃重复段")
            )
            continue

        if slot.msg_id != msg_id:
            misjoin_events += 1
            timeline.append(
                TimelineEvent(
                    arrive_t, "bad", "misjoin", msisdn, ref, msg_id, seq, total,
                    f"{msg_id} 第 {seq} 段被手机拼进 {slot.msg_id} 的槽位",
                )
            )
            owner_status = statuses[slot.msg_id]
            if msg_id not in owner_status.mixed_with:
                owner_status.mixed_with.append(msg_id)
            owner_status.status = "mixed"

        slot.received[seq] = (msg_id, arrive_t)

        if len(slot.received) == slot.total:
            inbox.pop(key)
            owner = slot.msg_id
            st = statuses[owner]
            st.finish_time = arrive_t
            sources = {m for m, _ in slot.received.values()}
            if len(sources) > 1 or st.status == "mixed":
                st.status = "mixed"
                delivered_mixed += 1
                timeline.append(
                    TimelineEvent(arrive_t, "bad", "deliver", msisdn, ref, owner, None,
                                  total,
                                  f"{owner} 集齐并展示，但混入消息："
                                  f"{sorted(sources - {owner})}")
                )
            else:
                st.status = "clean"
                timeline.append(
                    TimelineEvent(arrive_t, "info", "deliver", msisdn, ref, owner, None,
                                  total, f"{owner} 集齐，正常展示")
                )

    # 3) 收尾：回收剩余超时槽位
    if inbox:
        final_t = max(s.deadline for s in inbox.values()) + 0.01
        expire_slots(final_t)

    clean = sum(1 for s in statuses.values() if s.status == "clean")
    mixed = sum(1 for s in statuses.values() if s.status == "mixed")
    dropped = sum(1 for s in statuses.values() if s.status == "dropped")
    avg_seg = (sum(total for _, _, _, total in schedule) / len(schedule)) if schedule else 0
    safe_interval, safe_rate = critical_rate(avg_seg, timeout, bits)

    return SimulationResult(
        scenario=scenario,
        bits=bits,
        per_phone=per_phone,
        messages_sent=len(schedule),
        segments_sent=segments_sent,
        segments_lost=segments_lost,
        clean=clean,
        mixed=mixed,
        dropped=dropped,
        misjoin_events=misjoin_events,
        statuses=list(statuses.values()),
        timeline=timeline,
        safe_interval=safe_interval,
        safe_rate=safe_rate,
        timeout=timeout,
        avg_segments=avg_seg,
    )


def avoidance_recommendations(result: SimulationResult) -> List[str]:
    """根据仿真配置生成下发侧规避策略。"""
    recs: List[str] = []
    if result.bits == 8:
        recs.append(
            "网关升级 16bit 参考号 UDH（IEI=08）：参考号空间 256→65536，"
            "同等频率下窗口内复用概率可忽略；注意每段容量 153→152 / 67→66，"
            "需重新核算段数"
        )
    if not result.per_phone:
        recs.append(
            "参考号按手机号独立分配（每机一个计数器），避免全局计数器被其他"
            "用户的流量加速循环"
        )
    recs.append(
        f"同一手机号长短信发送间隔 ≥ {result.safe_interval:.2f}s"
        f"（临界速率 {result.safe_rate:.2f} 条/秒，按重组窗口 {result.timeout:.0f}s、"
        f"每条 {result.avg_segments:.1f} 段推算），留 2 倍余量后执行限流"
    )
    recs.append(
        "参考号复用冷却：参考号释放后至少等待 重组超时+5s 再分配，"
        "配合送达状态报告（DLR）确认前一条已集齐"
    )
    recs.append(
        "下发节奏加随机抖动，避免批量任务形成等间隔突发；检测到某手机号窗口内"
        "未集齐时暂缓同参考号复用"
    )
    return recs
