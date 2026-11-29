"""11/29 부서 신호 종합이 채권 카드 사실을 참고 줄로 받는지 (판단은 그대로 AI·바닥선)."""
import json
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from tests.test_workflow import build  # noqa: E402
from w07 import signals  # noqa: E402


class CardLines(unittest.TestCase):
    def test_plain_card_is_reference_only(self):
        ref = {"연체율%": 100, "장기연체율%": 40, "신규 연체": {"6월 새로 90일 초과": 0, "30일 안에 90일 초과 예정": 0},
               "예외": [{"종류": "잔액 과대 가능", "사실": "입금이 더 많음"}]}
        lines = signals.card_lines("D-037", ref)
        self.assertEqual(len(lines), 2)
        self.assertFalse(any(n for _, n in lines))  # 지표·완화 예외는 참고만

    def test_broken_plan_and_hold_are_notable(self):
        ref = {"연체율%": 50, "장기연체율%": 50, "신규 연체": {},
               "예외": [{"종류": "회수 계획 미이행", "사실": "회수 계획 100원 중 입금 0원"}],
               "검토 결과": {"결과": "보류 · 확인 대기 (CO-0002)", "설명": "입금 확인 중"}}
        lines = dict(signals.card_lines("D-001", ref))
        self.assertTrue(any(n for t, n in lines.items() if "예외" in t))
        self.assertTrue(any(n for t, n in lines.items() if "검토 결과" in t))

    def test_none(self):
        self.assertEqual(signals.card_lines("D-001", None), [])


class InSignalFacts(unittest.TestCase):
    def test_group_unit_has_card_lines(self):
        s = build()
        r = s.one("SELECT facts_json FROM ai_signal WHERE work_id='AP-0003' ORDER BY signal_id DESC LIMIT 1")
        texts = [l["text"] for u in json.loads(r["facts_json"])["단위"] for l in u["cards"].get("채권관리팀", [])]
        self.assertTrue(any("채권 카드: 연체율" in t for t in texts))
        self.assertTrue(any("D-024 채권 카드 예외" in t for t in texts))


class PointsSeeSignals(unittest.TestCase):
    """11/29 AI 확인할 점·최종 추천 재료에 부서 신호(눈에 띄는 줄)가 들어간다."""
    def test_hist_has_dept_signals(self):
        s = build()
        r = s.one("SELECT facts_json FROM ai_finding WHERE work_id='AP-0003' ORDER BY finding_id DESC LIMIT 1")
        dept = json.loads(r["facts_json"]).get("부서 신호", [])
        texts = [t for u in dept for t in u["사실"]]
        self.assertTrue(any(t.startswith("내부통제: 1~5월 영업지원팀 전결") for t in texts))
        self.assertTrue(any("한도 바로 아래" in t for t in texts))


class SplitNew(unittest.TestCase):
    """11/29 결재 화면: 판정·AI와 같은 줄은 접고, 다른 부서만 아는 사실만 '새로 알게 된 것'."""
    U = {"cards": {"마스터관리": [{"text": "관련자 연결 D-011·D-024 대표자", "notable": True},
                                   {"text": "D-018 2026-06-25 정산계좌 변경", "notable": True}],
                   "채권관리팀": [{"text": "D-013 미회수 100원 · 최대 연체 72일", "notable": True},
                                 {"text": "D-001 채권 카드: 연체율 10%", "notable": False}],
                   "영업지원팀": [{"text": "D-011 한도 바로 아래(150만~200만원) 3개월 (01·04·05월)", "notable": True}]}}

    def test_rule_and_ai_lines_are_same(self):
        new, same = signals.split_new(self.U, {"D-018": {"마스터 변경"}}, {"D-013"})
        self.assertEqual({l["text"][:5] for l in same}, {"관련자 연", "D-018", "D-013"})
        self.assertEqual([l["dept"] for l in new], ["영업지원팀"])

    def test_without_ai_point_line_is_new(self):
        new, _ = signals.split_new(self.U, {}, set())
        self.assertEqual(len(new), 3)  # 마스터 변경 · 미회수 · 한도 근접 (관련자 연결은 규칙 판정에 있음)


if __name__ == "__main__":
    unittest.main()
