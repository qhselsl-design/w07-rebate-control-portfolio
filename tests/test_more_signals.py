"""11/27 추가 신호: 영업 칸(한도 근접도 · 그룹 장려율 · 주문 0 참고) · 채권 카드(월별 신규 연체 · 그룹 대리점별 구성).
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_workflow import build
from w07.loader import load_order_months


class TestMoreSignals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = build()
        g = json.loads(s.one("SELECT facts_json FROM ai_signal WHERE work_id='AP-0003' ORDER BY signal_id DESC")["facts_json"])
        cls.sales = [l for l in g["단위"][0]["cards"]["영업지원팀"]]
        cls.card = next(c for c in json.loads(s.one("SELECT facts_json FROM ai_arcard WHERE work_id='CO-0001' ORDER BY card_id DESC")
                                              ["facts_json"]) if c["단위"] == "G-01")

    def text(self):
        return " ".join(l["text"] for l in self.sales)

    def test_limit_proximity(self):  # Y2
        near = [l for l in self.sales if "한도 바로 아래" in l["text"]]
        self.assertTrue(any(l["text"].startswith("D-011") and l["notable"] for l in near))

    def test_group_rate_range(self):  # Y1
        self.assertIn("그룹 장려율 1~6월 15.6~17.4% (전체 중앙값 12.4%)", self.text())

    def test_zero_order_reference_only(self):  # Y3 (W05 자료, 참고)
        if not load_order_months():
            self.skipTest("주문 파일 없음 (저장소 사본에는 없음)")
        z = [l for l in self.sales if "주문 0건" in l["text"]]
        self.assertTrue(any(l["text"].startswith("D-037") and "01·02·03월" in l["text"] for l in z))
        self.assertFalse(any(l["notable"] for l in z))  # 판정·규칙 문장 겹침 계산에 쓰지 않음

    def test_card_new_overdue_and_members(self):
        self.assertEqual(set(self.card["신규 연체"]), {"6월 새로 90일 초과", "30일 안에 90일 초과 예정"})
        self.assertEqual([m["대리점"] for m in self.card["대리점별"]], ["D-011", "D-024", "D-037"])
        self.assertEqual(sum(m["90일 초과"] for m in self.card["대리점별"]), self.card["90일 초과 잔액"])


if __name__ == "__main__":
    unittest.main()
