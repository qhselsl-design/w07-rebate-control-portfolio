"""규칙 엔진 테스트. 원본 데이터 분석 결과(설계 초안 v1.0 §2)를 기대값으로 고정한다.

실행: python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date
from pathlib import Path

from w07 import engine
from w07.loader import load_mock_agency_versions, load_original
from w07.models import Agency, Link

APP_DIR = Path(__file__).resolve().parents[1]
DS = load_original()
MOCK_S2 = load_mock_agency_versions(APP_DIR / "data" / "mock" / "s2_master_change.csv")


def _agency(aid, rep, addr, acct, valid=date(2020, 1, 1)):
    return Agency(aid, aid, rep, "000", addr, acct, True, valid)


class TestLoader(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(len(DS.agencies), 50)
        self.assertEqual(len(DS.rebates), 240)
        self.assertEqual(len(DS.deposits), 32)
        self.assertEqual(len(DS.receivables), 74)  # 대리점 채권만


class TestLinksAndGroups(unittest.TestCase):
    def test_two_field_match_links_and_one_field_does_not(self):
        m = {a.agency_id: a for a in [
            _agency("A", "홍길동", "주소1", "계좌1"),
            _agency("B", "홍길동", "주소1", "계좌2"),  # A와 2개 일치
            _agency("C", "홍길동", "주소9", "계좌9"),  # 대표자만 일치
        ]}
        links, near = engine.build_links(m)
        self.assertEqual(links, [Link("A", "B", ("대표자", "주소"))])
        self.assertEqual({(n.a, n.b) for n in near}, {("A", "C"), ("B", "C")})

    def test_transitive_grouping(self):
        links = [Link("A", "B", ("대표자", "주소")), Link("B", "C", ("주소", "정산계좌"))]
        groups = engine.build_groups(["A", "B", "C", "D"], links)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].members, ("A", "B", "C"))

    def test_original_data_has_one_group_g01(self):
        master = engine.master_as_of(DS.agencies, date(2026, 6, 30))
        links, near = engine.build_links(master)
        groups = engine.build_groups(master, links)
        self.assertEqual([g.members for g in groups], [("D-011", "D-024", "D-037")])
        self.assertEqual(groups[0].group_id, "G-01")

    def test_same_name_only_is_not_related(self):
        """D-034·D-041은 대표자(박준호)만 같은 동명이인 → 연결하지 않는다."""
        master = engine.master_as_of(DS.agencies, date(2026, 6, 30))
        links, near = engine.build_links(master)
        self.assertNotIn(("D-034", "D-041"), {(l.a, l.b) for l in links})
        self.assertIn(("D-034", "D-041"), {(n.a, n.b) for n in near})


class TestDepositEvidence(unittest.TestCase):
    def test_d024_paid_from_d011_d037_account(self):
        master = engine.master_as_of(DS.agencies, date(2026, 6, 30))
        ev = engine.deposit_evidence(master, DS.deposits, until=date(2026, 6, 30))
        self.assertEqual([e.deposit_id for e in ev], ["DP-00013", "DP-00014"])
        self.assertTrue(all(e.payer_agency == "D-024" and e.account_owners == ("D-011", "D-037") for e in ev))

    def test_evidence_respects_cutoff_date(self):
        master = engine.master_as_of(DS.agencies, date(2026, 1, 31))
        self.assertEqual(engine.deposit_evidence(master, DS.deposits, until=date(2026, 1, 31)), [])


class TestEvaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = engine.evaluate(DS)

    def test_threshold_boundary(self):
        self.assertEqual(engine.required_approver(2_000_000), engine.APPROVER_LOW)  # 이하 = 전결
        self.assertEqual(engine.required_approver(2_000_001), engine.APPROVER_HIGH)

    def test_no_single_agency_exceeds_limit(self):
        """개별 거래처로는 한도 초과가 없다 → 합산해야만 드러나는 문제."""
        self.assertTrue(all(r.amount <= engine.THRESHOLD_KRW for r in DS.rebates))

    def test_group_monthly_sums(self):
        expected = {"2026-01": 4_870_186, "2026-02": 4_540_341, "2026-03": 4_055_114,
                    "2026-04": 4_267_112, "2026-05": 4_505_596, "2026-06": 3_888_097}
        got = {c.period_ym: c.group_sum for c in self.res.claims if c.group_id == "G-01"}
        self.assertEqual(got, expected)

    def test_authority_gaps_jan_to_may(self):
        gaps = [c for c in self.res.claims if c.authority_gap]
        self.assertEqual(len(gaps), 15)
        self.assertEqual(sum(c.amount for c in gaps), 22_238_349)
        self.assertEqual({c.agency_id for c in gaps}, {"D-011", "D-024", "D-037"})

    def test_june_pending_routing(self):
        pending = [c for c in self.res.claims if c.status == "미지급"]
        high = sorted(c.rebate_id for c in pending if c.required_approver == engine.APPROVER_HIGH)
        self.assertEqual(len(pending), 40)
        self.assertEqual(high, ["RB-00054", "RB-00120", "RB-00180"])

    def test_overdue_ar_flag(self):
        c = self.res.claim("RB-00054")
        self.assertEqual(c.overdue_ar_amount, 29_202_840)
        self.assertIn(engine.FLAG_AR, c.flags)
        self.assertIn(engine.FLAG_DEPOSIT, c.flags)

    def test_rejected_rebates_excluded_from_sum(self):
        rejected = [c for c in self.res.claims if c.status == "반려"]
        self.assertEqual(len(rejected), 4)
        for c in rejected:
            if c.group_id is None:
                self.assertEqual(c.group_sum, 0)


class TestScenarioS2(unittest.TestCase):
    """S2: D-037 정산계좌 정정(모의, 2026-06-20 적용)."""

    @classmethod
    def setUpClass(cls):
        cls.before = engine.evaluate(DS)
        cls.after = engine.evaluate(DS, extra_agency_versions=MOCK_S2)

    def test_master_change_does_not_rewrite_past_periods(self):
        """귀속월 말일 기준: 1~5월 판정은 그대로, 6월만 다시 판정한다."""
        changes = engine.diff(self.before, self.after)
        self.assertEqual({c["period_ym"] for c in changes}, {"2026-06"})
        self.assertEqual(sum(c.authority_gap for c in self.after.claims), 15)

    def test_june_regrouping_and_actions(self):
        changes = {c["rebate_id"]: c for c in engine.diff(self.before, self.after)}
        self.assertEqual(set(changes), {"RB-00054", "RB-00120", "RB-00180"})
        self.assertTrue(all(c["action"] == engine.ACTION_REAPPROVE for c in changes.values()))
        d037 = self.after.claim("RB-00180")
        self.assertEqual(d037.group_members, ("D-037",))
        self.assertEqual(d037.required_approver, engine.APPROVER_LOW)
        self.assertEqual(self.after.claim("RB-00054").group_sum, 2_562_561)  # D-011+D-024 여전히 초과

    def test_old_account_deposit_still_flags_d037(self):
        """계좌를 바꿔도 과거 입금(DP-00020)이 D-011 계좌에서 나간 정황은 남는다 → 소명 대상."""
        ev = self.after.evidence_by_period["2026-06"]
        self.assertIn("DP-00020", {e.deposit_id for e in ev})
        self.assertIn(engine.FLAG_DEPOSIT, self.after.claim("RB-00180").flags)

    def test_current_basis_would_rewrite_history(self):
        """'현재 마스터' 기준이면 과거 판정까지 바뀌어 권한 미달 건이 줄어든다 → 기준 시점 결정의 근거."""
        cur = engine.evaluate(DS, basis=engine.BASIS_CURRENT, extra_agency_versions=MOCK_S2)
        self.assertEqual(sum(c.authority_gap for c in cur.claims), 10)


if __name__ == "__main__":
    unittest.main()
