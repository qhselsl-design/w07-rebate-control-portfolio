"""W07 판매장려금 지급통제 화면 (11/19 초안, 11/21 시안 반영: 오늘 할 일 카드·결정 맨 위).

실행: streamlit run app.py
원칙: 화면은 판단하지 않는다. 사건을 넘기고(w07/session.py → 사건 처리기), 결과를 보여 줄 뿐이다.
     거부·권한 검사·재검사는 모두 처리기가 하고, 거부되면 아무것도 기록하지 않는다.
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import streamlit as st

from w07 import attachments, config, report, session, ui
from w07.enums import OPEN_WORK, ClaimStatus, EventType, WorkKind, WorkStatus
from w07.loader import FILES, find_original_dir, load_mock_events
from w07.workflow import add_bdays, allowed_decisions, final_approver

st.set_page_config(page_title="W07 장려금 지급통제", page_icon="🧾", layout="wide")
st.markdown(ui.CSS, unsafe_allow_html=True)

ROLES = ["영업지원팀", "영업임원", "채권관리팀", "회계팀", "내부통제담당"]
PAGES = ["① 오늘 할 일", "② 결재·작업", "③ 사건 입력", "④ 장려금 조회", "이력 (누가·언제·무엇을)", "원천 데이터"]
MENU, EXTRA = PAGES[:4], PAGES[4:]  # 이력·원천 데이터는 메뉴 대신 사이드바 맨 아래 접힌 칸에서 연다 (관리·감사용, 11/23)
# 1차 발표 시연(5분 중 약 2.5분) 3장면 + 질의응답용. (이름, 머리 안내문, 바로가기: (메뉴 번호, 역할, 작업)) — 11/23
SCENES = [
    ("—", "", None),
    ("표지", "W07 판매장려금 지급통제 — 정상은 빠르게, 예외는 정확하게. 규칙은 코드가 판정하고, AI는 확인할 점과 추천을 내고, "
            "결정은 권한 있는 사람이 합니다", (1, "영업지원팀", None)),
    ("①-1 G-01 상신", "대표자·주소·계좌를 공유한 3개 대리점을 한 그룹(G-01)으로 묶으면 6월 합산 3,888,097원 > 200만원 → 영업임원 결재. "
                     "영업지원팀은 규칙 추천과 AI가 찾은 확인할 점을 보고 상신만 합니다", (2, "영업지원팀", "AP-0003")),
    ("①-2 G-01 결정", "영업임원은 사실 확인을 체크한 뒤 승인·조건부 승인·보류·반려 중에서 결정합니다. 결정 근거는 모두 이력으로 남습니다",
     (2, "영업임원", "AP-0003")),
    ("②-1 정보 정정", "G-01의 D-037이 정산계좌를 바꿈 → 일치 항목이 줄어도 변경 전 그룹을 유지하고(R9) 그룹 합본 소명 요청 1건",
     (3, "영업지원팀", None)),
    ("②-2 증빙 대조", "회신 증빙의 계좌를 코드가 정정 값과 대조 → 처음 다르면 '추가자료 요청', 다시 다르면 '불인정' 추천 (G44)",
     (2, "영업지원팀", "IQ-0001")),
    ("②-3 결재 복귀", "불인정은 반려가 아닙니다 → 원래 결재로 돌아가 '회사 직접 확인' 조건부 승인 또는 반려만 가능 (G40)",
     (2, "영업임원", "AP-0003")),
    ("③-1 사후검토", "이미 지급된 1~5월 G-01 15건 22,238,349원 → AI 사후검토 보고서(승인 당시 관계는 '확인할 수 없음'). "
                    "1~5월 전결 부서가 올리므로 이해충돌 표시", (2, "영업지원팀", "PR-0001")),
    ("③-2 사후 결정", "관계 확인 회신 뒤 영업임원이 사후 승인 · 회수 협의 · 추가 확인 요청 중에서 결정", (2, "영업임원", "PR-0001")),
    ("마무리", "정상 19건은 한 번에, 예외는 정확하게 — 모든 판정·추천·결정은 이력으로 남습니다", (5, "영업지원팀", None)),
    ("(질문) 정상 일괄", "표시가 하나도 없는 정상 19건(16,353,042원)은 영업지원팀이 한 번에 승인 → 지급예정", (2, "영업지원팀", "AP-0001")),
    ("(질문) 확인할 점", "규칙에는 안 걸리지만 AI가 지난 회차·마스터 변경에서 찾은 확인할 점 (D-018)", (2, "영업지원팀", "AP-0002")),
    ("(질문) 결재 보류", "영업임원 보류 → 대리점별 확인 요청 → 회신이 끝나면 같은 결재자에게 복귀 (G41)", (2, "영업임원", "AP-0003")),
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


def go(page: str, **state) -> None:
    """화면 이동. 메뉴 위젯이 이미 그려진 뒤에는 page 값을 바꿀 수 없으므로
    이동할 곳을 적어 두고 다음 실행 맨 앞(위젯을 그리기 전)에 반영한다."""
    st.session_state._goto = {**({"extra": page} if page in EXTRA else {"page": page, "extra": None}), **state}
    st.rerun()


def do_submit(event_type: EventType, payload: dict, ref: str, reason: str, **kw) -> None:
    try:
        with st.spinner("처리 중입니다. AI 검토가 새로 필요하면 수십 초 걸릴 수 있으니 버튼을 다시 누르지 마세요."):
            store, ev = session.submit(event_type, payload, ref, reason, **kw)
        st.session_state.flash = ("ok", session.effects(store, ev.event_id), f"{ev.event_id} {ev.event_type}")
    except session.SubmitError as e:
        st.session_state.flash = ("err", str(e), event_type.value)
    st.rerun()


def show_flash() -> None:
    f = st.session_state.pop("flash", None)
    if not f:
        return
    kind, body, label = f
    if kind == "err":
        st.error(f"**거부됨 ({label})** — {body}\n\n세션에 기록하지 않았습니다. 상태는 바뀌지 않았습니다.")
        return
    with st.container(border=True):
        st.success(f"**처리됨: {label}** · 이력 {body.lines}줄 추가")
        for a in body.ai:  # 새 1차 검토는 맨 위에 크게: 결과가 다른 화면에만 있으면 반응이 없어 보인다
            if a["source"] == "시스템 규칙":
                st.info(f"**시스템 규칙 추천 ({a['work_id']}): {a['rec']}**\n\n{a['summary']}\n\n"
                        f"결정은 담당자가 합니다 → **② 결재·작업**에서 {a['work_id']}를 여세요.")
                continue
            st.info(f"**AI 1차 추천 ({a['work_id']}): {a['rec']}** · 검증 {a['verdict']} · 사실 정확도 {a['fact']} · "
                    f"권고 확신 {a['conf']} · {a['source']}\n\n{a['summary']}\n\n"
                    f"결정은 담당자가 합니다 → **② 결재·작업**에서 {a['work_id']}를 여세요.")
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
st.session_state.setdefault("page", PAGES[0])
st.session_state.update(st.session_state.pop("_goto", {}))  # go()로 요청한 이동 반영
if not st.session_state.get("_qp_done"):  # 녹화용 바로가기: ?page=2&work=AP-0003&role=영업임원&scene=S1-3 예외 결재
    qp = st.query_params
    if qp.get("page", "").isdigit() and 1 <= int(qp["page"]) <= len(PAGES):
        st.session_state.page = PAGES[int(qp["page"]) - 1]
    if st.session_state.page in EXTRA:
        st.session_state.extra, st.session_state.page = st.session_state.page, PAGES[0]
    if qp.get("role") in ROLES:
        st.session_state.role = qp["role"]
    if qp.get("work"):
        st.session_state.work = qp["work"]
    if qp.get("scene") in SCENE_TEXT:
        st.session_state.scene = qp["scene"]
    st.session_state._qp_done = True

# ------------------------------------------------------------------ 사이드바
with st.sidebar:
    st.markdown("### 👤 접속 사용자")
    role = st.selectbox("역할", ROLES, key="role", label_visibility="collapsed")
    mine = [w for w in s.open_works() if w["assignee"] == role]
    st.caption(f"{role}의 할 일 **{len(mine)}건**")
    for w in mine[:6]:
        if st.button(ui.readable(w['title'])[:24], key=f"mine-{w['work_id']}", width="stretch"):
            go(PAGES[1], work=w["work_id"])
    st.divider()
    if st.session_state.page not in MENU:
        st.session_state.page = PAGES[0]
    menu = st.radio("메뉴", MENU, key="page", on_change=lambda: st.session_state.update(extra=None))
    page = st.session_state.get("extra") or menu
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
    scene = st.selectbox("장면", names, key="scene")
    nav = SCENE_NAV[scene]
    c1, c2 = st.columns(2)
    if nav and c1.button("이 장면 화면", width="stretch", help="장면에 맞는 메뉴·역할·작업을 엽니다"):
        go(PAGES[nav[0] - 1], role=nav[1], **({"work": nav[2]} if nav[2] else {}))
    i = names.index(scene)
    if i + 1 < len(names) and c2.button("다음 장면 ▶", width="stretch"):
        nxt_nav = SCENE_NAV[names[i + 1]]
        extra = {"role": nxt_nav[1], **({"work": nxt_nav[2]} if nxt_nav[2] else {})} if nxt_nav else {}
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
    st.divider()
    with st.expander("🗂 기록·근거 (관리·감사용)", expanded=page in EXTRA):
        st.caption("매일 쓰는 화면은 아니지만, 누가 언제 무엇을 했는지와 원본을 어떻게 읽는지 확인할 때 엽니다.")
        for x in EXTRA:
            if st.button(("▸ " if page == x else "") + x, key=f"extra-{x}", width="stretch"):
                go(x)
        if page in EXTRA and st.button("← 메뉴 화면으로", width="stretch"):
            go(menu)

# ------------------------------------------------------------------ 머리
head = st.columns([3, 2])
with head[0]:
    st.markdown("#### 🧾 W07 판매장려금 지급통제")
    st.caption("&nbsp;")
with head[1]:
    text = SCENE_TEXT[scene]
    if text:
        st.info(f"**{scene}**  \n{text}")
show_flash()

# ------------------------------------------------------------------ ① 오늘 할 일 (시안 1)
if page == PAGES[0]:
    opened = s.open_works()
    mine_sorted = sorted(mine, key=lambda w: (w["due_date"] or "9999", -work_amount(s, w["work_id"])[1]))
    st.markdown(f"**{role}** · {today.month}월 {today.day}일({'월화수목금토일'[today.weekday()]})")
    st.markdown(f"### 오늘 할 일 {len(mine_sorted)}건")
    if not mine_sorted:
        st.success(f"{role}이(가) 처리할 일이 없습니다. 다른 부서 작업은 아래 '전체 현황 자세히'에서 볼 수 있습니다.")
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
        with st.container(border=True):
            c1, c2 = st.columns([6, 1], vertical_alignment="center")
            c1.markdown(f'{ui.due_chip(w["due_date"], today)} <span class="w-title">{ui.esc(ui.headline(w))}</span> <span class="w-small">{wid_}</span>'
                        f'<div class="w-sub">할 일: {ui.esc(ui.todo(w))} · {ui.man(amt_)} ({n_}건){ai_part}</div>',
                        unsafe_allow_html=True)
            if c2.button("열기", key=f"open-{wid_}", width="stretch"):
                go(PAGES[1], work=wid_)

    jun = {r["status"]: (r["n"], r["amt"]) for r in s.q(
        "SELECT status, COUNT(*) n, SUM(amount) amt FROM claim WHERE period_ym='2026-06' GROUP BY status")}
    overdue = [w for w in opened if w["status"] == WorkStatus.기한경과]
    stats = [("승인 대기", ClaimStatus.승인대기), ("소명 대기", ClaimStatus.소명대기), ("지급 예정", ClaimStatus.지급예정)]
    cols = st.columns(4)
    for c, (label, stt) in zip(cols, stats):
        n_, amt_ = jun.get(stt.value, (0, 0))
        c.markdown(ui.stat(label, f"{n_}건", ui.man(amt_) if n_ else "없음"), unsafe_allow_html=True)
    cols[3].markdown(ui.stat("기한 지남", f"{len(overdue)}건", "문제 없음" if not overdue else "상위자에게 올라감",
                             "ok" if not overdue else "bad"), unsafe_allow_html=True)

    with st.expander("전체 현황 자세히 (상태별 건수, 모든 부서 작업, 이력 수)"):
        st.markdown("**6월 장려금 40건 — 지금 어디에 있나**")
        order = [ClaimStatus.승인대기, ClaimStatus.소명대기, ClaimStatus.채권협의대기, ClaimStatus.조건이행대기,
                 ClaimStatus.지급예정, ClaimStatus.지급완료, ClaimStatus.지급실패, ClaimStatus.반려]
        cols = st.columns(len(order))
        for c, stt in zip(cols, order):
            n_, amt_ = jun.get(stt.value, (0, 0))
            c.metric(stt.value, f"{n_}건")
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
            rows.append({"작업": w["work_id"], "제목": ui.readable(w["title"]), "담당": w["assignee"], "금액": ui.man(amt_), "_amt": amt_,
                         "기한": w["due_date"], "D-day": dday(w["due_date"], today), "상태": w["status"],
                         "추천": ((("규칙 " if r["source"] == "시스템 규칙" else "AI ") + r["recommendation"]) if r else ""),
                         "AI 신뢰도": ("-" if r["source"] == "시스템 규칙" else f"사실 {r['fact_conf']} · 권고 {r['rec_conf']}") if r else ""})
        rows.sort(key=lambda x: (x["기한"] or "9999", -x["_amt"]))
        if rows:
            st.dataframe(pd.DataFrame(rows).drop(columns="_amt"), hide_index=True, width="stretch")
            pick = st.selectbox("작업 열기", [r["작업"] for r in rows],
                                format_func=lambda x: next(f"{r['작업']} · {r['제목']}" for r in rows if r["작업"] == x))
            if st.button("열기 →"):
                go(PAGES[1], work=pick)

# ------------------------------------------------------------------ ② 결재·작업 (시안 2)
elif page == PAGES[1]:
    works = s.q("SELECT * FROM work_item ORDER BY CASE WHEN status IN ('열림','검토중','기한경과') THEN 0 ELSE 1 END, work_id")
    ids = [w["work_id"] for w in works]
    if not ids:
        st.info("작업이 없습니다.")
        st.stop()
    if st.session_state.get("work") not in ids:
        st.session_state.work = ids[0]
    top = st.columns([1, 4], vertical_alignment="center")
    if top[0].button("← 할 일 목록"):
        go(PAGES[0])
    wid = top[1].selectbox("작업", ids, key="work", label_visibility="collapsed",
                           format_func=lambda x: next(f"{ui.name(w)} [{w['status']}]" for w in works if w["work_id"] == x))
    w = s.work(wid)
    d = json.loads(w["detail"])
    kind = WorkKind(w["kind"])
    is_open = WorkStatus(w["status"]) in OPEN_WORK
    n, amt = work_amount(s, wid)
    lines = s.q("SELECT l.*, c.agency_id, c.amount, c.status cstatus, c.period_ym FROM work_claim l "
                "JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=? ORDER BY l.rebate_id", (wid,))
    evals = {l["rebate_id"]: s.claim_eval(l["rebate_id"], l["run_id"]) for l in lines}

    if d.get("이해충돌") and is_open:  # 사후검토: 상신 부서가 1~5월 전결 부서라는 표시 (G36 보완책 ④)
        st.markdown(f'{ui.chip(config.POST_CONFLICT, "red")}<span class="w-small"> {ui.esc(d["이해충돌"])}</span>',
                    unsafe_allow_html=True)
    st.markdown(f'<div class="w-small">{wid} · 담당: {w["assignee"]} '
                f'{ui.due_chip(w["due_date"], today, is_open)}</div>', unsafe_allow_html=True)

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
        st.markdown(f'<div class="w-flow">결재선: {" → ".join(ui.esc(x) for x in steps)}</div>', unsafe_allow_html=True)

    # ---------- 결정 상자: 질문 + 결과 + AI 추천(원본 브리핑) + 사람 의견 + 결정
    q, consequence = ui.question(w, n, amt)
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
    # 대리점 상호 (화면 표시용, 정정 반영한 현재 값). AI에는 보내지 않는다(G35)
    ag_names = {}
    for a_ in sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a: a.valid_from):
        if a_.valid_from <= today:
            ag_names[a_.agency_id] = a_.name
    if final.get("decision"):
        rec_name = "AI 최종 추천"
    with st.container(border=True):
        # 결정하면 어떻게 되는지는 열린 작업이면 선택지 바로 아래에서 보여 준다
        st.markdown(f'<div class="w-q">{ui.esc(q)}</div>' + ("" if is_open else f'<div class="w-sub">{ui.esc(consequence)}</div>'),
                    unsafe_allow_html=True)
        if j:
            if brief:
                bullets = [brief.get("요약", "")] + list(brief.get("규칙상 사실", [])) + list(brief.get("참고 신호", []))
            else:
                bullets = [x.strip() for x in j["summary"].rstrip(".").split(";") if x.strip()]
            bullets += [(f"필요 자료: {x}" if kind == WorkKind.승인 else f"확인할 점: {x}")  # 승인 건은 AI 상자 이름과 겹치지 않게
                        for x in j.get("missing_info", [])]
        if final.get("decision"):
            st.markdown(ui.final_html(final, pt_row["model"], ag_names), unsafe_allow_html=True)
        if j and kind == WorkKind.승인:
            # 담당자에게는 '어떤 상황이라 이 추천인지'만. 규칙 문장 전체는 아래 접기에
            rec = j["recommendation"]
            marked = set(ui.risk_lines(facts, risk)) if risk else set()  # 상신 단계에서 직접 판단 사유가 되는 줄
            st.markdown(
                f'<div class="w-ai" style="border-left:4px solid #8a8a85"><b>시스템 규칙 추천: {ui.esc(rec)}</b>'
                f'<ul>{"".join(f"<li>{ui.esc(x)}" + (" <span class=w-small>· 영업임원 확인 사유</span>" if stage == "상신" and x in marked else "") + "</li>" for x in ui.rule_situation(facts))}</ul>'
                f'<div class="w-small" style="margin-top:4px">{ui.esc(ui.rule_why(facts, rec))}</div></div>',
                unsafe_allow_html=True)
            # '선택지별 결과'는 화면에서 뺐다(추천 이유 한 줄과 결재 흐름으로 충분)
            with st.expander("규칙 판단 근거"):
                st.markdown("\n".join(f"- {b}" for b in bullets if b))
                if brief:
                    if brief.get("왜 왔는지"):
                        st.markdown(f"**왜 왔는지** — {brief['왜 왔는지']}")
                    if brief.get("연결 경로"):
                        st.markdown("**연결 경로**\n" + "\n".join(f"- {x}" for x in brief["연결 경로"]))
                if j.get("counter"):
                    st.markdown("**반대 해석**\n" + "\n".join(f"- {t}" for t in j["counter"]))
                if j.get("limits"):
                    st.markdown("**자료 한계**\n" + "\n".join(f"- {t}" for t in j["limits"]))
                st.caption(f"근거 규칙 {', '.join(j['rules'])} · 기록 {r['ai_id']}")
            st.markdown(ui.points_html(pt_row, ag_names, final), unsafe_allow_html=True)
            # ⑪ 관계 위험의 상대 대리점이 다른 결재에 있으면 그 결재와 상태를 안내 (처리가 엇갈리지 않게)
            pt_items = json.loads(pt_row["findings_json"]) if pt_row and pt_row["status"] in ("AI", "저장한 답") else []
            pt_hist = json.loads(pt_row["facts_json"]) if pt_row else {}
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
                    same_ = "·".join({"대표자": "대표자 이름"}.get(x, x) for x in pair.get("같은 항목", [])) or "식별정보 1개"
                    same_ += "이" if (ord(same_[-1]) - 0xAC00) % 28 else "가"  # 받침 있으면 '이' (대표자 이름이 / 주소가)
                    st_word = {"채권협의대기": "채권 협의 대기", "승인대기": "결재 대기", "소명대기": "소명 대기",
                               "지급예정": "지급 예정", "조건이행대기": "조건 확인 대기"}.get(oc["status"], oc["status"])
                    other_nm = ag_names.get(other, other)
                    st.markdown(
                        '<div class="w-ai" style="border-left:4px solid #8a6fdf;padding:8px 12px;margin-bottom:6px">'
                        f'<div><b>🔗 {ui.esc(same_)} 같은 대리점 · 다른 결재</b></div>'
                        f'<div style="margin:4px 0">{ui.who(f_["agency"], ag_names)} <span class="w-small">(이 결재)</span>'
                        f' &nbsp;↔&nbsp; {ui.who(other, ag_names)}</div>'
                        f'<div class="w-small">{ui.esc(other_nm)}은(는) <b>{ui.esc(ui.readable(o["title"]))}</b>에 있습니다'
                        f' <span style="color:#9a9a95">{ui.esc(o["work_id"])}</span></div>'
                        f'<div style="margin-top:4px">결재 {ui.chip(state, "yel" if state == "결재 전" else "gry")}'
                        f'장려금 {ui.chip(st_word, "gry")}</div>'
                        '<div class="w-small" style="margin-top:4px">두 곳을 같은 기준으로 처리할지 함께 보세요. '
                        '결정은 결재마다 따로 합니다.</div></div>',
                        unsafe_allow_html=True)
                    if st.button(f"{other_nm} 결재 열기 →", key=f"pair-{wid}-{other}"):
                        go(PAGES[1], work=o["work_id"])
        elif j and j.get("report"):  # C4 사후검토: AI 사후검토 보고서 (원본, 수정 불가)
            rep = j["report"]
            st.markdown(
                f'<div class="w-ai"><b>AI 추천: {ui.esc(j["recommendation"])}</b> '
                f'{ui.chip("사실 정확도 " + r["fact_conf"], ui.conf_color(r["fact_conf"]))}'
                f'{ui.chip("권고 확신 " + r["rec_conf"], ui.conf_color(r["rec_conf"]))}'
                f'{ui.chip("검증 " + r["verdict"], "grn" if r["verdict"] == "통과" else "yel" if r["verdict"] == "사람 확인" else "red")}'
                f'<div style="margin-top:4px">{ui.esc(rep.get("요약", ""))}</div>'
                f'<ul>{"".join(f"<li>{ui.esc(x)}</li>" for x in rep.get("원인 분석", []))}</ul>'
                f'<div class="w-small">관계 확인: {ui.esc(" / ".join(rep.get("관계 확인", [])))}</div></div>',
                unsafe_allow_html=True)
            with st.expander(f"AI 사후검토 보고서 전체 (검증 {sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} 통과)"):
                for k in ("고정 문구", "건별·월별", "경위", "재발 방지", "권고"):
                    val = rep.get(k)
                    if val:
                        st.markdown(f"**{k}**\n" + ("\n".join(f"- {x}" for x in val) if isinstance(val, list) else val))
                if j.get("counter"):
                    st.markdown("**반대 해석**\n" + "\n".join(f"- {t}" for t in j["counter"]))
                if j.get("limits"):
                    st.markdown("**자료 한계**\n" + "\n".join(f"- {t}" for t in j["limits"]))
                st.markdown("**검증 결과**")
                for c in v["checks"]:
                    st.markdown(ui.check_line(c))
                st.caption(f"근거 규칙 {', '.join(j['rules'])} · 출처 {r['source']} · AI 기록 {r['ai_id']} · 원본은 고칠 수 없고 의견은 따로 붙습니다")
            st.download_button("사후검토 보고서 내려받기 (.md)", report.post_review_report(s, wid),
                               file_name=f"사후검토보고서_{wid}_{today:%Y%m%d}.md", mime="text/markdown", key=f"prr-{wid}")
        elif j:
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

        if d.get("불인정"):  # G40: 소명 불인정 결과·사유 (결재권자가 보고 다시 정함)
            st.markdown('<div class="w-ai" style="border-left:4px solid #c0392b"><b>소명 불인정으로 돌아온 건</b><ul>'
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
            st.markdown(f'<div class="w-ai" style="border-left:4px solid #8a8a85"><b>영업지원팀 상신 의견</b> {op_chip}'
                        f'<span class="w-small"> {ui.esc(d.get("상신일", ""))}</span>'
                        f'<div>{ui.esc(sub["판단"]) or empty}</div></div>',
                        unsafe_allow_html=True)

        if d.get("단계") == "보류" and d.get("보류"):  # C18·G41: 보류 내용과 원본 대응
            h = d["보류"]
            st.markdown(f'<div class="w-ai" style="border-left:4px solid #d4a017"><b>결재 보류</b> '
                        f'{ui.chip("원본: " + h.get("원본 대응", ""), "gry")}'
                        f'<div>사유: {ui.esc(h.get("사유") or "")}</div><div>확인할 내용: {ui.esc(h.get("확인할 내용", ""))}</div>'
                        f'<div class="w-small">{ui.esc(h.get("결정자", ""))} · {ui.esc(h.get("날짜", ""))} · 소명 {ui.esc(", ".join(h.get("소명", [])))}</div></div>',
                        unsafe_allow_html=True)
        if is_open and not allowed_decisions(w):  # 사후검토·보류: 회신을 기다리는 단계
            st.info("지금은 결정할 단계가 아닙니다. " + ("소명 회신이 끝나면 같은 결재자에게 다시 돌아옵니다." if stage == "보류"
                                                    else "관계 확인 회신이 오면 영업임원 결정 단계로 넘어갑니다."))
        elif is_open:
            st.markdown('<div style="height:2.5rem"></div>', unsafe_allow_html=True)  # 위 상자들과 결정 입력 사이 여백 (모든 작업 같게)
            if role != w["assignee"]:
                st.warning(f"이 작업의 담당은 **{w['assignee']}**입니다. 지금 사용자 {role}이(가) 결정하면 시스템이 권한 검사로 거부합니다. "
                           "왼쪽에서 사용자를 바꾸세요.")
            choices = [x.value for x in allowed_decisions(w)]
            if kind == WorkKind.소명요청 and ui.run_line(d, today):
                st.caption(ui.run_line(d, today))
            if kind == WorkKind.소명요청 and not ui.replied(d):
                st.caption("회신이 오기 전에도 '추가자료 요청' 등 결정은 할 수 있지만, 보통은 회신을 받은 뒤 결정합니다.")

            opinion = ""  # 동의/수정/반대 의견은 11/22에 없앰. 칸은 비워 보낸다(이전 사건과 구분용)
            if stage == "상신" and risk:  # 11/23: 직접 판단 필수(G32) 폐지 — 위험 조건은 안내만, 영업임원 화면에 그대로 전달
                quoted = ", ".join(f"‘{ui.esc(x)}’" for x in ui.risk_lines(facts, risk))
                st.markdown(f"**영업임원이 특히 볼 점** — 규칙 추천의 {quoted}. "
                            "<span class='w-small'>의견은 선택입니다</span>", unsafe_allow_html=True)
            checked = []
            if stage in ("승인", "결정") and d.get("사실 확인"):
                st.markdown("**결정 전 핵심 사실 확인** <span class='w-small'>(모두 체크해야 제출됩니다)</span>",
                            unsafe_allow_html=True)
                for f in d["사실 확인"]:
                    if st.checkbox(f["text"], key=f"chk-{wid}-{f['id']}"):
                        checked.append(f["id"])

            # 11/23 G46: AI 최종 추천으로 결정·건별 처리를 미리 채운다 (사람이 바꿀 수 있고, 바꾸면 사유)
            f_items = final.get("items", []) if final else []
            want3 = [i["rebate_id"] for i in f_items if i["stage"] == 3 and i.get("rebate_id")]
            want2 = {i["rebate_id"]: i["condition"] for i in f_items if i["stage"] == 2 and i.get("rebate_id")}
            want1 = [i for i in f_items if i["stage"] == 1]
            f_dec = ("상신" if stage == "상신" else final.get("decision")) if final.get("decision") else None
            f_idx = next((k for k, c in enumerate(choices) if f_dec and ui.key(c) == ui.key(f_dec)), None)
            decision = st.radio("결정", choices, index=f_idx, horizontal=True, key=f"dec-{wid}")
            st.caption(consequence)
            if kind == WorkKind.승인 and "보류" in choices:  # C18 구분 기준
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
            if kind in (WorkKind.승인, WorkKind.채권협의) and decision and decision not in ("반려", "보류"):
                with st.expander("건별로 다르게 처리 (보류·조건·반려) — 고르지 않은 건은 모두 통과"
                                 + (" · AI 추천으로 미리 채움" if (want3 or want2) else ""), expanded=bool(want3 or want2)):
                    no_hold = {r for r, x in d.get("불인정", {}).items() if x.get("정보변경")}  # G40: 재소명 불가
                    opts = [c for c in claim_ids if c not in no_hold]
                    hold = st.multiselect("보류할 건 (소명 요청이 생김)", opts, default=[c for c in want3 if c in opts],
                                          format_func=lambda x: rid_label.get(x, x), key=f"hold-{wid}")
                    if kind == WorkKind.승인 and stage != "상신" and decision != "상신":
                        for rid_, cond_ in want2.items():
                            if rid_ in claim_ids and rid_ not in hold and st.checkbox(
                                    f"{rid_label.get(rid_, rid_)} — 건별 조건: {cond_} (승인하되 이 조건 확인 뒤 지급)", value=True,
                                    key=f"icond-{wid}-{rid_}"):
                                item_cond[rid_] = cond_
                    if kind == WorkKind.승인:
                        reject = st.multiselect("반려할 건", claim_ids, format_func=lambda x: rid_label.get(x, x), key=f"rej-{wid}")
            ack = True
            if want1 and decision and decision not in ("반려", "보류"):
                ack = st.checkbox(f"AI 확인 표시 {len(want1)}건을 확인했습니다 ("
                                  + ", ".join(f"{i['agency']} {i.get('kind') or ''}" for i in want1) + ")", key=f"ack-{wid}")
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
            if stage == "상신" and decision == "상신":
                label = "덧붙일 의견 (선택)"
                draft = final.get("why", "") if final else ""  # ⑬ AI 초안 (고치거나 지워도 됨, 영업임원 화면에 그대로/수정 표시)
                if draft:
                    label = "덧붙일 의견 (선택 — AI 초안을 채워 두었습니다)"
                note = st.text_area(label, value=draft, key=f"note-{wid}", height=90,
                                    placeholder="여기 적은 판단은 영업임원 화면에 '영업지원팀 상신 의견'으로 따로 보입니다.")
                st.caption(f"{len(note.strip())}자")
            else:
                label = "사유 (필수" + (f" — {rec_name}과 다르게 골랐습니다" if differs else "") + ")" if need_note else "사유 (선택)"
                note = st.text_input(label, key=f"note-{wid}", placeholder=f"{rec_name}과 다르게 고르거나 보류·반려·인정할 때는 필수")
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
                why_blocked.append("AI 확인 표시 건을 확인하세요")
            if stage in ("승인", "결정") and d.get("사실 확인") and len(checked) < len(d["사실 확인"]):
                why_blocked.append(f"핵심 사실 {len(d['사실 확인']) - len(checked)}개를 더 확인하세요")
            if decision and ui.key(decision) == "조건부승인" and not condition:
                why_blocked.append("조건을 고르세요")
            if decision == "보류" and not check.strip():
                why_blocked.append("확인할 내용을 적으세요")
            if why_blocked and decision:
                st.caption(" · ".join(why_blocked))
            if st.button("결정 제출", type="primary", disabled=bool(why_blocked), key=f"go-{wid}"):
                items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
                if items and decision != "반려":
                    items += ";*=통과"
                do_submit(EventType.작업결정,
                          {"work_id": wid, "decision": decision, "decided_by": role, "items": items,
                           "condition": condition, "note": note, "extend_to": extend.isoformat() if extend else "",
                           "opinion": opinion or "", "checked": ";".join(checked), "form": "c19", "check": check,
                           "item_conditions": ";".join(f"{k}={v}" for k, v in item_cond.items()),
                           "draft": draft if stage == "상신" and decision == "상신" else ""},
                          f"work_item#{wid}", f"{wid} {decision} ({role}, 화면)")
        elif w["decision"]:
            st.success(f"결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}"
                       + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))
        else:
            st.info(f"닫힌 작업입니다 ({w['status']}).")

    # ---------- 근거: 질문·정정·상계는 상자로, 그 밖에는 건별 목록만(접힘). 숫자 요약은 맨 위 결정 상자에 있다
    listed_above = False
    corrections = [a for a in s.processor.corrections if a.event_id in set(d.get("correction_events") or [])]
    if d.get("reason"):
        st.caption(f"사유: {d['reason']}")
    with st.container(border=bool(d.get("questions") or corrections or "offset" in d)):
        if d.get("questions"):  # G39 그룹 합본 소명: 질문마다 답함/미답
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
            st.download_button("소명 요청서 내려받기 (대리점 발송용 .md)", report.inquiry_letter(s, wid),
                               file_name=f"소명요청서_{wid}_{today:%Y%m%d}.md", mime="text/markdown", key=f"letter-{wid}")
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
                st.caption(f"{a.agency_id} · 변경 {ev_row['occurred_at'] if ev_row else '-'} · 적용 {a.valid_from}")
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
    if d.get("replies"):
        with st.expander(f"대리점 회신 원문과 증빙 파일 ({len(d['replies'])}건)", expanded=kind == WorkKind.소명요청):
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
elif page == PAGES[2]:
    st.markdown(ui.head("무엇이 들어왔나요?",
                        "모든 입력은 사건으로 기록됩니다. 발생일·접수일·적용일이 남고, 처리기가 거부하면 아무것도 기록하지 않습니다."),
                unsafe_allow_html=True)
    iqs = [w for w in s.open_works() if w["kind"] == WorkKind.소명요청]
    ready = s.q("SELECT rebate_id, agency_id, amount FROM claim WHERE status='지급예정' ORDER BY rebate_id")
    t1, t2, t3 = st.tabs(["대리점 정보 변경", f"소명 회신 접수 ({len(iqs)})", f"은행 이체 결과 ({len(ready)})"])
    with t1:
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
            st.markdown(f'<div class="w-q">대리점 정보가 바뀌었나요? {ui.chip("모의", "yel")}</div>'
                        '<div class="w-sub">원본에는 변경 이력이 없어 여기서 넣는 변경은 모의 입력으로 기록됩니다. '
                        '정정은 덮어쓰지 않고 새 버전으로 쌓이며, 변경으로 관련자 그룹에서 빠지게 되면 확인 전까지 그룹을 유지하고 '
                        '보류 + 소명 요청이 생깁니다(R9).</div>', unsafe_allow_html=True)
            c = st.columns(2)
            aid = c[0].selectbox("대리점", agencies, index=agencies.index("D-037"),
                                 format_func=lambda x: f"{x} {original[x].name}")
            # 항목은 st.form 밖에 둔다: 안에 두면 접수 전까지 화면이 항목 변경을 몰라 앞 항목의 값이 남는다
            field = c[1].selectbox("바꿀 항목", list(names), format_func=names.get)
            fixes = [a for a in s.processor.corrections if a.agency_id == aid]
            cur = sorted([original[aid], *fixes], key=lambda a: a.valid_from)[-1]  # 적용일이 같으면 나중 정정 (판정과 같게)
            st.markdown(f'<div class="w-ai">현재 {names[field]} <b>{ui.esc(getattr(cur, field))}</b>'
                        f'<div class="w-small">현재 적용 버전: {cur.valid_from}</div></div>', unsafe_allow_html=True)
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
                value = st.text_input("새 값", value=fill_value, key=f"fix-value-{k_}")
                c = st.columns(2)
                occurred = c[0].date_input("발생일 (실제로 바뀐 날)", value=mock.occurred_at if mock else date(2026, 6, 15),
                                           max_value=today, key=f"fix-occurred-{k_}")
                effective = c[1].date_input("적용일 (판정에 반영할 날)", value=effective_default,
                                            key=f"fix-effective-{k_}")
                reason = st.text_input("사유", value=mock.reason if mock else "", key=f"fix-reason-{k_}")
                if st.form_submit_button("정정 접수", type="primary"):
                    if not reason.strip():
                        st.error("사유를 적어 주세요. 접수하지 않았습니다.")
                    elif mock and value.strip() != fill_value and reason.strip() == mock.reason.strip():
                        st.error("새 값을 고쳤으니 사유도 고쳐 주세요. 접수하지 않았습니다.")
                    else:
                        do_submit(EventType.마스터정정, {"agency_id": aid, cols_of[field]: value}, f"m_agency_cv.csv#{aid}",
                                  reason, occurred=occurred, effective=effective)
    with t2:
        with st.container(border=True):
            st.markdown(ui.head("대리점 소명 회신을 받았나요?",
                                "회신을 넣으면 AI가 1차 분류(인정·추가자료 요청)하고 검증한 뒤, 영업지원팀 검토로 넘어갑니다(검토 기한 2영업일)."),
                        unsafe_allow_html=True)
            if not iqs:
                st.info("지금 열린 소명 요청이 없습니다. 소명 요청은 대리점 정보 변경(R9)이나 결재에서 건별 보류를 고를 때 생깁니다.")
            else:
                iq = st.selectbox("어느 소명 요청의 회신인가요?", [w["work_id"] for w in iqs],
                                  format_func=lambda x: next(f"{ui.name(w)} · 기한 {w['due_date']}"
                                                             for w in iqs if w["work_id"] == x))
                w_iq = s.work(iq)
                d_iq = json.loads(w_iq["detail"])
                st.markdown(f'{ui.due_chip(w_iq["due_date"], today)} {ui.status_chip(w_iq["status"])} '
                            f'<span class="w-sub">{ui.esc(d_iq.get("reason", ""))}</span>', unsafe_allow_html=True)
                if ui.run_line(d_iq, today):
                    st.caption(ui.run_line(d_iq, today))
                with st.form(f"reply-{iq}", border=False):
                    inputs = {}
                    qs_ = d_iq.get("questions", [])
                    if qs_:
                        st.caption("질문마다 대리점 답과 증빙을 넣으세요. 파일을 올리면 AI가 내용을 정정 값과 맞춰 봅니다"
                                   f"(PDF·PNG·JPG·TXT, 한 파일 {attachments.MAX_BYTES // 1024 // 1024}MB). "
                                   "비워 두면 '미답'으로 남습니다(G39).")
                    for q in qs_:
                        demo = "거래 은행 변경. 동일 대표가 운영하는 별도 법인" if q["trigger"] and q["type"] == "정보변경" else ""
                        st.markdown(f'{ui.chip(q["status"], "grn" if q["status"] == "답함" else "yel")}'
                                    f'{ui.chip("결정 항목", "gry") if q["trigger"] else ""}<b>{q["id"]}</b> {ui.esc(q["text"])}'
                                    f'<div class="w-small">제출 가능한 자료: {ui.esc(", ".join(q["evidence"]))}</div>',
                                    unsafe_allow_html=True)
                        c1, c2 = st.columns([3, 2])
                        t_ = c1.text_input("답", value=demo, key=f"a-{iq}-{q['id']}", label_visibility="collapsed",
                                           placeholder="대리점 답 (없으면 비움)")
                        f_ = c2.text_input("증빙", key=f"f-{iq}-{q['id']}", label_visibility="collapsed",
                                           placeholder="파일 없이 이름만 적을 증빙 (';'로 구분)")
                        up_ = st.file_uploader(f"{q['id']} 증빙 파일", type=sorted(x.lstrip(".") for x in attachments.ALLOWED),
                                               accept_multiple_files=True, key=f"u-{iq}-{q['id']}",
                                               label_visibility="collapsed")
                        inputs[q["id"]] = (t_, f_, up_ or [])
                    if not qs_:
                        text = st.text_area("회신 내용", value="거래 은행 변경. 동일 대표가 운영하는 별도 법인", height=80)
                        attach = st.text_input("첨부 증빙 (파일 이름, 여러 개면 ';'로 구분, 없으면 비움)")
                    if st.form_submit_button("회신 접수", type="primary"):
                        try:
                            answers = {}
                            for qid, (t_, f_, up_) in inputs.items():
                                files = [x.strip() for x in f_.split(";") if x.strip()]
                                files += [attachments.save(u.name, u.getvalue()) for u in up_]  # 내용 해시로 보관, 읽기 전용
                                if t_.strip() or files:
                                    answers[qid] = {"text": t_.strip(), "files": files}
                        except ValueError as e:
                            st.error(f"첨부 파일을 받을 수 없습니다: {e}")
                        else:
                            payload = ({"work_id": iq, "answers": json.dumps(answers, ensure_ascii=False)} if qs_
                                       else {"work_id": iq, "text": text, "attachments": attach})
                            do_submit(EventType.소명회신, payload, f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면)")
        closed = s.q("SELECT * FROM work_item WHERE kind='소명요청' AND status NOT IN ('열림','검토중','기한경과') ORDER BY work_id")
        with st.expander(f"끝난 소명 {len(closed)}건"):
            if closed:
                st.dataframe(pd.DataFrame([{"작업": x["work_id"], "제목": ui.readable(x["title"]), "결정": x["decision"] or x["status"],
                                            "결정자": x["decided_by"] or "", "사유": x["note"] or ""} for x in closed]),
                             hide_index=True, width="stretch")
            else:
                st.caption("아직 없습니다.")
    with t3:
        with st.container(border=True):
            st.markdown(ui.head("은행 이체 결과가 왔나요? (회계팀)",
                                "성공이면 지급완료, 실패면 지급실패로 바뀌고 이력에 남습니다. 지급예정인 건만 넣을 수 있습니다."),
                        unsafe_allow_html=True)
            if not ready:
                st.info("지급예정인 장려금이 없습니다. 결재가 끝나고 남은 작업(채권 협의·소명·조건)이 없어야 지급예정이 됩니다.")
            else:
                st.markdown(ui.chip(f"지급예정 {len(ready)}건 · {ui.man(sum(r['amount'] for r in ready))}", "grn"),
                            unsafe_allow_html=True)
                with st.form("bank", border=False):
                    pick = st.multiselect("이체 결과를 넣을 건", [r["rebate_id"] for r in ready],
                                          format_func=lambda x: next(f"{r['rebate_id']} · {r['agency_id']} · {ui.won(r['amount'])}"
                                                                     for r in ready if r["rebate_id"] == x))
                    result = st.radio("은행 회신", ["성공", "실패"], horizontal=True)
                    if st.form_submit_button("회신 입력", type="primary"):
                        do_submit(EventType.은행회신, {"rebate_ids": ";".join(pick), "result": result},
                                  f"sales_rebate_payment_cv.csv#{';'.join(pick)}", f"은행 회신 {result} (모의, 화면)")

# ------------------------------------------------------------------ ④ 장려금 조회
elif page == PAGES[3]:
    ids = [r["rebate_id"] for r in s.q("SELECT rebate_id FROM claim WHERE period_ym='2026-06' ORDER BY rebate_id")]
    c_all = {r["rebate_id"]: r for r in s.q("SELECT * FROM claim WHERE period_ym='2026-06'")}
    rid = st.selectbox("장려금 (6월)", ids, index=ids.index("RB-00180"),
                       format_func=lambda x: f"{x} · {c_all[x]['agency_id']} · {ui.won(c_all[x]['amount'])} · {c_all[x]['status']}")
    c_ = s.claim(rid)
    e = s.claim_eval(rid)
    with st.container(border=True):
        st.markdown(f'<div class="w-q">{rid} · {c_["agency_id"]} · {ui.won(c_["amount"])} {ui.status_chip(c_["status"])}</div>'
                    f'<div class="w-sub">이 건은 지금 <b>{ui.esc(c_["status"])}</b> — '
                    f'{ui.esc(ui.STATUS_WHY.get(c_["status"], ""))}.</div>', unsafe_allow_html=True)
        cols = st.columns(4)
        cols[0].markdown(ui.stat("관련자 그룹", e["group_id"] or "없음", e["group_members"]), unsafe_allow_html=True)
        cols[1].markdown(ui.stat("그룹 월 합산", ui.man(e["group_sum"]), ui.won(e["group_sum"])), unsafe_allow_html=True)
        cols[2].markdown(ui.stat("필요 승인권자", e["required_approver"],
                                 "200만원 초과" if e["required_approver"] == config.TEAM_SALES_EXEC else "200만원 이하"),
                         unsafe_allow_html=True)
        od = e["overdue_ar"]
        cols[3].markdown(ui.stat("90일 초과 연체(그룹)", ui.man(od) if od else "없음", "채권 협의 필요" if od else "",
                                 "bad" if od else "ok"), unsafe_allow_html=True)
        flag_list = [f for f in (e["flags"] or "").split(", ") if f]
        st.markdown("판정 표시: " + (" ".join(ui.chip(ui.FLAG_WORDS.get(f, f), "yel") for f in flag_list)
                                    if flag_list else ui.chip("정상", "grn")), unsafe_allow_html=True)

    works = s.q("SELECT w.work_id, w.kind, w.title, w.status, w.due_date, l.result FROM work_claim l "
                "JOIN work_item w ON w.work_id=l.work_id WHERE l.rebate_id=? ORDER BY w.work_id", (rid,))
    st.markdown(f"**이 건이 걸린 작업 {len(works)}건**")
    for x in works:
        is_open_ = WorkStatus(x["status"]) in OPEN_WORK
        c1, c2 = st.columns([6, 1], vertical_alignment="center")
        c1.markdown(f'{ui.due_chip(x["due_date"], today, is_open_)} {ui.status_chip(x["status"]) if not is_open_ else ""}'
                    f'<b>{ui.esc(ui.readable(x["title"]))}</b> <span class="w-small">{x["work_id"]}</span>'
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
    st.markdown(ui.head("누가, 언제, 무엇을 했나",
                        "모든 상태 변화가 한 줄씩 남습니다. 추가만 가능하고 수정·삭제는 DB가 막습니다."), unsafe_allow_html=True)
    actors = {r["actor_type"]: r["n"] for r in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
    cols = st.columns(4)
    cols[0].markdown(ui.stat("전체 이력", f"{sum(actors.values()):,}줄", "원본 적재 포함"), unsafe_allow_html=True)
    cols[1].markdown(ui.stat("사람", f"{actors.get('사람', 0)}줄", f"결정 {decisions}번"), unsafe_allow_html=True)
    cols[2].markdown(ui.stat("AI", f"{actors.get('AI', 0)}줄", "추천·검증만, 결정 없음"), unsafe_allow_html=True)
    cols[3].markdown(ui.stat("시스템", f"{actors.get('시스템', 0):,}줄", "판정·상태 변경·기한"), unsafe_allow_html=True)
    with st.container(border=True):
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

# ------------------------------------------------------------------ ⑥ 원천 데이터
elif page == PAGES[5]:
    st.markdown(ui.head("시스템은 무엇을 읽나",
                        "원본은 읽기만 합니다. 우리가 만든 모의 입력은 사건 파일로 따로 둡니다. DB는 원본 + 사건 목록에서 매번 다시 만듭니다(같은 입력 → 같은 결과)."),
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
    cols = st.columns(3)
    for c, (label, color, files) in zip(cols, groups):
        c.markdown(ui.stat(label, f"{len(files)}개 파일", f"{sum(f[1] for f in files):,}행" if files else "아직 없음"),
                   unsafe_allow_html=True)
    for label, color, files in groups:
        if not files:
            continue
        with st.container(border=True):
            st.markdown(ui.chip(label, color), unsafe_allow_html=True)
            for name, n_, what in files:
                st.markdown(f"**{what}** · {n_:,}행  \n<span class='w-small'>{ui.esc(name)}</span>", unsafe_allow_html=True)
    st.caption("원본·부서 주장·계산·가정·합성 구분은 docs/가정목록.md, 원본끼리 충돌(X1~X5)과 비경상 데이터(Y1~Y13)도 같은 문서에 있습니다.")
