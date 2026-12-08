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
        self.assertEqual(self.html.count('<div class="pn'), len(self.ps) + 1)   # 맨 위 진단 요약 + 판
        self.assertEqual(self.html.count('class="pn key"'), 1)            # 판 3만 강조
        self.assertIn('pill ok">T0-1 확정', self.html)
        self.assertEqual(self.html.count('class="wn"'), len(self.ps) + 1)

    def test_summary_result_then_ai_read(self):
        """12/08 사용자: 진단 요약 = 판마다 '분석 결과' → 'AI 해석'(무슨 뜻 → 대응). 예: 장려율을 올려도 실적이 늘지 않음 → 실적 증가율 연동."""
        from w07 import diag_interpret as di
        self.assertTrue(all(p.get("요약") for p in self.ps))
        r = di.read_panels(self.ps)
        self.assertEqual(sorted(r["reads"]), [p["번호"] for p in self.ps])
        self.assertTrue(r["check"]["ok"], r["check"]["problems"])
        html = h.page(self.ps, reads=r)
        self.assertEqual(html.count("분석 결과:"), len(self.ps))
        self.assertEqual(html.count("AI 해석:"), len(self.ps))
        self.assertIn("장려율을 올려도 실적이 늘지 않음", html)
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

    def test_g01_rows_marked_and_bars_for_rates(self):
        self.assertIn('class="g01"', self.html)
        self.assertEqual(self.html.count('class="hot"'), 1 + 1)           # 판 7 G-01 구간 + 판 3 마지막 반기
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
            self.assertIn("AI 해석:", html)
            self.assertLess(html.index("진단 요약"), html.index("1 대리점 특성"))
            j = json.loads(r["files"]["판"].read_text(encoding="utf-8"))
            self.assertEqual(len(j["판"]), 8)
            self.assertTrue(j["해석검증"])


if __name__ == "__main__":
    unittest.main()
