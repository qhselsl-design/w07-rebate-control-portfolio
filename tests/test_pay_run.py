"""G43 지급 회차 연동 시험 (11/23 구현, 숫자는 임시).

소명 기한 = 5영업일과 '맞출 지급 회차의 마감' 중 빠른 날.
- 회차 시작 = 매월 4일(주말이면 다음 영업일), 마감 = 시작 2영업일 전
- 마감까지 2영업일도 안 남은 회차는 이미 놓친 것으로 보고 다음 회차 기준 (최소 회신 기간)
- 기한을 연장해 마감을 넘기면 다음 회차로 이월 기록
실행: python -m unittest discover -s tests -t .
"""
import unittest
from datetime import date

from tests.test_workflow import S2_CORRECT, build, decide, ev
from w07 import report
from w07.workflow import inquiry_due, pay_run

D = date


class TestRule(unittest.TestCase):
    def test_pay_run_weekend(self):
        self.assertEqual(pay_run(2026, 7), (D(2026, 7, 6), D(2026, 7, 2)))  # 7/4(토) → 7/6(월)
        self.assertEqual(pay_run(2026, 8), (D(2026, 8, 4), D(2026, 7, 31)))

    def test_due_by_request_date(self):
        cases = {  # 요청일: (기한, 회차 시작)
            D(2026, 7, 1): (D(2026, 7, 8), D(2026, 8, 4)),    # 7월 마감 7/2까지 1영업일 → 8월 기준, 5영업일
            D(2026, 7, 27): (D(2026, 7, 31), D(2026, 8, 4)),  # 월말: 8월 마감이 더 빨라 기한을 당김
            D(2026, 7, 29): (D(2026, 7, 31), D(2026, 8, 4)),  # 2영업일 남음 → 8월 노림
            D(2026, 7, 30): (D(2026, 8, 6), D(2026, 9, 4)),   # 1영업일 → 9월 기준
        }
        for asked, (due, run) in cases.items():
            got = inquiry_due(asked)
            self.assertEqual((got[0], got[1]), (due, run), asked)


class TestInquiry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build(S2_CORRECT)

    def test_recorded_on_inquiry(self):
        w, d = self.s.work("IQ-0001"), self.s.detail("IQ-0001")
        self.assertEqual(w["due_date"], "2026-07-08")  # 시연 기본 숫자는 그대로
        self.assertEqual((d["지급 회차"], d["회차 마감"]), ("2026-08-04", "2026-07-31"))

    def test_letter_says_run_without_forbidden_words(self):
        text = report.inquiry_letter(self.s, "IQ-0001")
        self.assertIn("2026년 8월 지급 회차(8월 4일)", text)
        self.assertEqual(report.letter_hits(text), [])

    def test_month_end_request_is_shortened(self):
        late = ev(10, "마스터정정", S2_CORRECT.payload, received=D(2026, 7, 27), occurred=D(2026, 6, 15),
                  effective=D(2026, 6, 20))
        s = build(ev(1, "날짜진행", {}, received=D(2026, 7, 27)), late)
        iq = s.one("SELECT * FROM work_item WHERE kind='소명요청' ORDER BY work_id DESC LIMIT 1")
        self.assertEqual(iq["due_date"], "2026-07-31")  # 5영업일(8/3)보다 8월 회차 마감이 빠름

    def test_post_review_only_inquiry_has_no_run(self):
        from tests.test_pr3_review import PR_UP
        s = build(PR_UP)
        iq = s.detail("PR-0001")["관계 확인"][-1]
        self.assertNotIn("지급 회차", s.detail(iq))  # 이미 지급된 1~5월 건 확인이라 회차와 무관
        self.assertEqual(s.work(iq)["due_date"], "2026-07-08")


class TestExtend(unittest.TestCase):
    def _extend(self, to):
        jul10 = D(2026, 7, 10)
        evs = [S2_CORRECT, ev(1, "날짜진행", {}, received=jul10)]
        s = build(*evs)
        es = s.one("SELECT * FROM work_item WHERE kind='에스컬레이션' AND parent_work_id='IQ-0001'")
        e = decide(2, es["work_id"], "확인", es["assignee"], note="연장", received=jul10)
        e.payload["extend_to"] = to
        return build(*evs, e)

    def test_within_cutoff_keeps_run(self):
        s = self._extend("2026-07-20")
        self.assertEqual(s.detail("IQ-0001")["지급 회차"], "2026-08-04")
        self.assertFalse(s.one("SELECT 1 FROM audit_log WHERE action='지급 회차 이월'"))

    def test_past_cutoff_carries_over(self):
        s = self._extend("2026-08-05")
        d = s.detail("IQ-0001")
        self.assertEqual((d["지급 회차"], d["회차 마감"]), ("2026-09-04", "2026-09-02"))
        self.assertTrue(s.one("SELECT 1 FROM audit_log WHERE action='지급 회차 이월'"))


if __name__ == "__main__":
    unittest.main()
