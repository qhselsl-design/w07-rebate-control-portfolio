"""PR #5(팀원, 11/22) 버그 6개 회귀 시험 + 장려금 대상 아님 승인 차단(G45, 11/23).

PR #5는 회귀 시험 없이 합쳐졌고 기존 164개는 수정 전에도 통과했다. 같은 버그가 다시 생기면 잡도록
PR 설명의 재현 입력을 그대로 옮겼다.
1. D-037 계좌를 두 번 바꾸면 옛 계좌로 대조하고, 인정해도 승인 불가 → 다시 묻고 마지막 계좌로 대조
2. 기타 조건에 '회사 직접 확인' 글자만 써도 통과 → 목록에서 고른 경우만 (G40)
3. 영업임원 '추가 확인 요청'이 묻지 않고 결정 단계로 → 새 질문, 답이 와야 결정
4. 보류 중 재판정되면 결재 취소·상신부터 다시 → 보류 유지, 같은 결재자 (G41)
5. D-024 계좌만 바꾸면 입금 정황 3건이 사라짐 → 유지 (R3 보완)
6. 지급예정 건을 정정하면 StoreError → 재결재
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from datetime import date

from tests.test_hold import HOLD_EV
from tests.test_hold import UP as HOLD_UP
from tests.test_inquiry import qs, reply
from tests.test_pr3_review import PR_UP
from tests.test_workflow import DS, S2_CORRECT, build, decide, ev, lines, status, submit
from w07 import config, engine
from w07.enums import ClaimStatus
from w07.workflow import WorkflowError

D011 = next(x for x in DS.agencies if x.agency_id == "D-011")
JUN1 = date(2026, 6, 1)


def facts(s, wid):
    r = s.one("SELECT facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
    return json.loads(r["facts_json"])


def checked(s, wid="AP-0003"):
    return ";".join(f["id"] for f in s.detail(wid)["사실 확인"])


class TestBug1SecondCorrection(unittest.TestCase):
    """보류 중 같은 대리점을 또 정정하면 다시 묻고, 대조는 마지막 값으로 한다."""

    AGAIN = ev(11, "마스터정정", {"agency_id": "D-037", "bank_account_no": "국민 777-00-000037"},
               occurred=date(2026, 6, 22), effective=date(2026, 6, 22))

    def test_asks_again_and_compares_last_value(self):
        s = build(S2_CORRECT)
        first = {q["id"]: {"text": "은행 변경", "files": ["통장.pdf"]} for q in qs(s) if q["trigger"]}
        again = ev(12, "마스터정정", self.AGAIN.payload, occurred=date(2026, 6, 22), effective=date(2026, 6, 22))
        s = build(S2_CORRECT, reply(11, first), again)
        d = s.detail("IQ-0001")
        self.assertEqual(s.work("IQ-0001")["status"], "열림")
        self.assertTrue(d.get("다시 요청"))
        trig = [q for q in d["questions"] if q["trigger"]]
        self.assertEqual([q["status"] for q in trig], ["미답"])  # 앞 값에 대한 답으로 새 값을 인정하지 않음
        self.assertEqual(len(d["replies"]), 1)  # 앞 회신 원문은 남는다

    def test_accept_then_approve(self):
        s = build(S2_CORRECT, self.AGAIN)
        ans = {q["id"]: {"text": "다시 계좌 변경", "files": ["통장.pdf"]} for q in qs(s) if q["trigger"]}
        evs = [S2_CORRECT, self.AGAIN, reply(12, ans)]
        s = build(*evs)
        corr = facts(s, "IQ-0001")["correction_detail"]
        acc = [c for c in corr if c["항목"] == "정산계좌"]
        self.assertEqual([(c["전"], c["후"]) for c in acc], [(D011.bank_account, "국민 777-00-000037")])  # 중간 값(555) 줄 없음
        evs.append(decide(13, "IQ-0001", "인정", "영업지원팀", note="변경 확인"))
        s = build(*evs)
        self.assertNotIn(engine.FLAG_HOLD, s.claim_eval("RB-00180")["flags"])
        evs.append(submit(14))
        s = build(*evs)
        evs.append(decide(15, "AP-0003", "승인", "영업임원", checked=checked(s), note="확인"))
        s = build(*evs)  # 전에는 R9 미확인으로 거부
        self.assertEqual(s.work("AP-0003")["decision"], "승인")


class TestBug2DirectCheckPicked(unittest.TestCase):
    NO = decide(11, "IQ-0001", "불인정", "영업지원팀", note="두 번째 회신도 다름")

    def test_typed_text_is_not_enough(self):
        s = build(S2_CORRECT, self.NO, submit(12))
        bad = f"기타: {config.DIRECT_CHECK} 생략 / 충족 기준: 없음"
        with self.assertRaises(WorkflowError):
            build(S2_CORRECT, self.NO, submit(12),
                  decide(13, "AP-0003", "조건부 승인", "영업임원", condition=bad, checked=checked(s), note="확인"))
        s = build(S2_CORRECT, self.NO, submit(12),
                  decide(13, "AP-0003", "조건부 승인", "영업임원", condition=config.DIRECT_CHECK, checked=checked(s), note="확인"))
        self.assertEqual(s.work("AP-0003")["decision"], "조건부 승인")


class TestBug3MoreCheckAsks(unittest.TestCase):
    """열린 그룹 소명에 아직 표시 안 된 '과거관계' 질문이 있어도 추가 확인은 그 질문으로 대신하지 않고 새로 묻는다."""

    def test_new_question_then_decide(self):
        s = build(PR_UP)
        mine = {q["id"]: {"text": "회신", "files": ["증빙.pdf"]} for q in qs(s) if q.get("사후검토")}
        evs = [PR_UP, reply(12, mine), ev(13, "마스터정정", S2_CORRECT.payload, occurred=date(2026, 6, 15),
                                           effective=date(2026, 6, 20))]
        s = build(*evs)
        iq = next(w["work_id"] for w in s.open_works() if w["kind"] == "소명요청" and w["status"] == "열림")
        evs += [reply(14, {q["id"]: {"text": "전체 회신", "files": ["증빙.pdf"]} for q in qs(s, iq) if q["status"] != "답함"},
                      work_id=iq)]
        s = build(*evs)
        grp = next(w["work_id"] for w in s.open_works() if w["kind"] == "소명요청" and w["work_id"] != iq)
        evs += [decide(15, iq, "추가자료 요청", "영업지원팀", note="통장 사본"),
                decide(16, "PR-0001", "추가 확인 요청", "영업임원", note="1~5월 거래 내역 추가 확인", checked="F1;F2;F3")]
        s = build(*evs)
        self.assertEqual(s.detail("PR-0001")["단계"], "회신 대기")
        tagged = [(w["work_id"], q["type"]) for w in s.open_works() if w["kind"] == "소명요청"
                  for q in qs(s, w["work_id"]) if q.get("사후검토") == "PR-0001" and q["status"] != "답함"]
        self.assertEqual([t for _, t in tagged], ["사후추가확인"])  # 전에는 미답 '과거관계' 질문에 표시만 함
        self.assertFalse(any(q.get("사후검토") for q in qs(s, grp) if q["type"] == "과거관계"))
        with self.assertRaises(WorkflowError):  # 답이 오기 전엔 결정 없음
            build(*evs, decide(17, "PR-0001", "사후 승인", "영업임원", note="확인", checked="F1;F2;F3"))


class TestBug4HeldStaysHeld(unittest.TestCase):
    def test_rejudge_keeps_hold(self):
        corr = ev(4, "마스터정정", {"agency_id": "D-001", "representative_name": D011.representative,
                                   "bank_account_no": D011.bank_account}, occurred=JUN1, effective=JUN1)
        before = build(HOLD_UP, HOLD_EV)
        s = build(HOLD_UP, HOLD_EV, corr)
        w = s.work("AP-0003")
        self.assertEqual((w["status"], w["assignee"], s.detail("AP-0003")["단계"]), ("열림", "영업임원", "보류"))
        self.assertEqual(lines(s, "AP-0003"), lines(before, "AP-0003"))
        self.assertTrue(s.one("SELECT 1 FROM audit_log WHERE reason LIKE '보류 유지(G41)%'"))


class TestBug5DepositKept(unittest.TestCase):
    def test_backdated_correction_does_not_erase_evidence(self):
        """D-024 계좌를 입금 계좌(D-011)로 소급 정정해도 입금 당시 정황은 남는다 (R3 보완)."""
        def evidence(s):
            return {p: sorted(d.deposit_id for d in v) for p, v in s.processor.result.evidence_by_period.items() if v}
        before = evidence(build())
        self.assertIn("2026-06", before)
        for eff in (date(2026, 6, 20), date(2026, 1, 1)):  # 전에는 6월 정황(6/20) 또는 전부(1/1)가 사라짐
            s = build(ev(10, "마스터정정", {"agency_id": "D-024", "bank_account_no": D011.bank_account},
                         occurred=eff, effective=eff))
            self.assertEqual(evidence(s), before)


class TestBug6ScheduledReapproval(unittest.TestCase):
    def test_correct_after_scheduled(self):
        ok = decide(2, "AP-0001", "승인", "영업지원팀")
        self.assertEqual(status(build(ok), "RB-00018"), ClaimStatus.지급예정)
        corr = ev(3, "마스터정정", {"agency_id": "D-003", "representative_name": D011.representative,
                                   "address": D011.address}, occurred=JUN1, effective=JUN1)
        s = build(ok, corr)  # 전에는 StoreError(열린 작업도 유효한 승인도 없음)
        self.assertNotEqual(status(s, "RB-00018"), ClaimStatus.지급예정)
        self.assertTrue(any(w["kind"] == "승인" and "재승인" in w["title"] for w in s.open_works_of_claim("RB-00018")))


class TestIneligible(unittest.TestCase):
    """G45: 마스터상 장려금 대상이 아닌 대리점 건은 승인으로 지급하지 않는다(반려 또는 건별 보류)."""

    @classmethod
    def setUpClass(cls):
        cls.CORR = ev(10, "마스터정정", {"agency_id": "D-003", "rebate_eligible": "False"}, occurred=JUN1, effective=JUN1)
        cls.s = build(cls.CORR)
        cls.wid = next(w["work_id"] for w in cls.s.open_works_of_claim("RB-00018") if w["kind"] == "승인")

    def test_flag_and_ai_floor(self):
        self.assertIn(engine.FLAG_INELIGIBLE, self.s.claim_eval("RB-00018")["flags"])
        r = self.s.one("SELECT recommendation FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (self.wid,))
        self.assertEqual(r["recommendation"], "조건부승인")  # 전에는 '승인' 추천

    def test_cannot_approve(self):
        with self.assertRaises(WorkflowError):  # 전에는 승인 → 지급완료까지 감
            build(self.CORR, decide(11, self.wid, "승인", "영업지원팀"))

    def test_reject_or_hold_item(self):
        # 12/07: 90일 연체 건이 정상 묶음으로 가서 예외 결재에는 RB-00018 한 건만 남는다 → 반려(전체 결정)로 시험
        s = build(self.CORR, decide(11, self.wid, "반려", "영업지원팀", items="RB-00018=반려", note="대상 아님"))
        self.assertEqual(status(s, "RB-00018"), ClaimStatus.반려)
        with self.assertRaises(WorkflowError):  # 한 건뿐인 결재에서 건별 보류 + 통과 0건은 거부, 승인도 불가
            build(self.CORR, decide(11, self.wid, "승인", "영업지원팀", items="RB-00018=보류", note="대상 여부 확인"))


if __name__ == "__main__":
    unittest.main()
