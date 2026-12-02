"""채권 검토 화면 (11/29, 시연 영상 틀 · docs/발표/시연화면 채권검토_*.png 시안).

화면은 판단하지 않는다: 채권 카드·추천·전달은 처리기(workflow·arcard·signals)가 만든 저장값을 읽고,
결정은 사건(작업결정)으로 넘긴다. 거부·사유 검사·한도 검사는 모두 처리기가 한다.
- render_ar_review: 채권 검토(코드 이름 채권협의) — 대리점별 카드 + 결정(추천으로 미리 채움) + 보류 사유 + 대사 확인
- render_plan_check: 정상 건 회수 계획 확인(조건 이행) — 회수 계획 카드 + 금액·날짜(추천으로 미리 채움) + 대사 확인
- render_signals: 부서 신호 종합 (결재 화면) / 다른 결재에서 자동으로 들어온 할 일 (모든 작업)
"""
from __future__ import annotations

import json
from datetime import date
from html import escape as _e

from . import arcard, pdfdoc, rollforward, signals


def ui_named(text: str, names: dict) -> str:
    from .ui import named
    return named(text, names)

LV = {"높음": ("w-red", "● 종합 높음"), "주의": ("w-yel", "● 종합 주의"), "낮음": ("w-gry", "낮음")}
CHOICES = ["전액 상계", "일부 상계", "그대로 지급", "회수 계획 확인 후 지급", "보류"]
HOLD_TYPES = ["회수 계획 대기", "입금 확인 중", "금액 다툼", "기타"]


def _man(n) -> str:
    return f"{int(n or 0):,}"


def _latest(s, wid: str):
    row = s.one("SELECT facts_json, result_json, status, model FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))
    if not row:
        return [], {}, None
    return json.loads(row["facts_json"]), {r["단위"]: r for r in json.loads(row["result_json"])}, row


def _unit_title(c: dict, names: dict) -> str:
    if c["단위"].startswith("G-"):
        mem = " · ".join(f'{_e(names.get(a, a))} <span class="w-small">{a.replace("-", "‑")}</span>' for a in c["대리점"])
        return f'<b>{c["단위"]} 관련자 그룹</b> <span class="w-small">{mem}</span>'
    a = c["대리점"][0]
    return f'<b>{_e(names.get(a, a))}</b> <span class="w-small">{a.replace("-", "‑")}</span>'


def card_html(c: dict, rec: dict, names: dict, todo: list | None = None, brief_box: bool = True) -> str:
    """채권 카드 한 장 (지표 타일 · 연령분석 막대 · AI 브리핑 · 예외)."""
    lv = c.get("부서 신호 종합")
    pill = f'<span class="w-chip {LV[lv][0]}">{LV[lv][1]}</span>' if lv in ("높음", "주의") else ""
    est = c.get("추정 90일 초과 잔액")
    tiles = [("미회수 잔액", _man(c["미회수 잔액"]), f'채권 {c["채권 건수"]}건'),
             ("90일 초과", _man(c["90일 초과 잔액"]), f'장기연체율 {c["장기연체율%"]}%' + (f" · 7/1 이후 추정 {_man(est)}" if est is not None else "")),
             ("연체율", f'{c["연체율%"]}%', "만기 지난 잔액 비중"), ("회수율", f'{c["회수율%"]}%', "청구 대비 회수")]
    if c.get("용도") == "회수 계획":
        r = c["회수 계획 추천"]
        tiles[1] = ("회수 계획 추천", _man(r["금액"]), f'{r["날짜"]}까지 · {r["근거"]}')
    th = "".join(f'<div class="w-tile"><div class="w-small">{a}</div><div class="w-tnum">{b}</div><div class="w-small">{_e(x)}</div></div>'
                 for a, b, x in tiles)
    tot = sum(c["연령분석"].values()) or 1
    cols = {"만기 전": "#cbd5e1", "1~30": "#93c5fd", "31~60": "#fcd34d", "61~90": "#fb923c", "90 초과": "#f87171"}
    bar = "".join(f'<div title="{k} {_man(v)}" style="width:{v / tot * 100:.1f}%;background:{cols[k]}"></div>'
                  for k, v in c["연령분석"].items() if v)
    legend = " ".join(f'<span style="white-space:nowrap;font-size:.72rem"><span style="display:inline-block;width:8px;height:8px;'
                      f'border-radius:2px;background:{cols[k]};margin-right:3px"></span>{k} {_man(v)}</span>'
                      for k, v in c["연령분석"].items() if v)  # 12/01 색 범례를 작게
    brief = "".join(f"<li>{_e(x)}</li>" for x in (rec or {}).get("브리핑", []))
    src = (rec or {}).get("출처", "")
    ex = "".join(f'<li class="w-exc">{_e(e["사실"])}</li>' for e in c.get("예외", []))
    head = (f'<div class="w-card"><div class="w-card-hd">{_unit_title(c, names)} {pill}</div>'
            f'<div class="w-tiles">{th}</div>'
            f'<div class="w-small" style="margin-top:6px">연령분석 (기준일 {c["기준일"]}) · 맞출 지급일 {c["맞출 지급일"]}</div>'
            f'<div class="w-bar">{bar}</div><div style="line-height:1.4">{legend}</div>')
    if not brief_box:  # 12/01 두 단 화면: AI 브리핑은 'AI 브리핑' 탭에 따로
        return head + '</div>'
    return (head + f'<div class="w-ai" style="margin-top:8px"><b>AI 브리핑</b> <span class="w-small">{_e(src)} · 참고용 · 확정은 채권관리팀</span>'
            f'<ul>{brief}</ul>' + (f'<div class="w-small"><b>예외</b></div><ul>{ex}</ul>' if ex else "")
            + (f'<div class="w-small"><b>부서 신호 종합에서 온 할 일</b> ' + " · ".join(_e(x) for x in todo) + '</div>' if todo else "")
            + '</div></div>')


def _details(st, c: dict, names: dict, key: str) -> None:
    """접어 두는 근거: 채권·입금·대사·장려금 이력·7/1 이후 입금·회수 계획·보류 정리·대리점별."""
    with st.expander("근거 자세히 (채권·입금·대사·장려금 이력)", expanded=False):
        import pandas as pd
        st.dataframe(pd.DataFrame([{"채권": r["채권"], "대리점": names.get(r["대리점"], r["대리점"]), "만기일": r["만기일"],
                                    "청구액": _man(r["청구액"]), "잔액": _man(r["잔액"]), "연체일": r["연체일"],
                                    "지급일 기준": r["지급일 기준 연체일"] or "-", "대사": r["대사"] or "", "확인": r.get("확인 결과") or ""}
                                   for r in c["채권"]]), hide_index=True, width="stretch")
        st.caption(f'입금 기록 {len(c["입금 기록"])}건 · {c["입금 안내"]}')
        if c["입금 기록"]:
            st.dataframe(pd.DataFrame(c["입금 기록"]), hide_index=True, width="stretch")
        dd = c["대사 차이"]
        st.caption(f'대사 차이 {dd["건수"]}건 (입금 기록 없음 {dd["입금 기록 없음"]}) · 날짜 안 맞는 입금 {len(dd["날짜 안 맞는 입금"])}건'
                   + (f' · 확인됨 {len(dd["확인됨"])}건' if dd.get("확인됨") else ""))
        if c.get("7/1 이후 입금"):
            st.markdown("**7/1 이후 입금 (추정 반영)**  \n" + "  \n".join(
                f'{x["입금"]} {x["입금일"]} {_man(x["금액"])}원 → ' + ", ".join(f'{p["채권"]} {_man(p["금액"])}' for p in x["반영"])
                for x in c["7/1 이후 입금"]))
            st.caption(c.get("추정 안내", ""))
        if c.get("회수 계획"):
            st.markdown("**지난 회수 계획 이행**  \n" + "  \n".join(
                f'{p["업무"]}: {_man(p["금액"])}원 {p["날짜"]}까지 · 입금 {_man(p["입금 합"])}원 → **{p["상태"]}**' for p in c["회수 계획"]))
        if c.get("보류 정리"):
            h = c["보류 정리"]
            st.markdown(f'**보류 정리** — {h["유형"]} · 해제 조건: {h["해제 조건"]} · 기한 {h["기한"]}  \n'
                        f'그동안 들어온 입금: ' + (", ".join(f'{x["입금"]} {_man(x["금액"])}원' for x in h["그동안 들어온 입금"]) or "없음")
                        + f'  \n확인 결과: **{h["확인 결과"]}**')
        if c.get("대리점별"):
            st.dataframe(pd.DataFrame([{"대리점": names.get(m["대리점"], m["대리점"]), "미회수": _man(m["미회수"]),
                                        "90일 초과": _man(m["90일 초과"]), "회수율": f'{m["회수율%"]}%'} for m in c["대리점별"]]),
                         hide_index=True, width="stretch")
        st.caption("장려금 이력: " + " · ".join(f'{h["월"][5:]}월 {_man(h["장려금"])}({h["원본 상태"]})' for h in c["장려금 이력"]))


def _recon_inputs(st, c: dict, pre: dict, key: str) -> dict[str, str]:
    """확인할 대사 → 결과 고르기 (AI 원인 후보로 미리 채움). 결과: {키: '결과[ 대상 채권]'}."""
    out = {}
    items = c.get("확인할 대사", [])
    if not items:
        return out
    st.markdown(f'<div class="w-small"><b>원본 기록 불일치 확인 ({len(items)}건)</b> — 채권 원장과 입금 기록이 어긋난 곳 · '
                '원본은 그대로 두고 확인 결과만 기록 · AI 원인 후보로 미리 채움</div>', unsafe_allow_html=True)
    for it in items:
        p = pre.get(it["키"], {"결과": "추가 확인", "대상 채권": ""})
        cc = st.columns([3, 2, 2], vertical_alignment="center")
        cc[0].markdown(f'<b>{_e(it["내용"])}</b><div class="w-small">{_e(it["종류"])} · {it["키"]}</div>',  # 12/01 무엇이 어긋났는지 먼저
                       unsafe_allow_html=True)
        res = cc[1].selectbox("결과", arcard.RECON_RESULTS, index=arcard.RECON_RESULTS.index(p["결과"]),
                              key=f"rc-{key}-{it['키']}", label_visibility="collapsed")
        tgt = ""
        if res == "연결 오류" and it["키"].startswith("DP-"):
            cands = it.get("후보 채권") or []
            tgt = cc[2].selectbox("맞는 채권", cands or ["(후보 없음)"], key=f"rct-{key}-{it['키']}", label_visibility="collapsed")
            tgt = "" if tgt.startswith("(") else tgt
        elif res != p["결과"]:
            cc[2].markdown('<span class="w-chip w-yel">추천과 다름</span>', unsafe_allow_html=True)
        else:
            cc[2].markdown('<span class="w-chip w-gry">AI 추천과 같음</span>', unsafe_allow_html=True)
        out[it["키"]] = res + (f" {tgt}" if tgt else "")
    return out


def basis_html(draft: dict, cuts: list) -> str:
    """12/01 회수 계획 근거: 코드가 계산한 기준 숫자(월 평균 회수액 → 회당 부담 기준액 → 기준 회차 수)와 AI 조정(±1회차) 이유."""
    b = draft.get("기준") or {}
    n_ai = len(draft.get("분할") or [])
    if not b:
        return (f'<div class="w-small">AI 근거: {_e(draft["메모"])}</div>' if draft.get("메모") else "")
    base_n = int(b.get("기준액으로 나눈 회차 수") or 0)
    diff = n_ai - base_n
    adj = ("기준 그대로" if diff == 0 else f"기준보다 {abs(diff)}회차 {'늘림' if diff > 0 else '줄임'}")
    cap = f" (6회차 상한으로 {min(base_n, len(cuts) or 6)}회까지)" if base_n > (len(cuts) or 6) else ""
    return ('<div class="w-card" style="padding:8px 12px"><div class="w-small"><b>회수 계획 근거</b> · 코드 계산 → AI 조정</div>'
            '<div class="w-tiles" style="grid-template-columns:repeat(4,1fr);margin-top:4px">'
            + "".join(f'<div class="w-tile"><div class="w-small">{a}</div><div class="w-tnum" style="font-size:1.05rem">{v}</div>'
                      f'<div class="w-small">{x}</div></div>' for a, v, x in (
                          ("월 평균 회수액", f'{int(b.get("월 평균 회수액") or 0):,}', "채권 회수액 ÷ 청구 월 수"),
                          ("회당 부담 기준액", f'{int(b.get("회당 부담 기준액") or 0):,}', "월 평균의 1/3 [가정 G54]"),
                          ("기준 회차 수", f"{base_n}회{cap}", "남는 금액 ÷ 기준액"),
                          (f'{draft.get("출처", "AI")} 초안', f"{n_ai}회", adj)))
            + '</div>' + (f'<div class="w-small" style="margin-top:4px">AI 조정 이유: {_e(draft["메모"])}</div>' if draft.get("메모") else "")
            + '</div>')


def plan_box(st, c: dict, draft: dict, rem: int, offset_amt: int, names: dict, key: str, cur: list | None = None,
             editable: bool = True, note: dict | None = None):
    """11/30 상계 뒤 남는 90일 초과 채권의 회수 계획: AI 초안(기간·횟수도 AI)을 미리 채우고 채권관리팀이 고친다.
    돌려줌: (검사 통과한 일정 또는 None, 장기 계획 사유). 장기(3회차 초과)인데 사유가 없으면 일정도 None."""
    import pandas as pd
    dl = c.get("회수 기한") or {}
    cuts = draft.get("회차") or dl.get("회차") or [x for x in (draft.get("1차 기한") or dl.get("1차"),) if x]
    today = dl.get("오늘") or c.get("기준일", "")
    base = cur or (draft.get("분할") if draft.get("남은 90일 초과") == rem else arcard.rescale(draft.get("분할") or [], rem, cuts))
    src = draft.get("출처", "코드 기본안")
    rule = (f"첫 회수 {cuts[0]} 이내 · 회차마다 1번 이상 · 3회차({cuts[min(2, len(cuts) - 1)]}) 넘으면 장기(사유) · 상한 {cuts[-1]}"
            if len(cuts) > 1 else f"{cuts[0]}까지 전액" if cuts else "")
    st.markdown(f'<div class="v-sec" style="margin-top:10px"><b>회수 계획 — 남는 90일 초과 {rem:,}원</b>'
                f'<span>{src} 초안 · {rule}</span></div>', unsafe_allow_html=True)
    st.markdown(basis_html(draft, cuts), unsafe_allow_html=True)  # 12/01 코드 기준 숫자 + AI 조정 이유
    if editable:
        df = pd.DataFrame([{"기한": date.fromisoformat(x["기한"]), "금액": int(x["금액"])} for x in base])
        ed = st.data_editor(df, num_rows="dynamic", key=f"plan-{key}-{rem}", width="stretch",
                            column_config={"기한": st.column_config.DateColumn("기한", format="YYYY-MM-DD"),
                                           "금액": st.column_config.NumberColumn("금액(원)", min_value=1, step=10000, format="%d")})
        sched = [{"기한": str(r["기한"])[:10], "금액": int(r["금액"])} for _, r in ed.iterrows()
                 if pd.notna(r["기한"]) and pd.notna(r["금액"])]
    else:
        sched = base  # 11/30 표 대신 아래 PDF 미리보기로 보여 준다
    ok, issues = arcard.plan_issues(sched, rem, cuts, today)
    tot = sum(x["금액"] for x in sched)
    long_ = bool(ok) and arcard.is_long(ok, cuts)
    st.caption((f"합계 {tot:,}원 · {len(ok)}회 · 검사 통과" if ok else f"합계 {tot:,}원 — " + "; ".join(issues))
               + ("" if not ok or ok == draft.get("분할") else " · AI 초안과 다름(이력에 남음)"))
    why = ""
    if long_:
        st.markdown('<span class="w-chip w-yel">장기 계획 (3회차 초과)</span>', unsafe_allow_html=True)
        if editable:
            why = st.text_input("장기 계획 사유 (필수)", key=f"planwhy-{key}-{rem}",
                                placeholder="예: 고액·최근 입금 주기가 월 1회라 6회 분할")
    pdf = pdfdoc.md_to_pdf(arcard.plan_letter_md(c, names, ok or base, offset_amt, draft.get("메모", "")))
    pdf_in = pdfdoc.md_to_pdf(arcard.plan_letter_md(c, names, ok or base, offset_amt, draft.get("메모", ""), internal=True,
                                                    long_why=why),
                              band="W07 판매장려금 지급통제 · 내부 보관용 (대리점 발송 금지) · 교육용 모의 문서")
    d1, d2 = st.columns(2)
    d1.download_button("대리점 발송용 PDF (상계·회수 계획 안내)", pdf, width="stretch",
                       file_name=f"상계회수계획안내_{c['단위']}.pdf", mime="application/pdf", key=f"planpdf-{key}-{rem}")
    d2.download_button("내부 보관용 PDF (판단 근거 포함)", pdf_in, width="stretch",
                       file_name=f"상계회수계획_내부근거_{c['단위']}.pdf", mime="application/pdf", key=f"planpdfi-{key}-{rem}")
    # 12/01 미리보기는 내부 보관용 하나만 (1~4장은 발송용과 같고, 5장 판단 근거·장기 사유·AI 근거는 내부 보관용에만)
    if st.toggle("PDF 미리보기 (내부 보관용)", key=f"planprev-{key}-{rem}"):
        st.markdown('<div class="w-small"><span class="w-chip w-yel">내부 보관용에만</span> 5장 판단 근거(연체율·회수율·원본 기록 불일치·예외·AI 근거)'
                    + (' · 장기 계획 사유' if long_ else "") + ' — 1~4장은 대리점 발송용과 같음</div>', unsafe_allow_html=True)
        pdfdoc.show_preview(st, pdf_in)
    if long_ and editable and not why.strip():
        if note is not None:
            note["need_why"] = True  # 12/01 버튼이 꺼진 이유를 안내문에 (장기 계획 사유)
        return None, ""
    return ok, why.strip()


def _why(c: dict) -> list[str]:
    """확인할 곳으로 뽑힌 이유 (짧은 이름)."""
    out = [e["종류"] for e in c.get("예외", [])]
    if c.get("부서 신호 종합") == "높음":
        out.append("부서 신호 높음")
    if c.get("보류 정리"):
        out.append("보류 뒤 재검토")
    return out


def _state(st, wid: str) -> dict:
    return st.session_state.setdefault(f"arst-{wid}", {"open": None, "sel": {}, "ok": [], "rc": {}})


def _plan_text(sel: dict) -> str:
    return sel["choice"] + (f" {sel['amt']}" if sel["choice"] == "일부 상계" else "")


def _send(c: dict, sel: dict) -> tuple[int, int]:
    off = c["상계가능"] if sel["choice"] == "전액 상계" else (sel.get("amt") or 0) if sel["choice"] == "일부 상계" else 0
    return off, (0 if sel["choice"] == "보류" else c["장려금"] - off)


def render_ar_review(st, s, w, d: dict, role: str, names: dict, submit) -> None:
    """채권 검토 (대리점별 결정) — 11/29 요약 목록 → 건 선택 → 상세 화면에서 판단."""
    wid = w["work_id"]
    cards, recs, row = _latest(s, wid)
    if not cards:
        st.info("채권 카드가 아직 없습니다.")
        return
    stage = d.get("단계")
    choices = [x for x in CHOICES if not (stage == "재검토" and x == "보류")]
    pre_rc = s.processor.recon_prefill(wid)
    stt = _state(st, wid)
    by_unit = {c["단위"]: c for c in cards}

    def default_sel(c):
        rec = recs.get(c["단위"], {})
        ch = rec.get("추천", "전액 상계")
        ch = ch if ch in choices else "전액 상계"
        return {"choice": ch, "amt": int(rec.get("금액") or 0) or max(1, c["상계가능"] // 2), "ht": HOLD_TYPES[0], "hc": "", "ai": ch}

    def sel_of(c):
        return stt["sel"].get(c["단위"]) or default_sel(c)

    important = [c for c in cards if _why(c) or default_sel(c)["choice"] != "전액 상계"]
    rest = [c for c in cards if c not in important]
    order = [x["단위"] for x in important + rest]

    from . import item_view, ui
    # ---------------- 상세 화면 (한 단위) — 12/01 2단: 왼쪽 탭(읽을 것), 오른쪽 고정 결정 칸
    if stt["open"] in by_unit:
        c = by_unit[stt["open"]]
        k = c["단위"]
        rec = recs.get(k, {})
        todo = [x["task"] for x in signals.deliveries(s, wid) if x["unit"] == k]
        n_rc = len(c.get("확인할 대사", []))
        (t_ai, t_card, t_plan, t_rc, t_doc), R = item_view.two_col(  # 12/02 '문서' 탭 → '증감표' 탭 (PDF는 회수 계획 탭 접힌 칸)
            st, f"ar-{wid}-{k}", ["AI 브리핑", "채권 카드·연령분석", "회수 계획", f"원본 기록 불일치 확인 ({n_rc})", "증감표"])
        idx = order.index(k)
        cur = sel_of(c)
        with R:
            st.markdown(item_view.decide_head([("장려금", _man(c["장려금"]), "원"), ("90일 초과", _man(c["90일 초과 잔액"]), "원"),
                                               ("상계 가능", _man(c["상계가능"]), "원")],
                                              title=f"결정 · {idx + 1}/{len(cards)}")
                        + f'<div style="margin:-2px 0 6px">{_unit_title(c, names)}</div>', unsafe_allow_html=True)
            ch = st.selectbox("결정 (AI 추천 미리 선택)", choices, index=choices.index(cur["choice"]) if cur["choice"] in choices else 0,
                              key=f"arsel-{wid}-{k}")
            amt = cur.get("amt")
            if ch == "일부 상계":
                hi = max(1, c["상계가능"] - 1)
                amt = st.number_input("상계액(원)", min_value=1, max_value=hi, value=min(max(1, int(amt or 1)), hi),
                                      step=10000, key=f"aramt-{wid}-{k}")
            new = {**cur, "choice": ch, "amt": amt}
            off, send = _send(c, new)
            st.markdown(f'<div class="w-small">상계 {_man(off)} → 송금 <b>{_man(send)}원</b>'
                        + (' · <span class="w-chip w-yel">대리점 상계 통지 필요</span>' if off else "") + '</div>',
                        unsafe_allow_html=True)
            if ch == "보류":
                new["ht"] = st.selectbox("보류 사유 유형", HOLD_TYPES, index=HOLD_TYPES.index(cur["ht"]), key=f"arht-{wid}-{k}")
                new["hc"] = st.text_input("해제 조건 (필수)", value=cur["hc"], key=f"arhc-{wid}-{k}",
                                          placeholder="예: 미입금 채권 입금 여부 확인")
            rem = arcard.remaining(c, off)
            plan_slot = st.container()
        with t_ai:
            pts = [("시점 위험", _e(e["사실"]), e["종류"]) for e in c.get("예외", [])]
            folds = ([(f"부서 신호 종합에서 온 할 일 {len(todo)}건", "<ul>" + "".join(f"<li>{_e(x)}</li>" for x in todo) + "</ul>")]
                     if todo else [])
            st.markdown(ui.brief_html(cur["ai"], "<br>".join(_e(x) for x in (rec or {}).get("브리핑", [])[:3]), pts, folds,
                                      note=f'{rec.get("출처", "")} · 참고용 · 확정은 채권관리팀'), unsafe_allow_html=True)
        with t_card:
            st.markdown(card_html(c, rec, names, todo, brief_box=False), unsafe_allow_html=True)
            if c.get("보류 정리"):
                st.markdown(f'**보류 정리** — {_e(c["보류 정리"]["유형"])} · 해제 조건: {_e(c["보류 정리"]["해제 조건"])}')
            _details(st, c, names, f"{wid}-{k}")
        plan_note = {}
        with t_plan:
            if ch != "보류" and rem > 0:  # 11/30 상계 뒤 남는 90일 초과 채권 → 회수 계획 (AI 초안 미리 채움)
                got, why_ = plan_box(st, c, rec.get("회수 계획 초안") or {}, rem, off, names, f"{wid}-{k}",
                                     cur.get("plan") if cur.get("plan_rem") == rem else None, note=plan_note)
                new["plan"], new["plan_rem"], new["plan_why"] = got, rem, why_
            else:
                st.caption("보류라 회수 계획을 만들지 않습니다." if ch == "보류" else "상계 뒤 남는 90일 초과 채권이 없어 회수 계획이 필요 없습니다.")
                new["plan"], new["plan_rem"], new["plan_why"] = None, 0, ""
        with t_rc:
            pre = dict(pre_rc)
            for x, v in stt["rc"].items():
                parts = v.split(" ", 1)
                pre[x] = {"결과": parts[0], "대상 채권": parts[1] if len(parts) > 1 else ""}
            rcs = _recon_inputs(st, c, pre, f"{wid}-{k}")
            if not n_rc:
                st.caption("어긋난 원본 기록이 없습니다.")
        with t_doc:  # 12/02 거래처 증감표 (장려금·채권 기초·증가·감소·기말)
            st.markdown(rollforward.mini_html(c["대리점"], ("장려금", "채권"), f'{_unit_title(c, names)} 장려금·채권 증감표 (1~6월, 천원)'),
                        unsafe_allow_html=True)
        blocked = (ch == "보류" and not new["hc"].strip()) or (new["plan_rem"] > 0 and not new["plan"])
        nxt = next((u for u in order[idx + 1:] if u not in stt["ok"]), None)

        def _save():
            stt["sel"][k] = new
            stt["rc"].update(rcs)
            if k not in stt["ok"]:
                stt["ok"].append(k)

        with plan_slot:
            if new["plan"]:
                st.markdown(f'<div class="w-small">회수 계획 {len(new["plan"])}회 · {new["plan"][0]["기한"][5:]}~{new["plan"][-1]["기한"][5:]}'
                            + (" · 장기" if new.get("plan_why") else "") + " ('회수 계획' 탭)</div>", unsafe_allow_html=True)
            if blocked:
                st.caption("장기 계획(3회차 초과) 사유를 '회수 계획' 탭에 적어야 확인됩니다." if plan_note.get("need_why") and ch != "보류" else
                           "보류 해제 조건을 적어야 확인됩니다." if ch == "보류" else
                           "회수 계획이 검사를 통과해야 확인됩니다 ('회수 계획' 탭 안내 참고).")
            if st.button("이 결정으로 확인 → 요약", type="primary", key=f"arok-{wid}-{k}", disabled=blocked, width="stretch"):
                _save()
                stt["open"] = None
                st.rerun()
            if nxt and st.button(f"확인하고 다음 건 ({nxt}) →", key=f"arnext-{wid}-{k}", disabled=blocked, width="stretch"):
                _save()
                stt["open"] = nxt
                st.rerun()
            same = ch == cur["ai"]
            st.markdown(f'<div class="w-small" style="margin-bottom:12px">{ui.chip("AI 추천과 같음" if same else "AI 추천과 다름", "grn" if same else "yel")}'
                        f' AI 추천 {_e(cur["ai"])} · 이력에 남음</div>', unsafe_allow_html=True)
        return

    # ---------------- 채권 검토 요약 (목록) — 12/02 결재와 같은 틀: 질문 → 건별 처리 목록(확인) → 결정 확인 · 결정 제출
    head = (f'<b>재검토</b> — 보류 뒤 다시 정하는 단계입니다. 보류는 다시 고를 수 없습니다. 확인 결과: {_e(d.get("확인 결과", ""))}'
            if stage == "재검토" else
            "대리점별(관련자 그룹은 그룹 한 번)로 정합니다. 건마다 <b>확인</b>을 눌러 상세를 보고 결정하세요. 결정은 AI 추천으로 미리 채워져 있습니다.")
    n_ok = sum(1 for c in important if c["단위"] in stt["ok"])
    st.markdown(f'<div class="w-q">{len(cards)}단위 장려금을 연체 채권과 상계하고 지급할까요?</div>'
                f'<div class="v-sec" style="margin-top:6px"><b>건별 처리</b><span>{len(cards)}단위 · 확인 {n_ok}/{len(important)} (확인할 곳) · '
                f'AI {_e(row["status"])}</span></div>'
                f'<div class="w-small" style="margin:-4px 0 8px">{head} · 기한 {w["due_date"]} · 상계는 채권 파일 잔액 기준 · 상계액은 송금에서 빠짐</div>',
                unsafe_allow_html=True)
    COLS = [2.2, 3.4, 1.0]  # 12/02 결재 목록과 같은 3칸

    def row_(c, tag):
        k = c["단위"]
        sel = sel_of(c)
        done = k in stt["ok"]
        with st.container(border=True):
            cc = st.columns(COLS, vertical_alignment="center")
            cc[0].markdown(_unit_title(c, names) + f'<div style="white-space:nowrap">{_man(c["장려금"])}원 '
                           f'<span class="w-small">· 90일 초과 {_man(c["90일 초과 잔액"])}</span></div>', unsafe_allow_html=True)
            lab = _plan_text(sel)
            cc[1].markdown((f'<span class="w-chip w-grn">✓ {_e(lab)}</span> ' if done else f'<span class="w-chip w-yel">AI: {_e(lab)}</span> ')
                           + (" ".join(f'<span class="w-chip w-yel">{_e(x)}</span>' for x in _why(c))
                              or '<span class="w-small">예외 없음</span>'), unsafe_allow_html=True)
            if cc[2].button("다시 확인" if done else "확인", key=f"aropen-{wid}-{k}-{tag}", type="secondary" if done else "primary",
                            width="stretch"):
                stt["open"] = k
                st.rerun()

    for c in important:
        row_(c, "i")
    if rest:
        with st.container(border=True):
            cc = st.columns(COLS, vertical_alignment="center")
            cc[0].markdown(f'<b>나머지 {len(rest)}단위</b><div style="white-space:nowrap">{_man(sum(c["장려금"] for c in rest))}원</div>',
                           unsafe_allow_html=True)
            cc[1].markdown('<span class="w-chip w-grn">AI: 전액 상계(묶음)</span>'
                           '<div class="w-small">예외 없음 · AI 추천대로 묶어서 제출 (펼쳐서 건별로 바꿀 수 있음)</div>', unsafe_allow_html=True)
            if cc[2].button("접기" if stt.get("rest_open") else "펼치기", key=f"arrest-{wid}"):
                stt["rest_open"] = not stt.get("rest_open")
                st.rerun()
        if stt.get("rest_open"):
            for c in rest:
                row_(c, "r")

    left = [c["단위"] for c in important if c["단위"] not in stt["ok"]]
    plan, holds, rcs = {}, {}, {}
    for c in cards:
        sel = sel_of(c)
        plan[c["단위"]] = _plan_text(sel)
        if sel["choice"] == "보류":
            holds[c["단위"]] = f'{sel["ht"]}:{sel["hc"]}'
        for x in c.get("확인할 대사", []):
            p = pre_rc.get(x["키"]) or {}
            rcs[x["키"]] = stt["rc"].get(x["키"]) or (p.get("결과", "추가 확인") + (f' {p["대상 채권"]}' if p.get("대상 채권") else ""))
    differ = any(v["choice"] != v["ai"] for v in stt["sel"].values())
    n_off = sum(1 for v in plan.values() if v.startswith(("전액", "일부")))
    plans_ = {k_: v_ for k_, v_ in stt["sel"].items() if v_.get("plan") and v_["choice"] != "보류"}
    n_long = sum(1 for v_ in plans_.values() if v_.get("plan_why"))
    st.markdown('<div class="v-sec" style="margin-top:12px"><b>결정 확인</b><span>지금 고른 결정 기준 · 제출하면 이렇게 됩니다</span></div>'
                + ui.tiles([("상계 합계", f'{_man(sum(_send(c, sel_of(c))[0] for c in cards))}원', f"상계 {n_off}단위"),
                            ("송금 합계", f'{_man(sum(_send(c, sel_of(c))[1] for c in cards))}원', "장려금 − 상계"),
                            ("보류", f"{len(holds)}단위", "해제 조건 확인 뒤 재검토"),
                            ("회수 계획", f"{len(plans_)}단위", f"장기 {n_long}" if n_long else "상계 뒤 남는 90일 초과")])
                + f'<div class="w-small" style="margin-top:6px">원본 기록 불일치 {len(rcs)}건 기록</div>', unsafe_allow_html=True)
    note = ""
    if differ or holds:  # 12/01 사유는 추천과 다르거나 보류일 때만
        note = st.text_input("사유 (필수 — 추천과 다르게 고르거나 보류함)", key=f"arnote-{wid}")
    why_blocked = ([f"확인할 곳 {len(left)}단위를 더 확인하세요"] if left else [])         + (["사유를 적으세요"] if (differ or holds) and not note.strip() else [])         + ([f"담당은 {w['assignee']}입니다. 오른쪽 위에서 역할을 바꾸세요"] if role != w["assignee"] else [])
    if why_blocked:
        st.caption(" · ".join(why_blocked))
    if st.button(f"결정 제출 ({len(cards)}단위) →", type="primary", key=f"arsubmit-{wid}", disabled=bool(why_blocked)):
        st.session_state.pop(f"arst-{wid}", None)
        submit({"work_id": wid, "decision": "대리점별 결정", "decided_by": role, "items": "", "condition": "", "note": note,
                "checked": "", "opinion": "", "agency_plan": ";".join(f"{k}={v}" for k, v in plan.items()),
                "holds": ";".join(f"{k}={v}" for k, v in holds.items()),
                "recovery_plans": json.dumps({k_: ({"분할": v_["plan"], "사유": v_["plan_why"]} if v_.get("plan_why") else v_["plan"])
                                              for k_, v_ in plans_.items()}, ensure_ascii=False),
                "recon_checks": ";".join(f"{k}={v}" for k, v in rcs.items())},
               f"{wid} 대리점별 결정 ({role}, 화면)")
    st.markdown(f'<div class="w-small">{ui.chip("AI 추천과 다름" if differ else "AI 추천과 같음", "yel" if differ else "grn")} 이력에 남음</div>',
                unsafe_allow_html=True)


def render_plan_check(st, s, w, d: dict, role: str, names: dict, submit, today: date) -> None:
    """정상 건 회수 계획 확인 (조건 이행, 채권관리팀). 11/29: 요약 목록 → 대리점 확인(상세) → 모두 확인하면 결정."""
    wid = w["work_id"]
    cards, recs, row = _latest(s, wid)
    stt = st.session_state.setdefault(f"pcst-{wid}", {"open": None, "ok": [], "rc": {}})
    by_unit = {c["단위"]: c for c in cards}
    pre_rc = s.processor.recon_prefill(wid)
    if stt["open"] in by_unit:
        # ---------------- 상세 (한 단위) — 12/02 2단: 왼쪽 탭(AI 브리핑·채권 카드·회수 계획·원본 기록·증감표), 오른쪽 고정 칸
        from . import item_view, ui
        c = by_unit[stt["open"]]
        rec = recs.get(c["단위"], {})
        n_rc = len(c.get("확인할 대사", []))
        (t_ai, t_card, t_plan, t_rc, t_rf), R = item_view.two_col(
            st, f"pc-{wid}-{c['단위']}", ["AI 브리핑", "채권 카드·연령분석", "회수 계획", f"원본 기록 불일치 확인 ({n_rc})", "증감표"])
        with t_ai:
            st.markdown(ui.brief_html("회수 계획 확인 후 그대로 지급", "<br>".join(_e(x) for x in (rec or {}).get("브리핑", [])[:3]),
                                      [("시점 위험", _e(e["사실"]), e["종류"]) for e in c.get("예외", [])],
                                      note=f'{rec.get("출처", "")} · 참고용 · 확정은 채권관리팀'), unsafe_allow_html=True)
        with t_card:
            st.markdown(card_html(c, rec, names, brief_box=False), unsafe_allow_html=True)
            _details(st, c, names, f"{wid}-{c['단위']}")
        with t_plan:
            _dr = rec.get("회수 계획 초안") or {}
            if _dr.get("분할"):  # 11/30 AI 회수 계획 초안 (지급일 90일 초과분, 회차 마감까지 전액) · PDF 미리보기는 접힌 칸
                plan_box(st, c, _dr, _dr["남은 90일 초과"], 0, names, f"{wid}-{c['단위']}", editable=False)
            else:
                st.caption("AI 회수 계획 초안이 없습니다.")
        with t_rc:
            def _back(v):  # 저장한 결과 문자열 '결과[ AR-…]' → 미리 채움 모양
                r_, _, x_ = v.partition(" AR-")
                return {"결과": r_, "대상 채권": ("AR-" + x_) if x_ else ""}
            rc = _recon_inputs(st, c, {**pre_rc, **{k: _back(v) for k, v in stt["rc"].items()}}, f"{wid}-{c['단위']}")
            if not n_rc:
                st.caption("어긋난 원본 기록이 없습니다.")
        with t_rf:
            st.markdown(rollforward.mini_html(c["대리점"], ("장려금", "채권"), f'{_unit_title(c, names)} 장려금·채권 증감표 (1~6월, 천원)'),
                        unsafe_allow_html=True)
        order = [x["단위"] for x in cards]
        i = order.index(c["단위"])
        nxt = next((u for u in order[i + 1:] if u not in stt["ok"]), None)
        with R:
            r_ = c.get("회수 계획 추천") or {}
            st.markdown(item_view.decide_head([("장려금", _man(c["장려금"]), "원 · 그대로 지급"),
                                               ("90일 초과", _man(c["90일 초과 잔액"]), "원"),
                                               ("회수 계획 추천", _man(r_.get("금액")), f'{r_.get("날짜", "-")}까지')],
                                              title=f"확인 · {i + 1}/{len(order)}")
                        + f'<div style="margin:-2px 0 6px">{_unit_title(c, names)}</div>'
                        + '<div class="w-small">상계 대상이 아님 · 회수 계획을 확인하고 장려금은 그대로 지급</div>', unsafe_allow_html=True)
            if st.button("이 곳 확인 → 요약", type="primary", key=f"pcok-{wid}", width="stretch"):
                stt["rc"].update(rc)
                if c["단위"] not in stt["ok"]:
                    stt["ok"].append(c["단위"])
                stt["open"] = None
                st.rerun()
            if nxt and st.button(f"확인하고 다음 곳 ({nxt}) →", key=f"pcnext-{wid}", width="stretch"):
                stt["rc"].update(rc)
                if c["단위"] not in stt["ok"]:
                    stt["ok"].append(c["단위"])
                stt["open"] = nxt
                st.rerun()
            st.markdown('<div class="w-small" style="margin-bottom:12px">결정은 요약 화면에서 모두 확인한 뒤 · 이력에 남음</div>',
                        unsafe_allow_html=True)
        return
    # ---------------- 요약 목록
    st.markdown('<div class="w-ai">정상 건이지만 지급일에는 90일을 넘거나 미회수가 큰 곳입니다. <b>상계 대상이 아니고</b>, '
                '회수 계획을 확인한 뒤 장려금을 그대로 지급합니다. 곳마다 <b>확인</b>을 눌러 채권 카드를 보고, 모두 확인하면 결정합니다.</div>',
                unsafe_allow_html=True)
    tot_plan = sum((c.get("회수 계획 추천") or {}).get("금액", 0) for c in cards)
    st.markdown(f'<div class="v-sec"><b>회수 계획 확인 {len(cards)}곳</b><span>확인 {len(stt["ok"])}/{len(cards)} · '
                f'추천 회수 계획 합계 {tot_plan:,}원</span></div>', unsafe_allow_html=True)
    for c in cards:
        plan = c.get("회수 계획 추천") or {}
        late = max((r.get("지급일 기준 연체일") or 0 for r in c.get("채권", [])), default=0)
        done = c["단위"] in stt["ok"]
        with st.container(border=True):
            cc = st.columns([2.6, 1.6, 1.6, 2.2, 1.0], vertical_alignment="center")
            cc[0].markdown(_unit_title(c, names), unsafe_allow_html=True)
            cc[1].markdown(f'<div class="w-small">지급일 기준 연체</div><b>{late}일</b>', unsafe_allow_html=True)
            cc[2].markdown(f'<div class="w-small">미회수 · 회수율</div><b>{_man(c.get("미회수 잔액", 0))}</b> · {c.get("회수율%", "-")}%',
                           unsafe_allow_html=True)
            _sp = (recs.get(c["단위"], {}).get("회수 계획 초안") or {}).get("분할") or []  # 12/01 23번: 여러 회차
            cc[3].markdown(f'<div class="w-small">AI 추천 회수 계획</div><b>{plan.get("금액", 0):,}원</b> · '
                           + (f'{len(_sp)}회 · {_sp[-1]["기한"][5:]}까지' if _sp else f'{plan.get("날짜", "-")[5:]}까지')
                           + (' <span class="w-chip w-grn">✓ 확인</span>' if done else ""), unsafe_allow_html=True)
            if cc[4].button("다시 확인" if done else "확인", key=f"pcopen-{wid}-{c['단위']}", type="secondary" if done else "primary"):
                stt["open"] = c["단위"]
                st.rerun()
    all_ok = len(stt["ok"]) >= len(cards)
    if not all_ok:
        st.info(f"모든 곳을 확인하면 결정 칸이 나타납니다 (남은 확인 {len(cards) - len(stt['ok'])}곳).")
        return
    rcs = dict(stt["rc"])  # 곳마다 확인할 때 고른 대사 결과
    pre = s.processor.plan_prefill(wid)
    amt0, day0 = (pre.split("@") + [""])[:2] if pre else ("0", today.isoformat())
    with st.container(border=True):
        st.markdown('<div class="v-sec"><b>결정</b><span>AI 추천으로 미리 채움 · 다르면 사유</span></div>', unsafe_allow_html=True)
        dec = st.radio("결정", ["이행", "미이행"], horizontal=True, key=f"pcdec-{wid}")
        plan_txt = ""
        if dec == "이행":
            cc = st.columns(2)
            amt = cc[0].number_input("회수 계획 금액(원, 합계)", min_value=1, value=max(1, int(amt0 or 1)), step=100000, key=f"pcamt-{wid}")
            day = cc[1].date_input("회수 날짜까지", value=date.fromisoformat(day0) if day0 else today, min_value=today, key=f"pcday-{wid}")
            plan_txt = f"{amt}@{day.isoformat()}"
            st.caption("AI 추천과 같음" if plan_txt == pre else f"추천({pre})과 다름 → 사유 필요")
        else:
            st.caption("회수 계획을 받지 못함 → 지급하지 않고 결재자에게 새 승인 작업이 생깁니다(R10)")
        note = st.text_input("사유 / 확인 내용", key=f"pcnote-{wid}")
        if st.button("확인 제출 →", type="primary", key=f"pcsubmit-{wid}", disabled=role != w["assignee"]):
            submit({"work_id": wid, "decision": dec, "decided_by": role, "items": "", "condition": "", "note": note,
                    "checked": "", "opinion": "", "recovery_plan": plan_txt,
                    "recon_checks": ";".join(f"{k}={v}" for k, v in rcs.items())}, f"{wid} 회수 계획 확인 {dec} ({role}, 화면)")


def render_signals(st, s, wid: str, names: dict, kind: str, box=None, summary: bool = False) -> None:
    """결재 화면: 부서 신호 종합(주의 이상) · 모든 작업: 다른 결재에서 자동으로 들어온 할 일.
    box: 11/29 결재 화면의 '근거 모아 보기' 칸(접기 안)에 그릴 때. 그 안에서는 접기를 HTML details로 쓴다.
    summary: 12/02 기본은 끔 — 부서 신호는 건별 확인 화면(건마다 '부서 신호'·'신호 겹침' 줄)과 '부서 신호 겹침' 결재로
    보이므로, 결재 단위 요약 칸은 같은 사실의 반복이다. 다른 부서에서 넘어온 할 일(인계)은 그대로 보인다."""
    out = box or st
    if kind == "승인" and summary:
        row = s.one("SELECT result_json, facts_json, status FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (wid,))
        if row:
            res = [u for u in json.loads(row["result_json"]) if u["level"] != "낮음"]
            facts = {u["unit"]: u for u in json.loads(row["facts_json"])["단위"]}
            if res:
                # 11/29: 규칙 판정·AI 확인할 점과 같은 내용뿐인 곳은 접고, 다른 부서만 아는 사실이 있는 곳만 펼친다
                ai_kinds, overdue = {}, set()
                fr = s.one("SELECT findings_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
                for it in (json.loads(fr["findings_json"] or "[]") if fr else []):
                    ai_kinds.setdefault(it.get("agency"), set()).add(it.get("kind"))
                for l in s.q("SELECT c.agency_id, e.overdue_ar FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
                             "JOIN claim_eval e ON e.rebate_id=c.rebate_id AND e.run_id=c.last_run_id WHERE l.work_id=?", (wid,)):
                    if l["overdue_ar"]:
                        overdue.add(l["agency_id"])
                body, body_all, n_same = "", "", 0
                for u in sorted(res, key=lambda u: (u["level"] != "높음", u["unit"])):
                    f = facts[u["unit"]]
                    who = _unit_title({"단위": u["unit"], "대리점": f["members"]}, names)
                    new, same = signals.split_new(f, ai_kinds, overdue)
                    depts = " · ".join(f'<span class="w-chip w-gry">{d}</span>' for d, ls in f["cards"].items() if any(l["notable"] for l in ls))
                    one = (f'<div class="w-sig"><div>{who} <span class="w-chip {LV[u["level"]][0]}">{LV[u["level"]][1]}</span> {depts}</div>'
                           f'<div class="w-small">{_e(u["why"])}</div></div>')
                    body_all += one
                    if not new:
                        n_same += 1
                        continue
                    news = "".join(f'<li><span class="w-chip w-blu">새로 알게 된 것</span> <b>{_e(l["dept"])}</b> '
                                   f'{_e(ui_named(l["text"], names))}</li>' for l in new)
                    body += (f'<div class="w-sig"><div>{who} <span class="w-chip {LV[u["level"]][0]}">{LV[u["level"]][1]}</span></div>'
                             f'<ul style="margin:4px 0 2px;padding-left:18px">{news}</ul>'
                             f'<div class="w-small">AI 종합: {_e(u["why"])}</div></div>')
                if body:
                    out.markdown(f'<div class="w-ai"><b>부서 신호 종합 — 판정·AI에 없는 사실</b> '
                                f'<span class="w-small">AI {_e(row["status"])} · 다른 부서만 아는 사실 · 참고용</span>{body}</div>',
                                unsafe_allow_html=True)
                head_ = f"부서 신호 종합 전체 {len(res)}곳" + (f" — {n_same}곳은 판정·AI와 같은 내용이라 접음" if n_same else "")
                if box is not None:
                    out.markdown(f'<details><summary><b>{_e(head_)}</b> ▸</summary><div class="w-ai" style="margin:0">{body_all}</div></details>',
                                 unsafe_allow_html=True)
                else:
                    with st.expander(head_):
                        st.markdown(f'<div class="w-ai" style="margin:0">{body_all}</div>', unsafe_allow_html=True)
    if kind == "채권협의":  # 채권 검토는 대리점 카드 안에 보여 준다 (목록이 길어짐)
        return
    got = [x for x in signals.deliveries(s, wid) if x["level"] != "낮음"]  # 12/02 종합 '낮음' 단위의 할 일은 올리지 않음
    if got:
        li = "".join(f'<li><span class="w-chip {LV.get(x["level"], ("w-gry", ""))[0]}">{x["level"]}</span> '
                     f'<b>{_e(x["dept"])}</b> → {_e(x["task"])} <span class="w-small">({x["unit"]} · {x["from"]}'
                     + (" · 담당 업무 없음" if x["waiting"] else "") + ")</span></li>" for x in got)
        hi = sum(1 for x in got if x["level"] in ("높음", "주의"))
        head_ = (f"다른 부서에서 넘어온 확인할 일 {len(got)}건" + (f" (주의 이상 {hi}건)" if hi else "")
                 + " — 부서 신호 종합에서 자동 전달 · 누를 것 없음")
        if box is not None:
            out.markdown(f'<details><summary>{_e(head_)} ▸</summary><ul>{li}</ul></details>', unsafe_allow_html=True)
        else:
            with st.expander(head_):
                st.markdown(f'<ul>{li}</ul>', unsafe_allow_html=True)
