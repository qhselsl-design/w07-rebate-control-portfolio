"""11/30 회신 자료 배정: 질문의 대리점·입금 번호와 자료 번호가 다르면 그 질문에 넣지 않는다 (PR-0001 Q2 사례)."""
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from w07 import ai  # noqa: E402

Q_D024 = "D-024의 입금(DP-00013, DP-00014)이 다른 대리점 정산계좌에서 이루어진 사유"


class IdMismatch(unittest.TestCase):
    def test_other_agency_evidence_flagged(self):
        why = ai.id_mismatch(Q_D024, "대륙상사37(D-037)의 채권 DP-00020(2026-04-08)을 금강상사11 계좌로 대납")
        self.assertIn("D-024", why)
        self.assertIn("D-037", why)

    def test_same_agency_ok(self):
        self.assertEqual(ai.id_mismatch(Q_D024, "성일상사24(D-024)의 입금 DP-00013 대납 합의"), "")

    def test_no_numbers_in_summary_left_to_person(self):
        self.assertEqual(ai.id_mismatch(Q_D024, "대표이사 박상현 겸임"), "")

    def test_deposit_number_mismatch(self):
        self.assertTrue(ai.id_mismatch(Q_D024, "D-024 관련 입금 DP-00020"))


if __name__ == "__main__":
    unittest.main()
