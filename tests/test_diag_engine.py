"""경영진 진단 비교 엔진 (w07/diag_engine.py) — 정답지 시험.

손으로 찾은 진단(D1~D11, docs/진단축_설정표 §8 · 경영진질문표 v1.1)을 엔진이 같은 숫자로 다시 내는지 본다.
"""
import unittest
from unittest import mock

from w07 import diag_engine as de, policy

STATUS = {"확인됨", "이상 없음", "확인할 거리", "현업 질문", "자료 없음", "자료 이상"}   # "계산 오류"는 원본에서 나오면 안 됨


def _has(*keys: str) -> bool:
    """원본 폴더에 그 파일이 있는지. 저장소 사본(data/original)에는 정책 계산용 파일만 있어 업계 비교·승인 권한 문서가 없다."""
    try:
        return all((policy.original_root() / de.FILES[k]).is_file() for k in keys)
    except FileNotFoundError:
        return False


@unittest.skipUnless(policy.available(), "정책 계산용 원본 없음")
class DiagEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = de.run()
        cls.q = {q["id"]: q for q in cls.res["questions"]}

    def v(self, qid):
        return self.q[qid]["값"]

    def test_config_wired(self):
        """질문표 설정의 계산 이름이 모두 엔진에 있고, 42개 질문이 모두 답을 낸다 (v1.2 28개 + 질문표 v2 신규 14개)."""
        qs = de.config()["questions"]
        self.assertEqual(len(qs), 42)
        self.assertTrue(all(q["calc"] in de.CALCS for q in qs))
        self.assertEqual(sum(q["priority"] == "상" for q in qs), 13)
        codes = [q["code"] for q in qs]
        self.assertEqual(len(set(codes)), 42)
        self.assertTrue(all(q["sector"] in de.config()["sectors"] for q in qs))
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

    def test_new_checks_clean_on_original(self):
        """블라인드 1회차 뒤 추가한 점검은 원본에서 모두 이상 없음 (헛경보 없음)."""
        for qid in ("Q1-4", "Q5-5", "Q5-6", "Q5-7", "Q6-3", "Q7-4"):
            self.assertEqual(self.q[qid]["상태"], "이상 없음", qid)

    def test_fixed_rules(self):
        """Q3-1은 하나 빼기로 G-01 세 곳을 이름으로 짚고, Q7-2는 계좌 주인을 특정, 겹침은 G-01 세 곳."""
        self.assertEqual(set(self.q["Q3-1"]["대리점"]), {"D-011", "D-024", "D-037"})
        self.assertEqual(self.v("Q7-2")["다름"][0]["계좌주인"], ["D-011", "D-037"])
        self.assertEqual({x["대리점"] for x in self.res["겹침"]}, {"D-011", "D-024", "D-037"})
        self.assertEqual(self.res["scan"]["오류"], [])

    def test_rebate_row_checks_with_bad_rows(self):
        """중복·반려 지급·마감 전 지급·장려율 100% 초과·빠진 달·부서 밖 승인을 심으면 각 점검이 잡는다."""
        real = de._read
        rows = [dict(r) for r in real("rebate")]
        base = next(r for r in rows if r["agency_id"] == "D-028" and r["period_ym"] == "2026-03")
        dup = dict(base, rebate_id="RB-T1", payment_date="2026-04-21")
        early = next(r for r in rows if r["period_ym"] == "2026-06")
        early.update(approval_status="승인", approver="영업지원팀", payment_date="2026-06-26")
        big = next(r for r in rows if r["agency_id"] == "D-021" and r["period_ym"] == "2026-02")
        big["rebate_amount_krw"] = str(int(big["sales_performance_krw"]) * 2)
        other = next(r for r in rows if r["agency_id"] == "D-048" and r["approval_status"] == "승인")
        other["approver"] = "영업2팀"
        rows = [r for r in rows if not (r["agency_id"] == "D-002" and r["period_ym"] == "2026-04")] + [dup]
        with mock.patch.object(de, "_read", lambda k: tuple(rows) if k == "rebate" else real(k)):
            a = {q: de.answer(q) for q in ("Q5-2", "Q5-5", "Q5-6", "Q5-7", "Q6-3")}
        self.assertIn("D-048", a["Q5-2"]["대리점"])
        self.assertEqual(a["Q5-5"]["대리점"], ["D-028"])
        self.assertIn("RB-T1", a["Q5-6"]["값"]["정기밖"])
        self.assertIn(early["rebate_id"], a["Q5-6"]["값"]["마감전"])
        self.assertIn("D-021", a["Q5-7"]["대리점"])
        self.assertIn("D-002", a["Q6-3"]["대리점"])
        for q in a.values():
            self.assertEqual(q["상태"], "확인할 거리", q["id"])

    @unittest.skipUnless(_has("industry", "approval"), "업계 비교·승인 권한 자료가 원본 폴더에 없음 (데이터룸 04_원본데이터 전체가 필요)")
    def test_v2_sector_answers(self):
        """질문표 v2 신규 질문: 원본으로 직접 계산한 값과 같은지 (docs/진단질문표_경영진기준근거·통제_20261207.md)."""
        c = {q["code"]: q for q in self.res["questions"]}
        self.assertAlmostEqual(c["A0-3"]["값"]["회사"], 0.189, places=3)
        self.assertAlmostEqual(c["A0-3"]["값"]["업계"], 0.23, places=3)
        e = c["A1-1"]["값"]
        self.assertEqual((e["대상수"], e["비대상수"]), (40, 10))
        self.assertAlmostEqual(e["증감"]["비대상"], -0.257, places=3)
        self.assertEqual(c["A1-1"]["상태"], "확인됨")                 # 작은 묶음 → 표본 오차 범위
        o = c["A1-2"]["값"]["연체비율"]
        self.assertAlmostEqual(o["대상"], 0.141, places=3)
        self.assertAlmostEqual(o["비대상"], 0.104, places=3)
        self.assertAlmostEqual(o["직거래"], 0.056, places=3)
        self.assertEqual(c["B1-9"]["값"]["한도"], 2_000_000)
        self.assertTrue(c["B1-9"]["값"]["합산"])
        self.assertLessEqual(c["B1-9"]["값"]["건별최대"], 2_000_000)
        self.assertEqual({o["단위"] for o in c["B1-9"]["값"]["초과"]}, {"G-01"})
        self.assertEqual(c["A3-2"]["값"]["단위수"], 38)
        self.assertEqual(c["A3-3"]["값"]["최대고객"], "C-101")
        self.assertAlmostEqual(c["A3-3"]["값"]["최대고객_증감"], -0.14, places=2)
        self.assertEqual(set(c["A5-2"]["값"]["미취급"]), {"PL-02", "PL-03", "PL-05"})
        self.assertIn("PL-02", c["A5-3"]["값"]["확인필요"])
        b = c["B1-8"]
        self.assertEqual(b["상태"], "확인할 거리")
        self.assertEqual(b["대리점"], ["D-011", "D-024", "D-037"])
        self.assertEqual((len(b["값"]["승인없음"]), len(b["값"]["승인전"])), (5, 1))

    @unittest.skipUnless(_has("industry", "approval"), "업계 비교·승인 권한 자료가 원본 폴더에 없음 (데이터룸 04_원본데이터 전체가 필요)")
    def test_v2_screen_cards(self):
        """경영진 카드 = 섹터 A 7개, 전제(A0 확인할 거리)만 붙고 통제 위험 줄은 없다(12/08). 통제 = 섹터 B 4개."""
        s = self.res["화면"]
        self.assertEqual([x["섹터"] for x in s["경영진"]], ["A0", "A1", "A2", "A3", "A4", "A5", "A6"])
        self.assertEqual([x["섹터"] for x in s["통제"]], ["B1", "B2", "B3", "B4"])
        a2 = next(x for x in s["경영진"] if x["섹터"] == "A2")
        self.assertNotIn("함께볼위험", a2)
        self.assertTrue(any(p.startswith("A0-1") for p in a2["전제"]))
        self.assertIn("B1-8", next(x for x in s["통제"] if x["섹터"] == "B1")["확인할거리"])

    def test_diagnose_has_no_control(self):
        """진단 에이전트 출력(diagnose)은 섹터 A만 — 통제 질문·겹침·관련자 묶음 비교가 없다 (사용자 12/08)."""
        r = de.diagnose()
        self.assertTrue(r["questions"])
        self.assertTrue(all(q["sector"].startswith("A") for q in r["questions"]))
        self.assertNotIn("겹침", r)
        self.assertFalse(any(c["묶음"].startswith("G-01") for c in r["scan"]["candidates"]))
        codes = {q["code"] for q in r["questions"]}
        self.assertNotIn("A2-5", codes)                           # 지급 한도 규모 → 통제 B1-9

    def test_v2_missing_external_file(self):
        real = de._read
        with mock.patch.object(de, "_read", lambda k: None if k == "industry" else real(k)):
            self.assertEqual(de.answer("A0-3")["상태"], "자료 없음")

    def test_calc_error_does_not_stop_run(self):
        with mock.patch.dict(de.CALCS, {"growth": lambda: 1 / 0}):
            a = de.answer("Q2-1")
        self.assertEqual(a["상태"], "계산 오류")

    def test_missing_file_is_reported(self):
        real = de._read
        with mock.patch.object(de, "_read", lambda k: None if k == "cash" else real(k)):
            a = de.answer("Q4-4")
        self.assertEqual(a["상태"], "자료 없음")


if __name__ == "__main__":
    unittest.main()
