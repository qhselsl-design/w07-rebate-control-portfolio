"""12/07 B+ 연체 보류 (상계 대신, 평가자 지적 A3): 송금 = 장려금 − 보류액, 완납되면 다음 정산에 해제.
보류 계산은 w07.policy의 30일 보류(_hold)를 그대로 쓴다. 실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_ar_plan import BEFORE, rid_of
from tests.test_workflow import DS, build, decide, ev, status
from w07 import config, policy
from w07.enums import ClaimStatus


def bank(seq, rids, result="성공"):
    return ev(seq, "은행회신", {"rebate_ids": rids, "result": result})


def clear_deposit(seq, aid, amount):
    return ev(seq, "입금", {"deposit_id": f"DP-9{seq:04d}", "agency_id": aid, "deposit_date": "2026-07-02",
                          "amount_krw": str(amount), "bank_account_no": "모의 000-00-000000", "matched_ar_id": ""})


def overdue_of(aid):
    return sum(r.outstanding for r in DS.receivables if r.agency_id == aid)


class TestHoldPlan(unittest.TestCase):
    def test_app_hold_uses_policy_rule_on_claim_amounts(self):
        """앱 지급액은 현행 청구액이라, 같은 30일 규칙을 청구액에 적용한다 = policy.hold_rule(current=True)."""
        s = build()
        hp = s.processor.hold_plan("2026-06")
        self.assertEqual((hp["hold_days"], hp["held_agencies"], hp["hold_total"]), (30, 29, 27_923_031))
        if policy.available():
            r = policy.hold_rule("2026-06", policy.Policy(current=True))
            self.assertEqual((r["held_agencies"], r["hold_total"], r["amount_before"]),
                             (hp["held_agencies"], hp["hold_total"], hp["amount_before"]))
            c = policy.hold_rule("2026-06", policy.Policy())  # C안 기준 (경영진 화면 숫자)
            self.assertEqual((c["held_agencies"], c["hold_total"]), (29, 24_406_606))

    def test_hold_check_work_does_not_block_or_offset(self):
        s = build()
        w = s.work("CO-0001")
        d = json.loads(w["detail"])
        self.assertEqual((d["유형"], d["귀속월"], w["assignee"]), ("보류확인", "2026-06", config.TEAM_AR))
        self.assertNotIn("offset", d)
        self.assertEqual(s.one("SELECT COUNT(*) n FROM work_item WHERE kind='채권협의'")["n"], 1)  # 상계 검토 없음
        self.assertEqual(status(s, rid_of(s, "D-046")), ClaimStatus.승인대기)  # 채권협의대기로 막지 않음
        self.assertIsNone(s.one("SELECT 1 FROM ai_arcard"))  # 상계 추천 AI 안 부름


class TestHoldPayment(unittest.TestCase):
    def test_send_is_amount_minus_hold_and_reason_kept(self):
        s = build(*BEFORE)
        r = rid_of(s, "D-046")
        self.assertEqual(status(s, r), ClaimStatus.지급예정)
        held, rel, why = s.processor.hold_of(r)
        self.assertGreater(held, 0)
        self.assertEqual(rel, 0)
        s = build(*BEFORE, bank(6, r))
        p = s.one("SELECT * FROM payment WHERE rebate_id=?", (r,))
        amt = s.claim(r)["amount"]
        self.assertEqual((p["amount"], p["held"], p["released"]), (amt - held, held, 0))
        self.assertIn("기준 30일 → 연체 잔액 한도 보류", p["hold_reason"])
        self.assertIn("보류", s.one("SELECT reason FROM audit_log WHERE target_id=? AND after='지급완료'", (r,))["reason"])

    def test_no_overdue_no_hold(self):
        s = build(*BEFORE)
        free = next(u for u in s.processor.hold_plan("2026-06")["units"] if not u["held"])
        r = rid_of(s, free["members"][0])
        s = build(*BEFORE, bank(6, r))
        p = s.one("SELECT * FROM payment WHERE rebate_id=?", (r,))
        self.assertEqual((p["amount"], p["held"], p["hold_reason"]), (s.claim(r)["amount"], 0, ""))

    def test_full_payment_releases_hold_at_next_settlement(self):
        """보류 뒤 입금으로 연체를 다 갚으면(입금 기록으로 판단) 판정단위 보류가 풀리고, 다음 정산 때 지난 보류액을 더해 보낸다."""
        s = build(*BEFORE)
        r = rid_of(s, "D-046")
        held = s.processor.hold_of(r)[0]
        s = build(*BEFORE, bank(6, r), clear_deposit(7, "D-046", overdue_of("D-046")))
        p = s.processor
        self.assertEqual(p.hold_balance("D-046"), held)
        unit = next(u for u in p.hold_plan("2026-06")["units"] if "D-046" in u["members"])
        self.assertFalse(unit["held"])  # 완납 → 보류 대상에서 빠짐
        self.assertEqual(p.hold_of(r)[:2], (0, held))  # 다음 이체에 더할 해제액
        self.assertIn("해제", p.hold_of(r)[2])

    def test_failed_transfer_does_not_count_as_hold(self):
        s = build(*BEFORE)
        r = rid_of(s, "D-046")
        s = build(*BEFORE, bank(6, r, "실패"))
        self.assertEqual(s.processor.hold_balance("D-046"), 0)

    def test_hold_check_confirm_and_correction_request(self):
        s = build()
        fix = ev(2, "작업결정", {"work_id": "CO-0001", "decision": "추가 확인 요청", "decided_by": "채권관리팀", "items": "",
                              "condition": "", "note": "D-046 6월 입금이 채권 기록에 빠짐", "checked": "", "opinion": ""})
        ok = decide(3, "CO-0001", "확인", "채권관리팀", note="보류 대상 확인")
        s = build(fix)
        d = json.loads(s.work("CO-0001")["detail"])
        self.assertEqual((s.work("CO-0001")["status"], d["단계"]), ("열림", "기록 정정 요청"))
        s = build(fix, ok)
        w = s.work("CO-0001")
        self.assertEqual((w["status"], w["decision"]), ("완료", "확인"))
        self.assertEqual(json.loads(w["detail"])["확인한 보류 합계"], 27_923_031)
        self.assertIsNone(s.one("SELECT 1 FROM payment"))  # 확인은 지급액을 바꾸지 않음


if __name__ == "__main__":
    unittest.main()
