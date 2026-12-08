"""진단 에이전트 v3 (w07/diag_agent.py) — 질문표 v3.2 · 진단표 v1.0대로 판정하는지."""
import json
import unittest
from unittest import mock

from w07 import diag_agent as da, integrated, policy


def _ready() -> bool:
    try:
        return (integrated.OUT / "product_cost_month.csv").is_file() and policy.original_root().is_dir()
    except FileNotFoundError:
        return False


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class DiagAgentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = da.run()
        cls.c = {c["코드"]: c for c in cls.out["카드"]}

    def test_every_question_has_a_card(self):
        codes = [q["code"] for q in da.config()["questions"]]
        self.assertEqual(set(self.c), set(codes))
        for c in self.out["카드"]:
            self.assertNotIn("계산 오류", c["현상"], c["코드"])
            for k in ("현상", "기준항목", "방향", "근거강도", "판정상태", "등급"):
                self.assertIn(k, c)
            self.assertIn("승인 전", c["판정상태"])

    def test_no_control_content(self):
        """통제 항목(승인 점검·관련자 판정·계좌·인계 누락)을 묻지 않는다 (사용자 12/08)."""
        text = json.dumps([q["q"] for q in da.config()["questions"]], ensure_ascii=False)
        for w in ("승인자", "계좌", "관련자 그룹 판정", "인계 누락", "출고 연결", "정보 변경"):
            self.assertNotIn(w, text)
        self.assertEqual(set(da.config()["items"]),
                         {"대상 선정", "지급률 구간", "성장 조건", "수익성 상한", "제품 가중", "연체 보류", "판정 기간·주기"})

    def test_grades_follow_sample_rules(self):
        """표본 오차 규칙: 우연 수준이면 판단 보류, 확실하면 확정 (진단표 §1)."""
        self.assertEqual(self.c["T3-2"]["등급"], "확정")          # 단가 차이: 24달 중 20~22달
        self.assertEqual(self.c["T3-3"]["등급"], "판단 보류")      # 대상 vs 비대상 0.25
        self.assertEqual(self.c["T3-1"]["등급"], "판단 보류")      # 범위가 0을 넘나듦
        self.assertEqual(self.c["T4-6"]["등급"], "판단 보류")
        self.assertEqual(self.c["T6-3"]["등급"], "판단 보류")      # R14: 금액·곳 수 다르면 낮은 등급
        self.assertEqual(self.c["T8-2"]["등급"], "가설")          # 한 반기만 확실 → 반복성 실패
        self.assertEqual(self.c["T8-5"]["등급"], "현업 질문")      # 칸마다 10곳 미만

    def test_strength_labels(self):
        self.assertEqual(self.c["T7-1"]["근거강도"], "약함")       # 정책 몫 가정
        self.assertIn("정책 가정", self.c["T7-1"]["강도이유"])
        self.assertEqual(self.c["T3-3"]["근거강도"], "약함")       # 비대상 7곳
        self.assertEqual(self.c["T0-1"]["근거강도"], "보통")       # 추정
        self.assertTrue(self.c["T7-1"]["방향"].endswith("(자료 보완 후)"))
        self.assertEqual(self.c["T3-3"]["방향"], "판단 보류")

    def test_values_match_exec_screen(self):
        """경영진 화면과 같은 숫자 (정의 통일)."""
        b = policy.diagnosis()["burden"]
        self.assertAlmostEqual(self.c["T0-1"]["값"]["rebate_to_gp"], b["rebate_to_gp_now"])
        self.assertAlmostEqual(self.c["T7-1"]["값"]["linked"], b["linked_company_margin_outlook"])
        self.assertIn("-6.0%", self.c["T3-1"]["현상"])

    def test_seasonality_checked_by_product(self):
        """계절은 제품별로 검증: 직거래 기초만 확실, 장려금 실적은 제품 구성 기대 모양을 따르지 않음 → 보정 금지."""
        v = self.c["T2-1"]["값"]
        self.assertTrue(v["PL-01"]["has"])
        self.assertFalse(v["PL-04"]["has"])
        s = self.c["T2-2"]["값"]
        self.assertLess(s["amp_actual"], s["amp_expected"] / 2)
        self.assertEqual(set(s["orders"]), set(da.carried()))
        self.assertIn("보정 없음", self.c["T2-2"]["방향"])
        self.assertLess(self.c["T2-4"]["값"]["adjusted"], self.c["T2-4"]["값"]["raw"])

    def test_cost_composition_uses_consumption(self):
        """원가 구성은 생산 투입 기준(원본 정의): 기초 주원료 = 원가의 절반 이상, 환율·외화 단가 효과로 나뉨."""
        v = self.c["T1-1"]["값"]["PL-01"]
        self.assertGreater(v["mat_share"], 0.5)
        self.assertLess(v["price"], -0.05)
        self.assertTrue(0.3 < v["fx_share"] < 0.7)
        fx = self.c["T1-3"]["값"]["scenarios"]
        self.assertGreater(fx["0.1"]["burden"] if "0.1" in fx else fx[0.1]["burden"], 0.648)

    def test_field_questions_unknown(self):
        """현업 질문은 '모름'으로 두고 가정을 붙인다 (사용자 12/08)."""
        fq = da.config()["field_questions"]
        for k in ("cost_other", "agency_season", "order_vs_perf"):
            self.assertEqual(fq[k]["답"], "모름")
            self.assertTrue(fq[k]["가정"])
        self.assertTrue(self.c["T2-2"]["현업질문"])
        self.assertIn("현업 모름", self.c["T2-2"]["강도이유"] + self.c["T1-1"]["강도이유"])

    def test_judge_values_come_from_config(self):
        """기준값을 설정에서 바꾸면 판정이 바뀐다 (코드 수정 없이, M1 승인 값 반영용)."""
        cfg = json.loads(json.dumps(da.config()))
        cfg["judge"]["burden_high"] = 0.70
        with mock.patch.object(da, "config", return_value=cfg):
            c = da.card(next(q for q in cfg["questions"] if q["code"] == "T0-1"))
        self.assertIn("유지", c["방향"])

    def test_qual_context_marks_unconfirmed_news(self):
        ctx = self.c["T3-2"]["맥락"]
        news = [x for x in ctx if x["확정"] == "미확정 보도"]
        self.assertTrue(all("판단 근거 아님" in x["쓰임"] for x in news))


if __name__ == "__main__":
    unittest.main()
