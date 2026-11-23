"""G44 증빙 불일치 회차 기준 시험 (11/22).

첨부 계좌가 정정 값과 다르면: 처음 회신은 '추가자료 요청'(다시 받을 기회), '추가자료 요청' 뒤 회신도 다르면 '불인정'.
코드가 회차를 세고 AI 추천을 검사한다(다르면 1회 다시 쓰기). 규칙 문장(가짜 AI·AI 실패 대체)은 첨부를 읽지 못하므로
올린 파일만으로 '인정'을 추천하지 않는다. 결정은 사람이 한다(M4).
실행: python -m unittest discover -s tests -t .
"""
import json
import os
import unittest
from unittest import mock

from tests.test_gemini import FakeGemini, GeminiCase, review, trigger_id
from tests.test_workflow import S2_CORRECT, build, decide, ev
from w07 import ai, attachments, verify

PDF = b"%PDF-1.4 [synthetic] mismatch " + os.urandom(8)
WRONG = [{"file": "확인서.pdf", "항목": "계좌번호", "값": "국민 555-00-000073"}]  # 정정 값은 555-00-000037


def answer(wid, q, ref, seq):
    return ev(seq, "소명회신", {"work_id": wid, "answers": json.dumps({q: {"text": "거래 은행 변경", "files": [ref]}},
                                                                     ensure_ascii=False)})


def two_rounds(ref1, ref2):
    """IQ-0001 회신 → 추가자료 요청 → 이어진 소명에 두 번째 회신. (사건 목록, 두 번째 소명 번호)"""
    first = [S2_CORRECT, answer("IQ-0001", trigger_id(build(S2_CORRECT)), ref1, 11),
             decide(12, "IQ-0001", "추가자료 요청", "영업지원팀", note="첨부 계좌가 정정 값과 다름")]
    s = build(*first)
    nxt = s.one("SELECT work_id FROM work_item WHERE kind='소명요청' AND parent_work_id='IQ-0001'")["work_id"]
    q = next(x["id"] for x in json.loads(s.work(nxt)["detail"])["questions"] if x["trigger"])
    return first + [answer(nxt, q, ref2, 13)], nxt


class TestRule(unittest.TestCase):
    """verify.account_check: 회차별 기대 추천."""
    FACTS = {"correction_detail": [{"항목": "정산계좌", "전": "국민 412-27-556310", "후": "국민 555-00-000037"}]}

    def chk(self, rnd, rec, value="국민 555-00-000073"):
        return verify.account_check(dict(self.FACTS, round=rnd), {"recommendation": rec,
                                                                  "extracted": [{"항목": "계좌번호", "값": value}]})

    def test_expected_by_round(self):
        self.assertEqual((verify.mismatch_rec(1), verify.mismatch_rec(2), verify.mismatch_rec(3)),
                         ("추가자료 요청", "불인정", "불인정"))
        cases = {(1, "추가자료 요청"): True, (1, "불인정"): False, (1, "인정"): False,
                 (2, "불인정"): True, (2, "추가자료 요청"): False, (2, "인정"): False}
        for (rnd, rec), ok in cases.items():
            with self.subTest(rnd=rnd, rec=rec):
                self.assertEqual(self.chk(rnd, rec)["ok"], ok)

    def test_match_any_recommendation_passes(self):
        self.assertTrue(self.chk(1, "인정", "국민 555-00-000037")["ok"])


class TestRoundCount(unittest.TestCase):
    def test_round_in_facts(self):
        events, nxt = two_rounds("통장.pdf", "통장2.pdf")
        s = build(*events)
        f1 = json.loads(s.one("SELECT facts_json FROM ai_review WHERE work_id='IQ-0001'")["facts_json"])
        f2 = json.loads(s.one("SELECT facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC", (nxt,))["facts_json"])
        self.assertEqual((f1["round"], f2["round"]), (1, 2))


class TestGeminiByRound(GeminiCase):
    def writer(self, first_rec, seen):
        def w(body, got, t):
            if body["검토 종류"] != "소명요청":
                return got
            seen.append((body["사실"]["round"], body.get("검사 지적")))
            rec = first_rec(body["사실"]["round"]) if not body.get("검사 지적") else verify.mismatch_rec(body["사실"]["round"])
            return dict(got, recommendation=rec, extracted=WRONG)
        return w

    def test_first_reply_mismatch_is_more_info_not_reject(self):
        seen = []
        self.use(FakeGemini(writer=self.writer(lambda r: "불인정", seen)))
        s = build(S2_CORRECT, answer("IQ-0001", trigger_id(build(S2_CORRECT)), attachments.save("확인서.pdf", PDF), 11))
        r, ans, v = review(s, "IQ-0001")
        self.assertEqual(ans["recommendation"], "추가자료 요청")
        self.assertTrue(any(f and "추가자료 요청" in " ".join(f) for _, f in seen))  # 코드 지적으로 다시 씀

    def test_second_reply_mismatch_is_reject(self):
        seen = []
        self.use(FakeGemini(writer=self.writer(lambda r: "추가자료 요청", seen)))
        events, nxt = two_rounds(attachments.save("확인서.pdf", PDF), attachments.save("확인서2.pdf", PDF + b"2"))
        s = build(*events)
        r, ans, v = review(s, nxt)
        self.assertEqual(ans["recommendation"], "불인정")
        self.assertIn("2번째 회신", " ".join(" ".join(f) for rnd, f in seen if rnd == 2 and f))

    def test_ai_failure_fallback_does_not_accept_unread_file(self):
        with mock.patch.object(ai, "_call", side_effect=RuntimeError("연결 끊김")):
            s = build(S2_CORRECT, answer("IQ-0001", trigger_id(build(S2_CORRECT)), attachments.save("확인서.pdf", PDF + b"f"), 11))
        r, ans, _ = review(s, "IQ-0001")
        self.assertIn("규칙 문장", r["source"])
        self.assertEqual(ans["recommendation"], "추가자료 요청")


class TestFakeMode(unittest.TestCase):
    def test_uploaded_file_not_accepted_by_rule_sentence(self):
        s = build(S2_CORRECT, answer("IQ-0001", trigger_id(build(S2_CORRECT)), attachments.save("확인서.pdf", PDF + b"k"), 11))
        r, ans, v = review(s, "IQ-0001")
        self.assertEqual(ans["recommendation"], "추가자료 요청")
        self.assertIn("읽지 못해", ans["summary"])
        self.assertTrue(ans["limits"] and ans["counter"])
        self.assertEqual(v["verdict"], "통과")

    def test_named_evidence_still_accepted(self):
        """파일을 올리지 않고 담당자가 이름만 적은 증빙(직접 확인한 서류)은 예전처럼 인정 추천."""
        s = build(S2_CORRECT, answer("IQ-0001", trigger_id(build(S2_CORRECT)), "통장.pdf", 11))
        self.assertEqual(review(s, "IQ-0001")[1]["recommendation"], "인정")


if __name__ == "__main__":
    unittest.main()
