"""G39 그룹 합본 소명 시험 (AI위임방안 §4.13).

관련자 그룹은 대표에게 한 번 묻고(합본 1건), 질문마다 답함/미답, AI는 항목별 3갈래 분류,
대리점 요청서에는 묶은 이유·규칙·내부 판단을 쓰지 않는다(C16).
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest

from tests.test_workflow import S2_CORRECT, build, decide, ev, submit
from w07 import report, verify
from w07.workflow import WorkflowError

HOLD = submit(2, items="RB-00120=보류;*=통과", note="D-024 입금 확인 필요")


def reply(seq, answers, work_id="IQ-0001"):
    return ev(seq, "소명회신", {"work_id": work_id, "answers": json.dumps(answers, ensure_ascii=False)})


def qs(s, wid="IQ-0001"):
    return json.loads(s.work(wid)["detail"])["questions"]


S2_TRIGGER = "Q5"  # S2 정정만 있을 때 결정 항목(정보변경) 번호: 관계·입금(D-024)·입금(정정 뒤)·과거관계 다음


class TestMerge(unittest.TestCase):
    def test_hold_and_correction_become_one_group_inquiry(self):
        s = build(HOLD, S2_CORRECT)
        iq = s.q("SELECT * FROM work_item WHERE kind='소명요청'")
        self.assertEqual(len(iq), 1)
        self.assertEqual(sorted(l["rebate_id"] for l in s.active_lines("IQ-0001")), ["RB-00120", "RB-00180"])
        q = qs(s)
        self.assertEqual([x["type"] for x in q], ["관계", "입금계좌", "과거관계", "건별보류", "정보변경"])
        self.assertEqual([x["id"] for x in q if x["trigger"]], ["Q4", "Q5"])
        self.assertTrue(all(x["status"] == "미답" for x in q))
        d = json.loads(s.work("IQ-0001")["detail"])
        self.assertEqual((d["group"], d["members"]), ("G-01", ["D-011", "D-024", "D-037"]))
        self.assertTrue(d["correction_events"])

    def test_correction_alone_opens_group_inquiry(self):
        s = build(S2_CORRECT)  # D-037 정정 → G-01 합본 (그룹 질문 + 정정 뒤 생긴 입금 정황 + 정보변경)
        types = [x["type"] for x in qs(s)]
        self.assertEqual((types[0], types[-1], types.count("입금계좌")), ("관계", "정보변경", 2))
        self.assertEqual([x["type"] for x in qs(s) if x["trigger"]], ["정보변경"])


class TestReply(unittest.TestCase):
    def test_answers_per_question(self):
        s = build(HOLD, S2_CORRECT, reply(11, {"Q1": {"text": "동일 대표 운영", "files": ["등록증.pdf"]},
                                               "Q5": {"text": "거래 은행 변경", "files": ["통장.pdf"]}}))
        st = {x["id"]: x["status"] for x in qs(s)}
        self.assertEqual(st, {"Q1": "답함", "Q2": "미답", "Q3": "미답", "Q4": "미답", "Q5": "답함"})
        r = s.one("SELECT * FROM ai_review WHERE work_id='IQ-0001'")
        self.assertEqual(r["recommendation"], "추가자료 요청")  # 결정 항목 Q4가 미답
        self.assertEqual(r["verdict"], "통과")
        items = {i["id"]: i["class"] for i in json.loads(r["raw_json"])["items"]}
        self.assertEqual((items["Q4"], items["Q5"]), ("불충분", "변경 사유 확인"))

    def test_all_trigger_answered_with_files_recommends_accept(self):
        s = build(S2_CORRECT, reply(11, {S2_TRIGGER: {"text": "거래 은행 변경", "files": ["통장.pdf"]}}))
        self.assertEqual(s.one("SELECT recommendation FROM ai_review WHERE work_id='IQ-0001'")[0], "인정")

    def test_release_claim(self):
        s = build(S2_CORRECT, reply(11, {S2_TRIGGER: {"text": "6월에 양도해 관계가 없습니다", "files": ["양도계약서.pdf"]}}))
        self.assertEqual(s.one("SELECT recommendation FROM ai_review WHERE work_id='IQ-0001'")[0], "관계해소상신")

    def test_legacy_reply_goes_to_trigger_questions(self):
        s = build(S2_CORRECT, ev(11, "소명회신", {"work_id": "IQ-0001", "text": "거래 은행 변경", "attachments": ""}))
        st = {x["type"]: x["status"] for x in qs(s)}
        self.assertEqual((st["정보변경"], st["관계"]), ("답함", "미답"))

    def test_bad_replies_rejected(self):
        with self.assertRaises(WorkflowError):
            build(S2_CORRECT, reply(11, {"Q9": {"text": "x"}}))
        with self.assertRaises(WorkflowError):
            build(S2_CORRECT, reply(11, {"Q1": {"text": " ", "files": []}}))

    def test_more_info_carries_questions(self):
        s = build(S2_CORRECT, reply(11, {"Q1": {"text": "동일 대표", "files": []}}),
                  decide(12, "IQ-0001", "추가자료 요청", "영업지원팀", note="통장 사본 필요"))
        new = s.one("SELECT * FROM work_item WHERE kind='소명요청' AND work_id > 'IQ-0001'")
        q = qs(s, new["work_id"])
        self.assertEqual(q[0]["status"], "답함")  # 이미 답한 항목은 그대로
        self.assertEqual(q[-1]["type"], "추가자료")
        self.assertEqual(new["parent_work_id"], "IQ-0001")
        self.assertIn("G-01", new["title"])

    def test_ai_cannot_fake_item_status(self):
        s = build(S2_CORRECT, reply(11, {S2_TRIGGER: {"text": "거래 은행 변경", "files": ["통장.pdf"]}}))
        r = s.one("SELECT * FROM ai_review WHERE work_id='IQ-0001'")
        facts, ans = json.loads(r["facts_json"]), json.loads(r["raw_json"])
        ans["items"][0]["status"] = "답함"  # Q1은 실제로 미답
        v = verify.verify("소명요청", facts, ans)
        self.assertEqual(v["verdict"], "버림")


class TestLetter(unittest.TestCase):
    def test_letter_has_no_internal_reasons(self):
        s = build(HOLD, S2_CORRECT)
        t = report.inquiry_letter(s, "IQ-0001")
        self.assertEqual(report.letter_hits(t), [])
        self.assertNotIn("직접 판단", t)  # 내부 판단 메모가 새지 않음
        self.assertIn("확인 요청", t)
        for q in ("Q1", "Q5"):
            self.assertIn(q, t)


if __name__ == "__main__":
    unittest.main()
