"""건별 결재 화면 (11/29): 요약 목록 → 건 선택 → 상세에서 그 건의 처리를 정한다.

화면은 판단하지 않는다. 고른 처리(통과·건별 조건·건별 보류·반려)를 모아 결재 제출에 넘길 뿐이고,
검사(처리 상한·재소명 불가·사유)는 처리기가 한다. 채권 검토(w07/ar_view.py)와 같은 목록→상세 틀.
"""
from __future__ import annotations

from html import escape as _e

PASS, COND, HOLD, REJ = "통과", "건별 조건", "건별 보류", "반려"
COLOR = {PASS: "w-grn", COND: "w-yel", HOLD: "w-red", REJ: "w-red"}
SHOW = {PASS: "승인", COND: "조건부 승인", HOLD: "건별 보류", REJ: "반려"}  # 11/29 시연 영상 말 (값은 그대로)


def header_html(title: str, tiles: list[tuple[str, str, str]]) -> str:
    """결재 화면 머리 (시연 영상 04·07): 제목 + 단계(규칙 판정 → AI 확인 → 결재) + 결재 요약 3칸."""
    steps = ('<div class="w-steps"><span class="on">✓ 규칙 판정</span><span class="ln"></span>'
             '<span class="on">✓ AI 확인</span><span class="ln"></span><span class="cur">3 결재</span></div>')
    th = "".join(f'<div class="w-tile"><div class="w-small">{_e(a)}</div><div class="w-tnum">{_e(str(b))}</div>'
                 f'<div class="w-small">{_e(str(x))}</div></div>' for a, b, x in tiles)
    return (f'<div class="w-head"><div class="w-title" style="font-size:1.5rem">{_e(title)}</div>{steps}</div>'
            f'<div class="w-card"><div class="w-card-hd"><b>결재 요약</b></div><div class="w-tiles">{th}</div></div>')


def _state(st, wid: str) -> dict:
    return st.session_state.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})


def render_items(st, wid: str, lines: list, evals: dict, names: dict, finds: dict, want2: dict, want3: list,
                 allow_cond: bool, allow_reject: bool, no_hold: set, flags_fn, won_fn) -> tuple[list, list, dict]:
    """건별 처리 목록·상세. 돌려줌: (보류할 건, 반려할 건, {건: 조건})."""
    stt = _state(st, wid)
    evals = {k: dict(v) if v is not None else {} for k, v in evals.items()}  # sqlite Row → dict
    rows =[l for l in lines if l["result"] != "제외"]
    by_rid = {l["rebate_id"]: l for l in rows}

    def options(rid):
        out = [PASS] + ([COND] if allow_cond and rid in want2 else []) + ([HOLD] if rid not in no_hold else []) \
            + ([REJ] if allow_reject else [])
        return out

    def ai_of(rid):
        return HOLD if rid in want3 else COND if (allow_cond and rid in want2) else PASS

    def sel_of(rid):
        v = stt["sel"].get(rid) or ai_of(rid)
        return v if v in options(rid) else PASS

    def label(l):
        return (f'<b>{_e(names.get(l["agency_id"], l["agency_id"]))}</b> <span class="w-small">{l["agency_id"].replace("-", "‑")} · '
                f'{int(l["period_ym"][5:])}월</span>')

    # ---------------- 상세 (한 건)
    if stt["open"] in by_rid:
        rid = stt["open"]
        l = by_rid[rid]
        ev = evals.get(rid, {})
        if st.button("← 건별 목록으로", key=f"itback-{wid}"):
            stt["open"] = None
            st.rerun()
        f = finds.get(l["agency_id"])
        tiles = [("금액", won_fn(l["amount"]), f'{l["period_ym"]} 장려금'),
                 ("그룹", ev.get("group_id") or "-", f'그룹 합산 {won_fn(ev.get("group_sum") or 0)}'),
                 ("필요 승인권자", ev.get("required_approver") or "-", "규칙 판정"),
                 ("현재 상태", l["cstatus"], l["result"] or "건별 결과 없음")]
        st.markdown(f'<div class="w-card"><div class="w-card-hd">{label(l)} <span class="w-small">{rid}</span></div>'
                    '<div class="w-tiles">' + "".join(
                        f'<div class="w-tile"><div class="w-small">{a}</div><div class="w-tnum">{_e(str(b))}</div>'
                        f'<div class="w-small">{_e(str(x))}</div></div>' for a, b, x in tiles) + '</div>'
                    f'<div class="w-small" style="margin-top:6px"><b>판정 표시</b> {flags_fn(ev.get("flags") or "") or "없음"}</div>'
                    + (f'<div class="w-ai" style="margin-top:8px"><b>AI가 찾은 확인할 점</b> <span class="w-small">{_e(f.get("kind", ""))} · 참고용</span>'
                       f'<div>{_e(f.get("point", ""))}</div><div class="w-small">근거: {_e(f.get("evidence", ""))}</div>'
                       f'<div class="w-small">확인 필요: {_e(f.get("check", ""))}</div></div>' if f else
                       '<div class="w-small" style="margin-top:6px">AI가 찾은 확인할 점 없음</div>')
                    + '</div>', unsafe_allow_html=True)
        opts = options(rid)
        cur = sel_of(rid)
        pick = st.radio("이 건 처리", opts, index=opts.index(cur), horizontal=True, key=f"itsel-{wid}-{rid}",
                        format_func=lambda x: SHOW[x])
        hint = {PASS: "전체 결정을 따릅니다", COND: f"승인하되 '{want2.get(rid, '')}' 확인 뒤 지급",
                HOLD: "이 건만 소명 요청이 생기고 지급이 멈춥니다", REJ: "이 건은 지급하지 않습니다 (사유 필요)"}[pick]
        st.caption(hint + ("" if pick == ai_of(rid) else f" · AI 추천({SHOW[ai_of(rid)]})과 다름 → 사유 필요"))
        order = [x["rebate_id"] for x in rows]
        i = order.index(rid)
        nxt = order[i + 1] if i + 1 < len(order) else None

        def _save():
            stt["sel"][rid] = pick
            if rid not in stt["ok"]:
                stt["ok"].append(rid)

        b1, b2 = st.columns(2)
        if b1.button("이 처리로 확인 → 목록", type="primary", key=f"itok-{wid}-{rid}", width="stretch"):
            _save()
            stt["open"] = None
            st.rerun()
        if nxt and b2.button("확인하고 다음 건 →", key=f"itnext-{wid}-{rid}", width="stretch"):
            _save()
            stt["open"] = nxt
            st.rerun()
    else:
        # ---------------- 요약 목록
        # 11/29: 묶음 결재(정상 일괄 등)는 AI가 짚은 건만 한 줄씩, 나머지는 '일괄 통과' 한 묶음으로 접는다
        n = {k: sum(1 for r in rows if sel_of(r["rebate_id"]) == k) for k in (PASS, COND, HOLD, REJ)}
        flagged = [l for l in rows if l["rebate_id"] in want2 or l["rebate_id"] in want3 or l["agency_id"] in finds
                   or sel_of(l["rebate_id"]) != PASS]
        bundle = [l for l in rows if l not in flagged]
        st.markdown(f'<div class="w-small"><b>건별 처리</b> {len(rows)}건 · ' + " · ".join(f"{SHOW[k]} {v}" for k, v in n.items() if v)
                    + (f' · AI가 짚은 {len(flagged)}건만 열어서 확인, 나머지 {len(bundle)}건은 묶음으로 일괄 처리' if bundle and flagged
                       else ' · 건을 열어 상세를 보고 정합니다 (AI 추천으로 미리 채움)') + '</div>', unsafe_allow_html=True)

        def line(l):
            rid = l["rebate_id"]
            sel = sel_of(rid)
            f = finds.get(l["agency_id"])
            with st.container(border=True):
                cc = st.columns([2.6, 1.3, 3.2, 1.6, 0.9], vertical_alignment="center")
                cc[0].markdown(label(l), unsafe_allow_html=True)
                cc[1].markdown(won_fn(l["amount"]))
                cc[2].markdown((f'<span class="w-chip w-yel">{_e(f.get("kind", "확인할 점"))}</span> ' if f else "")
                               + (flags_fn(evals.get(rid, {}).get("flags") or "") or '<span class="w-small">표시 없음</span>'),
                               unsafe_allow_html=True)
                cc[3].markdown(f'<span class="w-chip {COLOR[sel]}">{"✓ " if rid in stt["ok"] else "AI "}{SHOW[sel]}</span>',
                               unsafe_allow_html=True)
                if cc[4].button("열기", key=f"itopen-{wid}-{rid}"):
                    stt["open"] = rid
                    st.rerun()

        for l in flagged:
            line(l)
        if bundle:
            tot = sum(int(l["amount"] or 0) for l in bundle)
            with st.expander(f"묶음 {len(bundle)}건 · {won_fn(tot)} — 확인할 점 없음 · 승인(묶음) 한 번에 (펼쳐서 건별로 바꿀 수 있음)"):
                for l in bundle:
                    line(l)
    hold = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == HOLD]
    reject = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == REJ]
    cond = {r["rebate_id"]: want2[r["rebate_id"]] for r in rows if sel_of(r["rebate_id"]) == COND}
    return hold, reject, cond
