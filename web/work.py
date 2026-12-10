"""결재·작업 화면 (app.py `elif page == PAGES[1]` 부분을 순서 그대로 옮김, 12/06).

지금 옮긴 범위: 위쪽 메뉴 '결재'·'채권 검토'의 작업. 소명·사후검토는 다음 차례.
st 대신 stx.Proxy를 쓰므로 app.py와 줄 단위로 맞대어 볼 수 있다. 단추는 누른 뒤 다시 그릴 때 True (Streamlit과 같다).
"""
from __future__ import annotations

import json
import re
from datetime import date

from w07 import ar_view, attachments, config, engine, item_view, pdfdoc, report, session, ui
from w07.engine import FLAG_AR as engine_flag_ar
from w07.enums import OPEN_WORK, EventType, WorkKind, WorkStatus
from w07.workflow import allowed_decisions, final_approver, post_only

from . import shell, state, stx
from .stx import Go, Rerun

DONE_TOPS = ("결재", "채권 검토", "소명", "사후검토")  # 이 화면에서 그리는 위쪽 메뉴


def work_amount(s, wid: str) -> tuple[int, int]:
    r = s.one("SELECT COUNT(*) n, COALESCE(SUM(c.amount),0) amt FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
              "WHERE l.work_id=? AND (l.result IS NULL OR l.result != '제외')", (wid,))
    return r["n"], r["amt"]


def ai_of(s, wid: str):
    return s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))


def reset_open(S: dict) -> None:
    """app.py _reset_open: 열어 둔 건 상세(2단)를 모두 닫는다."""
    for k_, v_ in list(S.items()):
        if str(k_).startswith(("arst-", "itst-", "pcst-")) and isinstance(v_, dict):
            v_["open"] = None


def next_open(s, role_: str, skip: str | None = None):
    ws = sorted((w_ for w_ in s.open_works() if w_["assignee"] == role_ and w_["work_id"] != skip and not shell.cd_with_iq(w_)),
                key=lambda w_: (w_["due_date"] or "9999", w_["work_id"]))
    return (ws[0]["work_id"], ui.readable(ws[0]["title"])[:24]) if ws else None


def go(S: dict, url: str, **state):
    """app.py go(page, **state): 이동할 곳과 넘길 상태(iq_review·reply_iq 등)를 적어 두고 그 주소로.
    서버가 이동한 화면을 그리기 전에 기본값(열린 건 닫기 · iq_review 끔 …)을 먼저 놓고 이 상태를 덮는다."""
    reset_open(S)
    S["_goto"] = state
    raise Go(url)


def go_work(S: dict, wid_: str | None, **state):
    """app.py go(PAGES[1], work=…) / open_home."""
    go(S, f"/work/{wid_}" if wid_ else "/", **state)


def go_reply(S: dict, iq: str):
    """app.py go_reply: 소명 회신 화면을 그 소명으로 (영업지원팀)."""
    go(S, "/inquiries/reply", reply_iq=iq, reply_focus=True, role=config.TEAM_SALES_SUPPORT)


def reply_iq_for(s, wid: str):
    d = json.loads(s.work(wid)["detail"])
    return next((iq for iq in reversed(d.get("관계 확인", []))
                 if WorkStatus(s.work(iq)["status"]) in OPEN_WORK), None)


def cond_of_iq(s, iq: str) -> str | None:
    for w_ in s.q("SELECT work_id, detail FROM work_item WHERE kind='조건이행' ORDER BY work_id DESC"):
        if json.loads(w_["detail"]).get("소명") == iq:
            return w_["work_id"]
    return json.loads(s.work(iq)["detail"]).get("조건")


class Submit(Exception):
    """결정 제출 (app.py do_submit): 서버가 사건을 넘기고 결과 알림을 남긴 뒤 같은 화면으로.
    then: 성공하면 갈 곳 {"url": …, 상태…} · event: 사건 종류 · kw: 날짜 등."""

    def __init__(self, payload: dict, ref: str, reason: str, then: dict | None = None, event=None, **kw):
        super().__init__(reason)
        self.payload, self.ref, self.reason, self.then = payload, ref, reason, then
        self.event = event or EventType.작업결정
        self.kw = kw


def first_of_top(s, role_: str, top: str):
    """위쪽 메뉴를 누르면 열리는 업무 (app.py: 선택 상자 첫 번째)."""
    ids = _menu_ids(s, role_, top)
    return ids[0] if ids else None


def _menu_ids(s, role_: str, top: str) -> list[str]:
    works = s.q("SELECT * FROM work_item ORDER BY CASE WHEN status IN ('열림','검토중','기한경과') THEN 0 ELSE 1 END, work_id")
    in_menu = [w for w in works if shell.top_of_work(w) == top
               and not (w["kind"] == WorkKind.조건이행 and json.loads(w["detail"]).get("소명"))]
    return [w["work_id"] for w in in_menu if w["assignee"] == role_ and WorkStatus(w["status"]) in OPEN_WORK
            and not shell.cd_with_iq(w)]


def render(S: dict, role: str, top: str, cur: str | None, click: str = "") -> str:
    """화면 HTML. 이동·다시 그리기·제출은 예외(Go · Rerun · Submit)로 알린다."""
    s, today = state.store(), state.today()
    page = stx.Page(S, action=f"/work/{cur}" if cur else "/t/" + top, click=click)
    root = stx.Block(page, tag="")
    st = stx.Proxy(root)
    try:
        _render(st, s, S, role, top, cur, today)
    except _Stop:
        pass
    page.finish()
    return root.render()


class _Stop(Exception):
    """st.stop()"""


def _render(st, s, S, role, top, cur, today):  # noqa: C901 — app.py 한 덩어리를 그대로 옮김
    works = s.q("SELECT * FROM work_item ORDER BY CASE WHEN status IN ('열림','검토중','기한경과') THEN 0 ELSE 1 END, work_id")
    if not works:
        st.info("작업이 없습니다.")
        raise _Stop
    role_now = role
    ids = _menu_ids(s, role_now, top)
    by_id = {w["work_id"]: w for w in works}
    viewing = cur in by_id and cur not in ids and shell.top_of_work(by_id[cur]) == top
    if not viewing and cur not in ids:
        if not ids:
            st.info(f"{role_now}의 '{top}' 대기 업무가 없습니다. 끝난 업무와 다른 부서의 끝난 업무는 왼쪽 사이드바 '업무 관리 › 완료'에서 봅니다.")
            raise _Stop
        raise Go(f"/work/{ids[0]}")
    tcol = st.columns([1, 4], vc=True)
    _det = [v_ for k_, v_ in S.items()
            if str(k_).startswith(("itst-", "arst-", "pcst-")) and str(k_).endswith(str(cur))
            and isinstance(v_, dict) and v_.get("open")]
    if tcol[0].button(f"← {top} 요약" if _det else "← 업무 목록", key="back-top"):
        if _det:
            for v_ in _det:
                v_["open"] = None
            raise Rerun
        go_work(S, None)
    if viewing:
        _w = by_id[cur]
        if _w["kind"] not in (WorkKind.사후검토.value, WorkKind.채권협의.value):  # 12/09 아래 큰 제목과 같은 줄이라 뺌
            tcol[1].markdown(f'<div class="w-small">열어 본 업무 (처리 {ui.esc(_w["assignee"])} · {ui.esc(_w["status"])})</div>'
                             f'<b>{ui.esc(ui.name(_w))}</b>')
        if ids and st.button(f"← 내 대기 업무로 ({len(ids)}건)", key="back-open"):
            raise Go(f"/work/{ids[0]}")
        wid = cur
    elif len(ids) == 1:
        if by_id[ids[0]]["kind"] not in (WorkKind.사후검토.value, WorkKind.채권협의.value):  # 아래 큰 제목과 같은 줄이라 뺌
            tcol[1].markdown(f'<div class="w-small">대기 업무 1건</div><b>{ui.esc(ui.name(by_id[ids[0]]))}</b>')
        wid = ids[0]
    else:
        _cur = cur
        wid = tcol[1].selectbox(f"대기 업무 {len(ids)}건", ids, index=ids.index(_cur), key=f"workpick-{_cur}", hide_label=True,
                                fmt=lambda x: f"대기 {len(ids)}건 · " + ui.name(by_id[x]))
        if wid != _cur:
            go_work(S, wid)
    back_slot = st.container()
    _head_ph = st.empty()
    head_slot = _head_ph.container()
    w = s.work(wid)
    d = json.loads(w["detail"])
    kind = WorkKind(w["kind"])
    is_open = WorkStatus(w["status"]) in OPEN_WORK
    n, amt = work_amount(s, wid)
    lines = s.q("SELECT l.*, c.agency_id, c.amount, c.status cstatus, c.period_ym FROM work_claim l "
                "JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=? ORDER BY l.rebate_id", (wid,))
    evals = {l["rebate_id"]: s.claim_eval(l["rebate_id"], l["run_id"]) for l in lines}

    def _grp_info(w_):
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
            and S.get("grp_pick") != wid and _grp_info(w)):
        _infos = [x_ for x_ in (_grp_info(w_) for w_ in s.open_works() if w_["assignee"] == role) if x_]
        _group_list(st, S, _infos)
        raise _Stop
    # 12/07 정상 일괄 결재도 상신처럼 첫 화면 = 목록: 위험한 건 하나씩 + 위험 신호 없는 건 묶음 한 줄 → [열기]로 건별 확인
    _nb_first = (kind == WorkKind.승인 and is_open and d.get("단계") != "상신" and role == w["assignee"]
                 and any(x_ in w["title"] for x_ in ("정상 일괄", "영업지원팀 예외")))
    if _nb_first and S.get("nb_pick") != wid and not (S.get(f"itst-{wid}") or {}).get("open"):
        _normal_list(st, S, s, w, lines)
        raise _Stop
    if _nb_first and S.get("nb_pick") == wid:
        if back_slot.button("← 정상 결재 목록", key=f"nb-back-{wid}"):
            S["nb_pick"] = None
            go_work(S, wid)
    if S.get("grp_pick") == wid and is_open and d.get("단계") == "상신":
        if back_slot.button("← 전결 한도 초과 상신 목록", key=f"grp-back-{wid}"):
            S["grp_pick"] = None
            go_work(S, wid)

    if d.get("이해충돌") and is_open:
        st.markdown(f'{ui.chip(config.POST_CONFLICT, "red")}<span class="w-small"> {ui.esc(d["이해충돌"])}</span>')
    if kind == WorkKind.사후검토 and d.get("단계") == "회신 대기" and reply_iq_for(s, wid):
        if st.button("관계 확인 회신 넣으러 가기 ▸", key=f"to-reply-{wid}"):
            go_reply(S, reply_iq_for(s, wid))
    if kind == WorkKind.소명요청 and is_open and (d.get("발송일") or ui.replied(d)):
        _got = ui.replied(d)
        if st.button("받은 회신·증빙 하나 더 넣기 ▸" if _got else "받은 회신·증빙 넣기 ▸", key=f"to-reply-iq-{wid}", pri=not _got):
            go_reply(S, wid)
    flow_txt = ""
    if kind == WorkKind.승인:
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
                + '</div>')

    ag_names = dict(state.names())
    q, consequence = ui.question(w, n, amt)
    q = ui.named(q, ag_names)
    r = ai_of(s, wid)
    j = json.loads(r["raw_json"]) if r else None
    v = json.loads(r["verify_json"]) if r else None
    facts = json.loads(r["facts_json"]) if r else {}
    brief = (j or {}).get("brief") or {}
    stage = d.get("단계")
    risk = d.get("위험 조건", [])
    rec_name = "규칙 추천" if kind == WorkKind.승인 else "AI 추천"
    pt_row = s.one("SELECT * FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,)) if kind == WorkKind.승인 else None
    final = (json.loads(pt_row["final_json"] or "{}") if pt_row and pt_row["status"] in ("AI", "저장한 답") else {})
    if final.get("decision"):
        rec_name = "AI 최종 추천"
    sub_wait = kind == WorkKind.승인 and is_open and stage == "승인" and role != w["assignee"]
    it_open = (kind == WorkKind.승인 and is_open and not sub_wait and bool((S.get(f"itst-{wid}") or {}).get("open")))
    ar_det = is_open and bool(
        (kind == WorkKind.채권협의 and (S.get(f"arst-{wid}") or {}).get("open"))
        or (kind == WorkKind.조건이행 and (S.get(f"pcst-{wid}") or {}).get("open")))
    grp_id = next((evals[l_["rebate_id"]]["group_id"] for l_ in lines if evals[l_["rebate_id"]]["group_id"]), None)
    one_grp = bool(grp_id) and len({evals[l_["rebate_id"]]["group_id"] or "" for l_ in lines}) == 1
    # 12/07 정상 일괄 결재도 상신처럼 두 칸: 위험한 건(AI가 짚은 건 · 정산 지표 경고)은 건별 확인, 지표를 보이고, 나머지는 묶음 결재
    nb_ = kind == WorkKind.승인 and stage != "상신" and any(x_ in w["title"] for x_ in ("정상 일괄", "영업지원팀 예외"))
    two = kind == WorkKind.승인 and is_open and bool(j) and not sub_wait and (one_grp or nb_) and not it_open
    settle_all = _settle(s, lines) if kind == WorkKind.승인 and j else None  # 정산 지표 (§5) — 카드·건별 확인·목록이 같이 씀
    settle_warn = {r_["agency"]: r_["warn"] for r_ in (settle_all or {}).get("warn_rows", [])}
    diag_sig = _diag_signals(lines) if nb_ else {}  # 부정 진단 신호(채택 규칙 묶음)가 하나라도 있는 곳 → 건별 확인
    t_ai = t_fact = t_rf = t_items = t_doc = R_box = None
    if (two or sub_wait) and j:
        _chips = ([(f"{config.TEAM_SALES_SUPPORT} 상신 단계", "yel")] if stage == "상신" else
                  [(f"{w['assignee']} 결정 단계", "blu")] if stage == "승인" else [(f"{w['assignee']} 전결", "blu")])
        if d.get("상신일"):
            _chips.append((f"상신 {str(d['상신일'])[5:]} {config.TEAM_SALES_SUPPORT}", "gry"))
        if sub_wait:
            _chips = [("상신 완료", "grn"), (f"{w['assignee']} 결재 대기", "yel")]
        if final_approver(w) != config.TEAM_SALES_SUPPORT:
            _ev0 = evals[lines[0]["rebate_id"]] if lines else {}
            _chips.insert(0, (ui.limit_chip(_ev0["group_sum"] if one_grp else None, amt), "red"))
        head_slot.markdown(item_view.title_html(
            "결재 › " + ("전결 한도 초과" if final_approver(w) != config.TEAM_SALES_SUPPORT else "정상 결재" if "정상" in w["title"] else "결재"),
            ui.name(w), _chips))
    if two:
        if nb_ and not one_grp:  # 정상 일괄: 첫 화면 = 건별 처리 (위험한 건 하나씩 + 나머지 묶음 한 줄)
            (t_items, t_ai, t_fact, t_rf, t_doc), R_box = _two_col(
                st, wid, [f"건별 처리 {n}", "정산 지표 · AI 브리핑", "규칙 근거", "장려금 증감", "문서"])
        else:  # 12/10 그룹 결재도 정상 결재와 같은 양식: 첫 탭 '결재 확인' = 자동 보류 → AI 추천 → 지표 → 건별 줄 → 더 보기 (문서 탭 뺌)
            (t_ai, t_items, t_fact, t_rf), R_box = _two_col(st, wid, ["결재 확인", f"건별 확인 {n}", "관계 근거", "장려금 증감"])
        _pts = [x_ for x_ in (json.loads(pt_row["findings_json"] or "[]") if pt_row and pt_row["status"] in ("AI", "저장한 답") else [])]
        _rid_of = {l_["agency_id"]: l_["rebate_id"] for l_ in lines}
        _need = {}
        for f_ in _pts:
            if f_.get("agency") in _rid_of and f_["agency"] not in _need:
                _need[f_["agency"]] = f_
        for a_, ws_ in settle_warn.items():  # 정산 지표가 기준을 벗어난 곳도 건별 확인 (확인할 거리, 부정 판단 아님)
            if a_ in _rid_of and a_ not in _need:
                _need[a_] = {"agency": a_, "kind": None, "point": " · ".join(x_ for _, x_ in ws_), "settle": True}
        for a_, sg_ in diag_sig.items():
            if a_ in _rid_of and a_ not in _need:
                _need[a_] = {"agency": a_, "kind": None, "point": "부정 진단 신호 " + " · ".join(sg_), "settle": True}
        _ai_main, _need_slot = t_ai.container(), t_ai.container()
        grp_two = not (nb_ and not one_grp)  # 그룹 결재 (상신·영업임원 결정)
        if grp_two:
            _tiles_c, _more_c = t_ai.container(), t_ai.container()  # 12/10 건별 줄은 '건별 확인' 탭으로
            _hp_ = _hold_planned(s, [l_["rebate_id"] for l_ in lines if l_["result"] != "제외"])
            if _hp_:
                _ha, _hn = sum(_hp_.values()), len(_hp_)
                _all = _hn == len([l_ for l_ in lines if l_["result"] != "제외"])
                _ai_main.markdown(
                    '<div class="h-banner" style="background:#FFFAEB;border-color:#FEDF89;color:#93370D;margin-bottom:8px">'
                    f'<div><b>{"모두" if _all else f"{_hn}곳"} 이체 때 자동 보류</b><div class="w-small">30일 초과 연체 → '
                    f'{"영업임원이 " if stage == "상신" else ""}승인해도 {_ha:,}원 {"전액 " if _all else ""}보류 · 완납하면 다음 정산 때 지급</div></div></div>')
        t_ai = _ai_main
        if grp_two:  # 건별 줄이 같은 탭에 있어 '확인이 필요한 건' 목록은 겹침 → 그리지 않음
            _need_slot = t_ai.empty()
        with _need_slot.container(border=True):
            _rest_w = "나머지는 묶음으로 한 번에 결재" if nb_ and not one_grp else "나머지는 그룹 결정이 그대로 적용"
            st.markdown(f'<b>확인이 필요한 건 {len(_need)}건</b> <span class="w-small">AI가 짚은 건 · 정산 지표 경고 · {_rest_w}</span>'
                        if _need else f'<b>확인이 필요한 건 없음</b> <span class="w-small">AI가 짚은 건과 정산 지표 경고가 없음 · {_rest_w}</span>')
            for a_, f_ in _need.items():
                c1_, c2_ = st.columns([1.3, 4], vc=True)
                if c1_.button(ag_names.get(a_, a_), key=f"need-{wid}-{a_}", wide=True):
                    S.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})["open"] = _rid_of[a_]
                    raise Rerun
                c2_.markdown((ui.chip("정산 지표", "red") if f_.get("settle") else ui.risk_chip(f_.get("kind"), False))
                             + f' <span class="w-small">{ui.esc(f_.get("point", ""))[:90]}</span>')
        from w07 import rollforward as _rf2
        t_rf.markdown(_rf2.mini_html(sorted({l_["agency_id"] for l_ in lines}), ("장려금", "채권"),
                                     (f'{ui.glabel(grp_id)} 장려금·채권 증감 (1~6월, 천원)' if one_grp
                                      else f'이번 결재 {len({l_["agency_id"] for l_ in lines})}곳 장려금·채권 증감 (1~6월, 천원)')))
        if t_doc is None:
            t_doc = t_ai.empty()  # 그룹 결재는 문서 탭 없음 → 그린 뒤 지움
        with t_doc:
            _docs = s.q("SELECT DISTINCT w2.work_id, w2.title FROM work_claim l JOIN work_claim l2 ON l2.rebate_id=l.rebate_id "
                        "JOIN work_item w2 ON w2.work_id=l2.work_id WHERE l.work_id=? AND w2.kind='소명요청' ORDER BY w2.work_id", (wid,))
            if not _docs:
                st.caption("이 결재에 딸린 문서가 아직 없습니다 — 소명 요청서는 결정 뒤에 생깁니다.")
            for x_ in _docs:
                if st.toggle(f"소명 요청서 {x_['work_id']} 미리보기", key=f"doc-{wid}-{x_['work_id']}"):
                    pdfdoc.show_preview(st, pdfdoc.md_to_pdf(report.inquiry_letter(s, x_["work_id"])))
        if grp_two:
            t_doc.clear()
            _need_slot.clear()
    if kind == WorkKind.승인 and j and not (two or sub_wait):
        f_cnt = {}
        for i_ in final.get("items", []):
            f_cnt[i_["stage"]] = f_cnt.get(i_["stage"], 0) + 1
        head_slot.markdown(item_view.header_html(
            ui.name(w) + ("" if is_open else " — 결재 완료"),
            [("결재 대상", f"{n}건", f"{amt:,.0f}원"),
             ("시스템 규칙 추천", j["recommendation"], " · ".join(ui.rule_short(x) for x in ui.rule_situation(facts))[:60]),
             ("AI 최종 추천", "건별 처리" if f_cnt and (final.get("decision") or "") in ("승인", "상신") else (final.get("decision") or "-"),
              (f"AI 확인할 점 {sum(f_cnt.values())}건 반영" if f_cnt else "확인할 점 없음")
              + (f" · 결재자 {final_approver(w)}" if final_approver(w) != w["assignee"] else ""))]))
    if kind == WorkKind.승인 and j and not sub_wait:
        if d.get("소명 확인"):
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
                                           + " <span class='w-small'>· 소명으로 확인된 위험은 판정 표시는 남기고 남은 위험에서 뺌</span></div>"))
        g_members = sorted({l_["agency_id"] for l_ in lines})
        if len(g_members) > 1 and any(evals[l_["rebate_id"]]["group_id"] for l_ in lines) and not it_open:
            if t_fact is not None:
                t_fact.markdown(ui.sec("왜 한 그룹인가", "대표자·주소·정산계좌가 같은지 · 그룹 월 합산"))
            item_view.group_panel(t_fact or st, s, g_members, state.agencies(), ag_names, lines[0]["period_ym"], engine.THRESHOLD_KRW)
    head_ = None
    rec_ = (j or {}).get("recommendation") or "-"
    pr_sub = kind == WorkKind.사후검토 and is_open and stage == "상신"  # 영업지원팀 상신 화면: 영업임원용 정보는 접음
    if kind == WorkKind.사후검토:
        st_word = {"상신": f"{config.TEAM_SALES_SUPPORT} 상신", "회신 대기": "관계 확인 회신 대기",
                   "결정": f"{config.TEAM_SALES_EXEC} 결정"}.get(stage or "", stage or "-") if is_open else "결정 완료"
        head_ = ("", (),  # 경로·단계 칩은 위쪽 메뉴와 겹쳐 뺌 (12/09 정보량 줄이기)
                 "사후검토 요약", "이미 지급된 건 · 결정은 영업임원",
                 [("대상", f"{n}건", f"{amt:,.0f}원" + (f" · {d['기간']}" if d.get("기간") else "")),
                  ("원인", d.get("원인") or ("회수 협의" if d.get("type") == "회수협의" else "-"),
                   ", ".join(ag_names.get(m_, m_) for m_ in d.get("members", []))[:40])]
                 + [("AI 추천", rec_, "추천만 · 결정은 사람")])
    elif kind == WorkKind.채권협의 and d.get("유형") == "보류확인":  # 12/07 B+ 연체 보류 확인 (상계 대신)
        _hp = s.processor.hold_plan(d["귀속월"])
        head_ = ("", (), "연체 보류 확인 요약",  # 12/09 경로·단계 칩 뺌 · 아래 칸과 겹치던 '단계'는 '이번 달 장려금'으로
                 "보류는 규칙대로 이체 때 자동 · 채권관리팀은 확인과 기록 정정 요청만",
                 [("보류 대상", f"{_hp['held_units']}단위", f"대리점 {_hp['held_agencies']}곳"),
                  ("보류액", ui.man(_hp["hold_total"]), f"{_hp['hold_total']:,}원 · 완납 시 다음 정산 지급"),
                  ("이번 달 장려금", ui.man(_hp["amount_before"]), f"보류 후 {_hp['amount_after']:,}원")])
    elif kind == WorkKind.채권협의:
        _cards, _recs, _ = ar_view._latest(s, wid)
        _cnt = {}
        for _c in _cards:
            _k = (_recs.get(_c["단위"]) or {}).get("추천", "-")
            _cnt[_k] = _cnt.get(_k, 0) + 1
        rec_ = (f"{len(_cards)}단위" if _cards else "-")
        head_ = ("채권 검토 › 대리점별 결정", ("규칙 판정", "채권 카드", "AI 추천", "채권 검토"), "채권 검토 요약",
                 "채권관리팀 검토 (상계 흐름 · 2단계에서 삭제)",
                 [("대상", f"{n}건", f"{amt:,.0f}원"), ("단계", stage or ("결정 완료" if not is_open else "검토"), f"담당 {w['assignee']}"),
                  ("AI 추천", rec_, " · ".join(f"{k_} {v_}" for k_, v_ in _cnt.items()) or "채권 카드 없음")])
    elif kind == WorkKind.조건이행:
        head_ = (f"{shell.top_of_work(w)} › 조건 확인", ("결재", "조건부 승인", "조건 확인"), "조건 요약", "조건이 이행돼야 지급예정",
                 [("대상", f"{n}건", f"{amt:,.0f}원"), ("조건", w["condition"] or "-", f"담당 {w['assignee']}"),
                  ("기한", (w["due_date"] or "-")[5:].replace("-", "/"), "기한 지나면 상위자에게")])
    elif kind == WorkKind.소명요청 and (not d.get("questions") or not S.get("iq_review") or not is_open):
        head_ = ("소명 › 소명 요청", ("규칙 판정", "소명 요청", "회신 확인"), "소명 요약", "회신 전까지 해당 건 지급 보류",
                 [("대상", f"{n}건", f"{amt:,.0f}원"),
                  ("단계", stage or (("회신 들어옴" if ui.replied(d) else "회신 대기" if d.get("발송일") else "요청 전") if is_open else "닫힘"),
                   f"담당 {w['assignee']}"),
                  ("AI 추천", rec_, "추천만 · 결정은 사람")])
    if head_:
        head_slot.markdown(item_view.header_html(ui.name(w) + ("" if is_open else " — 처리 완료"), head_[4],
                                                 crumb=head_[0], steps=head_[1], box=head_[2], note=head_[3]))
        if kind == WorkKind.사후검토 and d.get("members"):
            from w07 import rollforward
            head_slot.markdown(rollforward.mini_html(d["members"], ("장려금", "채권"),
                                                     f'{ui.glabel(d.get("group")) or "대상"} 장려금·채권 증감 (1~6월, 천원)',
                                                     open_=False))
    if kind == WorkKind.에스컬레이션:
        item_view.escalation_panel(st, s, w, s.work(w["parent_work_id"]) if w["parent_work_id"] else None, ag_names)
    if sub_wait:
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
               if _sb else ""))
        _done_actions(st, S, wid, next_open(s, role, wid))
    iq_review = kind == WorkKind.소명요청 and bool(S.get("iq_review"))
    iq_hide = kind == WorkKind.소명요청 and is_open and not iq_review  # 소명 요청 탭에는 결정 없음
    if iq_hide:
        _got = ui.replied(d)
        with st.container(border=True):
            st.markdown(ui.sec("소명 요청서", "질문·제출 자료는 요청서에 모두 있음 · 검토·결정은 소명 회신 단계에서"))
            _letter = pdfdoc.md_to_pdf(report.inquiry_letter(s, wid))
            st.download_button("소명 요청서 PDF 내려받기 (대리점 발송용)", _letter, file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf",
                               mime="application/pdf", key=f"iq-letter-top-{wid}")
            with st.expander("소명 요청서 미리보기", expanded=False):
                pdfdoc.show_preview(st, _letter)
            if not _got and not d.get("발송일"):
                st.markdown(f'{ui.chip("요청 전", "gry")} 질문 {len(d.get("questions", []))}개 · 회신 기한 {ui.esc(w["due_date"] or "-")}'
                            + (f' · 조건부 승인 조건 확인 포함 ({ui.esc(cond_of_iq(s, wid))})' if cond_of_iq(s, wid) else ""))
                if st.button("소명 요청 완료 → 소명대기 · 이 건 소명 회신으로", pri=True, key=f"iq-send-{wid}",
                             disabled=role != w["assignee"], busy=True):
                    raise Submit({"work_id": wid, "decision": "요청 발송", "decided_by": role, "items": "",
                                  "condition": "", "note": "", "form": "c19"},
                                 f"work_item#{wid}", f"{wid} 소명 요청서 발송 ({role}, 화면)",
                                 then={"url": "/inquiries/reply", "reply_iq": wid, "reply_focus": True})
            elif not _got:
                st.markdown(f'{ui.chip("회신 대기", "yel")} {ui.esc(d["발송일"])} 발송 · 회신 기한 {ui.esc(w["due_date"] or "-")} · '
                            '회신이 오면 소명 회신 탭에서 증빙을 넣습니다')
            if _got:
                st.markdown(f'{ui.chip("회신 들어옴", "grn")} 질문 {len(d.get("questions", []))}개 중 '
                            f'{sum(q["status"] == "답함" for q in d.get("questions", []))}개 답함 · 검토를 기다립니다')
                if st.button("회신 검토하고 결정 ▸", pri=True, key=f"iq-review-{wid}"):
                    go_work(S, wid, iq_review=True)
    if iq_review and is_open:
        if st.button("← 소명 회신으로", key=f"iq-back-{wid}"):
            go(S, "/inquiries/reply")
    if iq_hide and S.get("iq_pick"):
        if back_slot.button("← 소명 요청 목록", key=f"iq-list-{wid}"):
            go(S, "/inquiries")
    if kind == WorkKind.소명요청 and d.get("questions") and not iq_hide:
        item_view.reply_panel(st, ui.name(w), d, {i["id"]: i for i in (j or {}).get("items", [])}, attachments.display)
    _items_out = st.container()
    _dec_slot = st.empty()
    hide_dec = iq_hide or sub_wait or it_open
    if it_open or ar_det:
        _head_ph.clear()
    ar_open = kind == WorkKind.채권협의 and is_open and d.get("단계") != "확인 대기"  # 채권 검토는 ar.py가 2단으로 그림
    with (_dec_slot.container() if hide_dec else R_box if two else st.container(border=not ar_open)):
        if two and one_grp:  # 12/10 건수·합산은 머리 칩에 있어 결정 칸에서 뺌 (제목은 아래 '결정' 고르기와 겹침)
            pass
        elif two:
            st.markdown(item_view.decide_head([("대상", f"{n}건", (f"{grp_id} 합산" if one_grp else "장려금")),
                                               ("합산 금액", ui.man(amt), f"{amt:,.0f}원")]))
        elif is_open and not ar_open:
            st.markdown(f'<div class="w-q">{ui.esc(q)}</div>')
        items_slot = (_items_out if it_open else t_items if two else st.container() if kind == WorkKind.승인 and is_open else None)
        evid_slot = t_fact if two else st.container() if kind == WorkKind.승인 else None
        merged = None
        settle_ = settle_all
        bullets = []
        if j:
            if brief:
                bullets = [brief.get("요약", "")] + list(brief.get("규칙상 사실", [])) + list(brief.get("참고 신호", []))
            else:
                bullets = [x.strip() for x in j["summary"].rstrip(".").split(";") if x.strip()]
            bullets += [(f"필요 자료: {x}" if kind == WorkKind.승인 else f"확인할 점: {x}") for x in j.get("missing_info", [])]
        if j and kind == WorkKind.승인:
            rec = j["recommendation"]
            marked = set(ui.risk_lines(facts, risk)) if risk else set()
            sit = ui.rule_situation(facts)
            rule_li = "".join(
                f"<li>{ui.esc(x)}" + (" <span class=w-small>· 영업임원 확인 사유</span>" if stage == "상신" and x in marked else "")
                + (f"<div class=w-small>필요 증빙: {ui.esc(ui.evidence_for(x))}</div>" if ui.evidence_for(x) else "") + "</li>"
                for x in sit)
            md = ui.esc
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
            if settle_:
                if two and grp_two:
                    _tiles_c.markdown(_settle_card(settle_, ag_names, group=True))
                else:
                    (t_ai if two else evid_slot).markdown(_settle_card(settle_, ag_names, narrow=two))  # 그룹 결재는 첫 탭(AI 브리핑)에
            if two:
                evid_slot.markdown(ui.sec("시스템 규칙 판정", "규칙이 바닥선 · AI 추천은 그 위에서"))
                ai_box = evid_slot
            else:
                merged = evid_slot.expander("근거 모아 보기 — 시스템 판정 위험 · AI 확인 결과 · 부서 신호 종합 (펼쳐서 보기)")
                ai_box = merged
            ai_box.markdown(
                f'<div class="w-ai" style="border-left:4px solid #8a8a85"><details class="rb"><summary>'
                f'<b>시스템 규칙 추천: {ui.esc(rec)}</b> <span class="w-small">{ui.esc(short)} ▸</span></summary>'
                f'<ul>{rule_li}</ul>'
                f'<div class="w-small" style="margin-top:4px">{ui.esc(ui.rule_why(facts, rec))}</div>'
                f'<details style="margin-top:8px"><summary><b>규칙 판단 근거</b> <span class="w-small">▸</span></summary>'
                f'<ul>{basis}</ul>{extra}'
                f'<div class="w-small">근거 규칙 {ui.esc(", ".join(j["rules"]))} · 기록 {ui.esc(r["ai_id"])}</div></details>'
                f'</details></div>')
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
                    st_ = "보류됨(소명 중)" if held else (o["decision"] or "결재 전")
                    other_nm = ag_names.get(other, other)
                    href = f'/open/{o["work_id"]}?as={role}'
                    links.setdefault(f_["agency"], []).append(
                        f'상대 {ui.who(other, ag_names)} → {ui.esc(ui.readable(o["title"]))} · {ui.esc(st_)} · '
                        f'<a href="{href}" target="_self">{ui.esc(other_nm)} 결재 열기 →</a>')
            if two:
                from w07 import rollforward
                _fd = final.get("decision") or rec
                _fd = "조건부 승인" if ui.key(_fd or "") == "조건부승인" else _fd
                _cnd = [c_ for c_ in (j or {}).get("conditions", [])] if ui.key(_fd or "") == "조건부승인" else []
                _cond = (("조건: " + ", ".join(_cnd) + "<br>") if _cnd else "") + ui.esc(ui.named(final.get("why") or ui.rule_why(facts, rec), ag_names))[:220]
                _facts = d.get("사실 확인") or []
                _members = sorted({l_["agency_id"] for l_ in lines})
                _known = [b_ for b_ in (brief.get("규칙상 사실") or bullets[1:] if j else []) if b_][:8]
                _fold = ("<ul class='w-small'>" + "".join(f"<li>{ui.esc(ui.named(b_, ag_names))}</li>" for b_ in _known) + "</ul>"
                         + (rollforward.mini_html(_members, ("장려금", "채권"), "장려금·채권 증감 (1~6월, 천원)") if len(_members) <= 6 else ""))
                from w07 import item_view as _iv                   # 12/09: 부정 진단 신호·정산 지표와 겹치는 확인할 점은 브리핑에서 뺌
                _fx = [f_["text"] for f_ in _facts if not _iv.overlaps_panels(f_["text"])]
                if grp_two:  # 12/10 머리 칩(합산 > 한도)과 같은 줄 · 자동 보류와 같은 연체 줄은 뺌
                    _fx = [x_ for x_ in _fx if "결재 대상" not in x_ and "연체" not in x_]
                t_ai.markdown(ui.brief_html(_fd, _cond, ui.finding_points(_iv.brief_points(pt_items), ag_names, _fx),
                                            [(f"확인된 사실 {len(_known)}개 · 장려금·채권 이력", _fold)],
                                            note="추천만 · 결정은 사람" if grp_two else f"규칙 추천 {rec}이 바닥선 · 추천만, 결정은 사람"))
                if links:
                    evid_slot.markdown("<div class='w-small'><b>관련 결재</b><ul>" + "".join(f"<li>{x}</li>" for v_ in links.values() for x in v_)
                                       + "</ul></div>")
                _sg = s.one("SELECT result_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
                _nsig = len([u_ for u_ in json.loads(_sg["result_json"]) if u_["level"] != "낮음"]) if _sg else 0
                merged = (_more_c if grp_two else t_ai).expander(f"부서 신호 {_nsig}건 — 다른 부서만 아는 사실")
            else:
                ai_box.markdown(ui.points_html(pt_row, ag_names, final, links))
        elif j and j.get("report"):  # C4 사후검토: AI 확인할 점 → AI 추천 → (접은) 보고서 PDF
            rep_ = j["report"]
            _f = json.loads(r["facts_json"]) if r else {}
            _stmt = _f.get("statement") or {}
            _rel = _f.get("relation") or []
            # 12/09 '1~5월 권한 미달 지급' 줄은 요약 칸 '대상'과 같아 뺌 · D1·D3 같은 내부 코드도 뺌
            _risk = [("승인 당시 관련자 여부", "확인 불가 — 승인 당시 마스터 이력 없음"
                      + (f" · 결재 부서 진술: 관계 인지 '{_stmt['관계 인지']}'(증빙 아님)" if _stmt.get("관계 인지") not in (None, "기록 없음") else "")),
                     ("승인 요청의 그룹 합산액", "원본 기록 없음"
                      + (f" · 결재 부서 진술: '{_stmt['합산액 기재']}'(증빙 아님)" if _stmt.get("합산액 기재") not in (None, "기록 없음") else ""))]
            pr_dec = is_open and stage == "결정"  # 영업임원이 결정하는 단계만 추천을 펼쳐 둠
            _ok = [f"{q_['work_id']} {q_['id']} " + (f"({q_['연결']}) " if q_.get("연결") else "") + (q_["answer"] or "")[:90]
                   for q_ in _rel if q_["status"] == "답함" and not pr_dec]  # 결정 단계는 아래 '관계 회신' 칸에 같은 답이 있음
            _rok = [q_ for q_ in _rel if q_["status"] == "답함" and (q_["answer"] or "").strip()]
            _ok += [x for x in rep_.get("다른 업무에서 확인된 정보", []) if not x.startswith("부서 신호")
                    and not any(x.startswith(q_["work_id"] + " ") and q_["answer"].strip()[:30] in x for q_ in _rok)][:4]
            _sig = [x.split("부서 신호 · ", 1)[1] for x in rep_.get("다른 업무에서 확인된 정보", []) if x.startswith("부서 신호")]
            _tot = f"{int(_f.get('total', amt)):,}원"
            _sig = [x for x in _sig if _tot not in x]  # 대상 건수·금액을 다시 적은 줄은 뺌
            _sig_li = "".join(f"<li>{ui.esc(ui.named(x, ag_names))}</li>" for x in _sig[:6])
            _pg = ui.RISK_STYLE["지급 적정성 위험"]
            _card_open, _card_close = (('<details class="w-card"><summary><b>결정 전 AI 확인할 점</b> <span class="w-small">펼쳐서 보기 ▸</span></summary>', '</details>')
                                       if not is_open else
                                       ('<div class="w-card"><div class="w-card-hd"><b>AI 확인할 점</b> <span class="w-small">이미 지급된 1~5월 건</span></div>', '</div>'))
            st.markdown(
                _card_open
                + "".join(f'<div class="w-sig"><span class="w-chip" style="{_pg};font-weight:600">지급 적정성 위험</span> '
                          f'<b>{ui.esc(a_)}</b><div class="w-small">{ui.esc(b_)}</div></div>' for a_, b_ in _risk)
                + (f'<div class="w-sig"><span class="w-chip w-grn">확인된 것</span> <b>1~5월 관계 회신·다른 업무에서 확인</b>'
                   f'<ul class="w-small">{"".join(f"<li>{ui.esc(ui.named(x, ag_names))}</li>" for x in _ok)}</ul></div>' if _ok else
                   "")  # 12/09 '아직 없음'은 위 질문 문장('회신을 기다리는 중')과 같아 뺌
                + ((f'<details class="w-sig"><summary><span class="w-chip w-gry">부서 신호 {len(_sig[:6])}건</span> '
                    f'<span class="w-small">펼쳐서 보기 ▸</span></summary><ul class="w-small">{_sig_li}</ul></details>')
                   if _sig else "")
                + _card_close)
            _rec_chips = (f'{ui.chip("사실 정확도 " + r["fact_conf"], ui.conf_color(r["fact_conf"]))}'
                          f'{ui.chip("권고 확신 " + r["rec_conf"], ui.conf_color(r["rec_conf"]))}'
                          f'{ui.chip("검증 " + r["verdict"], "grn" if r["verdict"] == "통과" else "yel" if r["verdict"] == "사람 확인" else "red")}')
            _rec_txt = f'<div style="margin-top:4px">{ui.esc((rep_.get("권고") or "").split(" — ", 1)[-1][:220])}</div>'
            if not pr_dec:  # 결정하는 단계가 아니면 추천은 위 요약 칸에 두고 근거는 접음
                st.markdown(f'<details class="w-ai"><summary><b>AI 추천 근거</b> <span class="w-small">{ui.esc(j["recommendation"])} · 펼쳐서 보기 ▸</span></summary>'
                            f'<div style="margin-top:6px">{_rec_chips}</div>{_rec_txt}</details>')
            else:
                st.markdown(
                    f'<div class="w-ai"><b>AI 추천: {ui.esc(j["recommendation"])}</b> {_rec_chips}{_rec_txt}</div>')  # 12/09 '추천만 · 결정은 사람'·'사후 승인은…' 문장 뺌 (위 요약 칸·아래 결정 안내와 겹침)
            _prpdf = pdfdoc.md_to_pdf(report.post_review_report(s, wid))
            st.download_button("사후검토 보고서 PDF 내려받기",
                               _prpdf, file_name=f"사후검토보고서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"prr-{wid}")
            with st.expander("사후검토 보고서 미리보기", expanded=False):
                pdfdoc.show_preview(st, _prpdf)
        elif j and not ar_open:
            st.markdown(
                f'<div class="w-ai"><b>AI 추천: {ui.esc(j["recommendation"])}</b> '
                f'{ui.chip("사실 정확도 " + r["fact_conf"], ui.conf_color(r["fact_conf"]))}'
                f'{ui.chip("권고 확신 " + r["rec_conf"], ui.conf_color(r["rec_conf"]))}'
                f'{ui.chip("검증 " + r["verdict"], "grn" if r["verdict"] == "통과" else "yel" if r["verdict"] == "사람 확인" else "red")}'
                f'<ul>{"".join(f"<li>{ui.esc(b)}</li>" for b in bullets[:6] if b)}</ul>'
                + (f'<div class="w-small">권고 근거: {ui.esc(brief["권고"])}</div>' if brief.get("권고") else "")
                + '</div>')
            if facts.get("options"):
                st.markdown("**선택지별 결과** <span class='w-small'>(시스템 계산)</span>")
                st.markdown('<ul>' + "".join(f"<li><b>{ui.esc(o['choice'])}</b> — {ui.esc(o['result'])}</li>" for o in facts["options"]) + '</ul>')
            with st.expander(f"AI 판단 근거 (검증 결과 {sum(c['ok'] for c in v['checks'])}/{len(v['checks'])} 통과)"):
                if brief:
                    st.markdown(f"**왜 왔는지** — {brief.get('왜 왔는지', '')}")
                    if brief.get("연결 경로"):
                        st.markdown("<p><b>연결 경로</b></p><ul>" + "".join(f"<li>{ui.esc(x)}</li>" for x in brief["연결 경로"]) + "</ul>")
                if j.get("counter"):
                    st.markdown("<p><b>반대 해석 (G33)</b></p><ul>" + "".join(f"<li>{ui.esc(t)}</li>" for t in j["counter"]) + "</ul>")
                if j.get("limits"):
                    st.markdown("<p><b>자료 한계</b></p><ul>" + "".join(f"<li>{ui.esc(t)}</li>" for t in j["limits"]) + "</ul>")
                st.markdown("**검증 결과**")
                for c in v["checks"]:
                    st.markdown(ui.check_line(c))
                st.markdown("<p><b>신뢰도 이유</b></p><ul>" + "".join(f"<li>{ui.esc(t)}</li>" for t in v["reasons"]) + "</ul>")
                st.caption(f"근거 규칙 {', '.join(j['rules'])} · 검사 규칙 {v['prompt_version']} · AI 기록 {r['ai_id']} · "
                           f"입력 기록 {r['input_key']} · 신뢰도는 AI 자기 평가가 아니라 검사 결과로 코드가 계산")

        ar_view.render_signals(st, s, wid, ag_names, kind.value, box=merged)
        rd = t_ai or st
        if d.get("불인정"):
            rd.markdown('<div class="w-ai" style="border-left:4px solid #c0392b"><b>소명 불인정으로 돌아온 건</b><ul>'
                        + "".join(f'<li>{ui.esc(r_)} — {ui.esc(x["소명"])} 불인정 ({ui.esc(x["날짜"])}): {ui.esc(x["사유"] or "")}'
                                  + (" <b>· 반려 또는 회사 직접 확인 조건부 승인만</b>" if x.get("정보변경") else "") + "</li>"
                                  for r_, x in sorted(d["불인정"].items()))
                        + '</ul><div class="w-small">불인정은 반려가 아닙니다. 정보변경 건은 같은 서류를 다시 받는 재보류 대신, '
                          '회사가 직접 확인(은행 예금주 조회·대표자 확인)하는 조건을 걸어 승인하거나 반려합니다 (G40).</div></div>')
        sub = d.get("상신")
        if sub:
            op_chip = (ui.chip("브리핑에 " + sub["의견"], "grn" if sub["의견"] == "동의" else "yel")
                       if sub.get("의견") in config.OPINIONS else "")
            empty = ("(규칙 도입 전 상신이라 의견·판단 기록이 없습니다)" if (sub.get("의견") or "").startswith("기록 없음")
                     else "(의견 없음)")
            if sub.get("이해충돌") and not (kind == WorkKind.사후검토 and is_open):  # 열려 있으면 위 이해충돌 안내 띠와 같음
                op_chip += ui.chip(config.POST_CONFLICT, "red")
            if sub.get("AI 초안"):
                op_chip += ui.chip("AI 초안 " + sub["AI 초안"], "yel" if sub["AI 초안"] == "그대로" else "gry")
            rd.markdown(f'<div class="w-ai" style="border-left:4px solid #8a8a85"><b>영업지원팀 상신 의견</b> {op_chip}'
                        f'<span class="w-small"> {ui.esc(d.get("상신일", ""))}</span>'
                        f'<div>{ui.esc(sub["판단"]) or empty}</div></div>')
        if d.get("단계") == "보류" and d.get("보류"):
            h = d["보류"]
            rd.markdown(f'<div class="w-ai" style="border-left:4px solid #d4a017"><b>결재 보류</b> '
                        f'{ui.chip("원본: " + h.get("원본 대응", ""), "gry")}'
                        f'<div>사유: {ui.esc(h.get("사유") or "")}</div><div>확인할 내용: {ui.esc(h.get("확인할 내용", ""))}</div>'
                        f'<div class="w-small">{ui.esc(h.get("결정자", ""))} · {ui.esc(h.get("날짜", ""))} · 소명 {ui.esc(", ".join(h.get("소명", [])))}</div></div>')
        def _ar_submit(payload: dict, reason: str) -> None:
            raise Submit(payload, f"work_item#{payload['work_id']}", reason)
        if kind == WorkKind.채권협의 and is_open and d.get("단계") != "확인 대기":
            from . import ar as _ar
            _ar.render_ar_review(st, S, s, w, d, role, ag_names, _ar_submit)
        elif kind == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK and is_open:
            from . import ar as _ar
            _ar.render_plan_check(st, S, s, w, d, role, ag_names, _ar_submit, today)
        elif is_open and kind == WorkKind.소명요청 and post_only(d) and not allowed_decisions(w):
            _prs = sorted({q_["사후검토"] for q_ in d.get("questions", [])})
            st.info(f"이 소명은 1~5월 사후검토({', '.join(_prs)})용입니다. 회신 판단은 **영업임원이 사후검토 결정에서 함께** 합니다. "
                    "영업지원팀은 요청서 발송과 회신 입력만 하고, 결정이 나면 이 소명은 자동으로 닫힙니다.")
        elif is_open and not allowed_decisions(w) and kind == WorkKind.사후검토:
            pass  # 12/09 위 질문 문장('회신을 기다리는 중')과 같아 뺌
        elif is_open and not allowed_decisions(w):
            st.info("지금은 결정할 단계가 아닙니다. " + ("소명 회신이 끝나면 같은 결재자에게 다시 돌아옵니다." if stage == "보류"
                                                    else "관계 확인 회신이 오면 영업임원 결정 단계로 넘어갑니다."))
        elif is_open:
            st.markdown('<div style="height:2.5rem"></div>')
            if role != w["assignee"]:
                st.warning(f"이 작업의 담당은 **{w['assignee']}**입니다. 지금 사용자 {role}이(가) 결정하면 시스템이 권한 검사로 거부합니다. "
                           "오른쪽 위에서 역할을 바꾸세요.")
            choices = [x.value for x in allowed_decisions(w)]
            if kind == WorkKind.소명요청 and not d.get("correction_events"):
                choices = [c_ for c_ in choices if ui.key(c_) != "관계해소상신"] or choices
            if kind == WorkKind.소명요청 and ui.run_line(d, today):
                st.caption(ui.run_line(d, today))
            if kind == WorkKind.소명요청 and not ui.replied(d):
                st.caption("회신이 오기 전에도 '추가자료 요청' 등 결정은 할 수 있지만, 보통은 회신을 받은 뒤 결정합니다.")
            opinion = ""
            if stage == "상신" and risk and kind != WorkKind.사후검토 and not (two and one_grp):  # 사후검토는 위 이해충돌 안내와 같은 내용 · 그룹 결재는 의견 초안 안에
                quoted = ", ".join(f"‘{ui.esc(x)}’" for x in ui.risk_lines(facts, risk))
                st.markdown(f"**영업임원이 특히 볼 점** — 규칙 추천의 {quoted}. <span class='w-small'>의견은 선택입니다</span>")
            if kind == WorkKind.사후검토 and stage == "결정":  # B안: 회신 판단 = 이 결정
                _rel = json.loads(r["facts_json"]).get("relation", []) if r else []
                with st.expander(f"1~5월 관계 회신 {len(_rel)}개 — 이 결정이 회신 판단을 겸합니다 (사후 승인·회수 협의 = 회신 인정, 소명 자동 종료)",
                                 expanded=True):
                    for q_ in _rel:
                        st.markdown(f"<div class='w-small'><b>{ui.esc(q_['work_id'])} {ui.esc(q_['id'])}</b> "
                                    + (f"<span class='w-chip w-blu'>{ui.esc(q_['연결'])}</span> " if q_.get("연결") else "")
                                    + f"{ui.esc(ui.named(q_['text'], ag_names))}</div>"
                                    f"<div style='margin:2px 0 8px 10px'>{ui.esc(q_['answer'] or '(답 없음)')}"
                                    f"<div class='w-small'>증빙: {ui.esc(', '.join(q_['files']) or '없음')}</div></div>")
                    if not _rel:
                        st.caption("관계 회신이 없습니다. 추가 확인 요청을 고르면 다시 묻습니다.")
            checked = []
            if stage in ("승인", "결정") and d.get("사실 확인"):
                if not two:
                    st.markdown("<div class='w-small'>" + "<br>".join("· " + ui.esc(re.sub(r"\s*\((?:D|G)\d+(?:·(?:D|G)\d+)*\)", "", ui.named(f["text"], ui.NAMES)))
                                                    for f in d["사실 확인"])
                                + "</div>")
                if st.checkbox("확인할 점과 사실을 확인함" + (f" ({len(d['사실 확인'])}개 · AI 브리핑 탭)" if two else f" ({len(d['사실 확인'])}개)"),
                               key=f"chk-{wid}-all"):
                    checked = [f["id"] for f in d["사실 확인"]]
            f_items = final.get("items", []) if final else []
            want3 = [i["rebate_id"] for i in f_items if i["stage"] == 3 and i.get("rebate_id")]
            want2 = {i["rebate_id"]: i["condition"] for i in f_items if i["stage"] == 2 and i.get("rebate_id")}
            f_dec = "상신" if stage == "상신" else final.get("decision") or None
            f_idx = next((k for k, c in enumerate(choices) if f_dec and ui.key(c) == ui.key(f_dec)), None)
            if f_idx is None and kind in (WorkKind.소명요청, WorkKind.사후검토, WorkKind.승인):
                _ai = (j or {}).get("recommendation") if r else None
                f_idx = (0 if len(choices) == 1 else
                         next((k for k, c in enumerate(choices) if _ai and ui.key(c) == ui.key(_ai)), None))
            normal_batch = (kind == WorkKind.승인 and stage != "상신"
                            and any(x_ in w["title"] for x_ in ("정상 일괄", "영업지원팀 예외")))
            if normal_batch:
                decision = choices[f_idx] if f_idx is not None else ("승인" if "승인" in choices else None)
            elif pr_sub and len(choices) == 1:  # 고를 게 하나뿐이면 선택지는 숨기고 그 값으로
                decision = choices[0]
            else:
                decision = st.radio("결정", choices, index=f_idx, horizontal=True, key=f"dec-{wid}")
            if pr_sub and decision == "상신":
                st.caption("상신하면 대표자에게 1~5월 관계 확인 요청이 함께 나갑니다 (6월 소명이 열려 있으면 같은 회신으로 묻습니다).")
            elif kind != WorkKind.승인:
                st.caption(consequence)
            if kind == WorkKind.승인 and decision in ("보류", "조건부 승인"):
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
            item_cond = {}
            group_mode = bool(kind == WorkKind.승인 and not normal_batch and lines and stage != "상신"
                              and len({evals[l_["rebate_id"]]["group_id"] or "" for l_ in lines}) == 1
                              and evals[lines[0]["rebate_id"]]["group_id"])
            if group_mode:
                want2, want3 = {}, []
            if kind == WorkKind.승인 and decision and decision not in ("반려", "보류"):
                no_hold = {r_ for r_, x in d.get("불인정", {}).items() if x.get("정보변경")}
                finds = ({f_["agency"]: f_ for f_ in json.loads(pt_row["findings_json"] or "[]")}
                         if pt_row and pt_row["status"] in ("AI", "저장한 답") else {})
                for i_ in f_items:
                    if i_.get("floor") and i_["agency"] not in finds:
                        finds[i_["agency"]] = {"agency": i_["agency"], "kind": i_["kind"], "point": i_["limit_why"],
                                               "evidence": "지급일 기준 90일 초과 예상 (규칙은 오늘 기준이라 아직 걸리지 않음)",
                                               "check": "채권관리팀 연체 보류 확인 필요"}
                dept_of, ar_line = {}, {}
                sg_ = s.one("SELECT facts_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
                for u_ in (json.loads(sg_["facts_json"]).get("단위", []) if sg_ else []):
                    for dn_, ls_ in u_["cards"].items():
                        for l_ in ls_:
                            m0_ = re.match(r"^(D-\d{3}) 미회수 ", l_["text"])
                            if m0_:  # 12/09 묶음 표: 눈에 띄는 줄이 아니어도 채권 숫자(연체일·배수)는 읽음
                                ar_line[m0_.group(1)] = l_["text"]
                            if l_["notable"]:
                                m_ = re.match(r"^(D-\d{3})", l_["text"])
                                for a_ in ([m_.group(1)] if m_ else u_["members"]):
                                    dept_of.setdefault(a_, []).append((dn_, ui.named(l_["text"], ag_names)))
                kinds_ = {}
                for f_ in (json.loads(pt_row["findings_json"] or "[]") if pt_row and pt_row["status"] in ("AI", "저장한 답") else []):
                    kinds_.setdefault(f_["agency"], []).append(f_.get("kind"))
                for i_ in f_items:
                    if i_.get("agency") and i_.get("kind"):
                        kinds_.setdefault(i_["agency"], []).append(i_["kind"])
                grp_sub = bool(stage == "상신" and one_grp)
                ctx_ = {"dept": dept_of, "ar_line": ar_line, "items": {i_["rebate_id"]: i_ for i_ in f_items if i_.get("rebate_id")}, "kinds": kinds_,
                        "group": group_mode, "hold": _hold_planned(s, claim_ids),
                        "settle": settle_warn, "diag": diag_sig,
                        "settle_rows": {r_["agency"]: r_ for r_ in (settle_all or {}).get("rows", [])}}
                if group_mode:
                    no_hold = set(claim_ids)
                with (items_slot if items_slot is not None else st.container()):
                    with st.container(border=True):
                        from . import items as _items
                        hold, reject, item_cond = _items.render_items(
                            st, S, wid, lines, evals, ag_names, finds, want2, want3,
                            allow_cond=kind == WorkKind.승인 and stage != "상신" and decision != "상신" and not group_mode,
                            allow_reject=kind == WorkKind.승인 and not group_mode, no_hold=no_hold, flags_fn=ui.flags, won_fn=ui.won,
                            decision=decision, ctx=dict(ctx_, submit_mode=False, confirm=grp_sub))
            ack = True
            if kind == WorkKind.승인 and decision and (decision not in ("반려", "보류", "상신") or (decision == "상신" and one_grp)):
                ack = S.get(f"itst-{wid}", {}).get("all_ok", True)
            if kind == WorkKind.승인 and decision:
                n_all = len(claim_ids)
                n_hold, n_rej, n_cond = len(hold), len(reject), len([r_ for r_ in item_cond if r_ not in hold])
                ar_wait = [r_ for r_ in claim_ids if r_ not in hold and r_ not in reject and r_ not in item_cond
                           and engine_flag_ar in (evals.get(r_, {})["flags"] or "")]
                n_now = n_all - n_hold - n_rej - n_cond - len(ar_wait)
                parts = []
                if decision == "승인":
                    parts = ([f"바로 지급예정 {n_now}곳"] if n_now else []) + ([f"건별 조건 {n_cond}곳은 조건 확인 뒤 지급"] if n_cond else []) \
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
                        for lab, ids_, col, why in groups) + '</div>')
                if not (two and one_grp and decision == "상신"):  # 상신은 단추 이름에 있음
                    st.caption("결과: " + " · ".join(parts))
            items_differ = bool(final.get("decision")) and decision not in (None, "반려", "보류") and (
                set(hold) != set(want3) or (stage != "상신" and set(item_cond) != set(want2)))
            differs = differs or items_differ
            condition = ""
            if decision and ui.key(decision) == "조건부승인":
                default = [c for c in (j or {}).get("conditions", []) if c in config.CONDITION_OPTIONS]
                picked = st.multiselect("조건 (목록에서 선택, G34)", list(config.CONDITION_OPTIONS), default=default, key=f"cond-{wid}")
                st.caption("채권 협의 완료는 이미 지급 조건이라 조건으로 넣지 않습니다(시스템이 막음). 이행 기한 10영업일.")
                c1, c2 = st.columns(2)
                etc = c1.text_input("기타 조건 (선택)", key=f"etc-{wid}", placeholder="예: 거래 확인서 제출")
                etc_ok = c2.text_input("기타 조건의 충족 기준", key=f"etcok-{wid}", placeholder="예: 대표자 서명 원본")
                parts = list(picked) + ([f"기타: {etc} / 충족 기준: {etc_ok}"] if etc.strip() else [])
                condition = "; ".join(parts)
            draft = ""
            need_note = differs or bool(hold or reject) or ui.key(decision or "") in {
                "반려", "보류", "인정", "불인정", "미이행", "관계해소상신", "관계해소확인", "관계해소불인정",
                "회수협의", "추가확인요청", "회수결과기록", "소명필요", "문제없음"}
            stmt_sum = stmt_known = ""
            if kind == WorkKind.사후검토 and decision == "상신":  # 판단 대신 당시 사실 진술
                st.markdown("**당시 사실 진술** <span class='w-small'>판단이 아니라 그때 있었던 일을 적습니다 · 증빙 아님</span>")
                c1_, c2_ = st.columns(2)
                stmt_sum = c1_.radio("승인 요청서에 그룹 합산액이 적혀 있었나", list(config.POST_STMT_SUM), index=None,
                                     horizontal=True, key=f"stsum-{wid}") or ""
                stmt_known = c2_.radio("당시 세 곳이 관련자인 줄 알았나", list(config.POST_STMT_KNOWN), index=None,
                                       horizontal=True, key=f"stknown-{wid}") or ""
                note = st.text_area(f"당시 경위 (필수, {config.RISK_NOTE_MIN}자 이상)", key=f"note-{wid}", height=80,
                                    placeholder="예: 대리점별 승인 요청만 올라와 합산을 보지 못하고 대리점 단위로 전결함")
                st.caption(f"{len(note.strip())}자")
            elif stage == "상신" and decision == "상신":
                label = "덧붙일 의견 (선택)"
                draft = final.get("why", "") if final else ""
                if draft:
                    label = "덧붙일 의견 (선택 — AI 초안을 채워 두었습니다)"
                with (st.expander(f"영업임원에게 덧붙일 의견 (선택" + (f" · AI 초안 {len(draft)}자)" if draft else ")"))
                      if two and one_grp else st.container()):  # 12/10 그룹 결재: 의견은 접어 둠 (초안은 그대로 채워짐)
                    note = st.text_area(label, value=draft, key=f"note-{wid}", height=90,
                                        placeholder="여기 적은 판단은 영업임원 화면에 '영업지원팀 상신 의견'으로 따로 보입니다.")
                    st.caption(f"{len(note.strip())}자")
            else:
                _whys = ""
                if normal_batch:
                    _by = {l_["rebate_id"]: l_ for l_ in lines}
                    _whys = " / ".join(f'{ag_names.get(_by[r_]["agency_id"], r_)}: {x_}'
                                       for r_, x_ in S.get(f"itst-{wid}", {}).get("why", {}).items() if x_ and r_ in _by)
                label = "사유 (필수" + (f" — {rec_name}과 다르게 골랐습니다" if differs else "") + ")" if need_note else "사유 (선택)"
                if _whys:
                    st.caption("건별 사유: " + _whys)
                note = (st.text_input(label, key=f"note-{wid}", placeholder=f"{rec_name}과 다르게 고르거나 보류·반려·인정할 때는 필수")
                        if (need_note and not _whys) or not (normal_batch or two) else "")
                note = " / ".join(x_ for x_ in (_whys, note.strip()) if x_)
            extend = None
            if kind == WorkKind.에스컬레이션 and d.get("type") != "관계해소":
                extend = st.date_input("원래 작업 기한 연장일 (선택)", key=f"ext-{wid}") or None
                pd_ = json.loads(s.work(w["parent_work_id"])["detail"]) if w["parent_work_id"] else {}
                if pd_.get("회차 마감"):
                    late = extend and date.fromisoformat(extend) > date.fromisoformat(pd_["회차 마감"])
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
                _ln = S.get(f"itst-{wid}", {}).get("left_n")
                why_blocked.append((f"확인 필요 {_ln}건 남음" if _ln else "확인 필요한 건이 남음")
                                   + (" ('건별 확인' 탭의 빨간 [확인])" if two and one_grp else " ('건별 처리' 탭의 빨간 [확인])" if two else " (위 건별 처리의 빨간 [확인])"))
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
            go_label = (f"영업임원에게 상신 ({len(claim_ids)}건) →" if decision == "상신" and two and one_grp else
                        "결정 제출 — 영업임원에게 상신 →" if decision == "상신" else
                        f"결정 제출 (그룹 {len(lines)}건) →" if group_mode else
                        f"결정 제출 ({len(claim_ids)}건) →" if kind == WorkKind.승인 else "결정 제출 →")
            auto_ = normal_batch and S.get("nb_auto") == wid
            if auto_:
                S["nb_auto"] = None  # 한 번만 (막히면 결정 칸이 그대로 보이고 사람이 단추로 제출)
            if (auto_ and not why_blocked) or st.button(go_label, key=f"go-{wid}", pri=True, disabled=bool(why_blocked), busy=True):
                items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
                if items and decision != "반려":
                    items += ";*=통과"
                raise Submit({"work_id": wid, "decision": decision, "decided_by": role, "items": items,
                              "condition": condition, "note": note, "extend_to": extend or "",
                              "opinion": opinion or "", "checked": ";".join(checked), "form": "c19", "check": check,
                              "item_conditions": ";".join(f"{k}={v_}" for k, v_ in item_cond.items()),
                              "draft": draft if stage == "상신" and decision == "상신" else "",
                              **({"stmt_sum": stmt_sum, "stmt_known": stmt_known} if stmt_sum else {})},
                             f"work_item#{wid}", f"{wid} {decision} ({role}, 화면)",
                             then=({"url": "/inquiries/done", "done_iq": wid}
                                   if kind == WorkKind.소명요청 and decision != "추가자료 요청" else None))
            if two and decision and (differs or not one_grp):  # 12/10 그룹 결재는 다를 때만
                st.markdown(f'<div class="w-small" style="margin-top:4px">{ui.chip("AI 추천과 다름" if differs else "AI 추천과 같음", "yel" if differs else "grn")}'
                            f' {rec_name} {ui.esc(ai_rec or "-")} · 이력에 남음</div>')
        elif w["decision"] and kind in (WorkKind.승인, WorkKind.채권협의, WorkKind.사후검토):
            _render_done(st, S, s, w, lines, ag_names, next_open(s, role, wid))
        elif w["decision"]:
            st.success(f"결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}"
                       + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))
        else:
            st.info(f"닫힌 작업입니다 ({w['status']}).")
    if hide_dec:
        _dec_slot.clear()

    # ---------- 근거: 건별 목록(접힘) · 이력
    listed_above = False
    corrections = [a for a in s.processor.corrections if a.event_id in set(d.get("correction_events") or [])]
    if d.get("reason") and kind in (WorkKind.사후검토, WorkKind.채권협의):  # 요약 칸과 같은 내용 → 접어 둠
        with st.expander("사유"):
            st.caption(d["reason"])
    elif d.get("reason"):
        st.caption(f"사유: {d['reason']}")
    with st.container(border=bool((d.get("questions") and not iq_hide) or corrections or "offset" in d)):
        if d.get("questions") and kind == WorkKind.소명요청:  # 질문별 내용은 위 '질문별 대조' → 증빙 원본만 한 칸에
            _refs = list(dict.fromkeys(f_ for q_ in d["questions"] for f_ in q_["files"] if attachments.is_ref(f_)))
            if _refs and not iq_hide:
                with st.expander(f"증빙 파일 원본 보기 ({len(_refs)}개)"):
                    for k_, item in enumerate(attachments.parse(";".join(_refs))):
                        data = attachments.read(item)
                        c1_, c2_ = st.columns([4, 1], vc=True)
                        c1_.markdown(f'📎 <b>{ui.esc(item["name"])}</b> <span class="w-small">{item["size"] // 1024 + 1}KB · {ui.esc(item["status"])} · '
                                     f'질문 {", ".join(q_["id"] for q_ in d["questions"] if any(item["sha256"] in f_ for f_ in q_["files"]))}</span>')
                        if data is not None:
                            c2_.download_button("내려받기", data, file_name=item["name"], mime=item["mime"], key=f"ev-{wid}-{k_}")
            if not iq_hide:
                st.download_button("소명 요청서 PDF (보낸 문서)", pdfdoc.md_to_pdf(report.inquiry_letter(s, wid)),
                                   file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"letter-{wid}")
        elif d.get("questions") and not iq_hide:  # G39 그룹 합본 소명: 질문마다 답함/미답
            ai_items = {i["id"]: i for i in (j or {}).get("items", [])}
            st.markdown(f'<div class="w-small">무엇을 물었나 · 질문 {len(d["questions"])}개 '
                        f'(답함 {sum(q["status"] == "답함" for q in d["questions"])}개)</div>')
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
                    + "</div>")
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
                            st.html(f'<pre class="st-text">{ui.esc(data.decode("utf-8", errors="replace")[:2000])}</pre>')
                        st.download_button("내려받기", data, file_name=item["name"], mime=item["mime"],
                                           key=f"dl-{wid}-{q['id']}-{k}")
            st.caption("결정 항목 = 이번 보류·정정을 풀지 판단하는 질문. 나머지는 6월 결재·사후검토가 함께 쓰는 참고 항목(G38)")
            st.download_button("소명 요청서 내려받기 (대리점 발송용 PDF)", pdfdoc.md_to_pdf(report.inquiry_letter(s, wid)),
                               file_name=f"소명요청서_{wid}_{today:%Y%m%d}.pdf", mime="application/pdf", key=f"letter-{wid}")
        if corrections:
            st.markdown('<div class="w-small">무엇이 바뀌었나</div>')
            names = {"representative": "대표자", "address": "주소", "bank_account": "정산계좌"}
            allv = list(session.dataset().agencies) + s.processor.corrections
            for a in corrections:
                prev = max((x for x in allv if x.agency_id == a.agency_id and x.valid_from < a.valid_from),
                           key=lambda x: x.valid_from, default=None)
                ev_row = s.one("SELECT occurred_at FROM event WHERE event_id=?", (a.event_id,))
                for k, nm_ in names.items():
                    if prev and getattr(prev, k) != getattr(a, k):
                        st.markdown(f'{nm_} <span class="w-old">{ui.esc(getattr(prev, k))}</span><br>'
                                    f'<b>{ui.esc(getattr(a, k))}</b>')
                st.caption(f"{ui.NAMES.get(a.agency_id, a.agency_id)} ({a.agency_id.replace('-', '‑')}) · 변경 {ev_row['occurred_at'] if ev_row else '-'} · 적용 {a.valid_from}")
        elif "offset" in d and kind == WorkKind.채권협의 and is_open:
            pass  # 채권 검토 화면의 대리점 카드에 이미 있음
        elif "offset" in d:
            pass  # 12/07 B+: 대리점별 상계 계산 표(R7) 숨김 — 2단계(A)에서 삭제
        else:
            listed_above = True
            has_result = any(l["result"] for l in lines)
            _hp_ = _hold_planned(s, [l["rebate_id"] for l in lines]) if kind == WorkKind.승인 else {}
            with st.expander(f"건별 목록 ({len(lines)}건)"):
                _df(st, [{"장려금": l["rebate_id"], "대리점": f'{ag_names.get(l["agency_id"], "")} ({l["agency_id"]})'.strip(), "금액": ui.won(l["amount"]),
                          "표시": ui.flags(evals[l["rebate_id"]]["flags"]), "현재 상태": l["cstatus"],
                          **({"보류 예정": f'{_hp_[l["rebate_id"]]:,}' if _hp_.get(l["rebate_id"]) else ""} if _hp_ else {}),
                          **({"건별 결과": l["result"] or ""} if has_result else {})} for l in lines], height=min(38 + 35 * len(lines), 260))
    if d.get("replies") and kind != WorkKind.소명요청:
        with st.expander(f"대리점 회신 원문과 증빙 파일 ({len(d['replies'])}건)"):
            for rp in d["replies"]:
                st.markdown(f"**{rp.get('date', '')}** {'(기한 후)' if rp.get('late') else ''} — {rp.get('text', '')}")
                st.caption("증빙: " + (", ".join(attachments.display(a) for a in rp.get("attachments", [])) or "없음"))
    if not listed_above:
        with st.expander(f"연결 건 전체 ({len(lines)}건, 판정 상세)"):
            _df(st, [{"장려금": l["rebate_id"], "대리점": l["agency_id"], "금액": ui.won(l["amount"]),
                      "그룹": evals[l["rebate_id"]]["group_id"] or "-", "그룹 합산": ui.won(evals[l["rebate_id"]]["group_sum"]),
                      "필요 승인권자": evals[l["rebate_id"]]["required_approver"], "판정 표시": evals[l["rebate_id"]]["flags"] or "-",
                      "현재 상태": l["cstatus"], "건별 결과": l["result"] or ""} for l in lines])
    hist = s.q("SELECT * FROM audit_log WHERE target_id=? OR (action='건별 결과' AND reason LIKE ?) ORDER BY log_id", (wid, f"{wid} %"))
    with st.expander(f"결재 이력 {len(hist)}줄"):
        _df(st, [{"업무일": h["biz_date"], "사건": h["event_id"], "행위자": f"{h['actor_type']}·{h['actor']}",
                  "행동": h["action"], "대상": h["target_id"], "결과": h["after"], "사유": h["reason"]} for h in hist])


# ------------------------------------------------------------------ 부품 (item_view의 Streamlit 부분을 옮김)
def _hold_planned(s, rids) -> dict[str, int]:
    """12/07 B+ 결재 목록의 '보류 예정' 표시: 이체 때 빠질 30일 초과 연체 보류액 (판단 아님, 결재와 무관하게 자동)."""
    proc = getattr(s, "processor", None)
    if proc is None:
        return {}
    out, plans = {}, {}
    for rid in rids:
        per = s.claim(rid)["period_ym"]
        if per not in plans:
            plans[per] = proc.hold_plan(per)
        h = proc.hold_of(rid, plans[per])[0]
        if h:
            out[rid] = h
    return out


def _diag_signals(lines: list) -> dict[str, list[str]]:
    """12/07 정상 일괄 결재: 부정 진단(채택 규칙 묶음)에서 신호가 하나라도 켜진 대리점 → ['한도 근접 2회', ...].
    신호 1개는 의심 후보가 아니라 '지켜볼 곳'이지만, 묶음에서 빼 건별로 확인하게 한다 (정황 ≠ 부정 판단, M6)."""
    from . import cycle
    if not lines:
        return {}
    try:
        res = cycle.month_rs(lines[0]["period_ym"], cycle.adopted())
    except Exception:  # noqa: BLE001 — 규칙 계산 원본이 없거나 검증 달이 아니면 신호 없이 그대로
        return {}
    names = {r_["id"]: r_["name"] for r_ in res["rules"]}
    mine = {l_["agency_id"] for l_ in lines}
    return {r_["id"]: [f'{names[k]} {c["txt"]}'.strip() for k, c in r_["cells"].items() if c["on"]]
            for r_ in res["rows"] if r_["id"] in mine and any(c["on"] for c in r_["cells"].values())}


def _settle(s, lines: list) -> dict | None:
    """12/07 영업지원팀 정산 지표 (docs/영업지원팀_정산지표.md §5). 원본이 없으면 None (화면은 카드를 빼고 그대로)."""
    from w07 import settle_metrics as sm
    if not lines or not sm.available():
        return None
    act = [l for l in lines if l["result"] != "제외"]
    hp = _hold_planned(s, [l["rebate_id"] for l in act])
    hold = {}
    for l in act:
        hold[l["agency_id"]] = hold.get(l["agency_id"], 0) + hp.get(l["rebate_id"], 0)
    try:
        return sm.table([(l["agency_id"], l["period_ym"], l["amount"]) for l in act], hold)
    except (FileNotFoundError, KeyError):
        return None


def _settle_card(t: dict, names: dict, narrow: bool = False, group: bool = False) -> str:
    """결재 화면 '정산 지표' 카드: 요약 다섯 칸 + 기준을 벗어난 곳만 빨간 표, 나머지는 접어 둠 (37건 결재가 무거워지지 않게)."""
    e, T = ui.esc, t["totals"]

    def pct(x, nd=1):
        return "-" if x is None else f"{x * 100:.{nd}f}%"

    rate_warn = sum(1 for r in t["rows"] if any(k == "장려율" for k, _ in r["warn"]))
    margin_warn = sum(1 for r in t["rows"] if any(k == "이익" for k, _ in r["warn"]))
    gap = T["amount"] - T["policy_amount"]
    lo, hi = T["order_range"]
    tiles = ui.tiles([
        ("① 장려율", pct(T["rate"]), f"중앙값 {pct(t['median'])} · 정책 C안 {pct(t['policy_rate'], 2)} · 정책보다 {gap:+,}원",
         "bad" if rate_warn else ""),
        ("② 장려금 후 이익", ui.man(T["contrib"]), f"이익률 {pct(T['contrib'] / T['sales'] if T['sales'] else None)}"
         + (f" · 3% 미만 {margin_warn}곳" if margin_warn else "") + " · 추정", "bad" if margin_warn else "ok"),
        ("③ 장려금 ÷ 매출총이익", pct(T["share"]), f"정책 몫 {pct(t['share_cap'])} 넘는 곳 {T['over_share']}곳 (현행 재량 지급) · 추정",
         "warn" if T["over_share"] else "ok"),
        ("④ 30일 초과 연체 보류", ui.man(T["hold"]) if T["hold"] else "없음",
         f"{T['hold_n']}곳 · 이체 때 자동 · 완납 시 다음 정산" if T["hold"] else "보류 대상 없음", ""),
        ("⑤ 주문 ÷ 실적", "이상 없음" if T["order_ok"] else "확인",
         (f"{lo:.2f}~{hi:.2f} · 기준선 0.23~0.28" if lo is not None else "주문 기록 없음"), "" if T["order_ok"] else "bad")],
        cols=3 if narrow else 0)
    if group:  # 12/10 그룹 결재: 네 칸(④ 보류는 위 자동 보류 안내로) · 대리점 표는 접음
        tiles = ui.tiles([
            ("장려율", pct(T["rate"]), f"중앙값 {pct(t['median'])}", "bad" if rate_warn else ""),
            ("장려금 후 이익", ui.man(T["contrib"]), f"이익률 {pct(T['contrib'] / T['sales'] if T['sales'] else None)} · 추정",
             "bad" if margin_warn else "ok"),
            ("÷ 매출총이익", pct(T["share"]), f"정책 몫 {pct(t['share_cap'])}", "warn" if T["over_share"] else "ok"),
            ("주문 ÷ 실적", "이상 없음" if T["order_ok"] else "확인",
             (f"{lo:.2f}~{hi:.2f} · 기준선 0.23~0.28" if lo is not None else "주문 기록 없음"), "" if T["order_ok"] else "bad")])

    def row(r, warn: bool) -> str:
        nm = names.get(r["agency"], r["agency"])
        chips = " ".join(ui.chip(x, "red") for _, x in r["warn"]) if warn else ""
        cells = [ui.won(r["sales"]), ui.won(r["amount"]), pct(r["rate"]),
                 "-" if r["policy_gap"] is None else f'{r["policy_gap"]:+,}',
                 ("-" if r["contrib"] is None else ui.won(r["contrib"])) + f' <span class="w-small">{pct(r["margin"])}</span>',
                 pct(r["share"]), f'{r["hold"]:,}' if r["hold"] else "-",
                 "-" if r["order_ratio"] is None else f'{r["order_ratio"]:.2f}']
        return (f'<tr><td><b>{e(nm)}</b>'
                + (f"<div>{chips}</div>" if chips else "") + "</td>"
                + "".join(f'<td style="text-align:right">{c}</td>' for c in cells) + "</tr>")

    head = ('<tr><th>대리점</th><th style="text-align:right">실적</th><th style="text-align:right">장려금</th>'
            '<th style="text-align:right">장려율</th><th style="text-align:right">정책 차이</th><th style="text-align:right">장려금 후 이익</th>'
            '<th style="text-align:right">÷매출총이익</th><th style="text-align:right">보류 예정</th><th style="text-align:right">주문÷실적</th></tr>')
    warn_rows = t["warn_rows"]
    body = tiles
    if warn_rows:
        body += (f'<div style="margin-top:10px"><b style="color:#b42318">기준을 벗어난 곳 {len(warn_rows)}곳</b> '
                 '<span class="w-small">· 확인할 거리이지 부정 판단이 아님 · 경고 기준은 예시값(정책 확정 때 정함)</span></div>'
                 f'<div style="overflow-x:auto"><table class="v-tbl">{head}{"".join(row(r, True) for r in warn_rows)}</table></div>')
    else:
        body += '<div class="w-small" style="margin-top:10px;color:#667085">기준을 벗어난 곳 없음 · 경고 기준은 예시값(정책 확정 때 정함)</div>'
    if group:
        return tiles + (f'<details style="margin:4px 0 8px"><summary class="w-small">대리점별 정산 지표 표 ▸</summary>'
                        f'<div style="overflow-x:auto"><table class="v-tbl">{head}{"".join(row(r, bool(r["warn"])) for r in t["rows"])}</table></div>'
                        '<div class="w-small">확인할 거리이지 부정 판단이 아님 · 경고 기준은 예시값</div></details>')
    rest = [r for r in t["rows"] if not r["warn"]]
    if rest:
        body += (f'<details style="margin-top:8px;color:#667085"><summary>나머지 {len(rest)}곳 지표 (기준 안) ▸</summary>'
                 f'<div style="overflow-x:auto"><table class="v-tbl">{head}{"".join(row(r, False) for r in rest)}</table></div></details>')
    return ui.card("정산 지표", "영업지원팀 · 금액 적정 · 이익 · 정책 몫 · 회수 · 실적 신뢰 · 원가율·이익은 주문 표본 기준 추정(대리점 실적에 제품 구분 없음)", body)


def _df(st, rows: list[dict], height: int | None = None) -> None:
    """st.dataframe(hide_index=True) 자리: 같은 열·값의 표."""
    if not rows:
        st.html('<div class="st-df"><table><tr><td>(비어 있음)</td></tr></table></div>')
        return
    cols = list(rows[0].keys())
    body = "".join("<tr>" + "".join(f"<td>{ui.esc('None' if r_.get(c) is None else r_.get(c))}</td>" for c in cols) + "</tr>" for r_ in rows)
    st.html(f'<div class="st-df"' + (f' style="max-height:{height}px"' if height else "") + '><table><tr>'
            + "".join(f"<th>{ui.esc(c)}</th>" for c in cols) + f"</tr>{body}</table></div>")


def _two_col(st, key: str, tabs: list[str]):
    """item_view.two_col: 왼쪽(1.7) 탭, 오른쪽(1) 결정 칸 (key 'decide-…')."""
    left, right = st.columns([1.7, 1], gap=32)  # gap="medium" = 2rem
    return left.tabs(tabs, key=f"tabs-{key}"), right.container(border=True, key=f"decide-{key}")


def _done_actions(st, S: dict, key: str, next_work=None) -> None:
    c1, c2 = st.columns(2)
    if c1.button("← 업무 요약으로", key=f"dn-home-{key}", wide=True):
        go_work(S, None)
    if next_work:
        if c2.button(f"다음 대기 업무 열기 — {next_work[1]} →", key=f"dn-next-{key}", pri=True, wide=True):
            go_work(S, next_work[0])
    else:
        c2.button("다음 대기 업무 없음", key=f"dn-next-{key}", disabled=True, wide=True)


def _normal_list(st, S: dict, s, w, lines: list) -> None:
    """12/07 정상 일괄 결재 첫 화면 (상신 목록과 같은 모양). 위험 신호 = AI 확인할 점 · 정산 지표 경고 · 부정 진단 신호.
    위험한 건은 한 줄씩 [열기] → 건별 확인(지표·신호 카드), 나머지는 묶음 한 줄 [열기] → 묶음 확인(풀어서 건별 처리 가능).
    다 확인하면 [결정 제출로] → 두 칸 결재 화면. 위험 신호는 정황이지 부정 판단이 아님(M6)."""
    from . import items as _it
    wid = w["work_id"]
    act = [l_ for l_ in lines if l_["result"] != "제외"]
    pt_ = s.one("SELECT findings_json, status FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
    ai_k = {}
    for f_ in (json.loads(pt_["findings_json"] or "[]") if pt_ and pt_["status"] in ("AI", "저장한 답") else []):
        ai_k.setdefault(f_.get("agency"), []).append(f_.get("kind"))
    t_ = _settle(s, lines) or {}
    warn = {r_["agency"]: [x for _, x in r_["warn"]] for r_ in t_.get("warn_rows", [])}
    diag = _diag_signals(lines)
    hold = _hold_planned(s, [l_["rebate_id"] for l_ in act])
    risky = [l_ for l_ in act if l_["agency_id"] in ai_k or l_["agency_id"] in warn or l_["agency_id"] in diag]
    rest = [l_ for l_ in act if l_ not in risky]
    stt = S.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})
    amt_all = sum(int(l_["amount"] or 0) for l_ in act)
    st.markdown(item_view.title_html("결재 › 정상 결재", ui.name(w),
                                     [(f"위험 신호 {len(risky)}건", "red" if risky else "grn"), (f"묶음 {len(rest)}건", "gry"),
                                      (f"{len(act)}건 · {ui.won(amt_all)}", "gry")])
                + '<div class="w-small" style="margin:-4px 0 8px">위험 신호(AI 확인할 점 · 정산 지표 경고 · 부정 진단 신호)가 있는 건은 '
                  '<b>하나씩 열어</b> 지표를 보고 처리를 정하고, 나머지는 <b>묶음으로 한 번에</b> 확인합니다(묶음을 풀어 건별 처리 가능). '
                  '위험 신호는 정황이지 부정 판단이 아닙니다.</div>')
    if t_:
        T = t_["totals"]
        st.markdown(ui.tiles([("장려율", f'{T["rate"] * 100:.1f}%' if T["rate"] else "-", f'중앙값 {t_["median"] * 100:.1f}% · 정책 C안 {t_["policy_rate"] * 100:.2f}%'),
                              ("장려금 후 이익", ui.man(T["contrib"]), f'이익률 {T["contrib"] / T["sales"] * 100:.1f}% · 추정' if T["sales"] else "-"),
                              ("30일 초과 보류 예정", ui.man(T["hold"]) if T["hold"] else "없음", f'{T["hold_n"]}곳 · 이체 때 자동'),
                              ("주문 ÷ 실적", "이상 없음" if T["order_ok"] else "확인", "기준선 0.23~0.28", "" if T["order_ok"] else "bad")]))
    done = 0
    for l_ in risky:
        a_ = l_["agency_id"]
        ok_ = l_["rebate_id"] in stt["ok"]
        done += ok_
        chips = (ui.risk_chips(ai_k.get(a_) or []) + " " if ai_k.get(a_) else "") \
            + "".join(ui.chip(x, "red") + " " for x in warn.get(a_, [])) \
            + "".join(ui.chip(x, "yel") + " " for x in diag.get(a_, [])) \
            + (ui.chip(f"보류 예정 {hold[l_['rebate_id']]:,}원", "gry") if hold.get(l_["rebate_id"]) else "")
        with st.container(border=True):
            cc = st.columns([2.4, 1.4, 3.6, 1.4, 1.0], vc=True)
            cc[0].markdown(f'<b>{ui.esc(ui.NAMES.get(a_, a_))}</b><div class="w-small">{a_.replace("-", "‑")} · {int(l_["period_ym"][5:])}월</div>')
            cc[1].markdown(f'<span style="white-space:nowrap">{ui.won(l_["amount"])}</span>')
            cc[2].markdown(chips)
            sel_ = item_view.SHOW.get(stt["sel"].get(l_["rebate_id"]) or item_view.PASS, "승인")
            cc[3].markdown(ui.chip(f"✓ {sel_}", "grn") if ok_ else ui.chip("확인 필요", "red"))
            if cc[4].button("다시 보기" if ok_ else "열기", key=f"nb-open-{wid}-{l_['rebate_id']}", pri=not ok_):
                stt["open"] = l_["rebate_id"]
                raise Rerun
    if rest:
        ok_ = bool(stt.get("bundle_ok"))
        done += ok_
        n_h = sum(1 for l_ in rest if hold.get(l_["rebate_id"]))
        with st.container(border=True):
            cc = st.columns([2.4, 1.4, 3.6, 1.4, 1.0], vc=True)
            cc[0].markdown(f'<b>나머지 {len(rest)}곳 (묶음)</b><div class="w-small">위험 신호 없음</div>')
            cc[1].markdown(f'<span style="white-space:nowrap">{ui.won(sum(int(l_["amount"] or 0) for l_ in rest))}</span>')
            cc[2].markdown('<span class="w-small">AI · 정산 지표 · 부정 진단 모두 해당 없음 · 묶음으로 한 번에 확인 (풀어서 건별 처리 가능)</span>'
                           + (" " + ui.chip(f"보류 예정 {n_h}건", "gry") if n_h else ""))
            cc[3].markdown(ui.chip("✓ 승인(묶음)", "grn") if ok_ else ui.chip("확인 필요", "red"))
            if cc[4].button("다시 보기" if ok_ else "열기", key=f"nb-open-{wid}-bundle", pri=not ok_):
                stt["open"] = item_view.BUNDLE
                raise Rerun
    total = len(risky) + (1 if rest else 0)
    left = total - done
    st.markdown(f'<div class="w-small" style="margin:6px 0">확인 {done}/{total}'
                + (f' · <b style="color:#b42318">{left}건 남음</b> — 모두 확인하면 결정을 제출할 수 있습니다' if left else ' · 모두 확인했습니다')
                + '</div>')
    # 12/10 모두 확인했으면 이 단추가 곧 결정 제출 (결정 칸을 한 번 더 거치지 않음). 막히는 이유가 있으면 결정 칸에서 보여 줌
    if st.button(f"결정 제출 ({len(act)}건) →" if not left else f"결정 칸으로 → ({len(act)}건)", key=f"nb-go-{wid}",
                 pri=not left, wide=True, busy=not left):
        S["nb_pick"] = wid
        S["nb_auto"] = wid if not left else None
        go_work(S, wid)


def _group_list(st, S: dict, infos: list[dict]) -> None:
    rows, n_all, amt_all = item_view.group_rows(infos)
    st.markdown(item_view.title_html("결재 › 전결 한도 초과", "전결 한도 초과 상신", [(f"{len(rows)}곳", "blu"), (f"{n_all}건 · {ui.won(amt_all)}", "gry")])
                + '<div class="w-small" style="margin:-4px 0 8px">그룹마다 <b>열기</b> → 건별 확인 → 영업임원에게 상신. '
                  '합산이 전결 한도를 넘어 결정은 영업임원이 합니다.</div>')
    for x in rows:
        with st.container(border=True):
            cc = st.columns([2.4, 1.6, 2.6, 1.6, 1.0], vc=True)
            cc[0].markdown(f'<b>{ui.esc(x["group"])}</b><div class="w-small">{ui.esc(" · ".join(x.get("members", []))[:40])}</div>')
            cc[1].markdown(f'<span style="white-space:nowrap">{ui.won(x["amt"])}</span><div class="w-small">관련자 합산 {x["n"]}건 &gt; 200만원</div>')
            cc[2].markdown(ui.risk_chips(x.get("kinds") or []) or '<span class="w-small">AI 확인할 점 없음</span>')
            cc[3].markdown(f'<span class="w-chip w-yel">AI 추천 {ui.esc(x.get("rec") or "-")}</span>')
            if cc[4].button("열기", key=f"grp-open-{x['wid']}", pri=True):
                S["grp_pick"] = x["wid"]
                go_work(S, x["wid"])


def _render_done(st, S: dict, s, w, lines: list, names: dict, next_work) -> None:
    """item_view.render_done."""
    _e = ui.esc
    st.markdown(f'<div class="h-banner" style="background:#ECFDF3;border-color:#ABEFC6;color:#05603A">'
                f'<span class="ok" style="background:#16a34a">✓</span><div><b>결정을 제출했습니다 — {_e(w["decision"] or "")}</b>'
                f'<div class="w-small">{_e(w["decided_at"] or "")} · {_e(w["decided_by"] or "")}'
                + (f' · 조건: {_e(w["condition"])}' if w["condition"] else "") + (f' · 사유: {_e(w["note"])}' if w["note"] else "")
                + '</div></div><span class="w-small" style="margin-left:auto">결정 바꾸기는 이력에 남음</span></div>')
    by = {}
    for l in lines:
        if l["result"] == "제외":
            continue
        k = (l["cstatus"] or "").strip()
        n, a = by.get(k, (0, 0))
        by[k] = (n + 1, a + int(l["amount"] or 0))
    DC = item_view.DONE_COLOR
    if by:
        st.markdown('<div class="h-sec">상태</div><div class="w-tiles">' + "".join(
            f'<div class="w-tile" style="border-top:4px solid var(--w-{DC.get(k.replace(" ", ""), "gry")})">'
            f'<div class="w-small">{_e(k)}</div><div class="w-tnum w-{DC.get(k.replace(" ", ""), "gry")}" style="background:none">{n}건</div>'
            f'<div class="w-small">{a:,}원</div></div>' for k, (n, a) in sorted(by.items(), key=lambda x: -x[1][0])) + '</div>')
    _done_actions(st, S, w["work_id"], next_work)
    kids = s.q("SELECT * FROM work_item WHERE work_id != ? AND (parent_work_id=? OR (created_event=? AND ? IS NOT NULL)) ORDER BY work_id",
               (w["work_id"], w["work_id"], w["decision_event"], w["decision_event"]))
    st.markdown('<div class="h-sec">새로 생긴 업무 <span class="w-small" style="font-weight:400">자동으로 담당 부서에 배정 · 기한이 지나면 상위자에게</span></div>')
    if not kids:
        st.caption("새로 생긴 업무 없음 — 이 결정으로 끝났습니다")
    for k in kids:
        n = s.one("SELECT COUNT(*) n FROM work_claim WHERE work_id=?", (k["work_id"],))["n"]
        ags = [names.get(r["agency_id"], r["agency_id"]) for r in s.q(
            "SELECT DISTINCT c.agency_id FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=?", (k["work_id"],))]
        with st.container(border=True):
            cc = st.columns([1.2, 4.5, 1.6, 1.3, 0.9], vc=True)
            cc[0].markdown(f'<span class="w-chip w-blu">{_e(item_view.MENU_OF.get(k["kind"], k["kind"]))}</span>')
            cc[1].markdown(f'<b>{_e(k["title"])}</b><div class="w-small">{n}건 · {_e(" · ".join(ags[:4]))}'
                           + (" 외" if len(ags) > 4 else "") + (f' · 조건: {_e(k["condition"])}' if k["condition"] else "") + '</div>')
            cc[2].markdown(f'<span class="w-small">담당</span><br>{_e(k["assignee"])}')
            cc[3].markdown(f'<span class="w-small">기한</span><br>{_e((k["due_date"] or "-")[5:])} · {_e(k["status"])}')
            if cc[4].button("열기", key=f"kid-{k['work_id']}"):
                go_work(S, k["work_id"])
