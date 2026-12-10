"""G46 규칙 근처 위험 (11/23): 코드는 후보만 고르고, Gemini가 판단하며 후보 밖 위험도 찾을 수 있다.

- 시점 위험: 판정일엔 90일 이하인데 지급일(8/4)에는 90일 초과 (예: D-048 73일 → 107일)
- 규모 위험: 90일 이하인데 미회수가 장려금의 10배 이상이거나 회수율 65% 미만 (예: D-022 17.6배, 60%)
- 관계 위험: 식별정보 1개만 같아 그룹이 아닌데 합치면 월 200만원 초과 (D-041·D-034 대표자만 같음)
  → AI가 동명이인 예상 / 동일인 가능성 / 판단 보류를 이유와 함께 고른다. 그룹·결재선은 바꾸지 않는다.
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from unittest import mock

from tests.test_workflow import build, decide, status
from w07 import config, ui, verify
from w07.enums import ClaimStatus
from w07.workflow import WorkflowError


def hist_of(s, wid):
    return json.loads(s.one("SELECT facts_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1",
                            (wid,))["facts_json"])


class TestCandidates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = build()
        cls.h1 = hist_of(cls.s, "AP-0001")

    def test_three_kinds_in_normal_batch(self):
        got = {(c["대리점"], c["유형"]) for c in self.h1["규칙 근처 후보"]}
        for x in [("D-048", "시점 위험"), ("D-031", "시점 위험"), ("D-022", "규모 위험"), ("D-041", "관계 위험")]:
            self.assertIn(x, got)
        self.assertEqual(self.s.claim_eval("RB-00198")["flags"], "")  # D-041은 규칙상 정상 그대로

    def test_relation_facts_for_same_person_judgment(self):
        row = next(r for r in self.h1["대리점 이력"] if r["대리점"] == "D-041")
        pair = row["관계 후보"][0]
        self.assertEqual((pair["상대 대리점"], pair["같은 항목"]), ("D-034", ["대표자"]))
        self.assertEqual(pair["합산 200만원 초과 월"]["2026-06"], 2_255_709)
        self.assertEqual(pair["다른 항목"], ["주소", "정산계좌"])
        self.assertFalse(pair["주소 시·도 같음"])
        self.assertNotIn("박준호", json.dumps(self.h1, ensure_ascii=False))  # 이름은 AI에 보내지 않음(G35)

    def test_timing_uses_pay_date(self):
        row = next(r for r in self.h1["대리점 이력"] if r["대리점"] == "D-048")
        self.assertEqual((row["채권"]["최대 연체일"], row["채권"]["지급일 기준 최대 연체일"]), (73, 107))

    def test_already_grouped_pair_is_not_candidate(self):
        h3 = hist_of(self.s, "AP-0003")  # D-024·D-037은 D-011을 거쳐 이미 G-01
        self.assertFalse([c for c in h3["규칙 근처 후보"] if c["유형"] == "관계 위험"])

    def test_over_90_is_left_to_rule(self):
        h2 = hist_of(self.s, "AP-0001")  # D-034는 90일 초과(R7)라 시점·규모 후보에서 빠짐 (12/07부터 정상 묶음)
        self.assertFalse([c for c in h2["규칙 근처 후보"] if c["대리점"] == "D-034" and c["유형"] != "관계 위험"])


class TestCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = hist_of(build(), "AP-0001")

    def item(self, **kw):
        base = {"agency": "D-041", "kind": "관계 위험", "point": "D-034와 대표자만 같고 2026-06 합산 2,255,709원입니다.",
                "evidence": "같은 항목 대표자, 다른 항목 주소·정산계좌", "check": "대표자 동일인 확인 소명",
                "same_person": "동명이인 예상", "same_person_why": "주소 시·도와 계좌가 다르고 상대 계좌 입금 기록이 없음"}
        return dict(base, **kw)

    def test_valid_relation_passes(self):
        keep, dropped = verify.check_points(self.h, [self.item()])
        self.assertEqual((len(keep), dropped), (1, []))

    def test_relation_needs_judgment_and_reason(self):
        for bad in (self.item(same_person=None), self.item(same_person="같은 사람"), self.item(same_person_why="")):
            with self.subTest(bad=bad.get("same_person")):
                self.assertEqual(len(verify.check_points(self.h, [bad])[1]), 1)

    def test_relation_without_candidate_dropped(self):
        _, dropped = verify.check_points(self.h, [self.item(agency="D-048")])
        self.assertIn("관계 후보가 없음", dropped[0]["why"])

    def test_wrong_amount_dropped(self):
        _, dropped = verify.check_points(self.h, [self.item(point="합산 2,300,000원입니다.")])
        self.assertIn("이력표에 없는 금액", dropped[0]["why"])

    def test_judgment_on_other_kind_is_stripped(self):
        it = {"agency": "D-048", "kind": "시점 위험", "point": "지급일 기준 최대 연체일이 107일입니다.", "evidence": "채권",
              "check": "채권관리팀 회수 계획 확인", "same_person": "판단 보류", "same_person_why": "x"}
        keep, dropped = verify.check_points(self.h, [it])
        self.assertEqual((dropped, "same_person" in keep[0]), ([], False))

    def test_other_kind_found_by_ai_allowed(self):
        it = {"agency": "D-048", "kind": "기타", "point": "미회수 12,704,247원이 있습니다.", "evidence": "채권",
              "check": "채권관리팀 회수 계획 확인"}
        self.assertEqual(len(verify.check_points(self.h, [it])[0]), 1)


class TestTimingNearAndLimit(unittest.TestCase):
    """11/23: 지급일 기준 90일에 가까운 채권(예: D-033 86일)도 시점 위험 '근접'으로 인정하되,
    채권 신호만 단독이면 90일 초과 규칙 건(채권 협의 후 지급)보다 무거운 처리가 되지 않게 코드가 처리 상한을 붙인다."""

    @classmethod
    def setUpClass(cls):
        cls.h = hist_of(build(), "AP-0001")
        cls.c = {(c["대리점"], c["유형"]): c for c in cls.h["규칙 근처 후보"]}

    def t(self, agency, **kw):
        return dict({"agency": agency, "kind": "시점 위험", "point": "지급일 기준 연체일이 90일에 가깝습니다.",
                     "evidence": "채권", "check": "채권관리팀 회수 계획 확인"}, **kw)

    def test_near_is_candidate(self):
        self.assertEqual(self.c[("D-033", "시점 위험")]["수준"], "근접")   # 52일 → 지급일 86일
        self.assertEqual(self.c[("D-023", "시점 위험")]["수준"], "근접")   # 53일 → 87일, 회수율 64%(강한 규모)와 겹침
        self.assertNotIn(("D-014", "시점 위험"), self.c)  # 50일 → 84일, 다른 신호 없는 근접 단독은 후보 아님
        self.assertEqual(self.c[("D-048", "시점 위험")]["수준"], "초과")   # 73일 → 107일

    def test_scale_only_when_overlap_or_very_large(self):
        kept = {a for a, k in self.c if k == "규모 위험"}
        self.assertTrue({"D-022", "D-019", "D-033", "D-048", "D-041"} <= kept)  # 15배 이상 또는 다른 신호와 겹침
        self.assertFalse({"D-003", "D-039"} & kept)  # 10~15배 단독은 후보에서 빠짐(수치는 AI에 그대로 감)

    def test_near_kind_kept_far_dropped(self):
        keep, _ = verify.check_points(self.h, [self.t("D-033")])
        self.assertEqual(len(keep), 1)
        _, dropped = verify.check_points(self.h, [self.t("D-041")])  # 지급일 기준 34일
        self.assertIn("초과·근접이 아님", dropped[0]["why"])

    @mock.patch.object(verify, "_AR_FLOW", True)   # 12/10 B+면 30일 초과 연체는 자동 보류라 채권을 신호로 안 셈 → 상계 흐름에서 확인
    def test_near_alone_lighter_than_rule(self):
        keep, _ = verify.check_points(self.h, [self.t("D-014")])  # 채권 신호만 (근접 + 11.4배)
        self.assertEqual(keep[0]["limit"], 1)
        self.assertIn("90일 초과 규칙 건보다 가볍게", keep[0]["limit_why"])

    @mock.patch.object(verify, "_AR_FLOW", True)
    def test_over_alone_same_as_rule(self):
        keep, _ = verify.check_points(self.h, [self.t("D-013")])  # 72일 → 106일, 다른 신호 없음
        self.assertEqual(keep[0]["limit"], 2)

    def test_weak_scale_does_not_open_hold(self):
        """D-041은 10.7배(약한 규모) + 관계라 겹침으로 세지 않고, 상대 D-034와 같은 상한(확인 표시)."""
        it = {"agency": "D-041", "kind": "관계 위험", "point": "D-034와 대표자만 같습니다.", "evidence": "관계 후보",
              "check": "대표자 확인", "same_person": "판단 보류", "same_person_why": "주소·계좌가 다름"}
        keep, _ = verify.check_points(self.h, [it])
        self.assertEqual(keep[0]["limit"], 1)

    @mock.patch.object(verify, "_AR_FLOW", True)
    def test_overlap_opens_hold(self):
        keep, _ = verify.check_points(self.h, [self.t("D-033")])  # 근접 + 13.6배 + 3월 반려
        self.assertEqual(keep[0]["limit"], 3)
        self.assertIn("지난 회차 반려", keep[0]["limit_why"])

    @mock.patch.object(verify, "_AR_FLOW", False)
    def test_bplus_held_ar_not_counted(self):
        """12/10 B+: 이체 때 자동 보류되는 곳(최대 연체 30일 초과)은 채권을 겹침으로 세지 않음 — 보류와 조건을 이중으로 걸지 않게."""
        for a in ("D-014", "D-013", "D-033"):
            keep, _ = verify.check_points(self.h, [self.t(a)])
            self.assertEqual(keep[0]["limit"], 1, a)
            self.assertNotIn("채권", keep[0]["limit_why"], a)


@unittest.skipUnless(config.AR_OFFSET_FLOW, "12/09 B+: 30일 초과 연체는 이체 때 자동 보류 — 회수 계획 확인 조건은 상계 흐름(AR_OFFSET_FLOW)이 켜졌을 때만")
class TestItemConditions(unittest.TestCase):
    """G46 건별 조건 (11/23): 승인하되 AI가 짚은 건만 조건을 붙여, 조건 이행 확인 뒤 지급한다.
    채권관리팀 회수 계획 확인은 채권관리팀이, 대표자 동일인 확인은 영업지원팀이 이행을 확인한다."""
    D041, D048 = "RB-00198", None

    @classmethod
    def setUpClass(cls):
        s = build()
        cls.D048 = s.one("SELECT rebate_id FROM claim WHERE agency_id='D-048' AND period_ym='2026-06'")["rebate_id"]
        cls.ok = decide(2, "AP-0001", "승인", "영업지원팀", note="AI 확인할 점 반영")
        cls.ok.payload["item_conditions"] = f"{cls.D041}=대표자 동일인 확인;{cls.D048}={config.AR_PLAN_CHECK}"
        cls.s = build(cls.ok)

    def test_others_paid_flagged_wait(self):
        self.assertEqual(status(self.s, "RB-00018"), ClaimStatus.지급예정)
        for rid in (self.D041, self.D048):
            self.assertEqual(status(self.s, rid), ClaimStatus.조건이행대기)

    def test_condition_owner(self):
        cds = {w["condition"]: w for w in self.s.open_works() if w["kind"] == "조건이행"}
        self.assertEqual(cds[config.AR_PLAN_CHECK]["assignee"], "채권관리팀")
        self.assertEqual(cds["대표자 동일인 확인"]["assignee"], "영업지원팀")

    def test_fulfilled_then_paid(self):
        cd = next(w for w in self.s.open_works() if w["condition"] == config.AR_PLAN_CHECK)
        s = build(self.ok, decide(3, cd["work_id"], "이행", "채권관리팀", note="8/4 전 입금 약정 확인"))
        self.assertEqual(status(s, self.D048), ClaimStatus.지급예정)
        self.assertEqual(status(s, self.D041), ClaimStatus.조건이행대기)

    def test_bad_inputs_rejected(self):
        for text in (f"{self.D041}=적당히 확인", "RB-99999=대표자 동일인 확인"):
            with self.subTest(text=text):
                bad = decide(2, "AP-0001", "승인", "영업지원팀", note="x")
                bad.payload["item_conditions"] = text
                with self.assertRaises(WorkflowError):
                    build(bad)
        held = decide(2, "AP-0001", "승인", "영업지원팀", items=f"{self.D041}=보류;*=통과", note="보류")
        held.payload["item_conditions"] = f"{self.D041}=대표자 동일인 확인"  # 보류 건엔 조건 못 붙임
        with self.assertRaises(WorkflowError):
            build(held)


class TestFinal(unittest.TestCase):
    """AI 최종 추천 (11/23): 규칙 결과를 읽고 추천하되, 코드가 바닥선·처리 상한·일괄 중단 금지로 맞춘다."""

    @classmethod
    def setUpClass(cls):
        s = build()
        cls.h1, cls.h3 = hist_of(s, "AP-0001"), hist_of(s, "AP-0003")
        cls.f041 = {"agency": "D-041", "kind": "관계 위험", "limit": 1, "limit_why": "x"}
        cls.f033 = {"agency": "D-033", "kind": "시점 위험", "limit": 3, "limit_why": "y"}

    def test_rule_result_given_to_ai(self):
        self.assertEqual(self.h1["규칙 결과"]["추천"], "승인")
        self.assertEqual(self.h3["규칙 결과"]["추천"], "조건부승인")

    def test_floor(self):
        f = verify.check_final(self.h3, {"decision": "승인", "why": "w", "items": []}, [])
        self.assertEqual(f["decision"], "조건부승인")  # 규칙 추천보다 가볍게 못 함

    def test_no_whole_heavier_for_few(self):
        for dec in ("조건부승인", "보류", "반려"):
            with self.subTest(dec=dec):
                f = verify.check_final(self.h1, {"decision": dec, "why": "w", "items": [{"agency": "D-033", "stage": 3}]},
                                       [self.f033])
                self.assertEqual(f["decision"], "승인")  # 19건 중 한 곳 때문에 전체를 무겁게 하지 않음
                self.assertEqual(f["items"][0]["stage"], 3)

    def test_stage_capped_and_condition_default(self):
        f = verify.check_final(self.h1, {"decision": "승인", "why": "w", "items": [
            {"agency": "D-041", "stage": 3}, {"agency": "D-033", "stage": 2, "condition": "아무 조건"},
            {"agency": "D-999", "stage": 3}]}, [self.f041, self.f033])
        st = {i["agency"]: i for i in f["items"]}
        self.assertEqual(st["D-041"]["stage"], 1)  # 처리 상한 1
        if config.AR_OFFSET_FLOW:
            self.assertEqual((st["D-033"]["stage"], st["D-033"]["condition"]), (2, config.AR_PLAN_CHECK))
        else:  # 12/09 B+: 채권 위험에 맞는 조건이 없으면 확인 표시로 (연체는 이체 때 자동 보류)
            self.assertEqual((st["D-033"]["stage"], st["D-033"]["condition"]), (1, ""))
            self.assertTrue(any("확인 표시" in a for a in f["adjust"]))
        self.assertNotIn("D-999", st)
        self.assertEqual(st["D-041"]["rebate_id"], "RB-00198")

    def test_rule_agency_not_near_risk(self):
        it = {"agency": "D-037", "kind": "시점 위험", "point": "지급일 기준 연체일이 깁니다.", "evidence": "채권", "check": "x"}
        _, dropped = verify.check_points(self.h3, [it])
        self.assertIn("이미 90일 초과 규칙", dropped[0]["why"])


class TestRelationHoldQuestion(unittest.TestCase):
    """AI가 관계 위험으로 짚은 건을 보류하면 '실적 근거'가 아니라 대표자 정보 확인을 묻는다(G46 ⑩). 내부 판단은 안 나감(C16)."""

    def test_question_type(self):
        from unittest import mock
        from w07 import ai, report

        def fake(hist):
            f = [{"agency": "D-041", "kind": "관계 위험", "point": "p", "evidence": "e", "check": "c"}]
            return {"status": "AI", "findings": f if any(r["대리점"] == "D-041" for r in hist["대리점 이력"]) else [],
                    "dropped": [], "scope": "", "model": "m", "key": "k", "final": {}}
        hold = decide(2, "AP-0001", "승인", "영업지원팀", items="RB-00198=보류;*=통과", note="대표자 확인")
        with mock.patch.object(ai, "find_points", fake):
            s = build(hold)
        iq = next(w for w in s.open_works() if w["kind"] == "소명요청")
        q = s.detail(iq["work_id"])["questions"]
        self.assertEqual([x["type"] for x in q], ["관계확인"])
        self.assertIn("대표자 정보 확인", q[0]["text"])
        self.assertNotIn("D-034", q[0]["text"])
        self.assertEqual(report.letter_hits(report.inquiry_letter(s, iq["work_id"])), [])


class TestDraftAndCompare(unittest.TestCase):
    def test_submit_draft_mark(self):
        for note, mark in (("AI 초안 문장", "그대로"), ("고친 문장", "수정함")):
            with self.subTest(mark=mark):
                e = decide(2, "AP-0003", "상신", "영업지원팀", note=note)
                e.payload["draft"] = "AI 초안 문장"
                s = build(e)
                self.assertEqual(s.detail("AP-0003")["상신"]["AI 초안"], mark)

    def test_final_compare_logged(self):
        from unittest import mock
        from w07 import ai

        def fake(hist):
            on = any(r["대리점"] == "D-041" for r in hist["대리점 이력"])
            fn = {"decision": "승인", "items": [{"agency": "D-041", "rebate_id": "RB-00198", "stage": 2,
                                                 "condition": "대표자 동일인 확인"}]} if on else {}
            return {"status": "AI", "findings": [], "dropped": [], "scope": "", "model": "m", "key": "k", "final": fn}
        same = decide(2, "AP-0001", "승인", "영업지원팀", note="AI 추천대로")
        same.payload["item_conditions"] = "RB-00198=대표자 동일인 확인"
        other = decide(2, "AP-0001", "승인", "영업지원팀", note="조건 없이")
        with mock.patch.object(ai, "find_points", fake):
            for ev_, want in ((same, "같음"), (other, "다름")):
                s = build(ev_)
                self.assertEqual(s.one("SELECT after FROM audit_log WHERE action='AI 최종 추천 비교'")["after"], want)


class TestScreen(unittest.TestCase):
    def test_candidates_shown_without_ai(self):
        s = build()
        row = s.one("SELECT * FROM ai_finding WHERE work_id='AP-0001' ORDER BY finding_id DESC LIMIT 1")
        self.assertEqual(row["status"], "미연결")  # 시험은 가짜 AI
        html = ui.points_html(row)
        self.assertIn("규칙 근처 후보", html)
        self.assertIn("D-041", html)



@unittest.skipUnless(config.AR_OFFSET_FLOW, "12/09 B+: 30일 초과 연체는 이체 때 자동 보류 — 회수 계획 확인 조건은 상계 흐름(AR_OFFSET_FLOW)이 켜졌을 때만")
class TestOverPayDateFloor(unittest.TestCase):
    """11/29 건별 바닥선: 지급일에 90일을 넘는 채권(시점 위험 '초과')은 AI가 고르지 않아도 회수 계획 확인 조건."""

    @classmethod
    def setUpClass(cls):
        cls.h = dict(hist_of(build(), "AP-0001"), **{"규칙 결과": {"추천": "승인"}})
        cls.over = sorted(c["대리점"] for c in cls.h["규칙 근처 후보"] if c["유형"] == "시점 위험" and c["수준"] == "초과")

    def test_missing_over_added_as_condition(self):
        fin = verify.check_final(self.h, {"decision": "승인", "why": "", "items": []}, [])
        got = {i["agency"]: i for i in fin["items"]}
        self.assertEqual(sorted(got), self.over)  # D-013·D-017·D-021·D-031·D-048
        self.assertTrue(all(i["stage"] == 2 and i["condition"] == verify.AR_PLAN and i["floor"] for i in got.values()))
        self.assertEqual(fin["decision"], "승인")  # 결재 전체는 그대로, 건별 조건으로

    def test_stage1_raised_to_2(self):
        f = [{"agency": "D-031", "kind": "시점 위험", "point": "-", "evidence": "-", "check": "-", "limit": 2}]
        fin = verify.check_final(self.h, {"decision": "승인", "why": "", "items": [{"agency": "D-031", "stage": 1}]}, f)
        it = next(i for i in fin["items"] if i["agency"] == "D-031")
        self.assertEqual((it["stage"], it["condition"]), (2, verify.AR_PLAN))
        self.assertTrue(any("1단계 → 2단계" in a for a in fin["adjust"]))


if __name__ == "__main__":
    unittest.main()
