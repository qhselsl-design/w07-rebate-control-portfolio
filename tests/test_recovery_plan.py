"""11/30 상계 뒤 남는 90일 초과 채권의 회수 계획 (AI 초안 → 코드 검사 → 채권관리팀 확정, [가정] G54)."""
import json
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from tests.test_workflow import build  # noqa: E402
from w07 import arcard  # noqa: E402


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


T = "2026-07-01"
CUTS = ["2026-07-24", "2026-08-24", "2026-09-23", "2026-10-23", "2026-11-23", "2026-12-23"]  # 회차 마감 6개 (예시)
D1, D2 = CUTS[0], CUTS[1]


class Schedule(unittest.TestCase):
    def test_default_spreads_over_three_runs(self):
        s = arcard.default_schedule(25_314_743, CUTS)
        self.assertEqual(sum(x["금액"] for x in s), 25_314_743)
        self.assertEqual([x["기한"] for x in s], CUTS[:3])
        self.assertFalse(arcard.is_long(s, CUTS))

    def test_check_rules(self):
        ok = [{"기한": "2026-07-20", "금액": 600}, {"기한": D2, "금액": 400}]
        self.assertTrue(arcard.check_schedule(ok, 1000, CUTS, T))
        self.assertIsNone(arcard.check_schedule(ok, 999, CUTS, T))  # 합계 다름
        self.assertIsNone(arcard.check_schedule([{"기한": D2, "금액": 1000}], 1000, CUTS, T))  # 첫 회수가 1회차 밖
        self.assertIsNone(arcard.check_schedule([{"기한": "2027-01-30", "금액": 1000}], 1000, CUTS, T))  # 상한 넘음
        gap = [{"기한": D1, "금액": 500}, {"기한": CUTS[2], "금액": 500}]  # 2회차 빔
        out, why = arcard.plan_issues(gap, 1000, CUTS, T)
        self.assertIsNone(out)
        self.assertIn("2회차", why[0])
        self.assertIsNone(arcard.check_schedule([{"기한": D2, "금액": 1000}], 1000, [D1], T))  # 회수 계획 확인: 마감까지 전액

    def test_long_plan_six_runs(self):
        six = [{"기한": d, "금액": 100} for d in CUTS]
        self.assertTrue(arcard.check_schedule(six, 600, CUTS, T))
        self.assertTrue(arcard.is_long(six, CUTS))

    def test_rescale_keeps_dates(self):
        s = arcard.rescale([{"기한": D1, "금액": 600}, {"기한": D2, "금액": 400}], 2000, CUTS)
        self.assertEqual(s, [{"기한": D1, "금액": 1200}, {"기한": D2, "금액": 800}])

    def test_ai_sum_slip_is_fixed_not_replaced(self):
        d = arcard._plan_from(1000, CUTS, T, [{"기한": D1, "금액": 300}, {"기한": D2, "금액": 300}, {"기한": CUTS[2], "금액": 300}], "m")
        self.assertEqual(d["출처"], "AI (금액만 맞춤)")
        self.assertEqual([x["기한"] for x in d["분할"]], CUTS[:3])
        d = arcard._plan_from(1000, CUTS, T, [{"기한": CUTS[3], "금액": 1000}], "m")
        self.assertEqual(d["출처"], "코드 기본안")
        self.assertTrue(d["문제"])

    def test_retry_uses_ai_again(self):
        import tempfile
        from pathlib import Path
        from w07 import config
        c = {"단위": "D-001", "회수 기한": {"오늘": T, "회차": CUTS}}
        recs = [{"단위": "D-001", "회수 계획 초안": arcard._plan_from(1000, CUTS, T, [{"기한": CUTS[3], "금액": 1000}], "")}]
        old, config.AI_MODE = config.AI_MODE, "gemini"
        old_dir, config.AI_CACHE_DIR = config.AI_CACHE_DIR, Path(tempfile.mkdtemp())  # 실제 AI 저장 폴더를 건드리지 않음
        try:
            fixed = arcard.retry_plans([c], recs, call=lambda *_: {"plans": [{"unit": "D-001", "plan": [
                {"by": D1, "amount": 400}, {"by": D2, "amount": 600}], "plan_memo": ""}]})
        finally:
            config.AI_MODE, config.AI_CACHE_DIR = old, old_dir
        self.assertEqual(fixed, ["D-001"])
        self.assertEqual(recs[0]["회수 계획 초안"]["출처"], "AI (다시 짬)")


class InWorkflow(unittest.TestCase):
    def test_every_unit_has_draft_after_full_offset(self):
        s = build()
        row = s.one("SELECT facts_json, result_json FROM ai_arcard WHERE work_id='CO-0001' ORDER BY card_id DESC LIMIT 1")
        cards = {c["단위"]: c for c in json.loads(row["facts_json"])}
        for r in json.loads(row["result_json"]):
            c = cards[r["단위"]]
            rem = arcard.remaining(c, r["금액"])
            if r["추천"] != "보류" and rem > 0:
                self.assertEqual(sum(x["금액"] for x in r["회수 계획 초안"]["분할"]), rem, r["단위"])
        self.assertEqual(arcard.remaining(cards["G-01"], 3_888_097), 25_314_743)

    def test_letter_has_numbers(self):
        s = build()
        c = next(c for c in json.loads(s.one("SELECT facts_json FROM ai_arcard WHERE work_id='CO-0001' "
                                              "ORDER BY card_id DESC LIMIT 1")["facts_json"]) if c["단위"] == "G-01")
        md = arcard.plan_letter_md(c, {}, arcard.default_schedule(25_314_743, CUTS), 3_888_097)
        self.assertIn("남는 대금 **25,314,743원**", md)
        self.assertIn("**3,888,097원**을 위 대금과 상계", md)
        self.assertIn("송금할 금액은 없습니다", md)
        self.assertNotIn("입금 기록 없음", md)  # 대외 문서에는 내부 대사 사정을 쓰지 않음
        inner = arcard.plan_letter_md(c, {}, arcard.default_schedule(25_314_743, CUTS), 3_888_097, "메모", internal=True)
        self.assertIn("입금 기록 없음", inner)
        self.assertIn("연체율 · 장기연체율", inner)
        self.assertIn("초안 · 대리점 확인 전", md)
        self.assertIn("기한의 이익 상실", md)


if __name__ == "__main__":
    unittest.main()
