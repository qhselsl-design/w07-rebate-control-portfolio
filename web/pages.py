"""지급 · 이력(이력 · 장려금 조회 · 거래처 증감표) (app.py를 순서 그대로 옮김, 12/06).

app.py 위치: 지급 1860~1893 · 장려금 조회 1895~1951 · 이력 1953~1983 · 거래처 증감표 1985~1988. (원천 데이터 화면은 12/09 삭제)
"""
from __future__ import annotations

from flask import session as fsession

from w07 import config, item_view, rollforward, session, ui
from w07.enums import OPEN_WORK, EventType, WorkStatus

from . import shell, state, stx
from .stx import Rerun
from .work import Submit, _df, go_work


def render(kind: str, S: dict, role: str, action: str, click: str = "") -> str:
    """kind: pay · history · claims · rollforward. 이동·제출은 예외(Go · Rerun · Submit)."""
    s, today = state.store(), state.today()
    page = stx.Page(S, action=action, click=click)
    root = stx.Block(page, tag="")
    st = stx.Proxy(root)
    {"pay": _pay, "history": _history, "claims": _claims, "rollforward": _rollforward}[kind](st, S, s, today)
    page.finish()
    return root.render()


def _md(st, html: str) -> None:
    st.markdown(html, unsafe_allow_html=True)


# ------------------------------------------------------------------ 지급
def _pay(st, S, s, today):
    item_view.pay_panel(st, s, ui.NAMES)  # 회차 요약 · 진행 단계 · 이체 목록 · 회차 제외
    _bank(st, s)  # 12/09 할 일(은행 회신)을 큰 표보다 위로
    with st.expander("회차 마감 증감 — 전체 장려금·채권 (천원) · 대리점별로도 보기"):  # 12/09 큰 표 두 개는 접어 둠
        _md(st, rollforward.mini_html(None, ("장려금", "채권"), "전체 장려금·채권 증감 (1~6월, 천원)"))
        pay_ag = sorted({r_["agency_id"] for r_ in s.q("SELECT agency_id FROM claim WHERE period_ym='2026-06'")})
        pick_ = st.selectbox("거래처", pay_ag, index=None, placeholder="이번 회차 대리점을 고르면 그 거래처 증감",
                             format_func=lambda a_: f"{ui.NAMES.get(a_, a_)} ({a_})", key="pay-rf")
        if pick_:
            _md(st, rollforward.mini_html([pick_], ("장려금", "채권"), f"{ui.NAMES.get(pick_, pick_)} 장려금·채권 증감 (1~6월, 천원)"))


def _bank(st, s):
    ready = s.q("SELECT rebate_id, agency_id, amount FROM claim WHERE status='지급예정' ORDER BY rebate_id")
    with st.container(border=True):
        _md(st, ui.sec("은행 회신 입력", "회계팀 · 지급예정 건만"))
        if not ready:
            st.alert("지급예정인 장려금이 없습니다. 결재가 끝나고 남은 작업(채권 협의·소명·조건)이 없어야 지급예정이 됩니다.")
            return
        _md(st, ui.chip(f"지급예정 {len(ready)}건 · {ui.man(sum(r['amount'] for r in ready))}", "grn"))
        ids = [r["rebate_id"] for r in ready]
        pick = ids  # 12/09 기본은 지급예정 전체 · 일부만 넣을 때만 건 고르기를 펼침
        if st.toggle("일부 건만 고르기 (실패 건만 따로 넣을 때)", key="bank-some"):
            pick = st.multiselect("이체 결과를 넣을 건", ids, default=ids,
                                  key="bank-pick", format_func=lambda x: ui.REBATES.get(x, x))
        result = st.radio("은행 회신", ["성공", "실패"], key="bank-result")
        if st.button("회신 입력", key="bank-go", pri=True):
            if not pick:  # 빈 선택이면 아무 변화 없이 '처리됨'이 뜨고 빈 기록이 남던 것 막음
                fsession["flash"] = shell.flash_err("이체 결과를 넣을 건을 하나 이상 고르세요.", EventType.은행회신.value)
                raise Rerun()
            raise Submit({"rebate_ids": ";".join(pick), "result": result}, f"sales_rebate_payment_cv.csv#{';'.join(pick)}",
                         f"은행 회신 {result} (모의, 화면)", event=EventType.은행회신)


# ------------------------------------------------------------------ 장려금 조회
def _claims(st, S, s, today):
    ids = [r["rebate_id"] for r in s.q("SELECT rebate_id FROM claim WHERE period_ym='2026-06' ORDER BY rebate_id")]
    c_all = {r["rebate_id"]: r for r in s.q("SELECT * FROM claim WHERE period_ym='2026-06'")}
    pick_ = S.get("w", {}).get("lookup-rid") or "RB-00180"
    c0 = c_all[pick_]
    _md(st, ui.page_head("이력 › 장려금 조회", f"{ui.NAMES.get(c0['agency_id'], c0['agency_id'])} 6월분 조회",
                         "한 건의 판정·작업·이력을 한 화면에"))
    rid = st.selectbox("장려금 (6월)", ids, index=ids.index("RB-00180"), key="lookup-rid",
                       format_func=lambda x: f"{ui.NAMES.get(c_all[x]['agency_id'], c_all[x]['agency_id'])} · {ui.won(c_all[x]['amount'])} · {c_all[x]['status']}")
    if rid != pick_:  # 고른 값이 바뀌면 제목부터 다시 (Streamlit은 다음 실행에서 제목이 따라옴)
        raise Rerun()
    c_ = s.claim(rid)
    e = s.claim_eval(rid)
    od = e["overdue_ar"]
    flag_list = [f for f in (e["flags"] or "").split(", ") if f]
    _md(st, ui.card("판정 요약", f"지금 {c_['status']} · {ui.STATUS_WHY.get(c_['status'], '')}",
                    ui.tiles([("장려금", ui.man(c_["amount"]), ui.won(c_["amount"]) + " · 6월분"),
                              ("관련자 그룹", ui.GROUPS.get(e["group_id"], e["group_id"]) if e["group_id"] else "없음",
                               e["group_members"] or "단독", ""),
                              ("필요 승인권자", e["required_approver"],
                               "그룹 월 합산 " + ui.man(e["group_sum"]) + (" · 200만원 초과" if e["required_approver"] == config.TEAM_SALES_EXEC else "")),
                              ("장기 연체 90일 초과(그룹)", ui.man(od) if od else "없음", "참고 신호 · 30일 초과분은 이체 때 보류" if od else "장기 연체 없음",
                               "bad" if od else "ok")])
                    + '<div style="margin-top:10px">판정 표시 ' + (" ".join(ui.chip(ui.FLAG_WORDS.get(f, f), "yel") for f in flag_list)
                                                                  if flag_list else ui.chip("정상", "grn")) + '</div>'))

    works = s.q("SELECT w.work_id, w.kind, w.title, w.status, w.due_date, l.result FROM work_claim l "
                "JOIN work_item w ON w.work_id=l.work_id WHERE l.rebate_id=? ORDER BY w.work_id", (rid,))
    wbox = st.container(border=True)
    wbox.markdown(ui.sec(f"이 건이 걸린 작업 {len(works)}건", "열기를 누르면 그 작업 화면으로"), unsafe_allow_html=True)
    for x in works:
        is_open_ = WorkStatus(x["status"]) in OPEN_WORK
        c1, c2 = wbox.columns([6, 1], vertical_alignment="center")
        c1.markdown(f'{ui.due_chip(x["due_date"], today, is_open_)} {ui.status_chip(x["status"]) if not is_open_ else ""}'
                    f'<b>{ui.esc(ui.readable(x["title"]))}</b>'
                    + (f' <span class="w-small">건별 결과 {ui.esc(x["result"])}</span>' if x["result"] else ""),
                    unsafe_allow_html=True)
        if c2.button("열기", key=f"rw-{x['work_id']}", wide=True):
            go_work(S, x["work_id"])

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
        _df(st, out)
        st.caption(f"현재 판정 {c_['judged_run_id']} · 최근 실행 {c_['last_run_id']}")
    aud = s.q("SELECT * FROM audit_log WHERE target_id=? ORDER BY log_id", (rid,))
    with st.expander(f"이 건의 이력 {len(aud)}줄"):
        _df(st, [{"업무일": a["biz_date"], "사건": a["event_id"], "행위자": f"{a['actor_type']}·{a['actor']}",
                  "행동": a["action"], "전": a["before"], "후": a["after"], "근거": a["rule"], "사유": a["reason"]} for a in aud])


# ------------------------------------------------------------------ 이력
def _history(st, S, s, today):
    _md(st, ui.page_head("이력 › 이력", "누가 · 언제 · 무엇을 했나", "추가만 가능 · 수정·삭제는 DB가 막음"))
    actors = {r["actor_type"]: r["n"] for r in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
    _md(st, ui.card("이력 요약", "모든 상태 변화가 한 줄씩 남음",
                    ui.tiles([("전체 이력", f"{sum(actors.values()):,}줄", "원본 적재 포함"),
                              ("사람", f"{actors.get('사람', 0)}줄", f"결정 {decisions}번", "blu"),
                              ("AI", f"{actors.get('AI', 0)}줄", "추천·검증만 · 결정 없음", "ok"),
                              ("시스템", f"{actors.get('시스템', 0):,}줄", "판정·상태 변경·기한")])))
    with st.container(border=True):
        _md(st, ui.sec("이력 목록", "최근 줄부터"))
        c = st.columns([2, 2, 1])
        actor = c[0].multiselect("누가", ["시스템", "AI", "사람"], default=["AI", "사람"], key="hist-actor")
        hide_load = c[1].toggle("원본 적재 줄 숨기기", value=True, key="hist-hide")
        limit = c[2].number_input("최근 몇 줄", key="hist-limit", value=200, min_value=20, max_value=2000, step=20)
        where = [f"actor_type IN ({','.join('?' * len(actor))})"] if actor else ["1=0"]
        if hide_load:
            where.append("action != '원본 적재'")
        rows = s.q(f"SELECT * FROM audit_log WHERE {' AND '.join(where)} ORDER BY log_id DESC LIMIT ?", (*actor, int(limit)))
        _df(st, [{"#": r["log_id"], "업무일": r["biz_date"], "누가": f"{r['actor_type']}·{r['actor']}",
                  "무엇을": r["action"], "대상": r["target_id"], "전": r["before"], "후": r["after"],
                  "근거": r["rule"], "사유": r["reason"], "사건": r["event_id"]} for r in rows], height=400)
    ev = s.q("SELECT event_id, event_type, occurred_at, received_at, effective_from, source, reason FROM event ORDER BY seq")
    with st.expander(f"사건 목록 {len(ev)}건 (원본 적재 + 시연 입력)"):
        _df(st, [{"사건": x["event_id"], "종류": x["event_type"], "발생일": x["occurred_at"], "접수일": x["received_at"],
                  "적용일": x["effective_from"], "출처": x["source"], "생성 이유": x["reason"]} for x in ev], height=400)


# ------------------------------------------------------------------ 거래처 증감표
def _rollforward(st, S, s, today):
    rollforward.render(st, s, session.dataset(), ui.NAMES, ui.glabel)
