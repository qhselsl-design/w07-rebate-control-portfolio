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
        self.assertEqual({k for k in self.c if not k.startswith("T9")}, set(codes))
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

    def test_grade_rules_unified_after_blind(self):
        """블라인드 테스트(12/08) 뒤 맞춘 규칙: 수준 숫자는 반복 확인 대상 아님, '효과 없음'은 관측 범위 안에서만,
        6개월 자료로는 되풀이 확인 불가, 결론을 못 뒤집는 미상 원인은 대안 설명 아님."""
        self.assertEqual(self.c["T0-1"]["등급"], "확정")
        self.assertEqual(self.c["T1-1"]["등급"], "확정")
        self.assertEqual(self.c["T4-1"]["등급"], "가설")
        self.assertIn("관측된 장려율 범위", " ".join(self.c["T4-1"]["원인후보"]))
        self.assertEqual(self.c["T2-2"]["등급"], "가설")

    def test_strength_labels(self):
        self.assertEqual(self.c["T3-3"]["근거강도"], "약함")       # 비대상 7곳
        self.assertEqual(self.c["T0-1"]["근거강도"], "보통")       # 추정
        self.assertEqual(self.c["T3-3"]["방향"], "판단 보류")

    def test_design_questions_left_to_design_agent(self):
        """정률 대 이익 연동 비교(T7-1)는 기준 설계 에이전트 몫 — 진단에서 뺌 (사용자 12/08)."""
        self.assertNotIn("T7-1", self.c)

    def test_concentration_compared_with_performance(self):
        """T4-4: 장려금 몰림을 곳 수 비율뿐 아니라 같은 곳들의 실적 몫과 견줌. T8-1: 2년 흐름 숫자를 값으로 남김."""
        v = self.c["T4-4"]["값"]
        self.assertTrue(0 < v["perf5"] < 1 and 0 < v["perf10"] < 1)
        self.assertGreater(v["g01_rebate"], v["g01_perf"])
        self.assertEqual(v["n"], 40)
        o = self.c["T8-1"]["값"]
        self.assertEqual(len(o["orders_all"]), 4)
        self.assertAlmostEqual(o["annual"], (1 + o["change"]) ** (1 / 1.5) - 1)

    def test_values_match_exec_screen(self):
        """경영진 화면과 같은 숫자 (정의 통일)."""
        b = policy.diagnosis()["burden"]
        self.assertAlmostEqual(self.c["T0-1"]["값"]["rebate_to_gp"], b["rebate_to_gp_now"])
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

    # ------------------------------------------------------------ 발견 층 (T9)

    def test_discovery_corrects_for_many_comparisons(self):
        """여러 조합을 훑으면 우연히 튀는 것이 생김 → BH 보정. 사람 검토 전이라 최고 '가설'."""
        d = self.out["발견"]
        self.assertGreaterEqual(d["훑은조합"], 30)
        t9 = [c for c in self.out["카드"] if c["코드"].startswith("T9")]
        self.assertEqual(len(t9), d["후보"])
        for c in t9:
            self.assertIn(c["등급"], ("가설", "판단 보류"))
            self.assertIn("자동 발견 — 사람 검토 전", c["원인후보"])
            self.assertIn("보정 후", c["확실성"])
            self.assertNotIn("G-01", c["현상"])
            self.assertNotRegex(c["현상"], r"D-\d{3}")      # R13: 대리점별 값 안 보임
            if c["값"]["q"] > da.J()["p_max"]:
                self.assertEqual(c["등급"], "판단 보류")
        if d["보정후남음"] == 0:
            self.assertFalse(any(c["등급"] == "가설" for c in t9))

    def test_bh_correction(self):
        from w07 import diag_discover as dd
        q = dd.bh([0.01, 0.04, 0.03, 0.5])
        self.assertAlmostEqual(q[0], 0.04)
        self.assertAlmostEqual(q[2], 0.04 * 4 / 3, places=6)
        self.assertTrue(all(a >= b for a, b in zip(q, [0.01, 0.04, 0.03, 0.5])))

    def test_discovery_uses_no_control_attributes(self):
        from w07 import diag_discover as dd
        names = " ".join(dd.attrs()) + " ".join(dd.metrics())
        for w in ("관련자", "계좌", "승인", "그룹"):
            self.assertNotIn(w, names)

    # ------------------------------------------------------------ AI 해석 층

    def test_interpret_template_passes_checks(self):
        from w07 import diag_interpret as di
        w = di.write(self.out)
        self.assertTrue(w["check"]["ok"], w["check"]["problems"])
        self.assertGreater(w["check"]["numbers"]["checked"], 10)
        self.assertEqual(len(w["memo"]["by_item"]), len(da.config()["items"]))
        self.assertTrue(any("대상 선정: 근거 없음" in x for x in w["memo"]["by_item"]))

    def test_interpret_check_catches_errors(self):
        from w07 import diag_interpret as di
        f = di.facts(self.out)
        hold = next(c["코드"] for c in self.out["카드"] if c["등급"] == "판단 보류")
        bad = dict(headline=["장려금 ÷ 매출총이익 71.2%입니다. [T0-1]", f"결론입니다. [{hold}]"],
                   by_item=["대상 선정: 대상을 줄입니다. [T0-9]"], watch=["횡령 정황 [T0-1]"], new_findings=[], next=[])
        p = " ".join(di.check(bad, f)["problems"])
        for w in ("71.2%", hold, "T0-9", "횡령"):
            self.assertIn(w, p)

    def test_interpret_ai_answer_falls_back_when_invalid(self):
        """AI가 카드에 없는 숫자를 쓰면 규칙 문장으로 대신 (저장도 안 함)."""
        from w07 import ai, config, diag_interpret as di
        fake = dict(headline=["장려금이 이익의 99.9%를 먹습니다. [T0-1]"], by_item=["수익성 상한: 조건 추가 [T0-3]"],
                    watch=[], new_findings=[], next=[])
        with mock.patch.object(config, "AI_MODE", "gemini"), mock.patch.object(ai, "_call", return_value=fake), \
                mock.patch.object(config, "AI_CACHE_DIR", config.AI_CACHE_DIR / "_test_never"):
            w = di.write(self.out)
        self.assertIn("검증에 떨어짐", w["note"])
        self.assertEqual(w["source"], "규칙 문장(AI 없이)")
        self.assertFalse((config.AI_CACHE_DIR / "_test_never").exists())

    def test_interpret_ai_answer_kept_when_valid(self):
        from w07 import ai, config, diag_interpret as di
        import tempfile
        from pathlib import Path
        good = di.template(di.facts(self.out))
        with tempfile.TemporaryDirectory() as t, mock.patch.object(config, "AI_MODE", "gemini"), \
                mock.patch.object(ai, "_call", return_value=good), mock.patch.object(config, "AI_CACHE_DIR", Path(t)):
            w = di.write(self.out)
            self.assertEqual(w["source"], "Gemini")
            self.assertEqual(len(list(Path(t).glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
