"""채권 검토 보류 흐름 (11/27, G49 ⑤·③): 보류 사유 형식 → 확인 대기 → (확인 완료 · 입금 · 기한) → 재검토(보류 불가),
'회수 계획 확인 후 지급' → 채권관리팀 조건 이행 확인. 실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from datetime import date

from tests.test_ar_plan import BEFORE, co, rid_of
from tests.test_workflow import build, decide, ev, status
from w07 import config, workflow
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


HOLD = co(6, "D-046=보류;*=전액 상계", note="D-046 입금 확인", holds="D-046=입금 확인 중:미입금 채권 입금 여부 확인")


def confirm(seq, note="대리점 잔액 확인서 받음", received=None):
    payload = {"work_id": "CO-0002", "decision": "확인 완료", "decided_by": "채권관리팀", "items": "", "condition": "",
               "note": note, "checked": "", "opinion": ""}
    return ev(seq, "작업결정", payload) if received is None else ev(seq, "작업결정", payload, received=received)


def deposit(seq, aid="D-046"):
    return ev(seq, "입금", {"deposit_id": "DP-90001", "agency_id": aid, "deposit_date": "2026-07-01", "amount_krw": "3000000",
                          "bank_account_no": "모의 000-00-000000", "matched_ar_id": ""})


class TestHoldFlow(unittest.TestCase):
    def test_hold_opens_confirm_wait(self):
        s = build(*BEFORE, HOLD)
        w = s.work("CO-0002")
        d = json.loads(w["detail"])
        self.assertEqual((d["단계"], w["due_date"]), ("확인 대기", "2026-07-08"))
        self.assertEqual(d["보류"]["D-046"]["유형"], "입금 확인 중")
        self.assertEqual(workflow.allowed_decisions(w), (workflow.Decision.확인완료,))
        self.assertEqual(status(s, rid_of(s, "D-046")), ClaimStatus.채권협의대기)

    def test_hold_needs_type_and_condition(self):
        with self.assertRaises(WorkflowError):
            build(*BEFORE, co(6, "D-046=보류;*=전액 상계", note="x", holds=""))
        with self.assertRaises(WorkflowError):
            build(*BEFORE, co(6, "D-046=보류;*=전액 상계", note="x", holds="D-046=모름:확인"))

    def test_confirm_then_review_without_hold(self):
        with self.assertRaises(WorkflowError):
            build(*BEFORE, HOLD, confirm(7, note=""))
        s = build(*BEFORE, HOLD, confirm(7))
        self.assertEqual(json.loads(s.work("CO-0002")["detail"])["단계"], "재검토")
        with self.assertRaises(WorkflowError):  # 재검토에서는 보류 불가
            build(*BEFORE, HOLD, confirm(7), co(8, "D-046=보류", note="x", holds="D-046=기타:x", work="CO-0002"))
        s = build(*BEFORE, HOLD, confirm(7), co(8, "D-046=일부 상계 500000", note="확실한 금액만", holds="", work="CO-0002"))
        self.assertEqual(status(s, rid_of(s, "D-046")), ClaimStatus.지급예정)

    def test_deposit_opens_review(self):
        s = build(*BEFORE, HOLD, deposit(7))
        d = json.loads(s.work("CO-0002")["detail"])
        self.assertEqual(d["단계"], "재검토")
        self.assertIn("DP-90001", d["확인 결과"])

    def test_deadline_opens_review_not_escalation(self):
        s = build(*BEFORE, HOLD, ev(7, "날짜진행", {}, received=date(2026, 7, 8)))
        d = json.loads(s.work("CO-0002")["detail"])
        self.assertEqual((d["단계"], d["확인 결과"]), ("재검토", "기한 도래 · 해제 조건 확인 안 됨"))
        self.assertIsNone(s.one("SELECT 1 FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='CO-0002'"))
        self.assertEqual(s.work("CO-0002")["due_date"], "2026-07-15")


class TestRecoveryPlan(unittest.TestCase):
    def test_plan_then_condition_then_full_payment(self):
        step = co(6, "D-018=회수 계획 확인 후 지급;*=전액 상계", note="D-018 장기연체 비중 낮음, 회수 계획 받기로", holds="")
        s = build(*BEFORE, step)
        r = rid_of(s, "D-018")
        cd = s.one("SELECT * FROM work_item WHERE kind='조건이행' AND parent_work_id='CO-0001'")
        self.assertEqual((cd["assignee"], cd["condition"]), ("채권관리팀", config.AR_PLAN_CHECK))
        self.assertEqual(status(s, r), ClaimStatus.조건이행대기)
        s = build(*BEFORE, step, decide(7, cd["work_id"], "이행", "채권관리팀", note="회수 계획 8/31까지 300만원"),
                  ev(8, "은행회신", {"rebate_ids": r, "result": "성공"}))
        p = s.one("SELECT amount, held FROM payment WHERE rebate_id=?", (r,))
        self.assertEqual(p["amount"], 1_537_170 - p["held"])  # 12/07 B+: 상계 없음, 송금 = 장려금 − 30일 연체 보류


if __name__ == "__main__":
    unittest.main()
