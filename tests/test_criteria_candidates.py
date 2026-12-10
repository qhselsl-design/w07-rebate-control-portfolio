"""지급 기준 후보 에이전트 (w07/criteria_candidates.py) — 진단 결과를 규칙 조각으로, 조각을 골라 후보, 계산 도구를 쓰는 반복 (사용자 12/08)."""
import copy
import json
import re
import unittest

from w07 import criteria_candidates as K, policy
from tests.test_diag_panels import _ready


def _script(turns):
    """차례마다 정해 둔 답을 내는 가짜 AI (받은 입력도 모아 둠)."""
    seen = []

    def call(system, prompt, schema):
        seen.append(json.loads(prompt))
        return copy.deepcopy(turns[len(seen) - 1])
    call.seen = seen
    return call


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class PieceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from w07 import diag_agent as da
        cls.cards = {c["코드"]: c for c in da.run(discover=False)["카드"]}
        cls.tpl = K.template(cls.cards)

    def test_pieces_come_from_diagnosis(self):
        """조각마다 진단 결과·근거 카드가 있고, 쓸 수 있는지는 카드 등급으로 정해짐."""
        for p in K.PIECES:
            self.assertTrue(p["진단"] and p["규칙"] and p["카드"])
            self.assertTrue(all(k in self.cards for k in p["카드"]), p["이름"])
        self.assertEqual(K.piece_status(K.PIECE["이익 연동"], self.cards), "근거 확실")       # 환율·원가 확정
        self.assertEqual(K.piece_status(K.PIECE["연체 보류"], self.cards), "근거 약함 (가설)")
        self.assertEqual(K.piece_status(dict(카드=["T3-3"]), self.cards), "못 씀 (근거 없음)")   # 판단 보류만

    def test_no_previous_plan_anywhere(self):
        """사용자는 기존 안을 모름 — AI 입력·지시문·화면 어디에도 기존 안 이야기 없음."""
        f = json.dumps(K.facts(self.cards), ensure_ascii=False)
        self.assertNotIn("C안", f)
        self.assertNotIn("C안", K.agent_system())
        html = json.dumps(K.panels(K.run(self.cards)), ensure_ascii=False)
        self.assertNotIn("C안", html)

    def test_rule_candidates_pass_check(self):
        self.assertTrue(K.check(self.tpl, self.cards)["ok"], K.check(self.tpl, self.cards)["problems"])
        self.assertEqual(self.tpl[0]["값"]["몫"], round(policy.diagnosis()["burden"]["halves"][0]["fixed_rebate_to_gp"], 3))  # 원가 상승 전 몫

    def test_engine_mapping(self):
        """조각 → 계산 엔진: 이익 연동·성장 가산(계절 보정 없음)·상한·보류, 안 고른 조각은 없음."""
        x = {}
        c = dict(이름="t", 조각=["이익 연동", "성장 가산", "이익 상한", "연체 보류"],
                 값={"몫": 0.557, "가산율": 0.10, "가산 총액 상한": 0.03, "상한 몫": 0.65, "보류 일수": 30})
        p = K.policy_of(c, x)
        self.assertIsNone(p.base_rate)
        self.assertEqual((p.share, p.bonus_rate, p.bonus_pool_cap, p.cap_share, p.hold_days, p.season), (0.557, 0.10, 0.03, 0.65, 30, 1.0))
        q = K.policy_of(dict(이름="정률", 조각=[], 값={"정률": 0.11}), x)
        self.assertEqual((q.base_rate, q.bonus_rate, q.cap_share, q.hold_days), (0.11, 0.0, K.NO_CAP, K.HOLD_DEFAULT))   # 연체 보류는 늘 (기본 30일)

    def test_check_catches_bad_candidates(self):
        cases = []
        a = copy.deepcopy(self.tpl); a[0]["값"]["상한 몫"] = 0.9; cases.append((a, "범위 밖"))
        b = copy.deepcopy(self.tpl); b[0]["조각"].append("할인 합산"); cases.append((b, "기준 이익 값"))     # 조각을 골랐는데 값 없음
        c = copy.deepcopy(self.tpl); c[0]["조각"].remove("이익 상한"); cases.append((c, "고르지 않은 조각의 값"))
        d = copy.deepcopy(self.tpl); d[0]["이유"] = "장려금이 이익의 72.3%를 가져가서"; cases.append((d, "숫자"))
        e = copy.deepcopy(self.tpl); e[1]["추천"] = True; cases.append((e, "추천이 하나가 아님"))
        g = copy.deepcopy(self.tpl); g[0]["조각"] = ["할인 합산"]; g[0]["값"] = {"기준 이익": "총 혜택", "정률": 0.1}; cases.append((g, "함께만"))
        for bad, word in cases:
            ck = K.check(bad, self.cards)
            self.assertFalse(ck["ok"], word)
            self.assertTrue(any(word in p for p in ck["problems"]), (word, ck["problems"]))


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class AgentLoopTest(unittest.TestCase):
    """후보 에이전트: 도구(계산·카드)를 부르고 결과를 보며 고치다 스스로 끝냄."""
    setUpClass = PieceTest.__dict__["setUpClass"]

    def _cands(self, share):
        cs = copy.deepcopy(self.tpl[:3])
        cs[0]["값"]["몫"] = share                              # 추천안 몫
        return cs

    def test_loop_sees_results_and_fixes(self):
        bad, good = self._cands(0.65), self._cands(0.58)       # 몫 65%면 장려율이 지금보다 높아 제약 위반
        call = _script([dict(생각="할인 크기 확인", 행동="카드", 코드=["T3-2"]),
                        dict(생각="먼저 계산", 행동="계산", 후보=bad),
                        dict(생각="그냥 끝", 행동="끝", 후보=bad),
                        dict(생각="추천안 몫을 낮춤", 행동="계산", 후보=good),
                        dict(생각="제약 지킴", 행동="끝", 후보=good)])
        r = K.agent(self.cards, call=call)
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertEqual([g["행동"] for g in r["기록"]], ["카드", "계산", "끝", "계산", "끝"])
        self.assertIn("제약 위반", r["기록"][2]["결과"])
        self.assertIn("T3-2", json.dumps(call.seen[1]["지금까지"][0]["결과"], ensure_ascii=False))
        self.assertIn("총혜택_매출총이익", json.dumps(call.seen[2]["지금까지"][1]["결과"], ensure_ascii=False))
        self.assertEqual(r["후보"][0]["값"]["몫"], 0.58)
        self.assertEqual(next(z for z in r["rows"] if z["recommend"])["주의"], [])

    def test_end_computes_missing_candidates(self):
        """12/09: 계산 안 해 본 후보로 끝내면 엔진이 끝에서 계산해 검사함(차례를 날리지 않게). 고친 계산 횟수에는 안 듦."""
        a, b = self._cands(0.557), self._cands(0.55)
        call = _script([dict(생각="계산", 행동="계산", 후보=a), dict(생각="안 해 본 걸로 끝", 행동="끝", 후보=b),
                        dict(생각="고쳐 계산", 행동="계산", 후보=b), dict(생각="끝", 행동="끝", 후보=b)])
        r = K.agent(self.cards, call=call)
        self.assertIn("고친 계산이 없음", r["기록"][1]["결과"])
        self.assertNotIn("계산 안 해 본", r["기록"][1]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")

    def test_inverse_by_name_and_all_goals(self):
        """12/09: 역산은 이미 보낸 후보를 이름으로 부를 수 있고, '모두'면 경영진 목표 전부를 한 번에 맞춤. 찾은 안은 계산해 둠."""
        goals = {"연절감": 80_000_000, "줄어드는곳": 5}
        c = self._cands(0.557)
        call = _script([dict(생각="계산", 행동="계산", 후보=c),
                        dict(생각="이름으로 역산", 행동="역산", 후보이름=c[0]["이름"], 값이름="몫", 목표="모두")])
        try:
            K.agent(self.cards, call=call, goals=goals)
        except IndexError:
            pass
        got = call.seen[2]["지금까지"][1]["결과"]["역산"]
        self.assertEqual(got["목표"], "경영진 목표 모두")
        x = K.ca.inputs(self.cards)
        c2 = got.get("이 값으로 계산해 둔 후보")
        self.assertIsNotNone(c2)
        self.assertEqual(K.unmet(K.metrics(c2, x), goals), got.get("못맞춘_목표", []))

    def test_calc_budget_and_bad_values(self):
        c = self._cands(0.557)
        bad = copy.deepcopy(c); bad[0]["값"]["상한 몫"] = 0.95
        call = _script([dict(생각="범위 밖", 행동="계산", 후보=bad)] + [dict(생각="계산", 행동="계산", 후보=c)] * K.MAX_CALC
                       + [dict(생각="한 번 더", 행동="계산", 후보=c), dict(생각="끝", 행동="끝", 후보=c)])
        r = K.agent(self.cards, call=call)
        self.assertIn("거절", r["기록"][0]["결과"])
        self.assertIn("계산 횟수를 다 씀", r["기록"][K.MAX_CALC + 1]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")

    def test_always_pieces_filled_in(self):
        """'항상' 조각(같은 식·연체 보류)은 AI가 빼먹어도 채워 넣고, 보류 일수가 없으면 돌려보냄 (12/09 실제 Gemini 점검)."""
        c = self._cands(0.557)
        drop = copy.deepcopy(c)
        for x in drop:
            x["조각"] = [p for p in x["조각"] if p not in ("같은 식", "연체 보류")]
            x["값"].pop("보류 일수", None)
        call = _script([dict(생각="보류 빼고", 행동="계산", 후보=drop), dict(생각="계산", 행동="계산", 후보=c),
                        dict(생각="한 번 더", 행동="계산", 후보=c), dict(생각="끝", 행동="끝", 후보=c)])
        r = K.agent(self.cards, call=call)
        self.assertIn("보류 일수", r["기록"][0]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertTrue(all(x["조각"][:2] == ["같은 식", "연체 보류"] for x in r["후보"]))
        self.assertTrue(all(z["june_hold"] > 0 for z in r["rows"]))

    def test_must_revise_after_first_calc(self):
        """약점 ⑴: 계산 한 번 하고 바로 끝내면 돌려보냄 — 결과를 보고 고친 계산이 있어야 끝."""
        c, c2 = self._cands(0.557), self._cands(0.55)
        call = _script([dict(생각="계산", 행동="계산", 후보=c), dict(생각="바로 끝", 행동="끝", 후보=c),
                        dict(생각="고쳐 계산", 행동="계산", 후보=c2), dict(생각="끝", 행동="끝", 후보=c2)])
        r = K.agent(self.cards, call=call)
        self.assertIn("계산 최소", r["기록"][1]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertEqual(r["후보"][0]["값"]["몫"], 0.55)

    def test_agency_impact_tool(self):
        """약점 ⑶: 계산 결과에 대리점 영향이 오고, '영향'으로 가장 많이 내리는 곳을 봄. 숫자는 엔진."""
        c = self._cands(0.557)
        call = _script([dict(생각="계산", 행동="계산", 후보=c), dict(생각="영향", 행동="영향", 후보=c[2:3]),
                        dict(생각="또 계산", 행동="계산", 후보=c), dict(생각="끝", 행동="끝", 후보=c)])
        r = K.agent(self.cards, call=call)
        seen = json.dumps(call.seen[1]["지금까지"][0]["결과"], ensure_ascii=False)
        self.assertIn("20%넘게_내리는_곳", seen)
        self.assertNotIn("_down20", seen)
        deep = call.seen[2]["지금까지"][1]["결과"]["영향"][0]
        self.assertEqual(len(deep["가장_많이_내리는_곳"]), 5)
        self.assertIn("대리점 영향", r["기록"][1]["결과"])
        m = K.impact(K.policy_of(c[0], K.ca.inputs(self.cards)))
        self.assertEqual(m["곳"], m["오르는_곳"] + m["내리는_곳"] + (m["곳"] - m["오르는_곳"] - m["내리는_곳"]))
        self.assertLess(m["_med"], 0)                                   # 기본안은 대리점 대부분이 조금 줄어듦

    def test_names_and_sure_pieces(self):
        """약점 ⑵·⑷: 코드 같은 이름, 근거 확실 조각을 이유 없이 뺀 추천안은 끝에서 돌려보냄."""
        c = self._cands(0.557)
        bad = copy.deepcopy(c)
        bad[1]["이름"] = "후보2-성장"
        bad[0]["조각"] = [p for p in bad[0]["조각"] if p != "이익 연동"]
        bad[0]["값"] = {k: v for k, v in bad[0]["값"].items() if k != "몫"} | {"정률": 0.10}
        bad[0]["이유"] = "성장에 더 줌"
        probs = K.check(bad, self.cards)["problems"]
        self.assertTrue(any("우리말" in p for p in probs))
        self.assertTrue(any("이익 연동" in p and "뺌" in p for p in probs))
        bad[0]["이유"] = "이익 연동은 반기마다 이익률을 다시 정해야 하고, 할인 합산은 장려금이 한꺼번에 크게 줄어 이번에는 뺌"
        self.assertFalse(any("뺌" in p for p in K.check(bad, self.cards)["problems"]))

    def test_words_match_numbers(self):
        """12/09 실제 Gemini 재점검: 반말 이유, 크게 줄어드는 안을 '온화'·'다소'로 낮춰 부르면 돌려보냄."""
        c = self._cands(0.557)
        c[1]["이유"] = "성장에 더 줄 수 있어"
        self.assertTrue(any("합쇼체" in p for p in K.check(c, self.cards)["problems"]))
        soft = self._cands(0.557)
        soft[2]["이름"] = "온화한 묶음안"                    # 다. 할인까지 묶기 = 40곳 모두 20% 넘게 줄어듦
        call = _script([dict(생각="계산", 행동="계산", 후보=soft), dict(생각="또", 행동="계산", 후보=soft),
                        dict(생각="끝", 행동="끝", 후보=soft), dict(생각="이름 고침", 행동="끝", 후보=c[:1] + soft[1:2] + c[2:3])])
        r = K.agent(self.cards, call=call)
        self.assertIn("낮춰 말함", r["기록"][2]["결과"])

    def test_current_always_and_distinct(self):
        """12/09 사용자: 현행은 무조건 비교 기준으로 넣음, 새 후보 이름에 '현행' 금지, 결과가 거의 같은 후보는 돌려보냄."""
        c = self._cands(0.557)
        c[1]["이름"] = "현행 정률 유지안"
        self.assertTrue(any("비교 기준" in p for p in K.check(c, self.cards)["problems"]))
        same = self._cands(0.557)
        same[1] = copy.deepcopy(same[0]); same[1]["이름"] = "거의 같은 안"; same[1]["추천"] = False
        same[1]["값"]["몫"] = 0.56                                   # 결과 차이가 아주 작음
        call = _script([dict(생각="계산", 행동="계산", 후보=same), dict(생각="또", 행동="계산", 후보=same),
                        dict(생각="끝", 행동="끝", 후보=same)] + [dict(생각="또 끝", 행동="끝", 후보=same)] * (K.MAX_TURNS - 3))
        r = K.agent(self.cards, call=call)
        self.assertIn("결과가 거의 같음", r["AI기록"][2]["결과"])
        res = K.run(self.cards)
        self.assertTrue(res["결과"][0]["current"])
        tbl = K.panels(res)[2]["표"]
        self.assertIn("현행 유지", tbl["행"][0][0])
        self.assertIn("20% 넘게 줄어드는 곳", tbl["열"])
        self.assertIn("곳 /", tbl["행"][1][-2])

    def test_inverse_and_sensitivity_tools(self):
        """12/09: 역산 = 값을 범위 안에서 훑어 목표를 맞추는 값, 민감도 = 값마다 낮게·높게. 숫자는 엔진."""
        x, c = K.ca.inputs(self.cards), self.tpl[0]
        o = K.inverse(c, "몫", "연절감", 100_000_000, x)
        self.assertIn("맞는_값", o)
        m = K.metrics(K._with(c, "몫", o["지금_값에서_가장_가까운_맞는_값"]), x)
        self.assertGreaterEqual(m["annual_saving"], 100_000_000)
        far = K.inverse(c, "가산율", "연절감", 300_000_000, x)
        self.assertIn("못맞춤", far)
        self.assertIn("오류", K.inverse(c, "정률", "연절감", 1, x))              # 이익 연동 후보엔 정률 없음
        sv = K.sensitivity(c, x)
        self.assertEqual(sv["값별"][0]["값이름"], "몫")                          # 몫이 가장 크게 흔듦
        self.assertEqual(sv["값별"][-1]["값이름"], "보류 일수")                    # 보류는 절감을 안 바꿈
        self.assertTrue(all(0.40 <= r[k]["값"] <= 0.65 for r in sv["값별"] if r["값이름"] == "몫" for k in ("낮게", "높게") if k in r))

    def test_agent_uses_tools_and_goals(self):
        """12/09: 에이전트가 역산·민감도를 부르고, 경영진 목표를 못 맞춘 추천은 맞춘 안이 있으면 돌려보냄."""
        goals = {"연절감": 100_000_000}
        lo = self._cands(0.557)                                  # 기본안: 연 절감 약 6천만 → 목표 못 맞춤
        hi = copy.deepcopy(lo); hi[0]["값"]["몫"] = 0.47             # 몫 47% → 1억 넘게 아낌 (나.와도 결과가 다름)
        call = _script([dict(생각="역산", 행동="역산", 후보=lo[:1], 값이름="몫", 목표="연절감", 목표값=100_000_000),
                        dict(생각="민감도", 행동="민감도", 후보=lo[:1]),
                        dict(생각="계산", 행동="계산", 후보=lo), dict(생각="고쳐 계산", 행동="계산", 후보=hi),
                        dict(생각="목표 못 맞춘 채 끝", 행동="끝", 후보=lo), dict(생각="맞춘 안으로 끝", 행동="끝", 후보=hi),
                        dict(생각="할인 합산을 알고도 그대로 끝", 행동="끝", 후보=hi)])
        r = K.agent(self.cards, call=call, goals=goals)
        self.assertIn("연 절감 최소", json.dumps(call.seen[0], ensure_ascii=False))
        self.assertIn("역산 몫", r["기록"][0]["결과"])
        self.assertIn("맞는_값", json.dumps(call.seen[1]["지금까지"][0]["결과"], ensure_ascii=False))
        self.assertIn("민감도 몫", r["기록"][1]["결과"])
        self.assertIn("경영진 목표", r["기록"][4]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertEqual(r["후보"][0]["값"]["몫"], 0.47)
        self.assertIn("할인 합산", r["기록"][5]["결과"])                     # 가.는 할인 합산을 뺌 → 엔진이 넣어 보고 돌려보냄 (12/09)

    def test_dropped_sure_piece_is_retried(self):
        """12/09 사용자: AI가 '성장 가산을 넣으면 목표를 못 맞춘다'며 빼도, 엔진이 넣어 역산해 보고 맞추면 돌려보냄.
        같은 추천안으로 다시 끝내면 받아 주되 '엔진 확인'을 화면에 남김."""
        goals = {"연절감": 80_000_000, "줄어드는곳": 5}
        x = K.ca.inputs(self.cards)
        no_g = dict(이름="성장 없는 연동안", 생각="", 조각=["같은 식", "연체 보류", "이익 연동", "할인 합산", "이익 상한"],
                    값={"몫": 0.594, "기준 이익": "할인 반영", "상한 몫": 0.65, "보류 일수": 30}, 추천=True,
                    이유="이익 연동과 할인 합산을 넣었습니다. 성장 가산은 넣으면 줄어드는 곳 목표를 못 맞춰 뺐습니다.")
        t = K.retry_dropped(no_g, self.cards, x, goals)
        hit = [r for r in t if r["조각"] == "성장 가산"][0]["맞춘_후보"]
        self.assertIsNotNone(hit)
        self.assertIn("성장 가산", hit["조각"])
        self.assertEqual(K.unmet(K.metrics(hit, x), goals), [])
        other = [dict(이름="깊게 깎는 절감안", 생각="", 조각=["같은 식", "연체 보류", "이익 연동", "할인 합산", "이익 상한"],
                      값={"몫": 0.40, "기준 이익": "할인 반영", "상한 몫": 0.50, "보류 일수": 30}, 이유="절감을 가장 크게 합니다."),
                 dict(이름="성장 보상 비교안", 생각="", 조각=["같은 식", "연체 보류", "이익 연동", "할인 합산", "성장 가산", "이익 상한"],
                      값={"몫": 0.45, "기준 이익": "할인 반영", "가산율": 0.10, "가산 총액 상한": 0.05, "상한 몫": 0.60, "보류 일수": 30},
                      이유="성장한 곳에 더 줍니다.")]
        fin = [no_g] + other
        call = _script([dict(생각="계산", 행동="계산", 후보=fin), dict(생각="역산", 행동="역산", 후보이름=no_g["이름"], 값이름="몫", 목표="모두"),
                        dict(생각="고쳐 계산", 행동="계산", 후보=fin), dict(생각="끝", 행동="끝", 후보=fin), dict(생각="그대로 끝", 행동="끝", 후보=fin)])
        r = K.agent(self.cards, call=call, goals=goals)
        self.assertIn("성장 가산", r["기록"][3]["결과"])
        self.assertIn("넣고도", r["기록"][3]["결과"])
        self.assertEqual(r["source"], "AI 에이전트")
        self.assertIn("엔진 확인", r["엔진_확인"])

    def test_quota_wait_and_retry(self):
        """12/09: 분당 호출 한도(429)면 알려 준 시간만큼 기다렸다 다시 부름."""
        from unittest import mock
        e = RuntimeError("429 RESOURCE_EXHAUSTED ... Please retry in 50.2s.")
        self.assertAlmostEqual(K._quota_wait(e), 51.2, places=1)
        self.assertEqual(K._quota_wait(ValueError("x")), 0.0)
        n = {"i": 0}

        def call(*a):
            n["i"] += 1
            if n["i"] < 3:
                raise e
            return {"ok": 1}
        with mock.patch.object(K.time, "sleep") as sl:
            self.assertEqual(K._call_retry(call, "s", "p", {}), {"ok": 1})
        self.assertEqual(sl.call_count, 2)

    def test_rule_agent_meets_goal(self):
        r = K.run(self.cards, goals={"연절감": 100_000_000})
        rec = next(z for z in r["결과"] if z.get("recommend"))
        self.assertGreaterEqual(rec["annual_saving"], 100_000_000)
        ps = K.panels(r)
        self.assertIn("경영진 목표", ps[2]["표"]["열"])
        self.assertTrue(any("모두 맞춤" in h for h in ps[2]["핵심"]))

    def test_rule_agent_and_screen(self):
        r = K.run(self.cards)
        self.assertEqual(r["제안"]["source"], "규칙 에이전트(AI 없이)")
        self.assertEqual(r["제안"]["기록"][-1]["행동"], "끝")
        self.assertEqual(len(r["결과"]), 1 + len(r["제안"]["후보"]))           # 지금(재량) + 후보
        ps = K.panels(r)
        self.assertEqual([p["제목"] for p in ps], ["진단에서 나온 규칙 조각", "AI가 조합한 후보", "후보별 결과 (계산 엔진)",
                                                   "경영진이 고를 것"])
        from w07 import diag_panels_html as H
        html = re.sub(r"<style>.*?</style>", "", H.page(ps), flags=re.S)
        self.assertEqual(re.findall(r"\bT\d-\d+\b", html), [])                  # 화면에 카드 코드 없음
        for w in K.BANNED:
            self.assertNotIn(w, html)
        rec = next(z for z in r["결과"] if z.get("recommend"))
        self.assertLess(rec["total_benefit"], r["결과"][0]["total_benefit"])


if __name__ == "__main__":
    unittest.main()
