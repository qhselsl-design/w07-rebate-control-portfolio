"""영업지원팀 정산 지표 (w07/settle_metrics.py, docs/영업지원팀_정산지표.md §5) — 6월 원본 숫자로 확인."""
import unittest

from w07 import policy, settle_metrics as sm


@unittest.skipUnless(policy.available(), "정책 계산용 원본 없음")
class SettleMetricsTest(unittest.TestCase):
    def setUp(self):
        d = policy.load_data()
        self.june = [(a, "2026-06", d["rebate"][a]["2026-06"]) for a in d["agencies"] if d["rebate"][a].get("2026-06")]

    def test_doc_example_d011(self):
        """지표 문서 §5 예시: D-011 장려율 16.7%, 장려금 후 이익률 2.9% → 경고 둘."""
        r = sm.table([("D-011", "2026-06", 1373515)])["rows"][0]
        self.assertAlmostEqual(r["rate"], 0.1674, places=3)
        self.assertAlmostEqual(r["margin"], 0.0286, places=3)
        self.assertEqual([k for k, _ in r["warn"]], ["장려율", "이익"])
        self.assertEqual(r["policy_amount"] + r["policy_gap"], 1373515)

    def test_june_only_g01_warned(self):
        """6월 40곳: 장려율·이익 경고는 G-01 세 곳(D-011·024·037)만, 주문÷실적은 모두 기준선 안."""
        t = sm.table(self.june)
        self.assertEqual(len(t["rows"]), 40)
        self.assertEqual({r["agency"] for r in t["warn_rows"]}, {"D-011", "D-024", "D-037"})
        self.assertTrue(t["totals"]["order_ok"])
        lo, hi = t["totals"]["order_range"]
        self.assertTrue(0.23 <= lo <= hi <= 0.29)

    def test_hold_passthrough_and_totals(self):
        t = sm.table([("D-009", "2026-06", 1000), ("D-009", "2026-06", 500)], {"D-009": 700})
        self.assertEqual(t["rows"][0]["amount"], 1500)
        self.assertEqual(t["totals"]["hold"], 700)
        self.assertEqual(t["totals"]["hold_n"], 1)

    def test_ai_lines(self):
        lines = sm.ai_lines("D-011", "2026-06", 1373515)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[1][1])            # 이익률 3% 미만 → 눈에 띄는 줄
        self.assertFalse(lines[2][1])           # 주문÷실적 기준선 안
        self.assertEqual(sm.ai_lines("D-999", "2026-06", 1000), [])  # 실적 없는 대리점은 줄 없음


if __name__ == "__main__":
    unittest.main()
