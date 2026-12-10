"""채권 협의 대리점별 결정 (11/27): 대리점(관련자 그룹은 그룹)마다 전액 상계 / 일부 상계 / 그대로 지급 / 보류,
상계액은 실제 송금액에서 빠진다(빈틈 ①). 실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_workflow import build, decide, ev, status, submit
from w07.enums import ClaimStatus
from w07.workflow import WorkflowError


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


BEFORE = [decide(2, "AP-0001", "승인", "영업지원팀"), decide(3, "AP-0002", "승인", "영업지원팀"),
          submit(4, note="G-01 합산 확인, 영업임원 결재 필요"),
          decide(5, "AP-0003", "승인", "영업임원", note="합산 확인")]
PLAN = "G-01=전액 상계;D-028=일부 상계 500,000;D-036=그대로 지급;D-046=보류;*=전액 상계"


HOLDS = "D-046=금액 다툼:대리점 잔액 확인서 회신"


def co(seq, plan=PLAN, note="D-028 회수 계획 받아 일부만, D-036 신규 담보, D-046 금액 다툼", holds=HOLDS, work="CO-0001",
       received=None):
    payload = {"work_id": work, "decision": "대리점별 결정", "decided_by": "채권관리팀", "items": "",
               "condition": "", "note": note, "checked": "", "opinion": "", "agency_plan": plan, "holds": holds}
    return ev(seq, "작업결정", payload) if received is None else ev(seq, "작업결정", payload, received=received)


def rid_of(s, aid):
    return s.one("SELECT rebate_id FROM claim WHERE agency_id=? AND period_ym='2026-06'", (aid,))["rebate_id"]


class TestAgencyPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build(*BEFORE, co(6))
        cls.plan = json.loads(cls.s.work("CO-0001")["detail"])["상계결정"]

    def test_group_decided_once(self):
        g = self.plan["G-01"]
        self.assertEqual(g["대리점"], ["D-011", "D-024", "D-037"])
        self.assertEqual((g["선택"], g["상계액"], g["지급액"]), ("전액 상계", 3_888_097, 0))

    def test_partial_and_as_is_and_hold(self):
        self.assertEqual((self.plan["D-028"]["상계액"], self.plan["D-028"]["지급액"]), (500_000, 542_743))
        self.assertEqual((self.plan["D-036"]["선택"], self.plan["D-036"]["상계액"]), ("그대로 지급", 0))
        self.assertEqual(self.plan["D-046"]["선택"], "보류")
        self.assertEqual(status(self.s, rid_of(self.s, "D-046")), ClaimStatus.채권협의대기)  # 보류 → 재협의
        self.assertEqual(self.s.work("CO-0002")["parent_work_id"], "CO-0001")
        self.assertEqual(self.s.work("CO-0001")["decision"], "대리점별 결정")

    def test_offset_reduces_sent_amount(self):
        r28, r36 = rid_of(self.s, "D-028"), rid_of(self.s, "D-036")
        s = build(*BEFORE, co(6), ev(7, "은행회신", {"rebate_ids": f"{r28};{r36}", "result": "성공"}))
        paid = {r["rebate_id"]: r for r in s.q("SELECT * FROM payment")}
        # 12/07 B+: 송금 = 장려금 − 30일 연체 보류 (채권 검토의 상계 결정은 송금에 쓰지 않음)
        for r_, amt in ((r28, 1_042_743), (r36, 981_715)):
            self.assertEqual(paid[r_]["amount"], amt - paid[r_]["held"])
            self.assertEqual(paid[r_]["held"], self.s.processor.hold_of(r_)[0])
        self.assertEqual(status(s, r28), ClaimStatus.지급완료)

    def test_legacy_whole_offset_now_reduces_payment(self):
        s0 = build(*BEFORE, decide(6, "CO-0001", "상계 후 지급", "채권관리팀", note="상계"))
        r = rid_of(s0, "D-028")
        s = build(*BEFORE, decide(6, "CO-0001", "상계 후 지급", "채권관리팀", note="상계"),
                  ev(7, "은행회신", {"rebate_ids": r, "result": "성공"}))
        self.assertEqual(s.one("SELECT amount FROM payment WHERE rebate_id=?", (r,))["amount"], 0)  # 12/07 B+: 연체 > 장려금 → 전액 보류


class TestAgencyPlanRejects(unittest.TestCase):
    def bad(self, plan, note="사유"):
        with self.assertRaises(WorkflowError):
            build(*BEFORE, co(6, plan, note))

    def test_group_members_must_match(self):
        self.bad("D-011=그대로 지급;D-024=전액 상계;*=전액 상계")

    def test_partial_amount_limits(self):
        self.bad("D-028=일부 상계 2000000;*=전액 상계")  # 상계가능 1,042,743원 초과
        self.bad("D-028=일부 상계;*=전액 상계")          # 금액 없음

    def test_unknown_key_and_missing_default(self):
        self.bad("D-099=전액 상계;*=전액 상계")
        self.bad("G-01=전액 상계")

    def test_note_needed_when_not_default(self):
        self.bad("D-036=그대로 지급;*=전액 상계", note="")
        build(*BEFORE, co(6, "*=전액 상계", note=""))  # 기본안 그대로면 사유 없이 가능


if __name__ == "__main__":
    unittest.main()
