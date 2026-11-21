"""W07 판매장려금 지급통제 — 최소 화면 (11/19 초안).

실행: streamlit run app.py
원칙: 화면은 판단하지 않는다. 사건을 넘기고(w07/session.py → 사건 처리기), 결과를 보여 줄 뿐이다.
     거부·권한 검사·재검사는 모두 처리기가 하고, 거부되면 아무것도 기록하지 않는다.
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import streamlit as st

from w07 import config, session
from w07.enums import OPEN_WORK, ClaimStatus, EventType, WorkKind, WorkStatus
from w07.loader import FILES, find_original_dir
from w07.workflow import add_bdays, allowed_decisions, final_approver

st.set_page_config(page_title="W07 장려금 지급통제", page_icon="🧾", layout="wide")

ROLES = ["영업지원팀", "영업임원", "채권관리팀", "회계팀", "내부통제담당"]
PAGES = ["① 상태판·예외 큐", "② 결재·작업", "③ 사건 입력", "④ 장려금 조회", "⑤ 이력", "⑥ 원천 데이터"]
SCENES = [
    ("—", ""),
    ("표지", "W07 관련 거래처·판매장려금 지급통제 — 정상은 빠르게, 예외는 정확하게"),
    ("S1-1 접수", "7/1 6월 장려금 40건 접수 → 규칙 판정으로 정상 19건 · 예외 18건 · G-01 영업임원 3건 · 채권 협의 21건으로 자동 분류"),
    ("S1-2 정상 일괄", "표시가 하나도 없는 정상 19건은 영업지원팀이 한 번에 승인 → 바로 지급예정"),
    ("S1-3 예외 결재", "G-01(대표자·주소·계좌 공유) 3건 합산 3,888,097원 > 200만원 → 영업지원팀이 검토·상신하고 영업임원이 승인 (원본 '영업지원팀 경유')"),
    ("S1-4 권한 분리", "영업지원팀은 한도 초과 건을 승인할 수 없고 상신만 가능. 권한 없는 결정은 시스템이 거부하고 아무것도 기록하지 않음"),
    ("S1-5 다른 부서", "90일 초과 연체 대리점 21건은 채권관리팀 일괄 협의 + 대리점별 상계 계산 (승인과 동시 진행)"),
    ("S1-6 지급", "남은 작업 0 + 현재 판정에 대한 승인 → 지급예정 → 회계팀 은행회신으로 지급완료"),
    ("S2-1 정정", "G-01 구성원 D-037이 정산계좌를 바꿈 → 일치 항목이 줄어도 R9가 변경 전 그룹을 유지하고 보류 + 소명 요청"),
    ("S2-2 소명", "대리점 회신 접수 → AI가 '추가자료 요청'을 추천 → 담당자가 판단(변경 사유 확인 = 합산 유지)"),
    ("S2-3 재판정", "판정을 다시 돌려 무엇이 바뀌었는지 이력으로 남김. 영업임원 결재는 그대로"),
    ("S3 기한", "아무도 처리하지 않으면? 기한이 지나면 기한경과 + 상위자 에스컬레이션, 지급은 계속 막힘"),
    ("마무리", "규칙은 시스템이, 1차 판단은 AI가, 최종 결정은 권한 있는 사람이 — 모든 과정은 이력으로"),
]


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
    st.session_state._goto = {"page": page, **state}
    st.rerun()


def do_submit(event_type: EventType, payload: dict, ref: str, reason: str, **kw) -> None:
    try:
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
    if qp.get("role") in ROLES:
        st.session_state.role = qp["role"]
    if qp.get("work"):
        st.session_state.work = qp["work"]
    if qp.get("scene") in dict(SCENES):
        st.session_state.scene = qp["scene"]
    st.session_state._qp_done = True

# ------------------------------------------------------------------ 사이드바
with st.sidebar:
    st.markdown("### 👤 접속 사용자")
    role = st.selectbox("역할", ROLES, key="role", label_visibility="collapsed")
    mine = [w for w in s.open_works() if w["assignee"] == role]
    st.caption(f"{role}의 할 일 **{len(mine)}건**")
    for w in mine[:6]:
        if st.button(f"{w['work_id']} · {w['title'][:22]}", key=f"mine-{w['work_id']}", width="stretch"):
            go(PAGES[1], work=w["work_id"])
    st.divider()
    page = st.radio("메뉴", PAGES, key="page")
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
    with st.expander("처음으로 (7/1)"):
        st.caption("시연 입력을 보관 폴더로 옮기고(지우지 않음) 원본 적재 직후로 돌아갑니다.")
        if st.button("초기화", width="stretch"):
            moved = session.reset()
            st.session_state.flash = ("ok", session.Effects("초기화"), "초기화" + (f" · 보관 {moved.name}" if moved else ""))
            st.rerun()
    st.divider()
    scene = st.selectbox("🎬 시연 장면 표시", [x[0] for x in SCENES], key="scene")

# ------------------------------------------------------------------ 머리
head = st.columns([3, 2])
with head[0]:
    st.title("W07 판매장려금 지급통제")
    st.caption("Corevia 대리점 판매장려금 · 기준일 2026-07-01 · 규칙은 시스템, 1차 판단은 AI, 최종 결정은 사람")
with head[1]:
    text = dict(SCENES)[scene]
    if text:
        st.info(f"**{scene}**  \n{text}")
show_flash()

# ------------------------------------------------------------------ ① 상태판·예외 큐
if page == PAGES[0]:
    jun = {r["status"]: (r["n"], r["amt"]) for r in s.q(
        "SELECT status, COUNT(*) n, SUM(amount) amt FROM claim WHERE period_ym='2026-06' GROUP BY status")}
    st.subheader("6월 장려금 40건 — 지금 어디에 있나")
    order = [ClaimStatus.승인대기, ClaimStatus.소명대기, ClaimStatus.채권협의대기, ClaimStatus.조건이행대기,
             ClaimStatus.지급예정, ClaimStatus.지급완료, ClaimStatus.지급실패, ClaimStatus.반려]
    cols = st.columns(len(order))
    for c, stt in zip(cols, order):
        n, amt = jun.get(stt.value, (0, 0))
        c.metric(stt.value, f"{n}건")
        c.caption(won(amt) if n else "　")
    opened = s.open_works()
    overdue = [w for w in opened if w["status"] == WorkStatus.기한경과]
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
    actors = {r["actor_type"]: r["n"] for r in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
    c = st.columns(5)
    c[0].metric("열린 작업", f"{len(opened)}건")
    c[1].metric(f"{role} 할 일", f"{len(mine)}건")
    c[2].metric("기한 지난 작업", f"{len(overdue)}건")
    c[3].metric("사람 결정", f"{decisions}번")
    c[3].caption("40건을 건별이 아니라 작업 단위로 결정")
    c[4].metric("이력", f"{sum(actors.values())}줄")
    c[4].caption(f"시스템 {actors.get('시스템', 0)} · AI {actors.get('AI', 0)} · 사람 {actors.get('사람', 0)}")

    st.subheader("예외 큐 — 열린 작업 (기한 빠른 순 → 금액 큰 순)")
    only_mine = st.toggle(f"{role} 할 일만 보기", value=False)
    rows = []
    for w in opened:
        if only_mine and w["assignee"] != role:
            continue
        n, amt = work_amount(s, w["work_id"])
        r = ai_of(s, w["work_id"])
        rows.append({"작업": w["work_id"], "종류": w["kind"], "제목": w["title"], "담당": w["assignee"],
                     "내 일": "★" if w["assignee"] == role else "", "건수": n, "금액": won(amt), "_amt": amt,
                     "기한": w["due_date"], "D-day": dday(w["due_date"], today), "상태": w["status"],
                     "AI 추천": r["recommendation"] if r else "",
                     "AI 신뢰도": f"사실 {r['fact_conf']} · 권고 {r['rec_conf']}" if r else ""})
    rows.sort(key=lambda x: (x["기한"] or "9999", -x["_amt"]))
    if rows:
        st.dataframe(pd.DataFrame(rows).drop(columns="_amt"), hide_index=True, width="stretch")
        pick = st.selectbox("작업 열기", [r["작업"] for r in rows],
                            format_func=lambda x: next(f"{r['작업']} · {r['제목']}" for r in rows if r["작업"] == x))
        if st.button("결재·작업 화면으로 →", type="primary"):
            go(PAGES[1], work=pick)
    else:
        st.success("열린 작업이 없습니다.")

# ------------------------------------------------------------------ ② 결재·작업
elif page == PAGES[1]:
    works = s.q("SELECT * FROM work_item ORDER BY CASE WHEN status IN ('열림','검토중','기한경과') THEN 0 ELSE 1 END, work_id")
    ids = [w["work_id"] for w in works]
    if not ids:
        st.info("작업이 없습니다.")
        st.stop()
    if st.session_state.get("work") not in ids:
        st.session_state.work = ids[0]
    wid = st.selectbox("작업", ids, key="work",
                       format_func=lambda x: next(f"{w['work_id']} · {w['title']} [{w['status']}]" for w in works if w["work_id"] == x))
    w = s.work(wid)
    d = json.loads(w["detail"])
    is_open = WorkStatus(w["status"]) in OPEN_WORK
    n, amt = work_amount(s, wid)

    st.subheader(f"{wid} · {w['title']}")
    c = st.columns(5)
    c[0].metric("종류", w["kind"])
    c[1].metric("담당(결재자)", w["assignee"])
    c[2].metric("상태", w["status"])
    c[3].metric("기한", w["due_date"] or "-")
    c[3].caption(dday(w["due_date"], today) if is_open else "닫힘")
    c[4].metric("연결 건", f"{n}건")
    c[4].caption(won(amt))
    if w["parent_work_id"]:
        st.caption(f"상위 작업: {w['parent_work_id']}")

    if w["kind"] == WorkKind.승인:
        two_step = final_approver(w) != config.TEAM_SALES_SUPPORT  # C12: 한도 초과 = 영업지원팀 상신 → 영업임원 승인
        st.markdown("**결재선**" + (" — 원본 '영업지원팀 승인 프로세스 경유' + '초과 시 영업임원 승인'" if two_step else ""))
        steps = st.columns(5 if two_step else 4)
        steps[0].container(border=True).markdown("**판정**  \n시스템 · 규칙 R1~R10  \n✅ 완료")
        r = ai_of(s, wid)
        steps[1].container(border=True).markdown(f"**1차 검토**  \nAI(가짜) + 검증  \n💬 {r['recommendation'] if r else '-'}"
                                                         + (f" · {r['verdict']}" if r else ""))
        done = "✅ " + (w["decision"] or w["status"])
        if two_step:
            at_submit = d.get("단계") == "상신"
            steps[2].container(border=True).markdown(
                f"**검토·상신**  \n{config.TEAM_SALES_SUPPORT}  \n"
                + ("⏳ 대기" if at_submit and is_open else f"✅ 상신 {d.get('상신일', '')}" if d.get("상신일") else done))
            steps[3].container(border=True).markdown(
                f"**승인**  \n{final_approver(w)}  \n"
                + ("· 상신 대기" if at_submit and is_open else "⏳ 대기" if is_open else done))
        else:
            steps[2].container(border=True).markdown(f"**결재(전결)**  \n{w['assignee']}  \n{'⏳ 대기' if is_open else done}")
        steps[-1].container(border=True).markdown("**지급**  \n회계팀 · 은행회신  \n(남은 작업 0 + 유효한 승인일 때)")

    lines = s.q("SELECT l.*, c.agency_id, c.amount, c.status cstatus, c.judged_run_id FROM work_claim l "
                "JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=? ORDER BY l.rebate_id", (wid,))
    rows = []
    for l in lines:
        e = s.claim_eval(l["rebate_id"], l["run_id"])
        rows.append({"장려금": l["rebate_id"], "대리점": l["agency_id"], "금액": won(l["amount"]), "그룹": e["group_id"] or "-",
                     "그룹 합산": won(e["group_sum"]), "필요 승인권자": e["required_approver"], "판정 표시": e["flags"] or "-",
                     "현재 상태": l["cstatus"], "건별 결과": l["result"] or ""})
    st.markdown("**연결 건**")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    left, right = st.columns([3, 2])
    with left:
        groups = sorted({r["그룹"] for r in rows} - {"-"})
        for gid in groups:
            period = s.claim(lines[0]["rebate_id"])["period_ym"]
            g = next((g for g in s.processor.result.groups_by_period.get(period, []) if g.group_id == gid), None)
            if g:
                with st.container(border=True):
                    st.markdown(f"**{gid} 연결 근거** ({period} 말일 기준 마스터, R1·R2)")
                    for lk in g.links:
                        if "R9" in " ".join(lk.matched):
                            st.markdown(f"- {lk.a} ↔ {lk.b}: 식별정보 변경으로 일치는 줄었지만 **소명 확인 전까지 연결 유지 (R9)**")
                        else:
                            st.markdown(f"- {lk.a} ↔ {lk.b}: {' + '.join(lk.matched)} 일치")
        if "offset" in d:
            st.markdown("**대리점별 상계 계산 (R7)**")
            st.dataframe(pd.DataFrame([{"대리점": k, **{kk: won(vv) for kk, vv in v.items()}} for k, v in d["offset"].items()]),
                         hide_index=True, width="stretch")
        extra = {k: v for k, v in d.items() if k not in ("offset", "건수", "합계", "묶음")}
        if extra:
            with st.expander("상세", expanded=bool(d.get("replies"))):
                for k, v in extra.items():
                    st.markdown(f"**{k}**")
                    st.write(v)
    with right:
        r = ai_of(s, wid)
        if r:
            j = json.loads(r["raw_json"])
            v = json.loads(r["verify_json"])
            badge = {"높음": "🟢", "중간": "🟡", "낮음": "🔴", "없음": "⚪"}
            with st.container(border=True):
                st.markdown(f"🤖 **AI 1차 검토** · {r['source']} · 추천만 하고 결정은 사람(M4)")
                st.markdown(f"추천: **{j['recommendation']}**")
                c1, c2, c3 = st.columns(3)
                c1.metric("검증", v["verdict"])
                c2.metric("사실 정확도", f"{badge.get(r['fact_conf'], '')} {r['fact_conf']}")
                c3.metric("권고 확신", f"{badge.get(r['rec_conf'], '')} {r['rec_conf']}")
                st.write(j["summary"])
                if j.get("counter"):
                    st.markdown("**반대 해석 (G33)**")
                    for t in j["counter"]:
                        st.markdown(f"- {t}")
                if j.get("limits"):
                    st.markdown("**자료 한계**")
                    for t in j["limits"]:
                        st.markdown(f"- {t}")
                st.caption("근거 규칙: " + ", ".join(j["rules"]))
                if j["missing_info"]:
                    st.caption("부족한 정보: " + ", ".join(j["missing_info"]))
                with st.expander(f"검증 결과 ({sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} 통과) · 왜 이 신뢰도인지"):
                    for c in v["checks"]:
                        st.markdown(f"{'✅' if c['ok'] else '❌'} **{c['name']}** — {c['detail']}")
                    st.markdown("**신뢰도 이유**")
                    for t in v["reasons"]:
                        st.markdown(f"- {t}")
                    st.caption(f"검사 규칙 {v['prompt_version']} · 입력 기록 {r['input_key']} · 신뢰도는 AI 자기 평가가 아니라 검사 결과로 코드가 계산")

    hist = s.q("SELECT * FROM audit_log WHERE target_id=? OR (action='건별 결과' AND reason LIKE ?) ORDER BY log_id",
               (wid, f"{wid} %"))
    with st.expander(f"결재 이력 ({len(hist)}줄)"):
        st.dataframe(pd.DataFrame([{"업무일": h["biz_date"], "사건": h["event_id"], "행위자": f"{h['actor_type']}·{h['actor']}",
                                    "행동": h["action"], "대상": h["target_id"], "결과": h["after"], "사유": h["reason"]}
                                   for h in hist]), hide_index=True, width="stretch")

    if is_open:
        st.markdown("---")
        st.markdown(f"### ✍️ 결정 — 현재 사용자 **{role}**")
        if role != w["assignee"]:
            st.warning(f"이 작업의 담당은 **{w['assignee']}**입니다. {role}이(가) 결정하면 시스템이 권한 검사로 거부합니다.")
        if d.get("단계") == "상신":
            st.info("한도 초과 결재입니다. **영업지원팀은 검토 후 '상신'**만 할 수 있고, 승인은 **영업임원**이 합니다. "
                    "상신하면 같은 결재가 영업임원에게 넘어갑니다. (원본: '영업지원팀 승인 프로세스 경유', '초과 시 영업임원 승인')")
        choices = [x.value for x in allowed_decisions(w)]
        with st.form("decide"):
            decision = st.radio("결정", choices, horizontal=True)
            claim_ids = [r["장려금"] for r in rows if r["건별 결과"] != "제외"]
            hold, reject = [], []
            if w["kind"] in (WorkKind.승인, WorkKind.채권협의):
                st.caption("건별 결과: 고르지 않은 건은 모두 '통과'(반려 결정이면 모두 '반려')")
                hold = st.multiselect("보류할 건 (소명 요청이 생김)", claim_ids)
                if w["kind"] == WorkKind.승인:
                    reject = st.multiselect("반려할 건", claim_ids)
            condition = st.text_input("조건 (조건부 승인일 때)", placeholder="예: 채권관리팀 협의 완료 후 지급")
            note = st.text_input("사유 (상신이면 검토 의견)", placeholder="보류·반려·인정·관계 해소 판단은 필수")
            extend = None
            if w["kind"] == WorkKind.에스컬레이션 and d.get("type") != "관계해소":
                extend = st.date_input("기한 연장일 (선택)", value=None)
            if st.form_submit_button("결정 제출", type="primary"):
                items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
                if items and decision != "반려":
                    items += ";*=통과"
                do_submit(EventType.작업결정,
                          {"work_id": wid, "decision": decision, "decided_by": role, "items": items,
                           "condition": condition, "note": note, "extend_to": extend.isoformat() if extend else ""},
                          f"work_item#{wid}", f"{wid} {decision} ({role}, 화면)")
    elif w["decision"]:
        st.success(f"결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}"
                   + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))

# ------------------------------------------------------------------ ③ 사건 입력
elif page == PAGES[2]:
    st.subheader("사건 입력 — 모든 입력은 사건으로 기록되고, 발생일·접수일·적용일이 남습니다")
    t1, t2, t3 = st.tabs(["마스터 정정", "소명 회신 접수", "은행 회신"])
    with t1:
        agencies = sorted({a.agency_id for a in session.dataset().agencies})
        aid = st.selectbox("대리점", agencies, index=agencies.index("D-037"))
        versions = [a for a in list(session.dataset().agencies) + s.processor.corrections if a.agency_id == aid]
        cur = max(versions, key=lambda a: a.valid_from)
        st.caption(f"현재: 대표자 {cur.representative} · 주소 {cur.address} · 정산계좌 {cur.bank_account} (적용 {cur.valid_from})")
        # 이미 접수된 정정 안내: 같은 값을 다시 넣으면 '바뀐 값이 없습니다'로 거부되므로 먼저 알려 준다
        names = {"representative": "대표자", "address": "주소", "bank_account": "정산계좌"}
        prev = next(a for a in session.dataset().agencies if a.agency_id == aid)
        done = []
        for a in [x for x in s.processor.corrections if x.agency_id == aid]:
            diff = [f"{names[k]} {getattr(prev, k)} → {getattr(a, k)}" for k in names if getattr(prev, k) != getattr(a, k)]
            done.append(f"- {a.event_id} (적용 {a.valid_from}): {', '.join(diff)}")
            prev = a
        if done:
            st.warning(f"**{aid}는 이미 정정되어 있습니다.** 같은 값을 다시 넣으면 '바뀐 값이 없습니다'로 거부됩니다.\n\n"
                       + "\n".join(done)
                       + "\n\n처음부터 다시 하려면 사이드바 **처음으로 (7/1) → 초기화**를 누르세요.")
        s2_value = "국민 555-00-000037"  # S2 시연 값: 아직 반영 전일 때만 미리 채움
        with st.form("correct"):
            field = st.selectbox("바꿀 항목", ["정산계좌", "주소", "대표자"])
            value = st.text_input("새 값", value=s2_value if aid == "D-037" and cur.bank_account != s2_value else "")
            c = st.columns(2)
            occurred = c[0].date_input("발생일 (실제로 바뀐 날)", value=date(2026, 6, 15), max_value=today)
            effective = c[1].date_input("적용일 (판정에 반영할 날)", value=date(2026, 6, 20))
            reason = st.text_input("사유", value="S2 변경 사례: 그룹 구성원의 정산계좌 변경")
            if st.form_submit_button("정정 접수", type="primary"):
                col = {"정산계좌": "bank_account_no", "주소": "address", "대표자": "representative_name"}[field]
                do_submit(EventType.마스터정정, {"agency_id": aid, col: value}, f"m_agency_cv.csv#{aid}", reason,
                          occurred=occurred, effective=effective)
    with t2:
        iqs = [w for w in s.open_works() if w["kind"] == WorkKind.소명요청]
        if not iqs:
            st.info("열린 소명 요청이 없습니다.")
        else:
            with st.form("reply"):
                iq = st.selectbox("소명 요청", [w["work_id"] for w in iqs],
                                  format_func=lambda x: next(f"{w['work_id']} · {w['title']}" for w in iqs if w["work_id"] == x))
                text = st.text_input("회신 내용", value="거래 은행 변경. 동일 대표가 운영하는 별도 법인")
                attach = st.text_input("첨부 증빙 (';'로 구분, 없으면 비움)")
                if st.form_submit_button("회신 접수", type="primary"):
                    do_submit(EventType.소명회신, {"work_id": iq, "text": text, "attachments": attach},
                              f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면)")
    with t3:
        ready = s.q("SELECT rebate_id, agency_id, amount FROM claim WHERE status='지급예정' ORDER BY rebate_id")
        if not ready:
            st.info("지급예정인 장려금이 없습니다.")
        else:
            with st.form("bank"):
                pick = st.multiselect("지급예정 건", [r["rebate_id"] for r in ready],
                                      format_func=lambda x: next(f"{r['rebate_id']} · {r['agency_id']} · {won(r['amount'])}"
                                                                 for r in ready if r["rebate_id"] == x))
                result = st.radio("은행 회신", ["성공", "실패"], horizontal=True)
                if st.form_submit_button("회신 입력 (회계팀)", type="primary"):
                    do_submit(EventType.은행회신, {"rebate_ids": ";".join(pick), "result": result},
                              f"sales_rebate_payment_cv.csv#{';'.join(pick)}", f"은행 회신 {result} (모의, 화면)")

# ------------------------------------------------------------------ ④ 장려금 조회
elif page == PAGES[3]:
    ids = [r["rebate_id"] for r in s.q("SELECT rebate_id FROM claim WHERE period_ym='2026-06' ORDER BY rebate_id")]
    rid = st.selectbox("장려금 (6월)", ids, index=ids.index("RB-00180"))
    c_ = s.claim(rid)
    e = s.claim_eval(rid)
    st.subheader(f"{rid} · {c_['agency_id']} · {won(c_['amount'])} · 상태 {c_['status']}")
    c = st.columns(4)
    c[0].metric("그룹", e["group_id"] or "없음")
    c[0].caption(e["group_members"])
    c[1].metric("그룹 월 합산", won(e["group_sum"]))
    c[2].metric("필요 승인권자", e["required_approver"])
    c[3].metric("90일 초과 연체(그룹)", won(e["overdue_ar"]))
    st.caption(f"판정 표시: {e['flags'] or '없음'} · 현재 판정 {c_['judged_run_id']} (최근 실행 {c_['last_run_id']})")
    hist = s.q("SELECT e.*, r.event_id FROM claim_eval e JOIN eval_run r ON r.run_id=e.run_id WHERE e.rebate_id=? ORDER BY e.run_id", (rid,))
    st.markdown("**판정 실행별 변화**")
    prev, out = None, []
    for h in hist:
        key = (h["group_members"], h["group_sum"], h["required_approver"], h["flags"])
        out.append({"판정": h["run_id"], "원인 사건": h["event_id"], "그룹 구성원": h["group_members"], "합산": won(h["group_sum"]),
                    "승인권자": h["required_approver"], "판정 표시": h["flags"], "변화": "" if prev is None or key == prev else "← 바뀜"})
        prev = key
    st.dataframe(pd.DataFrame(out), hide_index=True, width="stretch")
    works = s.q("SELECT w.work_id, w.kind, w.title, w.status, l.result FROM work_claim l JOIN work_item w ON w.work_id=l.work_id "
                "WHERE l.rebate_id=? ORDER BY w.work_id", (rid,))
    st.markdown("**연결 작업**")
    st.dataframe(pd.DataFrame([dict(x) for x in works]).rename(columns={"work_id": "작업", "kind": "종류", "title": "제목",
                                                                        "status": "상태", "result": "건별 결과"}),
                 hide_index=True, width="stretch")
    aud = s.q("SELECT * FROM audit_log WHERE target_id=? ORDER BY log_id", (rid,))
    st.markdown("**이력**")
    st.dataframe(pd.DataFrame([{"업무일": a["biz_date"], "사건": a["event_id"], "행위자": f"{a['actor_type']}·{a['actor']}",
                                "행동": a["action"], "전": a["before"], "후": a["after"], "근거": a["rule"], "사유": a["reason"]}
                               for a in aud]), hide_index=True, width="stretch")

# ------------------------------------------------------------------ ⑤ 이력
elif page == PAGES[4]:
    st.subheader("이력 — 모든 상태 변화가 한 줄씩 (추가만 가능, 수정·삭제는 DB가 막음)")
    c = st.columns([2, 2, 1])
    actor = c[0].multiselect("행위자", ["시스템", "AI", "사람"], default=["AI", "사람"])
    hide_load = c[1].toggle("원본 적재 줄 숨기기", value=True)
    limit = c[2].number_input("최근 몇 줄", 20, 2000, 200, step=20)
    where = [f"actor_type IN ({','.join('?' * len(actor))})"] if actor else ["1=0"]
    if hide_load:
        where.append("action != '원본 적재'")
    rows = s.q(f"SELECT * FROM audit_log WHERE {' AND '.join(where)} ORDER BY log_id DESC LIMIT ?", (*actor, int(limit)))
    st.dataframe(pd.DataFrame([{"#": r["log_id"], "업무일": r["biz_date"], "사건": r["event_id"],
                                "행위자": f"{r['actor_type']}·{r['actor']}", "행동": r["action"], "대상": r["target_id"],
                                "전": r["before"], "후": r["after"], "근거": r["rule"], "사유": r["reason"]} for r in rows]),
                 hide_index=True, width="stretch")
    st.markdown("**사건 목록** (원천: 원본 적재 + 시연 입력)")
    ev = s.q("SELECT event_id, event_type, occurred_at, received_at, effective_from, source, reason FROM event ORDER BY seq")
    st.dataframe(pd.DataFrame([dict(x) for x in ev]).rename(columns={
        "event_id": "사건", "event_type": "종류", "occurred_at": "발생일", "received_at": "접수일",
        "effective_from": "적용일", "source": "출처", "reason": "생성 이유"}), hide_index=True, width="stretch")

# ------------------------------------------------------------------ ⑥ 원천 데이터
elif page == PAGES[5]:
    st.subheader("원천 데이터 — 시스템이 읽는 원본과 우리가 만든 모의 입력")
    root = find_original_dir()
    use = {"agency": "대리점 마스터 (관련자 판정 R1·R2)", "rebate": "판매장려금 (판정·지급 대상)",
           "deposit": "입금 이력 (입금계좌 정황 R3)", "ar": "매출채권 연령 (채권 연계 R7)"}
    rows = []
    for k, rel in FILES.items():
        p = root / rel
        rows.append({"구분": "원본 (읽기만)", "파일": f"{root.name}/{rel.as_posix()}",
                     "행 수": sum(1 for _ in open(p, encoding="utf-8")) - 1, "쓰임": use[k]})
    for p in sorted(config.SCENARIO_DIR.glob("*.csv")):
        rows.append({"구분": "준비 시나리오 사건", "파일": p.relative_to(config.APP_DIR).as_posix(),
                     "행 수": sum(1 for _ in open(p, encoding="utf-8")) - 1, "쓰임": "원본 적재 사건 (접수일 7/1 가정)"})
    if config.SESSION_FILE.exists():
        rows.append({"구분": "시연 입력 (모의)", "파일": config.SESSION_FILE.relative_to(config.APP_DIR).as_posix(),
                     "행 수": sum(1 for _ in open(config.SESSION_FILE, encoding="utf-8")) - 1,
                     "쓰임": "결정·정정·회신·은행회신·날짜진행"})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("원본·부서 주장·계산·가정·합성 구분은 docs/가정목록.md, 원본끼리 충돌(X1~X5)과 비경상 데이터(Y1~Y11)도 같은 문서에 있습니다. "
               "DB는 원본 + 사건 목록에서 매번 다시 만듭니다(같은 입력 → 같은 결과).")
