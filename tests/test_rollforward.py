"""11/29 거래처별 장려금·채권 증감표: 기초 + 증가 − 감소 = 기말, 표 합계 = 원장."""
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from w07 import rollforward as rf, session  # noqa: E402

G = {"G-01": ["D-011", "D-024", "D-037"]}


class RollForward(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = session.dataset()

    def rows(self, m):
        return rf.table(self.ds.rebates, self.ds.receivables, self.ds.deposits, m, G)

    def test_every_month_ties_to_ledger(self):
        for m in rf.MONTHS:
            for k, a, b, ok in rf.tie_out(self.rows(m), self.ds.rebates, self.ds.receivables, m):
                self.assertTrue(ok, (m, k, a, b))

    def test_june_receivable_lower_bound_is_ledger(self):
        top = [r for r in self.rows("2026-06") if not r["구성원"]]
        self.assertEqual(sum(r["채권 기말(하한)"] for r in top), sum(a.outstanding for a in self.ds.receivables))

    def test_opening_equals_previous_closing(self):
        for a, b in zip(rf.MONTHS, rf.MONTHS[1:]):
            prev = {r["단위"]: r for r in self.rows(a)}
            for r in self.rows(b):
                p = prev.get(r["단위"])
                if p:
                    self.assertEqual(r["장려금 기초"], p["장려금 기말"], (b, r["단위"]))
                    self.assertEqual(r["채권 기초(상한)"], p["채권 기말(상한)"], (b, r["단위"]))

    def test_group_row_is_sum_of_members(self):
        rows = self.rows("2026-06")
        g = next(r for r in rows if r["단위"] == "G-01")
        mem = [r for r in rows if r["구성원"]]
        for k in rf.COLS:
            self.assertEqual(g[k], sum(r[k] for r in mem), k)
        self.assertEqual(g["장려금 기말"], 3_888_097)  # 6월 그룹 장려금 (미지급)
        self.assertEqual(g["채권 기말(하한)"], 48_481_080)  # 채권 카드 미회수 잔액과 같음


if __name__ == "__main__":
    unittest.main()


class LiveMonths(unittest.TestCase):
    """11/30 7월 이후: 6월 기말(채권은 원장)에서 시연 중 생긴 지급·상계·입금으로 이어서 계산."""

    def tearDown(self):
        from w07 import rollforward as rf
        rf._LIVE.clear()

    def test_july_continues_from_june(self):
        from w07 import rollforward as rf, session
        ds = session.dataset()
        june = rf.agency_rows(ds.rebates, ds.receivables, ds.deposits, "2026-06")["D-011"]
        rf._LIVE.update(today="2026-08-04", pays=[("D-011", "2026-08", 100_000, 50_000)], rejects=[],
                        deps=[("D-011", "2026-07", 30_000)])
        self.assertEqual(rf.months_all()[-2:], ["2026-07", "2026-08"])
        jul = rf.agency_rows(ds.rebates, ds.receivables, ds.deposits, "2026-07")["D-011"]
        aug = rf.agency_rows(ds.rebates, ds.receivables, ds.deposits, "2026-08")["D-011"]
        self.assertEqual(jul["장려금 기초"], june["장려금 기말"])
        self.assertEqual(jul["채권 기초(상한)"], june["채권 기말(하한)"])
        self.assertEqual(jul["채권 기말(하한)"], june["채권 기말(하한)"] - 30_000)
        self.assertEqual(aug["장려금 기말"], june["장려금 기말"] - 150_000)
        self.assertEqual(aug["채권 기말(하한)"], june["채권 기말(하한)"] - 30_000 - 50_000)

    def test_no_live_months_without_session(self):
        from w07 import rollforward as rf
        self.assertEqual(rf.months_all()[-1], "2026-06")
