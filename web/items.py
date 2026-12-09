"""건별 처리 목록·상세 (w07/item_view.py render_items를 옮김, 12/06).

화면은 판단하지 않는다. 고른 처리를 모아 결재 제출에 넘길 뿐이다. 상태는 S["itst-{작업}"] (Streamlit session_state와 같은 모양).
"""
from __future__ import annotations

from html import escape as _e

from w07 import item_view as iv
from w07.ui import risk_chips

from .stx import Rerun

PASS, COND, HOLD, REJ = iv.PASS, iv.COND, iv.HOLD, iv.REJ
BUNDLE, LIST_COLS = iv.BUNDLE, iv.LIST_COLS


def _metric_html(aid: str, ctx: dict) -> str:
    """12/07 건별 확인 화면의 '정산 지표 · 부정 진단 신호' 카드 (지표 문서 §5 한 줄 요약 모양). 경고는 빨갛게, 나머지는 회색."""
    r = (ctx.get("settle_rows") or {}).get(aid)
    sig = (ctx.get("diag") or {}).get(aid) or []
    if not r and not sig:
        return ""
    warn = {k for k, _ in (r or {}).get("warn", [])}

    def pct(x):
        return "-" if x is None else f"{x * 100:.1f}%"

    def cell(name, val, sub, bad):
        return (f'<div class="w-tile"><div class="w-small">{_e(name)}</div>'
                f'<div class="w-tnum" style="color:{"#DC2626" if bad else "#0F172A"}">{_e(val)}</div>'
                f'<div class="w-small">{_e(sub)}</div></div>')
    body = ""
    if r:
        body += ('<div class="w-tiles" style="grid-template-columns:repeat(3,1fr)">'
                 + cell("① 장려율", pct(r["rate"]), f'중앙값 대비 {r["rate_gap"] * 100:+.1f}%p · 정책보다 {r["policy_gap"]:+,}원'
                        if r["rate_gap"] is not None and r["policy_gap"] is not None else "-", "장려율" in warn)
                 + cell("② 장려금 후 이익", f'{r["contrib"]:,}원' if r["contrib"] is not None else "-", f'이익률 {pct(r["margin"])} · 추정', "이익" in warn)
                 + cell("③ ÷ 매출총이익", pct(r["share"]), "정책 몫 55.7% · 추정", False)
                 + cell("④ 30일 초과 보류", f'{r["hold"]:,}원' if r["hold"] else "없음", "이체 때 자동", False)
                 + cell("⑤ 주문 ÷ 실적", "-" if r["order_ratio"] is None else f'{r["order_ratio"]:.2f}', "기준선 0.23~0.28", "실적 신뢰" in warn)
                 + '</div>')
    if sig:
        body += ('<div style="margin-top:8px"><b>부정 진단 신호</b> '
                 + " ".join(f'<span class="w-chip w-yel">{_e(x)}</span>' for x in sig)
                 + f' <span class="w-small">· 신호 {len(sig)}개 (2개 이상이면 의심 후보) · 정황이지 부정 판단 아님</span></div>')
    return (f'<div class="w-card" style="margin-top:8px"><div class="w-card-hd"><b>정산 지표 · 부정 진단 신호</b>'
            f'<span class="w-small">경고 기준은 예시값 · 확인할 거리 · 이익·원가율은 주문 표본 기준 추정</span></div>{body}</div>')


def _brief_html(l, ev: dict, f: dict | None, item: dict | None, dept: list, ctx: dict, flags_fn, won_fn) -> str:
    """12/09 건별 확인 한 칸 (docs/화면개선시안_결재건별_20261209.html 애프터).
    순서: 결정을 바꾸는 사실(자동 보류) → AI 추천 → 지표(경고만 색) · 부정 진단 신호 수 → 다른 부서 사실 → 더 보기(증감·시스템 판정).
    같은 숫자는 한 번만 — 금액·승인권자·대리점 이름은 오른쪽 결정 칸에만."""
    aid, rid, amt = l["agency_id"], l["rebate_id"], int(l["amount"] or 0)
    out = ""
    h = int((ctx.get("hold") or {}).get(rid) or 0)
    if h:
        whole = h >= amt
        out += (f'<div class="w-sig" style="background:#FFF7ED;border-left:4px solid #EA580C;padding:6px 10px;border-radius:4px">'
                f'<b>{"이 건은 승인해도 이체 때 자동 보류됩니다" if whole else f"승인해도 이체 때 {h:,}원은 자동 보류됩니다"}</b>'
                f'<div class="w-small">30일 초과 연체 → {"장려금 " + format(amt, ",") + "원 전액" if whole else "연체액 한도"} 보류 · '
                f'완납하면 다음 정산 때 지급 (채권관리팀 연체 보류 확인)</div></div>')
    if f and not iv.brief_points([f]):
        f = None
    if item:
        st_word = {1: "확인 표시", 2: "건별 조건", 3: "건별 보류"}.get(item.get("stage"), "-")
        out += (f'<div class="w-sig"><span class="w-chip w-grn">AI 추천</span> <b>{st_word}</b>'
                + (f' — {_e(item["condition"])}' if item.get("condition") else "")
                + (f'<div class="w-small">{_e(item.get("limit_why") or "")}</div>' if item.get("limit_why") else "") + '</div>')
    if f:
        out += (f'<div class="w-sig"><span class="w-chip w-yel">AI 확인할 점</span> {_e(f.get("point", ""))}'
                f'<div class="w-small">근거: {_e(f.get("evidence", ""))} · 확인 필요: {_e(f.get("check", ""))}</div></div>')
    r = (ctx.get("settle_rows") or {}).get(aid)
    sig = (ctx.get("diag") or {}).get(aid) or []
    if r:
        warn = {k for k, _ in r.get("warn", [])}

        def pct(x):
            return "-" if x is None else f"{x * 100:.1f}%"

        def cell(name, val, sub, bad):
            return (f'<div class="w-tile" style="{"border-color:#F59E0B;background:#FFFBEB" if bad else ""}">'
                    f'<div class="w-small">{_e(name)}</div><div class="w-tnum" style="font-size:15px">{_e(val)}</div>'
                    f'<div class="w-small">{_e(sub)}</div></div>')
        rh = int(r.get("hold") or 0)
        out += ('<div style="margin:8px 0 2px"><b>지표</b> <span class="w-small">기준을 벗어난 것만 색 · 경고 기준은 예시값</span></div>'
                '<div class="w-tiles" style="grid-template-columns:repeat(5,1fr)">'
                + cell("① 장려율", pct(r["rate"]), f'중앙값 {r["rate_gap"] * 100:+.1f}%p' if r["rate_gap"] is not None else "-", "장려율" in warn)
                + cell("② 장려금 후 이익", f'{round(r["contrib"] / 10000):,}만원' if r["contrib"] is not None else "-", "추정", "이익" in warn)
                + cell("③ ÷ 매출총이익", pct(r["share"]), "정책 몫 55.7%", False)
                + cell("④ 30일 초과 보류", ("전액" if rh >= amt else f"{round(rh / 10000):,}만원") if rh else "없음", "이체 때 자동", False)
                + cell("⑤ 주문 ÷ 실적", "-" if r["order_ratio"] is None else f'{r["order_ratio"]:.2f}',
                       "기준선 0.23~0.28", "실적 신뢰" in warn)
                + '</div>')
    if sig:
        out += (f'<div style="margin-top:6px"><span class="w-chip w-{"red" if len(sig) >= 2 else "gry"}">부정 진단 신호 {len(sig)}개</span> '
                f'<span class="w-small">{_e(" · ".join(sig))} · 2개부터 의심 후보 · 정황이지 부정 판단 아님</span></div>')
    dept = [(d, x) for d, x in dept or [] if not iv.overlaps_panels(x)]
    if dept:
        out += ('<div style="margin-top:8px">' + "".join(
            f'<div class="w-small" style="margin:2px 0"><span class="w-chip w-gry">{_e(d)}</span> {_e(t)}</div>' for d, t in dept) + '</div>')
    from w07 import rollforward
    fl = flags_fn(ev.get("flags") or "")
    more = (f'<div class="w-small" style="margin:4px 0">시스템 판정: {fl or "표시 없음"} · 필요 승인권자 {_e(ev.get("required_approver") or "-")}'
            + (f' · 그룹 합산 {won_fn(ev.get("group_sum") or 0)}' if ev.get("group_id") else "") + '</div>'
            + rollforward.mini_html([aid], ("장려금",), "장려금 증감 (1~6월, 천원)")
            + '<div class="w-small">이익·원가율은 주문 표본 기준 추정 · 경고 기준은 예시값</div>')
    out += (f'<details style="margin-top:10px"><summary><b>더 보기</b> <span class="w-small">장려금 증감 · 시스템 판정 · 지표 설명 ▸</span>'
            f'</summary>{more}</details>')
    return f'<div class="w-card" style="margin-top:4px">{out}</div>'


def _state(S: dict, wid: str) -> dict:
    return S.setdefault(f"itst-{wid}", {"open": None, "sel": {}, "ok": []})


def render_items(st, S, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold, flags_fn, won_fn,
                 decision=None, ctx=None):
    stt = _state(S, wid)
    SHOW = {**iv.SHOW, PASS: decision if decision in ('승인', '조건부 승인') else '전체 결정대로'}
    ctx = ctx or {}
    if decision == '상신' and not ctx.get('confirm'):
        with st.expander('건별 보류할 건이 있으면 (선택 · 건별 처리는 영업임원이 정함)'):
            return _render(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold,
                           flags_fn, won_fn, stt, SHOW, ctx)
    return _render(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold,
                   flags_fn, won_fn, stt, SHOW, ctx)


def _render(st, wid, lines, evals, names, finds, want2, want3, allow_cond, allow_reject, no_hold, flags_fn, won_fn,
            stt, SHOW, ctx):
    evals = {k: dict(v) if v is not None else {} for k, v in evals.items()}
    rows = [l for l in lines if l["result"] != "제외"]
    by_rid = {l["rebate_id"]: l for l in rows}
    dept_of = ctx.get("dept") or {}
    item_of = ctx.get("items") or {}

    def options(rid):
        return [PASS] + ([COND] if allow_cond and rid in want2 else []) + ([HOLD] if rid not in no_hold else []) \
            + ([REJ] if allow_reject else [])

    def ai_of(rid):
        return HOLD if rid in want3 else COND if (allow_cond and rid in want2) else PASS

    def sel_of(rid):
        v = stt["sel"].get(rid) or ai_of(rid)
        return v if v in options(rid) else PASS

    def label(l):
        return (f'<b>{_e(names.get(l["agency_id"], l["agency_id"]))}</b> <span class="w-small">{l["agency_id"].replace("-", "‑")} · '
                f'{int(l["period_ym"][5:])}월</span>')

    warn_ = dict(ctx.get("diag") or {}, **(ctx.get("settle") or {}))  # 12/07 정산 지표 경고·부정 진단 신호 → 건별 확인 (묶음에서 뺌)
    flagged = [l for l in rows if l["rebate_id"] in want2 or l["rebate_id"] in want3 or l["agency_id"] in finds
               or l["agency_id"] in warn_ or sel_of(l["rebate_id"]) != PASS]
    bundle = [l for l in rows if l not in flagged] if len(rows) > 5 and not stt.get("unbundled") else []
    flagged = [l for l in rows if l not in bundle]
    must = {l["rebate_id"] for l in flagged if l["rebate_id"] in want2 or l["rebate_id"] in want3
            or l["agency_id"] in finds or l["agency_id"] in warn_ or (ctx.get("kinds") or {}).get(l["agency_id"])
            or sel_of(l["rebate_id"]) != PASS}
    whys = stt.setdefault("why", {})

    def pending(but=None):
        out = [l["rebate_id"] for l in flagged if l["rebate_id"] in must and l["rebate_id"] not in stt["ok"] and l["rebate_id"] != but]
        return out + ([BUNDLE] if bundle and not stt.get("bundle_ok") and but != BUNDLE else [])

    if stt["open"] in by_rid:  # ---------------- 상세 (한 건) 2단
        rid = stt["open"]
        l = by_rid[rid]
        ev = evals.get(rid, {})
        f = finds.get(l["agency_id"])
        order = [x["rebate_id"] for x in flagged]
        i = order.index(rid) if rid in order else -1
        nxt = next((x for x in order[i + 1:] if x not in stt["ok"]), None) if i >= 0 else None
        nm = names.get(l["agency_id"], l["agency_id"])
        kinds = (ctx.get("kinds") or {}).get(l["agency_id"]) or ([f.get("kind")] if f else [])
        kinds = [k for k in kinds if k not in iv.OVERLAP_KIND]          # 브리핑 위 칩도 겹치는 종류는 뺌 (12/09)
        # 12/09 애프터안: 탭 없이 한 칸(읽을 것) + 오른쪽 결정 칸. 금액·승인권자·이름은 결정 칸에만
        left, right = st.columns([1.7, 1], gap=32)
        R = right.container(border=True, key=f"decide-it-{wid}-{rid}")
        left.markdown((f'<div style="margin:4px 0 2px">{risk_chips(kinds, True)}</div>' if kinds else "")
                      + _brief_html(l, ev, f, item_of.get(rid), dept_of.get(l["agency_id"], []), ctx, flags_fn, won_fn))
        with R:
            tiles = [("장려금", f'{int(l["amount"] or 0):,}원', f'승인권자 {ev.get("required_approver") or "-"} (규칙)')]
            if ev.get("group_id"):
                tiles.append(("그룹 합산", f'{int(ev.get("group_sum") or 0):,}', "원"))
            st.markdown(iv.decide_head(tiles, title=f'{nm} · {int(l["period_ym"][5:])}월'
                                       + (f' · {i + 1}/{len(order)}' if i >= 0 else ""))
                        + f'<div class="w-small" style="margin:-4px 0 6px">{l["agency_id"].replace("-", "‑")}</div>')
            opts = options(rid)
            cur = sel_of(rid)
            pick = st.selectbox("이 건 처리 (AI 추천 미리 선택)", opts, index=opts.index(cur), key=f"itsel-{wid}-{rid}",
                                fmt=lambda x: SHOW[x])
            hint = {PASS: ("그룹 전체 결정을 따릅니다 (관련자 그룹은 합산 기준이라 한 번에 결정)" if ctx.get("group")
                           else "전체 결정을 따릅니다"),
                    COND: f"승인하되 '{want2.get(rid, '')}' 확인 뒤 지급",
                    HOLD: "이 건만 소명 요청이 생기고 지급이 멈춥니다", REJ: "이 건은 지급하지 않습니다 (사유 필요)"}[pick]
            if not (pick == PASS and not ctx.get("group")):          # 12/09 모든 건 같은 안내는 뺌
                st.markdown(f'<div class="w-small">{_e(hint)}</div>')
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
            if nxt and st.button(f"확인하고 다음 건 ({names.get(by_rid[nxt]['agency_id'], nxt)}) →", key=f"itnext-{wid}-{rid}",
                                 pri=True, wide=True, disabled=blocked):
                _save()
                stt["open"] = nxt
                raise Rerun
            if st.button("이 처리로 확인 → 요약", key=f"itok-{wid}-{rid}", pri=not nxt, wide=True, disabled=blocked):
                _save()
                stt["open"] = None
                raise Rerun
            if pick != ai_of(rid):                                    # 12/09 같을 때는 표시 안 함 (이력에는 남음)
                st.markdown(f'<div class="w-small" style="margin-bottom:12px"><span class="w-chip w-yel">AI 추천과 다름</span>'
                            f' AI 추천 {_e(SHOW[ai_of(rid)])} · 이력에 남음</div>')
    elif stt["open"] == BUNDLE and bundle:  # ---------------- 묶음 확인
        if st.button("← 건별 목록으로", key=f"itback-{wid}"):
            stt["open"] = None
            raise Rerun
        # 12/09 애프터안 (docs/화면개선시안_결재묶음_보류5건_20261209.html): 칸 표 대신
        # 머리 1줄 → 채권 말고 다른 부서 사실(열기) → 이체 때 자동 보류(장려금 큰 순 5곳 + 나머지 펼치기) → 그대로 지급(접기)
        import re as _re
        tot = sum(int(l["amount"] or 0) for l in bundle)
        hold_of = ctx.get("hold") or {}
        held = sorted([l for l in bundle if hold_of.get(l["rebate_id"])], key=lambda l: -int(l["amount"] or 0))
        pay = [l for l in bundle if not hold_of.get(l["rebate_id"])]
        AR_DEPT = "채권관리팀"
        facts = [(l, d, t) for l in bundle for d, t in dept_of.get(l["agency_id"], []) if d != AR_DEPT]

        def ar_nums(aid):
            t = (ctx.get("ar_line") or {}).get(aid) or " ".join(x for d, x in dept_of.get(aid, []) if d == AR_DEPT)
            a = _re.search(r"지급일 기준 (\d+)일", t)
            b = _re.search(r"장려금의 ([\d.]+)배", t)
            return (f"{a.group(1)}일" if a else "-"), (f"{b.group(1)}배" if b else "-")

        def hrow(l):
            days, times = ar_nums(l["agency_id"])
            return (f'<tr><td>{label(l)}</td><td style="text-align:right">{won_fn(l["amount"])}</td>'
                    f'<td style="text-align:right">{days}</td><td style="text-align:right">{times}</td></tr>')
        # 12/09 접힌 표와 펼친 표의 칸 너비를 같게 (두 표가 따로라 고정 너비로 맞춤)
        hcols = ('<colgroup><col style="width:40%"><col style="width:22%"><col style="width:19%"><col style="width:19%"></colgroup>')
        htbl = 'class="v-tbl" style="table-layout:fixed;width:100%;margin-top:4px"'
        hhead = ('<tr><th>대리점</th><th style="text-align:right">장려금 ▼</th><th style="text-align:right">지급일 기준 연체</th>'
                 '<th style="text-align:right">미회수 ÷ 장려금</th></tr>')
        st.markdown(f'<div class="w-card"><div class="w-card-hd"><b>묶음 {len(bundle)}건 · {won_fn(tot)}</b>'
                    f'<span class="w-small">AI · 정산 지표 · 부정 진단 모두 해당 없음</span></div></div>')
        if facts:
            st.markdown(f'<div class="w-card" style="border-left:4px solid #D97706"><div class="w-card-hd">'
                        f'<b>한 번 보고 넘어갈 사실 {len(facts)}건</b><span class="w-small">다른 부서만 아는 사실 · 열면 그 건만 건별 화면으로</span></div></div>')
            for l, d, t in facts:
                cc = st.columns([5.2, 1.4, 1.0], vertical_alignment="center")
                cc[0].markdown(f'{label(l)} <span class="w-chip w-yel">{_e(d)}</span> <span class="w-small">{_e(t)}</span>')
                cc[1].markdown(f'<span class="w-small">{won_fn(l["amount"])}</span>')
                if cc[2].button("열기", key=f"itbf-{wid}-{l['rebate_id']}-{d}"):
                    stt["open"] = l["rebate_id"]
                    raise Rerun
        if held:
            top, rest = held[:5], held[5:]
            st.markdown(
                f'<div class="w-card"><div><span class="w-chip" style="background:#FFEDD5;color:#9A3412">이체 때 자동 보류 {len(held)}건</span> '
                f'<b>장려금 {won_fn(sum(int(l["amount"] or 0) for l in held))}</b></div>'
                f'<div class="w-small">30일 초과 연체 → 승인해도 이체 때 보류(연체액 한도) · 완납하면 다음 정산 때 지급 · 장려금 큰 순</div>'
                f'<table {htbl}>{hcols}{hhead}{"".join(hrow(l) for l in top)}</table>'
                + (f'<details><summary class="w-small">나머지 {len(rest)}곳 더 보기 ▸</summary>'
                   f'<table {htbl}>{hcols}{"".join(hrow(l) for l in rest)}</table></details>' if rest else "")
                + '</div>')
        if pay:
            st.markdown(f'<div class="w-card"><div><span class="w-chip w-grn">그대로 지급 {len(pay)}건</span> '
                        f'<b>{won_fn(sum(int(l["amount"] or 0) for l in pay))}</b></div>'
                        f'<details><summary class="w-small">{len(pay)}곳 보기 ▸</summary><div class="w-small">'
                        + " · ".join(_e(names.get(l["agency_id"], l["agency_id"])) for l in pay) + '</div></details></div>')
        if st.button(f"묶음 {len(bundle)}건 {SHOW[PASS]}으로 확인 → 목록", key=f"itbok-{wid}", pri=True, wide=True):
            for l in bundle:
                stt["sel"][l["rebate_id"]] = PASS
                if l["rebate_id"] not in stt["ok"]:
                    stt["ok"].append(l["rebate_id"])
            stt["bundle_ok"] = True
            stt["open"] = None
            raise Rerun
        if st.button("묶음 풀고 건별로 처리", key=f"itbsplit-{wid}", ter=True):
            stt["unbundled"] = True
            stt["open"] = None
            raise Rerun
    else:  # ---------------- 요약 목록
        stt["open"] = None
        n = {k: sum(1 for r in rows if sel_of(r["rebate_id"]) == k) for k in (PASS, COND, HOLD, REJ)}
        n_ok = sum(1 for l in flagged if l["rebate_id"] in stt["ok"]) + (len(bundle) if stt.get("bundle_ok") else 0)
        st.markdown(f'<div class="v-sec"><b>건별 처리</b><span>{len(rows)}건 · 확인 {n_ok}/{len(flagged) + len(bundle)} · '
                    + " · ".join(f"AI 추천 {SHOW[k]} {v}" for k, v in n.items() if v)
                    + '</span></div>'
                    + ('<div class="w-small" style="margin:-4px 0 8px">건마다 <b>확인</b>을 눌러 확인할 것을 보고 처리를 정합니다. '
                       + (f'위험 신호(AI 확인할 점 · 정산 지표 경고 · 부정 진단 신호)가 없는 {len(bundle)}건은 묶음으로 한 번에 확인합니다(묶음을 풀 수도 있음).' if bundle else '')
                       + '</div>'))

        def hold_chip(rid) -> str:  # 12/07 B+: 판단 없이 '보류 예정' 표시만 (30일 초과 연체 → 이체 때 자동 보류)
            h = (ctx.get("hold") or {}).get(rid)
            return f'<span class="w-chip w-gry" title="이체 때 연체액 한도로 자동 보류 · 완납 시 다음 정산 지급">보류 예정 {h:,}원</span> ' if h else ""

        def settle_chip(aid) -> str:  # 12/07 정산 지표: 기준을 벗어난 것만 빨갛게 (확인할 거리, 부정 판단 아님)
            return "".join(f'<span class="w-chip w-red" title="영업지원팀 정산 지표 · 경고 기준은 예시값">{_e(x)}</span> ' 
                           for _, x in (ctx.get("settle") or {}).get(aid, []))

        def line(l):
            rid = l["rebate_id"]
            sel = sel_of(rid)
            f = finds.get(l["agency_id"])
            done = rid in stt["ok"]
            need = rid in must
            with st.container(border=True):
                cc = st.columns(LIST_COLS, vc=True)
                cc[0].markdown(label(l) + f'<div style="white-space:nowrap">{won_fn(l["amount"])}</div>')
                kinds = (ctx.get("kinds") or {}).get(l["agency_id"]) or ([f.get("kind")] if f else [])
                fl = flags_fn(evals.get(rid, {}).get("flags") or "")
                cc[1].markdown(((f'<span class="w-chip w-grn">✓ {SHOW[sel]}</span> ' if done else
                                 ('<span class="w-chip w-red">확인 필요</span> ' if need else "")
                                 + f'<span class="w-chip {iv.COLOR[sel]}">AI: {SHOW[sel]}</span> ')
                                + (risk_chips(kinds) + " " if kinds else "")
                                + ('<span class="w-chip w-gry">부서 신호</span>' if dept_of.get(l["agency_id"]) else "")
                                + hold_chip(rid)
                                + settle_chip(l["agency_id"])
                                + "".join(f'<span class="w-chip w-yel" title="부정 진단 신호 · 정황이지 부정 판단 아님">{_e(x)}</span> '
                                          for x in (ctx.get("diag") or {}).get(l["agency_id"], []))
                                + f'<div class="w-small">{_e(fl) if fl and fl != "정상" else "판정 표시 없음"}</div>'))
                if cc[2].button(("다시 확인" if done else "확인") if need else ("다시 보기" if done else "보기"),
                                key=f"itopen-{wid}-{rid}", pri=need and not done, wide=True):
                    stt["open"] = rid
                    raise Rerun

        for l in flagged:
            line(l)
        if bundle:
            tot = sum(int(l["amount"] or 0) for l in bundle)
            with st.container(border=True):
                cc = st.columns(LIST_COLS, vc=True)
                cc[0].markdown(f'<b>나머지 {len(bundle)}곳</b><div style="white-space:nowrap">{won_fn(tot)}</div>')
                n_hold = sum(1 for l in bundle if (ctx.get("hold") or {}).get(l["rebate_id"]))
                n_set = sum(1 for l in bundle if (ctx.get("settle") or {}).get(l["agency_id"]))
                cc[1].markdown(f'<span class="w-chip w-grn">{"✓ " if stt.get("bundle_ok") else "AI: "}{SHOW[PASS]}(묶음)</span>'
                               + (f' <span class="w-chip w-gry">보류 예정 {n_hold}건</span>' if n_hold else "")
                               + (f' <span class="w-chip w-red">정산 지표 확인 {n_set}곳</span>' if n_set else "")
                               + '<div class="w-small">위험 신호 없음 (AI · 정산 지표 · 부정 진단) · 묶음으로 한 번에 확인 (풀어서 건별 처리 가능)</div>')
                if cc[2].button("다시 확인" if stt.get("bundle_ok") else "확인", key=f"itbundle-{wid}",
                                pri=not stt.get("bundle_ok"), wide=True):
                    stt["open"] = BUNDLE
                    raise Rerun
            if st.button("묶음 풀고 건별로 처리", key=f"itbsplitl-{wid}", ter=True):
                stt["unbundled"] = True
                raise Rerun
        elif stt.get("unbundled") and len(rows) > 5:
            if st.button("다시 묶기 (AI가 짚지 않은 건)", key=f"itrebundle-{wid}"):
                stt["unbundled"] = False
                raise Rerun
        left_ = pending()
        st.markdown('<div class="w-small" style="margin-top:4px">'
                    + (f'<b style="color:#b42318">확인 필요 {len(left_)}' + ("건(묶음 포함)" if BUNDLE in left_ else "건")
                       + ' 남음</b> · 빨간 [확인] 건을 모두 확인해야 제출됩니다' if left_ else '확인 필요한 건을 모두 확인했습니다')
                    + ' · 회색 [보기] 건은 그룹(전체) 결정이 그대로 적용됩니다(선택)</div>')
    stt["all_ok"] = (all(l["rebate_id"] in stt["ok"] for l in flagged if l["rebate_id"] in must)
                     and (not bundle or bool(stt.get("bundle_ok"))))
    stt["left_n"] = len(pending())
    hold = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == HOLD]
    reject = [r["rebate_id"] for r in rows if sel_of(r["rebate_id"]) == REJ]
    cond = {r["rebate_id"]: want2[r["rebate_id"]] for r in rows if sel_of(r["rebate_id"]) == COND}
    return hold, reject, cond
