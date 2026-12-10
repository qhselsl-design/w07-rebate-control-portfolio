"""회수 계획 카드 (11/27): 정상 건 중 AI 확인 → 건별 조건 '채권관리팀 회수 계획 확인'에도 채권 카드를 붙이고
회수 계획(금액·날짜)을 코드가 추천해 미리 채운다. 상계는 없음. 실행: python -m unittest discover -s tests -t .
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_workflow import build, decide, ev
from w07 import arcard, config
from w07.workflow import WorkflowError


def cond_event(s):
    d048 = s.one("SELECT rebate_id FROM claim WHERE agency_id='D-048' AND period_ym='2026-06'")["rebate_id"]
    e = decide(2, "AP-0001", "승인", "영업지원팀", note="AI 확인할 점 반영")
    e.payload["item_conditions"] = f"{d048}={config.AR_PLAN_CHECK}"
    return e


@unittest.skipUnless(config.AR_OFFSET_FLOW, "12/09 B+: 30일 초과 연체는 이체 때 자동 보류 — 회수 계획 확인 조건은 상계 흐름(AR_OFFSET_FLOW)이 켜졌을 때만")
class TestPlanCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ok = cond_event(build())
        cls.s = build(cls.ok)
        cls.cd = next(w for w in cls.s.open_works() if w["condition"] == config.AR_PLAN_CHECK)["work_id"]
        row = cls.s.one("SELECT * FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (cls.cd,))
        cls.card = json.loads(row["facts_json"])[0]
        cls.rec = json.loads(row["result_json"])[0]

    def test_card_without_offset(self):
        c = self.card
        self.assertEqual((c["단위"], c["용도"], c["상계가능"]), ("D-048", "회수 계획", 0))
        self.assertIn("연령분석", c)
        self.assertNotIn("상계", " ".join(self.rec["브리핑"]).replace("상계가능", ""))

    def test_recommendation_crossing_90_by_pay_date(self):
        r = self.card["회수 계획 추천"]
        crossing = [x for x in self.card["채권"] if x["잔액"] > 0 and (x["지급일 기준 연체일"] or 0) > config.OVERDUE_DAYS]
        self.assertTrue(crossing)  # D-048: 6/30엔 90일 이내, 지급일(8/4)엔 초과
        self.assertEqual(r["금액"], sum(x["잔액"] for x in crossing))
        self.assertEqual(r["날짜"], "2026-07-31")  # 8/4 회차 마감
        # 12/01 23번: 회수 계획 초안이 여러 회차 → 미리 채운 날짜는 마지막 회수 기한 (첫 회수는 7/31 회차 마감 안)
        dr = self.rec["회수 계획 초안"]
        self.assertEqual(dr["분할"][0]["기한"], "2026-07-31")
        self.assertEqual(self.s.processor.plan_prefill(self.cd), f"{r['금액']}@{dr['분할'][-1]['기한']}")

    def test_plan_draft_multi_round(self):  # 12/01 23번: 채권 검토와 같은 울타리 (6회차, 빈 회차 없음, 기준 숫자)
        from w07 import arcard
        dr = self.rec["회수 계획 초안"]
        cuts = self.card["회수 기한"]["회차"]
        self.assertEqual(len(cuts), 6)
        self.assertGreater(len(dr["분할"]), 1)
        ok, issues = arcard.plan_issues(dr["분할"], self.card["회수 계획 추천"]["금액"], cuts, self.card["회수 기한"]["오늘"])
        self.assertTrue(ok, issues)
        self.assertIn("회당 부담 기준액", dr["기준"])

    def test_plan_matches_or_needs_reason(self):
        pre = self.s.processor.plan_prefill(self.cd)
        ok = ev(3, "작업결정", {"work_id": self.cd, "decision": "이행", "decided_by": "채권관리팀", "note": "",
                               "recovery_plan": pre})
        s = build(self.ok, ok)
        self.assertEqual(json.loads(s.work(self.cd)["detail"])["회수계획"]["추천"], pre)
        self.assertEqual(s.processor.ai_agreement()["회수 계획"], {"같음": 1, "전체": 1})
        bad = ev(3, "작업결정", {"work_id": self.cd, "decision": "이행", "decided_by": "채권관리팀", "note": "",
                                "recovery_plan": "100000@2026-07-31"})
        with self.assertRaises(WorkflowError):
            build(self.ok, bad)

    def test_recon_check_on_plan(self):
        pre = self.s.processor.recon_prefill(self.cd)
        self.assertEqual(pre["AR-D00144"]["결과"], "입금 기록 누락")
        e = ev(3, "작업결정", {"work_id": self.cd, "decision": "이행", "decided_by": "채권관리팀", "note": "",
                              "recovery_plan": self.s.processor.plan_prefill(self.cd), "recon_checks": "*=추천대로"})
        s = build(self.ok, e)
        self.assertIn("AR-D00144", json.loads(s.work(self.cd)["detail"])["대사확인"])
        self.assertEqual(s.processor.ai_agreement()["대사 확인"]["전체"], 1)

    def test_ai_brief_checked(self):
        def fake_call(system, prompt, schema):
            return {"cards": [{"unit": "D-048", "brief": ["상계 권장", "x"]}]}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "AI_MODE", "gemini"), \
                mock.patch.object(config, "AI_CACHE_DIR", Path(d)):
            res = arcard.plan_judge([self.card], call=fake_call)
        self.assertEqual(res["recs"][0]["출처"], "규칙 문장")  # 상계 권유는 버림
        self.assertTrue(res["dropped"])


if __name__ == "__main__":
    unittest.main()
