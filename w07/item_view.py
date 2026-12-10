"""건별 결재 화면 (11/29): 요약 목록 → 건 선택 → 상세에서 그 건의 처리를 정한다.

화면은 판단하지 않는다. 고른 처리(통과·건별 조건·건별 보류·반려)를 모아 결재 제출에 넘길 뿐이고,
검사(처리 상한·재소명 불가·사유)는 처리기가 한다. 채권 검토(w07/ar_view.py)와 같은 목록→상세 틀.
"""
from __future__ import annotations

from html import escape as _e

from . import config
from .ui import named, risk_chip, risk_chips, same_fact

PASS, COND, HOLD, REJ = "통과", "건별 조건", "건별 보류", "반려"
COLOR = {PASS: "w-grn", COND: "w-yel", HOLD: "w-red", REJ: "w-red"}
SHOW = {PASS: "승인", COND: "조건부 승인", HOLD: "건별 보류", REJ: "반려"}  # 11/29 시연 영상 말 (값은 그대로)


def header_html(title: str, tiles: list[tuple[str, str, str]], crumb: str = "결재", steps: tuple = ("규칙 판정", "AI 확인", "결재"),
                box: str = "결재 요약", note: str = "") -> str:
    """결재 화면 머리 (시연 영상 04·07): 경로 + 제목 + 단계(앞 단계 ✓, 마지막이 지금) + 요약 3칸."""
    parts = [f'<span class="on">✓ {_e(x)}</span><span class="ln"></span>' for x in steps[:-1]]
    steps_h = (f'<div class="w-steps">{"".join(parts)}<span class="cur">{len(steps)} {_e(steps[-1])}</span></div>'
               if steps else "")
    th = "".join(f'<div class="w-tile"><div class="w-small">{_e(a)}</div><div class="w-tnum">{_e(str(b))}</div>'
                 f'<div class="w-small">{_e(str(x))}</div></div>' for a, b, x in tiles)
    return ((f'<div class="v-crumb">{_e(crumb)}</div>' if crumb else "")
            + f'<div class="w-head"><div class="w-title">{_e(title)}</div>{steps_h}</div>'
            f'<div class="w-card"><div class="w-card-hd"><b>{_e(box)}</b><span class="w-small">{_e(note)}</span></div>'
            f'<div class="w-tiles" style="grid-template-columns:repeat({len(tiles)}, 1fr)">{th}</div></div>')


def title_html(crumb: str, title: str, chips: list[tuple[str, str]] | None = None) -> str:
    """12/01 결정 화면 머리: 경로 + 제목 + 단계 칩 [(글, 색)]. 요약 숫자는 오른쪽 결정 칸에."""
    ch = " ".join(f'<span class="w-chip w-{c}">{_e(x)}</span>' for x, c in (chips or []))
    return ((f'<div class="v-crumb">{_e(crumb)}</div>' if crumb else "")
            + f'<div class="w-head"><div class="w-title">{_e(title)}</div><div class="w-chips">{ch}</div></div>')


def two_col(st, key: str, tabs: list[str]):
    """12/01 공통 2단: 왼쪽(1.7) = 읽을 것(탭), 오른쪽(1) = 할 것(고정 결정 칸, CSS sticky · key 'decide-…').
    돌려줌: (탭 목록, 결정 칸)."""
    left, right = st.columns([1.7, 1], gap="medium")
    return left.tabs(tabs, key=f"tabs-{key}"), right.container(key=f"decide-{key}", border=True)  # 12/02 건이 바뀌면 첫 탭부터


def decide_head(tiles: list[tuple[str, str, str]], title: str = "결정") -> str:
    """오른쪽 결정 칸 머리: '결정' + 건수·합산 금액 타일."""
    th = "".join(f'<div class="w-tile"><div class="w-small">{_e(a)}</div><div class="w-tnum">{_e(str(b))}</div>'
                 f'<div class="w-small">{_e(str(x))}</div></div>' for a, b, x in tiles)
    return (f'<div class="w-dhd">{_e(title)}</div>'
            f'<div class="w-tiles" style="grid-template-columns:repeat({len(tiles)}, 1fr);margin-bottom:8px">{th}</div>')


def done_actions(st, key: str, open_home, next_work=None) -> None:
    """12/01 완료 화면 공통: '업무 요약으로' / '다음 대기 업무 열기' 큰 버튼 줄 ('새로 생긴 업무' 칸 위).
    next_work: (작업 번호, 글) 또는 None, open_home(): 업무 요약으로, next_work 열기는 open_home(작업)."""
    c1, c2 = st.columns(2)
    if c1.button("← 업무 요약으로", key=f"dn-home-{key}", width="stretch"):
        open_home(None)
    if next_work:
        if c2.button(f"다음 대기 업무 열기 — {next_work[1]} →", key=f"dn-next-{key}", type="primary", width="stretch"):
            open_home(next_work[0])
    else:
        c2.button("다음 대기 업무 없음", key=f"dn-next-{key}", disabled=True, width="stretch")


def _state(st, wid: str) -> dict:
    return st.session_state.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})


def render_items(st, wid: str, lines: list, evals: dict, names: dict, finds: dict, want2: dict, want3: list,
                 allow_cond: bool, allow_reject: bool, no_hold: set, flags_fn, won_fn,
                 decision: str | None = None, ctx: dict | None = None) -> tuple[list, list, dict]:
    """건별 처리 목록·상세. 돌려줌: (보류할 건, 반려할 건, {건: 조건}).
    11/29: 목록에서는 정하지 않는다. 건(또는 묶음)의 '확인'을 누르면 그 건에서 확인할 것을 모은 화면이 열리고 거기서 정한다.
    ctx: {"dept": {대리점: [(부서, 사실)]}, "items": {장려금: AI 최종 추천 항목}} (없으면 빈 값)."""
    stt = _state(st, wid)
    SHOW = {**globals()['SHOW'], PASS: decision if decision in ('승인', '조건부 승인') else '전체 결정대로'}
    ctx = ctx or {}
    if decision == '상신' and not ctx.get('confirm'):  # 상신 단계: 건별 처리는 영업임원이 정한다. 보류할 건이 있을 때만 펼친다
        # (12/01 관련자 그룹 상신은 confirm: 정상 결재처럼 건별 확인 목록을 바로 보이고 다 확인해야 상신)
        box = st.expander('건별 보류할 건이 있으면 (선택 · 건별 처리는 영업임원이 정함)')
        with box:
            return _render_items(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold,
                                 flags_fn, won_fn, stt, SHOW, ctx)
    return _render_items(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold,
                         flags_fn, won_fn, stt, SHOW, ctx)


def group_rows(infos: list[dict]) -> tuple[list[dict], int, int]:
    """12/01 관련자 그룹 상신 목록 요약: 그룹별 합산·건수·위험·AI 추천. 돌려줌: (줄, 전체 건수, 전체 금액).
    infos: [{"wid", "group", "n", "amt", "kinds", "rec", "members"}] (그룹 하나 = 결재 하나)."""
    rows = sorted(infos, key=lambda x: (-int(x.get("amt") or 0), x["group"]))
    return rows, sum(int(x["n"]) for x in rows), sum(int(x["amt"] or 0) for x in rows)


def group_list(st, infos: list[dict], open_fn, won_fn) -> None:
    """12/01 관련자 그룹 상신(영업지원팀): 그룹 목록 → 그룹 상세(건별 확인) → 상신. 여러 그룹이어도 한 화면."""
    rows, n_all, amt_all = group_rows(infos)
    st.markdown(title_html("결재 › 전결 한도 초과", "전결 한도 초과 상신", [(f"{len(rows)}곳", "blu"), (f"{n_all}건 · {won_fn(amt_all)}", "gry")])
                + '<div class="w-small" style="margin:-4px 0 8px">그룹마다 <b>열기</b> → 건별 확인 → 영업임원에게 상신. '
                  '합산이 전결 한도를 넘어 결정은 영업임원이 합니다.</div>', unsafe_allow_html=True)
    for x in rows:
        with st.container(border=True):
            cc = st.columns([2.4, 1.6, 2.6, 1.6, 1.0], vertical_alignment="center")
            cc[0].markdown(f'<b>{_e(x["group"])}</b><div class="w-small">{_e(" · ".join(x.get("members", []))[:40])}</div>',
                           unsafe_allow_html=True)
            cc[1].markdown(f'<span style="white-space:nowrap">{won_fn(x["amt"])}</span><div class="w-small">관련자 합산 {x["n"]}건 &gt; 200만원</div>',
                           unsafe_allow_html=True)
            cc[2].markdown(risk_chips(x.get("kinds") or []) or '<span class="w-small">AI 확인할 점 없음</span>', unsafe_allow_html=True)
            cc[3].markdown(f'<span class="w-chip w-yel">AI 추천 {_e(x.get("rec") or "-")}</span>', unsafe_allow_html=True)
            if cc[4].button("열기", key=f"grp-open-{x['wid']}", type="primary"):
                open_fn(x["wid"])


BUNDLE = "__묶음__"
LIST_COLS = [2.2, 3.4, 1.0]  # 12/02 건별 목록 줄: 대리점+금액 · AI 추천·위험·판정 · 버튼 (좁은 2단 탭에서도 겹치지 않게)


# 12/09 사용자: AI 브리핑에서 '부정 진단 신호'(장려율 이탈·한도 근접·식별정보 일치·대납)나 '정산 지표'(장려율·장려금 후 이익·
# ÷매출총이익·30일 초과 보류·주문÷실적)에 이미 나오는 내용은 뺀다 — 같은 사실을 두 칸에서 보지 않게.
OVERLAP_KIND = {"관계 위험"}                                      # = 부정 진단 신호 '식별정보 일치'
OVERLAP_WORDS = ("한도 바로 아래", "한도 근접", "장려율", "식별정보 2개", "식별정보 일치", "만 같음", "(그룹 아님)", "대납", "다른 대리점 계좌", "계좌에서", "연체 보류", "30일 초과",
                 "보류 예정", "주문 ÷ 실적", "주문÷실적", "매출총이익", "장려금 후 이익")


def overlaps_panels(text: str, kind: str | None = None) -> bool:
    """이 문장(또는 AI 확인할 점 종류)이 부정 진단 신호·정산 지표 칸에 이미 나오는 내용인가."""
    return (kind in OVERLAP_KIND) or any(w in (text or "") for w in OVERLAP_WORDS)


def brief_points(points: list[dict]) -> list[dict]:
    """AI 확인할 점 중 부정 진단 신호·정산 지표와 겹치지 않는 것만."""
    return [x for x in points or [] if not overlaps_panels(f"{x.get('point', '')} {x.get('evidence', '')}", x.get("kind"))]


def _check_html(l, ev: dict, f: dict | None, item: dict | None, dept: list, flags_fn, won_fn) -> str:
    """한 건에서 확인할 것 (시스템 판정 → AI 확인할 점 → AI 처리 추천 → 부서 신호). 사실만 모아 보여 준다."""
    rows = []
    if f and not brief_points([f]):                                # 겹치는 AI 확인할 점은 브리핑에서 뺌 (12/09)
        f = None
    dept = [(d, x) for d, x in dept or [] if not overlaps_panels(x)]
    fl = flags_fn(ev.get("flags") or "")
    rows.append(("시스템 판정", "w-blu", (fl or "표시 없음") + (f' · 필요 승인권자 {_e(ev.get("required_approver") or "-")}'
                                                              f' · 그룹 합산 {won_fn(ev.get("group_sum") or 0)}' if ev else "")))
    if f:
        rows.append(("AI 확인할 점", "w-yel", f'{risk_chip(f.get("kind"))} {_e(f.get("point", ""))}'
                     f'<div class="w-small">근거: {_e(f.get("evidence", ""))}</div>'
                     f'<div class="w-small">확인 필요: {_e(f.get("check", ""))}</div>'))
    else:
        rows.append(("AI 확인할 점", "w-gry", '<span class="w-small">없음 (부정 진단 신호·정산 지표에 나온 내용은 그 칸에서 봄)</span>'))
    if item:
        st_word = {1: "확인 표시", 2: "건별 조건", 3: "건별 보류"}.get(item.get("stage"), "-")
        rows.append(("AI 처리 추천", "w-grn", f'<b>{st_word}</b>' + (f' — {_e(item["condition"])}' if item.get("condition") else "")
                     + (f'<div class="w-small">{_e(item.get("limit_why") or "")}</div>' if item.get("limit_why") else "")))
    if f and dept:  # 12/01 AI 확인할 점이 부서 신호 문장을 그대로 옮긴 것이면 부서 신호 칸에서 뺀다
        from . import ui as _ui
        dept = [(d, x) for d, x in dept if not same_fact(x, named(f.get("point", ""), _ui.NAMES))]
    if dept:
        rows.append(("부서 신호", "w-gry", "<ul style='margin:0;padding-left:18px'>"
                     + "".join(f"<li><b>{_e(d)}</b> {_e(t)}</li>" for d, t in dept) + "</ul>"))
    body = "".join(f'<tr><td style="width:120px;vertical-align:top"><span class="w-chip {c}">{_e(k)}</span></td><td>{v}</td></tr>'
                   for k, c, v in rows)
    return f'<table class="v-tbl" style="margin-top:8px">{body}</table>'


def _render_items(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold, flags_fn, won_fn,
                  stt, SHOW, ctx):
    evals = {k: dict(v) if v is not None else {} for k, v in evals.items()}  # sqlite Row → dict
    rows = [l for l in lines if l["result"] != "제외"]
    by_rid = {l["rebate_id"]: l for l in rows}
    dept_of = ctx.get("dept") or {}
    item_of = ctx.get("items") or {}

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

    # 묶음: AI가 짚지 않은 건 (6건 이상일 때만, 묶음을 풀면 모두 한 줄씩)
    flagged = [l for l in rows if l["rebate_id"] in want2 or l["rebate_id"] in want3 or l["agency_id"] in finds
               or sel_of(l["rebate_id"]) != PASS]
    bundle = [l for l in rows if l not in flagged] if len(rows) > 5 and not stt.get("unbundled") else []
    flagged = [l for l in rows if l not in bundle]
    # 12/02 확인 필수 = AI가 짚은 건(위험 칩)·AI가 조건/보류를 추천한 건·사람이 처리를 바꾼 건. 나머지는 '보기'(선택)
    must = {l["rebate_id"] for l in flagged if l["rebate_id"] in want2 or l["rebate_id"] in want3
            or l["agency_id"] in finds or (ctx.get("kinds") or {}).get(l["agency_id"]) or sel_of(l["rebate_id"]) != PASS}
    submit_mode = bool(ctx.get("submit_mode"))  # 11/29 B안: 건별 확인이 곧 결재, 마지막 확인이 제출
    whys = stt.setdefault("why", {})

    def pending(but=None):
        out = [l["rebate_id"] for l in flagged if l["rebate_id"] in must and l["rebate_id"] not in stt["ok"] and l["rebate_id"] != but]
        return out + ([BUNDLE] if bundle and not stt.get("bundle_ok") and but != BUNDLE else [])

    def finish_label():
        return f"확인하고 결재 완료 ({len(rows)}건 제출) →"

    # ---------------- 상세 (한 건) — 12/02 2단(채권 검토와 같은 틀): 왼쪽 탭 = 읽을 것, 오른쪽 고정 칸 = 이 건 처리
    if stt["open"] in by_rid:
        rid = stt["open"]
        l = by_rid[rid]
        ev = evals.get(rid, {})
        f = finds.get(l["agency_id"])
        order = [x["rebate_id"] for x in flagged]
        i = order.index(rid) if rid in order else -1
        nxt = next((x for x in order[i + 1:] if x not in stt["ok"]), None) if i >= 0 else None
        nm = names.get(l["agency_id"], l["agency_id"])
        kinds = (ctx.get("kinds") or {}).get(l["agency_id"]) or ([f.get("kind")] if f else [])
        (t_chk, t_rf), R = two_col(st, f"it-{wid}-{rid}", ["AI 브리핑", "장려금 증감"])
        with t_chk:
            st.markdown(f'<div class="w-card" style="margin-top:4px"><div class="w-card-hd"><b>{_e(nm)} AI 브리핑</b>'
                        f'<span class="w-small">시스템 판정 · AI 확인 · 부서 신호 (사실만)</span></div>'
                        + (f'<div style="margin:4px 0 2px">{risk_chips(kinds, True)}</div>' if kinds else "")
                        + _check_html(l, ev, f, item_of.get(rid), dept_of.get(l["agency_id"], []), flags_fn, won_fn)
                        + '</div>', unsafe_allow_html=True)
        with t_rf:
            from . import rollforward  # 11/29 그 대리점의 장려금 증감 (1~6월)
            st.markdown(rollforward.mini_html([l["agency_id"]], ("장려금",), f'{nm} 장려금 증감 (1~6월, 천원)'),
                        unsafe_allow_html=True)
        with R:
            tiles = [("장려금", f'{int(l["amount"] or 0):,}', f'{int(l["period_ym"][5:])}월 · 원')]
            if ev.get("group_id"):
                tiles.append(("그룹 합산", f'{int(ev.get("group_sum") or 0):,}', "원"))
            tiles.append(("필요 승인권자", ev.get("required_approver") or "-", "규칙 판정"))
            st.markdown(decide_head(tiles, title=f"결정 · {i + 1}/{len(order)}" if i >= 0 else "결정")
                        + f'<div style="margin:-2px 0 6px"><b>{_e(nm)}</b> <span class="w-small">'
                          f'{l["agency_id"].replace("-", "‑")} · {int(l["period_ym"][5:])}월</span></div>', unsafe_allow_html=True)
            opts = options(rid)
            cur = sel_of(rid)
            pick = st.selectbox("이 건 처리 (AI 추천 미리 선택)", opts, index=opts.index(cur), key=f"itsel-{wid}-{rid}",
                                format_func=lambda x: SHOW[x])
            hint = {PASS: ("그룹 전체 결정을 따릅니다 (관련자 그룹은 합산 기준이라 한 번에 결정)" if ctx.get("group")
                           else "전체 결정을 따릅니다"),
                    COND: f"승인하되 '{want2.get(rid, '')}' 확인 뒤 지급",
                    HOLD: "이 건만 소명 요청이 생기고 지급이 멈춥니다", REJ: "이 건은 지급하지 않습니다 (사유 필요)"}[pick]
            st.markdown(f'<div class="w-small">{_e(hint)}</div>', unsafe_allow_html=True)
            need_why = pick != ai_of(rid) or pick in (HOLD, REJ)
            why = ""
            if need_why:
                why = st.text_input("이 건 사유 (필수 — 이력에 남음)", value=whys.get(rid, ""), key=f"itwhy-{wid}-{rid}",
                                    placeholder="예: 대표자 확인 완료 / 반려 사유 확인 필요")

            def _save():
                stt["sel"][rid] = pick
                if need_why:
                    whys[rid] = why.strip()
                else:
                    whys.pop(rid, None)
                if rid not in stt["ok"]:
                    stt["ok"].append(rid)

            blocked = need_why and not why.strip()
            if blocked:
                st.caption("사유를 적어야 확인됩니다.")
            if st.button("이 처리로 확인 → 요약", type="primary", key=f"itok-{wid}-{rid}", width="stretch", disabled=blocked):
                _save()
                stt["open"] = None
                st.rerun()
            if nxt and st.button(f"확인하고 다음 건 ({names.get(by_rid[nxt]['agency_id'], nxt)}) →", key=f"itnext-{wid}-{rid}",
                                 width="stretch", disabled=blocked):
                _save()
                stt["open"] = nxt
                st.rerun()
            same = pick == ai_of(rid)
            st.markdown(f'<div class="w-small" style="margin-bottom:12px"><span class="w-chip w-{"grn" if same else "yel"}">AI 추천과 {"같음" if same else "다름"}</span>'
                        f' AI 추천 {_e(SHOW[ai_of(rid)])} · 이력에 남음</div>', unsafe_allow_html=True)
    elif stt["open"] == BUNDLE and bundle:
        # ---------------- 묶음 확인: 묶음 건마다 확인할 것(판정·부서 신호)을 한 표로 → 묶음 승인 또는 묶음 풀기
        if st.button("← 건별 목록으로", key=f"itback-{wid}"):
            stt["open"] = None
            st.rerun()
        tot = sum(int(l["amount"] or 0) for l in bundle)
        n_dept = sum(1 for l in bundle if dept_of.get(l["agency_id"]))
        body = "".join(
            f'<tr><td>{label(l)}</td><td style="text-align:right;white-space:nowrap">{won_fn(l["amount"])}</td>'
            f'<td>{flags_fn(evals.get(l["rebate_id"], {}).get("flags") or "") or "<span class=w-small>표시 없음</span>"}</td>'
            f'<td><span class="w-small">없음</span></td>'
            f'<td>{"<br>".join(f"<span class=w-small><b>{_e(d)}</b> {_e(t)}</span>" for d, t in dept_of.get(l["agency_id"], [])) or "<span class=w-small>없음</span>"}</td></tr>'
            for l in bundle)
        st.markdown(f'<div class="w-card"><div class="w-card-hd"><b>묶음 {len(bundle)}건 확인</b>'
                    f'<span class="w-small">{won_fn(tot)} · AI 확인할 점 없음 · 부서 신호 있는 곳 {n_dept}곳</span></div>'
                    f'<table class="v-tbl"><tr><th>대리점</th><th style="text-align:right">금액</th><th>시스템 판정</th>'
                    f'<th>AI 확인할 점</th><th>부서 신호</th></tr>{body}</table></div>', unsafe_allow_html=True)
        last = submit_mode and not pending(BUNDLE)
        if st.button(finish_label() if last else f"묶음 {len(bundle)}건 {SHOW[PASS]}으로 확인 → 목록", type="primary",
                     key=f"itbok-{wid}", width="stretch"):  # 12/01 묶음 승인 한 줄, 묶음 풀기는 그 아래 작은 버튼
            for l in bundle:
                stt["sel"][l["rebate_id"]] = PASS
                if l["rebate_id"] not in stt["ok"]:
                    stt["ok"].append(l["rebate_id"])
            stt["bundle_ok"] = True
            stt["open"] = None
            stt["submit"] = last
            st.rerun()
        if st.button("묶음 풀고 건별로 처리", key=f"itbsplit-{wid}", type="tertiary"):
            stt["unbundled"] = True
            stt["open"] = None
            st.rerun()
    else:
        # ---------------- 요약 목록 (여기서는 정하지 않음: 확인을 눌러 다음 화면에서 정함)
        stt["open"] = None
        n = {k: sum(1 for r in rows if sel_of(r["rebate_id"]) == k) for k in (PASS, COND, HOLD, REJ)}
        n_ok = sum(1 for l in flagged if l["rebate_id"] in stt["ok"]) + (len(bundle) if stt.get("bundle_ok") else 0)
        st.markdown(f'<div class="v-sec"><b>건별 처리</b><span>{len(rows)}건 · 확인 {n_ok}/{len(flagged) + len(bundle)} · '
                    + " · ".join(f"AI 추천 {SHOW[k]} {v}" for k, v in n.items() if v)
                    + '</span></div>'
                    + ('<div class="w-small" style="margin:-4px 0 8px">건마다 <b>확인</b>을 눌러 확인할 것을 보고 처리를 정합니다. '
                       + (f'AI가 짚지 않은 {len(bundle)}건은 묶음으로 한 번에 확인합니다(묶음을 풀 수도 있음).' if bundle else '')
                       + '</div>'), unsafe_allow_html=True)

        def line(l):
            rid = l["rebate_id"]
            sel = sel_of(rid)
            f = finds.get(l["agency_id"])
            done = rid in stt["ok"]
            need = rid in must
            with st.container(border=True):
                cc = st.columns(LIST_COLS, vertical_alignment="center")  # 12/02 좁아도 겹치지 않게 3칸
                cc[0].markdown(label(l) + f'<div style="white-space:nowrap">{won_fn(l["amount"])}</div>', unsafe_allow_html=True)
                kinds = (ctx.get("kinds") or {}).get(l["agency_id"]) or ([f.get("kind")] if f else [])
                fl = flags_fn(evals.get(rid, {}).get("flags") or "")
                cc[1].markdown(((f'<span class="w-chip w-grn">✓ {SHOW[sel]}</span> ' if done else
                                 ('<span class="w-chip w-red">확인 필요</span> ' if need else "")
                                 + f'<span class="w-chip {COLOR[sel]}">AI: {SHOW[sel]}</span> ')
                                + (risk_chips(kinds) + " " if kinds else "")  # 12/01 위험이 둘 이상이면 칩 모두
                                + ('<span class="w-chip w-gry">부서 신호</span>' if dept_of.get(l["agency_id"]) else "")
                                + f'<div class="w-small">{_e(fl) if fl and fl != "정상" else "판정 표시 없음"}</div>'),
                               unsafe_allow_html=True)
                if cc[2].button(("다시 확인" if done else "확인") if need else ("다시 보기" if done else "보기"),
                                key=f"itopen-{wid}-{rid}", type="primary" if need and not done else "secondary", width="stretch"):
                    stt["open"] = rid
                    st.rerun()

        for l in flagged:
            line(l)
        if bundle:
            tot = sum(int(l["amount"] or 0) for l in bundle)
            with st.container(border=True):
                cc = st.columns(LIST_COLS, vertical_alignment="center")
                cc[0].markdown(f'<b>나머지 {len(bundle)}곳</b><div style="white-space:nowrap">{won_fn(tot)}</div>', unsafe_allow_html=True)
                cc[1].markdown(f'<span class="w-chip w-grn">{"✓ " if stt.get("bundle_ok") else "AI: "}{SHOW[PASS]}(묶음)</span>'
                               '<div class="w-small">AI 확인할 점 없음 · 묶음으로 한 번에 확인 (풀어서 건별 처리 가능)</div>',
                               unsafe_allow_html=True)
                if cc[2].button("다시 확인" if stt.get("bundle_ok") else "확인", key=f"itbundle-{wid}",
                                type="secondary" if stt.get("bundle_ok") else "primary", width="stretch"):
                    stt["open"] = BUNDLE
                    st.rerun()
            if st.button("묶음 풀고 건별로 처리", key=f"itbsplitl-{wid}", type="tertiary"):  # 12/01 묶음 행 바로 아래
                stt["unbundled"] = True
                st.rerun()
        elif stt.get("unbundled") and len(rows) > 5:
            if st.button("다시 묶기 (AI가 짚지 않은 건)", key=f"itrebundle-{wid}"):
                stt["unbundled"] = False
                st.rerun()
        left_ = pending()
        st.markdown('<div class="w-small" style="margin-top:4px">'
                    + (f'<b style="color:#b42318">확인 필요 {len(left_)}' + ("건(묶음 포함)" if BUNDLE in left_ else "건")
                       + ' 남음</b> · 빨간 [확인] 건을 모두 확인해야 제출됩니다' if left_ else '확인 필요한 건을 모두 확인했습니다')
                    + ' · 회색 [보기] 건은 그룹(전체) 결정이 그대로 적용됩니다(선택)</div>', unsafe_allow_html=True)
        if submit_mode:
            left = pending()
            if left:
                st.caption(f"남은 확인 {len(left)}" + ("건(묶음 포함)" if BUNDLE in left else "건")
                           + " · 마지막 확인 버튼이 곧 결재 제출입니다 (따로 결정하는 칸 없음)")
            elif st.button(f"결재 완료 ({len(rows)}건 제출) →", type="primary", key=f"itfinl-{wid}", width="stretch"):
                stt["submit"] = True
                st.rerun()
    stt["all_ok"] = (all(l["rebate_id"] in stt["ok"] for l in flagged if l["rebate_id"] in must)
                     and (not bundle or bool(stt.get("bundle_ok"))))
    stt["left_n"] = len(pending())
    hold = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == HOLD]
    reject = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == REJ]
    cond = {r["rebate_id"]: want2[r["rebate_id"]] for r in rows if sel_of(r["rebate_id"]) == COND}
    return hold, reject, cond


DONE_COLOR = {"지급예정": "grn", "지급완료": "grn", "조건이행대기": "yel", "조건 이행 대기": "yel", "소명대기": "red",
              "채권협의대기": "blu", "반려": "red", "승인대기": "gry"}
MENU_OF = {"채권협의": "채권 검토", "조건이행": "채권 검토", "소명요청": "소명", "사후검토": "사후검토", "에스컬레이션": "결재", "승인": "결재"}


def render_done(st, s, w, lines: list, names: dict, open_work, open_home=None, next_work=None) -> None:
    """결정 뒤 화면 (시연 영상 05·08): 제출 완료 띠 → 상태(건수·금액) → 큰 버튼 줄(12/01) → 새로 생긴 업무."""
    st.markdown(f'<div class="h-banner" style="background:#ECFDF3;border-color:#ABEFC6;color:#05603A">'
                f'<span class="ok" style="background:#16a34a">✓</span><div><b>결정을 제출했습니다 — {_e(w["decision"] or "")}</b>'
                f'<div class="w-small">{_e(w["decided_at"] or "")} · {_e(w["decided_by"] or "")}'
                + (f' · 조건: {_e(w["condition"])}' if w["condition"] else "") + (f' · 사유: {_e(w["note"])}' if w["note"] else "")
                + '</div></div><span class="w-small" style="margin-left:auto">결정 바꾸기는 이력에 남음</span></div>',
                unsafe_allow_html=True)
    by = {}
    for l in lines:
        if l["result"] == "제외":
            continue
        k = (l["cstatus"] or "").strip()
        n, a = by.get(k, (0, 0))
        by[k] = (n + 1, a + int(l["amount"] or 0))
    if by:
        st.markdown('<div class="h-sec">상태</div><div class="w-tiles">' + "".join(
            f'<div class="w-tile" style="border-top:4px solid var(--w-{DONE_COLOR.get(k.replace(" ", ""), "gry")})">'
            f'<div class="w-small">{_e(k)}</div><div class="w-tnum w-{DONE_COLOR.get(k.replace(" ", ""), "gry")}" style="background:none">{n}건</div>'
            f'<div class="w-small">{a:,}원</div></div>' for k, (n, a) in sorted(by.items(), key=lambda x: -x[1][0])) + '</div>',
            unsafe_allow_html=True)
    if open_home is not None:
        done_actions(st, w["work_id"], open_home, next_work)
    kids = s.q("SELECT * FROM work_item WHERE work_id != ? AND (parent_work_id=? OR (created_event=? AND ? IS NOT NULL)) ORDER BY work_id",
               (w["work_id"], w["work_id"], w["decision_event"], w["decision_event"]))
    st.markdown('<div class="h-sec">새로 생긴 업무 <span class="w-small" style="font-weight:400">자동으로 담당 부서에 배정 · 기한이 지나면 상위자에게</span></div>',
                unsafe_allow_html=True)
    if not kids:
        st.caption("새로 생긴 업무 없음 — 이 결정으로 끝났습니다")
    for k in kids:
        n = s.one("SELECT COUNT(*) n FROM work_claim WHERE work_id=?", (k["work_id"],))["n"]
        ags = [names.get(r["agency_id"], r["agency_id"]) for r in s.q(
            "SELECT DISTINCT c.agency_id FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=?", (k["work_id"],))]
        with st.container(border=True):
            cc = st.columns([1.2, 4.5, 1.6, 1.3, 0.9], vertical_alignment="center")
            cc[0].markdown(f'<span class="w-chip w-blu">{_e(MENU_OF.get(k["kind"], k["kind"]))}</span>', unsafe_allow_html=True)
            cc[1].markdown(f'<b>{_e(k["title"])}</b><div class="w-small">{n}건 · {_e(" · ".join(ags[:4]))}'
                           + (" 외" if len(ags) > 4 else "") + (f' · 조건: {_e(k["condition"])}' if k["condition"] else "") + '</div>',
                           unsafe_allow_html=True)
            cc[2].markdown(f'<span class="w-small">담당</span><br>{_e(k["assignee"])}', unsafe_allow_html=True)
            cc[3].markdown(f'<span class="w-small">기한</span><br>{_e((k["due_date"] or "-")[5:])} · {_e(k["status"])}', unsafe_allow_html=True)
            if cc[4].button("열기", key=f"kid-{k['work_id']}"):
                open_work(k["work_id"])


def group_panel(st, s, members: list[str], agencies: dict, names: dict, period: str, limit: int) -> None:
    """관련자 그룹 결재 근거 (시연 영상 06): 관계 근거 표(겹치는 값 강조) · 그룹 월 합산 막대(전결 한도선)."""
    if len(members) < 2:
        return
    rows = [agencies[a] for a in members if a in agencies]
    keys = [("representative", "대표자"), ("address", "주소"), ("bank_account", "정산계좌"), ("business_reg_no", "사업자번호")]
    shared = {k: {v for v in [getattr(r, k) for r in rows] if [getattr(r, k) for r in rows].count(v) > 1} for k, _ in keys}
    th = "".join(f"<th>{lab}</th>" for _, lab in keys)
    tr = "".join("<tr><td><b>" + _e(names.get(r.agency_id, r.agency_id)) + f'</b> <span class="w-small">{r.agency_id.replace("-", "‑")}</span></td>'
                 + "".join(f'<td>{"<mark>" if getattr(r, k) in shared[k] else ""}{_e(str(getattr(r, k)))}{"</mark>" if getattr(r, k) in shared[k] else ""}</td>'
                           for k, _ in keys) + "</tr>" for r in rows)
    links = [lab for k, lab in keys if shared[k]]
    q = ",".join("?" * len(members))
    months = s.q(f"SELECT period_ym, SUM(amount) amt FROM claim WHERE agency_id IN ({q}) GROUP BY period_ym ORDER BY period_ym", tuple(members))
    top = max([m["amt"] for m in months] + [limit]) or 1
    bars = "".join(
        f'<div class="g-col"><div class="g-val">{m["amt"] / 10000:,.0f}</div><div class="g-bar{" now" if m["period_ym"] == period else ""}" '
        f'style="height:{m["amt"] / top * 150:.0f}px"></div><div class="w-small">{int(m["period_ym"][5:])}월</div></div>' for m in months)
    st.markdown(
        f'<div class="w-card"><div class="w-card-hd"><b>관계 근거</b> <span class="w-small">이름은 다르지만 한 그룹 · 겹치는 값: {_e(", ".join(links) or "없음")}</span></div>'
        f'<table class="g-tbl"><tr><th>대리점</th>{th}</tr>{tr}</table></div>'
        f'<div class="w-card"><div class="w-card-hd"><b>그룹 월 합산</b> <span class="w-small">단위 만원 · 점선 = 전결 한도 {limit / 10000:,.0f}만</span></div>'
        f'<div class="g-chart"><div class="g-limit" style="bottom:{limit / top * 150 + 22:.0f}px"><span>{limit / 10000:,.0f}만</span></div>{bars}</div></div>',
        unsafe_allow_html=True)


CLS = {"변경 사유 확인": ("grn", "일치", "인정"), "관계 해소 주장": ("yel", "주장 확인 필요", "추가 확인"),
       "불충분": ("red", "불일치·부족", "추가자료 요청")}


def reply_panel(st, title: str, d: dict, ai_items: dict, display, crumb: str = "") -> None:  # 12/10 경로·단계 줄 뺌
    """소명 회신 확인 (시연 영상 11): 회신 요약 3칸 → 질문별 대조 표(질문·증빙·AI 대조·AI 추천)."""
    qs = d.get("questions") or []
    reps = d.get("replies") or []
    cls = [ai_items.get(q["id"], {}).get("class") or ("불충분" if q["status"] != "답함" else "변경 사유 확인") for q in qs]
    ok = sum(c == "변경 사유 확인" for c in cls)
    bad = len(qs) - ok
    last = reps[-1] if reps else {}
    n_files = sum(len(r.get("attachments", [])) for r in reps)
    st.markdown(header_html(title, [
        ("회신", (last.get("date") or "-")[5:] or "아직 없음",
         ("기한 후 회신" if last.get("late") else "기한 안에 회신") + f" · 증빙 {n_files}건" if reps else "회신 기다리는 중"),
        ("AI 대조 · 일치", f"{ok}개", ", ".join(q["id"] for q, c in zip(qs, cls) if c == "변경 사유 확인") or "-"),
        ("AI 대조 · 불일치·부족", f"{bad}개", ", ".join(q["id"] for q, c in zip(qs, cls) if c != "변경 사유 확인") or "-")], crumb=crumb, steps=()).replace(
        "<b>결재 요약</b>", "<b>회신 요약</b>").replace(
        '<span class="cur">3 결재</span>', '<span class="cur">3 회신 확인</span>'), unsafe_allow_html=True)
    rows = ""
    for q, c in zip(qs, cls):
        col, word, rec = CLS.get(c, ("gry", c, "-"))
        note = ai_items.get(q["id"], {}).get("note") or (q.get("answer") or "")[:60]
        rows += (f'<tr style="{"background:#FEF3F2" if col == "red" else ""}"><td><b>{_e(q["id"])}</b> {_e(q["text"])}</td>'
                 f'<td class="w-small">{_e(", ".join(display(f) for f in q["files"]) or "없음")}</td>'
                 f'<td><span class="w-{col}" style="background:none;font-weight:700">● {_e(word)}</span><div class="w-small">{_e(note)}</div></td>'
                 f'<td><span class="w-chip w-{col}">{_e(rec)}</span></td></tr>')
    st.markdown('<div class="w-card"><div class="w-card-hd"><b>질문별 대조</b> <span class="w-small">AI가 회신 증빙을 질문에 배정하고 원본과 대조 · 불일치는 부정 판단이 아님</span></div>'
                f'<table class="g-tbl"><tr><th>질문</th><th>증빙</th><th>AI 대조</th><th>AI 추천</th></tr>{rows}</table></div>',
                unsafe_allow_html=True)


def escalation_panel(st, s, w, parent, names: dict) -> None:
    """기한 경과 · 상위자 판단 (시연 영상 12): 빨간 띠 → 멈춘 업무(요청·기한·회신·지급 상태)."""
    import json as _json
    p_title = parent["title"] if parent else "업무"
    p_due = (parent["due_date"] or "-")[5:] if parent else "-"
    st.markdown('<div class="v-crumb">결재 › 기한 경과</div><div class="w-head"><div class="w-title">기한 경과 · 상위자 판단</div></div>'
                '<div class="h-banner" style="background:#FEF3F2;border-color:#FECDCA;color:#B42318"><span class="ok" style="background:#D92D20">!</span>'
                f'<div><b>{_e(p_title)} 기한 {_e(p_due)} 경과 → {_e(w["assignee"])}에게 올라옴</b>'
                '<div class="w-small">시스템 · 담당 업무가 기한 안에 끝나지 않음</div></div>'
                f'<span class="w-small" style="margin-left:auto">검토 기한 {_e((w["due_date"] or "-")[5:])}</span></div>', unsafe_allow_html=True)
    if not parent:
        return
    pd_ = _json.loads(parent["detail"] or "{}")
    rows = s.q("SELECT c.agency_id, c.amount, c.status FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=?",
               (parent["work_id"],))
    held = [r for r in rows if r["status"] not in ("지급예정", "지급완료")]
    reps = pd_.get("replies") or []
    ags = sorted({r["agency_id"] for r in rows})
    tiles = [("요청", (parent["created_at"] or "-")[5:10], parent["assignee"]),
             ("기한", p_due, "지남"),
             ("회신", (reps[-1].get("date") or "-")[5:] if reps else "없음", f"{len(reps)}번"),
             ("지급", f"보류 {sum(int(r['amount'] or 0) for r in held):,}원" if held else "멈춘 건 없음", f"{len(held)}건")]
    body = "".join(f'<div class="w-tile"><div class="w-small">{a}</div><div class="w-tnum">{_e(str(b))}</div>'
                   f'<div class="w-small">{_e(str(x))}</div></div>' for a, b, x in tiles)
    st.markdown('<div class="w-card"><div class="w-card-hd"><b>멈춘 업무</b></div>'
                f'<div style="font-size:1.2rem">{_e(" · ".join(names.get(a, a) for a in ags[:4]))} '
                f'<span class="w-small">{_e(", ".join(x.replace("-", "‑") for x in ags[:4]))}</span></div>'
                f'<div class="w-small">{_e(p_title)}</div><div class="w-tiles" style="margin-top:8px">{body}</div></div>',
                unsafe_allow_html=True)


PAY_STEPS = [("결재 승인", ("조건이행대기", "조건 이행 대기", "지급예정", "지급완료", "지급실패")),
             ("조건 이행", ("조건이행대기", "조건 이행 대기", "지급예정", "지급완료", "지급실패")),
             ("지급예정", ("지급예정", "지급완료", "지급실패")),
             ("이체 실행", ("지급완료", "지급실패")), ("지급완료", ("지급완료",))]  # 그 단계를 지났거나 와 있는 건


def _won(xs) -> str:
    return f"{sum(int(c['amount'] or 0) for c in xs):,}원"


def pay_panel(st, s, names: dict, period: str = "2026-06") -> None:
    """지급 회차 (시연 영상 13): 회차 요약 4칸 → 진행 단계 → 이체 목록 → 이번 회차 제외."""
    cl = s.q("SELECT rebate_id, agency_id, amount, status FROM claim WHERE period_ym=? ORDER BY rebate_id", (period,))
    pay = [c for c in cl if c["status"] in ("지급예정", "지급완료", "지급실패")]
    done = [c for c in pay if c["status"] == "지급완료"]
    fail = [c for c in pay if c["status"] == "지급실패"]
    out = [c for c in cl if c not in pay and c["status"] != "반려"]
    # 12/01 송금액 = payment 테이블의 실제 송금액(지급완료·실패). 12/07 B+: 지급예정은 장려금 − 30일 연체 보류 + 완납 해제
    proc = getattr(s, "processor", None)
    sent, _hp = {}, None
    for c in pay:
        p_ = (s.one("SELECT amount FROM payment WHERE rebate_id=? ORDER BY payment_id DESC LIMIT 1", (c["rebate_id"],))
              if c["status"] != "지급예정" else None)
        if p_:
            sent[c["rebate_id"]] = int(p_["amount"])
        else:
            if proc and _hp is None:
                _hp = proc.hold_plan(period)
            h_ = proc.hold_of(c["rebate_id"], _hp) if proc else (0, 0, "")
            sent[c["rebate_id"]] = int(c["amount"] or 0) - h_[0] + h_[1]

    def _sent(xs) -> int:
        return sum(sent[c["rebate_id"]] for c in xs)

    def _off(xs) -> int:
        return sum(int(c["amount"] or 0) for c in xs) - _sent(xs)

    def _money(xs) -> str:
        return f"송금 {_sent(xs):,}원" + (f" · 보류 {_off(xs):,}원" if _off(xs) > 0 else f" · 보류 해제 {-_off(xs):,}원" if _off(xs) else "")
    tiles = [("결재 승인 · 이체 대상", f"{len(pay)}건", f"장려금 {_won(pay)} · " + _money(pay)),
             ("지급완료", f"{len(done)}건", _money(done) if done else "-"),
             ("지급실패", f"{len(fail)}건", _won(fail) if fail else "-"),
             ("회차 제외", f"{len(out)}건", _won(out) + " · 확인 끝나면 다음 회차")]
    body = "".join(f'<div class="w-tile"><div class="w-small">{a}</div><div class="w-tnum">{b}</div><div class="w-small">{x}</div></div>'
                   for a, b, x in tiles)
    st.markdown('<div class="w-head"><div class="w-title">지급 회차 이체 결과</div></div>'  # 12/09 경로는 위쪽 메뉴와 겹쳐 뺌
                f'<div class="w-card"><div class="w-card-hd"><b>지급 회차 요약</b></div><div class="w-tiles">{body}</div></div>',
                unsafe_allow_html=True)
    cnt = {k: sum(1 for c in cl if c["status"] in sts) for k, sts in PAY_STEPS}
    steps = "".join(f'<div class="p-step{" on" if cnt[k] else ""}"><div class="p-dot">{"✓" if cnt[k] else i + 1}</div>'
                    f'<div><b>{k}</b></div><div class="w-small">{cnt[k]}건</div></div>' for i, (k, _) in enumerate(PAY_STEPS))
    st.markdown('<div class="w-card"><details><summary><b>진행 단계</b> <span class="w-small">'  # 12/09 요약 칸과 겹쳐 접어 둠
                + " → ".join(f"{k} {cnt[k]}" for k, _ in PAY_STEPS) + ' ▸</span></summary>'
                f'<div class="p-steps" style="margin-top:10px">{steps}</div></details></div>', unsafe_allow_html=True)
    if pay:
        def chip(stt):
            col = "grn" if stt == "지급완료" else "red" if stt == "지급실패" else "blu"
            return f'<span class="w-chip w-{col}">{_e(stt)}</span>'
        def rows(xs):
            return "".join(f'<tr><td>{_e(names.get(c["agency_id"], c["agency_id"]))} '
                           f'<span class="w-small">{c["agency_id"].replace("-", "‑")}</span></td>'  # ‑: 번호가 상호로 다시 바뀌지 않게
                           f'<td style="text-align:right">{int(c["amount"] or 0):,}</td>'
                           f'<td style="text-align:right">{(int(c["amount"] or 0) - sent[c["rebate_id"]]):,}</td>'
                           f'<td style="text-align:right"><b>{sent[c["rebate_id"]]:,}</b></td><td>{chip(c["status"])}</td></tr>' for c in xs)
        head = ('<tr><th>대리점</th><th style="text-align:right">장려금</th><th style="text-align:right">보류(−)·해제(+)</th>'
                '<th style="text-align:right">송금</th><th>상태</th></tr>')
        todo = [c for c in pay if c["status"] != "지급완료"]  # 12/09 회신을 넣을 건만 펼치고, 끝난 지급완료는 접음
        st.markdown(f'<div class="w-card"><div class="w-card-hd"><b>이체 목록</b> <span class="w-small">{len(pay)}건 · 원 · '
                    f'보류 = {config.HOLD_DAYS}일 초과 연체분</span></div>'
                    + (f'<table class="g-tbl">{head}{rows(todo)}</table>' if todo else "")
                    + (f'<details style="margin-top:8px"><summary><b>지급완료 {len(done)}건</b> <span class="w-small">{_money(done)} · 펼쳐서 보기 ▸</span>'
                       f'</summary><table class="g-tbl">{head}{rows(done)}</table></details>' if done else "")
                    + '</div>', unsafe_allow_html=True)
    if out:
        by = {}
        for c in out:
            by.setdefault(c["status"], []).append(c)
        items = "".join(f'<div class="w-sig"><b>{_e(k)} {len(v)}건 · {_won(v)}</b><div class="w-small">'
                        f'{_e(" · ".join(names.get(c["agency_id"], c["agency_id"]) for c in v[:8]))}{" 외" if len(v) > 8 else ""}</div></div>'
                        for k, v in by.items())
        st.markdown('<div class="w-card"><div class="w-card-hd"><b>이번 회차 제외</b> <span class="w-small">확인이 끝나지 않은 건 · 지급 보류 유지</span></div>'
                    f'{items}</div>', unsafe_allow_html=True)
