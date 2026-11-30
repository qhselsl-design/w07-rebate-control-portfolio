"""11/30 C21 다른 대리점 계좌 입금 판정 보완: 공유 계좌 자기 입금 제외 · 그룹 안/밖 · 반복(6개월 안 2개 달, [가정] G3)."""
import os
import unittest
from datetime import date

os.environ.setdefault("W07_AI_MODE", "가짜")

from w07 import engine, verify  # noqa: E402
from w07.models import Agency, Deposit  # noqa: E402


def ag(aid, acct):
    return Agency(aid, aid, "대표", "000", "주소", acct, True, date(2025, 1, 1))


def dep(did, aid, d, acct, amt=1_000_000):
    return Deposit(did, aid, d, amt, acct, "")


MASTER = {"D-1": ag("D-1", "A1"), "D-2": ag("D-2", "A2"), "D-3": ag("D-3", "SHARED"), "D-4": ag("D-4", "SHARED")}


class Evidence(unittest.TestCase):
    def test_own_shared_account_is_not_evidence(self):
        # D-3이 자기 정산계좌(D-4와 함께 쓰는 계좌)로 입금 → 정황 아님
        ev = engine.deposit_evidence(MASTER, [dep("DP-1", "D-3", date(2026, 3, 1), "SHARED")], date(2026, 7, 1))
        self.assertEqual(ev, [])

    def test_other_agency_account_is_evidence(self):
        ev = engine.deposit_evidence(MASTER, [dep("DP-1", "D-1", date(2026, 3, 1), "A2")], date(2026, 7, 1))
        self.assertEqual([(e.payer_agency, e.account_owners) for e in ev], [("D-1", ("D-2",))])


class Pattern(unittest.TestCase):
    def pat(self, deposits, group_of):
        ev = engine.deposit_evidence(MASTER, deposits, date(2026, 7, 1))
        return engine.deposit_pattern(ev, deposits, group_of, date(2026, 7, 1))

    def test_inside_vs_outside_group(self):
        ds = [dep("DP-1", "D-1", date(2026, 3, 1), "A2")]
        self.assertEqual(self.pat(ds, {"D-1": "G-9", "D-2": "G-9"})["D-1"]["그룹"], "안")
        self.assertEqual(self.pat(ds, {})["D-1"]["그룹"], "밖")

    def test_repeat_needs_two_months_in_window(self):
        one = [dep("DP-1", "D-1", date(2026, 3, 1), "A2"), dep("DP-2", "D-1", date(2026, 3, 20), "A2")]
        self.assertFalse(self.pat(one, {})["D-1"]["반복"])  # 같은 달 두 번은 반복 아님
        two = one + [dep("DP-3", "D-1", date(2026, 5, 2), "A2")]
        self.assertTrue(self.pat(two, {})["D-1"]["반복"])
        old = [dep("DP-1", "D-1", date(2025, 6, 1), "A2"), dep("DP-2", "D-1", date(2025, 8, 1), "A2")]
        self.assertFalse(self.pat(old, {})["D-1"]["반복"])  # 6개월 밖

    def test_outside_repeat_allows_item_hold(self):
        lim, why = verify.handling_limit({"대리점 이력": [{"대리점": "D-1", "입금 정황": {"그룹": "밖", "반복": True,
                                                                                    "달": ["2026-03", "2026-05"]}}]},
                                         {"agency": "D-1"})
        self.assertEqual(lim, 3)
        self.assertIn("그룹 밖", why)

    def test_line_marks_lower_bound(self):
        p = self.pat([dep("DP-1", "D-1", date(2026, 3, 1), "A2")], {})["D-1"]
        self.assertIn("(입금 기록은 회수의 42%만 있음)", engine.pattern_line("D-1", p, 42))
        self.assertIn("숨은 관계 가능성", engine.pattern_line("D-1", p, 42))


if __name__ == "__main__":
    unittest.main()
