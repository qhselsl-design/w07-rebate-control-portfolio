"""G40 소명 불인정 → 원래 결재로 돌아가기 시험 (C17, 11/22 구현).

불인정은 반려가 아니다. 결과·사유를 붙여 원래 결재(G-01 = 영업임원)로 돌아가고 결재권자가 다시 정한다.
정보변경(R9) 건은 같은 서류를 또 받는 재보류(재소명)는 막고, 반려 또는 '회사 직접 확인' 조건부 승인만 허용한다
(두 번째 회신까지 서류가 달랐다면 같은 방식으로 다시 묻는 것은 의미가 없음 — 사용자 결정 11/22).
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_inquiry import HOLD, reply
from tests.test_workflow import S2_CORRECT, build, decide, status, submit
from w07 import config
from w07.enums import ClaimStatus
from w07.workflow import WorkflowError

NO = decide(11, "IQ-0001", "불인정", "영업지원팀", note="두 번째 회신도 계좌가 정정 값과 다름")
UP = submit(12)


def checked(s, wid="AP-0003"):
    return ";".join(f["id"] for f in s.detail(wid)["사실 확인"])


def exec_decide(seq, decision, s, **kw):
    return decide(seq, "AP-0003", decision, "영업임원", checked=checked(s), **kw)


class TestReturn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build(S2_CORRECT, NO)

    def test_result_attached_to_original_approval(self):
        d = self.s.detail("AP-0003")["불인정"]["RB-00180"]
        self.assertEqual((d["소명"], d["정보변경"]), ("IQ-0001", True))
        self.assertIn("계좌", d["사유"])
        self.assertTrue(self.s.one("SELECT 1 FROM audit_log WHERE action='소명 불인정 건 결재 복귀'"))

    def test_rule_box_and_fact_check(self):
        det = self.s.detail("AP-0003")
        self.assertIn("소명 불인정 건", det["위험 조건"])
        self.assertTrue(any("소명 불인정 RB-00180" in f["text"] for f in det["사실 확인"]))
        r = self.s.one("SELECT raw_json FROM ai_review WHERE work_id='AP-0003' ORDER BY ai_id DESC LIMIT 1")
        ans = json.loads(r["raw_json"])
        self.assertIn(config.DIRECT_CHECK, ans["conditions"])
        self.assertIn("정보변경 소명 불인정", ans["summary"])


class TestChoices(unittest.TestCase):
    def test_no_rehold(self):
        with self.assertRaises(WorkflowError):  # 상신 단계에서 다시 보류(재소명) 불가
            build(S2_CORRECT, NO, submit(12, items="RB-00180=보류;*=통과", note="다시 확인"))

    def test_submit_then_exec_choices(self):
        s = build(S2_CORRECT, NO, UP)
        with self.assertRaises(WorkflowError):  # 일반 승인 불가
            build(S2_CORRECT, NO, UP, exec_decide(13, "승인", s, note="확인함"))
        with self.assertRaises(WorkflowError):  # 조건부 승인이라도 회사 직접 확인 조건이 없으면 불가
            build(S2_CORRECT, NO, UP, exec_decide(13, "조건부 승인", s, condition="소명 회신 제출"))
        with self.assertRaises(WorkflowError):  # 영업임원 단계에서도 재보류 불가
            build(S2_CORRECT, NO, UP, exec_decide(13, "조건부 승인", s, condition=config.DIRECT_CHECK,
                                                  items="RB-00180=보류;*=통과", note="다시"))
        ok = build(S2_CORRECT, NO, UP, exec_decide(13, "조건부 승인", s, condition=config.DIRECT_CHECK))
        cd = ok.one("SELECT * FROM work_item WHERE kind='조건이행' AND parent_work_id='AP-0003'")
        self.assertEqual((cd["condition"], cd["assignee"]), (config.DIRECT_CHECK, "영업지원팀"))
        self.assertIn("RB-00180", [l["rebate_id"] for l in ok.active_lines(cd["work_id"])])
        rej = build(S2_CORRECT, NO, UP, exec_decide(13, "반려", s, note="두 번 다른 서류, 이번 회차 지급 안 함"))
        self.assertEqual(status(rej, "RB-00180"), ClaimStatus.반려)

    def test_other_inquiry_rejection_only_attaches(self):
        """정보변경이 아닌 불인정(건별 보류)은 결과만 붙고 결재권자가 자유롭게 정한다."""
        s = build(HOLD, reply(11, {"Q4": {"text": "실적 자료", "files": ["출하내역.pdf"]}}),
                  decide(12, "IQ-0001", "불인정", "영업지원팀", note="출하 내역이 실적과 다름"))
        d = s.detail("AP-0003")["불인정"]["RB-00120"]
        self.assertFalse(d["정보변경"])


if __name__ == "__main__":
    unittest.main()
