"""사건 처리기·상태 저장 테스트 (S1·S2 흐름, 두 번 만들기, 정상 19건 정답, 통제 검사).

실행: python -m unittest discover -s tests -t .
세션 파일은 쓰지 않고, 사건 목록을 직접 만들어 메모리 DB로 다시 만든다.
"""
import sqlite3
import unittest
from datetime import date

from w07 import workflow
from w07.enums import ClaimStatus, WorkStatus
from w07.loader import load_original
from w07.models import Event
from w07.store import StoreError
from w07.workflow import WorkflowError

DS = load_original()
BASE = [e for e in workflow.scenario_events(session_file=None) if e.event_type == "원본적재"]  # 원본적재 사건만 (B 사례 시나리오는 따로 시험)
JUL1 = date(2026, 7, 1)

# 결정목록 §4: 6월 정상 19건 (사용자 원본 대조 대기, C2)
NORMAL_19 = ["RB-00018", "RB-00042", "RB-00066", "RB-00072", "RB-00078", "RB-00084", "RB-00096", "RB-00102",
             "RB-00108", "RB-00114", "RB-00132", "RB-00144", "RB-00150", "RB-00162", "RB-00192", "RB-00198",
             "RB-00210", "RB-00234", "RB-00240"]
G01_JUN = ["RB-00054", "RB-00120", "RB-00180"]


def ev(seq, etype, payload, received=JUL1, occurred=None, effective=None):
    return Event(f"EV-{received:%Y%m%d}-{seq:03d}", etype, occurred or received, received, effective or received,
                 "모의", "test", "테스트", payload)


# C19 G-01 결재: 위험 조건 건이라 영업지원팀 직접 판단(30자 이상)이 필요하고(G32), 영업임원은 사실 4개를 확인한다
JUDGE = "직접 판단: G-01 합산 3,888,097원과 1~5월 권한 미달 이력, 입금 정황을 확인함. 영업임원 결재 필요"
G01_CHECKED = "F1;F2;F3;F4"


def decide(seq, work_id, decision, by, items="", condition="", note="", received=JUL1, checked=None, opinion="", **extra):
    if checked is None:  # 영업임원 결재 단계는 사실 확인이 필요하다 (거부 시험은 checked=""로 뺀다)
        checked = G01_CHECKED if by == "영업임원" and work_id.startswith("AP") else ""
    return ev(seq, "작업결정", {"work_id": work_id, "decision": decision, "decided_by": by, "items": items,
                              "condition": condition, "note": note, "checked": checked, "opinion": opinion, **extra}, received)


def submit(seq, work_id="AP-0003", items="", note="", received=JUL1, opinion=""):
    """C12: 한도 초과 결재는 영업지원팀이 먼저 검토·상신한다. G32: 브리핑 의견 + 위험 건은 직접 판단."""
    return decide(seq, work_id, "상신", "영업지원팀", items=items, note=(note + " / " if note else "") + JUDGE,
                  received=received, opinion=opinion)


S2_CORRECT = ev(10, "마스터정정", {"agency_id": "D-037", "bank_account_no": "국민 555-00-000037"},
                occurred=date(2026, 6, 15), effective=date(2026, 6, 20))


def build(*events):
    return workflow.rebuild(":memory:", events=BASE + list(events), ds=DS)


def status(s, rid):
    return s.claim(rid)["status"]


def lines(s, wid):
    return [l["rebate_id"] for l in s.active_lines(wid)]


class TestInitialRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build()

    def test_normal_19_answer(self):
        """정답 고정: 정상 일괄 승인 작업에 정확히 이 19건(16,353,042원)이 들어간다 (J13 S3 버그 대책 ③)."""
        w = self.s.work("AP-0001")
        # 12/07 B+: 90일 초과 연체만 있던 18건도 정상 묶음으로 (예외 묶음 AP-0002는 빈 번호, G-01은 AP-0003 그대로)
        self.assertEqual(w["title"], "2026-06 정상 일괄 승인 (37건)")
        self.assertEqual(w["assignee"], "영업지원팀")
        got = lines(self.s, "AP-0001")
        self.assertTrue(set(NORMAL_19) <= set(got))
        extra = [r for r in got if r not in NORMAL_19]
        self.assertEqual(len(extra), 18)
        self.assertTrue(all(self.s.claim_eval(r)["flags"] == "채권협의필요" for r in extra))
        self.assertEqual(sum(self.s.claim(r)["amount"] for r in NORMAL_19), 16_353_042)
        self.assertIsNone(self.s.one("SELECT 1 FROM work_item WHERE work_id='AP-0002'"))

    def test_g01_goes_to_exec_and_ar_batch_is_21(self):
        """C12: G-01 결재의 최종 승인권자는 영업임원이지만, 먼저 영업지원팀이 상신한다(원본 '영업지원팀 경유')."""
        w = self.s.work("AP-0003")
        self.assertEqual(w["assignee"], "영업지원팀")
        self.assertEqual((self.s.detail("AP-0003")["결재자"], self.s.detail("AP-0003")["단계"]), ("영업임원", "상신"))
        self.assertEqual(w["due_date"], "2026-07-03")  # 상신 기한 2영업일
        self.assertEqual(lines(self.s, "AP-0003"), G01_JUN)
        # 12/07 B+: 90일 초과 상계 검토(21건) 대신 30일 초과 연체 '보류 확인' 업무 1건 (지급을 막지 않음)
        co = lines(self.s, "CO-0001")
        self.assertEqual(self.s.detail("CO-0001")["유형"], "보류확인")
        self.assertEqual(len(co), 29)

    def test_reconciliation_40_no_gap_no_overlap(self):
        """전체 대사: 6월 미지급 40건이 승인 작업에 한 번씩만 들어간다."""
        ap = [r for w in ("AP-0001", "AP-0002", "AP-0003") for r in lines(self.s, w)]
        jun = [r["rebate_id"] for r in self.s.q("SELECT rebate_id FROM claim WHERE orig_status='미지급'")]
        self.assertEqual(sorted(ap), sorted(jun))
        self.assertEqual(len(ap), 40)

    def test_original_status_mapping(self):
        counts = {r["status"]: r["n"] for r in self.s.q("SELECT status, COUNT(*) n FROM claim GROUP BY status")}
        # C4(11/22): 1~5월 G-01 권한 미달 지급 15건은 사후검토 작업이 열려 사후검토필요
        self.assertEqual(counts, {"지급완료": 181, "사후검토필요": 15, "반려": 4, "승인대기": 40})  # 12/07 B+: 채권협의대기 없음

    def test_ai_is_recommendation_only(self):
        ai = {r["work_id"]: r["recommendation"] for r in self.s.q("SELECT * FROM ai_review")}
        self.assertEqual(ai, {"AP-0001": "승인", "AP-0003": "조건부승인", "PR-0001": "추가 확인 요청"})
        self.assertEqual(self.s.one("SELECT COUNT(*) n FROM work_item WHERE decided_by IS NOT NULL")["n"], 0)


class TestReplay(unittest.TestCase):
    def test_build_twice_same_result(self):
        """S1 사건 재생형: 같은 사건이면 모든 테이블이 같다."""
        events = [decide(2, "AP-0001", "승인", "영업지원팀"), S2_CORRECT]
        self.assertEqual(build(*events).dump(), build(*events).dump())

    def test_audit_is_append_only(self):
        s = build()
        with self.assertRaises(sqlite3.DatabaseError):
            s.x("UPDATE audit_log SET reason='x' WHERE log_id=1")
        with self.assertRaises(sqlite3.DatabaseError):
            s.x("DELETE FROM audit_log")
        with self.assertRaises(sqlite3.DatabaseError):
            s.x("DELETE FROM event")

    def test_status_changes_equal_audit_rows(self):
        """상태 변화 수 = 이력 수: 현재 상태가 마지막 이력의 '후' 값과 같다."""
        s = build(decide(2, "AP-0001", "승인", "영업지원팀"))
        for c in s.q("SELECT rebate_id, status FROM claim"):
            last = s.one("SELECT after FROM audit_log WHERE target_id=? AND action IN ('상태 변경','원본 적재') "
                         "ORDER BY log_id DESC LIMIT 1", (c["rebate_id"],))
            self.assertEqual(last["after"], c["status"])

    def test_disallowed_transition_raises(self):
        s = build()
        with self.assertRaises(StoreError):
            s.set_claim_status("RB-00001", ClaimStatus.승인대기, "시스템", "테스트")  # 지급완료 → 승인대기 금지


class TestScenarioS1(unittest.TestCase):
    """S1: 정상 일괄 승인 + G-01 영업임원 조건부 승인 + 채권관리팀 보류 확인 → 지급예정 → 은행회신 (12/07 B+: 상계 협의 대신)."""

    @classmethod
    def setUpClass(cls):
        cls.events = [
            decide(2, "AP-0001", "승인", "영업지원팀"),
            decide(3, "AP-0002", "승인", "영업지원팀"),
            submit(4, note="G-01 합산 확인, 영업임원 결재 필요"),
            decide(5, "AP-0003", "조건부 승인", "영업임원", condition="소명 회신 제출", note="합산 확인"),
            decide(6, "CO-0001", "확인", "채권관리팀", note="보류 대상 확인"),
        ]
        cls.s = build(*cls.events)

    def test_normal_batch_paid_ready_after_one_decision(self):
        self.assertTrue(all(status(self.s, r) == ClaimStatus.지급예정 for r in NORMAL_19))

    def test_conditional_approval_waits_for_condition(self):
        self.assertEqual(self.s.work("CD-0001")["parent_work_id"], "AP-0003")
        self.assertTrue(all(status(self.s, r) == ClaimStatus.조건이행대기 for r in G01_JUN))

    def test_condition_met_then_all_40_ready_and_bank(self):
        s = build(*self.events, decide(7, "CD-0001", "이행", "영업지원팀", note="협의 완료"),
                  ev(8, "은행회신", {"rebate_ids": "RB-00054", "result": "성공"}),
                  ev(9, "은행회신", {"rebate_ids": "RB-00042", "result": "실패"}))
        self.assertEqual(status(s, "RB-00054"), ClaimStatus.지급완료)
        self.assertEqual(status(s, "RB-00042"), ClaimStatus.소명대기)  # 지급실패 → 계좌 확인 소명
        ready = s.one("SELECT COUNT(*) n FROM claim WHERE orig_status='미지급' AND status='지급예정'")["n"]
        self.assertEqual(ready, 38)
        self.assertEqual(s.one("SELECT COUNT(*) n FROM payment")["n"], 2)

    def test_hold_check_does_not_block_payment(self):
        """12/07 B+: 보류 확인이 열려 있어도 승인이 끝나면 지급예정 (보류는 이체 때 자동 차감)."""
        s = build(decide(2, "AP-0001", "승인", "영업지원팀"))
        self.assertEqual(s.work("CO-0001")["status"], WorkStatus.열림)
        self.assertTrue(all(status(s, r) == ClaimStatus.지급예정 for r in NORMAL_19))

    def test_condition_not_met_requires_reapproval(self):
        """R10: 조건 미이행이면 지급예정으로 가지 않고 새 승인 작업이 생긴다."""
        s = build(*self.events, decide(7, "CD-0001", "미이행", "영업지원팀", note="협의 불발"))
        self.assertTrue(all(status(s, r) == ClaimStatus.승인대기 for r in G01_JUN))
        new = s.one("SELECT * FROM work_item WHERE kind='승인' AND status='열림'")
        self.assertEqual((new["assignee"], s.detail(new["work_id"])["결재자"]), ("영업지원팀", "영업임원"))
        self.assertIn("재승인", new["title"])


class TestScenarioS2(unittest.TestCase):
    """S2: G-01 승인 전 D-037 계좌 정정 → R9 보류 + 소명 요청 1건 → 인정 → 재판정·재승인."""

    @classmethod
    def setUpClass(cls):
        cls.s = build(S2_CORRECT)

    def test_hold_and_single_inquiry(self):
        s = self.s
        self.assertEqual(status(s, "RB-00180"), ClaimStatus.소명대기)
        iq = s.q("SELECT * FROM work_item WHERE kind='소명요청'")
        self.assertEqual(len(iq), 1)  # 이미 알던 입금계좌 정황으로 소명을 또 만들지 않는다
        self.assertEqual(lines(s, "AP-0003"), ["RB-00054", "RB-00120"])  # 소명 중인 건만 빠짐
        e = s.claim_eval("RB-00180")
        self.assertEqual(e["group_members"], "D-011, D-024, D-037")
        self.assertEqual(e["required_approver"], "영업임원")

    def test_cannot_pass_claim_under_inquiry(self):
        with self.assertRaises(WorkflowError):  # 소명 중인 건은 상신 단계부터 통과 불가
            build(S2_CORRECT, submit(11, items="RB-00180=통과;*=통과"))

    def test_reason_confirmed_keeps_group_and_rejoins_same_approval(self):
        """G8 C안 ①: 변경 사유 확인(인정) → 보류만 해제, G-01 합산 유지, 결정 전인 AP-0003에 다시 들어감."""
        s = build(S2_CORRECT, decide(11, "IQ-0001", "인정", "영업지원팀", note="거래 은행 변경 확인"))
        self.assertEqual(s.work("AP-0003")["status"], WorkStatus.열림)
        self.assertEqual(lines(s, "AP-0003"), G01_JUN)  # 새 결재 없이 같은 결재로
        e = s.claim_eval("RB-00180")
        self.assertEqual((e["group_members"], e["group_sum"], e["required_approver"]),
                         ("D-011, D-024, D-037", 3_888_097, "영업임원"))
        self.assertEqual(status(s, "RB-00180"), ClaimStatus.승인대기)  # 12/07 B+: 채권 협의로 막지 않음
        self.assertEqual(s.one("SELECT COUNT(*) n FROM work_item WHERE kind='승인'")["n"], 2)  # 예외 묶음 없음 (AP-0002 빈 번호)

    def test_relation_release_needs_exec(self):
        """G8 C안 ③: 관계 단절 주장은 영업임원에게 상신. 영업지원팀은 해소를 확정할 수 없다(T22)."""
        up = decide(11, "IQ-0001", "관계 해소 상신", "영업지원팀", note="6월 양도, 대표자 변경 등기 제출")
        s = build(S2_CORRECT, up)
        es = s.one("SELECT * FROM work_item WHERE kind='에스컬레이션'")
        self.assertEqual((es["assignee"], es["parent_work_id"]), ("영업임원", "IQ-0001"))
        self.assertEqual(status(s, "RB-00180"), ClaimStatus.소명대기)
        with self.assertRaises(WorkflowError):  # 영업지원팀이 해소 확정 불가
            build(S2_CORRECT, up, decide(12, es["work_id"], "관계 해소 확인", "영업지원팀", note="x"))
        with self.assertRaises(WorkflowError):  # 사유 필수
            build(S2_CORRECT, up, decide(12, es["work_id"], "관계 해소 확인", "영업임원"))

    def test_relation_release_confirmed_leaves_group(self):
        up = decide(11, "IQ-0001", "관계 해소 상신", "영업지원팀", note="양도 주장")
        s = build(S2_CORRECT, up, decide(12, "ES-0001", "관계 해소 확인", "영업임원", note="등기 확인"))
        self.assertEqual(s.work("AP-0003")["status"], WorkStatus.취소)
        self.assertEqual(s.claim_eval("RB-00180")["group_members"], "D-037")
        self.assertEqual(s.claim_eval("RB-00054")["group_sum"], 2_562_561)
        # 12/07: 예외 묶음 AP-0002가 없어져, 입금계좌 정황이 남은 RB-00180은 새 영업지원팀 예외 재승인으로 (연체만으론 예외 아님)
        ex = s.one("SELECT * FROM work_item WHERE kind='승인' AND status='열림' AND title LIKE '%영업지원팀 예외%'")
        self.assertEqual(lines(s, ex["work_id"]), ["RB-00180"])
        g = s.one("SELECT * FROM work_item WHERE kind='승인' AND status='열림' AND work_id > 'AP-0003' AND title LIKE 'G-01%'")
        self.assertEqual((lines(s, g["work_id"]), g["assignee"], s.detail(g["work_id"])["결재자"]),
                         (["RB-00054", "RB-00120"], "영업지원팀", "영업임원"))  # 다시 상신부터

    def test_relation_release_rejected_keeps_group(self):
        up = decide(11, "IQ-0001", "관계 해소 상신", "영업지원팀", note="양도 주장")
        s = build(S2_CORRECT, up, decide(12, "ES-0001", "관계 해소 불인정", "영업임원", note="대표자 동일"))
        self.assertEqual(s.claim_eval("RB-00180")["required_approver"], "영업임원")
        self.assertEqual(lines(s, "AP-0003"), G01_JUN)

    def test_inquiry_rejected_keeps_hold(self):
        """② 불인정: 결재(AP-0003)로 돌아가고 R9 보류는 남는다. G40(11/22): 상신은 되지만(영업임원이 정함)
        영업임원은 일반 승인 불가 — 반려 또는 '회사 직접 확인' 조건부 승인만 (자세한 시험은 test_disallowed.py)."""
        no = decide(11, "IQ-0001", "불인정", "영업지원팀", note="증빙 없음")
        s = build(S2_CORRECT, no)
        self.assertEqual(lines(s, "AP-0003"), G01_JUN)
        with self.assertRaises(WorkflowError):  # 영업임원 일반 승인은 막힘
            build(S2_CORRECT, no, submit(12), decide(13, "AP-0003", "승인", "영업임원", note="확인함",
                                                     checked=";".join(f["id"] for f in s.detail("AP-0003")["사실 확인"])))
        s2 = build(S2_CORRECT, no, submit(12, items="RB-00180=반려;*=통과", note="정정 사유 미확인"))
        self.assertEqual(status(s2, "RB-00180"), ClaimStatus.반려)

    def test_release_only_for_r9_inquiry(self):
        """관계 해소 상신은 정보변경(R9) 소명에만. 2개 이상 일치하는 관계는 소명으로 풀 수 없다(J3)."""
        hold = submit(2, items="RB-00120=보류;*=통과", note="D-024 증빙 없음")
        with self.assertRaises(WorkflowError):
            build(hold, decide(3, "IQ-0001", "관계 해소 상신", "영업지원팀", note="별도 법인"))

    def test_correction_after_approval_invalidates_old_approval(self):
        """승인 뒤 정정: 낡은 승인으로는 지급예정이 될 수 없다 (P5 ③)."""
        ok = [submit(2), decide(3, "AP-0003", "승인", "영업임원", note="연체는 이체 때 보류")]
        s = build(*ok)
        self.assertEqual(status(s, "RB-00180"), ClaimStatus.지급예정)
        s2 = build(*ok, S2_CORRECT)
        self.assertEqual(status(s2, "RB-00180"), ClaimStatus.소명대기)
        self.assertEqual(status(s2, "RB-00054"), ClaimStatus.지급예정)  # 판정이 안 바뀐 건은 유지


class TestC19GroupApproval(unittest.TestCase):
    """C19 G-01 그룹 결재 (AI위임방안 §4.11): 상신 의견 G32, 사실 확인, AI와 다르면 사유, 조건 목록 G34, AI 원본 보존."""

    def test_risk_and_checks_listed(self):
        s = build()
        d = s.detail("AP-0003")
        self.assertEqual(d["위험 조건"], ["과거 권한 미달 이력", "입금계좌 정황"])
        self.assertEqual([f["id"] for f in d["사실 확인"]], ["F1", "F2", "F3", "F4"])
        self.assertIn("3,888,097원", d["사실 확인"][0]["text"])
        self.assertNotIn("위험 조건", s.detail("AP-0001"))  # 전결 묶음에는 없음

    def test_submit_judgment_optional(self):
        """11/23: 위험 조건 건도 영업지원팀 직접 판단은 선택이다(G32 30자 필수 폐지). 위험 조건은 상신 기록에 남는다."""
        for note in ("", "확인함"):
            with self.subTest(note=note):
                s = build(decide(2, "AP-0003", "상신", "영업지원팀", note=note))
                self.assertEqual(s.work("AP-0003")["assignee"], "영업임원")
                self.assertEqual(s.detail("AP-0003")["상신"]["판단"], note)
        s = build(decide(2, "AP-0003", "상신", "영업지원팀", note=JUDGE))
        d = s.detail("AP-0003")["상신"]
        self.assertIsNone(d["의견"])
        self.assertEqual(d["판단"], JUDGE)
        self.assertIn("과거 권한 미달 이력", d["위험 조건"])

    def test_exec_must_confirm_facts(self):
        for checked in ("", "F1;F2;F3", "F1;F2;F3;F4;F9"):
            with self.subTest(checked=checked):
                with self.assertRaises(WorkflowError):
                    build(submit(2), decide(3, "AP-0003", "조건부 승인", "영업임원", condition="소명 회신 제출",
                                            note="x", checked=checked))

    def test_differs_from_ai_needs_reason_and_is_logged(self):
        with self.assertRaises(WorkflowError):  # 규칙 추천 = 조건부승인, 결정 = 승인, 사유 없음
            build(submit(2), decide(3, "AP-0003", "승인", "영업임원"))
        s = build(submit(2), decide(3, "AP-0003", "승인", "영업임원", note="채권 협의로 충분"))
        log = s.one("SELECT * FROM audit_log WHERE action='C19 결재 기록'")
        self.assertEqual(log["after"], "규칙 추천과 다름")
        s2 = build(submit(2), decide(3, "AP-0003", "조건부 승인", "영업임원", condition="소명 회신 제출"))
        self.assertEqual(s2.one("SELECT after FROM audit_log WHERE action='C19 결재 기록'")["after"], "규칙 추천과 같음")

    def test_condition_list(self):
        for cond in ("채권관리팀 협의 완료 후 지급", "기타: 거래 확인서", "적당히 확인"):
            with self.subTest(cond=cond):
                with self.assertRaises(WorkflowError):
                    build(submit(2), decide(3, "AP-0003", "조건부 승인", "영업임원", condition=cond))
        s = build(submit(2), decide(3, "AP-0003", "조건부 승인", "영업임원",
                                    condition="소명 회신 제출; 기타: 거래 확인서 / 충족 기준: 대표 서명 원본"))
        self.assertEqual(s.work("AP-0003")["decision"], "조건부 승인")

    def test_brief_refreshed_when_lines_change(self):
        """정정으로 RB-00180이 결재에서 빠지면 브리핑을 다시 만든다(이전 것은 남음)."""
        s = build(submit(2), S2_CORRECT)
        rows = s.q("SELECT * FROM ai_review WHERE work_id='AP-0003' ORDER BY ai_id")
        self.assertEqual(len(rows), 2)
        import json as _j
        f = _j.loads(rows[-1]["facts_json"])
        self.assertEqual(([c["rebate_id"] for c in f["claims"]], f["total"]), (["RB-00054", "RB-00120"], 2_562_561))
        self.assertEqual(f["groups"][0]["group_sum"], 3_888_097)  # 합산은 그대로(R9)

    def test_events_before_rule_still_replay(self):
        """C19 도입 전 사건(의견·사실 확인 칸 없음)은 당시 규칙으로 다시 적용되고 표시가 남는다. 사건은 고칠 수 없다."""
        old = ev(2, "작업결정", {"work_id": "AP-0003", "decision": "상신", "decided_by": "영업지원팀"})
        s = build(old, S2_CORRECT)
        self.assertEqual(s.work("AP-0003")["assignee"], "영업임원")
        self.assertTrue(s.one("SELECT 1 FROM audit_log WHERE action='C19 도입 전 기록'"))
        s = build(decide(2, "AP-0003", "상신", "영업지원팀", note="확인함"))  # 새 사건은 '도입 전' 표시가 붙지 않는다
        self.assertFalse(s.one("SELECT 1 FROM audit_log WHERE action='C19 도입 전 기록'"))

    def test_ai_original_cannot_change(self):
        s = build()
        with self.assertRaises(sqlite3.DatabaseError):
            s.x("UPDATE ai_review SET recommendation='승인' WHERE ai_id='AI-0003'")
        with self.assertRaises(sqlite3.DatabaseError):
            s.x("DELETE FROM ai_review WHERE ai_id='AI-0003'")


class TestHoldAndControls(unittest.TestCase):
    def test_item_hold_creates_inquiry_then_reapproval(self):
        hold = [submit(2), decide(3, "AP-0003", "승인", "영업임원", items="RB-00120=보류;*=통과", note="D-024 증빙 없음")]
        s = build(*hold)
        self.assertEqual(status(s, "RB-00120"), ClaimStatus.소명대기)
        iq = s.one("SELECT * FROM work_item WHERE kind='소명요청'")
        self.assertEqual(iq["parent_work_id"], "AP-0003")
        s2 = build(*hold, decide(4, iq["work_id"], "인정", "영업지원팀", note="증빙 확인"))
        new = s2.one("SELECT * FROM work_item WHERE kind='승인' AND status='열림' AND work_id > 'AP-0003'")
        self.assertEqual(lines(s2, new["work_id"]), ["RB-00120"])
        # 소명 후에도 합산 유지 → 최종 결재자는 영업임원. 11/30: 영업지원팀 소명 인정이 상신을 갈음 → 바로 영업임원
        d2 = s2.detail(new["work_id"])
        self.assertEqual((new["assignee"], d2["결재자"], d2["단계"]), ("영업임원", "영업임원", "승인"))
        self.assertEqual(d2["상신"]["소명 인정"], [iq["work_id"]])
        self.assertTrue(s2.one("SELECT 1 FROM audit_log WHERE action='상신 갈음(소명 인정)'"))
        # 예전 방식 상신이 들어와도 오류 없이 기록만 (이전 시연 입력과 호환)
        s3 = build(*hold, decide(4, iq["work_id"], "인정", "영업지원팀", note="증빙 확인"),
                   decide(5, new["work_id"], "상신", "영업지원팀", note="재상신"))
        self.assertTrue(s3.one("SELECT 1 FROM audit_log WHERE action LIKE '상신 생략%'"))

    def test_reject_item_cancels_other_lines(self):
        s = build(submit(2), decide(3, "AP-0003", "승인", "영업임원", items="RB-00120=반려;*=통과", note="증빙 없음"))
        self.assertEqual(status(s, "RB-00120"), ClaimStatus.반려)
        self.assertNotIn("RB-00120", lines(s, "CO-0001"))  # 반려 건은 채권 묶음에서 빠짐

    def test_wrong_role_rejected(self):
        with self.assertRaises(WorkflowError):  # 영업지원팀은 한도 초과 건을 승인할 수 없다 (상신만)
            build(decide(2, "AP-0003", "승인", "영업지원팀"))
        with self.assertRaises(WorkflowError):  # 상신 전에는 영업임원 담당이 아니다
            build(decide(2, "AP-0003", "승인", "영업임원"))
        with self.assertRaises(WorkflowError):  # 상신 뒤에는 영업지원팀이 결정할 수 없다
            build(submit(2), decide(3, "AP-0003", "승인", "영업지원팀"))

    def test_submit_hands_same_work_to_exec(self):
        """C12: 상신하면 같은 결재 작업의 담당이 영업임원으로 바뀌고(결재 이력 한 줄), 새 기한 3영업일."""
        s = build(submit(2, note="합산 3,888,097원 확인"))
        w = s.work("AP-0003")
        self.assertEqual((w["assignee"], w["status"], w["decision"]), ("영업임원", "열림", None))
        self.assertEqual(w["due_date"], "2026-07-06")
        d = s.detail("AP-0003")
        self.assertEqual((d["단계"], d["상신자"]), ("승인", "영업지원팀"))
        log = s.one("SELECT * FROM audit_log WHERE target_id='AP-0003' AND action='담당 변경'")
        self.assertEqual((log["before"], log["after"]), ("영업지원팀", "영업임원"))
        self.assertTrue(all(status(s, r) != ClaimStatus.지급예정 for r in G01_JUN))  # 상신은 승인이 아님

    def test_submit_with_item_hold(self):
        """상신 단계 건별 보류: 그 건은 결재에서 빠지고 소명 요청, 나머지만 영업임원에게."""
        s = build(submit(2, items="RB-00120=보류;*=통과", note="D-024 입금 계좌 확인 필요"))
        self.assertEqual(lines(s, "AP-0003"), ["RB-00054", "RB-00180"])
        self.assertEqual(status(s, "RB-00120"), ClaimStatus.소명대기)
        self.assertEqual(s.work("AP-0003")["assignee"], "영업임원")

    def test_p6_checks(self):
        for pre, d in ((submit(2), decide(3, "AP-0003", "승인", "영업임원", items="RB-00120=보류;*=통과")),  # ③ 사유
                       (submit(2), decide(3, "AP-0003", "조건부 승인", "영업임원")),  # ④ 조건
                       (submit(2), decide(3, "AP-0003", "반려", "영업임원", items="RB-00120=반려;*=통과", note="x")),  # ②
                       (submit(2), decide(3, "AP-0003", "승인", "영업임원", items="RB-00120=보류", note="x")),  # ① 누락
                       (None, submit(2, items="*=보류", note="x")),  # 상신에도 통과 1건 이상
                       (None, decide(2, "AP-0003", "인정", "영업지원팀", note="x")),  # 종류에 맞지 않는 결정
                       (None, decide(2, "CO-0001", "상계 후 지급", "채권관리팀", items="RB-00054=반려;*=통과", note="x"))):
            with self.subTest(d.payload):
                with self.assertRaises(WorkflowError):
                    build(*([pre] if pre else []), d)

    def test_event_order_and_business_day(self):
        with self.assertRaises(WorkflowError):  # 오늘이 아닌 접수일
            build(decide(1, "AP-0001", "승인", "영업지원팀", received=date(2026, 7, 2)))
        with self.assertRaises(WorkflowError):  # 날짜진행 뒤에 이른 접수일 사건을 추가 → 끼워 넣기 거부 (P2 ②)
            build(ev(1, "날짜진행", {}, received=date(2026, 7, 3)), decide(2, "AP-0001", "승인", "영업지원팀"))
        with self.assertRaises(WorkflowError):  # 같은 날 번호가 거꾸로
            build(decide(3, "AP-0001", "승인", "영업지원팀"), decide(2, "AP-0002", "승인", "영업지원팀"))

    def test_overdue_escalates_and_keeps_hold(self):
        """기한경과도 열린 작업이다: 지급예정으로 가지 않고 에스컬레이션 작업이 생긴다 (P5 ⑤)."""
        s = build(ev(1, "날짜진행", {}, received=date(2026, 7, 9)))
        self.assertEqual(s.work("AP-0001")["status"], WorkStatus.기한경과)
        es = s.one("SELECT * FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='AP-0001'")
        self.assertEqual(es["assignee"], "영업임원")
        self.assertTrue(all(status(s, r) == ClaimStatus.승인대기 for r in NORMAL_19))

    def test_business_days(self):
        self.assertEqual(workflow.add_bdays(date(2026, 7, 1), 5), date(2026, 7, 8))  # 수 → 다음 주 수
        self.assertEqual(workflow.add_bdays(date(2026, 7, 3), 1), date(2026, 7, 6))  # 금 → 월


if __name__ == "__main__":
    unittest.main()
