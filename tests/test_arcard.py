"""채권 카드 (11/27, G48·G49): 대사(X4·X5) · 지표 · 예외 · AI 추천 미리 채움 · 상계 처리 내역 · 상계 통지서.
실행: python -m unittest discover -s tests -t .
"""
import json
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from tests.test_ar_plan import BEFORE, co
from tests.test_workflow import build
from w07 import arcard, config, report
from w07.workflow import WorkflowError


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


def cards_of(s, wid="CO-0001"):
    return json.loads(s.one("SELECT facts_json FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))["facts_json"])


class TestCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build()
        cls.p = cls.s.processor
        cls.cards = {c["단위"]: c for c in cards_of(cls.s)}

    def test_recon_matches_x4_x5(self):
        rc, x4 = arcard.recon([r for r in self.p.ds.receivables if r.agency_id != "NONE"], self.p.deposits)
        kinds = Counter(v["유형"] for v in rc.values() if v["유형"])
        self.assertEqual(kinds, {"입금 기록 없음": 42, "입금이 더 적음": 19, "입금이 더 많음": 13})
        self.assertEqual(len(x4), 10)

    def test_group_card_metrics(self):
        g = self.cards["G-01"]
        self.assertEqual(g["대리점"], ["D-011", "D-024", "D-037"])
        self.assertEqual((g["장려금"], g["상계가능"], g["미회수 잔액"]), (3_888_097, 3_888_097, 48_481_080))
        self.assertEqual((g["90일 초과 잔액"], g["장기연체율%"], g["연체율%"], g["회수율%"]), (29_202_840, 60, 100, 65))
        self.assertEqual(g["연령분석"]["90 초과"], 29_202_840)
        self.assertEqual(g["기준일"], "2026-06-30")
        # 계좌번호는 넣지 않음(G35). 11/29: 부서 신호의 '정산계좌 변경' 같은 낱말은 되고, 번호 모양만 막는다
        self.assertIsNone(re.search(r"\d{3}-\d{2,6}-\d{4,6}", json.dumps(g, ensure_ascii=False)))
        self.assertTrue(g.get("부서 신호"))  # 11/29 결재와 같은 방식: 다른 부서의 눈에 띄는 사실도 AI 재료로

    def test_exceptions_only_where_meaningful(self):
        has = {k for k, c in self.cards.items() if c["예외"]}
        self.assertEqual(has, {"D-001", "D-018", "D-026", "D-038", "D-042", "D-044", "G-01"})
        self.assertIn("AR-D00108", self.cards["G-01"]["예외"][0]["사실"])

    def test_prefill_and_reason_against_recommendation(self):
        self.assertIn("G-01=전액 상계", self.p.ar_prefill("CO-0001"))
        build(*BEFORE, co(6, "*=전액 상계", note=""))  # 추천 그대로면 사유 없이
        with self.assertRaises(WorkflowError):
            build(*BEFORE, co(6, "D-018=그대로 지급;*=전액 상계", note=""))

    def test_offset_lines_oldest_first(self):
        s = build(*BEFORE, co(6, "*=전액 상계", note=""))
        g = json.loads(s.work("CO-0001")["detail"])["상계결정"]["G-01"]
        self.assertEqual(sum(x["금액"] for x in g["상계 내역"]), 3_888_097)
        d11 = [x for x in g["상계 내역"] if x["장려금"] == "RB-00054"]
        self.assertEqual(d11, sorted(d11, key=lambda x: x["만기일"]))
        self.assertEqual(g["추천"], "전액 상계")

    def test_letter_has_no_internal_words(self):
        s = build(*BEFORE, co(6, "*=전액 상계", note=""))
        g = json.loads(s.work("CO-0001")["detail"])["상계결정"]["G-01"]
        lines = [x for x in g["상계 내역"] if x["장려금"] == "RB-00054"]
        text = arcard.offset_letter("금강상사11", "D-011", 1_373_515, lines, "2026-08-04", "2026-06")
        self.assertEqual(report.letter_hits(text), [])
        self.assertIn("1,373,515원", text)

    def test_signals_get_recon_line(self):
        sig = json.loads(self.s.one("SELECT facts_json FROM ai_signal WHERE work_id='AP-0003' ORDER BY signal_id DESC")["facts_json"])
        ar = " ".join(l["text"] for l in sig["단위"][0]["cards"]["채권관리팀"])
        self.assertIn("입금·채권 대사 차이", ar)


class TestCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cards = cards_of(build())
        cls.by = {c["단위"]: c for c in cls.cards}

    def got(self, unit, **kw):
        a = {"unit": unit, "brief": ["미회수 2,450,269원 확인"], "choice": "전액 상계", "cite": []}
        a.update(kw)
        return {"cards": [a]}

    def rec(self, got, unit):
        return next(r for r in arcard.check(self.cards, got)[0] if r["단위"] == unit)

    def test_exception_allows_other_choice(self):
        r = self.rec(self.got("D-042", choice="그대로 지급", cite=["D-042-E1"]), "D-042")
        self.assertEqual((r["추천"], r["출처"]), ("그대로 지급", "AI"))

    def test_no_exception_reverts_to_baseline(self):
        r = self.rec(self.got("D-028", choice="그대로 지급", brief=["확인"]), "D-028")
        self.assertEqual(r["추천"], "전액 상계")

    def test_partial_amount_limit(self):
        r = self.rec(self.got("D-042", choice="일부 상계", amount=999_999_999, cite=["D-042-E1"]), "D-042")
        self.assertEqual(r["추천"], "전액 상계")

    def test_brief_numbers_and_words(self):
        r = self.rec(self.got("D-042", brief=["미회수 99,999,999원"]), "D-042")
        self.assertNotIn("99,999,999", " ".join(r["브리핑"]))
        r = self.rec(self.got("D-042", brief=["횡령 정황"]), "D-042")
        self.assertNotIn("횡령", " ".join(r["브리핑"]))

    def test_gemini_path_saved_answer(self):
        calls = []

        def fake_call(system, prompt, schema):
            calls.append(1)
            self.assertNotIn("금강상사", prompt)
            return self.got("D-042", choice="그대로 지급", cite=["D-042-E1"])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "AI_MODE", "gemini"), \
                mock.patch.object(config, "AI_CACHE_DIR", Path(d)):
            r1, r2 = arcard.judge(self.cards, call=fake_call), arcard.judge(self.cards, call=fake_call)
        self.assertEqual((r1["status"], r2["status"], len(calls)), ("AI", "저장한 답", 1))


if __name__ == "__main__":
    unittest.main()
