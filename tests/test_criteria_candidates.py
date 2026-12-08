"""지급 기준 후보 에이전트 (w07/criteria_candidates.py) — 진단을 바탕으로 규칙 조각을 조합한 후보, 검증, 계산 (사용자 12/08 방안 2)."""
import copy
import json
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
        self.assertEqual([p["제목"] for p in ps], ["규칙 조각 — 지급 기준을 쪼갠 것", "AI가 만든 후보", "후보별 결과 (계산 엔진)", "에이전트가 일한 기록"])
        from w07 import diag_panels_html as H
        html = H.page(ps)
        for s in ("AI 추천", "C안에서 바꾼 조각", "계산 뒤 점검", "규칙 에이전트(AI 없이)"):
            self.assertIn(s, html)
        for w in K.BANNED:
            self.assertNotIn(w, html)



def _script(turns):
    """차례마다 정해 둔 답을 내는 가짜 AI (받은 입력도 모아 둠)."""
    seen = []

    def call(system, prompt, schema):
        import json
        seen.append(json.loads(prompt))
        return copy.deepcopy(turns[len(seen) - 1])
    call.seen = seen
    return call


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class AgentLoopTest(unittest.TestCase):
    """12/08 사용자: 후보 에이전트를 진짜 에이전트로 — 도구(계산·카드)를 부르고 결과를 보며 고치다 스스로 끝냄."""
    @classmethod
    def setUpClass(cls):
        from w07 import diag_agent as da
        cls.cards = {c["코드"]: c for c in da.run(discover=False)["카드"]}
        cls.tpl = K.template(cls.cards)

    def _cands(self, share):
        cs = copy.deepcopy(self.tpl[:3])
        cs[0]["기본율"]["몫"] = share                       # 추천안 몫
        return cs

    def test_loop_sees_results_and_fixes(self):
        bad, good = self._cands(0.65), self._cands(0.58)    # 몫 65%면 장려율이 현행보다 높아 제약 위반
        call = _script([dict(생각="할인 크기 확인", 행동="카드", 코드=["T3-2"]),
                        dict(생각="먼저 계산", 행동="계산", 후보=bad),
                        dict(생각="그냥 끝", 행동="끝", 후보=bad),
                        dict(생각="추천안 몫을 낮춤", 행동="계산", 후보=good),
                        dict(생각="제약 지킴", 행동="끝", 후보=good)])
        r = K.agent(self.cards, call=call)
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertEqual([g["행동"] for g in r["기록"]], ["카드", "계산", "끝", "계산", "끝"])
        self.assertIn("제약 위반", r["기록"][2]["결과"])                  # 첫 끝은 거절
        self.assertIn("T3-2", json.dumps(call.seen[1]["지금까지"][0]["결과"], ensure_ascii=False))   # 카드 결과를 다음 차례에 봄
        self.assertIn("총혜택_매출총이익", json.dumps(call.seen[2]["지금까지"][1]["결과"], ensure_ascii=False))   # 계산 결과를 봄
        self.assertEqual(r["후보"][0]["기본율"]["몫"], 0.58)
        rec = next(z for z in r["rows"] if z["recommend"])
        self.assertEqual(rec["주의"], [])

    def test_end_needs_computed_candidates(self):
        a, b = self._cands(0.557), self._cands(0.55)
        call = _script([dict(생각="계산", 행동="계산", 후보=a), dict(생각="안 해 본 걸로 끝", 행동="끝", 후보=b)]
                       + [dict(생각="또", 행동="끝", 후보=b)] * (K.MAX_TURNS - 2))
        r = K.agent(self.cards, call=call)
        self.assertEqual(r["source"], "규칙 에이전트(AI 없이)")      # 끝내지 못함 → 규칙 에이전트
        self.assertIn("계산 안 해 본 후보", r["AI기록"][1]["결과"])

    def test_calc_budget_and_bad_values(self):
        c = self._cands(0.557)
        bad = copy.deepcopy(c); bad[0]["수익성 상한"]["상한 몫"] = 0.95
        call = _script([dict(생각="범위 밖", 행동="계산", 후보=bad)] + [dict(생각="계산", 행동="계산", 후보=c)] * K.MAX_CALC
                       + [dict(생각="한 번 더", 행동="계산", 후보=c), dict(생각="끝", 행동="끝", 후보=c)])
        r = K.agent(self.cards, call=call)
        self.assertIn("거절", r["기록"][0]["결과"])                  # 검증 문제를 돌려받음 (계산 횟수에 안 셈)
        self.assertIn("계산 횟수를 다 씀", r["기록"][K.MAX_CALC + 1]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")

    def test_rule_agent_without_ai(self):
        r = K.agent(self.cards)
        self.assertEqual(r["source"], "규칙 에이전트(AI 없이)")
        self.assertEqual(r["기록"][-1]["행동"], "끝")
        self.assertEqual(len(r["rows"]), len(r["후보"]))
        ps = K.panels(K.run(self.cards))
        self.assertEqual(ps[-1]["제목"], "에이전트가 일한 기록")


if __name__ == "__main__":
    unittest.main()
