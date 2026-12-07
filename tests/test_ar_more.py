"""채권 검토 2단계 ⑤~⑩ (11/27): 7/1 이후 입금 반영 · 회수 계획 이행 추적 · 대사 원인(A1·A2) · 보류 정리(A9) ·
보류 안내문 · 시연용 모의 입금(data/mock/s4_ar_demo.csv). 실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from datetime import date

from tests.test_ar_hold import HOLD, deposit
from tests.test_ar_plan import BEFORE, co, rid_of
from tests.test_workflow import build, decide, ev
from w07 import arcard, config, report
from w07.loader import load_mock_events
from w07.workflow import WorkflowError


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


DEMO = load_mock_events(config.APP_DIR / "data" / "mock" / "s4_ar_demo.csv")


def cards(s, wid="CO-0001"):
    row = s.one("SELECT * FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))
    return {c["단위"]: c for c in json.loads(row["facts_json"])}, {r["단위"]: r for r in json.loads(row["result_json"])}


class TestPostDeposit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build(DEMO[0])
        cls.c, cls.r = cards(cls.s)

    def test_estimate_and_baseline(self):
        c = self.c["D-018"]
        self.assertEqual((c["90일 초과 잔액"], c["추정 90일 초과 잔액"]), (2_628_016, 628_016))  # 원본 값은 그대로
        self.assertEqual((self.r["D-018"]["추천"], self.r["D-018"]["금액"]), ("일부 상계", 628_016))
        self.assertIn("D-018=일부 상계 628016", self.s.processor.ar_prefill("CO-0001"))

    def test_decision_uses_estimate(self):
        s = build(*BEFORE, ev(6, "입금", DEMO[0].payload), co(7, self.s.processor.ar_prefill("CO-0001"), note="", holds=""))
        u = json.loads(s.work("CO-0001")["detail"])["상계결정"]["D-018"]
        self.assertEqual((u["상계액"], u["지급액"]), (628_016, 1_537_170 - 628_016))
        self.assertEqual(sum(x["금액"] for x in u["상계 내역"]), 628_016)
        # 입금 2,000,000원을 먼저 반영한 추정 잔액(628,016원)까지만 상계 (원본 잔액 2,628,016원이 아님)
        self.assertEqual([(x["채권"], x["금액"]) for x in u["상계 내역"]], [("AR-D00101", 628_016)])

    def test_ai_cannot_offset_more_than_estimate(self):
        lst = list(self.c.values())
        got = {"cards": [{"unit": "D-018", "brief": ["확인"], "choice": "전액 상계", "cite": ["D-018-E1"]}]}
        r = next(x for x in arcard.check(lst, got)[0] if x["단위"] == "D-018")
        self.assertEqual((r["추천"], r["금액"]), ("일부 상계", 628_016))


class TestRecoveryPlanTracking(unittest.TestCase):
    def test_plan_stored_and_validated(self):
        step = co(6, "D-018=회수 계획 확인 후 지급;*=전액 상계", note="회수 계획", holds="")
        s = build(*BEFORE, step)
        cd = s.one("SELECT work_id FROM work_item WHERE kind='조건이행' AND parent_work_id='CO-0001'")["work_id"]
        bad = ev(7, "작업결정", {"work_id": cd, "decision": "이행", "decided_by": "채권관리팀", "note": "x",
                                "recovery_plan": "300만원"})
        with self.assertRaises(WorkflowError):
            build(*BEFORE, step, bad)
        ok = ev(7, "작업결정", {"work_id": cd, "decision": "이행", "decided_by": "채권관리팀", "note": "회수 계획 받음",
                               "recovery_plan": "2000000@2026-07-20"})
        s = build(*BEFORE, step, ok)
        self.assertEqual(json.loads(s.work(cd)["detail"])["회수계획"]["금액"], 2_000_000)

    def test_tracking_status(self):
        s = build()
        p = s.processor
        plan = {"대리점": ["D-018"], "금액": 2_000_000, "날짜": "2026-07-20", "결정일": "2026-07-01", "업무": "CD-0009"}
        dep = [d for d in p.deposits]
        base = dict(unit="D-018", members=["D-018"], rebate=1_537_170, can_offset=1_537_170, receivables=p.ds.receivables,
                    pay_date=date(2026, 8, 4), rebate_hist=[], plans=[plan])
        c = arcard.card(deposits=dep, today=date(2026, 7, 10), **base)
        self.assertEqual(c["회수 계획"][0]["상태"], "진행 중")
        c = arcard.card(deposits=dep, today=date(2026, 7, 21), **base)
        self.assertEqual(c["회수 계획"][0]["상태"], "미이행")
        self.assertTrue(any(e["종류"] == "회수 계획 미이행" for e in c["예외"]))
        c = arcard.card(deposits=dep + list(p.ds.deposits[:0]) + [DEMO_DEP], today=date(2026, 7, 21), **base)
        self.assertEqual(c["회수 계획"][0]["상태"], "이행")


class TestCausesHoldLetter(unittest.TestCase):
    def test_x4_candidates_and_rule_causes(self):
        c, r = cards(build())
        x4 = [x for cc in c.values() for x in cc["대사 차이"]["날짜 안 맞는 입금"]]
        self.assertTrue(x4 and all("후보 채권" in x for x in x4))
        self.assertTrue(all(r[k]["원인"] for k, cc in c.items() if cc["대사 차이"]["건수"]))

    def test_ai_causes_checked(self):
        c, _ = cards(build())
        lst = list(c.values())
        good = c["G-01"]["대사 차이"]["상위"][0]["채권"]
        got = {"cards": [{"unit": "G-01", "brief": ["확인"], "choice": "전액 상계", "cite": [], "causes": [
            {"ar": good, "cause": "입금 기록 누락", "why": "입금 기록 없음"},
            {"ar": "AR-X9999", "cause": "연결 오류", "why": "x"}]}]}
        r, dropped = arcard.check(lst, got)
        g = next(x for x in r if x["단위"] == "G-01")
        self.assertEqual([x["채권"] for x in g["원인"]], [good])
        self.assertTrue(any("원인 후보" in d["why"] for d in dropped))

    def test_hold_summary_on_review(self):
        s = build(*BEFORE, HOLD, deposit(7))
        c, _ = cards(s, "CO-0002")
        h = c["D-046"]["보류 정리"]
        self.assertEqual(h["유형"], "입금 확인 중")
        self.assertEqual([x["입금"] for x in h["그동안 들어온 입금"]], ["DP-90001"])
        self.assertIn("DP-90001", h["확인 결과"])
        got = {"cards": [{"unit": "D-046", "brief": ["확인"], "choice": "보류", "cite": ["D-046-E1"]}]}
        self.assertNotEqual(arcard.check(list(c.values()), got)[0][0]["추천"], "보류")  # 재검토에서는 보류 추천 불가

    def test_hold_letter_clean(self):
        hold = {"유형": "입금 확인 중", "해제 조건": "입금 확인", "기한": "2026-07-08"}
        text = arcard.hold_letter("신원상사46", "D-046", 948_711, hold, "2026-06")
        self.assertEqual(report.letter_hits(text), [])
        self.assertIn("2026-07-08", text)


class _Dep:  # 회수 계획 이행 시험용 입금 (D-018, 7/15, 2,000,000원)
    deposit_id, agency_id, deposit_date, amount, bank_account, matched_ar_id = (
        "DP-T0001", "D-018", date(2026, 7, 15), 2_000_000, "모의", "")


DEMO_DEP = _Dep()

if __name__ == "__main__":
    unittest.main()
