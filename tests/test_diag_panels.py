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

    def test_panels_in_user_order(self):
        self.assertEqual([p["제목"] for p in self.ps],
                         ["대리점 특성", "매출 추이", "장려금 지급 후 실질 공헌이익", "대리점 vs 직거래", "장려금 대상 vs 비대상",
                          "지급률별 실적 성장", "장려율 구간별 비교 (G-01을 따로 보는 이유)", "취급 제품 구성 · 환율 위험"])
        for p in self.ps:
            self.assertTrue(p["표"]["행"] and p["핵심"] and p["근거"] and p["주의"], p["제목"])
            for r in p["표"]["행"]:
                self.assertEqual(len(r), len(p["표"]["열"]), p["제목"])

    def test_no_production_or_control_content(self):
        text = json.dumps(self.ps, ensure_ascii=False)
        for w in ("가동률", "클레임", "생산 여유", "승인자", "계좌", "관련자"):
            self.assertNotIn(w, text)
        self.assertNotIn("T5-5", [q["code"] for q in da.config()["questions"]])
        self.assertNotRegex(json.dumps(self.ps, ensure_ascii=False), r"D-\d{3}")   # 대리점별 값은 어디에도 안 보임 (판 7도 구간)

    def test_carried_products_only(self):
        rows = self.ps[7]["표"]["행"]
        self.assertEqual([r[0] for r in rows[:3]], list(da.carried()))
        self.assertIn("달러", rows[0][3])
        self.assertIsNone(self.ps[7]["표3"])                     # 원가 분해 표는 뺌 (3차 블라인드: 너무 자세함)

    def test_contribution_ties_to_policy(self):
        """G-01을 빼서 경영진 화면 수치와 다르다는 것을 주의에 밝힘."""
        p = self.ps[2]
        self.assertTrue(any("G-01" in w for w in p["주의"]))
        self.assertTrue(any("판관비" in w for w in p["주의"]))

    def test_g01_shown_separately(self):
        """비교 묶음: 대상(G-01 제외) · G-01 · 비대상 · 직거래. G-01은 정황(M6) 표시."""
        self.assertEqual(self.ps[3]["표"]["열"], ["항목", "대상(G-01 제외)", "G-01", "비대상", "직거래"])
        self.assertIn("G-01", self.ps[4]["표"]["열"])
        for p in self.ps[:7]:
            self.assertTrue(any("소명 필요" in w for w in p["주의"]), p["제목"])

    def test_rate_bands_group_similar_rates(self):
        """판 7: 대리점별이 아니라 비슷한 장려율끼리 묶은 구간 (사용자 12/08). 3곳 미만 구간 없음, 빈 틈은 한 줄."""
        from w07 import diag_panels as dp
        rows = self.ps[6]["표"]["행"]
        self.assertEqual(sum(int(r[1]) for r in rows), 40)
        self.assertTrue(all(int(r[1]) >= 3 for r in rows if r[1] != "0"))
        self.assertEqual([r[2] for r in rows if "G-01" in r[2]], ["G-01"])   # G-01 3곳이 한 구간, 대상과 안 섞임
        g = next(r for r in rows if r[2] == "G-01")
        self.assertGreater(float(g[3]), 3)                                    # 나머지 평균에서 표준편차 3개 넘게
        self.assertEqual(rows[-1], g)
        self.assertEqual(sum(r[2] == "비어 있음" for r in rows), 1)
        b = dp.rate_bands({"a": .110, "b": .111, "c": .116, "d": .117, "e": .160})
        self.assertEqual([len(x["ids"]) for x in b], [4, 0, 1])     # 붙은 작은 구간은 합침, 빈 구간은 한 줄
        self.assertAlmostEqual(b[1]["hi"], .160)

    def test_real_contribution_with_opex_scenarios(self):
        """실질 공헌이익 (원본 정의 §1.4 구조): 단가 할인 반영, 판관비는 가정 4줄 + 손익 0이 되는 비율 (사용자 12/08)."""
        p = self.ps[2]
        self.assertIn("실질 공헌이익", p["제목"])
        self.assertTrue(any("실질 공헌이익 = 매출 − 매출원가 − 단가 할인 − 장려금" in w for w in p["주의"]))
        self.assertTrue(any("주문 비중" in c for c in p["표"]["열"]))       # 할인은 주문 비중 가중 (3차 블라인드)
        self.assertTrue(any("할인까지 반영하면" in k for k in p["핵심"]))
        sc = p["표2"]["행"]
        self.assertEqual([r[0][0] for r in sc[:4]], ["A", "B", "C", "D"])
        self.assertIn("손익이 0", sc[4][0])
        self.assertTrue(all(r[1] == sc[0][1] for r in sc[:4]))     # 직거래는 가정과 무관
        self.assertAlmostEqual(dp.opex_rate(), 0.14, places=4)
        self.assertIn("agency_opex", da.config()["field_questions"])
        self.assertEqual(self.ps[2]["표"]["행"][0][6], self.ps[4]["표"]["행"][5][1])   # 판 3·5 같은 값

    def test_same_gpm_across_panels(self):
        """블라인드 지적: 판 3과 판 5의 대상 매출총이익률이 같아야 한다."""
        self.assertEqual(self.ps[2]["표"]["행"][0][2], self.ps[4]["표"]["행"][4][1])

    def test_blind_strips_grades_and_readings(self):
        b = dp.blind(self.ps)
        text = json.dumps(b, ensure_ascii=False)
        self.assertNotIn("핵심", b[0])
        for g in ("확정", "가설", "판단 보류"):
            self.assertNotIn(f'"등급": "{g}"', text)
        self.assertNotIn("판정", json.dumps([p["표2"] for p in b if p["표2"]], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
