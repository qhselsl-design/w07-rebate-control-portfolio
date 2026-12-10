"""정책 계산 함수 테스트. 기대값 = docs/장려금기준_시뮬레이션.md 12·13장, docs/경영진보고_장려금정책.md 1·2절.

원본 데이터룸(04_원본데이터: 손익계산서·주문·제품 마스터)이 있어야 돈다. 저장소 사본(data/original)만 있으면 건너뛴다.
실행: python -m unittest tests.test_policy
"""
import importlib.util
import unittest
from dataclasses import replace
from pathlib import Path

from w07 import policy as P

APP_DIR = Path(__file__).resolve().parents[1]
HAVE = P.available()


def _card(res, key):
    return next(c for c in res["cards"] if c["key"] == key)


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = P.compare_options()
        cls.A, cls.B, cls.C, cls.D = (_card(cls.res, k) for k in "ABCD")

    def test_current(self):
        self.assertEqual(self.A["half_rebate"], 232_865_386)
        self.assertAlmostEqual(self.A["avg_rate"], 0.1247, places=4)
        self.assertAlmostEqual(self.A["rebate_to_gp"], 0.648, places=3)
        self.assertIsNone(self.A["split_gain"])

    def test_c_card(self):
        c = self.C
        self.assertAlmostEqual(c["base_rate"], 0.1926 * 0.557)
        self.assertAlmostEqual(c["base_rate"], 0.1073, places=4)
        self.assertAlmostEqual(c["avg_rate"], 0.1075, places=4)
        self.assertEqual(c["half_rebate"], 200_834_473)
        self.assertEqual(c["annual_saving"], 64_061_825)
        self.assertEqual(c["g01_half"], 16_915_350)
        self.assertAlmostEqual(c["breakeven_sales_change"], -0.202, places=3)
        self.assertEqual(c["agencies_decreased"], 40)

    def test_d_card(self):
        self.assertEqual(self.D["annual_saving"], 105_068_373)
        self.assertEqual(self.D["half_rebate"], 180_331_199)
        self.assertAlmostEqual(self.D["breakeven_sales_change"], -0.293, places=3)

    def test_growth_bonus(self):
        for c in (self.C, self.D):
            self.assertEqual(c["growth_bonus"], 477_919)
            self.assertEqual(c["growth_bonus_by_unit"], {"D-048": 313_465, "D-026": 164_454})

    def test_split_gain_zero(self):
        for c in (self.B, self.C, self.D):
            self.assertEqual(c["split_gain"], 0)
            self.assertEqual(c["split_gain_hold"], 0)

    def test_c_hold_by_days(self):
        h = self.C["hold_by_days"]
        self.assertEqual((h[0]["count"], h[0]["hold"]), (34, 28_075_747))
        self.assertEqual((h[30]["count"], h[30]["hold"]), (29, 24_406_606))
        self.assertEqual((h[90]["count"], h[90]["hold"]), (21, 18_078_883))
        # 기본 Policy는 약정일 지나 30일 초과 연체 (12/06 변경, 이전 기본 0일 = 34곳 28,075,747 · 지급 4,648,622)
        self.assertEqual(self.C["hold_days"], 30)
        self.assertEqual(self.C["june_before"], 32_724_368)
        self.assertEqual((self.C["june_hold"], self.C["june_hold_count"]), (24_406_606, 29))
        self.assertEqual(self.C["june_after"], 8_317_762)

    def test_cards_hold_default_30(self):
        res = P.compare_options()
        want = {"A": (29, 2792, 924), "B": (29, 2829, 974), "C": (29, 2441, 832), "D": (29, 2191, 747)}  # 만원
        for c in res["cards"]:
            n, hold, after = want[c["key"]]
            self.assertEqual(c["hold_days"], 30, c["key"])
            self.assertEqual((c["june_hold_count"], round(c["june_hold"] / 1e4), round(c["june_after"] / 1e4)),
                             (n, hold, after), c["key"])
        b30 = next(c for c in res["cards"] if c["key"] == "B")["hold_by_days"][30]
        self.assertIn("D-017", b30["capped_units"])  # 연체액 한도에 걸림

    def test_outlook_2027(self):
        self.assertAlmostEqual(self.A["outlook"]["rebate_to_gp"], 0.736, places=3)
        self.assertAlmostEqual(self.C["outlook"]["company_margin"], 0.0751, places=4)

    def test_evidence(self):
        ev = self.res["evidence"]
        self.assertEqual(ev["season_index_q1q2"], 1.0897)
        self.assertEqual(ev["growth_threshold"], 1.0383)
        self.assertEqual(ev["channel_gpm"], 0.1926)
        self.assertIn("policy", self.C)
        self.assertIsInstance(self.C["half_rebate"], int)


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestHoldRule(unittest.TestCase):
    def test_days(self):
        for days, n, amt in ((0, 34, 28_075_747), (30, 29, 24_406_606), (90, 21, 18_078_883)):
            r = P.hold_rule("2026-06", P.Policy(hold_days=days))
            self.assertEqual((r["held_agencies"], r["hold_total"]), (n, amt), days)
            self.assertEqual(r["amount_before"], 32_724_368)
            self.assertEqual(r["evidence"]["policy"]["hold_days"], days)

    def test_g01_fully_held(self):
        r = P.hold_rule("2026-06", P.Policy())
        g = next(u for u in r["units"] if u["unit"] == "G-01")
        self.assertEqual(g["amount"], 2_502_194)
        self.assertEqual(g["hold"], 2_502_194)
        self.assertEqual(g["max_overdue_days"], 176)

    def test_bad_month(self):
        with self.assertRaises(ValueError):
            P.hold_rule("2026-07")


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestWhatIfSensitivityGoal(unittest.TestCase):
    def test_what_if_base(self):
        r = P.what_if(P.Policy())
        self.assertEqual(r["annual_profit"], 317_390_520)
        self.assertEqual(r["annual_saving"], 64_061_825)
        self.assertEqual(r["evidence"]["policy"]["share"], 0.557)

    def test_response_lowers_profit(self):
        self.assertEqual(P.what_if(P.Policy(response=0.03))["annual_profit"], 301_060_285)

    def test_sensitivity(self):
        s = P.sensitivity()
        self.assertEqual(s["base_annual_profit"], 317_390_520)
        top = s["rows"][0]
        self.assertEqual(top["key"], "share")
        self.assertEqual((top["delta_lo"], top["delta_hi"]), (35_970_656, -35_913_552))
        swings = [r["swing"] for r in s["rows"]]
        self.assertEqual(swings, sorted(swings, reverse=True))
        self.assertEqual([r["rank"] for r in s["rows"]], list(range(1, 7)))

    def test_goal_seek(self):
        g = P.goal_seek(100_000_000)
        self.assertTrue(g["found"])
        self.assertAlmostEqual(g["value"], 0.5070, places=4)
        self.assertAlmostEqual(g["result"]["annual_saving"], 100_000_000, delta=50)
        self.assertAlmostEqual(P.goal_seek(50_000_000)["value"], 0.5765, places=4)

    def test_goal_seek_impossible(self):
        g = P.goal_seek(10_000_000_000)
        self.assertFalse(g["found"])
        self.assertIn("불가능", g["message"])

    def test_goal_range(self):  # 회사 몫은 장려금 상한(매출총이익의 65%) 때문에 35%가 바닥
        lo, hi = P.goal_range("share", "company_share")
        self.assertAlmostEqual(lo, 1 - P.CAP_SHARE, places=2)
        self.assertAlmostEqual(hi, 1.0, places=6)
        lo, hi = P.goal_range("share", "annual_saving")
        self.assertTrue(lo < 0 < 100_000_000 < hi)


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestDiagnosis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = P.diagnosis()

    def test_burden(self):
        b = self.d["burden"]
        self.assertAlmostEqual(b["rebate_to_gp_now"], 0.648, places=3)
        self.assertAlmostEqual(b["rebate_to_gp_outlook"], 0.736, places=3)
        self.assertAlmostEqual(b["slope_per_half"], -0.0081, places=4)
        self.assertGreater(b["r2"], 0.98)

    def test_growth(self):
        g = self.d["growth"]
        self.assertAlmostEqual(g["market"], 0.0335, places=4)
        self.assertAlmostEqual(g["channel"], -0.060, places=3)
        self.assertAlmostEqual(g["channel_ex_g01"], -0.031, places=3)
        self.assertAlmostEqual(g["company_same_products"], 0.025, places=3)
        self.assertAlmostEqual(g["g01"], -0.371, places=3)

    def test_relation_and_g01(self):
        self.assertLess(abs(self.d["relation"]["corr_rate_next_growth"]), 0.01)
        g = self.d["g01"]
        self.assertEqual(round(g["min_rate"] * 100, 2), 15.58)
        self.assertEqual(round(g["others_max"] * 100, 2), 13.98)
        self.assertFalse(g["overlap"])
        self.assertEqual(round(g["excess_vs_avg"], -4), 6_470_000)

    def test_overdue(self):
        o = self.d["overdue"]
        self.assertAlmostEqual(o["top5_share"], 0.53, places=2)
        self.assertAlmostEqual(o["top10_share"], 0.79, places=2)
        self.assertEqual(o["top"][0]["unit"], "G-01")

    def test_charts(self):
        c = self.d["charts"]
        self.assertEqual(len(c["growth"]), 5)  # 12/07: 회사 전체 구성 시장 막대 추가
        g = self.d["growth"]
        self.assertAlmostEqual(g["market_company_mix"], 0.0606, places=4)  # 제품 매출 비중 × 시장 성장
        self.assertAlmostEqual(g["mix_effect"], -0.0271, places=4)  # 대리점 취급 제품 구성 탓
        self.assertIn("주문 표본 기준 추정", g["estimate_note"])
        self.assertIn("주문 표본 기준 추정", self.d["burden"]["estimate_note"])
        tiers = [round(t["trend_per_month"] * 100, 2) for t in c["rate_tiers"]]
        self.assertEqual(tiers[:4], [-0.13, 0.19, 0.38, -1.53])
        self.assertEqual(round(tiers[4], 1), -3.2)
        r = c["rate_range"]
        self.assertEqual([round(r[0]["min"] * 100, 2), round(r[0]["max"] * 100, 2)], [10.03, 13.98])
        self.assertEqual([round(r[1]["min"] * 100, 2), round(r[1]["max"] * 100, 2)], [15.58, 17.44])


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestSameAsScript(unittest.TestCase):
    """새 모듈이 tools/rebate_policy_sim.py와 같은 숫자를 내는지 (여러 정책 값으로)."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("rebate_policy_sim", APP_DIR / "tools" / "rebate_policy_sim.py")
        cls.sim = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.sim)
        cls.d = cls.sim.load()
        cls.o = cls.sim.simulate(cls.d)

    def test_what_if_matches(self):
        cases = [dict(), dict(share=0.5), dict(share=0.62, bonus_rate=0.2), dict(cap_share=0.55),
                 dict(ch_gpm=0.178, response=0.02), dict(hold_days=30), dict(hold_days=0)]
        for kw in cases:
            s = self.sim.what_if(self.d, self.o, {**self.sim.BASE_POLICY, **kw})
            m = P.what_if(replace(P.Policy(hold_days=90), **kw))
            for k in ("annual_profit", "annual_saving", "hold"):
                self.assertEqual(m[k], int(round(s[k])), (kw, k))
            self.assertEqual(m["hold_count"], s["hold_n"], kw)
            self.assertAlmostEqual(m["avg_rate"], s["avg_rate"], places=12)

    def test_hold_rule_matches(self):
        c = self.sim.card_policy(self.d, 0.1926 * 0.557)
        for days in (0, 30, 90):
            h, _ = self.sim.hold_rule(self.d, c["june"], days)
            self.assertEqual(P.hold_rule("2026-06", P.Policy(hold_days=days))["hold_total"],
                             int(round(sum(h.values()))))



@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestGoalWhatIf(unittest.TestCase):
    """12/10 '목표 맞추기·만약에' ①~④ — 숫자는 엔진 결과끼리 맞는지(후보 값에 매이지 않게 기본 Policy 기준)."""
    @classmethod
    def setUpClass(cls):
        cls.pol = P.Policy()
        cls.now = P.what_if(cls.pol)

    def test_lever_compare_hits_target(self):
        t = self.now["annual_saving"] + 10_000_000
        r = P.lever_compare(t, base=self.pol)
        self.assertEqual([x["var"] for x in r["rows"]], ["share", "cap_share", "bonus_rate"])
        for x in r["rows"]:
            if x["found"]:
                self.assertAlmostEqual(x["annual_saving"], t, delta=1_000)
                self.assertEqual(x["n"], r["base"]["n"])
            else:
                lo, hi = x["range"]
                self.assertFalse(lo <= t <= hi)
        self.assertIn(r["best"], [x["var"] for x in r["rows"] if x["found"]])

    def test_agency_impact_matches_criteria(self):
        from w07 import criteria_candidates as cc
        a, b = P.agency_impact(self.pol), cc.impact(self.pol)
        self.assertEqual(a["down20"], b["_down20"])
        self.assertAlmostEqual(a["median"], b["_med"], places=9)

    def test_cost_outlook(self):
        r = P.cost_outlook(self.pol)
        keep, dealer, profit = r["rows"]
        self.assertLess(r["gpm_target"], r["gpm_now"])            # 원가 상승 추세
        self.assertGreater(keep["annual_saving"], r["now"]["annual_saving"])   # 연동이라 장려금이 저절로 줄어듦
        self.assertAlmostEqual(dealer["annual_saving"], r["now"]["annual_saving"], delta=1_000)
        self.assertAlmostEqual(profit["annual_profit"], r["now"]["annual_profit"], delta=1_000)
        self.assertGreater(dealer["share"], self.pol.share)
        self.assertLess(profit["share"], self.pol.share)

    def test_breakeven_sales(self):
        r = P.breakeven_sales(self.pol)
        cur = P.what_if(P.Policy(current=True))
        self.assertEqual(r["current_profit"], cur["annual_profit"])
        if r["found"]:
            x = P.what_if(replace(self.pol, response=r["response"]))
            self.assertAlmostEqual(x["annual_profit"], cur["annual_profit"], delta=1_000)
            self.assertAlmostEqual(r["drop"], 1 - x["sales"] / self.now["sales"], places=6)

    def test_transition_cap(self):
        r = P.transition_cap(self.pol, caps=(0.2, 0.1))
        a, b = r["rows"]
        self.assertAlmostEqual(a["add"] + a["cut"], r["cut"], delta=1)   # 원 단위 반올림
        self.assertLessEqual(a["add"], b["add"])                 # 상한이 빡빡할수록 더 줌
        self.assertEqual(a["n"], P.agency_impact(self.pol)["down20"])   # 20% 상한 = 20% 넘게 줄던 곳

if __name__ == "__main__":
    unittest.main()
