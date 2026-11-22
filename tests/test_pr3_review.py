"""PR #3 리뷰(팀원, 11/22)에서 재현한 버그 3개 회귀 시험. 재현 입력을 그대로 옮겼다.

1. 6월 질문만 답하고 소명을 인정하면, 미답인 사후검토 질문 때문에 사후검토가 '회신 대기'에서 영구히 멈춤
2. 영업지원팀도 정상 일괄(19건) 전체를 보류할 수 있었음 (보류는 영업임원 결재에만, M7)
3. 사후 승인 뒤 다른 재판정 사후검토를 '확인'하면 사후승인완료가 지급완료로 덮임
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from collections import Counter
from datetime import date

from tests.test_inquiry import reply
from tests.test_workflow import DS, S2_CORRECT, build, decide, ev
from w07.workflow import WorkflowError, allowed_decisions

NOTE = "직접 판단: 1~5월 열다섯 건의 당시 관계를 확인한 뒤 영업임원이 결정할 필요가 있다고 판단합니다"
PR_UP = decide(11, "PR-0001", "상신", "영업지원팀", note=NOTE)


def qs(s, wid="IQ-0001"):
    return s.detail(wid)["questions"]


class TestStuckPostReview(unittest.TestCase):
    """버그 1: 6월 결정으로 소명이 먼저 닫혀도 사후검토는 관계 확인을 다시 요청하고, 답이 오면 결정 단계로 간다."""

    def test_rehomed_and_can_finish(self):
        s = build(S2_CORRECT, PR_UP)
        june = {q["id"]: {"text": "회신", "files": ["증빙.pdf"]} for q in qs(s) if q["trigger"]}
        ev_reply = reply(12, june)
        ev_accept = decide(13, "IQ-0001", "인정", "영업지원팀", note="변경 확인")
        s = build(S2_CORRECT, PR_UP, ev_reply, ev_accept)
        self.assertEqual(s.work("IQ-0001")["status"], "완료")
        d = s.detail("PR-0001")
        self.assertEqual(d["단계"], "회신 대기")
        new = d["관계 확인"][-1]
        self.assertNotEqual(new, "IQ-0001")
        self.assertEqual(s.work(new)["status"], "열림")
        self.assertEqual([q["type"] for q in qs(s, new)], ["사후관계확인"])  # 그룹 질문은 다시 묻지 않음
        self.assertTrue(s.one("SELECT 1 FROM audit_log WHERE action='사후검토 질문 미답으로 소명 종료'"))
        q = qs(s, new)[0]["id"]
        s = build(S2_CORRECT, PR_UP, ev_reply, ev_accept,
                  reply(14, {q: {"text": "1~5월에도 같은 대표 운영", "files": ["등록증.pdf"]}}, work_id=new),
                  decide(15, "PR-0001", "사후 승인", "영업임원", note="관계 확인", checked="F1;F2;F3"))
        self.assertEqual(s.work("PR-0001")["decision"], "사후 승인")

    def test_more_info_carries_without_rehome(self):
        """추가자료 요청은 질문을 이어받으므로 다시 요청하지 않는다(소명 2개가 생기지 않음)."""
        s = build(S2_CORRECT, PR_UP, decide(12, "IQ-0001", "추가자료 요청", "영업지원팀", note="통장 사본"))
        self.assertFalse(s.one("SELECT 1 FROM audit_log WHERE action='사후검토 질문 미답으로 소명 종료'"))
        nxt = s.one("SELECT work_id FROM work_item WHERE kind='소명요청' AND parent_work_id='IQ-0001'")["work_id"]
        self.assertTrue(any(q.get("사후검토") == "PR-0001" for q in qs(s, nxt)))


class TestHoldOnlyExec(unittest.TestCase):
    """버그 2: 영업지원팀 전결 묶음에는 보류가 없다."""

    def test_normal_batch_cannot_be_held(self):
        s = build()
        self.assertNotIn("보류", [d.value for d in allowed_decisions(s.work("AP-0001"))])
        e = decide(2, "AP-0001", "보류", "영업지원팀", note="확인")
        e.payload["check"] = "자료"
        with self.assertRaises(WorkflowError):
            build(e)


class TestPostApprovalKept(unittest.TestCase):
    """버그 3: 사후 승인 결과는 다른 재판정 사후검토를 확인해도 남는다."""

    def test_not_overwritten(self):
        s = build(PR_UP)
        mine = {q["id"]: {"text": "회신", "files": ["증빙.pdf"]} for q in qs(s) if q.get("사후검토")}
        events = [PR_UP, reply(12, mine), decide(13, "PR-0001", "사후 승인", "영업임원", note="승인", checked="F1;F2;F3")]
        s = build(*events)
        ids = [x["rebate_id"] for x in s.active_lines("PR-0001")]
        self.assertEqual(Counter(s.claim(r)["status"] for r in ids), Counter({"사후승인완료": 15}))
        a = next(x for x in DS.agencies if x.agency_id == "D-011")
        events.append(ev(14, "마스터정정", {"agency_id": "D-001", "representative_name": a.representative,
                                          "bank_account_no": a.bank_account}, occurred=date(2026, 1, 1), effective=date(2026, 1, 1)))
        s = build(*events)
        pr2 = s.one("SELECT * FROM work_item WHERE kind='사후검토' AND work_id != 'PR-0001' AND status='열림'")
        self.assertEqual(json.loads(pr2["detail"])["type"], "재판정")
        self.assertEqual(Counter(s.claim(r)["status"] for r in ids), Counter({"사후검토필요": 15}))
        events.append(decide(15, pr2["work_id"], "확인", pr2["assignee"], note="확인"))
        s = build(*events)
        self.assertEqual(Counter(s.claim(r)["status"] for r in ids), Counter({"사후승인완료": 15}))


class TestFoundByRandomRuns(unittest.TestCase):
    """무작위 흐름 시험(11/22)에서 찾은 버그."""

    def test_already_answered_question_advances(self):
        """회신 뒤 기한 연장으로 다시 열린 6월 소명에, 이미 답한 1~5월 질문이 있으면 사후검토는 바로 결정 단계로 간다."""
        s = build(S2_CORRECT)
        past = next(q["id"] for q in qs(s) if q["type"] == "과거관계")
        jul10 = date(2026, 7, 10)
        events = [S2_CORRECT, reply(11, {past: {"text": "1~5월에도 같은 대표", "files": ["등록증.pdf"]}}),
                  ev(1, "날짜진행", {}, received=jul10)]
        s = build(*events)
        es = s.one("SELECT * FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='IQ-0001'")
        events.append(decide(2, es["work_id"], "확인", es["assignee"], note="연장", received=jul10))
        events[-1].payload["extend_to"] = "2026-07-20"
        s = build(*events)
        self.assertEqual(s.work("IQ-0001")["status"], "열림")
        events.append(decide(3, "PR-0001", "상신", "영업지원팀", note=NOTE, received=jul10))
        s = build(*events)
        self.assertEqual(s.detail("PR-0001")["단계"], "결정")  # 전에는 '회신 대기'에서 멈춤

    def test_extend_after_parent_closed(self):
        """원래 작업이 먼저 끝난 뒤 상위자가 기한 연장을 골라도 오류 없이 넘어간다(연장은 생략하고 기록)."""
        jul15 = date(2026, 7, 15)
        events = [ev(1, "날짜진행", {}, received=jul15)]
        s = build(*events)
        es = s.one("SELECT * FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='AP-0001'")
        events.append(decide(2, "AP-0001", "승인", "영업지원팀", received=jul15))
        events.append(decide(3, es["work_id"], "확인", es["assignee"], note="연장", received=jul15))
        events[-1].payload["extend_to"] = "2026-07-25"
        s = build(*events)  # 전에는 StoreError(닫힌 작업 상태 변경)
        self.assertEqual(s.work("AP-0001")["status"], "완료")
        self.assertTrue(s.one("SELECT 1 FROM audit_log WHERE action='기한 연장 생략'"))


if __name__ == "__main__":
    unittest.main()
