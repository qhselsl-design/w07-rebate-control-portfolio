"""11/30 상계 뒤 남는 90일 초과 채권의 회수 계획 (AI 초안 → 코드 검사 → 채권관리팀 확정, [가정] G51)."""
import json
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from tests.test_workflow import build  # noqa: E402
from w07 import arcard  # noqa: E402

D1, D2, T = "2026-07-24", "2026-08-24", "2026-07-01"


class Schedule(unittest.TestCase):
    def test_default_half_by_first_cutoff(self):
        s = arcard.default_schedule(25_314_743, D1, D2)
        self.assertEqual(sum(x["금액"] for x in s), 25_314_743)
        self.assertGreaterEqual(s[0]["금액"] * 2, 25_314_743)
        self.assertEqual([x["기한"] for x in s], [D1, D2])

    def test_check_rules(self):
        ok = [{"기한": "2026-07-20", "금액": 600}, {"기한": D2, "금액": 400}]
        self.assertTrue(arcard.check_schedule(ok, 1000, D1, D2, T))
        self.assertIsNone(arcard.check_schedule(ok, 999, D1, D2, T))  # 합계 다름
        self.assertIsNone(arcard.check_schedule([{"기한": D2, "금액": 1000}], 1000, D1, D2, T))  # 1차 절반 미만
        self.assertIsNone(arcard.check_schedule([{"기한": "2026-09-30", "금액": 1000}], 1000, D1, D2, T))  # 최종 기한 넘음
        self.assertIsNone(arcard.check_schedule([{"기한": D2, "금액": 1000}], 1000, D1, None, T))  # 회수 계획 확인: 마감까지 전액

    def test_rescale_keeps_dates(self):
        s = arcard.rescale([{"기한": D1, "금액": 600}, {"기한": D2, "금액": 400}], 2000, D1, D2)
        self.assertEqual(s, [{"기한": D1, "금액": 1200}, {"기한": D2, "금액": 800}])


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
        md = arcard.plan_letter_md(c, {}, arcard.default_schedule(25_314_743, D1, D2), 3_888_097)
        self.assertIn("남는 대금 **25,314,743원**", md)
        self.assertIn("**3,888,097원**을 위 대금과 상계", md)
        self.assertIn("송금할 금액은 없습니다", md)
        self.assertNotIn("입금 기록 없음", md)  # 대외 문서에는 내부 대사 사정을 쓰지 않음
        inner = arcard.plan_letter_md(c, {}, arcard.default_schedule(25_314_743, D1, D2), 3_888_097, "메모", internal=True)
        self.assertIn("입금 기록 없음", inner)
        self.assertIn("연체율 · 장기연체율", inner)
        self.assertIn("초안 · 대리점 확인 전", md)


if __name__ == "__main__":
    unittest.main()
