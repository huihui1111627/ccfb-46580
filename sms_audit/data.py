"""合成测试数据：验证码、中文营销、emoji/弯引号/生僻字污染、密集发送。"""

from __future__ import annotations

from typing import Dict, List, Tuple

from .audit import Message

SIGNATURE = "云购商城"

_OTP_BODY = "Your verification code is 483920. Valid for 5 minutes. Do not share it."

_MARKETING_CN = (
    "年终大促最后一天！全场服饰满300减80，美妆专区第二件半价，"
    "生鲜冷链满99包邮，家电以旧换新再享12期免息。今晚8点直播间抽免单，"
    "爆款库存有限先到先得，点击App首页活动会场立即抢购，售后问题可联系在线客服。"
)

_MARKETING_LONG = _MARKETING_CN * 2


def _build_messages() -> List[Message]:
    return [
        Message(
            id="M01",
            msisdn="13800000001",
            body=_OTP_BODY,
            is_marketing=False,
            signature=SIGNATURE,
            note="纯英文数字验证码，正文本可走 GSM-7bit",
        ),
        Message(
            id="M02",
            msisdn="13800000002",
            body="Your verification code is 483920. Valid for 5 minutes.“请勿泄露”",
            is_marketing=False,
            signature=SIGNATURE,
            note="英文验证码里混进弯引号（U+201C/U+201D）和汉字，整条降级",
        ),
        Message(
            id="M03",
            msisdn="13800000003",
            body="【双11提醒】您的购物车商品今晚8点开抢，限时直降，详见App！",
            is_marketing=True,
            signature=SIGNATURE,
            note="短中文营销，电信会强制拼退订后缀",
        ),
        Message(
            id="M04",
            msisdn="13800000004",
            body=_MARKETING_CN,
            is_marketing=True,
            signature=SIGNATURE,
            note="标准中文营销长文案",
        ),
        Message(
            id="M05",
            msisdn="13800000005",
            body=_MARKETING_CN + "🎉限时加赠🎁，会员再享95折，冲冲冲💪",
            is_marketing=True,
            signature=SIGNATURE,
            note="中文营销里混入 emoji（代理对占 2 码元）",
        ),
        Message(
            id="M06",
            msisdn="13800000006",
            body=(
                "会员日福利：全场满199减30，新品首发8折起，"
                "进店即领专属优惠券，数量有限先到先得～"
            ).replace("～", "～") + " 门店地址：龘龘广场3层",
            is_marketing=True,
            signature=SIGNATURE,
            note="含生僻字「龘」(U+9F98, BMP 汉字，本身 1 码元但非 GSM 强制降级)",
        ),
        Message(
            id="M07",
            msisdn="13800000007",
            body=(
                "PRICE DROP ALERT: Save 20% on selected items this weekend only. "
                "Use code SAVE20 at checkout — terms apply, see app for details."
            ),
            is_marketing=True,
            signature=SIGNATURE,
            note="纯英文营销但含 em dash（U+2014），一个字符拖整条降级",
        ),
        Message(
            id="M08",
            msisdn="13800000008",
            body=(
                "Order confirmed. Total: {USD}129.99 [order #8821]. "
                "Track your package | estimate: 3-5 days ~ standard shipping."
            ),
            is_marketing=False,
            signature=SIGNATURE,
            note="全 GSM 文本但含扩展表字符 { } [ ] | ~，每个占 2 septet",
        ),
        Message(
            id="M09",
            msisdn="13800000009",
            body=_MARKETING_LONG,
            is_marketing=True,
            signature=SIGNATURE,
            note="超长中文营销，跨多段长短信",
        ),
        Message(
            id="M10",
            msisdn="13800000010",
            body=_OTP_BODY,
            is_marketing=False,
            signature=None,
            note="无签名英文验证码（对照组，验证签名拖累效应）",
        ),
        Message(
            id="M11",
            msisdn="13800000011",
            body="A" * 160,
            is_marketing=False,
            signature=SIGNATURE,
            note="160 字符临界英文文案：单条装不下签名，长短信容量又被 UDH 吃掉",
        ),
    ]


MESSAGES: List[Message] = _build_messages()

# ---------------------------------------------------------------------------
# 密集发送场景：给同一/多个手机连续发长短信，验证参考号复用与手机错拼
# 每条 (msg_id, msisdn, 发送时刻秒, 段数)
# ---------------------------------------------------------------------------
DENSE_BODY = (
    "订单状态更新提醒：您的包裹已完成分拣并发往目的地城市，"
    "预计四十八小时内送达，请保持电话畅通留意派送通知，"
    "如需改期或更换地址请在App物流详情页自助操作。"
)


def _burst(
    tag: str,
    msisdn: str,
    count: int,
    interval: float,
    segments: int,
    start: float = 0.0,
) -> List[Tuple[str, str, float, int]]:
    return [
        (f"{tag}-{i:03d}", msisdn, round(start + i * interval, 3), segments)
        for i in range(count)
    ]


def build_scenarios(segments_per_msg: int = 3) -> Dict[str, dict]:
    """构造四组对照场景。segments_per_msg 由真实拆段结果回填。"""
    phone = "13900000001"
    phones = [f"13900000{idx:02d}" for idx in range(1, 9)]

    # 8bit：安全间隔 ≈ 30s × 3 段 / 256 ≈ 0.352s
    s1 = _burst("S1", phone, 300, interval=0.10, segments=segments_per_msg)
    s2 = _burst("S2", phone, 300, interval=1.00, segments=segments_per_msg)
    s3 = _burst("S3", phone, 300, interval=0.10, segments=segments_per_msg)

    # 全局计数器 + 8 个手机：单机速率看似不高，但全局 ref 快速回绕，
    # 同号在重组窗口内撞上被复用的参考号
    s4: List[Tuple[str, str, float, int]] = []
    for round_idx in range(1200):
        msisdn = phones[round_idx % len(phones)]
        s4.append(
            (f"S4-{round_idx:03d}", msisdn, round(round_idx * 0.02, 3), segments_per_msg)
        )

    return {
        "S1": {
            "title": "同号突发·8bit 全局参考号（危险）",
            "schedule": s1,
            "bits": 8,
            "per_phone": False,
            "loss_rate": 0.03,
            "jitter": 1.5,
        },
        "S2": {
            "title": "同号限速·8bit 全局参考号（对照）",
            "schedule": s2,
            "bits": 8,
            "per_phone": False,
            "loss_rate": 0.03,
            "jitter": 1.5,
        },
        "S3": {
            "title": "同号突发·16bit 参考号（升级后）",
            "schedule": s3,
            "bits": 16,
            "per_phone": False,
            "loss_rate": 0.03,
            "jitter": 1.5,
        },
        "S4": {
            "title": "8 号共享·8bit 全局计数器（单机不超阈值仍相撞）",
            "schedule": s4,
            "bits": 8,
            "per_phone": False,
            "loss_rate": 0.08,
            "jitter": 1.0,
        },
    }
