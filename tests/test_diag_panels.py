"""진단 판 7개 (w07/diag_panels.py) — 사용자 12/08: 주제별 판, 생산 내용 없음, 취급 제품만."""
import json
import unittest

from tests.test_diag_agent import _ready
from w07 import diag_agent as da, diag_panels as dp


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class PanelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ps = dp.panels()

    def test_seven_panels_in_user_order(self):
        self.assertEqual([p["제목"] for p in self.ps],
                         ["대리점 특성", "매출 추이", "장려금 지급 후 공헌이익", "대리점 vs 직거래", "장려금 대상 vs 비대상",
                          "지급률별 실적 성장", "취급 제품 구성 · 환율 위험"])
        for p in self.ps:
            self.assertTrue(p["표"]["행"] and p["핵심"] and p["근거"] and p["주의"], p["제목"])
            for r in p["표"]["행"]:
                self.assertEqual(len(r), len(p["표"]["열"]), p["제목"])

    def test_no_production_or_control_content(self):
        text = json.dumps(self.ps, ensure_ascii=False)
        for w in ("가동률", "클레임", "생산 여유", "승인자", "계좌", "관련자"):
            self.assertNotIn(w, text)
        self.assertNotIn("T5-5", [q["code"] for q in da.config()["questions"]])
        self.assertNotRegex(text, r"D-\d{3}")                    # 대리점별 값 안 보임

    def test_carried_products_only(self):
        rows = self.ps[6]["표"]["행"]
        self.assertEqual([r[0] for r in rows], list(da.carried()))
        self.assertEqual(rows[0][5], "USD")

    def test_contribution_ties_to_policy(self):
        """G-01을 빼서 경영진 화면 수치와 다르다는 것을 주의에 밝힘."""
        p = self.ps[2]
        self.assertTrue(any("G-01" in w for w in p["주의"]))
        self.assertTrue(any("판관비" in w for w in p["주의"]))

    def test_blind_strips_grades_and_readings(self):
        b = dp.blind(self.ps)
        text = json.dumps(b, ensure_ascii=False)
        self.assertNotIn("핵심", b[0])
        for g in ("확정", "가설", "판단 보류"):
            self.assertNotIn(f'"등급": "{g}"', text)


if __name__ == "__main__":
    unittest.main()
