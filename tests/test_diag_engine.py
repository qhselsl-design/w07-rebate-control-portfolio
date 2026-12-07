"""경영진 진단 비교 엔진 (w07/diag_engine.py) — 정답지 시험.

손으로 찾은 진단(D1~D11, docs/진단축_설정표 §8 · 경영진질문표 v1.1)을 엔진이 같은 숫자로 다시 내는지 본다.
"""
import unittest
from unittest import mock

from w07 import diag_engine as de, policy

STATUS = {"확인됨", "이상 없음", "확인할 거리", "현업 질문", "자료 없음"}


@unittest.skipUnless(policy.available(), "정책 계산용 원본 없음")
class DiagEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = de.run()
        cls.q = {q["id"]: q for q in cls.res["questions"]}

    def v(self, qid):
        return self.q[qid]["값"]

    def test_config_wired(self):
        """질문표 설정의 계산 이름이 모두 엔진에 있고, 22개 질문이 모두 답을 낸다."""
        qs = de.config()["questions"]
        self.assertEqual(len(qs), 22)
        self.assertTrue(all(q["calc"] in de.CALCS for q in qs))
        self.assertEqual(sum(q["priority"] == "상" for q in qs), 6)
        for q in self.res["questions"]:
            self.assertIn(q["상태"], STATUS, q["id"])
            self.assertTrue(q["답"], q["id"])

    def test_profit_d1_d2_d9(self):
        v = self.v("Q1-1")
        self.assertAlmostEqual(v["장려금_매출총이익"], 0.648, places=3)
        self.assertEqual(round(v["채널이익"] / 10_000), 12_666)
        self.assertAlmostEqual(v["이익률_최소"], 0.0252, places=4)
        self.assertAlmostEqual(v["이익률_최대"], 0.0861, places=4)
        self.assertIn("추정", " ".join(self.q["Q1-1"]["표시"]))
        c = self.v("Q1-2")
        self.assertAlmostEqual(c["기울기"], -0.0081, places=4)
        self.assertGreater(c["r2"], 0.98)
        if "전환신호" in c:                       # 구매 자료가 있을 때만
            self.assertFalse(c["전환신호"])

    def test_growth_d5_d7_d8(self):
        g = self.v("Q2-1")
        self.assertAlmostEqual(g["직거래"], 0.084, places=3)
        self.assertAlmostEqual(g["대상"], -0.004, places=3)
        self.assertEqual(g["단위수"], 38)
        self.assertAlmostEqual(g["중앙값"], -0.099, places=3)
        self.assertEqual((g["영초과"], g["시장초과"]), (10, 8))
        self.assertAlmostEqual(self.v("Q2-3")["차이"], -0.0271, places=4)
        self.assertAlmostEqual(self.v("Q2-2")["상관"], -0.003, places=3)
        self.assertIn("효과 없음 확정 아님", self.q["Q2-2"]["표시"])

    def test_fairness_d3(self):
        s = self.v("Q3-1")
        self.assertAlmostEqual(s["제외_최소"], 0.1103, places=4)
        self.assertAlmostEqual(s["g01_최대"], 0.1680, places=4)
        r = self.q["Q3-2"]
        self.assertEqual(r["상태"], "확인할 거리")
        self.assertIn("정황이며 부정 판단 아님 (M6)", r["표시"])
        self.assertAlmostEqual(self.v("Q3-3")["상위5"], 0.189, places=3)

    def test_collection_d10(self):
        h = self.v("Q4-1")
        self.assertEqual((h["곳수"], h["단위수"], h["연체잔액"]), (29, 27, 257_075_844))
        o = self.v("Q4-2")
        self.assertAlmostEqual(o["대리점"]["비율"], 0.137, places=3)
        self.assertAlmostEqual(o["직거래"]["비율"], 0.056, places=3)
        c = self.v("Q4-3")
        self.assertEqual(c["합계"], 150_501_639)
        self.assertAlmostEqual(c["상위10"], 0.79, places=2)

    def test_controls(self):
        self.assertEqual(self.q["Q5-1"]["상태"], "이상 없음")
        self.assertEqual(self.q["Q5-3"]["상태"], "이상 없음")
        self.assertEqual(self.v("Q5-2")["승인자"], {"영업지원팀": 196})
        self.assertIn("C안은 확정 정책이 아니라 시뮬레이션 (지금은 재량 지급)", self.q["Q5-4"]["표시"])

    def test_data_trust_and_handoff(self):
        self.assertEqual(self.q["Q6-1"]["상태"], "이상 없음")
        self.assertEqual({x["대리점"] for x in self.v("Q7-2")["다름"]}, {"D-024"})
        self.assertEqual(self.q["Q7-3"]["상태"], "현업 질문")
        s = self.q["Q7-1"]
        if s["상태"] != "자료 없음":             # 출고 파일은 저장소 사본에 없음
            self.assertEqual(s["값"]["연결"], 0)
            self.assertEqual(s["상태"], "현업 질문")

    def test_scan_finds_g01_and_drops_d11(self):
        """자동 훑기: G-01 장려율은 확정으로 다시 찾고, G-01 주문 증가(D11)는 버린 신호."""
        c = {(x["묶음"], x["지표"]): x for x in self.res["scan"]["candidates"] if x["종류"] == "묶음"}
        self.assertEqual(c[("G-01 (관련자 그룹)", "장려율")]["등급"], "확정")
        self.assertEqual(c[("G-01 (관련자 그룹)", "주문 증감(26H1÷25H1)")]["등급"], "버린 신호")
        self.assertIn("작은 묶음 (R3)", c[("G-01 (관련자 그룹)", "장려율")]["표시"])
        singles = [x for x in self.res["scan"]["candidates"] if x["종류"] == "대리점"]
        self.assertFalse([x for x in singles if x["지표"].startswith("주문 증감")])   # R3: 대리점 하나 주문 비교 안 함
        skipped = {(x["묶음"], x["지표"]) for x in self.res["scan"]["제외"]}
        self.assertIn(("30일 초과 연체 보유", "연체 잔액÷청구"), skipped)             # R8

    def test_judge_rule(self):
        big = de._judge()["amount_ratio"] * de.facts()["d"]["tot_r"] + 1
        self.assertEqual(de.judge(False, big, True), "버린 신호")
        self.assertEqual(de.judge(True, big, True), "확정")
        self.assertEqual(de.judge(True, big, None), "가설")       # R11 반복 확인 불가 → 가설까지
        self.assertEqual(de.judge(True, 1, True), "가설")

    def test_missing_file_is_reported(self):
        real = de._read
        with mock.patch.object(de, "_read", lambda k: None if k == "cash" else real(k)):
            a = de.answer("Q4-4")
        self.assertEqual(a["상태"], "자료 없음")


if __name__ == "__main__":
    unittest.main()
