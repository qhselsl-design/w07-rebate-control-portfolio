"""C4 1~5월 권한 미달 지급 사후검토 시험 (AI위임방안 §4.12, G36~G38, 11/22 구현).

흐름: 사후검토 작업(원인 × 그룹) → AI 사후검토 보고서 → 영업지원팀 상신(직접 판단 필수, 이해충돌 표시, 관계 확인 필수)
→ G-01 관계 확인 회신(6월 소명과 같은 회신, 결정은 따로) → 영업임원 사후 승인 / 회수 협의 / 추가 확인 요청.
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_inquiry import HOLD, reply
from tests.test_workflow import build, decide
from w07 import config, report
from w07.workflow import WorkflowError

PR = "PR-0001"
PR_JUDGE = "직접 판단: 1~5월 G-01 15건은 우리 팀이 대리점 단위로 전결했고 합산을 보지 못했음. 관계 확인 후 영업임원 결정 필요"
FACTS = "F1;F2;F3"


def pr_submit(seq, note=PR_JUDGE):
    return decide(seq, PR, "상신", "영업지원팀", note=note)


def pr_decide(seq, decision, note="", checked=FACTS):
    return decide(seq, PR, decision, "영업임원", note=note, checked=checked)


def detail(s, wid=PR):
    return json.loads(s.work(wid)["detail"])


def pr_question(s, iq="IQ-0001"):
    return next(q for q in detail(s, iq)["questions"] if q.get("사후검토") == PR)


def review(s, wid=PR):
    r = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
    return r, json.loads(r["raw_json"])


def statuses(s, wid=PR):
    return {r["status"] for r in s.q("SELECT c.status FROM claim c JOIN work_claim l ON l.rebate_id=c.rebate_id "
                                     "WHERE l.work_id=?", (wid,))}


ANSWER = {"text": "1~5월에도 동일 대표가 세 곳을 운영했습니다", "files": ["당시 사업자등록증.pdf"]}


def answered(seq=11, iq="IQ-0001", qid=None, ans=ANSWER):
    def make(s):
        return reply(seq, {qid or pr_question(s, iq)["id"]: ans}, work_id=iq)
    return make


def flow(*steps):
    """사건을 차례로 붙인다. 함수인 단계는 지금까지의 결과를 보고 사건을 만든다(질문 번호 등)."""
    events = []
    for st in steps:
        events.append(st(build(*events)) if callable(st) else st)
    return build(*events), events


class TestCreate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build()

    def test_one_work_per_cause_and_group(self):
        w = self.s.work(PR)
        d = detail(self.s)
        self.assertEqual((w["assignee"], d["type"], d["원인"], d["group"], d["단계"]),
                         ("영업지원팀", "권한미달", "관련자 합산 누락", "G-01", "상신"))
        self.assertEqual((d["건수"], d["합계"]), (15, 22_238_349))
        self.assertEqual(d["위험 조건"], [config.POST_CONFLICT])
        self.assertEqual(statuses(self.s), {"사후검토필요"})
        self.assertEqual(self.s.one("SELECT COUNT(*) n FROM work_item WHERE kind='사후검토'")["n"], 1)

    def test_ai_report(self):
        r, j = review(self.s)
        self.assertEqual((r["recommendation"], r["verdict"]), ("추가 확인 요청", "통과"))  # 회신 전: 확인 먼저
        self.assertIn("승인 당시 관련자 여부 확인 불가", j["summary"])  # 11/24 요약체
        rep = j["report"]
        self.assertEqual(len(rep["건별·월별"]), 5)
        self.assertIn("영업지원팀 결재", rep["원인 분석"][0])
        self.assertTrue(j["counter"] and j["limits"])


class TestSubmit(unittest.TestCase):
    def test_short_judgment_and_wrong_role_rejected(self):
        with self.assertRaises(WorkflowError):
            build(pr_submit(2, note="확인함"))  # 이해충돌 건: 직접 판단 30자 이상
        with self.assertRaises(WorkflowError):
            build(decide(2, PR, "사후 승인", "영업지원팀", note="x"))  # 영업지원팀은 결정 못 함(상신만)
        with self.assertRaises(WorkflowError):
            build(decide(2, PR, "상신", "영업임원", note=PR_JUDGE))  # 담당이 아님

    def test_submit_opens_relation_check(self):
        s = build(pr_submit(2))
        d = detail(s)
        self.assertEqual((s.work(PR)["assignee"], d["단계"], d["관계 확인"]), ("영업임원", "회신 대기", ["IQ-0001"]))
        self.assertTrue(d["상신"]["이해충돌"])
        iq = s.work("IQ-0001")
        self.assertEqual(iq["parent_work_id"], PR)
        q = pr_question(s)
        self.assertEqual((q["type"], q["trigger"]), ("사후관계확인", True))
        self.assertNotIn("과거관계", [x["type"] for x in detail(s, "IQ-0001")["questions"]])  # 같은 질문 두 번 안 함
        self.assertEqual(statuses(s), {"사후검토필요"})

    def test_no_decision_while_waiting(self):
        with self.assertRaises(WorkflowError):
            build(pr_submit(2), pr_decide(3, "사후 승인"))

    def test_letter_has_no_internal_words(self):
        s = build(pr_submit(2))
        self.assertEqual(report.letter_hits(report.inquiry_letter(s, "IQ-0001")), [])


class TestDecide(unittest.TestCase):
    def test_reply_moves_to_decision_and_ai_recommends_post_approval(self):
        s, _ = flow(pr_submit(2), answered())
        self.assertEqual(detail(s)["단계"], "결정")
        r, j = review(s)
        self.assertEqual(r["recommendation"], "사후 승인")
        self.assertIn("IQ-0001", " ".join(j["report"]["관계 확인"]))

    def test_reply_without_evidence_recommends_more(self):
        s, _ = flow(pr_submit(2), answered(ans={"text": "동일 대표 운영", "files": []}))
        self.assertEqual(review(s)[0]["recommendation"], "추가 확인 요청")

    def test_post_approval(self):
        s, ev = flow(pr_submit(2), answered())
        with self.assertRaises(WorkflowError):
            build(*ev, pr_decide(12, "사후 승인", checked="F1"))  # 핵심 사실 모두 확인해야
        s = build(*ev, pr_decide(12, "사후 승인"))
        self.assertEqual((s.work(PR)["status"], s.work(PR)["decision"]), ("완료", "사후 승인"))
        self.assertEqual(statuses(s), {"사후승인완료"})
        self.assertEqual(s.one("SELECT after FROM audit_log WHERE action='사후검토 결정 기록'")["after"], "AI 권고와 같음")
        # 11/30 B안: 사후검토 질문만 있는 소명은 영업임원 결정이 회신 판단을 겸해 함께 닫힌다
        self.assertEqual((s.work("IQ-0001")["status"], s.work("IQ-0001")["decision"]), ("완료", "인정"))

    def test_post_only_inquiry_not_decided_by_sales_support(self):
        s, ev = flow(pr_submit(2), answered())
        with self.assertRaises(WorkflowError):  # 11/30 B안: 1~5월 회신 판단은 영업임원 (전결 부서가 인정하지 않음)
            build(*ev, decide(12, "IQ-0001", "인정", "영업지원팀", note="증빙 확인"))

    def test_statement_goes_to_report(self):
        s, _ = flow(decide(2, PR, "상신", "영업지원팀", note=PR_JUDGE, stmt_sum="없었음", stmt_known="몰랐음"), answered())
        self.assertEqual(detail(s)["상신진술"], {"합산액 기재": "없었음", "관계 인지": "몰랐음"})
        self.assertIn("결재 부서 진술 '없었음'", " ".join(review(s)[1]["report"]["원인 분석"]))

    def test_recovery_needs_reason_then_opens_work(self):
        s, ev = flow(pr_submit(2), answered())
        with self.assertRaises(WorkflowError):
            build(*ev, pr_decide(12, "회수 협의"))  # AI 권고와 다르고 불이익 결정 → 사유 필수
        s = build(*ev, pr_decide(12, "회수 협의", note="합산 초과 기간이 길어 다음 장려금 차감으로 협의"))
        rc = s.one("SELECT * FROM work_item WHERE kind='사후검토' AND parent_work_id=?", (PR,))
        self.assertEqual((rc["assignee"], json.loads(rc["detail"])["type"]), ("영업지원팀", "회수협의"))
        self.assertEqual(statuses(s), {"회수협의중"})
        s = build(*ev, pr_decide(12, "회수 협의", note="합산 초과 기간이 길어 다음 장려금 차감으로 협의"),
                  decide(13, rc["work_id"], "회수 결과 기록", "영업지원팀", note="7월 장려금에서 차감 합의"))
        self.assertEqual(statuses(s), {"회수협의완료"})

    def test_more_check_asks_again(self):
        s, ev = flow(pr_submit(2), answered())
        s = build(*ev, pr_decide(12, "추가 확인 요청", note="당시 임대차계약서 추가 요청"))
        d = detail(s)
        self.assertEqual((d["단계"], s.work(PR)["status"]), ("회신 대기", "열림"))
        new = d["관계 확인"][-1]
        self.assertNotEqual(new, "IQ-0001")
        self.assertEqual([q["type"] for q in detail(s, new)["questions"]], ["사후추가확인"])
        s2, _ = flow(*ev, pr_decide(12, "추가 확인 요청", note="당시 임대차계약서 추가 요청"),
                     answered(13, iq=new, ans={"text": "임대차계약서 첨부", "files": ["계약서.pdf"]}))
        self.assertEqual(detail(s2)["단계"], "결정")


class TestNoReask(unittest.TestCase):
    """11/30 재요청 없애기: 같은 그룹 소명에서 1~5월 관계 답이 이미 인정됐으면 상신 뒤 다시 묻지 않고 바로 영업임원 결정."""

    def test_linked_when_june_inquiry_already_accepted(self):
        def all_answered(s):
            return reply(10, {q["id"]: ANSWER for q in detail(s, "IQ-0001")["questions"]})
        s, _ = flow(HOLD, all_answered, decide(11, "IQ-0001", "인정", "영업지원팀", note="증빙 확인"), pr_submit(12))
        d = detail(s)
        self.assertEqual(d["단계"], "결정")
        self.assertNotIn("관계 확인", d)  # 새 소명 없음
        self.assertEqual(s.one("SELECT COUNT(*) n FROM work_item WHERE kind='소명요청'")["n"], 1)
        self.assertEqual([k["type"] for k in d["관계 확인 근거"]], ["과거관계"])
        self.assertEqual(review(s)[0]["recommendation"], "사후 승인")


class TestSameReplyAsJune(unittest.TestCase):
    """G38: 6월 소명이 열려 있으면 그 소명의 1~5월 관계 질문에 표시만 하고, 같은 회신을 함께 쓴다. 결정은 따로."""

    def test_tags_existing_question(self):
        s = build(HOLD, pr_submit(3))
        self.assertEqual(s.one("SELECT COUNT(*) n FROM work_item WHERE kind='소명요청'")["n"], 1)
        q = pr_question(s)
        self.assertEqual((q["type"], q["trigger"]), ("과거관계", False))  # 6월 결정 항목은 그대로
        self.assertNotIn("RB-00049", [l["rebate_id"] for l in s.active_lines("IQ-0001")])  # 지급된 건은 6월 소명 건 목록에 안 넣음
        s, _ = flow(HOLD, pr_submit(3), answered(11))
        self.assertEqual(detail(s)["단계"], "결정")
        self.assertIsNone(s.work("IQ-0001")["decision"])  # 6월 소명은 따로 결정


if __name__ == "__main__":
    unittest.main()
