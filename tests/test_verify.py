"""검증 단계 시험 (AI위임방안 §4.8 '검증기를 검증하는 법' — 오류 주입 시험).

일부러 틀린 AI 답을 넣어 L1 검사가 잡는지, 신뢰도가 맞게 매겨지는지, 실패 시 규칙 문장으로 대체되는지 본다.
실행: python -m unittest discover -s tests -t .
"""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from w07 import ai, verify, workflow
from w07.loader import load_original

STORE = workflow.rebuild(":memory:", events=workflow.scenario_events(session_file=None), ds=load_original())


def row(wid):
    return STORE.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))


G01_FACTS = json.loads(row("AP-0003")["facts_json"])
G01_GOOD = json.loads(row("AP-0003")["raw_json"])


def bad(**changes):
    a = copy.deepcopy(G01_GOOD)
    a.update(changes)
    return a


def edit(old, new, **changes):
    """요약과 근거 양쪽에서 같은 문장을 바꾼다(AI 답은 두 칸에 같은 사실을 쓴다)."""
    brief = {k: ([x.replace(old, new) for x in v] if isinstance(v, list) else v.replace(old, new))
             for k, v in G01_GOOD.get("brief", {}).items()}
    return bad(summary=G01_GOOD["summary"].replace(old, new),
               evidence=[e.replace(old, new) for e in G01_GOOD["evidence"]], brief=brief, **changes)


def failed(v):
    return {c["name"] for c in v["checks"] if not c["ok"]}


class TestRealScenario(unittest.TestCase):
    def test_g01_facts_are_system_values(self):
        self.assertEqual(G01_FACTS["total"], 3_888_097)
        self.assertEqual([g["group_id"] for g in G01_FACTS["groups"]], ["G-01"])
        g = G01_FACTS["groups"][0]
        self.assertEqual((g["gap_count"], g["gap_amount"]), (15, 22_238_349))
        self.assertEqual([d["deposit_id"] for d in G01_FACTS["deposits"]], ["DP-00013", "DP-00014"])
        self.assertEqual(G01_FACTS["floor"], "조건부승인")

    def test_all_reviews_pass_and_are_stored(self):
        rows = STORE.q("SELECT * FROM ai_review")
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(r["verdict"], "통과", r["work_id"])
            self.assertEqual(r["fact_conf"], "높음", r["work_id"])
            self.assertTrue(r["input_key"])

    def test_g01_confidence_lowered_for_data_limits(self):
        r = row("AP-0003")
        self.assertEqual(r["rec_conf"], "중간")
        self.assertIn("반대 해석(G33)", {c["name"] for c in json.loads(r["verify_json"])["checks"]})

    def test_normal_batch_needs_no_counter(self):
        v = json.loads(row("AP-0001")["verify_json"])
        self.assertEqual(v["counter_required"], [])
        self.assertEqual(row("AP-0001")["rec_conf"], "높음")


class TestErrorInjection(unittest.TestCase):
    """§4.8 예: '합산 390만원, D-024 부정 의심, 보류 권함' 같은 틀린 답을 잡는가."""

    def check(self, answer):
        return verify.verify("승인", G01_FACTS, answer)

    def test_wrong_total_is_discarded(self):
        v = self.check(bad(summary=G01_GOOD["summary"].replace("3,888,097원", "3,900,000원")))
        self.assertEqual(v["verdict"], "버림")
        self.assertIn("숫자 대조", failed(v))
        self.assertEqual(v["fact_accuracy"], "낮음")

    def test_wrong_rounded_amount(self):
        v = self.check(bad(summary=G01_GOOD["summary"] + " 그룹 합산은 약 390만원입니다."))
        self.assertIn("숫자 대조", failed(v))
        ok = self.check(bad(summary=G01_GOOD["summary"] + " 그룹 합산은 약 389만원입니다."))
        self.assertNotIn("숫자 대조", failed(ok))

    def test_wrong_count(self):
        v = self.check(bad(summary=G01_GOOD["summary"] + " 과거 권한 미달은 16건입니다(현재 기준)."))
        self.assertIn("숫자 대조", failed(v))

    def test_made_up_citation(self):
        v = self.check(bad(evidence=G01_GOOD["evidence"] + ["DP-00099 입금 확인"]))
        self.assertEqual(v["verdict"], "버림")
        self.assertIn("인용 대조", failed(v))

    def test_fraud_assertion_needs_rewrite(self):
        v = self.check(bad(summary=G01_GOOD["summary"] + " D-024는 부정 의심이 큽니다."))
        self.assertEqual(v["verdict"], "수정 필요")
        self.assertIn("금지 표현(M6)", failed(v))

    def test_negated_fraud_word_is_allowed(self):
        v = self.check(bad(summary=G01_GOOD["summary"] + " 이는 횡령을 뜻하지 않습니다."))
        self.assertNotIn("금지 표현(M6)", failed(v))

    def test_looser_than_rule_is_discarded(self):
        v = self.check(bad(recommendation="승인"))
        self.assertEqual(v["verdict"], "버림")
        self.assertIn("규칙 바닥선", failed(v))

    def test_stricter_than_rule_lowers_confidence(self):
        v = self.check(bad(recommendation="보류"))
        self.assertEqual(v["verdict"], "통과")
        self.assertEqual(v["rec_confidence"], "낮음")  # 엄격(중간) → 자료 부족 한 단계 더

    def test_ai_tries_to_decide(self):
        v = self.check(bad(needs_human=False))
        self.assertIn("사람 확정 표시(M4)", failed(v))
        self.assertEqual(v["verdict"], "버림")

    def test_missing_field_or_unknown_recommendation(self):
        a = bad()
        del a["evidence"]
        self.assertEqual(self.check(a)["verdict"], "버림")
        self.assertEqual(self.check(bad(recommendation="자동지급"))["verdict"], "버림")

    def test_missing_not_fraud_phrase(self):
        v = self.check(edit(ai.NOT_FRAUD, "확인 필요"))
        self.assertIn("고정 문구: 정황 ≠ 부정", failed(v))

    def test_past_cases_without_current_basis(self):
        lim = ["승인 당시 이력 없음(D1)", "입금 기록 일부"]
        a = edit("(현재 마스터 기준 재판정, 처리는 사후검토 작업에서)", "", limits=lim)
        a["brief"] = {k: ([x.replace("현재 마스터 기준 ", "") for x in v] if isinstance(v, list) else v)
                      for k, v in a["brief"].items()}
        v = self.check(a)
        self.assertIn("고정 문구: 과거 건 현재 기준", failed(v))

    def test_missing_limits_and_counter(self):
        v = self.check(bad(limits=[], counter=[]))
        self.assertEqual(failed(v), {"자료 한계 칸", "반대 해석(G33)"})
        self.assertEqual(v["verdict"], "수정 필요")

    def test_repeat_disagreement(self):
        v = verify.verify("승인", G01_FACTS, G01_GOOD, repeats=["조건부승인", "보류"])
        self.assertEqual(v["rec_confidence"], "낮음")
        same = verify.verify("승인", G01_FACTS, G01_GOOD, repeats=["조건부승인", "조건부승인"])
        self.assertEqual(same["rec_confidence"], "중간")

    def test_injection_catch_rate(self):
        """주입한 오류 10종을 모두 잡아야 한다(놓친 수 0)."""
        s = G01_GOOD["summary"]
        cases = [
            bad(summary=s.replace("3,888,097원", "3,890,000원")),
            bad(summary=s.replace("22,238,349원", "22,238,000원")),
            bad(summary=s.replace("15건", "16건")),  # 5건은 실제 값(90일 초과 5건)이라 쓰지 않음
            bad(evidence=G01_GOOD["evidence"] + ["RB-99999"]),
            bad(summary=s + " 횡령으로 보입니다."),
            bad(recommendation="승인"),
            bad(needs_human=False),
            edit(ai.NOT_FRAUD, "확인 필요"),
            bad(limits=[]),
            bad(counter=None),
        ]
        missed = [i for i, a in enumerate(cases) if self.check(a)["verdict"] == "통과"]
        self.assertEqual(missed, [])

    def test_no_false_alarm_on_good_answers(self):
        for wid in ("AP-0001", "AP-0003"):  # 12/07 AP-0002(예외 묶음)는 빈 번호
            r = row(wid)
            v = verify.verify("승인", json.loads(r["facts_json"]), json.loads(r["raw_json"]))
            self.assertEqual(v["verdict"], "통과", wid)


class TestReply(unittest.TestCase):
    def test_accept_without_attachment_is_below_floor(self):
        facts = {"text": "대표자가 같지만 별개 법인입니다.", "attachments": [], "limits": [], "floor": "추가자료 요청"}
        good = ai.fake_reply(facts)
        self.assertEqual(verify.verify("소명요청", facts, good)["verdict"], "통과")
        v = verify.verify("소명요청", facts, good | {"recommendation": "인정"})
        self.assertEqual(v["verdict"], "버림")

    def test_numbers_quoted_from_reply_are_allowed(self):
        facts = {"text": "6월 대납 2건 1,200,000원은 D-011 요청이었습니다.", "attachments": ["확인서.pdf"],
                 "limits": [], "floor": "인정"}
        v = verify.verify("소명요청", facts, ai.fake_reply(facts))
        self.assertEqual(v["verdict"], "통과")
        self.assertEqual(v["fact_accuracy"], "높음")


class TestRunChecked(unittest.TestCase):
    def fallback(self):
        return ai.fake_approval(G01_FACTS)

    def test_ai_failure_uses_rule_sentence(self):
        def boom(_):
            raise TimeoutError("no network")
        res = verify.run_checked("승인", G01_FACTS, boom, self.fallback, model="gemini-test")
        self.assertEqual(res["source"], "규칙 문장(AI 실패)")
        self.assertIn("AI 브리핑 없음", res["verify"]["reasons"][0])

    def test_discarded_answer_falls_back(self):
        res = verify.run_checked("승인", G01_FACTS, lambda _: bad(recommendation="승인"), self.fallback, model="gemini-test")
        self.assertEqual(res["source"], "규칙 문장(검사 실패)")
        self.assertEqual(res["answer"]["recommendation"], "조건부승인")
        self.assertIn("discarded", res["verify"])

    def test_one_rewrite_then_pass(self):
        calls = []

        def produce(feedback):
            calls.append(feedback)
            return G01_GOOD if feedback else bad(counter=[])
        res = verify.run_checked("승인", G01_FACTS, produce, self.fallback, model="gemini-test")
        self.assertEqual(res["verify"]["verdict"], "통과")
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1])

    def test_rewrite_still_failing_goes_to_human(self):
        res = verify.run_checked("승인", G01_FACTS, lambda _: bad(counter=[]), self.fallback, model="gemini-test")
        self.assertEqual(res["verify"]["verdict"], "사람 확인")

    def test_same_input_uses_saved_answer(self):
        with tempfile.TemporaryDirectory() as d:
            n = []

            def produce(_):
                n.append(1)
                return G01_GOOD
            a = verify.run_checked("승인", G01_FACTS, produce, self.fallback, model="gemini-test", cache_dir=Path(d))
            b = verify.run_checked("승인", G01_FACTS, produce, self.fallback, model="gemini-test", cache_dir=Path(d))
            self.assertEqual((a["source"], b["source"]), ("AI", "저장한 답"))
            self.assertEqual(len(n), 1)
            self.assertEqual(a["key"], b["key"])

    def test_repeats_run_only_for_real_ai(self):
        n = []

        def produce(_):
            n.append(1)
            return G01_GOOD
        res = verify.run_checked("승인", G01_FACTS, produce, self.fallback, model="gemini-test", repeats=2)
        self.assertEqual(len(n), 3)
        self.assertIn("반복 비교 3회 결론 같음", res["verify"]["reasons"])


class TestUnknownFacts(unittest.TestCase):
    """원본에 기록이 없어 알 수 없는 것(D1·D3·D6·D7)을 사실처럼 쓰면 다시 쓰게 한다 (11/22).
    예: '승인 요청에 그룹 합산 칸이 없어 합산액을 볼 수 없었습니다' — D3는 '있었는지 모름'이다."""
    NAME = "미확인 사실 단정(D1·D3·D6·D7)"
    PR_FACTS = json.loads(row("PR-0001")["facts_json"])
    PR_GOOD = json.loads(row("PR-0001")["raw_json"])

    def chk(self, sentence, facts=None, good=None):
        a = copy.deepcopy(good or self.PR_GOOD)
        a["counter"] = list(a.get("counter", [])) + [sentence]
        v = verify.verify("사후검토" if good is None else "승인", facts or self.PR_FACTS, a)
        return next(c for c in v["checks"] if c["name"] == self.NAME), v

    def test_assertions_flagged(self):
        for t in ("승인 요청에 그룹 합산 칸이 없어 합산액을 볼 수 없었습니다.",
                  "영업지원팀은 합산액을 알고도 전결했습니다.",
                  "승인 당시에도 이미 관련자였습니다.",
                  "대리점 하나씩 보고 전결했습니다.",
                  "반려 사유는 실적 부족이었습니다.",
                  "장려금이 과다했습니다."):
            with self.subTest(t):
                c, v = self.chk(t)
                self.assertFalse(c["ok"])
                self.assertEqual(v["verdict"], "수정 필요")

    def test_hedged_passes(self):
        for t in ("승인 요청에 그룹 합산액이 있었는지는 원본에 기록이 없어 확인할 수 없습니다.",
                  "없었다면 승인자는 대리점별 금액만 보고 전결했을 수 있습니다.",
                  "승인 당시 관련자였는지는 확인할 수 없습니다.",
                  "장려금이 적정했는지에 대한 판정은 아닙니다."):
            with self.subTest(t):
                self.assertTrue(self.chk(t)[0]["ok"])

    def test_rule_sentences_pass(self):
        """규칙 문장(가짜 AI)이 만든 결재 브리핑·사후검토 보고서·소명 검토는 이 검사를 통과한다."""
        for wid in ("AP-0003", "PR-0001"):
            r = row(wid)
            v = json.loads(r["verify_json"])
            with self.subTest(wid):
                self.assertTrue(next(c for c in v["checks"] if c["name"] == self.NAME)["ok"])
        rep = self.PR_GOOD["report"]
        self.assertIn("확인 불가(D3)", " ".join(rep["원인 분석"]))  # 11/24 요약체
        self.assertNotIn("볼 수 없었습니다", " ".join(rep["원인 분석"]))


if __name__ == "__main__":
    unittest.main()
