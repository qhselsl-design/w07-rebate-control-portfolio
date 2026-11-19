"""규칙 엔진 테스트. 원본 데이터 분석 결과(설계 초안 v1.0 §2)를 기대값으로 고정한다.

실행: python -m unittest discover -s tests -t .
"""
import tempfile
import unittest
from dataclasses import replace
from datetime import date
from pathlib import Path

from w07 import engine
from w07.loader import load_mock_agency_versions, load_mock_events, load_original
from w07.models import Agency, Link, PartyGroup, Rebate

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
        """개별 대리점로는 한도 초과가 없다 → 합산해야만 드러나는 문제."""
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


class TestMockEventFormat(unittest.TestCase):
    """설계 v2.0 §4.6: 모의 입력은 사건 ID·날짜 3가지·원본 연결·생성 이유를 갖는다."""

    def test_s2_event_has_three_dates_and_trace(self):
        ev = load_mock_events(APP_DIR / "data" / "mock" / "s2_master_change.csv")[0]
        self.assertEqual(ev.event_id, "EV-20260620-001")
        self.assertEqual((ev.occurred_at, ev.received_at, ev.effective_from),
                         (date(2026, 6, 15), date(2026, 6, 20), date(2026, 6, 20)))
        self.assertEqual(ev.original_ref, "m_agency_cv.csv#D-037")
        self.assertTrue(ev.reason)
        self.assertEqual(MOCK_S2[0].event_id, "EV-20260620-001")
        self.assertEqual(MOCK_S2[0].valid_from, date(2026, 6, 20))

    def test_missing_standard_columns_rejected(self):
        bad = Path(tempfile.mkdtemp()) / "bad.csv"
        bad.write_text("agency_id|valid_from\nD-037|2026-06-20\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_mock_events(bad)


class TestStableGroupId(unittest.TestCase):
    def test_same_group_keeps_id_when_members_change(self):
        reg = engine.GroupRegistry()
        g1 = reg.assign([PartyGroup("tmp", ("A", "B", "C"), ())])
        g2 = reg.assign([PartyGroup("tmp", ("X", "Y"), ()), PartyGroup("tmp", ("A", "B"), ())])
        self.assertEqual(g1[0].group_id, "G-01")
        self.assertEqual({g.members: g.group_id for g in g2}, {("A", "B"): "G-01", ("X", "Y"): "G-02"})


class TestNewRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = engine.evaluate(DS)

    def test_r7_applies_only_to_pending(self):
        """채권 연체는 7/1 스냅샷이므로 지금 결정하는 6월 미지급 건에만 적용한다."""
        jan = self.res.claim("RB-00049")
        jun = self.res.claim("RB-00054")
        self.assertNotIn(engine.FLAG_AR, jan.flags)
        self.assertEqual(jan.overdue_ar_amount, 0)
        self.assertIn(engine.FLAG_AR, jun.flags)

    def test_ineligible_agency_flagged(self):
        extra = Rebate("RB-TEST1", "D-005", "2026-06", 5_000_000, 500_000, "미지급", None, None)
        ds = replace(DS, rebates=DS.rebates + (extra,))
        c = engine.evaluate(ds, periods=["2026-06"]).claim("RB-TEST1")
        self.assertIn(engine.FLAG_INELIGIBLE, c.flags)

    def test_sum_by_payment_month_gives_same_conclusion(self):
        """합산을 지급월 기준으로 바꿔도 (매월 일괄 지급이라) 판정 결과는 같다 → 귀속월 가정의 영향 없음."""
        pay = engine.evaluate(DS, sum_by=engine.SUM_BY_PAYMENT)
        self.assertEqual(sum(c.authority_gap for c in pay.claims), 15)
        self.assertEqual(pay.claim("RB-00054").group_sum, 3_888_097)


class TestScenarioS2(unittest.TestCase):
    """S2: D-037 정산계좌 정정(모의, 발생 6/15·접수 6/20·적용 6/20)."""

    @classmethod
    def setUpClass(cls):
        cls.before = engine.evaluate(DS)
        cls.held = engine.evaluate(DS, extra_agency_versions=MOCK_S2)
        cls.cleared = engine.evaluate(DS, extra_agency_versions=MOCK_S2, cleared=["D-037"])

    def test_r9_keeps_d037_in_group_and_holds(self):
        """소명 전: 계좌를 바꿔도 그룹·합산·승인권자는 유지되고, D-037 건은 보류 + 소명 요청."""
        d037 = self.held.claim("RB-00180")
        self.assertEqual(d037.group_members, ("D-011", "D-024", "D-037"))
        self.assertEqual(d037.required_approver, engine.APPROVER_HIGH)
        self.assertIn(engine.FLAG_HOLD, d037.flags)
        changes = {c["rebate_id"]: c for c in engine.diff(self.before, self.held)}
        self.assertEqual(set(changes), {"RB-00180"})
        self.assertEqual(changes["RB-00180"]["actions"], [engine.ACTION_INQUIRY_CHANGE])

    def test_after_clearance_d037_leaves_and_reapproval(self):
        """소명 확인 후: D-037은 그룹에서 빠지고, 6월 3건 모두 재승인 필요. 그룹 ID는 G-01 유지."""
        changes = {c["rebate_id"]: c for c in engine.diff(self.before, self.cleared)}
        self.assertEqual(set(changes), {"RB-00054", "RB-00120", "RB-00180"})
        self.assertTrue(all(engine.ACTION_REAPPROVE in c["actions"] for c in changes.values()))
        d037 = self.cleared.claim("RB-00180")
        self.assertEqual(d037.group_members, ("D-037",))
        self.assertEqual(d037.required_approver, engine.APPROVER_LOW)
        d011 = self.cleared.claim("RB-00054")
        self.assertEqual(d011.group_sum, 2_562_561)  # D-011+D-024 여전히 초과
        self.assertEqual(d011.group_id, "G-01")

    def test_master_change_does_not_rewrite_past_periods(self):
        """귀속월 말일 기준(R8): 소명 후에도 1~5월 판정은 그대로, 6월만 다시 판정한다."""
        changes = engine.diff(self.before, self.cleared)
        self.assertEqual({c["period_ym"] for c in changes}, {"2026-06"})
        self.assertEqual(sum(c.authority_gap for c in self.cleared.claims), 15)

    def test_old_account_deposit_still_flags_d037(self):
        """계좌를 바꿔도 과거 입금(DP-00020)이 D-011 계좌에서 나간 정황은 남는다 → 소명 대상."""
        ev = self.cleared.evidence_by_period["2026-06"]
        self.assertIn("DP-00020", {e.deposit_id for e in ev})
        self.assertIn(engine.FLAG_DEPOSIT, self.cleared.claim("RB-00180").flags)

    def test_current_basis_would_rewrite_history(self):
        """'현재 마스터' 기준이면 소명 후 과거 판정까지 바뀌어 권한 미달 건이 15 → 10건 → 기준 시점 결정의 근거."""
        cur = engine.evaluate(DS, basis=engine.BASIS_CURRENT, extra_agency_versions=MOCK_S2, cleared=["D-037"])
        self.assertEqual(sum(c.authority_gap for c in cur.claims), 10)

    def test_second_correction_cannot_bypass_r9(self):
        """T19: 계좌 정정(6/20) 뒤 주소 정정(6/25)을 하나 더 넣어도 보류·영업임원 결재가 유지된다."""
        second = replace(MOCK_S2[0], address="성남시 새주소로 1", valid_from=date(2026, 6, 25), event_id="EV-TEST-002")
        res = engine.evaluate(DS, extra_agency_versions=MOCK_S2 + (second,))
        c = res.claim("RB-00180")
        self.assertEqual(c.group_members, ("D-011", "D-024", "D-037"))
        self.assertEqual(c.required_approver, engine.APPROVER_HIGH)
        self.assertIn(engine.FLAG_HOLD, c.flags)

    def test_clearance_is_per_correction_event(self):
        """소명 해제는 정정 사건 단위다. 그룹 이탈을 일으킨 정정(6/20)이 소명되지 않았으면
        뒤 정정(6/25)만 확인해도 보류가 남고, 6/20 정정이 확인되어야 정상적으로 그룹에서 빠진다."""
        second = replace(MOCK_S2[0], address="성남시 새주소로 1", valid_from=date(2026, 6, 25), event_id="EV-TEST-002")
        versions = MOCK_S2 + (second,)
        only_second = engine.evaluate(DS, extra_agency_versions=versions, cleared=["EV-TEST-002"])
        self.assertIn(engine.FLAG_HOLD, only_second.claim("RB-00180").flags)
        first = engine.evaluate(DS, extra_agency_versions=versions, cleared=["EV-20260620-001"])
        self.assertNotIn(engine.FLAG_HOLD, first.claim("RB-00180").flags)
        self.assertEqual(first.claim("RB-00180").group_members, ("D-037",))

    def test_acknowledged_lifts_hold_but_keeps_group(self):
        """G8 C안: 변경 사유만 확인되면 보류만 풀고 G-01·합산·영업임원 결재는 유지한다."""
        res = engine.evaluate(DS, extra_agency_versions=MOCK_S2, acknowledged=["EV-20260620-001"])
        c = res.claim("RB-00180")
        self.assertNotIn(engine.FLAG_HOLD, c.flags)
        self.assertEqual(c.group_members, ("D-011", "D-024", "D-037"))
        self.assertEqual(c.group_sum, 3_888_097)
        self.assertEqual(c.required_approver, engine.APPROVER_HIGH)

    def test_correction_after_acknowledgement_cannot_leave_group(self):
        """사유 확인 뒤 정정을 더 해도 그룹을 빠져나가지 못한다(합산·영업임원 유지). 빠지려면 관계 해소 확인뿐."""
        second = replace(MOCK_S2[0], address="성남시 새주소로 1", valid_from=date(2026, 6, 25), event_id="EV-TEST-002")
        res = engine.evaluate(DS, extra_agency_versions=MOCK_S2 + (second,), acknowledged=["EV-20260620-001"])
        c = res.claim("RB-00180")
        self.assertEqual(c.group_members, ("D-011", "D-024", "D-037"))
        self.assertEqual(c.required_approver, engine.APPROVER_HIGH)

    def test_current_basis_with_r9_still_protected(self):
        """현재 기준이라도 소명 전에는 R9가 그룹을 유지해 과거 판정이 흔들리지 않는다."""
        cur = engine.evaluate(DS, basis=engine.BASIS_CURRENT, extra_agency_versions=MOCK_S2)
        self.assertEqual(sum(c.authority_gap for c in cur.claims), 15)


if __name__ == "__main__":
    unittest.main()
