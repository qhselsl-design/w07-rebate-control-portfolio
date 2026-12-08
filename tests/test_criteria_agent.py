"""지급기준 에이전트 (w07/criteria_agent.py) — 진단 카드로 C안 형식의 기준안을 내는지."""
import json
import unittest

from w07 import criteria_agent as ca, policy
from tests.test_diag_panels import _ready


class StatusTest(unittest.TestCase):
    def test_status_from_card_grades(self):
        self.assertEqual(ca.status_of(["가설", "확정", "판단 보류"]), "근거로 정함")
        self.assertEqual(ca.status_of(["가설", "판단 보류"]), "경영진 선택")
        self.assertEqual(ca.status_of(["판단 보류", "현업 질문"]), "자료 보완 후")

    def test_default_policy_unchanged(self):
        """계절 지수를 정책 값으로 뺐어도 C안 기본값(1.0897)과 결과는 그대로 (경영진 화면 숫자 보존)."""
        self.assertAlmostEqual(policy.Policy().season, policy.SEASON_Q1Q2)


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class AgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = ca.run()
        cls.rows = {z["key"]: z for z in cls.r["선택지"]}

    def test_seven_items_from_diagnosis(self):
        it = {i["항목"]: i for i in self.r["항목"]}
        self.assertEqual(list(it), ["대상 선정", "지급률 구간", "수익성 상한", "성장 조건", "제품 가중", "연체 보류", "판정 기간·주기"])
        self.assertEqual(it["대상 선정"]["상태"], "자료 보완 후")        # 근거가 모두 판단 보류·현업 질문
        self.assertEqual(it["성장 조건"]["상태"], "근거로 정함")         # T2-4 확정
        self.assertEqual(it["연체 보류"]["상태"], "경영진 선택")         # T6-1 가설
        self.assertEqual(it["제품 가중"]["상태"], "자료 보완 후")        # 근거 확정이나 적용 자료 없음
        self.assertIn("계절", it["성장 조건"]["C안과"])

    def test_no_control_content(self):
        text = json.dumps(self.r["항목"], ensure_ascii=False)
        for w in ("승인 한도", "관련자 그룹 판정", "계좌"):
            self.assertNotIn(w, text)
        self.assertNotRegex(json.dumps(ca.panels(self.r), ensure_ascii=False), r"D-\d{3}")

    def test_options_same_engine_as_c(self):
        """C안 원문 행은 경영진 화면 C 카드와 같은 숫자, ①은 기본율이 같고 계절 보정만 다름."""
        c_exec = next(x for x in policy.compare_options()["cards"] if x["key"] == "C")
        self.assertEqual(self.rows["C안"]["annual_saving"], c_exec["annual_saving"])
        self.assertAlmostEqual(self.rows["①"]["base_rate"], self.rows["C안"]["base_rate"])
        self.assertGreater(self.rows["①"]["bonus_n"], self.rows["C안"]["bonus_n"])
        self.assertTrue(self.rows["①"]["recommend"])

    def test_discount_options_equal_lower_share(self):
        """②·③은 할인 전 이익 기준으로 환산하면 몫을 낮춘 것 — 환산 몫이 55.7%보다 작고 차례로 엄격."""
        s = [self.rows[k]["equiv_share"] for k in ("①", "②", "③")]
        self.assertAlmostEqual(s[0], 0.557)
        self.assertTrue(s[0] > s[1] > s[2])
        self.assertGreater(self.rows["현행"]["total_benefit"], self.rows["현행"]["burden"])   # 할인까지 합치면 더 큼
        for z in self.r["선택지"]:
            self.assertAlmostEqual(z["breakeven_opex"] * self.r["입력"]["opex"], z["real_cm"])

    def test_report_and_screen(self):
        md = ca.report_md(self.r)
        for s in ("## 1. 기준 항목", "## 2. 기본율 선택지", "AI 추천", "경영진이 고를 숫자", "G-01"):
            self.assertIn(s, md)
        from w07 import diag_panels_html as H
        html = H.page(ca.panels(self.r))
        self.assertEqual(html.count('class="pn key"'), 1)


if __name__ == "__main__":
    unittest.main()
