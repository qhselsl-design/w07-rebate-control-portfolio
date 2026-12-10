"""진단 판 화면(w07/diag_panels_html.py) — 사용자가 고른 예상 화면 모양(판·배지·작은 표·주의 한 줄)."""
import unittest

from w07 import diag_panels_html as h
from tests.test_diag_panels import _ready  # noqa: F401  (같은 준비 조건)


class ShortTest(unittest.TestCase):
    def test_short_amounts(self):
        self.assertEqual(h.short("17억 995만 원"), "17.1억")
        self.assertEqual(h.short("1358억 7,413만 원"), "1,359억")
        self.assertEqual(h.short("3억 9,310만 원"), "3.93억")
        self.assertEqual(h.short("2,281만 원"), "2,281만")
        self.assertEqual(h.short("-7.7%"), "−7.7%")
        self.assertEqual(h.short("T0-1"), "T0-1")


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from w07 import diag_panels
        cls.ps = diag_panels.panels()
        cls.html = h.page(cls.ps)

    def test_one_card_per_panel_with_grade_pills(self):
        import re
        self.assertEqual(self.html.count('<div class="pn'), len(self.ps))       # 세부 판 (요약은 카드)
        self.assertEqual(self.html.count('class="pn key"'), 1)            # 판 3만 강조
        self.assertIn('pill ok"', self.html)
        self.assertEqual(re.findall(r'class="pill[^"]*"[^>]*>T\d', self.html), [])   # 배지에 카드 코드 없음 (12/08)

    def test_cards_with_detail_buttons(self):
        """12/08 사용자: 진단 요약 = 정책 선택 진단 카드처럼 제목 + 굵은 한 줄, '세부 확인'을 누르면 그 판(표·그래프)이 열림."""
        self.assertEqual(self.html.count('class="rw '), len(self.ps))      # 12/10: 결론 줄 (확정 → 가설 → 판단 보류)
        self.assertEqual(self.html.count(">세부 확인 ▾</button>"), len(self.ps))
        for p in self.ps:
            n = p["번호"]
            self.assertIn(f'aria-controls="dp-{n}"', self.html)
            self.assertIn(f'<div class="pd" id="dp-{n}" hidden>', self.html)      # 처음엔 닫힘
        self.assertIn("장려율–다음 달 실적 상관 +0.07", self.html)
        self.assertNotIn("한눈에 보기", self.html)                          # 12/10: 한눈 그래프는 각 세부로
        i = [self.html.index(t) for t in ("확정 — ", "가설 — ", "판단 보류 — ")]
        self.assertEqual(i, sorted(i))
        self.assertLess(self.html.index('aria-controls="dp-3"'), self.html.index('id="dp-3"'))   # 세부는 그 줄 바로 아래
        self.assertLess(self.html.index('id="dp-3"'), self.html.index('aria-controls="dp-4"'))

    def test_charts_only_carry_table_numbers(self):
        """그래프 숫자는 판 표에 나온 값 그대로 (새로 지어내지 않음)."""
        import json
        from w07 import diag_charts as C
        self.assertEqual((C.won("3억 1,455만 원"), C.won("2,281만 원"), C.num("−7.7%"), C.num("+3.35%")), (31455, 2281, -7.7, 3.35))
        P = {p["번호"]: p for p in self.ps}
        ov = C.overview(self.ps)
        self.assertEqual(len(ov), 4)
        burden = [C.num(r[2]) for r in P[3]["표3"]["행"]]
        self.assertEqual(ov[1]["계열"]["장려금 ÷ 매출총이익"], burden)
        det = C.by_panel(self.ps)
        self.assertEqual(sorted(det), [p["번호"] for p in self.ps])                 # 판마다 그래프
        self.assertEqual(det[7][0]["계열"]["곳 수"], [float(v) for v in P[7]["그래프"]["계열"]["곳 수"]])
        self.assertTrue(all(len(v) == 2 for v in det.values()))                  # 12/10: 판마다 그래프 2개
        n = sum(1 for v in det.values() for c in v if c["종류"] != "범위")
        self.assertEqual(self.html.count("data-c="), n)
        self.assertIn("chart.umd.min.js", self.html)
        rg = det[6][0]
        self.assertEqual((rg["종류"], rg["값"], rg["범위"]), ("범위", 0.072, [-0.05, 0.19]))   # 판 6 표2 그 줄 그대로
        for c in ov + [c for v in det.values() for c in v if c["종류"] != "범위"]:
            self.assertTrue(all(x is not None for vs in c["계열"].values() for x in vs), c["제목"])
            json.dumps(c, ensure_ascii=False)

    def test_summary_result_then_ai_read(self):
        """12/08 사용자: 진단 요약 = 판마다 '분석 결과' → 'AI 해석'(무슨 뜻 → 대응). 예: 장려율을 올려도 실적이 늘지 않음 → 실적 증가율 연동."""
        from w07 import diag_interpret as di
        self.assertTrue(all(p.get("요약") for p in self.ps))
        r = di.read_panels(self.ps)
        self.assertEqual(sorted(r["reads"]), [p["번호"] for p in self.ps])
        self.assertTrue(r["check"]["ok"], r["check"]["problems"])
        html = h.page(self.ps, reads=r)
        self.assertEqual(html.count("<b>AI 해석</b>"), len(self.ps))
        self.assertEqual(html.count("<b>대응</b>"), len(self.ps))
        self.assertIn("장려율을 올려도 실적이 늘지 않음", html)               # 세부 판 핵심·요약 글
        self.assertIn("실적 증가율", r["reads"][6][1])
        self.assertLess(html.index("진단 요약"), html.index("1 대리점 특성"))

    def test_read_check_catches_bad_ai(self):
        from w07 import diag_interpret as di
        inp = di.read_inputs(self.ps)
        bad = [dict(번호=x["번호"], 해석="장려금이 이익의 99.9%를 가져갑니다", 대응="지급을 줄입니다") for x in inp]
        ck = di.check_reads(bad, inp)
        self.assertFalse(ck["ok"])
        self.assertTrue(any("99.9%" in p for p in ck["problems"]))
        self.assertTrue(any("확인이 아님" in p for p in ck["problems"]))        # 판단 보류인데 단정
        bad = [dict(번호=x["번호"], 해석=("장려율을 올려도 실적이 늘지 않습니다" if x["등급"] == "가설" else "G-01 제품의 이익률이 낮습니다"),
                    대응=di.READ_RULES.get(x["번호"], ("", "확인합니다"))[1]) for x in inp]
        probs = di.check_reads(bad, inp)["problems"]
        self.assertTrue(any("가설인데 단정" in p for p in probs))               # 12/09: 판 6 가설을 단정한 Gemini 답
        self.assertTrue(any("제품 이야기가 아님" in p for p in probs))          # 12/09: G-01 판에 '특정 제품군'

    def test_ai_read_plus_rule_response(self):
        """12/09 사용자: 해석은 AI(판의 숫자 포함), 대응은 규칙 문장(READ_RULES). 숫자 없는 대응을 AI가 쓰지 않음."""
        import tempfile
        from pathlib import Path
        from unittest import mock
        from w07 import ai, config, diag_interpret as di
        inp = di.read_inputs(self.ps)
        fake = {"reads": [dict(번호=x["번호"], 해석=f"{x['분석']} 결과는 이렇게 읽힐 수 있습니다.") for x in inp]}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(config, "AI_MODE", "gemini"),                 mock.patch.object(config, "AI_CACHE_DIR", Path(t)), mock.patch.object(ai, "_call", return_value=fake) as call:
            r = di.read_panels(self.ps)
        self.assertEqual(call.call_args_list[0][0][2], di.READ_SCHEMA)               # 첫 호출 = 해석 (그 뒤 카드용 요약 호출, 팀원 12/09)
        self.assertNotIn("대응", di.READ_SCHEMA["properties"]["reads"]["items"]["properties"])
        self.assertTrue(r["check"]["ok"], r["check"]["problems"])
        self.assertEqual(r["source"], "해석 Gemini · 대응 규칙 문장")
        for x in inp:
            self.assertIn("읽힐 수 있습니다", r["reads"][x["번호"]][0])
            self.assertEqual(r["reads"][x["번호"]][1], di.READ_RULES[x["번호"]][1])

    def test_g01_rows_marked_and_bars_for_rates(self):
        self.assertIn('class="g01"', self.html)
        self.assertEqual(self.html.count('class="hot"'), 0)               # 예전 CSS 막대는 그래프로 바뀜 (12/08)
        self.assertNotIn(" 원<", self.html)                                # 금액은 한 단위로 줄임


@unittest.skipUnless(_ready(), "통합표·원본 없음")
class RunTest(unittest.TestCase):
    def test_one_command_makes_screen_report_and_panels(self):
        """명령 하나(diag_run)로 화면·문서·판 JSON을 같은 카드에서 만든다. 화면 맨 위에 분석별 진단 요약 (12/08: AI 해석 글 대신)."""
        import json
        import tempfile
        from pathlib import Path
        from w07 import diag_run
        with tempfile.TemporaryDirectory() as t:
            r = diag_run.run(Path(t), day="20990101")
            self.assertTrue(all(p.is_file() for p in r["files"].values()))
            html = r["files"]["화면"].read_text(encoding="utf-8")
            self.assertIn("<b>AI 해석</b>", html)
            self.assertLess(html.index("진단 요약"), html.index("1 대리점 특성"))
            j = json.loads(r["files"]["판"].read_text(encoding="utf-8"))
            self.assertEqual(len(j["판"]), 8)
            self.assertTrue(j["해석검증"])


if __name__ == "__main__":
    unittest.main()
