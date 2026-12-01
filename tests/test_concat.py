"""UDH 参考号分配、手机重组与拼接冲突仿真测试。"""

import random
import unittest

from sms_audit.concat import (
    RefAllocator,
    critical_rate,
    simulate,
)


class TestRefAllocator(unittest.TestCase):
    def test_8bit_wraps_at_256(self):
        alloc = RefAllocator(8)
        refs = [alloc.next_ref("13800000001") for _ in range(258)]
        self.assertEqual(refs[0], 0)
        self.assertEqual(refs[255], 255)
        self.assertEqual(refs[256], 0)       # 第 257 条复用参考号 0
        self.assertEqual(refs[257], 1)

    def test_16bit_space(self):
        alloc = RefAllocator(16)
        self.assertEqual(alloc.next_ref("x"), 0)
        self.assertEqual(alloc.next_ref("x"), 1)
        self.assertEqual(1 << 16, 65536)

    def test_per_phone_independent_counters(self):
        alloc = RefAllocator(8, per_phone=True)
        self.assertEqual(alloc.next_ref("A"), 0)
        self.assertEqual(alloc.next_ref("B"), 0)
        self.assertEqual(alloc.next_ref("A"), 1)

    def test_global_counter_shared_across_phones(self):
        alloc = RefAllocator(8, per_phone=False)
        self.assertEqual(alloc.next_ref("A"), 0)
        self.assertEqual(alloc.next_ref("B"), 1)


class TestCriticalRate(unittest.TestCase):
    def test_8bit_threshold(self):
        interval, rate = critical_rate(segments_per_msg=3, timeout=30, bits=8)
        # 30s × 3 / 256 ≈ 0.352s；临界速率 ≈ 2.84 条/s
        self.assertAlmostEqual(interval, 90 / 256, places=3)
        self.assertAlmostEqual(rate, 256 / 90, places=2)

    def test_16bit_threshold_much_higher(self):
        i8, r8 = critical_rate(3, 30, 8)
        i16, r16 = critical_rate(3, 30, 16)
        self.assertGreater(r16, r8 * 200)


class TestSimulation(unittest.TestCase):
    def test_no_loss_slow_burst_is_clean(self):
        # 间隔 10s，远大于安全间隔，且不丢段 → 零错拼
        schedule = [(f"m{i}", "139", i * 10.0, 3) for i in range(20)]
        r = simulate("slow", schedule, bits=8, loss_rate=0.0, jitter=0.0,
                     rng=random.Random(1))
        self.assertEqual(r.mixed, 0)
        self.assertEqual(r.dropped, 0)
        self.assertEqual(r.clean, 20)
        self.assertEqual(r.misjoin_events, 0)

    def test_fast_burst_with_loss_causes_misjoin(self):
        # 0.05s 间隔：30s 窗口内有 600 条、每条 3 段，ref 反复回绕 + 3% 丢段
        schedule = [(f"m{i}", "139", i * 0.05, 3) for i in range(300)]
        r = simulate("fast", schedule, bits=8, loss_rate=0.03, jitter=1.0,
                     rng=random.Random(42))
        self.assertGreater(r.mixed, 0)
        self.assertGreater(r.misjoin_events, 0)
        # 错拼消息都能在时间线里找到 reuse/misjoin 事件
        bad = [e for e in r.timeline if e.level == "bad"]
        self.assertTrue(any(e.kind == "reuse" for e in bad))
        self.assertTrue(any(e.kind == "misjoin" for e in bad))
        # 统计守恒
        accounted = r.clean + r.mixed + r.dropped
        self.assertEqual(accounted, r.messages_sent)

    def test_16bit_same_burst_stays_clean(self):
        schedule = [(f"m{i}", "139", i * 0.05, 3) for i in range(300)]
        r16 = simulate("fast16", schedule, bits=16, loss_rate=0.03, jitter=1.0,
                       rng=random.Random(42))
        self.assertEqual(r16.mixed, 0)          # 65536 空间，300 条不可能回绕
        self.assertGreater(r16.dropped, 0)      # 丢段的消息超时丢弃，但不会错拼

    def test_per_phone_allocator_isolates_phones(self):
        # 8 个手机、1200 条超高速流量（同号间隔 0.16s）：全局计数器快速回绕，
        # 同号在重组窗口内撞上复用 ref，叠加丢段 → 错拼；按手机独立分配时
        # 每机仅 150 条、ref 不回绕 → 零错拼
        phones = [f"139{i:04d}" for i in range(8)]
        schedule = [
            (f"m{i}", phones[i % 8], i * 0.02, 3)
            for i in range(1200)
        ]
        r_global = simulate("g", schedule, 8, per_phone=False, loss_rate=0.08,
                            jitter=1.0, rng=random.Random(42))
        r_local = simulate("p", schedule, 8, per_phone=True, loss_rate=0.08,
                           jitter=1.0, rng=random.Random(42))
        self.assertGreater(r_global.mixed, 0)
        self.assertEqual(r_local.mixed, 0)

    def test_lost_segments_timeout_drop(self):
        # 第一条丢一段且窗口内没有同 ref 复用 → 超时丢弃
        schedule = [("m0", "139", 0.0, 3), ("m1", "139", 100.0, 3)]
        r = simulate("loss", schedule, 8, loss_rate=0.5, jitter=0.0,
                     rng=random.Random(7))
        self.assertGreaterEqual(r.dropped + r.mixed + r.clean, 2)
        drop_events = [e for e in r.timeline if e.kind == "drop"]
        self.assertTrue(drop_events)


if __name__ == "__main__":
    unittest.main()
