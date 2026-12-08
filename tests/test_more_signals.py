"""11/27 추가 신호: 영업 칸(한도 근접도 · 그룹 장려율, 주문 0 참고는 11/28 제외) · 채권 카드(월별 신규 연체 · 그룹 대리점별 구성).
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_workflow import build


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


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

    def test_no_order_signal(self):  # 11/28 제외: 출하 0건·W05 자료·환경마다 결과가 달라짐
        # 12/07 정산 지표: 2년 주문(반기 평균)÷실적 비율 줄은 들어옴 (월 단위 대조는 하지 않음, 지표 문서 §4-1)
        self.assertNotIn("주문 0", self.text())
        self.assertTrue(all("2년 주문(반기 평균)" in l["text"] for l in self.sales if "주문" in l["text"]))

    def test_card_new_overdue_and_members(self):
        self.assertEqual(set(self.card["신규 연체"]), {"6월 새로 90일 초과", "30일 안에 90일 초과 예정"})
        self.assertEqual([m["대리점"] for m in self.card["대리점별"]], ["D-011", "D-024", "D-037"])
        self.assertEqual(sum(m["90일 초과"] for m in self.card["대리점별"]), self.card["90일 초과 잔액"])


if __name__ == "__main__":
    unittest.main()
