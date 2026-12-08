"""통합표 (w07/integrated.py) — 원본 합계와 맞는지 대사."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from w07 import integrated as it, policy


def _raw(key):
    with open(policy.original_root() / it.SRC[key], encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def _num(rows, col):
    return sum(int(r[col]) for r in rows if r[col] not in ("", "NONE"))


def _has_all_sources() -> bool:
    try:
        return all((policy.original_root() / p).is_file() for p in it.SRC.values())
    except FileNotFoundError:
        return False


@unittest.skipUnless(_has_all_sources(), "통합표용 원본 없음")
class IntegratedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.man = it.build(out=cls.dir)
        cls.t = {n: it.load(n, cls.dir) for n in it.TABLES}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_agency_month_ties_to_rebate_and_orders(self):
        am = self.t["agency_month"]
        rb = _raw("rebate")
        self.assertEqual(_num(am, "sales_performance_krw"), _num(rb, "sales_performance_krw"))
        self.assertEqual(_num(am, "rebate_krw"), _num(rb, "rebate_amount_krw"))
        ag_orders = [r for r in _raw("orders") if r["agency_id"] != "NONE"]
        self.assertEqual(_num(am, "order_krw"), _num(ag_orders, "order_amount_krw"))
        self.assertEqual(sum(_num(am, f"order_{p}") for p in it.PRODUCTS), _num(am, "order_krw"))
        self.assertEqual(sum(int(r["order_count"]) for r in am), len(ag_orders))
        self.assertEqual(len({r["agency_id"] for r in am if r["rebate_eligible"] == "True"}), 40)

    def test_channel_product_month_ties(self):
        cp = self.t["channel_product_month"]
        self.assertEqual(_num(cp, "order_krw"), _num(_raw("orders"), "order_amount_krw"))
        self.assertEqual(_num(cp, "shipment_revenue_krw"), _num(_raw("shipments"), "revenue_krw"))
        inc = _raw("income")
        for c in ("revenue_krw", "cogs_krw", "gross_profit_krw"):
            self.assertEqual(_num(cp, c), _num(inc, c), c)
        self.assertEqual({r["channel"] for r in cp}, {"직거래", "대리점_대상", "대리점_비대상", "회사_손익"})

    def test_ar_item_ties(self):
        ar = self.t["ar_item"]
        raw = _raw("ar")
        self.assertEqual(len(ar), len(raw))
        self.assertEqual(_num(ar, "outstanding_krw"), _num(raw, "outstanding_krw"))
        self.assertEqual(_num(ar, "deposit_krw"), _num(_raw("deposit"), "amount_krw"))
        self.assertEqual({r["party_type"] for r in ar}, {"직거래", "대리점_대상", "대리점_비대상"})

    def test_constants_reproduce_from_source(self):
        """코드에 적은 기준 숫자 4개가 원본으로 다시 계산된다 (계절 지수·채널 이익률·시장 성장·정책 몫)."""
        c = {r["name"]: r for r in self.t["constants"]}
        for k in ("SEASON_Q1Q2", "CH_GPM", "MARKET_Q", "SHARE"):
            self.assertEqual(c[k]["matches"], "True", k)
        self.assertIn("승인 전", c["BONUS_RATE"]["status"])

    def test_no_control_columns(self):
        """통제용 판정 열(관련자 묶음·계좌 일치·승인자)은 통합표에 없다 (사용자 12/08)."""
        cols = set().union(*(set(rows[0]) for rows in self.t.values()))
        for bad in ("group", "unit", "related", "bank_account", "approver"):
            self.assertFalse(any(bad in c for c in cols), bad)

    def test_manifest_records_sources(self):
        m = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(m["sources"]), set(it.SRC))
        self.assertTrue(all(len(v["sha256"]) == 64 for v in m["sources"].values()))


if __name__ == "__main__":
    unittest.main()
