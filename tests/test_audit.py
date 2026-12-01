"""问题字符识别、替换建议与替换后段数/费用测算测试。"""

import unittest

from sms_audit.audit import Message
from sms_audit.carriers import CMCC, CUCC, CTCC
from sms_audit.audit import audit_message
from sms_audit.encoding import UCS2, detect_encoding
from sms_audit.naive import naive_estimate
from sms_audit.offenders import apply_replacements, find_offenders


class TestOffenders(unittest.TestCase):
    def test_curly_quote_flagged_and_replaceable(self):
        text = "Hello “world”"
        offenders = find_offenders(text, detect_encoding(text))
        kinds = {o.char: o.kind for o in offenders}
        self.assertIn("“", kinds)
        self.assertIn("”", kinds)
        q = next(o for o in offenders if o.char == "“")
        self.assertTrue(q.actionable)
        self.assertEqual(q.replacement, '"')

    def test_apply_replacements_returns_gsm_text(self):
        text = "a—b…c“d”"
        offenders = find_offenders(text, UCS2)
        fixed = apply_replacements(text, offenders)
        self.assertEqual(detect_encoding(fixed), "GSM_7BIT")
        self.assertEqual(fixed, 'a-b...c"d"')

    def test_emoji_flagged_not_actionable(self):
        offenders = find_offenders("冲🎉", UCS2)
        emoji = next(o for o in offenders if o.char == "🎉")
        self.assertEqual(emoji.kind, "encoding_downgrade")
        self.assertFalse(emoji.actionable)
        self.assertEqual(emoji.utf16_len, 2)

    def test_rare_cjk_is_info_item(self):
        offenders = find_offenders("龘", UCS2)
        self.assertEqual(offenders[0].kind, "cjk_info")
        self.assertFalse(offenders[0].actionable)

    def test_double_septet_offenders(self):
        offenders = find_offenders("{x}", "GSM_7BIT")
        self.assertEqual({o.char for o in offenders}, {"{", "}"})
        self.assertTrue(all(o.kind == "double_septet" for o in offenders))


class TestAudit(unittest.TestCase):
    def _msg(self, body, **kw):
        return Message(id="T", msisdn="13800000000", body=body, **kw)

    def test_english_otp_downgraded_by_chinese_signature(self):
        body = "Your code is 483920"
        a = audit_message(self._msg(body, signature="云购商城"), CMCC)
        self.assertEqual(a.encoding, UCS2)
        self.assertEqual(a.body_encoding, "GSM_7BIT")
        self.assertTrue(a.signature_downgrade)
        self.assertTrue(any("签名" in r for r in a.reasons))

    def test_no_signature_otp_stays_gsm(self):
        a = audit_message(self._msg("Your code is 483920"), CMCC)
        self.assertEqual(a.encoding, "GSM_7BIT")
        self.assertEqual(a.split.segment_count, 1)
        self.assertFalse(a.signature_downgrade)

    def test_fixed_scenario_saves_segments_and_money(self):
        body = "PRICE DROP ALERT: save 20% this weekend — hurry"
        a = audit_message(self._msg(body, signature=None), CMCC)
        self.assertEqual(a.encoding, UCS2)
        self.assertIsNotNone(a.fixed)
        self.assertEqual(a.fixed.encoding, "GSM_7BIT")
        self.assertLessEqual(a.fixed.segment_count, a.split.segment_count)
        self.assertGreaterEqual(a.bill_amount, a.fixed.bill)
        self.assertEqual(
            a.fixed.savings_per_10000, a.fixed.savings_per_send * 10000
        )

    def test_ctcc_adds_optout_for_marketing(self):
        a = audit_message(
            self._msg("限时促销", is_marketing=True, signature="云购商城"), CTCC
        )
        self.assertIn("回T退订", a.payload.text)
        self.assertTrue(any(s.kind == "optout" for s in a.payload.spans))

    def test_cucc_16bit_differs_from_cmcc_at_boundary(self):
        body = "A" * 305
        a_cmcc = audit_message(self._msg(body, signature=None), CMCC)
        a_cucc = audit_message(self._msg(body, signature=None), CUCC)
        self.assertEqual(a_cmcc.split.segment_count, 2)   # 153+152
        self.assertEqual(a_cucc.split.segment_count, 3)   # 152+152+1
        self.assertGreater(a_cucc.bill_amount, a_cmcc.bill_amount)

    def test_cucc_suffix_signature_allowed_others_reject(self):
        msg = self._msg("hi", signature="云购商城")
        a = audit_message(msg, CUCC, signature_position="suffix")
        self.assertTrue(a.payload.text.endswith("【云购商城】"))
        with self.assertRaises(ValueError):
            audit_message(msg, CMCC, signature_position="suffix")

    def test_naive_underestimates_long_ucs2(self):
        body = "中" * 140
        naive = naive_estimate(body)           # 140/70 = 2
        a = audit_message(self._msg(body, signature=None), CMCC)
        self.assertEqual(naive, 2)
        self.assertEqual(a.split.segment_count, 3)   # UDH 后每段 67 → 3 段
        self.assertGreater(a.bill_amount, a.naive_bill)

    def test_naive_ignores_signature(self):
        body = "中" * 68
        a = audit_message(self._msg(body, signature="云购商城"), CMCC)
        self.assertEqual(a.naive_segments, 1)        # 客户只数正文 68/70 向上取 1
        self.assertEqual(a.split.segment_count, 2)   # 68+签名6码元=74，按 67/段 → 2
        self.assertGreater(a.bill_amount, a.naive_bill)
