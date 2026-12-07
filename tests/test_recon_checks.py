"""X4·X5 확인 결과 기록 (11/27, 채권관리팀확장 §3 '해결 = 차이를 찾아 확인하고 결과를 기록') + A12 AI 추천 vs 사람 확정.
실행: python -m unittest discover -s tests -t .
"""
import json
import unittest
from datetime import date

from tests.test_ar_hold import HOLD
from tests.test_ar_plan import BEFORE, co
from tests.test_workflow import build, ev
from w07 import arcard
from w07.workflow import WorkflowError


# 12/07 B+: 상계 흐름은 앱에서 꺼짐(config.AR_OFFSET_FLOW=False). 이 모듈은 옛 상계·채권 검토 로직 시험이라
# 이 모듈을 돌릴 때만 켠다 — 2단계(A)에서 상계 코드와 함께 정리한다.
def setUpModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = True


def tearDownModule():
    from w07 import config as _cfg
    _cfg.AR_OFFSET_FLOW = False


def co_rc(seq, recon, note="", plan="*=전액 상계", holds="", work="CO-0001"):
    e = co(seq, plan, note=note, holds=holds, work=work)
    e.payload["recon_checks"] = recon
    return e


def card(s, unit, wid="CO-0001"):
    row = s.one("SELECT facts_json FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))
    return next(c for c in json.loads(row["facts_json"]) if c["단위"] == unit)


class TestReconChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s0 = build(*BEFORE)
        cls.pre = cls.s0.processor.recon_prefill("CO-0001")

    def test_items_and_prefill(self):
        g = card(self.s0, "G-01")
        keys = [x["키"] for x in g["확인할 대사"]]
        self.assertEqual(len(keys), 3)  # 상위 3개 (G-01은 날짜 안 맞는 입금 없음)
        self.assertTrue(all(k in self.pre for k in keys))
        self.assertEqual(self.pre["AR-D00127"]["결과"], "입금 기록 누락")

    def test_accept_all_and_store(self):
        s = build(*BEFORE, co_rc(6, "*=추천대로"))
        rc = json.loads(s.work("CO-0001")["detail"])["대사확인"]
        self.assertEqual(len(rc), len(self.pre))
        self.assertFalse(any(v["다름"] for v in rc.values()))
        self.assertEqual(s.processor.ai_agreement()["대사 확인"], {"같음": len(rc), "전체": len(rc)})

    def test_override_needs_note_and_counts_as_different(self):
        with self.assertRaises(WorkflowError):
            build(*BEFORE, co_rc(6, "AR-D00127=채권 기준 맞음;*=추천대로"))
        s = build(*BEFORE, co_rc(6, "AR-D00127=채권 기준 맞음;*=추천대로", note="회계팀 원장 확인: 채권 잔액이 맞음"))
        agr = s.processor.ai_agreement()
        self.assertEqual(agr["대사 확인"]["전체"] - agr["대사 확인"]["같음"], 1)
        self.assertTrue(any("AR-D00127" in x for x in agr["다른 곳"]))

    def test_bad_inputs(self):
        for bad in ("AR-X0000=입금 기록 누락", "AR-D00127=모름", "DP-00003=연결 오류 AR-D00127"):
            with self.assertRaises(WorkflowError):
                build(*BEFORE, co_rc(6, bad, note="x"))

    def test_confirmed_drop_out_next_time(self):
        s = build(*BEFORE, co_rc(6, "*=추천대로", plan="D-046=보류;*=전액 상계", note="x",
                                 holds="D-046=입금 확인 중:입금 확인"))
        before = {x["키"] for x in card(self.s0, "D-046")["확인할 대사"]}
        after = card(s, "D-046", "CO-0002")
        self.assertFalse(before & {x["키"] for x in after["확인할 대사"]})  # 확인한 것은 다시 묻지 않음
        self.assertEqual({x["채권"] for x in after["대사 차이"]["확인됨"] if "채권" in x}, before & set(self.pre))

    def test_relink_fixes_x4(self):
        p = self.s0.processor
        base = dict(unit="D-007", members=["D-007"], rebate=1_389_435, can_offset=1_389_435, receivables=p.ds.receivables,
                    deposits=p.deposits, pay_date=date(2026, 8, 4), rebate_hist=[])
        c0 = arcard.card(**base)
        self.assertEqual([x["입금"] for x in c0["대사 차이"]["날짜 안 맞는 입금"]], ["DP-00003"])
        c1 = arcard.card(checks={"DP-00003": {"결과": "연결 오류", "대상 채권": "AR-D00085"}}, **base)
        self.assertEqual(c1["대사 차이"]["날짜 안 맞는 입금"], [])
        r85 = next(r for r in c1["채권"] if r["채권"] == "AR-D00085")
        self.assertNotEqual(r85["대사"], "입금 기록 없음")  # 맞는 채권에 입금이 붙음


if __name__ == "__main__":
    unittest.main()
