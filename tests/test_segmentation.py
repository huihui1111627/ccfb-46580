"""拆段容量、不跨段切割、8/16bit UDH 差异测试。"""

import unittest

from sms_audit.encoding import GSM_7BIT, UCS2
from sms_audit.segmentation import (
    MULTI_GSM_CAP,
    MULTI_UCS2_CAP,
    SINGLE_GSM_CAP,
    SINGLE_UCS2_CAP,
    split_payload,
)


class TestSegmentation(unittest.TestCase):
    def test_single_gsm_160(self):
        r = split_payload("A" * 160)
        self.assertFalse(r.is_concatenated)
        self.assertEqual(r.segment_count, 1)
        self.assertEqual(r.capacity_per_segment, 160)

    def test_gsm_161_becomes_two_segments_with_udh_cap(self):
        r = split_payload("A" * 161)
        self.assertTrue(r.is_concatenated)
        self.assertEqual(r.segment_count, 2)
        self.assertEqual(r.capacity_per_segment, 153)
        self.assertEqual(len(r.segments[0].text), 153)
        self.assertEqual(len(r.segments[1].text), 8)

    def test_single_ucs2_70(self):
        r = split_payload("中" * 70)
        self.assertFalse(r.is_concatenated)
        self.assertEqual(r.segment_count, 1)

    def test_ucs2_71_splits_at_67(self):
        r = split_payload("中" * 71)
        self.assertTrue(r.is_concatenated)
        self.assertEqual(r.capacity_per_segment, 67)
        self.assertEqual(len(r.segments[0].text), 67)
        self.assertEqual(len(r.segments[1].text), 4)

    def test_emoji_never_split(self):
        # 已进入长短信（>70 码元）：67 汉字 + 2 个 emoji(各 2 码元) = 71
        # 第一段按 67 容量装 67 汉字，两个 emoji 整颗落第二段
        text = "中" * 67 + "🎉🎉"
        r = split_payload(text, UCS2, 8)
        self.assertTrue(r.is_concatenated)
        self.assertEqual(r.capacity_per_segment, 67)
        self.assertTrue(r.segments[0].text.endswith("中"))
        self.assertNotIn("🎉", r.segments[0].text)
        self.assertTrue(r.segments[1].text.startswith("🎉"))

    def test_zwj_cluster_never_split(self):
        text = "中" * 60 + "👨‍👩‍👧‍👦"
        r = split_payload(text, UCS2, 8)
        for seg in r.segments:
            self.assertNotIn("👨", seg.text.rstrip("👨‍👩‍👧‍👦"))
        joined = "".join(s.text for s in r.segments)
        self.assertIn("👨‍👩‍👧‍👦", joined)

    def test_16bit_udh_smaller_capacity(self):
        # 已进入长短信（>160）后，8bit 每段 153，16bit 每段 152
        r8 = split_payload("A" * 161, GSM_7BIT, 8)
        r16 = split_payload("A" * 161, GSM_7BIT, 16)
        self.assertTrue(r8.is_concatenated and r16.is_concatenated)
        self.assertEqual(MULTI_GSM_CAP[16], 152)
        self.assertEqual(MULTI_UCS2_CAP[16], 66)
        # 真实网关一旦超过 160，所有段统一按长短信容量：
        # 305 字符在 8bit 下 153+152=2 段，在 16bit 下 152+152+1=3 段
        # ——同文案联通比移动/电信多拆一段的典型场景
        r8c = split_payload("A" * 305, GSM_7BIT, 8)
        r16c = split_payload("A" * 305, GSM_7BIT, 16)
        self.assertEqual(r8c.segment_count, 2)
        self.assertEqual(r16c.segment_count, 3)
        # UCS-2 同理：133 码元 8bit 是 67+66=2 段，16bit 容量 66 → 3 段
        r8u = split_payload("中" * 133, UCS2, 8)
        r16u = split_payload("中" * 133, UCS2, 16)
        self.assertEqual(r8u.segment_count, 2)
        self.assertEqual(r16u.segment_count, 3)

    def test_ucs2_16bit_split_at_66(self):
        r = split_payload("中" * (67 + 70), UCS2, 16)
        self.assertEqual(r.capacity_per_segment, 66)
        self.assertEqual(len(r.segments[0].text), 66)

    def test_gsm_extension_packing(self):
        # 每个扩展字符 2 septet：80 个 '{' = 160 septet 恰好单段；
        # 81 个 = 162 进入长短信，8bit 容量 153 → 2 段
        r1 = split_payload("{" * 80, GSM_7BIT, 8)
        self.assertEqual(r1.segment_count, 1)
        r = split_payload("{" * 81, GSM_7BIT, 8)
        self.assertEqual(r.segment_count, 2)
        # 没有任何一个 '{' 被劈开（每段字符数都是整数）
        for seg in r.segments:
            self.assertTrue(all(ch == "{" for ch in seg.text))

    def test_constants_match_pdu_math(self):
        # 140 字节净荷：160 septet；8bit UDH 6 字节 → (140-6)*8/7 = 153.14 → 153
        self.assertEqual(SINGLE_GSM_CAP, 160)
        self.assertEqual(SINGLE_UCS2_CAP, 70)
        self.assertEqual(MULTI_GSM_CAP[8], 153)
        self.assertEqual(MULTI_GSM_CAP[16], 152)
        self.assertEqual(MULTI_UCS2_CAP[8], 67)
        self.assertEqual(MULTI_UCS2_CAP[16], 66)


if __name__ == "__main__":
    unittest.main()
