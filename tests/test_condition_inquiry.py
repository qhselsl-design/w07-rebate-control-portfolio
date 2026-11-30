"""11/30 조건부 승인 조건 '소명 회신 제출' → 소명 탭 흐름: 요청 발송 → 회신 대기 → 회신·검토 → 인정 = 조건 이행 / 불인정 = 미이행."""
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from tests.test_hold import facts_ids  # noqa: E402
from tests.test_inquiry import reply  # noqa: E402
from tests.test_workflow import G01_JUN, build, decide, status, submit  # noqa: E402
from w07.enums import ClaimStatus  # noqa: E402
from w07.workflow import allowed_decisions  # noqa: E402

UP = submit(2)
S_UP = build(UP)
COND = decide(3, "AP-0003", "조건부 승인", "영업임원", condition="소명 회신 제출", checked=facts_ids(S_UP))


def linked(s):
    cd = s.one("SELECT * FROM work_item WHERE kind='조건이행' AND parent_work_id='AP-0003'")
    return cd, s.detail(cd["work_id"]).get("소명")


class ConditionInquiry(unittest.TestCase):
    def test_condition_opens_linked_inquiry_and_waits(self):
        s = build(UP, COND)
        cd, iq = linked(s)
        self.assertTrue(iq and iq.startswith("IQ-"))
        self.assertEqual(s.detail(iq)["조건"], cd["work_id"])
        self.assertTrue(all(status(s, r) != ClaimStatus.소명대기 for r in G01_JUN))  # 조건 소명은 '소명대기'로 막지 않음 (채권 협의가 먼저)
        self.assertIn("요청 발송", [d.value for d in allowed_decisions(s.work(iq))])

    def test_send_then_reply_then_accept_closes_condition(self):
        s = build(UP, COND)
        cd, iq = linked(s)
        sent = build(UP, COND, decide(4, iq, "요청 발송", "영업지원팀"))
        self.assertTrue(sent.detail(iq)["발송일"])
        self.assertEqual(sent.work(iq)["status"], "열림")  # 보내도 작업은 회신 대기
        trig = [q["id"] for q in sent.detail(iq)["questions"] if q["trigger"]]
        ans = {q: {"text": "확인 자료 첨부", "files": ["자료.pdf"]} for q in trig}
        done = build(UP, COND, decide(4, iq, "요청 발송", "영업지원팀"), reply(5, ans, work_id=iq),
                     decide(6, iq, "인정", "영업지원팀", note="회신 자료 확인"))
        self.assertEqual(done.work(cd["work_id"])["decision"], "이행")
        self.assertTrue(all(status(done, r) != ClaimStatus.조건이행대기 for r in G01_JUN))

    def test_reject_means_condition_not_met(self):
        s = build(UP, COND)
        cd, iq = linked(s)
        trig = [q["id"] for q in s.detail(iq)["questions"] if q["trigger"]]
        ans = {q: {"text": "자료", "files": ["a.pdf"]} for q in trig}
        no = build(UP, COND, reply(4, ans, work_id=iq), decide(5, iq, "불인정", "영업지원팀", note="자료 불충분"))
        self.assertEqual(no.work(cd["work_id"])["decision"], "미이행")
        self.assertTrue(no.detail(iq)["발송일"])  # 회신이 먼저 오면 보낸 것으로

    def test_direct_condition_decision_closes_inquiry(self):
        s = build(UP, COND)
        cd, iq = linked(s)
        d = build(UP, COND, decide(4, cd["work_id"], "이행", "영업지원팀", note="직접 확인"))
        self.assertEqual(d.work(iq)["status"], "취소")


if __name__ == "__main__":
    unittest.main()
