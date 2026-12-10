"""경영진 화면 /policy와 AI 정책 메모 테스트 (12/06).

- 화면: 선택지·What-If·시나리오 분석이 그려지고, 숫자는 w07.policy 결과와 같다.
- 역할: 다른 역할도 볼 수 있지만 확정(초안)은 경영진만. 초안은 세션에만 남고 사건 기록은 늘지 않는다.
- AI 메모: 가짜 모드 예시 메모의 숫자는 모두 계산 결과와 맞고, 결과에 없는 숫자는 대조에서 걸린다.
원본 데이터룸이 없으면 건너뛴다 (tests/test_policy.py와 같음).
"""
import os
import unittest

os.environ.setdefault("W07_AI_MODE", "가짜")

from w07 import config, policy as P, policy_memo as M  # noqa: E402

HAVE = P.available()


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestMemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.diag, cls.cmp = P.diagnosis(), P.compare_options()

    def test_fake_memo_numbers_match(self):
        for pol in (P.Policy(), P.Policy(share=0.5, response=0.03, hold_days=90)):
            r = M.write(self.diag, self.cmp, P.what_if(pol))
            self.assertEqual([t for t, _ in r["sections"]], list(M.SECTIONS))
            self.assertEqual(len(r["memo"]["diagnosis"]), 3)
            self.assertTrue(r["check"]["ok"], r["check"]["unknown"])
            self.assertGreater(r["check"]["checked"], 10)

    def test_fake_memo_content(self):
        r = M.write(self.diag, self.cmp, P.what_if())
        text = " ".join(x for _, xs in r["sections"] for x in xs)
        for s in ("64.8%", "73.6%", "15.58%", "13.98%", "10.75%", "6,406만원", "20.2%", "C안", "소명"):
            self.assertIn(s, text)
        self.assertNotIn("부정입니다", text)

    def test_unknown_numbers_flagged(self):
        f = M.facts(self.diag, self.cmp, P.what_if())
        memo = {"diagnosis": ["장려금이 이익의 64.8%를 가져갑니다", "연 444만원 감소", "장려율 12.3%"],
                "recommendation": ["C안, 2027년 하반기, D-011 6월분"], "risks": [], "decisions": []}
        got = M.check_numbers(memo, f)
        self.assertEqual(got["unknown"], ["444만원", "12.3%"])

    def test_inputs_only_policy_results(self):
        f = M.facts(self.diag, self.cmp, P.what_if())
        self.assertEqual(set(f), {"진단", "선택지", "현재_WhatIf"})
        self.assertEqual(f["선택지"]["추천"], "C")


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from web.server import app
        app.config["TESTING"] = True
        cls.app = app
        # 12/10 확정 단추는 정책확정 사건을 남긴다 — 시연 사건 기록(data/session)을 건드리지 않게 임시 폴더로
        import tempfile
        from pathlib import Path
        from unittest import mock
        cls._tmp = tempfile.TemporaryDirectory()
        d = Path(cls._tmp.name)
        cls._patches = [mock.patch.object(config, "SESSION_DIR", d), mock.patch.object(config, "SESSION_FILE", d / "session_events.csv")]
        for p_ in cls._patches:
            p_.start()

    @classmethod
    def tearDownClass(cls):
        for p_ in cls._patches:
            p_.stop()
        cls._tmp.cleanup()

    def _client(self, role):
        c = self.app.test_client()
        c.get("/policy", query_string={"role": role})
        return c

    def test_page_numbers_from_policy(self):
        c = self._client("경영진")
        html = c.get("/policy").get_data(as_text=True)
        from web import policy_view as V  # 12/08 선택지 = 현행 + AI 후보 (06ed70d) — 숫자는 같은 계산에서
        cmp = V.compare_now()
        C = next(x for x in cmp["cards"] if x["key"] == cmp["recommended"])
        self.assertIn(M.man(C["annual_saving"]), html)
        for s in ("AI 추천", "데이터로 알 수 없는 가정값", "정책 확정",   # 12/10 확정 탭 없앰 → 선택지 비교 맨 아래 '정책 확정'
                  "wc-share", "wc-bonus", "wc-hold", "장려금 정책"):   # 12/10 진단 그래프·토네이도 대신 What-If 슬라이더별 곡선
            self.assertIn(s, html)
        self.assertIn(M.man(C["june_hold"]), html)

    def test_channel_diag_tab(self):
        """12/08: 진단 에이전트 화면이 '5 정책 선택' 안 '채널 진단' 탭으로 — 판 8개 + AI 해석 요약, 정책 화면과 서로 오감."""
        c = self._client("경영진")
        html = c.get("/policy/diag").get_data(as_text=True)
        for s in ("대리점 채널 진단", "<b>AI 해석</b>", "세부 확인", "확정 — 지급 기준", "판단 보류 — ", "장려금 지급 후 실질 공헌이익", "장려율 구간별 비교", "/policy", "M6"):
            self.assertIn(s, html)
        self.assertEqual(html.count('<div class="pn'), 8)                    # 세부 판 8개 (결론 줄 아래 펼침, 12/10)
        self.assertIn("/policy/diag", c.get("/policy").get_data(as_text=True))
        crit = c.get("/policy/criteria").get_data(as_text=True)
        for s in ("후보 비교", "진단에서 나온 지급 규칙 항목", "AI가 조합한 후보", "후보마다 AI가 고른 항목과 생각", "AI 추천", "20% 넘게 줄어드는 곳"):   # 12/10: 추천 카드 → 비교 → 근거(접음)
            self.assertIn(s, crit)
        self.assertNotIn("C안", crit)
        self.assertNotIn("에이전트가 일한 기록", crit)                       # 12/08 사용자: 기록 판 없앰
        self.assertNotIn("현업", crit)                                       # 사용자는 기존 안을 모름 (12/08)
        import re
        body = re.sub(r"<style>.*?</style>", "", crit, flags=re.S)
        self.assertEqual(re.findall(r"T\d-\d+", body.split('class="w"', 1)[1]), [])   # 화면에 카드 코드 없음 (12/08)

    def test_criteria_goal_input(self):
        """12/09: 경영진 목표 입력 → 에이전트(테스트는 규칙 계산)가 역산으로 맞추고, 표에 '경영진 목표' 열."""
        from web import policy_view as PV
        g, f = PV.criteria_goals({"g_save": "5,000", "g_down": "5", "g_cut": "", "g_x": "1"})
        self.assertEqual(g, {"연절감": 50_000_000, "줄어드는곳": 5})
        self.assertEqual(f, {"g_save": "5000", "g_down": "5"})
        self.assertEqual(PV.goals_form({"평균감소": 0.2, "연절감": 50_000_000}), {"g_save": "5000", "g_cut": "20"})
        c = self._client("경영진")
        first = c.get("/policy/criteria").get_data(as_text=True)          # 12/09 사용자: 평균 감소 20%는 고정 제약이 아니라 목표 처음 값
        for s in ("목표에 맞춰 다시 찾기", 'name="g_cut" value="20"', "대리점 장려금 평균 감소 최대 20.0%"):
            self.assertIn(s, first)
        crit = c.get("/policy/criteria?g_set=1&g_save=5000&g_cut=").get_data(as_text=True)
        for s in ("경영진 목표", 'name="g_save" value="5000"', "처음 값으로", "연 절감 최소 5,000만"):
            self.assertIn(s, crit)
        self.assertNotIn("평균 감소 최대 20", crit)                           # 지우면 목표 없음
        self.assertIn('name="g_save" value="5000"', c.get("/policy/criteria").get_data(as_text=True))   # 그냥 열면 지금 목표 그대로
        PV.set_goals({"평균감소": 0.2})

    def test_tabs(self):
        html = self._client("경영진").get("/policy").get_data(as_text=True)
        keys = ("options", "whatif", "sens", "ask")   # 12/10 이번 달 효과·AI 메모·확정 탭 뺌 (사용자)
          # 12/10 진단 탭 뺌 (채널 진단과 겹침), 민감도 탭은 팀원 ①~④
        for key in keys:
            self.assertIn(f'data-tab="{key}"', html)
            self.assertIn(f'id="pane-{key}"', html)
        for key in ("diag", "memo", "confirm", "month"):
            self.assertNotIn(f'id="pane-{key}"', html)
        self.assertIn('id="pane-options" role="tabpanel" data-tab="options">', html)  # 첫 탭(선택지 비교)만 보임
        self.assertIn("할인 전 이익 기준", html)  # 12/10 지급 기준안 '전체 열 보기'에서 옮긴 열
        import re
        self.assertEqual(html.count('role="tabpanel"'), 4)
        self.assertEqual(len(re.findall(r'role="tabpanel" data-tab="\w+" hidden>', html)), 3)
        from web import policy_view as V
        rec = V.compare_now()["recommended"]
        self.assertIn(f"/policy?base={rec}#whatif", html)  # 12/08 추천 후보 → What-If 기준안
        self.assertIn("지금 역할: <b>경영진</b>", html)

    def test_what_if_and_goal(self):
        c = self._client("영업지원팀")
        html = c.get("/policy", query_string={"share": 50, "resp": 3, "hold": 90, "gpm": 0.178,
                                              "goal_metric": "annual_saving", "goal_value": "10000"}).get_data(as_text=True)
        from web import policy_view as V
        k = V.knobs({"share": 50, "resp": 3, "hold": 90, "gpm": 0.178})
        wi = P.what_if(V.to_policy(k))  # 12/08 What-If는 기준안(추천 후보) 위에 조절 칸
        self.assertIn(M.man(wi["annual_saving"]), html)
        self.assertIn("필요한 매출총이익 배분율", html)   # 12/10 화면 용어
        self.assertIn("확정 (경영진만)", html)  # 다른 역할은 단추가 잠김

    def test_goal_company_share_inputs(self):  # 12/07 45 · 45% · 0.45 모두 45%, 안 되는 값은 가능한 범위를 알려 줌
        c = self._client("경영진")
        import re
        got = set()
        for v in ("45", "45%", "0.45"):
            html = c.get("/policy", query_string={"goal_metric": "company_share", "goal_value": v}).get_data(as_text=True)
            m = re.search(r"필요한 매출총이익 배분율 (\d+\.\d+)%", html)
            self.assertIsNotNone(m, v)
            got.add(m.group(1))
        self.assertEqual(len(got), 1, got)  # 12/08 값은 기준안(추천 후보)에 따라 바뀌므로 세 입력이 같은 답인지만
        html = c.get("/policy", query_string={"goal_metric": "company_share", "goal_value": "30"}).get_data(as_text=True)
        self.assertIn("가능한 범위 35% ~ 100%", html)
        self.assertIn("이 목표는 맞출 수 없습니다", html)

    def test_confirm_only_exec(self):
        n0 = sum(1 for x in open(config.SESSION_FILE, encoding="utf-8") if not x.startswith("event_id|")) if config.SESSION_FILE.exists() else 0
        c = self._client("영업지원팀")
        c.post("/policy/confirm", data={"option": "후보1", "reason": "테스트"})
        self.assertNotIn("확정 · 다음 정산부터 적용</b> ·", c.get("/policy").get_data(as_text=True))
        c = self._client("경영진")
        c.post("/policy/confirm", data={"option": "후보1", "reason": "원가 상승 부담을 원래 비율로"})
        html = c.get("/policy").get_data(as_text=True)
        self.assertIn("확정 · 다음 정산부터 적용", html)
        self.assertIn("원가 상승 부담을 원래 비율로", html)
        n1 = sum(1 for x in open(config.SESSION_FILE, encoding="utf-8") if not x.startswith("event_id|")) if config.SESSION_FILE.exists() else 0
        self.assertEqual(n1, n0 + 1)  # 12/07 경영진 확정만 정책확정 사건 1건 (영업지원팀 시도는 기록 안 됨)

    def test_memo_button(self):
        """12/10 AI 메모 탭 없앰: 화면에 메모 칸은 없고, 폼 제출은 선택지 화면으로 돌아감 (메모 내용은 TestFetch.test_memo_json)."""
        c = self._client("내부통제담당")
        r = c.post("/policy/memo", data={"share": 55.7})
        self.assertEqual(r.status_code, 302)
        html = c.get("/policy").get_data(as_text=True)
        self.assertNotIn('id="memo-box"', html)
        self.assertNotIn('id="pane-memo"', html)


@unittest.skipUnless(HAVE, "원본 데이터룸(04_원본데이터)이 없음")
class TestFetch(unittest.TestCase):
    """메모·확정 단추의 fetch 호출: JSON으로 칸만 돌려준다 (폼 제출은 위 테스트처럼 그대로)."""
    H = {"X-Requested-With": "fetch"}
    setUpClass = TestPage.__dict__["setUpClass"]
    tearDownClass = TestPage.__dict__["tearDownClass"]
    _client = TestPage._client

    def test_memo_json(self):
        c = self._client("영업지원팀")
        r = c.post("/policy/memo", data={"share": 50, "resp": 3}, headers=self.H)
        self.assertEqual(r.status_code, 200)
        d = r.get_json()
        self.assertTrue(d["ok"] and d["check"]["ok"], d["check"])
        self.assertIn("pv-memo", d["html"])
        self.assertIn("모두 계산 결과와 맞습니다", d["html"])
        self.assertNotIn("<html", d["html"])

    def test_confirm_json(self):
        c = self._client("영업지원팀")
        d = c.post("/policy/confirm", data={"option": "후보1", "reason": "x"}, headers=self.H).get_json()
        self.assertFalse(d["ok"])
        self.assertIn("역할만", d["html"])
        c = self._client("경영진")
        d = c.post("/policy/confirm", data={"option": "후보2", "reason": ""}, headers=self.H).get_json()
        self.assertFalse(d["ok"])
        d = c.post("/policy/confirm", data={"option": "후보2", "reason": "단계 적용 전 비교"}, headers=self.H).get_json()
        self.assertTrue(d["ok"])
        from web import policy_view as V  # 12/08 선택지 = 현행 + AI 후보
        self.assertIn(next(x["label"] for x in V.compare_now()["cards"] if x["key"] == "후보2"), d["html"])
        self.assertIn("확정 · 다음 정산부터 적용", d["top"])
        d = c.post("/policy/confirm", data={"act": "clear"}, headers=self.H).get_json()
        self.assertTrue(d["ok"])
        self.assertNotIn("pv-draft", d["top"])


if __name__ == "__main__":
    unittest.main()
