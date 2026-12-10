"""AI 부서 신호 종합 판단 (11/27): 부서 칸(사실만) → AI 종합 → 코드 검사 → 각 부서 업무로 자동 전달.
실행: python -m unittest discover -s tests -t .
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_workflow import build
from w07 import config, signals


def latest(s, wid):
    return s.one("SELECT * FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))


class TestCollect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build()
        cls.g = next(u for u in json.loads(latest(cls.s, "AP-0003")["facts_json"])["단위"] if u["unit"] == "G-01")

    def test_group_judged_once(self):
        self.assertEqual(sorted(self.g["members"]), ["D-011", "D-024", "D-037"])
        self.assertEqual(self.g["floor"], "주의")  # 영업임원 결재·채권·입금 정황 → 바닥선

    def test_cards_hold_facts_from_each_department(self):
        cards = self.g["cards"]
        for d in ("영업지원팀", "마스터관리", "채권관리팀", "회계팀", "내부통제", "업무 흐름"):
            self.assertIn(d, cards)
        acc = " ".join(l["text"] for l in cards["회계팀"])
        self.assertIn("DP-00013", acc)
        self.assertIn("DP-00014", acc)
        self.assertIn("15건 22,238,349원", cards["내부통제"][0]["text"])
        self.assertTrue(any("CO-0001" in l["text"] for l in cards["업무 흐름"]))

    def test_fallback_overlap_and_delivery(self):
        res = {u["unit"]: u for u in json.loads(latest(self.s, "AP-0003")["result_json"])}
        self.assertEqual(res["G-01"]["level"], "높음")
        # 계좌 사용 사유는 영업지원팀(소명)으로, 회수는 열린 채권 협의(CO-0001)로 자동 전달
        ap = [(d["unit"], d["task"]) for d in signals.deliveries(self.s, "AP-0003")]
        self.assertIn(("G-01", "다른 대리점 계좌 입금 사유 확인 (소명 질문)"), ap)
        co = [(d["unit"], d["dept"]) for d in signals.deliveries(self.s, "CO-0001")]
        self.assertIn(("G-01", "채권관리팀"), co)

    def test_single_signal_has_no_task(self):
        res = json.loads(latest(self.s, "AP-0001")["result_json"])  # 12/07 연체 단독 건은 정상 묶음으로
        lone = [u for u in res if not u["tasks"]
                and any("채권협의필요" in self.s.claim_eval(r["rebate_id"])["flags"]
                        for r in self.s.q("SELECT rebate_id FROM claim WHERE agency_id=? AND period_ym='2026-06'", (u["unit"],)))]
        self.assertTrue(lone)
        self.assertTrue(all(u["level"] == "주의" for u in lone))  # 90일 초과 연체(신호) 단독은 바닥선 '주의'

    def test_original_cannot_be_changed(self):
        with self.assertRaises(Exception):
            self.s.x("UPDATE ai_signal SET status='x'")


class TestCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s = build()
        cls.facts = json.loads(latest(s, "AP-0003")["facts_json"])
        cls.ids = [l["id"] for ls in cls.facts["단위"][0]["cards"].values() for l in ls]

    def ans(self, **kw):
        a = {"unit": "G-01", "level": "높음", "why": "관계 + 다른 계좌 입금 + 90일 초과 겹침", "cites": self.ids[:2],
             "tasks": [{"dept": "영업지원팀", "task": "DP-00013 입금 계좌 사유 확인", "cites": []}]}
        a.update(kw)
        return {"units": [a]}

    def test_good_answer_kept(self):
        units, dropped = signals.check(self.facts, self.ans())
        self.assertEqual((units[0]["level"], units[0]["source"]), ("높음", "AI"))
        self.assertEqual(dropped, [])

    def test_floor(self):
        units, dropped = signals.check(self.facts, self.ans(level="낮음"))
        self.assertEqual(units[0]["level"], "주의")
        self.assertTrue(dropped)

    def test_invented_cite_and_number(self):
        units, _ = signals.check(self.facts, self.ans(cites=["G-01#999"]))
        self.assertEqual(units[0]["source"], "규칙 문장")  # 근거 없는 위험 판단
        units, _ = signals.check(self.facts, self.ans(why="미회수 99,999,999원 겹침"))
        self.assertNotIn("99,999,999", units[0]["why"])

    def test_forbidden_word_and_bad_dept(self):
        units, _ = signals.check(self.facts, self.ans(why="횡령 정황 겹침",
                                                     tasks=[{"dept": "자금팀", "task": "확인", "cites": []}]))
        self.assertNotIn("횡령", units[0]["why"])
        self.assertEqual(units[0]["tasks"], [])

    def test_gemini_path_with_saved_answer(self):
        calls = []

        def fake_call(system, prompt, schema):
            calls.append(prompt)
            self.assertNotIn("금강상사", prompt)  # 이름은 보내지 않음(G35)
            return self.ans()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "AI_MODE", "gemini"), \
                mock.patch.object(config, "AI_CACHE_DIR", Path(d)):
            r1 = signals.judge(self.facts, call=fake_call)
            r2 = signals.judge(self.facts, call=fake_call)
        self.assertEqual((r1["status"], r2["status"]), ("AI", "저장한 답"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(r2["units"][0]["level"], "높음")


if __name__ == "__main__":
    unittest.main()
