"""12/01 결정 화면 틀 통일: 공통 부품(그룹 목록·AI 브리핑·회수 계획 근거)이 화면 없이도 맞게 만들어지는지."""
import unittest

from w07 import ar_view, item_view, ui


class GroupListTest(unittest.TestCase):
    def test_two_groups(self):  # 가짜 데이터 2그룹: 금액 큰 순, 전체 건수·금액 합
        infos = [{"wid": "AP-0003", "group": "G-01", "n": 3, "amt": 3_888_097, "kinds": ["관계 위험"], "rec": "조건부 승인"},
                 {"wid": "AP-0009", "group": "G-02", "n": 2, "amt": 5_000_000, "kinds": ["시점 위험", "관계 위험"], "rec": "승인"}]
        rows, n, amt = item_view.group_rows(infos)
        self.assertEqual([r["group"] for r in rows], ["G-02", "G-01"])
        self.assertEqual((n, amt), (5, 8_888_097))
        self.assertEqual(ui.risk_chips(rows[0]["kinds"]).count("w-chip"), 2)  # 채권 위험 + 지급 적정성 위험


class BriefTest(unittest.TestCase):
    def test_brief_card(self):
        pts = ui.finding_points([{"agency": "D-011", "kind": "관계 위험", "point": "대표자 같음", "check": "관계 확인"}],
                                {"D-011": "금강상사11"}, ["90일 초과 연체 29,202,840원 → 채권 검토가 끝나야 지급"])
        self.assertEqual([p[2] for p in pts], ["R7", "R1·R3"])  # 사실 줄(채권 위험) + AI 확인할 점(관계)
        h = ui.brief_html("조건부 승인", "조건: 소명 회신 제출", pts, [("확인된 사실 2개", "<ul></ul>")])
        self.assertIn("AI 브리핑", h)
        self.assertIn("AI 추천 · 조건부 승인", h)
        self.assertIn("확인할 점 2건", h)

    def test_same_fact_once(self):
        pts = ui.finding_points([{"agency": "D-011", "kind": "관계 위험", "point": "입금계좌 정황 3/13 1,136만원"}], None,
                                ["입금계좌 정황 3/13 1,136만원"])
        self.assertEqual(len(pts), 1)


class PlanBasisTest(unittest.TestCase):
    def test_basis_numbers(self):
        draft = {"분할": [{"기한": "2026-07-31", "금액": 1}] * 4, "출처": "AI", "메모": "기준 회차 수 4회 그대로",
                 "기준": {"월 평균 회수액": 22764496, "회당 부담 기준액": 7588165, "기준액으로 나눈 회차 수": 4}}
        h = ar_view.basis_html(draft, ["c"] * 6)
        for x in ("22,764,496", "7,588,165", "4회", "기준 그대로", "AI 조정 이유"):
            self.assertIn(x, h)


if __name__ == "__main__":
    unittest.main()
