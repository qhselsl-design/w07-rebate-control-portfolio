"""독립 검사: 엔진과 다른 방법(tools/independent_check.py)으로 다시 계산한 결과가 엔진·사건 처리기와 같은지.

J13 S3 버그 대책 ② — 같은 함수로 재검사하면 같은 오답이 나오므로 계산 방법이 다른 코드와 대조한다.
결정목록 C2 B안(2026-11-18): 이 검사 + 사람의 표본 확인.
"""
import sys
import unittest
from pathlib import Path

from w07 import engine, workflow
from w07.loader import load_original

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import independent_check  # noqa: E402

FLAG_OF = {"관련자": engine.FLAG_RELATED, "영업임원": engine.FLAG_EXEC, "90일초과연체": engine.FLAG_AR,
           "입금계좌정황": engine.FLAG_DEPOSIT, "대상아님": engine.FLAG_INELIGIBLE}


class TestIndependentCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.indep = independent_check.classify()
        cls.ds = load_original()
        cls.engine = engine.evaluate(cls.ds)

    def test_same_flags_for_every_june_pending_claim(self):
        self.assertEqual(len(self.indep), 40)
        for rid, v in self.indep.items():
            with self.subTest(rid):
                c = self.engine.claim(rid)
                self.assertEqual(set(c.flags), {FLAG_OF[x] for x in v["reasons"]})
                self.assertEqual(c.group_sum, v["group_sum"])
                self.assertEqual(sorted(c.group_members), v["group"])

    def test_normal_batch_equals_independent_normal(self):
        """사건 처리기의 정상 일괄 승인 작업 = 독립 계산의 정상 건 (전체 대사)."""
        s = workflow.rebuild(":memory:", events=workflow.scenario_events(session_file=None), ds=self.ds)
        # 12/07 B+: 90일 초과 연체는 결재 예외 사유가 아님 (지급 때 30일 보류) → 그 사유만 있으면 정상 묶음
        normal = sorted(k for k, v in self.indep.items() if not set(v["reasons"]) - {"90일초과연체"})
        self.assertEqual([l["rebate_id"] for l in s.active_lines("AP-0001")], normal)
        exceptions = {k for k, v in self.indep.items() if set(v["reasons"]) - {"90일초과연체"}}
        routed = {l["rebate_id"] for w in ("AP-0003",) for l in s.active_lines(w)}
        self.assertEqual(routed, exceptions)


if __name__ == "__main__":
    unittest.main()
