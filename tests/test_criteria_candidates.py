"""지급 기준 후보 에이전트 (w07/criteria_candidates.py) — 진단을 바탕으로 규칙 조각을 조합한 후보, 검증, 계산 (사용자 12/08 방안 2)."""
import copy
import unittest

from w07 import criteria_candidates as K, policy
from tests.test_diag_panels import _ready


def _ai_answer(cands):
    return lambda system, prompt, schema: {"후보": copy.deepcopy(cands)}


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class CandidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from w07 import diag_agent as da
        cls.cards = {c["코드"]: c for c in da.run(discover=False)["카드"]}
        cls.tpl = K.template(cls.cards)

    def test_rule_candidates_pass_check(self):
        """AI 없이도 진단 등급에서 후보 3~5개, 추천 1개, 검증 통과."""
        self.assertTrue(K.check(self.tpl, self.cards)["ok"], K.check(self.tpl, self.cards)["problems"])
        self.assertFalse(self.tpl[0]["성장 가산"]["계절 보정"])          # T2-4 확정 → 계절 보정 뺌

    def test_c_plan_is_one_combination(self):
        """C안 원문 = 조각 C안 값의 조합 → 같은 Policy(경영진 화면 C 카드와 같은 숫자)."""
        C = dict(이름="C", **{k: s["C안"] for k, s in K.BLOCKS.items()})
        p = K.policy_of(C, {})
        d = policy.Policy()
        for f in ("share", "bonus_rate", "season", "bonus_pool_cap", "cap_share", "hold_days"):
            self.assertAlmostEqual(getattr(p, f), getattr(d, f))
        self.assertIsNone(p.base_rate)
        self.assertEqual(K.changed(C), [])

    def test_ai_answer_accepted_when_valid(self):
        ai = copy.deepcopy(self.tpl)
        ai[1]["성장 가산"]["가산율"] = 0.15
        pr = K.propose(self.cards, call=_ai_answer(ai))
        self.assertEqual(pr["source"], "AI")
        self.assertEqual(pr["후보"][1]["성장 가산"]["가산율"], 0.15)

    def test_bad_ai_falls_back(self):
        """범위 밖 값 · 근거 없이 바꾼 조각 · 이유 속 숫자 → 규칙 후보로."""
        cases = []
        a = copy.deepcopy(self.tpl); a[0]["수익성 상한"]["상한 몫"] = 0.9; cases.append((a, "범위 밖"))
        b = copy.deepcopy(self.tpl); b[3]["근거"] = ["T3-3"]; cases.append((b, "근거가 없음"))   # 판단 보류 카드로 연체 보류를 바꿈
        c = copy.deepcopy(self.tpl); c[0]["이유"] = "장려금이 이익의 72.3%를 가져가서"; cases.append((c, "숫자"))
        d = copy.deepcopy(self.tpl); d[1]["추천"] = True; cases.append((d, "추천이 하나가 아님"))
        for bad, word in cases:
            pr = K.propose(self.cards, call=_ai_answer(bad))
            self.assertEqual(pr["source"], "규칙 후보(AI 없이)", word)
            self.assertIn(word, pr["note"])

    def test_blind_input_has_no_c_plan(self):
        """12/08 블라인드: C안 맥락 없이 진단만 — 입력·지시문에 C안이 없고, 검증은 모든 조각에 근거를 요구."""
        import json
        self.assertNotIn("C안", json.dumps(K.facts(self.cards, blind=True), ensure_ascii=False))
        self.assertNotIn("C안", K.SYSTEM_BLIND)
        no_ev = copy.deepcopy(self.tpl)
        no_ev[0]["근거"] = ["T2-4"]                         # 성장 가산 근거만 — 기본율·상한·보류 근거 없음
        self.assertTrue(K.check(no_ev, self.cards)["ok"])  # C안 기준선이 있으면 바뀐 조각만 보므로 통과
        self.assertFalse(K.check(no_ev, self.cards, blind=True)["ok"])

    def test_run_measures_every_candidate(self):
        r = K.run(self.cards)
        rows = {z["name"]: z for z in r["결과"]}
        c_exec = next(x for x in policy.compare_options()["cards"] if x["key"] == "C")
        self.assertEqual(rows["C안 원문"]["annual_saving"], c_exec["annual_saving"])
        self.assertEqual(len(r["결과"]), 2 + len(r["제안"]["후보"]))
        self.assertEqual(sum(bool(z.get("recommend")) for z in r["결과"]), 1)
        ps = K.panels(r)
        self.assertEqual([p["제목"] for p in ps], ["규칙 조각 — 지급 기준을 쪼갠 것", "AI가 만든 후보", "후보별 결과 (계산 엔진)"])
        from w07 import diag_panels_html as H
        html = H.page(ps)
        for s in ("AI 추천", "C안에서 바꾼 조각", "계산 뒤 점검", "규칙 후보(AI 없이)"):
            self.assertIn(s, html)
        for w in K.BANNED:
            self.assertNotIn(w, html)


if __name__ == "__main__":
    unittest.main()
