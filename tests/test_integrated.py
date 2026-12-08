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
        banned = {"group", "group_id", "related_party", "related_group", "bank_account", "bank_account_no", "account_match",
                  "approver", "unit", "unit_id", "unit_of", "judge_unit"}
        self.assertFalse(cols & banned, cols & banned)

    def test_added_tables_12_08(self):
        """추가 표 5개(원료·환율, 제품, 직거래 고객, 계절 지수, 대리점 프로필)와 ② 수량·단가·취급 열."""
        cp = self.t["channel_product_month"]
        self.assertEqual(_num(cp, "order_qty"), _num(_raw("orders"), "order_qty"))
        carried = {r["product_id"] for r in cp if r["agency_carried"] == "True"}
        self.assertEqual(carried, {"PL-01", "PL-04", "PL-06"})
        mf = self.t["material_fx_month"]
        self.assertEqual(_num(mf, "amount_krw"), _num(_raw("purchase"), "amount_krw"))
        pr = {r["product_id"]: r for r in self.t["product"]}
        self.assertEqual(len(pr), 6)
        self.assertTrue(all(r["market_matches_external"] == "True" for r in pr.values()))   # 내부 마스터 = 외부 제품군
        self.assertEqual(pr["PL-01"]["material_currency"], "USD")
        self.assertEqual({p for p, r in pr.items() if r["agency_carried"] == "True"}, carried)
        cm = self.t["customer_month"]
        self.assertEqual(len(cm), len(_raw("cust_sum")))
        si = [r for r in self.t["seasonal_index"] if r["product_id"] == "회사전체"]
        self.assertEqual(len(si), 12)
        self.assertAlmostEqual(sum(float(r["index_avg"]) for r in si) / 12, 1.0, places=4)
        ap = self.t["agency_profile"]
        self.assertEqual(len(ap), 50)
        self.assertEqual(sum(1 for r in ap if r["size_tier"]), 40)
        self.assertEqual(_num(ap, "rebate_2026H1_krw"), _num(_raw("rebate"), "rebate_amount_krw"))

    def test_benchmark_and_qual_docs(self):
        """⑩ 외부 기준선: 원본 지표가 빠짐없이, 대리점 관련은 '직접'. ⑫ 정성 자료: 문서마다 요지·관련도·확정 여부·지문."""
        bm = self.t["benchmark"]
        self.assertEqual(len(bm), len(_raw("industry")) + 3 * len(_raw("channel_bm")) + len(_raw("category")))
        self.assertTrue(all(r["relevance"] == "직접" for r in bm if r["subject"] == "대리점"))
        direct_cat = {r["related_products"] for r in bm if r["kind"] == "제품군 시장 성장" and r["relevance"] == "직접"}
        self.assertEqual(direct_cat, {"PL-01", "PL-04", "PL-06"})
        qd = self.t["qual_docs"]
        self.assertGreaterEqual(len(qd), 8)
        for r in qd:
            self.assertTrue((policy.original_root() / r["path"]).is_file(), r["path"])
            self.assertIn(r["relevance"], {"직접", "간접", "참고"})
            self.assertIn(r["certainty"], {"확정", "의견", "미확정 보도"})
            self.assertTrue(r["summary"] and len(r["sha256"]) == 64)
        rfp = next(r for r in qd if "rfp_c201" in r["path"])
        self.assertEqual(rfp["agency_carried_products"], "PL-01")

    def test_product_cost_month(self):
        """⑬ 원가 구성: 원료 원가 합 = 생산 투입 × 적용 단가, 원가 합 = 손익, 외화 원료 분해가 단가 변동과 맞음 (정의 1.1)."""
        pc = self.t["product_cost_month"]
        cons = _raw("consumption")
        self.assertAlmostEqual(sum(float(r["material_cost_krw"] or 0) for r in pc),
                               sum(float(r["consumed_qty"]) * float(r["applied_unit_cost_krw"]) for r in cons), delta=len(pc))
        self.assertEqual(_num(pc, "cogs_krw"), _num(_raw("income"), "cogs_krw"))
        for r in pc:
            if r["material_cost_krw"]:
                self.assertEqual(int(r["material_cost_krw"]) + int(r["other_cost_krw"]), int(r["cogs_krw"]))
        base = {r["product_id"]: float(r["applied_unit_cost_krw"]) for r in pc if r["ym"] == it.FX_BASE_YM}
        usd = [r for r in pc if r["material_currency"] == "USD" and r["fx_impact_per_unit"]]
        self.assertTrue(usd)
        for r in usd:
            total = float(r["applied_unit_cost_krw"]) - base[r["product_id"]]
            parts = float(r["fx_impact_per_unit"]) + float(r["unit_price_impact_per_unit"]) + float(r["residual_per_unit"])
            self.assertAlmostEqual(total, parts, delta=1)
            self.assertLess(abs(float(r["residual_per_unit"])), 0.01 * float(r["applied_unit_cost_krw"]))   # 정의 1.1: 잔차 1% 미만

    def test_manifest_records_sources(self):
        m = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(m["sources"]), set(it.SRC))
        self.assertTrue(all(len(v["sha256"]) == 64 for v in m["sources"].values()))


if __name__ == "__main__":
    unittest.main()
