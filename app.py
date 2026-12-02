"""W07 판매장려금 지급통제 화면 (11/19 초안, 11/21 시안 반영: 오늘 할 일 카드·결정 맨 위).

실행: streamlit run app.py
원칙: 화면은 판단하지 않는다. 사건을 넘기고(w07/session.py → 사건 처리기), 결과를 보여 줄 뿐이다.
     거부·권한 검사·재검사는 모두 처리기가 하고, 거부되면 아무것도 기록하지 않는다.
"""
from __future__ import annotations

import json
import re
from datetime import date

import pandas as pd
import streamlit as st

from w07 import ai, ar_view, attachments, config, fix_view, home_view, item_view, pdfdoc, report, session, ui
from w07.enums import OPEN_WORK, ClaimStatus, EventType, WorkKind, WorkStatus
from w07.loader import FILES, find_original_dir, load_mock_events
from w07.workflow import add_bdays, allowed_decisions, final_approver, post_only
from w07 import engine
from w07.engine import FLAG_AR as engine_flag_ar

st.set_page_config(page_title="W07 장려금 지급통제", page_icon="🧾", layout="wide", initial_sidebar_state="collapsed")
st.markdown(ui.CSS, unsafe_allow_html=True)
if not getattr(st.container, "_w07", False):  # 11/29 영상 틀: 테두리 상자(st.container(border=True))에 key를 붙여 흰 카드로 그린다
    _orig_container = st.container

    def _card_container(*a_, **k_):
        if k_.get("border") and not k_.get("key"):
            _card_container.n += 1
            k_["key"] = f"wcard-{_card_container.n}"
        return _orig_container(*a_, **k_)
    _card_container._w07, _card_container.n = True, 0
    st.container = _card_container
st.container.n = 0  # 실행마다 같은 순서로 같은 key

ROLES = ["영업지원팀", "영업임원", "채권관리팀", "회계팀", "마스터관리담당", "내부통제담당"]
PAGES = ["① 대기 업무", "② 결재·작업", "③ 사건 입력", "④ 장려금 조회", "이력 (누가·언제·무엇을)", "원천 데이터",
         "⑤ 은행 이체 결과", "⓪ 장려금 적재·판정", "거래처 증감표", "대리점 정보변경", "소명 완료"]
MENU, EXTRA = [PAGES[7]] + PAGES[:4], PAGES[4:6]  # 11/25: 적재·판정 화면을 맨 앞에 (11/29 위쪽 메뉴로 바뀜, 아래 TOP)
# 11/29 시연 영상 틀: 위쪽 메뉴 6개. 작업 화면(②)은 메뉴별로 작업 종류를 나눠 보여 준다. 화면 이름 '채권 검토'(코드 이름 채권협의)
TOP = ["업무 요약", "결재", "소명", "정보변경", "채권 검토", "사후검토", "지급", "이력"]
SUBS = {"업무 요약": [("오늘 업무", PAGES[0]), ("적재·판정", PAGES[7])],
        "소명": [("소명 요청", PAGES[1]), ("소명 회신", PAGES[2]), ("소명 완료", PAGES[10])],  # 11/30 요청 → 회신 → 완료
        "이력": [("이력", PAGES[4]), ("장려금 조회", PAGES[3]), ("거래처 증감표", PAGES[8]), ("원천 데이터", PAGES[5])]}
TOP_PAGE = {"정보변경": PAGES[9], "지급": PAGES[6]}  # 11/30 하위 화면 없이 한 화면인 위쪽 메뉴


def top_of_work(w) -> str:
    """작업이 어느 위쪽 메뉴에 속하나."""
    k = WorkKind(w["kind"])
    if k == WorkKind.채권협의 or (k == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK):
        return "채권 검토"
    return {WorkKind.소명요청: "소명", WorkKind.사후검토: "사후검토"}.get(k, "결재")


def top_of(page: str, work: str | None = None) -> str:
    for t_, p_ in TOP_PAGE.items():
        if page == p_:
            return t_
    if page == PAGES[1]:
        try:
            return top_of_work(s.work(work)) if work else st.session_state.get("top", "결재")
        except Exception:  # noqa: BLE001
            return "결재"
    for t_, subs in SUBS.items():
        if page in [p_ for _, p_ in subs]:
            return t_
    return "업무 요약"
# 소명 질문을 화면에 보일 때 쓰는 열린 문장 (대리점·입금 번호 없이). 대리점 요청서에는 config.INQUIRY_QUESTIONS의 구체 문장이 나간다
GENERIC_Q = {"관계": "대표자·주소·정산계좌 등 정보를 함께 쓰는 사유",
             "입금계좌": "입금이 다른 대리점 정산계좌에서 이루어진 사유",
             "정보변경": "대리점 정보(정산계좌 등) 변경 사유",
             "과거관계": "2026년 1~5월에도 같은 관계였는지 여부",
             "건별보류": "장려금 실적 근거 확인",
             "계좌확인": "정산계좌 확인 (지급 실패)",
             "추가자료": "앞선 회신에 대한 추가 자료",
             "결재보류": "장려금 지급 확인을 위한 자료",
             "사후관계확인": "2026년 1~5월 지급 당시 대표자·사업장·정산계좌를 함께 쓰는 관계였는지와 그 기간",
             "사후추가확인": "2026년 1~5월 관계에 대한 추가 확인"}
GROUP_Q_ORDER = ["관계", "입금계좌", "과거관계"]  # G39 그룹 합본 소명의 공통 질문 (화면에서 이 순서로 앞에, 이번 사유는 뒤에)
ROLE_MENU = {"회계팀": [PAGES[6]]}  # 역할 전용 메뉴: 은행 이체 결과는 회계팀으로 접속했을 때만 보인다 (11/23)  # 이력·원천 데이터는 메뉴 대신 사이드바 맨 아래 접힌 칸에서 연다 (관리·감사용, 11/23)
# 1차 발표 시연(5분 중 약 2.5분) 3장면 + 질의응답용. (이름, 머리 안내문, 바로가기: (메뉴 번호, 역할, 작업)) — 11/23
SCENES = [
    ("—", "", None),
    ("표지", "W07 판매장려금 지급통제 — 정상은 빠르게, 예외는 정확하게. 규칙은 코드가 판정하고, AI는 확인할 점과 추천을 내고, "
            "결정은 권한 있는 사람이 합니다", (1, "영업지원팀", None)),
    ("①-1 G-01 상신", "대표자·주소·계좌를 공유한 3개 대리점을 한 그룹(G-01)으로 묶으면 6월 합산 3,888,097원 > 200만원 → 영업임원 결재. "
                     "영업지원팀은 규칙 추천과 AI가 찾은 확인할 점을 보고 상신만 합니다", (2, "영업지원팀", "AP-0004")),
    ("①-2 G-01 결정", "영업임원은 사실 확인을 체크한 뒤 승인·조건부 승인·보류·반려 중에서 결정합니다. 결정 근거는 모두 이력으로 남습니다",
     (2, "영업임원", "AP-0004")),
    ("②-1 정보 정정", "G-01의 D-037이 정산계좌를 바꿈 → 일치 항목이 줄어도 변경 전 그룹을 유지하고(R9) 그룹 합본 소명 요청 1건",
     (10, config.TEAM_MASTER, None)),
    ("②-2 증빙 대조", "회신 증빙의 계좌를 코드가 정정 값과 대조 → 처음 다르면 '추가자료 요청', 다시 다르면 '불인정' 추천 (G44)",
     (2, "영업지원팀", "IQ-0001")),
    ("②-3 결재 복귀", "불인정은 반려가 아닙니다 → 원래 결재로 돌아가 '회사 직접 확인' 조건부 승인 또는 반려만 가능 (G40)",
     (2, "영업임원", "AP-0004")),
    ("③-1 사후검토", "이미 지급된 1~5월 G-01 15건 22,238,349원 → AI 사후검토 보고서(승인 당시 관계는 '확인할 수 없음'). "
                    "1~5월 전결 부서가 올리므로 이해충돌 표시", (2, "영업지원팀", "PR-0001")),
    ("③-2 관계 확인 회신", "상신과 함께 대표자에게 1~5월 관계 확인 요청이 나갔습니다 → 회신 자료를 올리면 AI가 어느 질문의 답인지 "
                         "나누고, 담당자가 확인한 뒤 접수합니다", (3, "영업지원팀", "PR-0001")),
    ("③-3 사후 결정", "관계 확인 회신 뒤 영업임원이 사후 승인 · 회수 협의 · 추가 확인 요청 중에서 결정", (2, "영업임원", "PR-0001")),
    ("마무리", "규칙 통과 12건은 한 번에, 부서 신호가 모인 2건과 예외는 정확하게 — 모든 판정·추천·결정은 이력으로 남습니다",
     (5, "영업지원팀", None)),
    ("(질문) 규칙 통과", "규칙에 하나도 안 걸리고 부서 신호도 모이지 않은 12건(9,903,124원)은 영업지원팀이 한 번에 승인 → 지급예정",
     (2, "영업지원팀", "AP-0001")),
    ("(질문) 부서 신호 겹침", "각 부서 규칙으로는 통과지만 서로 다른 부서 신호가 한 대리점에 모인 2건(D-033 반려+채권 근접, "
                          "D-041 관계+채권 규모) → 건별 확인 뒤 결재 (12/02)", (2, "영업지원팀", "AP-0002")),
    ("(질문) 확인할 점", "규칙에는 안 걸리지만 AI가 지난 회차·마스터 변경에서 찾은 확인할 점 (D-018)", (2, "영업지원팀", "AP-0003")),
    ("(질문) 결재 보류", "영업임원 보류 → 대리점별 확인 요청 → 회신이 끝나면 같은 결재자에게 복귀 (G41)", (2, "영업임원", "AP-0004")),
    ("(질문) 지급 회차", "소명 기한 = 5영업일과 다음 지급 회차 마감 중 빠른 날 → 월말 요청은 기한이 당겨짐 (G43)", (2, "영업지원팀", "IQ-0001")),
]
SCENE_TEXT = {n: t for n, t, _ in SCENES}
SCENE_NAV = {n: v for n, _, v in SCENES}


def won(n) -> str:
    return f"{int(n or 0):,}원"


def dday(due: str | None, today: date) -> str:
    if not due:
        return "-"
    d = (date.fromisoformat(due) - today).days
    return "D-day" if d == 0 else (f"D-{d}" if d > 0 else f"D+{-d} 경과")


def work_amount(s, wid: str) -> tuple[int, int]:
    r = s.one("SELECT COUNT(*) n, COALESCE(SUM(c.amount),0) amt FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
              "WHERE l.work_id=? AND (l.result IS NULL OR l.result != '제외')", (wid,))
    return r["n"], r["amt"]


def ai_of(s, wid: str):
    return s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))


def _reset_open() -> None:
    """12/02 메뉴를 누르거나 업무를 열면 건별 상세(2단)가 아니라 무조건 그 업무의 요약부터 (열어 둔 건 번호를 모두 비움)."""
    for k_, v_ in list(st.session_state.items()):
        if str(k_).startswith(("arst-", "itst-", "pcst-")) and isinstance(v_, dict):
            v_["open"] = None


def go(page: str, **state) -> None:
    """화면 이동. 메뉴 위젯이 이미 그려진 뒤에는 page 값을 바꿀 수 없으므로
    이동할 곳을 적어 두고 다음 실행 맨 앞(위젯을 그리기 전)에 반영한다."""
    _reset_open()
    st.session_state._goto = {"page": page, "extra": None, "top": top_of(page, state.get("work")), "iq_review": False,
                              "iq_pick": state.get("work") if str(state.get("work") or "").startswith("IQ-")
                              and not state.get("iq_review") else None,  # 11/30 소명 업무 열기 = 그 건 상세
                              **({} if page in (PAGES[2], PAGES[9]) else {"reply_focus": False, "fix_done": False}), **state}
    st.rerun()


def cond_of_iq(s, iq: str) -> str | None:
    """11/30 이 소명과 연결된 조건 이행 작업 (조건부 승인 조건 '소명 회신 제출')."""
    for w_ in s.q("SELECT work_id, detail FROM work_item WHERE kind='조건이행' ORDER BY work_id DESC"):
        if json.loads(w_["detail"]).get("소명") == iq:
            return w_["work_id"]
    return json.loads(s.work(iq)["detail"]).get("조건")


def cd_with_iq(w) -> bool:
    """12/01 조건 '소명 회신 제출'로 생긴 조건 확인(CD)은 소명(IQ) 하나로 보이게 대기 목록에서 뺀다
    (소명 인정 때 자동 종료되는 기존 동작은 그대로)."""
    return w["kind"] == WorkKind.조건이행 and bool(json.loads(w["detail"] or "{}").get("소명"))


def next_open(role_: str, skip: str | None = None):
    """12/01 완료 화면 '다음 대기 업무 열기': 이 역할의 열린 업무 중 기한이 가장 이른 것 (작업 번호, 짧은 이름)."""
    ws = sorted((w_ for w_ in s.open_works() if w_["assignee"] == role_ and w_["work_id"] != skip and not cd_with_iq(w_)),
                key=lambda w_: (w_["due_date"] or "9999", w_["work_id"]))
    return (ws[0]["work_id"], ui.readable(ws[0]["title"])[:24]) if ws else None


def open_home(wid_: str | None) -> None:
    go(PAGES[1], work=wid_) if wid_ else go(PAGES[0])


def reply_iq_for(s, wid: str):
    """사후검토(PR)의 관계 확인 소명 중 아직 열린 것 (회신 영역 바로가기용)."""
    d = json.loads(s.work(wid)["detail"])
    return next((iq for iq in reversed(d.get("관계 확인", []))
                 if WorkStatus(s.work(iq)["status"]) in OPEN_WORK), None)


def go_reply(iq: str) -> None:
    """③ 사건 입력의 소명 회신 영역을 맨 위로 열고 그 소명을 미리 골라 둔다 (11/23)."""
    go(PAGES[2], reply_iq=iq, reply_focus=True, role=config.TEAM_SALES_SUPPORT)


def scene_target(nav) -> dict:
    """장면 바로가기의 작업 지정. ③ 사건 입력이면 그 사후검토(PR)·소명의 회신 영역을 맨 위로 연다 (11/23)."""
    if not nav[2]:
        return {}
    if nav[0] == 3:
        iq = reply_iq_for(s, nav[2]) if nav[2].startswith("PR-") else nav[2]
        return {"reply_iq": iq, "reply_focus": True} if iq else {}
    return {"work": nav[2]}


def do_submit(event_type: EventType, payload: dict, ref: str, reason: str, then: dict | None = None, **kw) -> None:
    """then: 성공하면 이동할 곳 (예: 소명 회신 접수 뒤 그 소명 요청 화면)."""
    try:
        with st.spinner("처리 중입니다. AI 검토가 새로 필요하면 수십 초 걸릴 수 있으니 버튼을 다시 누르지 마세요."):
            store, ev = session.submit(event_type, payload, ref, reason, role=st.session_state.get("role"), **kw)
        st.session_state.flash = ("ok", session.effects(store, ev.event_id), f"{ev.event_id} {ev.event_type}")
        if then:
            st.session_state._goto = {"extra": None, "reply_focus": False, "fix_done": False, **then}
    except session.SubmitError as e:
        st.session_state.flash = ("err", str(e), event_type.value)
    st.rerun()


def show_flash() -> None:
    f = st.session_state.pop("flash", None)
    if not f:
        return
    kind, body, label = f
    if kind == "err" and label == EventType.마스터정정.value:
        st.session_state.fix_done = False  # 정정이 거부되면 정정 상자를 접지 않는다
    if kind == "err":
        st.error(f"**거부됨 ({label})** — {body}\n\n세션에 기록하지 않았습니다. 상태는 바뀌지 않았습니다.")
        return
    # 처리 결과는 요약만 보이고 자세한 이력은 접어 둔다 (11/23 ③ 사건 입력 → 11/24 모든 화면)
    made =[x.split("] 작업 생성 ", 1)[1] for x in body.works if "] 작업 생성 " in x]
    def _menu(wid_: str) -> str:  # 12/01 예전 메뉴 이름(② 결재·작업) 대신 지금 위쪽 메뉴 이름
        return {"IQ": "소명", "CO": "채권 검토", "PR": "사후검토", "CD": "결재"}.get((wid_ or "")[:2], "결재")
    recs = [f"AI 1차 추천: **{a['rec']}** → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 확인" for a in body.ai
            if a["source"] != "시스템 규칙"]
    moved = [x.split(" (", 1)[0] for x in body.claims]  # '승인대기 → 지급예정: 16건' (장려금 번호 목록은 접힌 곳에)
    head_word = "접수됨" if page in (PAGES[2], PAGES[9]) else "처리됨"
    st.success("  \n".join([f"**{head_word}: {label}**"] + [f"장려금 {x}" for x in moved]
                           + [f"새 작업: {ui.readable(x).rsplit(' → ', 1)[0]}" for x in made] + recs))
    with st.expander(f"처리 내용 자세히 (이력 {body.lines}줄)"):
        for a in body.ai:  # 새 1차 검토는 맨 위에 크게: 결과가 다른 화면에만 있으면 반응이 없어 보인다
            if a["source"] == "시스템 규칙":
                st.info(f"**시스템 규칙 추천 ({a['work_id']}): {a['rec']}**\n\n{a['summary']}\n\n"
                        f"결정은 담당자가 합니다 → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 여세요.")
                continue
            st.info(f"**AI 1차 추천 ({a['work_id']}): {a['rec']}** · 검증 {a['verdict']} · 사실 정확도 {a['fact']} · "
                    f"권고 확신 {a['conf']} · {a['source']}\n\n{a['summary']}\n\n"
                    f"결정은 담당자가 합니다 → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 여세요.")
        for pt in body.points:
            if pt["status"] in ("AI", "저장한 답") and pt["findings"]:
                st.warning(f"**AI가 찾은 확인할 점 ({pt['work_id']}): {len(pt['findings'])}개** — "
                           + " / ".join(f"{f['agency']} {f['point']}" for f in pt["findings"]))
        cols = st.columns(3)
        with cols[0]:
            st.markdown("**처리 내용**")
            for x in body.other + body.items or ["—"]:
                st.caption(x)
        with cols[1]:
            st.markdown("**작업 변화**")
            for x in body.works or ["—"]:
                st.caption(x)
        with cols[2]:
            st.markdown("**장려금 상태 변화**")
            for x in body.claims or ["—"]:
                st.caption(x)


# ------------------------------------------------------------------ 데이터
s = session.build()
today = s.processor.today
from w07 import rollforward as _rf
_rf.set_live(s)  # 11/30 증감표에 7월 이후 시연 중 생긴 일(지급·상계·입금)을 넣는다
# 11/24: 화면에 쓰는 모든 글(markdown·caption·info·warning·success·error)에서 대리점 번호 → 상호.
# 저장값·AI 원문·내려받는 문서는 번호 그대로. 상호 옆 작은 번호는 다른 하이픈(‑)이라 바뀌지 않는다.
from streamlit.delta_generator import DeltaGenerator as _DG
if not getattr(_DG, "_w07_named", False):
    import sys as _sys

    def _nm(body):  # 매번 최신 w07.ui를 쓴다 (서버가 ui.py를 다시 읽어도 이름 목록이 맞게)
        u = _sys.modules.get("w07.ui")
        if not (u and isinstance(body, str)):
            return body
        # 12/01: '1~5월'의 ~ 두 개가 취소선(~~)으로 읽혀 '15월'로 보이던 것 → 글자 그대로 보이게 (HTML 안에서도 같은 ~)
        out = u.plain(u.named(body, u.NAMES))  # plain: 채권 협의 → 채권 검토 등 화면 말
        return out if "<style" in out else out.replace("~", "&#126;")  # CSS의 ~ 선택자는 그대로

    def _named_out(fn):
        def wrapped(self, body, *a, **k):
            return fn(self, _nm(body), *a, **k)
        return wrapped
    for _n in ("markdown", "caption", "info", "warning", "success", "error"):
        setattr(_DG, _n, _named_out(getattr(_DG, _n)))
        _bound = getattr(st, _n)  # st.markdown 등은 시작 때 묶인 함수라 따로 감싼다
        setattr(st, _n, (lambda f: (lambda body, *a, **k: f(_nm(body), *a, **k)))(_bound))
    _DG._w07_named = True
# 11/24: 화면 글 속 대리점 번호 → 상호 (정정 반영한 현재 이름). ui.esc·ui.readable이 이 목록으로 바꿔 보여 준다
ui.NAMES.clear()
for a_ in sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a: a.valid_from):
    if a_.valid_from <= today:
        ui.NAMES[a_.agency_id] = a_.name
# 11/24: 그룹·장려금·입금·작업 번호도 화면에서는 이름으로 (ui.named가 씀)
ui.GROUPS.clear()
for g_ in s.q("SELECT group_id, group_members FROM claim_eval WHERE group_id IS NOT NULL ORDER BY run_id"):
    mem_ = [m.strip() for m in (g_["group_members"] or "").split(",") if m.strip()]
    if mem_:
        ui.GROUPS[g_["group_id"]] = ui.NAMES.get(mem_[0], mem_[0]) + (f" 외 {len(mem_) - 1}곳" if len(mem_) > 1 else "")
ui.REBATES.clear()
for r_ in s.q("SELECT rebate_id, agency_id, period_ym, amount FROM claim"):
    ui.REBATES[r_["rebate_id"]] = f'{ui.NAMES.get(r_["agency_id"], r_["agency_id"])} {int(r_["period_ym"][5:])}월분({ui.man(r_["amount"])})'
ui.DEPOSITS.clear()
for d_ in session.dataset().deposits:
    ui.DEPOSITS[d_.deposit_id] = f"{d_.deposit_date.month}/{d_.deposit_date.day} {ui.man(d_.amount)}"
ui.WORKS.clear()
for w_ in s.q("SELECT * FROM work_item"):
    ui.WORKS[w_["work_id"]] = ui.ref_label(w_, ui.NAMES)
st.session_state.setdefault("page", PAGES[0])
_g = st.session_state.pop("_goto", {})
st.session_state.update(_g)  # go()로 요청한 이동 반영
if _g:  # 11/29: 하위 화면 고르기 칸이 예전 선택(예: 적재·판정)을 기억해 이동을 되돌리지 않게 비운다
    for _k in [k_ for k_ in st.session_state if str(k_).startswith("sub-")]:
        del st.session_state[_k]
if not st.session_state.get("_qp_done"):  # 녹화용 바로가기: ?page=2&work=AP-0004&role=영업임원&scene=S1-3 예외 결재
    qp = st.query_params
    if qp.get("page", "").isdigit() and 1 <= int(qp["page"]) <= len(PAGES):
        st.session_state.page = PAGES[int(qp["page"]) - 1]
    if qp.get("role") in ROLES:
        st.session_state.role = qp["role"]
    if qp.get("work"):
        st.session_state.work = qp["work"]
        if qp["work"].startswith("IQ-"):
            st.session_state.iq_pick = qp["work"]  # 11/30 소명 요청은 목록 → 상세
    if qp.get("scene") in SCENE_TEXT:
        st.session_state.scene = qp["scene"]
    st.session_state.top = top_of(st.session_state.page, st.session_state.get("work"))
    st.session_state._qp_done = True

# ------------------------------------------------------------------ 위쪽 띠 (11/29 시연 영상 틀)
st.session_state.setdefault("top", top_of(st.session_state.page, st.session_state.get("work")))


def _top_changed() -> None:
    t_ = st.session_state.get("top") or "업무 요약"
    st.session_state.top = t_
    st.session_state.page = SUBS[t_][0][1] if t_ in SUBS else TOP_PAGE.get(t_, PAGES[1])
    st.session_state.update(extra=None, reply_focus=False, fix_done=False, iq_review=False, iq_pick=None)
    st.session_state.pop("work", None)
    _reset_open()


with st.container(key="topbar"):
    tb = st.columns([8.6, 1.0, 1.5], vertical_alignment="center")
    tb[0].segmented_control("메뉴", TOP, key="top", label_visibility="collapsed", on_change=_top_changed)
    tb[1].markdown(f'<div class="w-topdate">{today:%m-%d} ({"월화수목금토일"[today.weekday()]})</div>', unsafe_allow_html=True)
    role = tb[2].selectbox("역할", ROLES, key="role", label_visibility="collapsed")
top = st.session_state.get("top") or "업무 요약"
# 12/02 화면이 바뀌면(메뉴·업무·건 상세 열고 닫기·다음 건) 항상 맨 위부터
_view = repr((st.session_state.get("page"), top, st.session_state.get("work"), st.session_state.get("iq_review"),
              sorted((str(k_), str(v_.get("open"))) for k_, v_ in st.session_state.items()
                     if str(k_).startswith(("itst-", "arst-", "pcst-")) and isinstance(v_, dict))))
if st.session_state.get("_last_view") != _view:
    st.session_state["_last_view"] = _view
    import streamlit.components.v1 as _cv1
    _cv1.html("<script>/*%d*/(function(){var d=window.parent.document;"
              "[d.querySelector('[data-testid=\"stMain\"]'),d.querySelector('section.main'),d.scrollingElement]"
              ".forEach(function(e){if(e)e.scrollTo(0,0)});window.parent.scrollTo(0,0);})();</script>" % (hash(_view) % 100000),
              height=0)
mine = [w for w in s.open_works() if w["assignee"] == role and not cd_with_iq(w)]  # 12/01 조건 소명은 소명 하나로
if top in SUBS:  # 하위 화면 (업무 요약: 오늘 업무·적재·판정 / 소명: 업무·입력 / 이력: 이력·조회·지급·원천)
    labels = [x for x, _ in SUBS[top]]
    cur_sub = next((x for x, p_ in SUBS[top] if p_ == st.session_state.page), labels[0])
    if top == "소명" and st.session_state.page == PAGES[1] and st.session_state.get("iq_review"):
        cur_sub = "소명 회신"  # 11/29 회신 검토·결정은 소명 회신 단계
    # 11/29: key에 지금 화면을 넣는다. 같은 key면 버튼 이동(go) 뒤에도 브라우저가 예전 선택을 기억했다가
    # 다음 실행(파일 올리기 등)에 돌려보내 이전 화면으로 튕겼다
    pick = st.segmented_control("화면", labels, default=cur_sub, key=f"sub-{top}-{labels.index(cur_sub)}",
                                label_visibility="collapsed")
    if pick and pick != cur_sub:
        st.session_state.page = dict(SUBS[top])[pick]
        st.session_state.pop("work", None)
        _reset_open()
        st.session_state.iq_review = False
        st.session_state.iq_pick = None
        st.rerun()
    if not pick:
        st.session_state.page = dict(SUBS[top])[cur_sub]
elif top in TOP_PAGE:
    st.session_state.page = TOP_PAGE[top]
else:
    st.session_state.page = PAGES[1]
page = st.session_state.page

# ------------------------------------------------------------------ 사이드바 (시연 도구만)
with st.sidebar:
    # 11/30 알림: 역할별 열린 업무 건수 + 시연 입력으로 새로 생긴 업무 (다른 부서에 넘어간 일을 놓치지 않게)
    _open_all = s.open_works()
    _new = [w_ for w_ in s.q("SELECT w.* FROM work_item w JOIN event e ON e.event_id=w.created_event "
                             "WHERE e.source='모의' AND w.status IN ('열림','검토중','기한경과') ORDER BY w.work_id DESC")
            if not (w_["kind"] == WorkKind.조건이행 and json.loads(w_["detail"]).get("소명"))]
    _cnt = {r_: sum(1 for w_ in _open_all if w_["assignee"] == r_) for r_ in ROLES}
    _newc = {r_: sum(1 for w_ in _new if w_["assignee"] == r_) for r_ in ROLES}
    st.markdown("### 🔔 알림" + (f" <span class='w-chip w-red'>새 업무 {len(_new)}</span>" if _new else ""), unsafe_allow_html=True)
    st.markdown("".join(f"<div style='display:flex;justify-content:space-between;font-size:.88rem;padding:2px 0'>"
                        f"<span>{'▶ ' if r_ == st.session_state.get('role') else ''}{r_}</span>"
                        f"<span>{'<b style=color:#DC2626>새 ' + str(_newc[r_]) + '</b> · ' if _newc[r_] else ''}열린 {_cnt[r_]}</span></div>"
                        for r_ in ROLES if _cnt[r_]), unsafe_allow_html=True)
    for w_ in _new[:6]:
        _c1, _c2 = st.columns([4, 1.3], vertical_alignment="center")
        _c1.markdown(f"<div class='w-small'><b>{ui.esc(w_['assignee'])}</b> · {ui.esc(ui.readable(w_['title'])[:34])}</div>",
                     unsafe_allow_html=True)
        if _c2.button("열기", key=f"nt-{w_['work_id']}"):
            go(PAGES[1], work=w_["work_id"], role=w_["assignee"])
    st.divider()
    st.markdown("### 📋 업무 관리")  # 11/30 대기 업무와 끝난 업무를 나눠 관리 · 끝난 일은 다른 부서 것도 열람
    _tab = st.segmented_control("업무 구분", ["대기", "완료"], default="대기", key="sb-tab", label_visibility="collapsed")
    if _tab == "완료":
        _dept = st.selectbox("부서", ROLES, index=ROLES.index(st.session_state.get("role", ROLES[0])), key="sb-dept")
        _done = s.q("SELECT * FROM work_item WHERE assignee=? AND status IN ('완료','취소') "
                    "ORDER BY COALESCE(decided_at, created_at) DESC, work_id DESC", (_dept,))
        st.caption(f"{_dept} 완료 {len(_done)}건" + ("" if _dept == st.session_state.get("role") else " · 열람만"))
        _list = _done
    else:
        _list = sorted((w_ for w_ in _open_all if w_["assignee"] == st.session_state.get("role")
                        and not (w_["kind"] == WorkKind.조건이행 and json.loads(w_["detail"]).get("소명"))),
                       key=lambda w_: (w_["due_date"] or "9999", w_["work_id"]))
        st.caption(f"{st.session_state.get('role')} 대기 {len(_list)}건")
    for w_ in _list[:12]:
        _c1, _c2 = st.columns([4, 1.3], vertical_alignment="center")
        _c1.markdown(f"<div class='w-small'><b>{ui.esc(top_of_work(w_))}</b> · {ui.esc(ui.readable(w_['title'])[:30])}"
                     + (f" · {ui.esc(w_['decision'] or w_['status'])}" if _tab == "완료" else
                        f" · 기한 {(w_['due_date'] or '-')[5:]}") + "</div>", unsafe_allow_html=True)
        if _c2.button("열기", key=f"sb-{_tab}-{w_['work_id']}"):
            go(PAGES[1], work=w_["work_id"])
    if len(_list) > 12:
        st.caption(f"외 {len(_list) - 12}건 · 이력 메뉴에서 전체를 봅니다")
    st.divider()
    st.markdown("### 📅 업무일")
    st.markdown(f"## {today:%Y-%m-%d} ({'월화수목금토일'[today.weekday()]})")
    nxt = add_bdays(today, 1)
    if st.button(f"다음 영업일 ▶ {nxt:%m/%d}", width="stretch"):
        do_submit(EventType.날짜진행, {"to": nxt.isoformat()}, "-", f"업무일을 {nxt}로 진행", received=nxt)
    with st.expander("날짜 지정해 진행"):
        to = st.date_input("새 업무일", value=add_bdays(today, 6), min_value=add_bdays(today, 1))
        if st.button("이 날짜로 진행", width="stretch"):
            do_submit(EventType.날짜진행, {"to": to.isoformat()}, "-", f"업무일을 {to}로 진행", received=to)
    st.divider()
    st.markdown("### 🎬 시연")
    names = [x[0] for x in SCENES]
    scene = st.selectbox("장면", names, key="scene", format_func=lambda x: ui.named(x, ui.NAMES))
    nav = SCENE_NAV[scene]
    c1, c2 = st.columns(2)
    if nav and c1.button("이 장면 화면", width="stretch", help="장면에 맞는 메뉴·역할·작업을 엽니다"):
        go(PAGES[nav[0] - 1], role=nav[1], **scene_target(nav))
    i = names.index(scene)
    if i + 1 < len(names) and c2.button("다음 장면 ▶", width="stretch"):
        nxt_nav = SCENE_NAV[names[i + 1]]
        extra = {"role": nxt_nav[1], **scene_target(nxt_nav)} if nxt_nav else {}
        go(PAGES[nxt_nav[0] - 1] if nxt_nav else page, scene=names[i + 1], **extra)
    n_input = sum(1 for _ in open(config.SESSION_FILE, encoding="utf-8")) - 1 if config.SESSION_FILE.exists() else 0
    st.caption(f"시연 입력 **{n_input}건** · 업무일 {today:%m/%d}" + (" · 원본 적재 직후 상태" if not n_input else ""))
    sure = st.checkbox("처음 상태(7/1)로 되돌리기", key="reset-sure", disabled=not n_input,
                       help="시연 입력을 보관 폴더로 옮기고(지우지 않음) 원본 적재 직후로 돌아갑니다")
    if st.button("⟲ 처음으로 (초기화)", width="stretch", type="primary", disabled=not (sure and n_input),
                 help="위 칸을 체크해야 눌립니다" if n_input else "이미 처음 상태입니다"):
        moved = session.reset()
        st.session_state.flash = ("ok", session.Effects("초기화"), "처음 상태로" + (f" · 보관 {moved.name}" if moved else ""))
        go(PAGES[0], scene="표지", role="영업지원팀", **{"reset-sure": False})

# ------------------------------------------------------------------ 머리 (장면 안내만)
text = SCENE_TEXT[scene]
if text and scene != "표지":  # 11/24: 표지 장면 설명 상자는 화면에 띄우지 않는다
    st.info(f"**{scene}**  \n{text}")
show_flash()

# ------------------------------------------------------------------ ① 오늘 할 일 (시안 1)
if page == PAGES[0]:
    opened = s.open_works()
    mine_sorted = sorted(mine, key=lambda w: (w["due_date"] or "9999", -work_amount(s, w["work_id"])[1]))
    # 11/29 시연 영상 02: 생성 알림 → 업무흐름 → 장려금 상태. 내 대기 업무 목록은 그 아래 접어 둔다
    def _ai_count(wid_):
        pt = s.one("SELECT status, findings_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid_,))
        return len(json.loads(pt["findings_json"])) if pt and pt["status"] in ("AI", "저장한 답") else 0
    home_view.render(st, s, role, today, work_amount, _ai_count, lambda wid_: go(PAGES[1], work=wid_),
                     {w["work_id"] for w in opened})
    box = st.expander(f"{role} 대기 업무 {len(mine_sorted)}건 (소명·조건 이행 등 모든 작업)", expanded=False)
    if not mine_sorted:
        box.success(f"{role}의 대기 업무가 없습니다. 타 부서 업무는 아래 '전체 현황 자세히'에서 볼 수 있습니다.")
    for w in mine_sorted:
        wid_ = w["work_id"]
        n_, amt_ = work_amount(s, wid_)
        r = ai_of(s, wid_)
        ai_part = ""
        if r and r["source"] == "시스템 규칙":
            ai_part = " · 규칙 추천 " + ui.chip(r["recommendation"], ui.rec_color(r["recommendation"]))
            pt = s.one("SELECT status, findings_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid_,))
            if pt and pt["status"] in ("AI", "저장한 답") and json.loads(pt["findings_json"]):
                ai_part += " · " + ui.chip(f"AI 확인할 점 {len(json.loads(pt['findings_json']))}개", "gry")
        elif r:
            ai_part = (" · AI 추천 " + ui.chip(f"{r['recommendation']} · 확신 {r['rec_conf']}", ui.rec_color(r["recommendation"])))
        with box.container(border=True):
            c1, c2 = st.columns([6, 1], vertical_alignment="center")
            c1.markdown(f'{ui.due_chip(w["due_date"], today)} <span class="w-title">{ui.esc(ui.headline(w))}</span>'
                        f'<div class="w-sub">업무: {ui.esc(ui.todo(w))} · {ui.man(amt_)} ({n_}건){ai_part}</div>',
                        unsafe_allow_html=True)
            if c2.button("열기", key=f"open-{wid_}", width="stretch"):
                go(PAGES[1], work=wid_)

    jun = {r["status"]: (r["n"], r["amt"]) for r in s.q(
        "SELECT status, COUNT(*) n, SUM(amount) amt FROM claim WHERE period_ym='2026-06' GROUP BY status")}
    overdue = [w for w in opened if w["status"] == WorkStatus.기한경과]
    stats = [("승인 대기", ClaimStatus.승인대기), ("소명 대기", ClaimStatus.소명대기), ("지급 예정", ClaimStatus.지급예정)]
    cols = st.columns(4) if False else []  # 11/29: 상태 숫자는 위 '장려금 상태' 막대로 (영상 02)
    for c, (label, stt) in zip(cols, stats):
        n_, amt_ = jun.get(stt.value, (0, 0))
        c.markdown(ui.stat(label, f"{n_}건", ui.man(amt_) if n_ else "없음"), unsafe_allow_html=True)
    if overdue:
        st.warning(f"기한 지난 작업 {len(overdue)}건 — 상위자에게 올라갔습니다")

    with st.expander("전체 현황 자세히 (상태별 건수, 모든 부서 작업, 이력 수)"):
        st.markdown("**6월 장려금 40건 — 지금 어디에 있나**")
        order = [ClaimStatus.승인대기, ClaimStatus.소명대기, ClaimStatus.채권협의대기, ClaimStatus.조건이행대기,
                 ClaimStatus.지급예정, ClaimStatus.지급완료, ClaimStatus.지급실패, ClaimStatus.반려]
        cols = st.columns(len(order))
        for c, stt in zip(cols, order):
            n_, amt_ = jun.get(stt.value, (0, 0))
            c.metric(ui.plain(stt.value), f"{n_}건")
            c.caption(ui.man(amt_) if n_ else "　")
        decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
        actors = {r["actor_type"]: r["n"] for r in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
        st.caption(f"열린 작업 {len(opened)}건 · 사람 결정 {decisions}번(40건을 작업 단위로 결정) · "
                   f"이력 {sum(actors.values())}줄 (시스템 {actors.get('시스템', 0)} · AI {actors.get('AI', 0)} · 사람 {actors.get('사람', 0)})")
        st.markdown("**모든 부서의 열린 작업** (기한 빠른 순 → 금액 큰 순)")
        rows = []
        for w in opened:
            n_, amt_ = work_amount(s, w["work_id"])
            r = ai_of(s, w["work_id"])
            rows.append({"작업": w["work_id"], "제목": ui.name(w), "담당": w["assignee"], "금액": ui.man(amt_), "_amt": amt_,
                         "기한": w["due_date"], "D-day": dday(w["due_date"], today), "상태": w["status"],
                         "추천": ((("규칙 " if r["source"] == "시스템 규칙" else "AI ") + r["recommendation"]) if r else ""),
                         "AI 신뢰도": ("-" if r["source"] == "시스템 규칙" else f"사실 {r['fact_conf']} · 권고 {r['rec_conf']}") if r else ""})
        rows.sort(key=lambda x: (x["기한"] or "9999", -x["_amt"]))
        if rows:
            st.dataframe(pd.DataFrame(rows).drop(columns="_amt"), hide_index=True, width="stretch")
            pick = st.selectbox("작업 열기", [r["작업"] for r in rows],
                                format_func=lambda x: next(f"{r['제목']} [{r['상태']}]" for r in rows if r["작업"] == x))
            if st.button("열기 →"):
                go(PAGES[1], work=pick)

# ------------------------------------------------------------------ ② 결재·작업 (시안 2)
elif page == PAGES[1] and top == "소명" and not st.session_state.get("iq_review") and not st.session_state.get("iq_pick"):
    # 11/30 소명 요청 목록: 건마다 한 줄(상태·질문·기한) → 열기(상세: 요청서·미리보기·요청 완료) → 소명 회신 → 소명 완료
    iqs_ = [w_ for w_ in s.open_works() if w_["kind"] == WorkKind.소명요청]
    st.markdown(ui.page_head("소명 › 소명 요청", "소명 요청", "요청서를 보내면 회신 대기 → 소명 회신에서 증빙·검토 → 소명 완료"),
                unsafe_allow_html=True)

    def _iq_state(d_):
        return "회신 들어옴" if ui.replied(d_) else "회신 대기" if d_.get("발송일") else "요청 전"
    _ds = {w_["work_id"]: json.loads(w_["detail"]) for w_ in iqs_}
    _n = {k_: sum(1 for x in _ds.values() if _iq_state(x) == k_) for k_ in ("요청 전", "회신 대기", "회신 들어옴")}
    st.markdown(ui.card("소명 요약", f"열린 소명 {len(iqs_)}건 · 담당 {config.TEAM_SALES_SUPPORT}",
                        ui.tiles([("요청 전", f"{_n['요청 전']}건", "요청서를 보내야 함", "warn" if _n["요청 전"] else ""),
                                  ("회신 대기", f"{_n['회신 대기']}건", "대리점 회신을 기다림"),
                                  ("회신 들어옴", f"{_n['회신 들어옴']}건", "소명 회신에서 검토·결정", "blu" if _n["회신 들어옴"] else "")])),
                unsafe_allow_html=True)
    if not iqs_:
        st.info("열린 소명 요청이 없습니다. 끝난 소명은 소명 완료 탭에서 봅니다.")
    for w_ in iqs_:
        d_ = _ds[w_["work_id"]]
        stt_ = _iq_state(d_)
        qs_ = d_.get("questions", [])
        with st.container(border=True):
            cc = st.columns([3.6, 1.6, 1.4, 1.4, 1.2], vertical_alignment="center")
            cc[0].markdown(f'<b>{ui.esc(ui.name(w_))}</b>'
                           + (f'<div class="w-small">조건부 승인 조건 포함 ({ui.esc(cond_of_iq(s, w_["work_id"]))})</div>'
                              if cond_of_iq(s, w_["work_id"]) else ""), unsafe_allow_html=True)
            cc[1].markdown(f'<div class="w-small">질문</div>{len(qs_)}개 · 답함 {sum(q["status"] == "답함" for q in qs_)}',
                           unsafe_allow_html=True)
            cc[2].markdown(ui.due_chip(w_["due_date"], today), unsafe_allow_html=True)
            cc[3].markdown(ui.chip(stt_, {"요청 전": "gry", "회신 대기": "yel", "회신 들어옴": "grn"}[stt_]), unsafe_allow_html=True)
            if stt_ == "회신 들어옴":
                if cc[4].button("검토", key=f"iql-rv-{w_['work_id']}", type="primary"):
                    go(PAGES[1], work=w_["work_id"], iq_review=True)
            elif cc[4].button("열기", key=f"iql-{w_['work_id']}", type="primary" if stt_ == "요청 전" else "secondary"):
                go(PAGES[1], work=w_["work_id"], iq_pick=w_["work_id"])

elif page == PAGES[1]:
    works = s.q("SELECT * FROM work_item ORDER BY CASE WHEN status IN ('열림','검토중','기한경과') THEN 0 ELSE 1 END, work_id")
    all_ids = [w["work_id"] for w in works]
    if not all_ids:
        st.info("작업이 없습니다.")
        st.stop()
    # 11/24: 선택 상자에는 지금 부서가 할 일(열린 작업)만. 처리한 일·다른 부서 일은 아래 접힌 칸에서 연다
    role_now = st.session_state.get("role")
    in_menu = [w for w in works if top_of_work(w) == top  # 11/29 위쪽 메뉴별 작업 종류
               and not (w["kind"] == WorkKind.조건이행 and json.loads(w["detail"]).get("소명"))]  # 11/30 조건 소명은 소명 탭에서
    ids = [w["work_id"] for w in in_menu if w["assignee"] == role_now and WorkStatus(w["status"]) in OPEN_WORK
           and not cd_with_iq(w)]  # 12/01 조건 '소명 회신 제출' CD는 소명 하나로 보임
    by_id = {w["work_id"]: w for w in works}
    cur = st.session_state.get("work")
    # 11/30 위 띠에는 열린 내 업무만. 끝난 일·다른 부서의 끝난 일은 사이드바 '업무 관리'에서 열어 본다(링크·알림으로 연 건도 그대로 보임)
    viewing = cur in by_id and cur not in ids and top_of_work(by_id[cur]) == top
    if not viewing and cur not in ids:
        if not ids:
            st.info(f"{role_now}의 '{top}' 대기 업무가 없습니다. 끝난 업무와 다른 부서의 끝난 업무는 왼쪽 사이드바 '업무 관리 › 완료'에서 봅니다.")
            st.stop()
        st.session_state.work = ids[0]
    tcol = st.columns([1, 4], vertical_alignment="center")  # 11/30 이름 'top'(위쪽 메뉴)과 겹쳐 경로에 위젯 글자가 찍히던 것 고침
    _det = [v_ for k_, v_ in st.session_state.items()  # 12/02 건 상세(2단)가 열려 있으면 이 버튼이 그 업무의 요약으로
            if str(k_).startswith(("itst-", "arst-", "pcst-")) and str(k_).endswith(str(st.session_state.get("work")))
            and isinstance(v_, dict) and v_.get("open")]
    if tcol[0].button(f"← {top} 요약" if _det else "← 업무 목록"):
        if _det:
            for v_ in _det:
                v_["open"] = None
            st.rerun()
        go(PAGES[0])
    if viewing:
        _w = by_id[cur]
        tcol[1].markdown(f'<div class="w-small">열어 본 업무 (처리 {ui.esc(_w["assignee"])} · {ui.esc(_w["status"])})</div>'
                         f'<b>{ui.esc(ui.name(_w))}</b>', unsafe_allow_html=True)
        if ids and st.button(f"← 내 대기 업무로 ({len(ids)}건)", key="back-open"):
            st.session_state.work = ids[0]
            st.rerun()
        wid = cur
    elif len(ids) == 1:
        tcol[1].markdown(f'<div class="w-small">대기 업무 1건</div><b>{ui.esc(ui.name(by_id[ids[0]]))}</b>', unsafe_allow_html=True)
        wid = ids[0]
    else:
        _cur = st.session_state.work
        wid = tcol[1].selectbox(f"대기 업무 {len(ids)}건", ids, index=ids.index(_cur), key=f"workpick-{_cur}",
                                label_visibility="collapsed", format_func=lambda x: f"대기 {len(ids)}건 · " + ui.name(by_id[x]))
        if wid != _cur:  # 선택 상자 key를 지금 업무로 둬 이동(go) 뒤 예전 선택이 돌아오지 않게 (소명 탭과 같은 방법)
            _reset_open()  # 12/02 다른 업무를 고르면 요약부터
            st.session_state.work = wid
            st.rerun()
    back_slot = st.container()  # 12/01 '← 소명 요청 목록'을 맨 위에
    _head_ph = st.empty()  # 12/02 건 상세(2단)를 열면 머리 요약을 비운다
    head_slot = _head_ph.container()  # 11/29 영상 틀: 경로·제목·요약은 작업 고르기 바로 아래(뒤에서 채움)
    w = s.work(wid)
    d = json.loads(w["detail"])
    kind = WorkKind(w["kind"])
    is_open = WorkStatus(w["status"]) in OPEN_WORK
    n, amt = work_amount(s, wid)
    lines = s.q("SELECT l.*, c.agency_id, c.amount, c.status cstatus, c.period_ym FROM work_claim l "
                "JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=? ORDER BY l.rebate_id", (wid,))
    evals = {l["rebate_id"]: s.claim_eval(l["rebate_id"], l["run_id"]) for l in lines}
    def _grp_info(w_):  # 12/01 관련자 그룹 상신 결재 한 건의 요약 (그룹 하나 = 결재 하나)
        d_ = json.loads(w_["detail"])
        if w_["kind"] != WorkKind.승인 or d_.get("단계") != "상신":
            return None
        ls_ = s.q("SELECT l.rebate_id, l.run_id, c.agency_id FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=?",
                  (w_["work_id"],))
        gs_ = {(s.claim_eval(l_["rebate_id"], l_["run_id"]) or {"group_id": None})["group_id"] for l_ in ls_}
        if len(gs_) != 1 or not next(iter(gs_)):
            return None
        pt_ = s.one("SELECT findings_json, final_json, status FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (w_["work_id"],))
        ok_ = pt_ and pt_["status"] in ("AI", "저장한 답")
        fd_ = (json.loads(pt_["final_json"] or "{}").get("decision") if ok_ else None) or (ai_of(s, w_["work_id"]) or {"recommendation": "-"})["recommendation"]
        n_, a_ = work_amount(s, w_["work_id"])
        return {"wid": w_["work_id"], "group": next(iter(gs_)), "n": n_, "amt": a_,
                "kinds": [f_.get("kind") for f_ in json.loads(pt_["findings_json"] or "[]")] if ok_ else [],
                "rec": "조건부 승인" if fd_ == "조건부승인" else fd_,
                "members": [ui.NAMES.get(a_x, a_x) for a_x in sorted({l_["agency_id"] for l_ in ls_})]}
    if (kind == WorkKind.승인 and is_open and d.get("단계") == "상신" and role == w["assignee"]
            and st.session_state.get("grp_pick") != wid and _grp_info(w)):
        _infos = [x_ for x_ in (_grp_info(w_) for w_ in s.open_works() if w_["assignee"] == role) if x_]
        item_view.group_list(st, _infos, lambda wid_: go(PAGES[1], work=wid_, grp_pick=wid_), ui.won)
        st.stop()
    if st.session_state.get("grp_pick") == wid and is_open and d.get("단계") == "상신":
        if back_slot.button("← 전결 한도 초과 상신 목록", key=f"grp-back-{wid}"):
            go(PAGES[1], work=wid, grp_pick=None)

    if d.get("이해충돌") and is_open:  # 사후검토: 상신 부서가 1~5월 전결 부서라는 표시 (G36 보완책 ④)
        st.markdown(f'{ui.chip(config.POST_CONFLICT, "red")}<span class="w-small"> {ui.esc(d["이해충돌"])}</span>',
                    unsafe_allow_html=True)
    flow_txt = ""  # 11/24: 담당·기한·결재선·작업번호를 맨 위 한 줄로 (아래 결재선 계산 뒤에 그림)
    if kind == WorkKind.사후검토 and d.get("단계") == "회신 대기" and reply_iq_for(s, wid):  # 11/23 회신 영역 바로가기
        if st.button("관계 확인 회신 넣으러 가기 ▸", key=f"to-reply-{wid}"):
            go_reply(reply_iq_for(s, wid))
    if kind == WorkKind.소명요청 and is_open and (d.get("발송일") or ui.replied(d)):  # 11/29 회신·증빙 넣으러 (12/01 발송 뒤에만)
        _got = ui.replied(d)
        if st.button("받은 회신·증빙 하나 더 넣기 ▸" if _got else "받은 회신·증빙 넣기 ▸", key=f"to-reply-iq-{wid}",
                     type="secondary" if _got else "primary"):
            go_reply(wid)

    if kind == WorkKind.승인:  # 결재선은 한 줄로 (C12: 한도 초과 = 영업지원팀 상신 → 영업임원 승인)
        two_step = final_approver(w) != config.TEAM_SALES_SUPPORT
        at_submit = d.get("단계") == "상신"
        done = (w["decision"] or w["status"])
        steps = []
        if two_step:
            steps.append(f"{config.TEAM_SALES_SUPPORT} 상신 " + ("⏳" if at_submit and is_open else "✅"))
            steps.append(f"{final_approver(w)} 승인 " + ("·" if at_submit and is_open else "⏳" if is_open else f"✅ {done}"))
        else:
            steps.append(f"{w['assignee']} 전결 " + ("⏳" if is_open else f"✅ {done}"))
        steps.append("지급(회계팀)")
        flow_txt = " → ".join(f'<span style="white-space:nowrap">{ui.esc(x)}</span>' for x in steps)
    st.markdown(f'<div class="w-flow" style="margin:2px 0 6px">{ui.due_chip(w["due_date"], today, is_open)} '
                f'<span style="white-space:nowrap">담당 <b>{ui.esc(w["assignee"])}</b></span>'
                + (f' · 결재선 {flow_txt}' if flow_txt else "")
                + '</div>', unsafe_allow_html=True)

    # ---------- 결정 상자: 질문 + 결과 + AI 추천(원본 브리핑) + 사람 의견 + 결정
    # 대리점 상호 (화면 표시용, 정정 반영한 현재 값). AI에는 보내지 않는다(G35)
    ag_names = {}
    for a_ in sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a: a.valid_from):
        if a_.valid_from <= today:
            ag_names[a_.agency_id] = a_.name
    q, consequence = ui.question(w, n, amt)
    q = ui.named(q, ag_names)  # 11/24: 질문 속 대리점 번호(D-011 등) → 상호
    r = ai_of(s, wid)
    j = json.loads(r["raw_json"]) if r else None
    v = json.loads(r["verify_json"]) if r else None
    facts = json.loads(r["facts_json"]) if r else {}
    brief = (j or {}).get("brief") or {}
    stage = d.get("단계")  # 상신(영업지원팀) / 승인(상신 뒤 영업임원) / None(전결)
    risk = d.get("위험 조건", [])
    rec_name = "규칙 추천" if kind == WorkKind.승인 else "AI 추천"
    # 11/23 G46: AI 최종 추천 (규칙 결과를 읽고 결정·건별 단계 추천, 코드가 바닥선·처리 상한으로 맞춤)
    pt_row = s.one("SELECT * FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))         if kind == WorkKind.승인 else None
    final = (json.loads(pt_row["final_json"] or "{}") if pt_row and pt_row["status"] in ("AI", "저장한 답") else {})
    if final.get("decision"):
        rec_name = "AI 최종 추천"
    # 12/01 결정 화면 틀: 왼쪽 = 읽을 것(탭), 오른쪽 = 할 것(고정 결정 칸). 상신을 마친 영업지원팀은 '상신 완료' 요약만
    sub_wait = kind == WorkKind.승인 and is_open and stage == "승인" and role != w["assignee"]
    # 12/01 수정: 2단 목록 화면은 영업임원 결재만. 영업지원팀 결재(정상·예외·그룹 상신)는 건별 목록 → 건별 결재 화면(그 안이 2단)
    # 12/02 모든 결재(정상·예외·상신·영업임원 승인·그룹): 첫 화면 = 결재 요약 + 건별 처리 목록, 확인을 누르면 건 상세 2단
    it_open = (kind == WorkKind.승인 and is_open and not sub_wait
               and bool((st.session_state.get(f"itst-{wid}") or {}).get("open")))  # 건 상세(2단)가 열림
    ar_det = is_open and bool(  # 채권 검토·회수 계획 확인의 건 상세(2단)가 열림
        (kind == WorkKind.채권협의 and (st.session_state.get(f"arst-{wid}") or {}).get("open"))
        or (kind == WorkKind.조건이행 and (st.session_state.get(f"pcst-{wid}") or {}).get("open")))
    grp_id = next((evals[l_["rebate_id"]]["group_id"] for l_ in lines if evals[l_["rebate_id"]]["group_id"]), None)
    one_grp = bool(grp_id) and len({evals[l_["rebate_id"]]["group_id"] or "" for l_ in lines}) == 1
    # 12/02 관련자 그룹(G-01) 결재(상신·영업임원 승인): 요약도 2단 — 왼쪽 탭(그룹 정보·건별 처리), 오른쪽 고정 칸(그룹 결정·제출)
    two = kind == WorkKind.승인 and is_open and bool(j) and not sub_wait and one_grp and not it_open
    t_ai = t_fact = t_rf = t_items = t_doc = R_box = None
    if (two or sub_wait) and j:
        _chips = ([(f"{config.TEAM_SALES_SUPPORT} 상신 단계", "yel")] if stage == "상신" else
                  [(f"{w['assignee']} 결정 단계", "blu")] if stage == "승인" else [(f"{w['assignee']} 전결", "blu")])
        if d.get("상신일"):
            _chips.append((f"상신 {str(d['상신일'])[5:]} {config.TEAM_SALES_SUPPORT}", "gry"))
        if sub_wait:
            _chips = [("상신 완료", "grn"), (f"{w['assignee']} 결재 대기", "yel")]
        if final_approver(w) != config.TEAM_SALES_SUPPORT:  # 12/02 영업임원에게 간 이유 (월 200만원 초과 M2)
            _ev0 = evals[lines[0]["rebate_id"]] if lines else {}
            _chips.insert(0, (ui.limit_chip(_ev0["group_sum"] if one_grp else None, amt), "red"))
        head_slot.markdown(item_view.title_html(
            "결재 › " + ("전결 한도 초과" if final_approver(w) != config.TEAM_SALES_SUPPORT else "정상 결재" if "정상" in w["title"] else "결재"),
            ui.name(w), _chips), unsafe_allow_html=True)
    if two:
        (t_ai, t_fact, t_rf, t_items, t_doc), R_box = item_view.two_col(
            st, wid, ["AI 브리핑", "관계 근거", "장려금 증감", f"건별 처리 {n}", "문서"])
        # 12/02 AI 브리핑 맨 위: 확인이 필요한 건(AI가 짚은 건)과 이유 · 이름을 누르면 그 건 2단 화면
        _pts = [x_ for x_ in (json.loads(pt_row["findings_json"] or "[]") if pt_row and pt_row["status"] in ("AI", "저장한 답") else [])]
        _rid_of = {l_["agency_id"]: l_["rebate_id"] for l_ in lines}
        _need = {}
        for f_ in _pts:
            if f_.get("agency") in _rid_of and f_["agency"] not in _need:
                _need[f_["agency"]] = f_
        _ai_main, _need_slot = t_ai.container(), t_ai.container()  # 12/02 AI 브리핑 카드 먼저, 그 아래 '확인이 필요한 건'
        t_ai = _ai_main  # 아래에서 AI 브리핑 탭에 쓰는 글은 모두 위 칸으로
        with _need_slot.container(border=True):
            st.markdown(f'<b>확인이 필요한 건 {len(_need)}건</b> <span class="w-small">AI가 짚은 건 · 나머지는 그룹 결정이 그대로 적용</span>'
                        if _need else '<b>확인이 필요한 건 없음</b> <span class="w-small">AI가 짚은 건이 없어 그룹 결정이 모든 건에 적용</span>',
                        unsafe_allow_html=True)
            for a_, f_ in _need.items():
                c1_, c2_ = st.columns([1.3, 4], vertical_alignment="center")
                if c1_.button(ag_names.get(a_, a_), key=f"need-{wid}-{a_}", width="stretch"):
                    st.session_state.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})["open"] = _rid_of[a_]
                    st.rerun()
                c2_.markdown(f'{ui.risk_chip(f_.get("kind"), False)} <span class="w-small">{ui.esc(f_.get("point", ""))[:90]}</span>',
                             unsafe_allow_html=True)
        from w07 import rollforward as _rf2
        t_rf.markdown(_rf2.mini_html(sorted({l_["agency_id"] for l_ in lines}), ("장려금", "채권"),
                                     f'{ui.glabel(grp_id)} 장려금·채권 증감 (1~6월, 천원)'), unsafe_allow_html=True)
        with t_doc:  # 12/01 문서 탭: 이 결재 건에 딸린 문서 (미리보기는 눌렀을 때만 만든다)
            _docs = s.q("SELECT DISTINCT w2.work_id, w2.title FROM work_claim l JOIN work_claim l2 ON l2.rebate_id=l.rebate_id "
                        "JOIN work_item w2 ON w2.work_id=l2.work_id WHERE l.work_id=? AND w2.kind='소명요청' ORDER BY w2.work_id", (wid,))
            if not _docs:
                st.caption("이 결재에 딸린 문서가 아직 없습니다 — 소명 요청서·상계 안내는 결정 뒤에 생깁니다.")
            for x_ in _docs:
                if st.toggle(f"소명 요청서 {x_['work_id']} 미리보기", key=f"doc-{wid}-{x_['work_id']}"):
                    pdfdoc.show_preview(st, pdfdoc.md_to_pdf(report.inquiry_letter(s, x_["work_id"])))
    if kind == WorkKind.승인 and j and not (two or sub_wait):  # 11/29 시연 영상 틀: 제목 + 단계 표시 + 결재 요약 3칸
        f_cnt = {}
        for i_ in final.get("items", []):
            f_cnt[i_["stage"]] = f_cnt.get(i_["stage"], 0) + 1
        head_slot.markdown(item_view.header_html(
            ui.name(w) + ("" if is_open else " — 결재 완료"),
            [("결재 대상", f"{n}건", f"{amt:,.0f}원"),
             ("시스템 규칙 추천", j["recommendation"], " · ".join(ui.rule_short(x) for x in ui.rule_situation(facts))[:60]),
             ("AI 최종 추천", "건별 처리" if f_cnt and (final.get("decision") or "") in ("승인", "상신") else (final.get("decision") or "-"),
              (f"AI 확인할 점 {sum(f_cnt.values())}건 반영" if f_cnt else "확인할 점 없음")
              + (f" · 결재자 {final_approver(w)}" if final_approver(w) != w["assignee"] else ""))]), unsafe_allow_html=True)
    if kind == WorkKind.승인 and j and not sub_wait:
        if d.get("소명 확인"):  # 11/30 소명 인정으로 돌아온 재승인: 확인된 것과 남은 위험을 나눠 보인다
            _iqs = ", ".join((d.get("상신") or {}).get("소명 인정") or [])
            _rows = "".join(f"<tr><td>{ui.esc(q_['질문'])}</td><td>{ui.esc(q_['유형'])}</td><td>{ui.esc(ui.named(q_['내용'], ag_names))}</td>"
                            f"<td>{ui.esc(q_.get('AI 대조', '-'))}</td><td class='w-small'>{ui.esc(', '.join(q_.get('증빙', [])))}</td></tr>"
                            for q_ in d["소명 확인"])
            _left = d.get("위험 조건") or []
            (t_fact or head_slot).markdown(ui.card("소명으로 확인된 것", f"{_iqs} 인정 · 영업지원팀 검토로 상신 갈음",
                                       "<table class='v-tbl'><tr><th>질문</th><th>유형</th><th>내용</th><th>AI 대조</th><th>증빙</th></tr>"
                                       + _rows + "</table>"
                                       + "<div style='margin-top:10px'><b>남은 위험</b> "
                                       + (" ".join(ui.chip(x_, "red") for x_ in _left) if _left else ui.chip("없음", "grn"))
                                       + " <span class='w-small'>· 소명으로 확인된 위험은 판정 표시는 남기고 남은 위험에서 뺌</span></div>"),
                               unsafe_allow_html=True)
        g_members = sorted({l_["agency_id"] for l_ in lines})
        if len(g_members) > 1 and any(evals[l_["rebate_id"]]["group_id"] for l_ in lines) and not it_open:  # 11/29 영상 06: 관련자 그룹 근거
            if t_fact is not None:
                t_fact.markdown(ui.sec("왜 한 그룹인가", "대표자·정산계좌·주소가 같은지 · 그룹 월 합산"), unsafe_allow_html=True)
            item_view.group_panel(t_fact or st, s, g_members, {a_.agency_id: a_ for a_ in sorted(
                list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a_: a_.valid_from) if a_.valid_from <= today},
                ag_names, lines[0]["period_ym"], engine.THRESHOLD_KRW)
    head_ = None  # 11/29 영상 틀: 영상에 없는 작업 화면(사후검토·채권 검토·조건 확인·소명)도 같은 머리
    rec_ = (j or {}).get("recommendation") or "-"
    if kind == WorkKind.사후검토:
        st_word = {"상신": f"{config.TEAM_SALES_SUPPORT} 상신", "회신 대기": "관계 확인 회신 대기",
                   "결정": f"{config.TEAM_SALES_EXEC} 결정"}.get(stage or "", stage or "-") if is_open else "결정 완료"
        head_ = (("사후검토 › " + ("회수 협의" if d.get("type") == "회수협의" else "권한 미달 지급")),
                 ("지급 완료", "현재 기준 재판정", "AI 확인", "사후검토"),
                 "사후검토 요약", "이미 지급된 건 · 결정은 영업임원 (G36)",
                 [("대상", f"{n}건", f"{amt:,.0f}원" + (f" · {d['기간']}" if d.get("기간") else "")),
                  ("원인", d.get("원인") or ("회수 협의" if d.get("type") == "회수협의" else "-"),
                   ", ".join(ag_names.get(m_, m_) for m_ in d.get("members", []))[:40]),
                  ("지금 단계", st_word, f"담당 {w['assignee']}"),
                  ("AI 추천", rec_, "추천만 · 결정은 사람")])
    elif kind == WorkKind.채권협의:
        from w07 import ar_view as _arv
        _cards, _recs, _ = _arv._latest(s, wid)
        _cnt = {}
        for _c in _cards:
            _k = (_recs.get(_c["단위"]) or {}).get("추천", "전액 상계")
            _cnt[_k] = _cnt.get(_k, 0) + 1
        rec_ = (f"{len(_cards)}단위" if _cards else "-")
        head_ = ("채권 검토 › 대리점별 결정", ("규칙 판정", "채권 카드", "AI 추천", "채권 검토"), "채권 검토 요약",
                 "상계·보류·회수 계획은 채권관리팀이 정함",
                 [("대상", f"{n}건", f"{amt:,.0f}원"), ("단계", stage or ("결정 완료" if not is_open else "검토"), f"담당 {w['assignee']}"),
                  ("AI 추천", rec_, " · ".join(f"{k_} {v_}" for k_, v_ in _cnt.items()) or "채권 카드 없음")])
    elif kind == WorkKind.조건이행:
        head_ = (f"{top_of_work(w)} › 조건 확인", ("결재", "조건부 승인", "조건 확인"), "조건 요약", "조건이 이행돼야 지급예정",
                 [("대상", f"{n}건", f"{amt:,.0f}원"), ("조건", w["condition"] or "-", f"담당 {w['assignee']}"),
                  ("기한", (w["due_date"] or "-")[5:].replace("-", "/"), "기한 지나면 상위자에게")])
    elif kind == WorkKind.소명요청 and (not d.get("questions") or not st.session_state.get("iq_review") or not is_open):
        head_ = ("소명 › 소명 요청", ("규칙 판정", "소명 요청", "회신 확인"), "소명 요약", "회신 전까지 해당 건 지급 보류",
                 [("대상", f"{n}건", f"{amt:,.0f}원"),
                  ("단계", stage or (("회신 들어옴" if ui.replied(d) else "회신 대기" if d.get("발송일") else "요청 전") if is_open else "닫힘"),
                   f"담당 {w['assignee']}"),
                  ("AI 추천", rec_, "추천만 · 결정은 사람")])
    if head_:
        head_slot.markdown(item_view.header_html(ui.name(w) + ("" if is_open else " — 처리 완료"), head_[4],
                                          crumb=head_[0], steps=head_[1], box=head_[2], note=head_[3]), unsafe_allow_html=True)
        if kind == WorkKind.사후검토 and d.get("members"):  # 11/29 사후검토 대상 그룹의 장려금·채권 증감
            from w07 import rollforward
            head_slot.markdown(rollforward.mini_html(d["members"], ("장려금", "채권"),
                                                     f'{ui.glabel(d.get("group")) or "대상"} 장려금·채권 증감 (1~6월, 천원)'),
                               unsafe_allow_html=True)
    if kind == WorkKind.에스컬레이션:  # 11/29 시연 영상 12: 기한 경과 · 멈춘 업무
        item_view.escalation_panel(st, s, w, s.work(w["parent_work_id"]) if w["parent_work_id"] else None, ag_names)
    if sub_wait:  # 12/01 상신을 마친 영업지원팀: 결재 화면이 아니라 '상신 완료 — 영업임원 결재 대기' 요약
        _sb = d.get("상신") or {}
        st.markdown(
            f'<div class="h-banner" style="background:#ECFDF3;border-color:#ABEFC6;color:#05603A"><span class="ok" style="background:#16a34a">✓</span>'
            f'<div><b>상신 완료 — {ui.esc(w["assignee"])} 결재 대기</b><div class="w-small">{ui.esc(d.get("상신일", ""))} 상신 · '
            f'결재는 {ui.esc(w["assignee"])} 역할 화면에서 합니다</div></div></div>'
            + ui.tiles([("대상", f"{n}건", f"{amt:,.0f}원" + (f" · {grp_id} 합산" if one_grp else "")),
                        ("AI 추천", ("조건부 승인" if final.get("decision") == "조건부승인" else final.get("decision")) or (j or {}).get("recommendation", "-"),
                         "추천만 · 결정은 영업임원"),
                        ("결재 기한", (w["due_date"] or "-")[5:], f"담당 {w['assignee']}")])
            + (f'<div class="w-ai" style="border-left:4px solid #8a8a85;margin-top:8px"><b>상신 의견</b><div>{ui.esc(_sb.get("판단") or "(의견 없음)")}</div></div>'
               if _sb else ""), unsafe_allow_html=True)
        item_view.done_actions(st, wid, open_home, next_open(role, wid))
    iq_review = kind == WorkKind.소명요청 and bool(st.session_state.get("iq_review"))
    iq_hide = kind == WorkKind.소명요청 and is_open and not iq_review  # 11/29 소명 요청 탭에는 결정 없음
    if iq_hide:
        _got = ui.replied(d)
        with st.container(border=True):
            st.markdown(ui.sec("소명 요청서", "질문·제출 자료는 요청서에 모두 있음 · 검토·결정은 소명 회신 단계에서"),
                        unsafe_allow_html=True)
            _letter = pdfdoc.md_to_pdf(report.inquiry_letter(s, wid))  # 11/30 요청서 PDF를 위로, 미리보기로 질문 목록 대신
            st.download_button("소명 요청서 PDF 내려받기 (대리점 발송용)", _letter, file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf",
                               mime="application/pdf", key=f"iq-letter-top-{wid}")
            with st.expander("소명 요청서 미리보기", expanded=False):
                pdfdoc.show_preview(st, _letter)  # 11/30 두 쪽씩 나란히
            if not _got and not d.get("발송일"):  # 11/30 요청 전: 요청서를 내려받아 보내고 '보냄'을 누른다
                st.markdown(f'{ui.chip("요청 전", "gry")} 질문 {len(d.get("questions", []))}개 · 회신 기한 {ui.esc(w["due_date"] or "-")}'
                            + (f' · 조건부 승인 조건 확인 포함 ({ui.esc(cond_of_iq(s, wid))})' if cond_of_iq(s, wid) else ""),
                            unsafe_allow_html=True)
                if st.button("소명 요청 완료 → 소명대기 · 이 건 소명 회신으로", type="primary", key=f"iq-send-{wid}",
                             disabled=role != w["assignee"]):
                    do_submit(EventType.작업결정, {"work_id": wid, "decision": "요청 발송", "decided_by": role, "items": "",
                                                   "condition": "", "note": "", "form": "c19"},
                              f"work_item#{wid}", f"{wid} 소명 요청서 발송 ({role}, 화면)",
                              then={"page": PAGES[2], "top": "소명", "reply_iq": wid, "reply_focus": True})  # 그 건 소명 회신으로
            elif not _got:
                st.markdown(f'{ui.chip("회신 대기", "yel")} {ui.esc(d["발송일"])} 발송 · 회신 기한 {ui.esc(w["due_date"] or "-")} · '
                            '회신이 오면 소명 회신 탭에서 증빙을 넣습니다', unsafe_allow_html=True)
            if _got:
                st.markdown(f'{ui.chip("회신 들어옴", "grn")} 질문 {len(d.get("questions", []))}개 중 '
                            f'{sum(q["status"] == "답함" for q in d.get("questions", []))}개 답함 · 검토를 기다립니다',
                            unsafe_allow_html=True)
                if st.button("회신 검토하고 결정 ▸", type="primary", key=f"iq-review-{wid}"):
                    go(PAGES[1], work=wid, iq_review=True)

    if iq_review and is_open:
        if st.button("← 소명 회신으로", key=f"iq-back-{wid}"):
            go(PAGES[2])
    if iq_hide and st.session_state.get("iq_pick"):
        if back_slot.button("← 소명 요청 목록", key=f"iq-list-{wid}"):
            go(PAGES[1], iq_pick=None)
    if kind == WorkKind.소명요청 and d.get("questions") and not iq_hide:  # 11/29 시연 영상 11: 회신 요약 · 질문별 대조
        item_view.reply_panel(st, ui.name(w), d, {i["id"]: i for i in (j or {}).get("items", [])}, attachments.display)
    _items_out = st.container()  # 12/02 건 상세(2단)를 열면 그것만 보이고 결정 상자는 그린 뒤 비운다
    _dec_slot = st.empty()  # 11/29 소명 요청 탭에서는 결정 상자를 그린 뒤 비운다 (회신 검토 단계에서만 보임)
    hide_dec = iq_hide or sub_wait or it_open  # 12/01 상신 완료 요약 화면도 결정 상자 없음
    if it_open or ar_det:
        _head_ph.empty()
    ar_open = kind == WorkKind.채권협의 and is_open and d.get("단계") != "확인 대기"  # 12/01 채권 검토는 ar_view가 2단으로 그림
    with (_dec_slot.container() if hide_dec else R_box if two else st.container(border=not ar_open)):
        # 결정하면 어떻게 되는지는 열린 작업이면 선택지 바로 아래에서 보여 준다
        if two:  # 12/01 오른쪽 결정 칸 머리: 건수·합산 금액
            st.markdown(item_view.decide_head([("대상", f"{n}건", (f"{grp_id} 합산" if one_grp else "장려금")),
                                               ("합산 금액", ui.man(amt), f"{amt:,.0f}원")]), unsafe_allow_html=True)
        elif is_open and not ar_open:  # 11/29: 결정 뒤에는 질문 대신 '결정을 제출했습니다' 화면(영상 05)
            st.markdown(f'<div class="w-q">{ui.esc(q)}</div>', unsafe_allow_html=True)
        # 11/29: 승인 결재는 질문 바로 아래에 건별 처리(확인 → 다음 화면에서 결정), 그 아래 근거를 한 칸으로 접어 둔다
        items_slot = (_items_out if it_open else t_items if two else st.container() if kind == WorkKind.승인 and is_open
                      else None)
        evid_slot = t_fact if two else st.container() if kind == WorkKind.승인 else None
        merged = None
        if j:
            if brief:
                bullets = [brief.get("요약", "")] + list(brief.get("규칙상 사실", [])) + list(brief.get("참고 신호", []))
            else:
                bullets = [x.strip() for x in j["summary"].rstrip(".").split(";") if x.strip()]
            bullets += [(f"필요 자료: {x}" if kind == WorkKind.승인 else f"확인할 점: {x}")  # 승인 건은 AI 상자 이름과 겹치지 않게
                        for x in j.get("missing_info", [])]
        # 11/24: AI 최종 추천은 따로 상자를 두지 않고 'AI가 찾은 확인할 점' 상자 맨 위에 한 줄로 (ui.points_html)
        if j and kind == WorkKind.승인:
            # 담당자에게는 '어떤 상황이라 이 추천인지'만. 규칙 문장 전체는 아래 접기에
            rec = j["recommendation"]
            marked = set(ui.risk_lines(facts, risk)) if risk else set()  # 상신 단계에서 직접 판단 사유가 되는 줄
            # 11/24: 한 줄 요약만 보이고, 규칙별 필요 증빙·추천 이유·규칙 판단 근거는 한 번에 접어 둔다 (결정 칸까지 스크롤 줄이기)
            sit = ui.rule_situation(facts)
            rule_li = "".join(
                f"<li>{ui.esc(x)}" + (" <span class=w-small>· 영업임원 확인 사유</span>" if stage == "상신" and x in marked else "")
                + (f"<div class=w-small>필요 증빙: {ui.esc(ui.evidence_for(x))}</div>" if ui.evidence_for(x) else "") + "</li>"
                for x in sit)
            md = lambda s_: ui.esc(s_)
            basis = ("".join(f"<li>{md(b)}</li>" for b in bullets if b))
            extra = ""
            if brief:
                if brief.get("왜 왔는지"):
                    extra += f"<div><b>왜 왔는지</b> — {md(brief['왜 왔는지'])}</div>"
                if brief.get("연결 경로"):
                    extra += "<div><b>연결 경로</b></div><ul>" + "".join(f"<li>{md(x)}</li>" for x in brief["연결 경로"]) + "</ul>"
            if j.get("counter"):
                extra += "<div><b>반대 해석</b></div><ul>" + "".join(f"<li>{md(x)}</li>" for x in j["counter"]) + "</ul>"
            if j.get("limits"):
                extra += "<div><b>자료 한계</b></div><ul>" + "".join(f"<li>{md(x)}</li>" for x in j["limits"]) + "</ul>"
            short = " · ".join(ui.rule_short(x) for x in sit)
            if two:  # 12/01 규칙 판정은 '사실·근거' 탭, AI는 'AI 브리핑' 탭 (같은 사실을 두 번 보이지 않게)
                evid_slot.markdown(ui.sec("시스템 규칙 판정", "규칙이 바닥선 · AI 추천은 그 위에서"), unsafe_allow_html=True)
                ai_box = evid_slot
            else:
                merged = evid_slot.expander("근거 모아 보기 — 시스템 판정 위험 · AI 확인 결과 (펼쳐서 보기)")
                ai_box = merged  # 11/29: 세 가지를 한 칸에 합쳐 접어 둔다 (건별 확인 화면에 건마다 다시 모아 보임)
            ai_box.markdown(
                f'<div class="w-ai" style="border-left:4px solid #8a8a85"><details class="rb"><summary>'
                f'<b>시스템 규칙 추천: {ui.esc(rec)}</b> <span class="w-small">{ui.esc(short)} ▸</span></summary>'
                f'<ul>{rule_li}</ul>'
                f'<div class="w-small" style="margin-top:4px">{ui.esc(ui.rule_why(facts, rec))}</div>'
                f'<details style="margin-top:8px"><summary><b>규칙 판단 근거</b> <span class="w-small">▸</span></summary>'
                f'<ul>{basis}</ul>{extra}'
                f'<div class="w-small">근거 규칙 {ui.esc(", ".join(j["rules"]))} · 기록 {ui.esc(r["ai_id"])}</div></details>'
                f'</details></div>',
                unsafe_allow_html=True)
            # ⑪ 관계 위험의 상대 대리점이 다른 결재에 있으면, 그 항목 아래 한 줄로 결재와 상태를 안내 (처리가 엇갈리지 않게)
            pt_items = json.loads(pt_row["findings_json"]) if pt_row and pt_row["status"] in ("AI", "저장한 답") else []
            pt_hist = json.loads(pt_row["facts_json"]) if pt_row else {}
            links = {}
            for f_ in [x for x in pt_items if x.get("kind") == "관계 위험"]:
                row_ = next((x for x in pt_hist.get("대리점 이력", []) if x["대리점"] == f_["agency"]), {})
                for pair in row_.get("관계 후보", []):
                    other = pair["상대 대리점"]
                    oc = s.one("SELECT rebate_id, status FROM claim WHERE agency_id=? AND period_ym=?",
                               (other, lines[0]["period_ym"] if lines else "2026-06"))
                    if not oc:
                        continue
                    ow = [x for x in s.q("SELECT w.work_id, w.title, w.status, w.decision FROM work_claim l JOIN work_item w "
                                         "ON w.work_id=l.work_id WHERE l.rebate_id=? AND w.kind='승인' ORDER BY w.work_id DESC",
                                         (oc["rebate_id"],)) if x["work_id"] != wid]
                    if not ow:
                        continue
                    o = ow[0]
                    held = s.one("SELECT 1 FROM work_claim l JOIN work_item w ON w.work_id=l.work_id WHERE l.rebate_id=? "
                                 "AND w.kind='소명요청'", (oc["rebate_id"],))
                    state = "보류됨(소명 중)" if held else (o["decision"] or "결재 전")
                    other_nm = ag_names.get(other, other)
                    # 11/24: 이동 링크를 항목 안에 (주소 바로가기: ?page=2&work=…&role=… 로 새로 열림)
                    href = f'?page=2&work={o["work_id"]}&role={role}'
                    links.setdefault(f_["agency"], []).append(
                        f'상대 {ui.who(other, ag_names)} → {ui.esc(ui.readable(o["title"]))} · {ui.esc(state)} · '
                        f'<a href="{href}" target="_self">{ui.esc(other_nm)} 결재 열기 →</a>')
            if two:  # 12/01 AI 브리핑: 추천 한 줄 + 조건 → 확인할 점(위험 칩·규칙) → 접힌 줄(확인된 사실·이력)
                from w07 import rollforward
                _fd = final.get("decision") or rec
                _fd = "조건부 승인" if ui.key(_fd or "") == "조건부승인" else _fd
                _cnd = [c_ for c_ in (j or {}).get("conditions", [])] if ui.key(_fd or "") == "조건부승인" else []
                _cond = (("조건: " + ", ".join(_cnd) + "<br>") if _cnd else "") + ui.esc(ui.named(final.get("why") or ui.rule_why(facts, rec), ag_names))[:220]
                _facts = d.get("사실 확인") or []
                _members = sorted({l_["agency_id"] for l_ in lines})
                _known = [b_ for b_ in (brief.get("규칙상 사실") or bullets[1:] if j else []) if b_][:8]  # AI가 원자료에서 확인한 사실
                _fold = ("<ul class='w-small'>" + "".join(f"<li>{ui.esc(ui.named(b_, ag_names))}</li>" for b_ in _known) + "</ul>"
                         + (rollforward.mini_html(_members, ("장려금", "채권"), "장려금·채권 증감 (1~6월, 천원)") if len(_members) <= 6 else ""))
                t_ai.markdown(ui.brief_html(_fd, _cond, ui.finding_points(pt_items, ag_names, [f_["text"] for f_ in _facts]),
                                            [(f"확인된 사실 {len(_known)}개 · 장려금·채권 이력", _fold)],
                                            note=f"규칙 추천 {rec}이 바닥선 · 추천만, 결정은 사람"), unsafe_allow_html=True)
                if links:
                    evid_slot.markdown("<div class='w-small'><b>관련 결재</b><ul>" + "".join(f"<li>{x}</li>" for v_ in links.values() for x in v_)
                                       + "</ul></div>", unsafe_allow_html=True)
                # 12/02 결재 단위 '부서 신호 n건' 칸은 없앰 (건별 확인 화면·부서 신호 겹침 결재와 같은 사실의 반복).
                # 다른 부서 결재에서 넘어온 확인할 일(인계)은 render_signals가 접힌 한 줄로 그린다 (없으면 아무것도 안 보임).
                merged = t_ai.container()
            else:
                ai_box.markdown(ui.points_html(pt_row, ag_names, final, links), unsafe_allow_html=True)
        elif j and j.get("report"):  # C4 사후검토 — 11/30 결재와 같은 틀: AI 확인할 점 → AI 추천 → (접은) 보고서 전체
            rep = j["report"]
            _f = json.loads(r["facts_json"]) if r else {}
            _stmt = _f.get("statement") or {}
            _rel = _f.get("relation") or []
            _risk = [("1~5월 권한 미달 지급", f"{_f.get('count', n)}건 {ui.won(_f.get('total', amt))} 영업지원팀 전결 · 현재 마스터 기준 영업임원 승인 대상"),
                     ("승인 당시 관련자 여부", "확인 불가 — 승인 당시 마스터 이력 없음(D1)"
                      + (f" · 결재 부서 진술: 관계 인지 '{_stmt['관계 인지']}'(증빙 아님)" if _stmt.get("관계 인지") not in (None, "기록 없음") else "")),
                     ("승인 요청의 그룹 합산액", "원본 기록 없음(D3)"
                      + (f" · 결재 부서 진술: '{_stmt['합산액 기재']}'(증빙 아님)" if _stmt.get("합산액 기재") not in (None, "기록 없음") else ""))]
            _ok = [f"{q_['work_id']} {q_['id']} " + (f"({q_['연결']}) " if q_.get("연결") else "") + (q_["answer"] or "")[:90]
                   for q_ in _rel if q_["status"] == "답함"]
            _rok = [q_ for q_ in _rel if q_["status"] == "답함" and (q_["answer"] or "").strip()]
            _ok += [x for x in rep.get("다른 업무에서 확인된 정보", []) if not x.startswith("부서 신호")  # 12/01 관계 회신과 같은 답은 한 번만
                    and not any(x.startswith(q_["work_id"] + " ") and q_["answer"].strip()[:30] in x for q_ in _rok)][:4]
            _sig = [x.split("부서 신호 · ", 1)[1] for x in rep.get("다른 업무에서 확인된 정보", []) if x.startswith("부서 신호")]
            _pg = ui.RISK_STYLE["지급 적정성 위험"]
            st.markdown(
                '<div class="w-card"><div class="w-card-hd"><b>AI 확인할 점</b> '
                '<span class="w-small">결재와 같은 틀 · 이미 지급된 1~5월 건 · 결정은 영업임원(G36)</span></div>'
                + "".join(f'<div class="w-sig"><span class="w-chip" style="{_pg};font-weight:600">지급 적정성 위험</span> '
                          f'<b>{ui.esc(a_)}</b><div class="w-small">{ui.esc(b_)}</div></div>' for a_, b_ in _risk)
                + (f'<div class="w-sig"><span class="w-chip w-grn">확인된 것</span> <b>1~5월 관계 회신·다른 업무에서 확인</b>'
                   f'<ul class="w-small">{"".join(f"<li>{ui.esc(ui.named(x, ag_names))}</li>" for x in _ok)}</ul></div>' if _ok else
                   '<div class="w-sig"><span class="w-chip w-yel">아직 없음</span> <b>1~5월 관계 회신</b>'
                   '<div class="w-small">회신 전 · 영업지원팀 상신 뒤 확인 (이미 인정된 답이 있으면 다시 묻지 않음)</div></div>')
                + (f'<div class="w-sig"><span class="w-chip w-gry">부서 신호</span><ul class="w-small">'
                   f'{"".join(f"<li>{ui.esc(ui.named(x, ag_names))}</li>" for x in _sig[:6])}</ul></div>' if _sig else "")
                + '</div>', unsafe_allow_html=True)
            st.markdown(
                f'<div class="w-ai"><b>AI 추천: {ui.esc(j["recommendation"])}</b> '
                f'{ui.chip("사실 정확도 " + r["fact_conf"], ui.conf_color(r["fact_conf"]))}'
                f'{ui.chip("권고 확신 " + r["rec_conf"], ui.conf_color(r["rec_conf"]))}'
                f'{ui.chip("검증 " + r["verdict"], "grn" if r["verdict"] == "통과" else "yel" if r["verdict"] == "사람 확인" else "red")}'
                f'<div style="margin-top:4px">{ui.esc((rep.get("권고") or "").split(" — ", 1)[-1][:220])}</div>'
                f'<div class="w-small">사후 승인은 빠진 결재를 채우는 것이며 장려금이 적정했는지 판정이 아닙니다 · 추천만, 결정은 사람</div></div>',
                unsafe_allow_html=True)
            # 11/30 보고서 전체는 화면 상자 대신 PDF로 (내려받기 아래 접는 미리보기, 회수 계획 PDF와 같은 방식)
            _prpdf = pdfdoc.md_to_pdf(report.post_review_report(s, wid))
            st.download_button(f"사후검토 보고서 PDF 내려받기 (요약·원인 분석·근거 · 검증 {sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} 통과)",
                               _prpdf, file_name=f"사후검토보고서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"prr-{wid}")
            with st.expander("사후검토 보고서 미리보기", expanded=False):
                pdfdoc.show_preview(st, _prpdf)  # 11/30 두 쪽씩 나란히
        elif j and not ar_open:  # 12/01 채권 검토는 대리점별 'AI 브리핑' 탭에
            st.markdown(
                f'<div class="w-ai"><b>AI 추천: {ui.esc(j["recommendation"])}</b> '
                f'{ui.chip("사실 정확도 " + r["fact_conf"], ui.conf_color(r["fact_conf"]))}'
                f'{ui.chip("권고 확신 " + r["rec_conf"], ui.conf_color(r["rec_conf"]))}'
                f'{ui.chip("검증 " + r["verdict"], "grn" if r["verdict"] == "통과" else "yel" if r["verdict"] == "사람 확인" else "red")}'
                f'<ul>{"".join(f"<li>{ui.esc(b)}</li>" for b in bullets[:6] if b)}</ul>'
                + (f'<div class="w-small">권고 근거: {ui.esc(brief["권고"])}</div>' if brief.get("권고") else "")
                + '</div>', unsafe_allow_html=True)
            if facts.get("options"):
                st.markdown("**선택지별 결과** <span class='w-small'>(시스템 계산)</span>", unsafe_allow_html=True)
                st.markdown("\n".join(f"- **{o['choice']}** — {o['result']}" for o in facts["options"]))
            with st.expander(f"AI 판단 근거 (검증 결과 {sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} 통과)"):
                if brief:
                    st.markdown(f"**왜 왔는지** — {brief.get('왜 왔는지', '')}")
                    if brief.get("연결 경로"):
                        st.markdown("**연결 경로**\n" + "\n".join(f"- {x}" for x in brief["연결 경로"]))
                if j.get("counter"):
                    st.markdown("**반대 해석 (G33)**\n" + "\n".join(f"- {t}" for t in j["counter"]))
                if j.get("limits"):
                    st.markdown("**자료 한계**\n" + "\n".join(f"- {t}" for t in j["limits"]))
                st.markdown("**검증 결과**")
                for c in v["checks"]:
                    st.markdown(ui.check_line(c))
                st.markdown("**신뢰도 이유**\n" + "\n".join(f"- {t}" for t in v["reasons"]))
                st.caption(f"근거 규칙 {', '.join(j['rules'])} · 검사 규칙 {v['prompt_version']} · AI 기록 {r['ai_id']} · "
                           f"입력 기록 {r['input_key']} · 신뢰도는 AI 자기 평가가 아니라 검사 결과로 코드가 계산")

        ar_view.render_signals(st, s, wid, ag_names, kind.value, box=merged)  # 11/29 부서 신호 종합 · 자동으로 들어온 확인할 일
        rd = t_ai or st  # 12/01 읽을 것은 왼쪽 탭으로
        if d.get("불인정"):  # G40: 소명 불인정 결과·사유 (결재권자가 보고 다시 정함)
            rd.markdown('<div class="w-ai" style="border-left:4px solid #c0392b"><b>소명 불인정으로 돌아온 건</b><ul>'
                        + "".join(f'<li>{ui.esc(r)} — {ui.esc(x["소명"])} 불인정 ({ui.esc(x["날짜"])}): {ui.esc(x["사유"] or "")}'
                                  + (" <b>· 반려 또는 회사 직접 확인 조건부 승인만</b>" if x.get("정보변경") else "") + "</li>"
                                  for r, x in sorted(d["불인정"].items()))
                        + '</ul><div class="w-small">불인정은 반려가 아닙니다. 정보변경 건은 같은 서류를 다시 받는 재보류 대신, '
                          '회사가 직접 확인(은행 예금주 조회·대표자 확인)하는 조건을 걸어 승인하거나 반려합니다 (G40).</div></div>',
                        unsafe_allow_html=True)

        # 영업지원팀 의견은 브리핑 원본과 따로 보여 준다(G32: 원본 보존, 의견은 덧붙이기)
        sub = d.get("상신")
        if sub:
            op_chip = (ui.chip("브리핑에 " + sub["의견"], "grn" if sub["의견"] == "동의" else "yel")
                       if sub.get("의견") in config.OPINIONS else "")  # 11/22 전에 상신한 건만 동의/수정/반대 기록이 있다
            empty = ("(규칙 도입 전 상신이라 의견·판단 기록이 없습니다)" if (sub.get("의견") or "").startswith("기록 없음")
                     else "(의견 없음)")
            if sub.get("이해충돌"):  # G36 보완책 ④
                op_chip += ui.chip(config.POST_CONFLICT, "red")
            if sub.get("AI 초안"):  # 11/23 ⑬: 영업지원팀이 AI 초안을 그대로 썼는지 (같은 AI를 두 단계가 그냥 따르지 않게)
                op_chip += ui.chip("AI 초안 " + sub["AI 초안"], "yel" if sub["AI 초안"] == "그대로" else "gry")
            rd.markdown(f'<div class="w-ai" style="border-left:4px solid #8a8a85"><b>영업지원팀 상신 의견</b> {op_chip}'
                        f'<span class="w-small"> {ui.esc(d.get("상신일", ""))}</span>'
                        f'<div>{ui.esc(sub["판단"]) or empty}</div></div>',
                        unsafe_allow_html=True)

        if d.get("단계") == "보류" and d.get("보류"):  # C18·G41: 보류 내용과 원본 대응
            h = d["보류"]
            rd.markdown(f'<div class="w-ai" style="border-left:4px solid #d4a017"><b>결재 보류</b> '
                        f'{ui.chip("원본: " + h.get("원본 대응", ""), "gry")}'
                        f'<div>사유: {ui.esc(h.get("사유") or "")}</div><div>확인할 내용: {ui.esc(h.get("확인할 내용", ""))}</div>'
                        f'<div class="w-small">{ui.esc(h.get("결정자", ""))} · {ui.esc(h.get("날짜", ""))} · 소명 {ui.esc(", ".join(h.get("소명", [])))}</div></div>',
                        unsafe_allow_html=True)
        def _ar_submit(payload: dict, reason: str) -> None:
            do_submit(EventType.작업결정, payload, f"work_item#{payload['work_id']}", reason)
        if kind == WorkKind.채권협의 and is_open and d.get("단계") != "확인 대기":  # 11/29 채권 검토 (대리점별 결정)
            ar_view.render_ar_review(st, s, w, d, role, ag_names, _ar_submit)
        elif kind == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK and is_open:  # 11/29 회수 계획 확인
            ar_view.render_plan_check(st, s, w, d, role, ag_names, _ar_submit, today)
        elif is_open and kind == WorkKind.소명요청 and post_only(d) and not allowed_decisions(w):
            _prs = sorted({q_["사후검토"] for q_ in d.get("questions", [])})  # 11/30 B안
            st.info(f"이 소명은 1~5월 사후검토({', '.join(_prs)})용입니다. 회신 판단은 **영업임원이 사후검토 결정에서 함께** 합니다. "
                    "영업지원팀은 요청서 발송과 회신 입력만 하고, 결정이 나면 이 소명은 자동으로 닫힙니다.")
        elif is_open and not allowed_decisions(w):  # 사후검토·보류: 회신을 기다리는 단계
            st.info("지금은 결정할 단계가 아닙니다. " + ("소명 회신이 끝나면 같은 결재자에게 다시 돌아옵니다." if stage == "보류"
                                                    else "관계 확인 회신이 오면 영업임원 결정 단계로 넘어갑니다."))
        elif is_open:
            st.markdown('<div style="height:2.5rem"></div>', unsafe_allow_html=True)  # 위 상자들과 결정 입력 사이 여백 (모든 작업 같게)
            if role != w["assignee"]:
                st.warning(f"이 작업의 담당은 **{w['assignee']}**입니다. 지금 사용자 {role}이(가) 결정하면 시스템이 권한 검사로 거부합니다. "
                           "오른쪽 위에서 역할을 바꾸세요.")
            choices = [x.value for x in allowed_decisions(w)]
            if kind == WorkKind.소명요청 and not d.get("correction_events"):  # 12/01 정보변경 소명이 아니면 관계 해소 상신 숨김
                choices = [c_ for c_ in choices if ui.key(c_) != "관계해소상신"] or choices
            if kind == WorkKind.소명요청 and ui.run_line(d, today):
                st.caption(ui.run_line(d, today))
            if kind == WorkKind.소명요청 and not ui.replied(d):
                st.caption("회신이 오기 전에도 '추가자료 요청' 등 결정은 할 수 있지만, 보통은 회신을 받은 뒤 결정합니다.")

            opinion = ""  # 동의/수정/반대 의견은 11/22에 없앰. 칸은 비워 보낸다(이전 사건과 구분용)
            if stage == "상신" and risk:  # 11/23: 직접 판단 필수(G32) 폐지 — 위험 조건은 안내만, 영업임원 화면에 그대로 전달
                quoted = ", ".join(f"‘{ui.esc(x)}’" for x in ui.risk_lines(facts, risk))
                st.markdown(f"**영업임원이 특히 볼 점** — 규칙 추천의 {quoted}. "
                            "<span class='w-small'>의견은 선택입니다</span>", unsafe_allow_html=True)
            if kind == WorkKind.사후검토 and stage == "결정":  # 11/30 B안: 회신 판단 = 이 결정
                _rel = json.loads(r["facts_json"]).get("relation", []) if r else []
                with st.expander(f"1~5월 관계 회신 {len(_rel)}개 — 이 결정이 회신 판단을 겸합니다 (사후 승인·회수 협의 = 회신 인정, 소명 자동 종료)",
                                 expanded=True):
                    for q_ in _rel:
                        st.markdown(f"<div class='w-small'><b>{ui.esc(q_['work_id'])} {ui.esc(q_['id'])}</b> "
                                    + (f"<span class='w-chip w-blu'>{ui.esc(q_['연결'])}</span> " if q_.get("연결") else "")
                                    + f"{ui.esc(ui.named(q_['text'], ag_names))}</div>"
                                    f"<div style='margin:2px 0 8px 10px'>{ui.esc(q_['answer'] or '(답 없음)')}"
                                    f"<div class='w-small'>증빙: {ui.esc(', '.join(q_['files']) or '없음')}</div></div>",
                                    unsafe_allow_html=True)
                    if not _rel:
                        st.caption("관계 회신이 없습니다. 추가 확인 요청을 고르면 다시 묻습니다.")
            checked = []
            if stage in ("승인", "결정") and d.get("사실 확인"):
                # 12/01 핵심 사실 여러 체크 → 체크 하나 (체크하면 사실 목록 전부를 확인한 것으로 넘김 · C4/C19 검사는 그대로)
                if not two:
                    st.markdown("<div class='w-small'>" + "<br>".join("· " + ui.esc(ui.named(f["text"], ui.NAMES)) for f in d["사실 확인"])
                                + "</div>", unsafe_allow_html=True)
                if st.checkbox("확인할 점과 사실을 확인함" + (f" ({len(d['사실 확인'])}개 · AI 브리핑 탭)" if two else f" ({len(d['사실 확인'])}개)"),
                               key=f"chk-{wid}-all"):
                    checked = [f["id"] for f in d["사실 확인"]]

            # 11/23 G46: AI 최종 추천으로 결정·건별 처리를 미리 채운다 (사람이 바꿀 수 있고, 바꾸면 사유)
            f_items = final.get("items", []) if final else []
            want3 = [i["rebate_id"] for i in f_items if i["stage"] == 3 and i.get("rebate_id")]
            want2 = {i["rebate_id"]: i["condition"] for i in f_items if i["stage"] == 2 and i.get("rebate_id")}
            want1 = [i for i in f_items if i["stage"] == 1]
            f_dec = "상신" if stage == "상신" else final.get("decision") or None  # 12/01 상신 단계는 늘 '상신' 미리 선택
            f_idx = next((k for k, c in enumerate(choices) if f_dec and ui.key(c) == ui.key(f_dec)), None)
            if f_idx is None and kind in (WorkKind.소명요청, WorkKind.사후검토, WorkKind.승인):  # 12/01 선택지 하나 또는 AI(규칙) 추천을 미리 선택
                _ai = (j or {}).get("recommendation") if r else None
                f_idx = (0 if len(choices) == 1 else
                         next((k for k, c in enumerate(choices) if _ai and ui.key(c) == ui.key(_ai)), None))
            normal_batch = (kind == WorkKind.승인 and stage != "상신"  # 11/29 B안: 정상 일괄·영업지원팀 예외는 건별 확인 뒤 결재
                            and any(x_ in w["title"] for x_ in ("정상 일괄", "규칙 통과", "부서 신호 겹침", "영업지원팀 예외")))
            auto_submit = False  # 12/01 건별 확인을 다 해도 '결재 완료'를 직접 눌러야 결재
            if normal_batch:
                decision = choices[f_idx] if f_idx is not None else ("승인" if "승인" in choices else None)
            else:
                decision = st.radio("결정", choices, index=f_idx, horizontal=True, key=f"dec-{wid}")
            if kind != WorkKind.승인:  # 승인 결재는 아래에서 고른 결정의 결과만 한 줄로 (11/24)
                st.caption(consequence)
            if kind == WorkKind.승인 and decision in ("보류", "조건부 승인"):  # C18 구분 기준 (해당 결정일 때만)
                st.caption("보류와 조건부 승인 구분: 확인 결과를 보고 다시 판단해야 하면 **보류**, 있다/없다만 확인하면 **조건부 승인**")
            check = ""
            if decision == "보류":
                check = st.text_area("확인할 내용 (필수 — 영업지원팀이 소명으로 물어볼 것)", key=f"chk-text-{wid}", height=70,
                                     placeholder="예: D-024 입금이 다른 대리점 계좌에서 나간 사유와 대납 합의 여부")
                st.caption("대리점에는 내부 판단을 빼고 중립 문장('지급 확인을 위한 자료 요청')으로 묻습니다(C16). "
                           "확인할 내용은 작업 상세와 담당자 화면에만 남습니다.")
            ai_rec = f_dec or (j["recommendation"] if j else None)
            differs = bool(decision and ai_rec and ui.key(ai_rec) in {ui.key(c) for c in choices}
                           and ui.key(decision) != ui.key(ai_rec))
            hold, reject = [], []
            claim_ids = [l["rebate_id"] for l in lines if l["result"] != "제외"]
            # 건 선택 칸은 대리점으로 보이게 (11/23): D-041 금강상사41 · 6월 · 902,052원
            # 장려금 번호(RB-)는 담당자에게 의미가 없어 뺐다(건별 목록 표·이력에는 남음). 월로 같은 대리점의 여러 달을 구분
            rid_label = {l["rebate_id"]: f'{ag_names.get(l["agency_id"], l["agency_id"])} · {int(l["period_ym"][5:])}월 · '
                                         f'{ui.won(l["amount"])}  ({l["agency_id"]})' for l in lines}  # 번호는 뒤로(글자 칸이라 작게 못 함)
            item_cond = {}
            # 11/29 관련자 그룹 한 곳의 결재(G-01 등): 그룹 장려금을 한 번에 보고 그룹 전체를 한 번에 정한다 (건별 처리 없음)
            group_mode = bool(kind == WorkKind.승인 and not normal_batch and lines and stage != "상신"  # 12/01 상신은 건별 확인
                              and len({evals[l_["rebate_id"]]["group_id"] or "" for l_ in lines}) == 1
                              and evals[lines[0]["rebate_id"]]["group_id"])
            if group_mode:
                want2, want3 = {}, []  # 건별 처리 추천은 쓰지 않음 (그룹 결정이 세 건에 같이 적용)
                finds_g = ({f_["agency"]: f_ for f_ in json.loads(pt_row["findings_json"] or "[]")}
                           if pt_row and pt_row["status"] in ("AI", "저장한 답") else {})
                dept_g = {}
                sg_ = s.one("SELECT facts_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
                for u_ in (json.loads(sg_["facts_json"]).get("단위", []) if sg_ else []):
                    for dn_, ls_ in u_["cards"].items():
                        for l_ in ls_:
                            if l_["notable"]:
                                m_ = re.match(r"^(D-\d{3})", l_["text"])
                                dept_g.setdefault(m_.group(1) if m_ else "그룹", []).append((dn_, ui.named(l_["text"], ag_names)))
                rows_g = "".join(
                    f'<tr><td style="white-space:nowrap"><b>{ui.esc(ag_names.get(l_["agency_id"], l_["agency_id"]))}</b><br>'
                    f'<span class="w-small">{l_["agency_id"].replace("-", "‑")}</span></td>'
                    f'<td style="text-align:right;white-space:nowrap">{ui.won(l_["amount"])}</td>'
                    f'<td>{" ".join(ui.chip(x_, "blu") for x_ in ui.flags(evals[l_["rebate_id"]]["flags"] or "").split(" · "))}</td>'
                    f'<td>{(ui.risk_chip(finds_g[l_["agency_id"]].get("kind"), False) + " " + ui.esc(finds_g[l_["agency_id"]].get("point", ""))) if l_["agency_id"] in finds_g else "<span class=w-small>없음</span>"}</td>'
                    f'<td>{"<br>".join(f"<span class=w-small><b>{ui.esc(a)}</b> {ui.esc(b)}</span>" for a, b in dept_g.get(l_["agency_id"], []) if not (l_["agency_id"] in finds_g and ui.same_fact(b, ui.named(finds_g[l_["agency_id"]].get("point", ""), ag_names)))) or "<span class=w-small>없음</span>"}</td></tr>'
                    for l_ in lines)  # 12/01 AI 확인할 점과 같은 문장은 부서 신호 칸에서 뺌
                grp_rows = "".join(f'<li><b>{ui.esc(a)}</b> {ui.esc(b)}</li>' for a, b in dept_g.get("그룹", []))
                g_dec = final.get("decision") if final else None
                # 12/02 그룹 표는 건별 처리 목록으로 (그룹 결정이 세 건에 같이 적용 · 건별 처리 선택지는 '그룹 결정대로' 하나)
            if kind in (WorkKind.승인, WorkKind.채권협의) and decision and decision not in ("반려", "보류"):
                # 11/29: 건별 처리는 요약 목록 → 건 선택 → 상세 화면 (w07/item_view.py, 채권 검토와 같은 틀)
                no_hold = {r for r, x in d.get("불인정", {}).items() if x.get("정보변경")}  # G40: 재소명 불가
                finds = ({f_["agency"]: f_ for f_ in json.loads(pt_row["findings_json"] or "[]")}
                         if pt_row and pt_row["status"] in ("AI", "저장한 답") else {})
                for i_ in f_items:  # 11/29 코드 바닥선으로 들어온 건 (AI 확인할 점 밖)
                    if i_.get("floor") and i_["agency"] not in finds:
                        finds[i_["agency"]] = {"agency": i_["agency"], "kind": i_["kind"], "point": i_["limit_why"],
                                               "evidence": "지급일 기준 90일 초과 예상 (규칙은 오늘 기준이라 아직 걸리지 않음)",
                                               "check": "채권관리팀 회수 계획 확인 필요"}
                dept_of = {}  # 11/29 대리점별 부서 신호(눈에 띄는 사실) — 건 확인 화면에서 함께 보인다
                sg_ = s.one("SELECT facts_json, result_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
                # 12/02 부서 신호 겹침 → 결재 확인 필요. 겹침 판정은 코드(AI 종합은 매번 달라질 수 있어 확인 여부를 맡기지 않음):
                #  눈에 띄는 신호가 서로 다른 부서 2곳 이상, 또는 눈에 띄는 신호 1곳 + 다른 부서 약한 신호(기준 근처),
                #  또는 약한 신호만 2곳 이상인데 AI 종합이 '주의' 이상. AI 종합 수준·이유는 함께 보인다(서로 다르면 다른 대로).
                # 결재 AI가 짚지 않았어도 묶음에서 빼고 확인하게 한다 (각 부서는 통과지만 모이면 볼 건). 결정은 사람(M1), 정황 ≠ 부정(M6).
                combo_ = {}
                if sg_:
                    from w07 import signals as _sig
                    _fu = {u_["unit"]: u_ for u_ in json.loads(sg_["facts_json"]).get("단위", [])}
                    for r_ in json.loads(sg_["result_json"] or "[]"):
                        u_ = _fu.get(r_["unit"])
                        if not u_:
                            continue
                        _any, _str = _sig.signal_depts(u_), _sig.signal_depts(u_, weak=False)
                        if len(_any) >= 2 and (_str or r_["level"] != "낮음"):
                            for a_ in u_["members"]:
                                combo_[a_] = {"depts": _any, "strong": _str, "level": r_["level"],
                                              "why": ui.named(r_["why"], ag_names)}
                for u_ in (json.loads(sg_["facts_json"]).get("단위", []) if sg_ else []):
                    for dn_, ls_ in u_["cards"].items():
                        for l_ in ls_:
                            # 12/02 겹친 단위는 약한 신호 줄도 보인다 (무엇이 모였는지 확인할 수 있게)
                            if l_["notable"] or (l_.get("weak") and any(a_ in combo_ for a_ in u_["members"])):
                                m_ = re.match(r"^(D-\d{3})", l_["text"])
                                for a_ in ([m_.group(1)] if m_ else u_["members"]):
                                    dept_of.setdefault(a_, []).append((dn_, ui.named(l_["text"], ag_names)))
                kinds_ = {}  # 12/01 대리점별 위험 종류 모두 (목록 칩: 채권 위험 + 지급 적정성 위험 등)
                for f_ in (json.loads(pt_row["findings_json"] or "[]") if pt_row and pt_row["status"] in ("AI", "저장한 답") else []):
                    kinds_.setdefault(f_["agency"], []).append(f_.get("kind"))
                for i_ in f_items:
                    if i_.get("agency") and i_.get("kind"):
                        kinds_.setdefault(i_["agency"], []).append(i_["kind"])
                grp_sub = bool(stage == "상신" and one_grp)  # 12/01 관련자 그룹 상신: 건별 확인 뒤 상신
                ctx_ = {"dept": dept_of, "items": {i_["rebate_id"]: i_ for i_ in f_items if i_.get("rebate_id")}, "kinds": kinds_,
                        "group": group_mode, "combo": combo_}
                if group_mode:  # 관련자 그룹은 합산 기준이라 건별 보류·조건·반려 없음
                    no_hold = set(claim_ids)
                with (items_slot if items_slot is not None else st.container()):
                    with st.container(border=True):
                        hold, reject, item_cond = item_view.render_items(
                            st, wid, lines, evals, ag_names, finds, want2, want3,
                            allow_cond=kind == WorkKind.승인 and stage != "상신" and decision != "상신" and not group_mode,
                            allow_reject=kind == WorkKind.승인 and not group_mode, no_hold=no_hold, flags_fn=ui.flags, won_fn=ui.won,
                            decision=decision, ctx=dict(ctx_, submit_mode=auto_submit, confirm=grp_sub))
            ack = True
            if kind == WorkKind.승인 and decision and (decision not in ("반려", "보류", "상신")
                                                      or (decision == "상신" and one_grp)):
                ack = st.session_state.get(f"itst-{wid}", {}).get("all_ok", True)  # 11/29 건별 확인(묶음 포함)을 모두 했는지
            if auto_submit:  # 11/29 B안(두 단 화면 밖에서만): 건별 확인이 곧 결재
                stt_ = st.session_state.get(f"itst-{wid}", {})
                if stt_.pop("submit", False) and ack and decision:
                    whys_ = stt_.get("why", {})
                    items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
                    if items:
                        items += ";*=통과"
                    by_r = {l_["rebate_id"]: l_ for l_ in lines}
                    note = " / ".join(f'{ag_names.get(by_r[r_]["agency_id"], r_)}: {x_}' for r_, x_ in whys_.items() if x_ and r_ in by_r)
                    do_submit(EventType.작업결정,
                              {"work_id": wid, "decision": decision, "decided_by": role, "items": items, "condition": "",
                               "note": note, "extend_to": "", "opinion": "", "checked": "", "form": "c19-items", "check": "",
                               "item_conditions": ";".join(f"{k}={v}" for k, v in item_cond.items()), "draft": ""},
                              f"work_item#{wid}", f"{wid} {decision} · 건별 확인으로 제출 ({role}, 화면)")
            else:
                if kind == WorkKind.승인 and decision:  # 고른 결정의 결과 한 줄 (지금 고른 건별 보류·조건·반려를 반영한 숫자)
                    n_all = len(claim_ids)
                    n_hold, n_rej, n_cond = len(hold), len(reject), len([r_ for r_ in item_cond if r_ not in hold])
                    ar_wait = [r_ for r_ in claim_ids if r_ not in hold and r_ not in reject and r_ not in item_cond
                               and engine_flag_ar in (evals.get(r_, {})["flags"] or "")]
                    n_now = n_all - n_hold - n_rej - n_cond - len(ar_wait)
                    parts = []
                    if decision == "승인":
                        parts = ([f"바로 지급예정 {n_now}곳"] if n_now else []) +([f"건별 조건 {n_cond}곳은 조건 확인 뒤 지급"] if n_cond else []) \
                            + ([f"채권 검토 {len(ar_wait)}곳은 검토 뒤 지급"] if ar_wait else [])
                    elif decision == "조건부 승인":
                        parts = [f"통과 {n_all - n_hold - n_rej}곳 모두 조건 이행 확인 뒤 지급 (기한 {config.CONDITION_DAYS}영업일)"]
                    elif decision == "보류":
                        parts = ["모든 건 판단을 미루고 확인할 내용을 소명으로 물은 뒤 다시 결재", "그동안 지급 막힘"]
                    elif decision == "반려":
                        parts = ["모든 건 지급하지 않음", "사유 필요"]
                    elif decision == "상신":
                        parts = [f"{final_approver(w)}에게 넘어감"]
                    if decision not in ("보류", "반려"):
                        parts += ([f"건별 보류 {n_hold}곳은 소명 요청 생성"] if n_hold else []) + ([f"반려 {n_rej}곳"] if n_rej else [])
                    # 11/29 시연 영상 '결정 확인': 결정별 건수·금액 칸 + 한 줄
                    amt_of = {l_["rebate_id"]: int(l_["amount"] or 0) for l_ in lines}
                    cond_ids = [r_ for r_ in item_cond if r_ not in hold]
                    now_ids = [r_ for r_ in claim_ids if r_ not in hold and r_ not in reject and r_ not in cond_ids and r_ not in ar_wait]
                    groups = ([("승인", now_ids, "grn", "바로 지급예정")] if decision == "승인" else
                              [("조건부 승인", [r_ for r_ in claim_ids if r_ not in hold and r_ not in reject], "yel", "조건 이행 뒤 지급")]
                              if decision == "조건부 승인" else []) \
                        + ([("조건부 승인", cond_ids, "yel", "건별 조건 확인 뒤 지급")] if decision == "승인" and cond_ids else []) \
                        + ([("채권 검토", ar_wait, "yel", "채권 검토 뒤 지급")] if decision == "승인" and ar_wait else []) \
                        + ([("건별 보류", hold, "red", "소명 요청 생성")] if hold and decision not in ("보류", "반려") else []) \
                        + ([("반려", reject, "red", "지급하지 않음")] if reject and decision not in ("보류", "반려") else [])
                    if groups:
                        st.markdown('<div class="v-sec" style="margin-top:8px"><b>결정 확인</b><span>' + ("건별 확인 결과 · 제출하면 이렇게 됩니다" if normal_batch else "") + '</span></div><div class="w-tiles">' + "".join(
                            f'<div class="w-tile"><div class="w-small">{lab}</div><div class="w-tnum w-{col}" style="background:none">{len(ids_)}건</div>'
                            f'<div class="w-small">{sum(amt_of.get(x, 0) for x in ids_):,}원 · {why}</div></div>'
                            for lab, ids_, col, why in groups) + '</div>', unsafe_allow_html=True)
                    st.caption("결과: " + " · ".join(parts))
                items_differ = bool(final.get("decision")) and decision not in (None, "반려", "보류") and (
                    set(hold) != set(want3) or (stage != "상신" and set(item_cond) != set(want2)))
                differs = differs or items_differ
                condition = ""
                if decision and ui.key(decision) == "조건부승인":
                    default = [c for c in (j or {}).get("conditions", []) if c in config.CONDITION_OPTIONS]
                    picked = st.multiselect("조건 (목록에서 선택, G34)", list(config.CONDITION_OPTIONS), default=default,
                                            key=f"cond-{wid}")
                    st.caption("채권 협의 완료는 이미 지급 조건이라 조건으로 넣지 않습니다(시스템이 막음). 이행 기한 10영업일.")
                    c1, c2 = st.columns(2)
                    etc = c1.text_input("기타 조건 (선택)", key=f"etc-{wid}", placeholder="예: 거래 확인서 제출")
                    etc_ok = c2.text_input("기타 조건의 충족 기준", key=f"etcok-{wid}", placeholder="예: 대표자 서명 원본")
                    parts = list(picked) + ([f"기타: {etc} / 충족 기준: {etc_ok}"] if etc.strip() else [])
                    condition = "; ".join(parts)

                draft = ""
                need_note = differs or bool(hold or reject) or ui.key(decision or "") in {
                    "반려", "보류", "인정", "불인정", "미이행", "관계해소상신", "관계해소확인", "관계해소불인정",
                    "회수협의", "추가확인요청", "회수결과기록"}
                stmt_sum = stmt_known = ""
                if kind == WorkKind.사후검토 and decision == "상신":  # 11/30 판단 대신 당시 사실 진술 (1~5월 전결 부서만 아는 것)
                    st.markdown("**당시 사실 진술** <span class='w-small'>판단이 아니라 그때 있었던 일을 적습니다 · "
                                "AI 원인 분석의 '확인 불가(D1·D3)' 칸을 채우는 진술(증빙 아님)</span>", unsafe_allow_html=True)
                    c1_, c2_ = st.columns(2)
                    stmt_sum = c1_.radio("승인 요청서에 그룹 합산액이 적혀 있었나", config.POST_STMT_SUM, index=None,
                                         horizontal=True, key=f"stsum-{wid}") or ""
                    stmt_known = c2_.radio("당시 세 곳이 관련자인 줄 알았나", config.POST_STMT_KNOWN, index=None,
                                           horizontal=True, key=f"stknown-{wid}") or ""
                    note = st.text_area(f"당시 경위 (필수, {config.RISK_NOTE_MIN}자 이상)", key=f"note-{wid}", height=80,
                                        placeholder="예: 대리점별 승인 요청만 올라와 합산을 보지 못하고 대리점 단위로 전결함")
                    st.caption(f"{len(note.strip())}자 · 영업임원 화면과 AI 원인 분석에 '결재 부서 진술'로 들어갑니다")
                elif stage == "상신" and decision == "상신":
                    label = "덧붙일 의견 (선택)"
                    draft = final.get("why", "") if final else ""  # ⑬ AI 초안 (고치거나 지워도 됨, 영업임원 화면에 그대로/수정 표시)
                    if draft:
                        label = "덧붙일 의견 (선택 — AI 초안을 채워 두었습니다)"
                    note = st.text_area(label, value=draft, key=f"note-{wid}", height=90,
                                        placeholder="여기 적은 판단은 영업임원 화면에 '영업지원팀 상신 의견'으로 따로 보입니다.")
                    st.caption(f"{len(note.strip())}자")
                else:
                    _whys = ""
                    if normal_batch:  # 12/01 건별 확인에서 적은 건별 사유를 결재 사유로 모음
                        _by = {l_["rebate_id"]: l_ for l_ in lines}
                        _whys = " / ".join(f'{ag_names.get(_by[r_]["agency_id"], r_)}: {x_}'
                                           for r_, x_ in st.session_state.get(f"itst-{wid}", {}).get("why", {}).items() if x_ and r_ in _by)
                    label = "사유 (필수" + (f" — {rec_name}과 다르게 골랐습니다" if differs else "") + ")" if need_note else "사유 (선택)"
                    if _whys:
                        st.caption("건별 사유: " + _whys)
                    note = (st.text_input(label, key=f"note-{wid}", placeholder=f"{rec_name}과 다르게 고르거나 보류·반려·인정할 때는 필수")
                            if (need_note and not _whys) or not (normal_batch or two) else "")  # 12/01 사유는 필요할 때만
                    note = " / ".join(x_ for x_ in (_whys, note.strip()) if x_)
                extend = None
                if kind == WorkKind.에스컬레이션 and d.get("type") != "관계해소":
                    extend = st.date_input("원래 작업 기한 연장일 (선택)", value=None, key=f"ext-{wid}")
                    pd_ = json.loads(s.work(w["parent_work_id"])["detail"]) if w["parent_work_id"] else {}
                    if pd_.get("회차 마감"):
                        late = extend and extend > date.fromisoformat(pd_["회차 마감"])
                        st.caption(("⚠️ 이 날짜는 " if late else "") +
                                   f"{date.fromisoformat(pd_['지급 회차']).month}월 지급 회차 마감 {pd_['회차 마감']}"
                                   + ("을 넘깁니다 — 연장하면 다음 회차로 넘어갑니다 (G43)" if late
                                      else "까지 연장하면 이번 회차를 지킬 수 있습니다 (G43)"))

                why_blocked = []
                if not decision:
                    why_blocked.append("결정을 고르세요")
                if differs and not note.strip():
                    why_blocked.append(f"{rec_name}과 다르게 고르면 사유가 필요합니다")
                if not ack:
                    _ln = st.session_state.get(f"itst-{wid}", {}).get("left_n")
                    why_blocked.append((f"확인 필요 {_ln}건 남음" if _ln else "확인 필요한 건이 남음")
                                       + (" ('건별 처리' 탭의 빨간 [확인])" if two else " (위 건별 처리의 빨간 [확인])"))
                if stage in ("승인", "결정") and d.get("사실 확인") and len(checked) < len(d["사실 확인"]):
                    why_blocked.append(f"핵심 사실 {len(d['사실 확인']) - len(checked)}개를 더 확인하세요")
                if decision and ui.key(decision) == "조건부승인" and not condition:
                    why_blocked.append("조건을 고르세요")
                if decision == "보류" and not check.strip():
                    why_blocked.append("확인할 내용을 적으세요")
                if kind == WorkKind.사후검토 and decision == "상신":
                    if not (stmt_sum and stmt_known):
                        why_blocked.append("당시 사실 진술 두 칸을 고르세요")
                    if len(note.strip()) < config.RISK_NOTE_MIN:
                        why_blocked.append(f"당시 경위를 {config.RISK_NOTE_MIN}자 이상 적으세요")
                if why_blocked and decision:
                    st.caption(" · ".join(why_blocked))
                go_label = ("결정 제출 — 영업임원에게 상신 →" if decision == "상신" else  # 12/02 모든 결재 '결정 제출'
                            f"결정 제출 (그룹 {len(lines)}건) →" if group_mode else
                            f"결정 제출 ({len(claim_ids)}건) →" if kind == WorkKind.승인 else "결정 제출 →")
                if st.button(go_label, type="primary", disabled=bool(why_blocked), key=f"go-{wid}"):
                    items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
                    if items and decision != "반려":
                        items += ";*=통과"
                    do_submit(EventType.작업결정,
                              {"work_id": wid, "decision": decision, "decided_by": role, "items": items,
                               "condition": condition, "note": note, "extend_to": extend.isoformat() if extend else "",
                               "opinion": opinion or "", "checked": ";".join(checked), "form": "c19", "check": check,
                               "item_conditions": ";".join(f"{k}={v}" for k, v in item_cond.items()),
                               "draft": draft if stage == "상신" and decision == "상신" else "",
                               **({"stmt_sum": stmt_sum, "stmt_known": stmt_known} if stmt_sum else {})},
                              f"work_item#{wid}", f"{wid} {decision} ({role}, 화면)",
                              then=({"page": PAGES[10], "top": "소명", "done_iq": wid}
                                    if kind == WorkKind.소명요청 and decision != "추가자료 요청" else None))
                if two and decision:  # 12/01 결정 칸 끝: AI 추천과 같은지 (이력에 남음)
                    st.markdown(f'<div class="w-small" style="margin-top:4px">{ui.chip("AI 추천과 다름" if differs else "AI 추천과 같음", "yel" if differs else "grn")}'
                                f' {rec_name} {ui.esc(ai_rec or "-")} · 이력에 남음</div>', unsafe_allow_html=True)
        elif w["decision"] and kind in (WorkKind.승인, WorkKind.채권협의, WorkKind.사후검토):  # 11/29 영상 05·08 결정 뒤 화면
            item_view.render_done(st, s, w, lines, ag_names, lambda wid_: go(PAGES[1], work=wid_),
                                  open_home=open_home, next_work=next_open(role, wid))
        elif w["decision"]:
            st.success(f"결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}"
                       + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))
        else:
            st.info(f"닫힌 작업입니다 ({w['status']}).")
    if hide_dec:
        _dec_slot.empty()

    # ---------- 근거: 질문·정정·상계는 상자로, 그 밖에는 건별 목록만(접힘). 숫자 요약은 맨 위 결정 상자에 있다
    listed_above = False
    corrections = [a for a in s.processor.corrections if a.event_id in set(d.get("correction_events") or [])]
    if d.get("reason"):
        st.caption(f"사유: {d['reason']}")
    with st.container(border=bool((d.get("questions") and not iq_hide) or corrections or "offset" in d)):
        if d.get("questions") and kind == WorkKind.소명요청:  # 11/30 질문별 내용은 위 '질문별 대조'에 있음 → 증빙 원본만 한 칸에
            _refs = list(dict.fromkeys(f_ for q_ in d["questions"] for f_ in q_["files"] if attachments.is_ref(f_)))
            if _refs and not iq_hide:
                with st.expander(f"증빙 파일 원본 보기 ({len(_refs)}개)"):
                    for k_, item in enumerate(attachments.parse(";".join(_refs))):
                        data = attachments.read(item)
                        c1_, c2_ = st.columns([4, 1], vertical_alignment="center")
                        c1_.markdown(f'📎 <b>{ui.esc(item["name"])}</b> <span class="w-small">{item["size"] // 1024 + 1}KB · {ui.esc(item["status"])} · '
                                     f'질문 {", ".join(q_["id"] for q_ in d["questions"] if any(item["sha256"] in f_ for f_ in q_["files"]))}</span>',
                                     unsafe_allow_html=True)
                        if data is not None:
                            c2_.download_button("내려받기", data, file_name=item["name"], mime=item["mime"], key=f"ev-{wid}-{k_}")
            if not iq_hide:
                st.download_button("소명 요청서 PDF (보낸 문서)", pdfdoc.md_to_pdf(report.inquiry_letter(s, wid)),
                                   file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"letter-{wid}")
        elif d.get("questions") and not iq_hide:  # G39 그룹 합본 소명: 질문마다 답함/미답 (11/30 소명 요청 단계에서는 요청서로 대신)
            ai_items = {i["id"]: i for i in (j or {}).get("items", [])}
            st.markdown(f'<div class="w-small">무엇을 물었나 · 질문 {len(d["questions"])}개 '
                        f'(답함 {sum(q["status"] == "답함" for q in d["questions"])}개)</div>', unsafe_allow_html=True)
            for q in d["questions"]:
                cls = ai_items.get(q["id"], {}).get("class")
                st.markdown(
                    f'{ui.chip(q["status"], "grn" if q["status"] == "답함" else "yel")}'
                    f'{ui.chip("결정 항목", "gry") if q["trigger"] else ""}'
                    f'<b>{q["id"]}</b> {ui.esc(q["text"])}'
                    f'<div class="w-small">증빙 {ui.esc(", ".join(attachments.display(f) for f in q["files"])) or "없음"}'
                    + (f' · 답: {ui.esc(q["answer"][:80])}' if q["answer"] else "")
                    + (f' · AI 분류 <b>{ui.esc(cls)}</b>' if cls else "")
                    + (f' — {ui.esc(ai_items[q["id"]]["note"])}' if ai_items.get(q["id"], {}).get("note") else "")
                    + "</div>", unsafe_allow_html=True)
                refs = [f for f in q["files"] if attachments.is_ref(f)]
                for k, item in enumerate(attachments.parse(";".join(refs)) if refs else []):
                    data = attachments.read(item)
                    if data is None:
                        st.warning(f"{item['name']}: {item['status']} — AI에 보내지 않았고 증빙으로 치지 않습니다")
                        continue
                    with st.expander(f"📎 {item['name']} ({item['size'] // 1024 + 1}KB · 해시 {item['sha256'][:12]}… · {item['status']})"):
                        if item["mime"].startswith("image/"):
                            st.image(data)
                        elif item["mime"] == "text/plain":
                            st.text(data.decode("utf-8", errors="replace")[:2000])
                        st.download_button("내려받기", data, file_name=item["name"], mime=item["mime"],
                                           key=f"dl-{wid}-{q['id']}-{k}")
            st.caption("결정 항목 = 이번 보류·정정을 풀지 판단하는 질문. 나머지는 6월 결재·사후검토가 함께 쓰는 참고 항목(G38)")
            st.download_button("소명 요청서 내려받기 (대리점 발송용 PDF)", pdfdoc.md_to_pdf(report.inquiry_letter(s, wid)),
                               file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"letter-{wid}")
        if corrections:
            st.markdown('<div class="w-small">무엇이 바뀌었나</div>', unsafe_allow_html=True)
            names = {"representative": "대표자", "address": "주소", "bank_account": "정산계좌"}
            allv = list(session.dataset().agencies) + s.processor.corrections
            for a in corrections:
                prev = max((x for x in allv if x.agency_id == a.agency_id and x.valid_from < a.valid_from),
                           key=lambda x: x.valid_from, default=None)
                ev_row = s.one("SELECT occurred_at FROM event WHERE event_id=?", (a.event_id,))
                for k, nm in names.items():
                    if prev and getattr(prev, k) != getattr(a, k):
                        st.markdown(f'{nm} <span class="w-old">{ui.esc(getattr(prev, k))}</span><br>'
                                    f'<b>{ui.esc(getattr(a, k))}</b>', unsafe_allow_html=True)
                st.caption(f"{ui.NAMES.get(a.agency_id, a.agency_id)} ({a.agency_id.replace('-', '‑')}) · 변경 {ev_row['occurred_at'] if ev_row else '-'} · 적용 {a.valid_from}")
        elif "offset" in d and kind == WorkKind.채권협의 and is_open:
            pass  # 11/29 채권 검토 화면의 대리점 카드에 이미 있음 (같은 숫자를 두 번 보이지 않게)
        elif "offset" in d:
            st.markdown('<div class="w-small">대리점별 상계 계산 (R7)</div>', unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([{"대리점": k, **{kk: ui.man(vv) for kk, vv in val.items()}}
                                       for k, val in d["offset"].items()]), hide_index=True, width="stretch")
        else:
            listed_above = True  # 건별 목록이 연결 건 전체를 겸한다 (같은 건을 두 번 보여 주지 않게)
            has_result = any(l["result"] for l in lines)
            with st.expander(f"건별 목록 ({len(lines)}건)"):
                st.dataframe(pd.DataFrame([{"장려금": l["rebate_id"], "대리점": f'{ag_names.get(l["agency_id"], "")} ({l["agency_id"]})'.strip(), "금액": ui.won(l["amount"]),
                                            "표시": ui.flags(evals[l["rebate_id"]]["flags"]), "현재 상태": l["cstatus"],
                                            **({"건별 결과": l["result"] or ""} if has_result else {})} for l in lines]),
                             hide_index=True, width="stretch", height=min(38 + 35 * len(lines), 260))

    # ---------- 접어 두는 것: 회신·증빙, 연결 건 전체, 기타, 이력
    if d.get("replies") and kind != WorkKind.소명요청:  # 11/30 소명은 '질문별 대조'·'증빙 파일 원본 보기'로 대신
        with st.expander(f"대리점 회신 원문과 증빙 파일 ({len(d['replies'])}건)", expanded=False):
            for rp in d["replies"]:
                st.markdown(f"**{rp.get('date', '')}** {'(기한 후)' if rp.get('late') else ''} — {rp.get('text', '')}")
                st.caption("증빙: " + (", ".join(attachments.display(a) for a in rp.get("attachments", [])) or "없음"))
    if not listed_above:  # 위에 대상 표가 없는 화면(정정·상계)에서만 연결 건 목록을 따로 둔다
        with st.expander(f"연결 건 전체 ({len(lines)}건, 판정 상세)"):
            st.dataframe(pd.DataFrame([{
                "장려금": l["rebate_id"], "대리점": l["agency_id"], "금액": ui.won(l["amount"]),
                "그룹": evals[l["rebate_id"]]["group_id"] or "-", "그룹 합산": ui.won(evals[l["rebate_id"]]["group_sum"]),
                "필요 승인권자": evals[l["rebate_id"]]["required_approver"], "판정 표시": evals[l["rebate_id"]]["flags"] or "-",
                "현재 상태": l["cstatus"], "건별 결과": l["result"] or ""} for l in lines]), hide_index=True, width="stretch")
    # '기타 상세'(작업 원자료)는 위 상자들에 이미 나온 내용이라 모든 작업 화면에서 뺐다
    hist =s.q("SELECT * FROM audit_log WHERE target_id=? OR (action='건별 결과' AND reason LIKE ?) ORDER BY log_id",
               (wid, f"{wid} %"))
    with st.expander(f"결재 이력 {len(hist)}줄"):
        st.dataframe(pd.DataFrame([{"업무일": h["biz_date"], "사건": h["event_id"], "행위자": f"{h['actor_type']}·{h['actor']}",
                                    "행동": h["action"], "대상": h["target_id"], "결과": h["after"], "사유": h["reason"]}
                                   for h in hist]), hide_index=True, width="stretch")

# ------------------------------------------------------------------ ③ 사건 입력
elif page in (PAGES[2], PAGES[9]):  # 11/29 소명 회신 / 대리점 정보변경을 따로 (같은 입력 코드, 화면마다 한 상자)
    iqs = [w for w in s.open_works() if w["kind"] == WorkKind.소명요청]
    on_fix = page == PAGES[9]
    st.markdown(ui.page_head("정보변경 › 대리점 정보변경", "대리점 정보변경", "정정을 넣으면 자동 재판정 · 변경 이력 보존")
                if on_fix else ui.page_head("소명 › 소명 회신", "소명 회신 접수", "받은 자료를 올리면 AI가 질문별로 나눔 → 검토"),
                unsafe_allow_html=True)
    # 11/23: 탭 없이 한 화면 — 둘 다 영업지원팀 입력이고, 정정 → 소명 → 회신 순서로 위에서 아래로 이어진다.
    # 은행 이체 결과는 회계팀 전용 메뉴 ⑤로 옮김
    # 정정을 방금 접수했으면 정정 상자를 접는다(다른 메뉴로 가면 다시 펼쳐짐) (11/23)
    fix_closed = st.session_state.get("fix_done")
    if on_fix and fix_closed and st.session_state.get("fix_aid"):  # 11/29 영상 10: 정정 직후 자동 재판정 결과를 맨 위에
        _aid = st.session_state.fix_aid
        _orig = {a_.agency_id: a_ for a_ in session.dataset().agencies}
        _vers = sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a_: a_.valid_from)
        _after = {a_.agency_id: a_ for a_ in _vers}
        _lab = {"bank_account": "정산계좌", "address": "주소", "representative": "대표자"}
        _chg = [v_ for k_, v_ in _lab.items() if getattr(_orig[_aid], k_) != getattr(_after[_aid], k_)]
        fix_view.rejudge_panel(st, s, _aid, _orig, _after, ui.NAMES, "·".join(_chg) or "정보")
    # 12/02 맨 위 '검토할 회신' 칸은 없앰: 흐름은 위→아래 하나 (자료 넣기 → 자료 분류 → AI 분류 결과 → 회신 접수 → 검토·결정)
    new_t1 = (lambda: st.expander("대리점 정보가 바뀌었나요? — 정정 접수됨 (하나 더 넣으려면 펼치기)")) if fix_closed         else st.container
    if st.session_state.get("reply_focus"):  # 사후검토 등에서 '회신 넣으러 가기'로 왔으면 회신 영역을 맨 위에
        t2, t1 = st.container(), new_t1()
    else:
        t1, t2 = new_t1(), st.container()
    # C14 입력 권한(11/23): 역할에 맞는 상자만 보인다. 검사가 꺼져 있으면(개발 중) 모두 보인다
    fix_ok = on_fix and session.can_input(EventType.마스터정정, role)
    reply_ok = not on_fix and session.can_input(EventType.소명회신, role)
    if not (fix_ok or reply_ok):
        st.info(f"이 화면은 {config.TEAM_MASTER if on_fix else config.TEAM_SALES_SUPPORT}이(가) 입력합니다. 오른쪽 위에서 역할을 바꾸세요.")
    with t1:
        if fix_ok:
            names = {"bank_account": "정산계좌", "address": "주소", "representative": "대표자"}
            cols_of = {"bank_account": "bank_account_no", "address": "address", "representative": "representative_name"}
            original = {a.agency_id: a for a in session.dataset().agencies}
            agencies = sorted(original)

            # S2 시연 값(D-037 정산계좌)은 대리점과 바꿀 항목이 둘 다 맞을 때만 채운다
            prepared = {}
            for e in load_mock_events(config.APP_DIR / "data" / "mock" / "s2_master_change.csv"):
                org = original[e.payload["agency_id"]]
                for k, col in cols_of.items():
                    if e.payload[col] != getattr(org, k):  # 파일에는 마스터 한 줄이 통째로 있어 바뀐 항목만 쓴다
                        prepared[(org.agency_id, k)] = (e.payload[col], e)

            with st.container(border=True):
                # 11/29 시연 영상 09: 대리점 정보 정정 (정정할 대리점 → 정정 내용 → 저장하면)
                st.markdown(ui.sec("대리점 정보 정정", f"입력 {config.TEAM_MASTER} · 원본에 변경 이력이 없어 모의 입력으로 기록"),
                            unsafe_allow_html=True)
                c = st.columns(2)
                aid = c[0].selectbox("대리점", agencies, index=agencies.index("D-037"),
                                     format_func=lambda x: f"{x} {original[x].name}")
                # 항목은 st.form 밖에 둔다: 안에 두면 접수 전까지 화면이 항목 변경을 몰라 앞 항목의 값이 남는다
                field = c[1].selectbox("바꿀 항목", list(names), format_func=names.get)
                fixes = [a for a in s.processor.corrections if a.agency_id == aid]
                cur = sorted([original[aid], *fixes], key=lambda a: a.valid_from)[-1]  # 적용일이 같으면 나중 정정 (판정과 같게)
                fix_view.target_card(st, s, aid, cur, ui.NAMES)
                st.markdown(fix_view.fields_table(cur, field, names), unsafe_allow_html=True)
                st.caption(f"현재 적용 버전: {cur.valid_from}")
                if fixes:  # 영상 10: 정정 직후 자동 재판정 결과
                    vers = sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a_: a_.valid_from)
                    after = {a_.agency_id: a_ for a_ in vers if a_.valid_from <= max(today, fixes[-1].valid_from)}
                    changed_k = [names[k] for k in names if getattr(original[aid], k) != getattr(cur, k)]
                    fix_view.rejudge_panel(st, s, aid, original, after, ui.NAMES, "·".join(changed_k) or "정보")
                # 이미 접수된 정정 안내: 같은 값을 다시 넣으면 '바뀐 값이 없습니다'로 거부되므로 먼저 알려 준다
                prev = original[aid]
                done = []
                for a in fixes:
                    diff = [f"{names[k]} {getattr(prev, k)} → {getattr(a, k)}" for k in names if getattr(prev, k) != getattr(a, k)]
                    done.append(f"- {a.event_id} (적용 {a.valid_from}): {', '.join(diff)}")
                    prev = a
                if done:
                    st.warning(f"**{aid}는 이미 정정되어 있습니다.** 같은 값을 다시 넣으면 '바뀐 값이 없습니다'로 거부됩니다.\n\n"
                               + "\n".join(done)
                               + "\n\n처음부터 다시 하려면 왼쪽 **처음으로 (7/1) → 초기화**를 누르세요.")

                fill_value, mock = prepared.get((aid, field), ("", None))
                if mock and any(getattr(a, field) == fill_value for a in fixes):  # 이미 접수한 준비 값은 다시 채우지 않는다
                    fill_value, mock = "", None
                # 기존 정정보다 이른 적용일이면 새 변경이 뒤 버전에서 사라지므로, 기본값은 마지막 정정일보다 앞서지 않게
                effective_default = max(mock.effective_from if mock else date(2026, 6, 20), cur.valid_from)
                k_ = f"{aid}-{field}-{len(s.processor.corrections)}"  # 조합마다 칸을 따로 둬 앞에서 채운 값이 따라오지 않게
                with st.form("correct", border=False):
                    c = st.columns(2)
                    value = c[0].text_input("새 값", value=fill_value, key=f"fix-value-{k_}")
                    reason = c[1].text_input("사유", value=mock.reason if mock else "", key=f"fix-reason-{k_}")
                    # 날짜는 대부분 기본값으로 충분해 접어 둔다 (11/23). 세 날짜(발생·접수·적용)를 따로 남기는 건 그대로
                    occurred_default = mock.occurred_at if mock else date(2026, 6, 15)
                    with st.expander(f"날짜: 발생 {occurred_default:%m/%d} · 적용 {effective_default:%m/%d} · "
                                     f"접수 {today:%m/%d} (바꾸려면 펼치기)"):
                        c = st.columns(2)
                        occurred = c[0].date_input("발생일 (실제로 바뀐 날)", value=occurred_default,
                                                   max_value=today, key=f"fix-occurred-{k_}")
                        effective = c[1].date_input("적용일 (판정에 반영할 날)", value=effective_default,
                                                    key=f"fix-effective-{k_}")
                        st.caption("접수일은 오늘 업무일로 자동 기록됩니다.")
                    st.markdown(fix_view.AFTER, unsafe_allow_html=True)
                    if st.form_submit_button("정정 저장 → 재판정", type="primary"):
                        if not reason.strip():
                            st.error("사유를 적어 주세요. 접수하지 않았습니다.")
                        elif mock and value.strip() != fill_value and reason.strip() == mock.reason.strip():
                            st.error("새 값을 고쳤으니 사유도 고쳐 주세요. 접수하지 않았습니다.")
                        else:
                            st.session_state.fix_done = True  # 접수되면 이 상자를 접고 회신 상자를 바로 보이게
                            st.session_state.fix_aid = aid  # 접은 뒤 맨 위에 재판정 결과 (영상 10)
                            do_submit(EventType.마스터정정, {"agency_id": aid, cols_of[field]: value}, f"m_agency_cv.csv#{aid}",
                                      reason, occurred=occurred, effective=effective)
        # 12/01 '대리점 정보 변경은 마스터관리담당이 입력' 안내는 뺌 (정보변경은 위쪽 메뉴로 옮김)

    with t2:
        if reply_ok:
            with st.container(border=True):
                # 11/23: 겹치는 글(사유·지급 회차 안내·긴 설명)은 빼고 소명 이름·기한·상태만 보인다
                st.markdown(ui.sec("소명 회신 접수", f"입력 {config.TEAM_SALES_SUPPORT} · 자료를 올리면 AI가 질문별로 나눔 → 검토로 넘어감"),
                            unsafe_allow_html=True)
                if not iqs:
                    st.info("열린 소명 요청이 없습니다.")
                else:
                    if st.session_state.get("reply_iq") not in [w["work_id"] for w in iqs]:
                        st.session_state.pop("reply_iq", None)  # 닫힌 소명이 남아 있으면 첫 소명으로
                    # 기한 태그는 '소명 요청' 이름 옆에. 고른 값(세션 상태)으로 그려서 드롭다운을 바꾸면 태그도 바뀐다
                    picked = st.session_state.get("reply_iq") or iqs[0]["work_id"]
                    st.markdown(f'<div class="w-small">소명 요청 {ui.due_chip(s.work(picked)["due_date"], today)}</div>',
                                unsafe_allow_html=True)
                    iq = st.selectbox("소명 요청", [w["work_id"] for w in iqs], key="reply_iq", label_visibility="collapsed",
                                      format_func=lambda x: next(f"{ui.readable(w['title']).replace('그룹 합본 소명 요청 — ', '')}"
                                                                 f" · {w['work_id']}" for w in iqs if w["work_id"] == x))
                    w_iq = s.work(iq)
                    d_iq = json.loads(w_iq["detail"])
                    qs_ = d_iq.get("questions", [])
                    if ui.replied(d_iq):  # 12/02 회신 접수됨 → 바로 검토·결정 (추가 회신은 접힌 칸에서만)
                        _na = sum(q["status"] == "답함" for q in qs_)
                        c1_, c2_ = st.columns([3, 1.4], vertical_alignment="center")
                        c1_.markdown(f'{ui.chip("회신 접수됨", "grn")} 질문 {len(qs_)}개 중 답함 {_na}개', unsafe_allow_html=True)
                        if post_only(d_iq):  # 11/30 B안: 1~5월 회신은 영업임원이 사후검토에서 판단
                            c2_.markdown(ui.chip("영업임원 사후검토에서 판단", "gry"), unsafe_allow_html=True)
                        elif c2_.button("검토·결정 ▸", type="primary", key=f"rv-{iq}", width="stretch"):
                            go(PAGES[1], work=iq, iq_review=True)
                    with (st.expander("추가 회신 넣기 (자료가 더 왔을 때만)") if ui.replied(d_iq) else st.container()):
                        if not qs_:  # 질문 목록이 없는 예전 형식 소명: 본문·증빙 이름만 받는다
                            with st.form(f"reply-{iq}", border=False):
                                text = st.text_area("회신 내용", value="거래 은행 변경. 동일 대표가 운영하는 별도 법인", height=80)
                                attach = st.text_input("첨부 증빙 (파일 이름, 여러 개면 ';'로 구분, 없으면 비움)")
                                if st.form_submit_button("회신 접수", type="primary"):
                                    do_submit(EventType.소명회신, {"work_id": iq, "text": text, "attachments": attach},
                                              f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면)",
                                              then={"page": PAGES[1], "top": "소명", "work": iq, "iq_review": True})
                        else:
                            # 11/23: 질문마다 칸을 채우지 않는다. 자료를 올리면 AI가 서류 종류를 보고 어느 질문의 답인지 나누고,
                            # 사람이 나눈 결과를 확인·수정한 뒤 접수한다 (docs/재배치계획.md 4-1)
                            # 화면에는 대리점·입금 번호를 뺀 열린 문장으로, 같은 유형 질문(예: 입금계좌 Q2·Q3)은 한 줄로 묶어 보인다.
                            # 저장된 질문(대리점 요청서에 나가는 구체 문장·번호)은 그대로다
                            groups = {}
                            for q in sorted(qs_, key=lambda q: GROUP_Q_ORDER.index(q["type"]) if q["type"] in GROUP_Q_ORDER
                                            else len(GROUP_Q_ORDER)):  # 그룹 공통 질문을 앞에 고정 순서로, 이번 사유는 뒤에
                                groups.setdefault(q["type"], []).append(q)
                            # 화면에는 질문 번호를 보이지 않는다(11/23): 저장 번호(Q5 등)와 화면 순서가 어긋나지 않게. 문제 생기면 docs/재배치계획.md 4-3
                            glabel = {t: GENERIC_Q.get(t, g[0]["text"]) for t, g in groups.items()}
                            n_ans = sum(all(q["status"] == "답함" for q in g) for g in groups.values())
                            with st.expander(f"물어본 질문 {len(groups)}개 (답함 {n_ans}개)"):
                                for t, g in groups.items():
                                    k_ans = sum(q["status"] == "답함" for q in g)
                                    stt = "답함" if k_ans == len(g) else "일부 답함" if k_ans else "미답"
                                    st.markdown(f'{ui.chip(stt, "grn" if stt == "답함" else "yel")}'
                                                f'{ui.chip("결정 항목", "gry") if any(q["trigger"] for q in g) else ""}'
                                                f'{ui.esc(glabel[t])}', unsafe_allow_html=True)
                            up_ = st.file_uploader("대리점이 보낸 회신 자료", type=sorted(x.lstrip(".") for x in attachments.ALLOWED),
                                                   accept_multiple_files=True, key=f"u-{iq}",
                                                   help=f"PDF·PNG·JPG·TXT, 한 파일 {attachments.MAX_BYTES // 1024 // 1024}MB. "
                                                        "여러 파일을 한꺼번에 올리면 AI가 파일마다 어느 질문의 답인지 나눕니다.")
                            body = st.text_area("회신 본문 (선택)", key=f"body-{iq}", height=70,
                                                placeholder="메일 본문처럼 글로 온 답이 있으면 붙여 넣으세요")
                            sk = f"assign-{iq}"
                            sig = (tuple(sorted(u.name for u in up_ or [])), body.strip())
                            if st.session_state.get(sk, {}).get("sig") != sig:
                                st.session_state.pop(sk, None)  # 자료가 바뀌면 이전 분류 결과는 버린다
                            if sk not in st.session_state:
                                if st.button("자료 분류", type="primary", key=f"classify-{iq}", disabled=not (up_ or body.strip())):
                                    try:
                                        refs = [attachments.save(u.name, u.getvalue()) for u in up_ or []]  # 내용 해시로 보관, 읽기 전용
                                    except ValueError as e:
                                        st.error(f"첨부 파일을 받을 수 없습니다: {e}")
                                    else:
                                        with st.spinner("AI가 자료를 읽고 질문에 나누는 중입니다"):
                                            st.session_state[sk] = dict(ai.assign_files(qs_, refs, body), sig=sig)
                                        st.rerun()
                            else:
                                res = st.session_state[sk]
                                opts = list(groups) + [ai.NO_MATCH]  # 고르는 단위 = 질문 유형(묶인 질문 모두에 답이 들어간다)
                                type_of = {q["id"]: q["type"] for q in qs_}
                                fmt = lambda x: x if x == ai.NO_MATCH else glabel[x][:50]
                                if res["status"] in ("미연결", "실패"):
                                    st.warning("AI가 " + ("연결되지 않아" if res["status"] == "미연결" else "응답하지 않아")
                                               + " 자료 내용을 읽지 못했습니다. 모두 결정 항목 질문에 넣었으니 직접 확인해 고르세요.")
                                else:
                                    st.caption(f"AI가 나눈 결과 ({res['status']} · {res['model']}). 틀렸으면 고른 뒤 접수하세요.")
                                picks = []
                                for k, f in enumerate(res["files"]):
                                    c1, c2 = st.columns([3, 2])
                                    c1.markdown(f'📎 <b>{ui.esc(f["name"])}</b>'
                                                + (f' <span class="w-small">{ui.esc(f["pages"])}쪽</span>' if f.get("pages") else "")
                                                + f' {ui.chip(f["doc_type"], "gry")}'
                                                + (f' {ui.chip("번호 다름 — 확인", "red")}' if f.get("mismatch") else "")
                                                + f'<div class="w-small">{ui.esc(f["summary"]) or "내용 요약 없음"}'
                                                + (f' · <b>{ui.esc(f["mismatch"])}</b>' if f.get("mismatch") else "") + '</div>',
                                                unsafe_allow_html=True)
                                    picks.append(c2.selectbox("질문", opts, index=opts.index(type_of.get(f["question"], ai.NO_MATCH)),
                                                              format_func=fmt,
                                                              key=f"pick-{iq}-{k}", label_visibility="collapsed"))
                                text_q = type_of.get(res["text_question"], ai.NO_MATCH)
                                if body.strip():
                                    c1, c2 = st.columns([3, 2])
                                    c1.markdown(f'✉️ <b>회신 본문</b><div class="w-small">{ui.esc(body.strip()[:80])}</div>',
                                                unsafe_allow_html=True)
                                    text_q = c2.selectbox("본문 질문", opts, index=opts.index(text_q), format_func=fmt,
                                                          key=f"pick-{iq}-body", label_visibility="collapsed")
                                # 11/30 같은 유형으로 묶인 질문이라도 대리점·입금 번호가 다른 자료는 그 질문에 넣지 않는다
                                # (예: D-024 입금 질문에 D-037 입금확인서가 같이 붙던 것). 번호가 안 보이는 자료는 모두에 넣고 사람이 확인
                                rows_t, skipped = {}, []
                                for f, t in zip(res["files"], picks):
                                    if t != ai.NO_MATCH:
                                        rows_t.setdefault(t, []).append(f)
                                answers = {}
                                for t, rows_ in rows_t.items():
                                    for q in groups[t]:
                                        a = {"text": [], "files": []}
                                        for f in rows_:
                                            why_ = ai.id_mismatch(q["text"], f["summary"])
                                            if why_ and len(groups[t]) > 1:
                                                skipped.append(f"{f['name']}" + (f" {f['pages']}쪽" if f.get("pages") else "")
                                                               + f" → {q['id']} 제외 ({why_})")
                                                continue
                                            if f["ref"] not in a["files"]:  # 합본 파일은 여러 질문에 같은 파일이 붙는다
                                                a["files"].append(f["ref"])
                                            if f["summary"]:
                                                a["text"].append(f"{f['name']}" + (f" {f['pages']}쪽" if f.get("pages") else "")
                                                                 + f": {f['summary']}")
                                        if a["files"] or a["text"]:
                                            answers[q["id"]] = a
                                if body.strip() and text_q != ai.NO_MATCH:
                                    for q in groups[text_q]:
                                        answers.setdefault(q["id"], {"text": [], "files": []})["text"].insert(0, body.strip())
                                answers = {k_: {"text": " / ".join(v_["text"]), "files": v_["files"]} for k_, v_ in answers.items()}
                                if skipped:
                                    st.caption("번호가 맞지 않아 뺀 자료: " + " / ".join(skipped))
                                st.caption("답이 들어갈 질문: " + (" / ".join(glabel[t] for t in groups if any(q["id"] in answers for q in groups[t])) or "없음")
                                           + " · 나머지 질문은 '미답'으로 남습니다(G39).")
                                c1, c2 = st.columns(2)
                                if c1.button("회신 접수", type="primary", key=f"go-reply-{iq}", disabled=not answers, width="stretch"):
                                    st.session_state.pop(sk, None)
                                    do_submit(EventType.소명회신,
                                              {"work_id": iq, "answers": json.dumps(answers, ensure_ascii=False)},
                                              f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면, AI 질문 배정)",
                                              then={"page": PAGES[1], "top": "소명", "work": iq, "iq_review": True})  # 11/29 회신 대조·결정 화면으로
                                if c2.button("다시 분류", key=f"reclassify-{iq}", width="stretch"):
                                    st.session_state.pop(sk, None)
                                    st.rerun()
        else:
            st.caption(f"소명 회신은 {config.TEAM_SALES_SUPPORT}이 접수합니다.")
# ------------------------------------------------------------------ 소명 완료 (11/30)
elif page == PAGES[10]:
    closed = s.q("SELECT * FROM work_item WHERE kind='소명요청' AND status NOT IN ('열림','검토중','기한경과') ORDER BY work_id DESC")
    st.markdown(ui.page_head("소명 › 소명 완료", "소명 완료", "끝난 소명의 회신·대조·결정·결과 요약"), unsafe_allow_html=True)
    if not closed:
        st.info("아직 끝난 소명이 없습니다. 소명 회신 탭에서 회신을 검토하고 결정하면 여기에 요약이 남습니다.")
    else:
        _ids = [x["work_id"] for x in closed]
        _pre = st.session_state.get("done_iq")
        _pick = st.selectbox("끝난 소명", _ids, index=_ids.index(_pre) if _pre in _ids else 0, key="done-pick",
                             format_func=lambda x: next(f'{ui.readable(c["title"])} · {c["decision"] or c["status"]} · {c["decided_at"] or ""}'
                                                        for c in closed if c["work_id"] == x))
        w_ = s.work(_pick)
        d_ = json.loads(w_["detail"])
        r_ = ai_of(s, _pick)
        j_ = json.loads(r_["raw_json"]) if r_ else {}
        if d_.get("questions"):
            item_view.reply_panel(st, ui.name(w_), d_, {i["id"]: i for i in (j_ or {}).get("items", [])},
                                  attachments.display, crumb="")  # 12/01 경로는 위 '소명 › 소명 완료' 하나만
        lines_ = s.q("SELECT l.rebate_id, c.agency_id, c.amount, c.status FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
                     "WHERE l.work_id=? ORDER BY l.rebate_id", (_pick,))
        cd_ = cond_of_iq(s, _pick)
        cdw = s.work(cd_) if cd_ else None
        res_ = ({"인정": "보류 해제 · 지급 절차로", "불인정": "원래 결재로 돌아가 결재권자가 다시 정함 (G40)",
                 "관계 해소 상신": "영업임원 관계 해소 확인으로", "추가자료 요청": "새 소명으로 이어짐"}.get(w_["decision"] or "", w_["status"]))
        st.markdown(ui.card("결정", f'{w_["decided_by"] or "-"} · {w_["decided_at"] or "-"}',
                            ui.tiles([("결정", w_["decision"] or w_["status"], res_,
                                       "ok" if w_["decision"] == "인정" else "bad" if w_["decision"] == "불인정" else ""),
                                      ("조건부 승인 조건", (cdw["decision"] or cdw["status"]) if cdw else "해당 없음",
                                       f'{cdw["work_id"]} · {ui.readable(cdw["title"])[:30]}' if cdw else "일반 소명"),
                                      ("회신", (d_.get("replies") or [{}])[-1].get("date", "-"),
                                       f'발송 {d_.get("발송일", "-")} · 증빙 {sum(len(r.get("attachments", [])) for r in d_.get("replies", []))}건')])
                            + (f'<div class="w-small" style="margin-top:8px"><b>사유</b> {ui.esc(w_["note"] or "-")}</div>')),
                    unsafe_allow_html=True)
        item_view.done_actions(st, _pick, open_home, next_open(role, _pick))  # 12/01 완료 화면 공통 버튼 줄
        if lines_:
            st.markdown(ui.card("지금 장려금 상태", f"{len(lines_)}건", "<table class='v-tbl'><tr><th>대리점</th><th style='text-align:right'>금액</th><th>상태</th></tr>"
                                + "".join(f"<tr><td>{ui.esc(ui.NAMES.get(l['agency_id'], l['agency_id']))}</td>"
                                          f"<td style='text-align:right'>{ui.won(l['amount'])}</td><td>{ui.status_chip(l['status'])}</td></tr>"
                                          for l in lines_) + "</table>"), unsafe_allow_html=True)
        st.download_button("소명 요청서 PDF (보낸 문서)", pdfdoc.md_to_pdf(report.inquiry_letter(s, _pick)),
                           file_name=f"소명요청서_{_pick}.pdf", mime="application/pdf", key=f"done-letter-{_pick}")

# ------------------------------------------------------------------ ⑤ 은행 이체 결과 (회계팀 전용)
elif page == PAGES[7]:  # 11/25 시연 영상 1번 화면을 실제 화면으로 (판정·AI 결과를 모아 보여 줌)
    from w07 import intake_view
    intake_view.render(st, s, ui.NAMES, lambda: go(PAGES[0]))

elif page == PAGES[6]:
    item_view.pay_panel(st, s, ui.NAMES)  # 11/29 시연 영상 13: 회차 요약 · 진행 단계 · 이체 목록 · 회차 제외
    from w07 import rollforward  # 11/29 회차 마감: 전체·거래처별 장려금·채권 증감
    with st.container(border=True):
        st.markdown(ui.sec("회차 마감 증감", "전체 합계 · 대리점을 고르면 그 거래처 · 6월 기말 = 원장 대사"), unsafe_allow_html=True)
        st.markdown(rollforward.mini_html(None, ("장려금", "채권"), "전체 장려금·채권 증감 (1~6월, 천원)"), unsafe_allow_html=True)
        _pay_ag = sorted({r_["agency_id"] for r_ in s.q("SELECT agency_id FROM claim WHERE period_ym='2026-06'")})
        _pick = st.selectbox("거래처", _pay_ag, index=None, placeholder="이번 회차 대리점을 고르면 그 거래처 증감",
                             format_func=lambda a_: f"{ui.NAMES.get(a_, a_)} ({a_})", key="pay-rf")
        if _pick:
            st.markdown(rollforward.mini_html([_pick], ("장려금", "채권"), f"{ui.NAMES.get(_pick, _pick)} 장려금·채권 증감 (1~6월, 천원)"),
                        unsafe_allow_html=True)
    ready = s.q("SELECT rebate_id, agency_id, amount FROM claim WHERE status='지급예정' ORDER BY rebate_id")
    with st.container(border=True):
        st.markdown(ui.sec("은행 회신 입력", "회계팀 · 지급예정 건만 · 성공 → 지급완료, 실패 → 지급실패 (이력에 남음)"),
                    unsafe_allow_html=True)
        if not ready:
            st.info("지급예정인 장려금이 없습니다. 결재가 끝나고 남은 작업(채권 협의·소명·조건)이 없어야 지급예정이 됩니다.")
        else:
            st.markdown(ui.chip(f"지급예정 {len(ready)}건 · {ui.man(sum(r['amount'] for r in ready))}", "grn"),
                        unsafe_allow_html=True)
            with st.form("bank", border=False):
                pick = st.multiselect("이체 결과를 넣을 건 (기본: 지급예정 전체 · 실패 건만 따로 넣으려면 빼고 고르기)",
                                      [r["rebate_id"] for r in ready], default=[r["rebate_id"] for r in ready],
                                      format_func=lambda x: next(f"{ui.REBATES.get(r['rebate_id'], r['rebate_id'])}"
                                                                 for r in ready if r["rebate_id"] == x))
                result = st.radio("은행 회신", ["성공", "실패"], horizontal=True)
                if st.form_submit_button("회신 입력", type="primary"):
                    if not pick:  # 11/30 빈 선택이면 아무 변화 없이 '처리됨'이 뜨고 빈 기록이 남던 것 막음
                        st.session_state.flash = ("err", "이체 결과를 넣을 건을 하나 이상 고르세요.", EventType.은행회신.value)
                        st.rerun()
                    do_submit(EventType.은행회신, {"rebate_ids": ";".join(pick), "result": result},
                              f"sales_rebate_payment_cv.csv#{';'.join(pick)}", f"은행 회신 {result} (모의, 화면)")

# ------------------------------------------------------------------ ④ 장려금 조회
elif page == PAGES[3]:
    ids = [r["rebate_id"] for r in s.q("SELECT rebate_id FROM claim WHERE period_ym='2026-06' ORDER BY rebate_id")]
    c_all = {r["rebate_id"]: r for r in s.q("SELECT * FROM claim WHERE period_ym='2026-06'")}
    _pick = st.session_state.get("lookup-rid") or "RB-00180"
    _c0 = c_all[_pick]
    st.markdown(ui.page_head("이력 › 장려금 조회", f"{ui.NAMES.get(_c0['agency_id'], _c0['agency_id'])} 6월분 조회",
                             "한 건의 판정·작업·이력을 한 화면에"), unsafe_allow_html=True)
    rid = st.selectbox("장려금 (6월)", ids, index=ids.index("RB-00180"), key="lookup-rid",
                       format_func=lambda x: f"{ui.NAMES.get(c_all[x]['agency_id'], c_all[x]['agency_id'])} · {ui.won(c_all[x]['amount'])} · {c_all[x]['status']}")
    c_ = s.claim(rid)
    e = s.claim_eval(rid)
    od = e["overdue_ar"]
    flag_list = [f for f in (e["flags"] or "").split(", ") if f]
    st.markdown(ui.card("판정 요약", f"지금 {c_['status']} · {ui.STATUS_WHY.get(c_['status'], '')}",
                        ui.tiles([("장려금", ui.man(c_["amount"]), ui.won(c_["amount"]) + " · 6월분"),
                                  ("관련자 그룹", ui.GROUPS.get(e["group_id"], e["group_id"]) if e["group_id"] else "없음",
                                   e["group_members"] or "단독", ""),
                                  ("필요 승인권자", e["required_approver"],
                                   "그룹 월 합산 " + ui.man(e["group_sum"]) + (" · 200만원 초과" if e["required_approver"] == config.TEAM_SALES_EXEC else "")),
                                  ("90일 초과 연체(그룹)", ui.man(od) if od else "없음", "채권 검토 필요" if od else "채권 문제 없음",
                                   "bad" if od else "ok")])
                        + '<div style="margin-top:10px">판정 표시 ' + (" ".join(ui.chip(ui.FLAG_WORDS.get(f, f), "yel") for f in flag_list)
                                                                      if flag_list else ui.chip("정상", "grn")) + '</div>'),
                unsafe_allow_html=True)

    works = s.q("SELECT w.work_id, w.kind, w.title, w.status, w.due_date, l.result FROM work_claim l "
                "JOIN work_item w ON w.work_id=l.work_id WHERE l.rebate_id=? ORDER BY w.work_id", (rid,))
    _wbox = st.container(border=True)
    _wbox.markdown(ui.sec(f"이 건이 걸린 작업 {len(works)}건", "열기를 누르면 그 작업 화면으로"), unsafe_allow_html=True)
    for x in works:
        is_open_ = WorkStatus(x["status"]) in OPEN_WORK
        c1, c2 = _wbox.columns([6, 1], vertical_alignment="center")
        c1.markdown(f'{ui.due_chip(x["due_date"], today, is_open_)} {ui.status_chip(x["status"]) if not is_open_ else ""}'
                    f'<b>{ui.esc(ui.readable(x["title"]))}</b>'
                    + (f' <span class="w-small">건별 결과 {ui.esc(x["result"])}</span>' if x["result"] else ""),
                    unsafe_allow_html=True)
        if c2.button("열기", key=f"rw-{x['work_id']}", width="stretch"):
            go(PAGES[1], work=x["work_id"])

    hist = s.q("SELECT e.*, r.event_id FROM claim_eval e JOIN eval_run r ON r.run_id=e.run_id WHERE e.rebate_id=? ORDER BY e.run_id", (rid,))
    prev, out, changed = None, [], 0
    for h in hist:
        key_ = (h["group_members"], h["group_sum"], h["required_approver"], h["flags"])
        moved = prev is not None and key_ != prev
        changed += moved
        out.append({"판정": h["run_id"], "원인 사건": h["event_id"], "그룹 구성원": h["group_members"], "합산": ui.won(h["group_sum"]),
                    "승인권자": h["required_approver"], "판정 표시": ui.flags(h["flags"]), "변화": "← 바뀜" if moved else ""})
        prev = key_
    with st.expander(f"판정이 어떻게 바뀌어 왔나 ({len(hist)}번 판정, 바뀐 것 {changed}번)", expanded=changed > 0):
        st.dataframe(pd.DataFrame(out), hide_index=True, width="stretch")
        st.caption(f"현재 판정 {c_['judged_run_id']} · 최근 실행 {c_['last_run_id']}")
    aud = s.q("SELECT * FROM audit_log WHERE target_id=? ORDER BY log_id", (rid,))
    with st.expander(f"이 건의 이력 {len(aud)}줄"):
        st.dataframe(pd.DataFrame([{"업무일": a["biz_date"], "사건": a["event_id"], "행위자": f"{a['actor_type']}·{a['actor']}",
                                    "행동": a["action"], "전": a["before"], "후": a["after"], "근거": a["rule"], "사유": a["reason"]}
                                   for a in aud]), hide_index=True, width="stretch")

# ------------------------------------------------------------------ ⑤ 이력
elif page == PAGES[4]:
    st.markdown(ui.page_head("이력 › 이력", "누가 · 언제 · 무엇을 했나", "추가만 가능 · 수정·삭제는 DB가 막음"),
                unsafe_allow_html=True)
    actors = {r["actor_type"]: r["n"] for r in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
    st.markdown(ui.card("이력 요약", "모든 상태 변화가 한 줄씩 남음",
                        ui.tiles([("전체 이력", f"{sum(actors.values()):,}줄", "원본 적재 포함"),
                                  ("사람", f"{actors.get('사람', 0)}줄", f"결정 {decisions}번", "blu"),
                                  ("AI", f"{actors.get('AI', 0)}줄", "추천·검증만 · 결정 없음", "ok"),
                                  ("시스템", f"{actors.get('시스템', 0):,}줄", "판정·상태 변경·기한")])),
                unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown(ui.sec("이력 목록", "최근 줄부터"), unsafe_allow_html=True)
        c = st.columns([2, 2, 1])
        actor = c[0].multiselect("누가", ["시스템", "AI", "사람"], default=["AI", "사람"])
        hide_load = c[1].toggle("원본 적재 줄 숨기기", value=True)
        limit = c[2].number_input("최근 몇 줄", 20, 2000, 200, step=20)
        where = [f"actor_type IN ({','.join('?' * len(actor))})"] if actor else ["1=0"]
        if hide_load:
            where.append("action != '원본 적재'")
        rows = s.q(f"SELECT * FROM audit_log WHERE {' AND '.join(where)} ORDER BY log_id DESC LIMIT ?", (*actor, int(limit)))
        st.dataframe(pd.DataFrame([{"#": r["log_id"], "업무일": r["biz_date"], "누가": f"{r['actor_type']}·{r['actor']}",
                                    "무엇을": r["action"], "대상": r["target_id"], "전": r["before"], "후": r["after"],
                                    "근거": r["rule"], "사유": r["reason"], "사건": r["event_id"]} for r in rows]),
                     hide_index=True, width="stretch")
    ev = s.q("SELECT event_id, event_type, occurred_at, received_at, effective_from, source, reason FROM event ORDER BY seq")
    with st.expander(f"사건 목록 {len(ev)}건 (원본 적재 + 시연 입력)"):
        st.dataframe(pd.DataFrame([dict(x) for x in ev]).rename(columns={
            "event_id": "사건", "event_type": "종류", "occurred_at": "발생일", "received_at": "접수일",
            "effective_from": "적용일", "source": "출처", "reason": "생성 이유"}), hide_index=True, width="stretch")

# ------------------------------------------------------------------ 거래처 증감표 (11/29)
elif page == PAGES[8]:
    from w07 import rollforward
    rollforward.render(st, s, session.dataset(), ui.NAMES, ui.glabel)

# ------------------------------------------------------------------ ⑥ 원천 데이터
elif page == PAGES[5]:
    st.markdown(ui.page_head("이력 › 원천 데이터", "시스템이 읽는 데이터", "원본은 읽기만 · 같은 입력 → 같은 결과"),
                unsafe_allow_html=True)
    root = find_original_dir()
    use = {"agency": "대리점 마스터 → 관련자 판정 (R1·R2)", "rebate": "판매장려금 → 판정·지급 대상",
           "deposit": "입금 이력 → 입금계좌 정황 (R3)", "ar": "매출채권 연령 → 채권 연계 (R7)"}

    def nrows(p):
        return sum(1 for _ in open(p, encoding="utf-8")) - 1

    groups = [("원본 (읽기만)", "gry", [(f"{root.name}/{rel.as_posix()}", nrows(root / rel), use[k]) for k, rel in FILES.items()]),
              ("준비한 시나리오 사건", "gry", [(p.relative_to(config.APP_DIR).as_posix(), nrows(p), "원본 적재 사건 (접수일 7/1 가정)")
                                         for p in sorted(config.SCENARIO_DIR.glob("*.csv"))]),
              ("시연 입력 (모의)", "gry", [(config.SESSION_FILE.relative_to(config.APP_DIR).as_posix(), nrows(config.SESSION_FILE),
                                          "결정·정정·회신·은행회신·날짜진행")] if config.SESSION_FILE.exists() else [])]
    st.markdown(ui.card("데이터 요약", "DB는 원본 + 사건 목록에서 매번 다시 만듦",
                        ui.tiles([(label, f"{len(files)}개 파일", f"{sum(f[1] for f in files):,}행" if files else "아직 없음")
                                  for label, color, files in groups])), unsafe_allow_html=True)
    for label, color, files in groups:
        if not files:
            continue
        rows_ = "".join(f"<tr><td><b>{ui.esc(what)}</b></td><td style='text-align:right'>{n_:,}행</td>"
                        f"<td class='w-small'>{ui.esc(name)}</td></tr>" for name, n_, what in files)
        st.markdown(ui.card(label, {"원본 (읽기만)": "04_원본데이터 · 수정하지 않음"}.get(label, "앱 폴더 data/"),
                            f"<table class='v-tbl'><tr><th>쓰임</th><th style='text-align:right'>행</th><th>파일</th></tr>{rows_}</table>"),
                    unsafe_allow_html=True)
    st.caption("원본·부서 주장·계산·가정·합성 구분은 docs/가정목록.md, 원본끼리 충돌(X1~X5)과 비경상 데이터(Y1~Y13)도 같은 문서에 있습니다.")
