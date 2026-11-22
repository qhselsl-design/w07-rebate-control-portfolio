"""C18·G41 결재 보류(판단 유보) 시험 (11/22 구현).

보류 = 모든 건 보류 + 사유·확인할 내용 필수 → 대리점별 소명 요청(기한·에스컬레이션) → 결재는 닫지 않고 '보류' 단계 →
소명이 끝나면 같은 결재자에게 돌아온다. 원본 결재권자만 고르고(M2), 한 결재 단위만(M7). 원본 흐름도 '승인·소명 대기'.
실행: python -m unittest discover -s tests -t .
"""
import unittest

from tests.test_inquiry import reply
from tests.test_workflow import build, decide, status, submit
from w07 import report
from w07.enums import ClaimStatus
from w07.workflow import WorkflowError, allowed_decisions

CHECK = "D-024 입금이 다른 대리점 계좌에서 나간 사유와 대납 합의 여부"
WHY = "입금 정황이 반복돼 확인 결과를 보고 다시 판단"


def facts_ids(s):
    return ";".join(f["id"] for f in s.detail("AP-0003")["사실 확인"])


def hold(seq, s, check=CHECK, note=WHY, by="영업임원", items=""):
    e = decide(seq, "AP-0003", "보류", by, note=note, checked=facts_ids(s), items=items)
    e.payload["check"] = check
    return e


UP = submit(2)
S_UP = build(UP)
HOLD_EV = hold(3, S_UP)


def held():
    return build(UP, HOLD_EV)


def trigger_ids(s, iq):
    return [q["id"] for q in s.detail(iq)["questions"] if q["trigger"]]


class TestHold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = held()

    def test_stays_open_with_same_approver(self):
        w = self.s.work("AP-0003")
        d = self.s.detail("AP-0003")
        self.assertEqual((w["status"], w["decision"], w["assignee"], d["단계"]), ("열림", None, "영업임원", "보류"))
        h = d["보류"]
        self.assertEqual((h["사유"], h["확인할 내용"], h["이전 단계"]), (WHY, CHECK, "승인"))
        self.assertIn("승인·소명 대기", h["원본 대응"])
        self.assertEqual(allowed_decisions(w), ())  # 보류 중에는 결정 없음

    def test_inquiry_per_agency_and_status(self):
        iq = self.s.detail("AP-0003")["보류"]["소명"][0]
        self.assertEqual(self.s.work(iq)["parent_work_id"], "AP-0003")
        self.assertEqual(len(trigger_ids(self.s, iq)), 3)  # G-01 세 대리점 각각 한 질문(그룹 합본 1건)
        self.assertEqual({status(self.s, r) for r in ("RB-00054", "RB-00120", "RB-00180")}, {ClaimStatus.소명대기})
        self.assertGreater(self.s.work("AP-0003")["due_date"], self.s.work(iq)["due_date"])  # 소명 기한 뒤 결재 기한

    def test_letter_has_no_internal_check(self):
        iq = self.s.detail("AP-0003")["보류"]["소명"][0]
        t = report.inquiry_letter(self.s, iq)
        self.assertEqual(report.letter_hits(t), [])
        self.assertNotIn("대납 합의 여부", t)  # 확인할 내용(내부)은 대리점 문서에 안 나감


class TestRules(unittest.TestCase):
    def test_required_and_who(self):
        with self.assertRaises(WorkflowError):
            build(UP, hold(3, S_UP, check=""))  # 확인할 내용 필수
        with self.assertRaises(WorkflowError):
            build(UP, hold(3, S_UP, note=""))  # 사유 필수
        with self.assertRaises(WorkflowError):
            build(hold(2, build(), by="영업지원팀"))  # 상신 단계(영업지원팀)는 결재권자가 아님
        with self.assertRaises(WorkflowError):
            build(UP, hold(3, S_UP, items="RB-00054=통과;*=보류"))  # 보류 = 모든 건 보류

    def test_no_decision_while_held(self):
        with self.assertRaises(WorkflowError):
            build(UP, HOLD_EV, decide(4, "AP-0003", "승인", "영업임원", note="x", checked=facts_ids(S_UP)))


class TestResume(unittest.TestCase):
    def test_returns_to_same_approver_after_inquiry(self):
        s = held()
        iq = s.detail("AP-0003")["보류"]["소명"][0]
        ans = {q: {"text": "대납 합의서 첨부", "files": ["합의서.pdf"]} for q in trigger_ids(s, iq)}
        s2 = build(UP, HOLD_EV, reply(11, ans, work_id=iq), decide(12, iq, "인정", "영업지원팀", note="대납 합의 확인"))
        w = s2.work("AP-0003")
        self.assertEqual((s2.detail("AP-0003")["단계"], w["assignee"], w["status"]), ("승인", "영업임원", "열림"))
        self.assertTrue(s2.one("SELECT 1 FROM audit_log WHERE action='보류 해제 → 결재 복귀'"))
        self.assertEqual(s2.one("SELECT COUNT(*) n FROM work_item WHERE kind='승인' AND title LIKE 'G-01%'")["n"], 1)  # 새 결재 안 만듦
        s3 = build(UP, HOLD_EV, reply(11, ans, work_id=iq), decide(12, iq, "인정", "영업지원팀", note="대납 합의 확인"),
                   decide(13, "AP-0003", "조건부 승인", "영업임원", condition="소명 회신 제출", checked=facts_ids(s2)))
        self.assertEqual(s3.work("AP-0003")["decision"], "조건부 승인")

    def test_overdue_escalates(self):
        from datetime import date
        from tests.test_workflow import ev
        s = build(UP, HOLD_EV, ev(1, "날짜진행", {}, received=date(2026, 7, 20)))
        self.assertTrue(s.one("SELECT 1 FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='AP-0003'"))


if __name__ == "__main__":
    unittest.main()
