"""채권 검토 · 회수 계획 확인 화면 (w07/ar_view.py의 Streamlit 부분을 stx로 옮김, 12/06).

HTML 조각(card_html · basis_html · _unit_title · _why 등)과 계산은 ar_view 것을 그대로 쓴다.
단추를 누르면 Rerun · submit(예외)으로 알린다 (work.py와 같다).
"""
from __future__ import annotations

import json
from datetime import date
from html import escape as _e

from w07 import arcard, config, item_view, pdfdoc, rollforward, signals, ui
from w07.ar_view import CHOICES, HOLD_TYPES, _latest, _man, _plan_text, _send, _unit_title, _why, basis_html, card_html

from .stx import Rerun


def _two_col(st, key: str, tabs: list[str]):
    left, right = st.columns([1.7, 1], gap=32)
    return left.tabs(tabs, key=f"tabs-{key}"), right.container(border=True, key=f"decide-{key}")


def _df(st, rows: list[dict]) -> None:
    from .work import _df as df
    df(st, rows)


def _details(st, c: dict, names: dict, key: str) -> None:
    with st.expander("근거 자세히 (채권·입금·대사·장려금 이력)", expanded=False):
        _df(st, [{"채권": r["채권"], "대리점": names.get(r["대리점"], r["대리점"]), "만기일": r["만기일"],
                  "청구액": _man(r["청구액"]), "잔액": _man(r["잔액"]), "연체일": r["연체일"],
                  "지급일 기준": r["지급일 기준 연체일"] or "-", "대사": r["대사"] or "", "확인": r.get("확인 결과") or ""}
                 for r in c["채권"]])
        st.caption(f'입금 기록 {len(c["입금 기록"])}건 · {c["입금 안내"]}')
        if c["입금 기록"]:
            _df(st, c["입금 기록"])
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
            _df(st, [{"대리점": names.get(m["대리점"], m["대리점"]), "미회수": _man(m["미회수"]),
                      "90일 초과": _man(m["90일 초과"]), "회수율": f'{m["회수율%"]}%'} for m in c["대리점별"]])
        st.caption("장려금 이력: " + " · ".join(f'{h["월"][5:]}월 {_man(h["장려금"])}({h["원본 상태"]})' for h in c["장려금 이력"]))


def _recon_inputs(st, c: dict, pre: dict, key: str) -> dict[str, str]:
    out = {}
    items = c.get("확인할 대사", [])
    if not items:
        return out
    st.markdown(f'<div class="w-small"><b>원본 기록 불일치 확인 ({len(items)}건)</b> — 채권 원장과 입금 기록이 어긋난 곳 · '
                '원본은 그대로 두고 확인 결과만 기록 · AI 원인 후보로 미리 채움</div>')
    for it in items:
        p = pre.get(it["키"], {"결과": "추가 확인", "대상 채권": ""})
        cc = st.columns([3, 2, 2], vc=True)
        cc[0].markdown(f'<b>{_e(it["내용"])}</b><div class="w-small">{_e(it["종류"])} · {it["키"]}</div>')
        res = cc[1].selectbox("결과", arcard.RECON_RESULTS, index=arcard.RECON_RESULTS.index(p["결과"]),
                              key=f"rc-{key}-{it['키']}", hide_label=True)
        tgt = ""
        if res == "연결 오류" and it["키"].startswith("DP-"):
            cands = it.get("후보 채권") or []
            tgt = cc[2].selectbox("맞는 채권", cands or ["(후보 없음)"], key=f"rct-{key}-{it['키']}", hide_label=True)
            tgt = "" if tgt.startswith("(") else tgt
        elif res != p["결과"]:
            cc[2].markdown('<span class="w-chip w-yel">추천과 다름</span>')
        else:
            cc[2].markdown('<span class="w-chip w-gry">AI 추천과 같음</span>')
        out[it["키"]] = res + (f" {tgt}" if tgt else "")
    return out


def plan_box(st, c: dict, draft: dict, rem: int, offset_amt: int, names: dict, key: str, cur: list | None = None,
             editable: bool = True, note: dict | None = None):
    if not config.AR_OFFSET_FLOW:  # 12/07 B+: 회수 계획 박스·상계·회수 계획 PDF 숨김 (2단계 A에서 삭제)
        st.caption("회수 계획 초안은 쓰지 않습니다 (12/07 상계·회수 계획 걷어냄). 연체는 이체 때 30일 보류로 처리합니다.")
        return None, ""
    dl = c.get("회수 기한") or {}
    cuts = draft.get("회차") or dl.get("회차") or [x for x in (draft.get("1차 기한") or dl.get("1차"),) if x]
    today = dl.get("오늘") or c.get("기준일", "")
    base = cur or (draft.get("분할") if draft.get("남은 90일 초과") == rem else arcard.rescale(draft.get("분할") or [], rem, cuts))
    src = draft.get("출처", "코드 기본안")
    rule = (f"첫 회수 {cuts[0]} 이내 · 회차마다 1번 이상 · 3회차({cuts[min(2, len(cuts) - 1)]}) 넘으면 장기(사유) · 상한 {cuts[-1]}"
            if len(cuts) > 1 else f"{cuts[0]}까지 전액" if cuts else "")
    st.markdown(f'<div class="v-sec" style="margin-top:10px"><b>회수 계획 — 남는 90일 초과 {rem:,}원</b>'
                f'<span>{src} 초안 · {rule}</span></div>')
    st.markdown(basis_html(draft, cuts))
    if editable:
        ed = st.data_editor([{"기한": x["기한"][:10], "금액": int(x["금액"])} for x in base], key=f"plan-{key}-{rem}",
                            cols={"기한": ("기한", "date"), "금액": ("금액(원)", "int")})
        sched = [{"기한": str(r["기한"])[:10], "금액": int(r["금액"])} for r in ed
                 if r.get("기한") and r.get("금액") and int(r["금액"]) >= 1]
    else:
        sched = base
    ok, issues = arcard.plan_issues(sched, rem, cuts, today)
    tot = sum(x["금액"] for x in sched)
    long_ = bool(ok) and arcard.is_long(ok, cuts)
    st.caption((f"합계 {tot:,}원 · {len(ok)}회 · 검사 통과" if ok else f"합계 {tot:,}원 — " + "; ".join(issues))
               + ("" if not ok or ok == draft.get("분할") else " · AI 초안과 다름(이력에 남음)"))
    why = ""
    if long_:
        st.markdown('<span class="w-chip w-yel">장기 계획 (3회차 초과)</span>')
        if editable:
            why = st.text_input("장기 계획 사유 (필수)", key=f"planwhy-{key}-{rem}",
                                placeholder="예: 고액·최근 입금 주기가 월 1회라 6회 분할")
    pdf = pdfdoc.md_to_pdf(arcard.plan_letter_md(c, names, ok or base, offset_amt, draft.get("메모", "")))
    pdf_in = pdfdoc.md_to_pdf(arcard.plan_letter_md(c, names, ok or base, offset_amt, draft.get("메모", ""), internal=True,
                                                    long_why=why),
                              band="W07 판매장려금 지급통제 · 내부 보관용 (대리점 발송 금지) · 교육용 모의 문서")
    d1, d2 = st.columns(2)
    d1.download_button("대리점 발송용 PDF (상계·회수 계획 안내)", pdf, wide=True,
                       file_name=f"상계회수계획안내_{c['단위']}.pdf", mime="application/pdf", key=f"planpdf-{key}-{rem}")
    d2.download_button("내부 보관용 PDF (판단 근거 포함)", pdf_in, wide=True,
                       file_name=f"상계회수계획_내부근거_{c['단위']}.pdf", mime="application/pdf", key=f"planpdfi-{key}-{rem}")
    if st.toggle("PDF 미리보기 (내부 보관용)", key=f"planprev-{key}-{rem}"):
        st.markdown('<div class="w-small"><span class="w-chip w-yel">내부 보관용에만</span> 5장 판단 근거(연체율·회수율·원본 기록 불일치·예외·AI 근거)'
                    + (' · 장기 계획 사유' if long_ else "") + ' — 1~4장은 대리점 발송용과 같음</div>')
        pdfdoc.show_preview(st, pdf_in)
    if long_ and editable and not why.strip():
        if note is not None:
            note["need_why"] = True
        return None, ""
    return ok, why.strip()


def render_hold_check(st, S: dict, s, w, d: dict, role: str, names: dict, submit) -> None:
    """12/07 B+ 연체 보류 확인 (상계 대신). 채권관리팀은 결정하지 않고 '이번 달 보류 대상'을 확인만 한다.
    보류액은 규칙(약정일 지나 30일 초과 연체 → 연체액 한도)대로 이체 때 자동으로 빠지고, 완납되면 다음 정산에 지급된다.
    기록이 틀리면 '기록 정정 요청' → 채권·입금 기록 맞추기(회계팀 확인). 예외 지급 선택지는 없다."""
    wid = w["work_id"]
    plan = s.processor.hold_plan(d["귀속월"])
    units = [u for u in plan["units"] if u["held"]]
    st.markdown(f'<div class="w-q">{_e(d["귀속월"])} 이번 달 보류 대상 {len(units)}단위를 확인했나요?</div>'
                f'<div class="w-small" style="margin:-2px 0 8px">약정일(청구 후 60일)이 지나 {plan["hold_days"]}일 넘게 연체한 판정단위(관련자 그룹)는 '
                f'그 달 장려금을 <b>연체액 한도로 자동 보류</b>하고, 완납되면 다음 정산에 지급합니다. 상계는 없습니다. '
                f'채권 {plan["asof"]} 기준 + 이후 입금 반영 · 결정은 없고 확인만 합니다.</div>'
                + ui.tiles([("보류 대상", f"{len(units)}단위", f"대리점 {plan['held_agencies']}곳"),
                            ("보류액", f"{_man(plan['hold_total'])}원", "이체 때 자동 차감"),
                            ("이번 달 장려금", f"{_man(plan['amount_before'])}원", f"보류 후 {_man(plan['amount_after'])}원")]))
    st.markdown('<div class="v-sec" style="margin-top:10px"><b>이번 달 보류 대상</b><span>보류액 큰 순 · 원</span></div>')
    if units:
        _df(st, [{"대리점": ", ".join(f'{names.get(a, a)} ({a})' for a in u["members"]) + (f' · {u["unit"]}' if u["unit"].startswith("G-") else ""),
                  "최대 연체일": f'{u["max_overdue_days"]}일', "연체액": f'{u["overdue"]:,}', "보류액": f'{u["hold"]:,}',
                  "사유": u["reason"]} for u in units])
    else:
        st.caption("지금 기록으로는 보류 대상이 없습니다 (완납했거나 30일 이하 연체).")
    if d.get("정정 요청"):
        st.markdown('<div class="w-small"><b>기록 정정 요청</b> (채권·입금 기록 맞추기 → 회계팀 확인)<br>'
                    + "<br>".join(f'{_e(x["날짜"])} {_e(x["요청자"])}: {_e(x["내용"])}' for x in d["정정 요청"]) + '</div>')
    if _is_open(w):
        note = st.text_input("메모 (기록 정정 요청이면 필수 — 어느 채권·입금 기록이 틀렸는지)", key=f"hcnote-{wid}")
        mine = role == w["assignee"]
        if not mine:
            st.caption(f"담당은 {w['assignee']}입니다. 오른쪽 위에서 역할을 바꾸세요")
        c1, c2 = st.columns(2)
        if c1.button("보류 확인", pri=True, key=f"hcok-{wid}", disabled=not mine, wide=True, busy=True):
            submit({"work_id": wid, "decision": "확인", "decided_by": role, "items": "", "condition": "", "note": note,
                    "checked": "", "opinion": ""}, f"{wid} 연체 보류 확인 ({role}, 화면)")
        if c2.button("기록 정정 요청", key=f"hcfix-{wid}", disabled=not mine or not note.strip(), wide=True, busy=True):
            submit({"work_id": wid, "decision": "추가 확인 요청", "decided_by": role, "items": "", "condition": "", "note": note,
                    "checked": "", "opinion": ""}, f"{wid} 기록 정정 요청 ({role}, 화면)")
        st.caption("보류 확인은 기록만 남고 지급액을 바꾸지 않습니다. 기록이 틀리면 '기록 정정 요청' → 회계팀 확인 뒤 입금이 바로잡히면 보류가 다시 계산됩니다.")


def _is_open(w) -> bool:
    from w07.enums import OPEN_WORK, WorkStatus
    return WorkStatus(w["status"]) in OPEN_WORK


def render_ar_review(st, S: dict, s, w, d: dict, role: str, names: dict, submit) -> None:
    """채권 검토 (대리점별 결정) — 요약 목록 → 건 선택 → 상세 2단.
    12/07 B+: 상계 흐름(config.AR_OFFSET_FLOW)이 꺼져 있으면 상계 선택지·상계액·송금 합계·회수 계획·PDF를 숨기고
    연체 보류 확인 화면만 보인다. 이 함수의 상계 부분은 2단계(A)에서 지운다."""
    if not config.AR_OFFSET_FLOW:
        if d.get("유형") == "보류확인":
            return render_hold_check(st, S, s, w, d, role, names, submit)
        st.info("상계 검토는 쓰지 않습니다 (12/07 평가자 지적으로 걷어냄). 연체는 이체 때 30일 보류로 처리합니다.")
        return
    wid = w["work_id"]
    cards, recs, row = _latest(s, wid)
    if not cards:
        st.info("채권 카드가 아직 없습니다.")
        return
    stage = d.get("단계")
    choices = [x for x in CHOICES if not (stage == "재검토" and x == "보류")]
    pre_rc = s.processor.recon_prefill(wid)
    stt = S.setdefault(f"arst-{wid}", {"open": None, "sel": {}, "ok": [], "rc": {}})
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

    # ---------------- 상세 (한 단위) — 2단
    if stt["open"] in by_unit:
        c = by_unit[stt["open"]]
        k = c["단위"]
        rec = recs.get(k, {})
        todo = [x["task"] for x in signals.deliveries(s, wid) if x["unit"] == k]
        n_rc = len(c.get("확인할 대사", []))
        (t_ai, t_card, t_plan, t_rc, t_doc), R = _two_col(
            st, f"ar-{wid}-{k}", ["AI 브리핑", "채권 카드·연령분석", "회수 계획", f"원본 기록 불일치 확인 ({n_rc})", "증감표"])
        idx = order.index(k)
        cur = sel_of(c)
        with R:
            st.markdown(item_view.decide_head([("장려금", _man(c["장려금"]), "원"), ("90일 초과", _man(c["90일 초과 잔액"]), "원"),
                                               ("상계 가능", _man(c["상계가능"]), "원")],
                                              title=f"결정 · {idx + 1}/{len(cards)}")
                        + f'<div style="margin:-2px 0 6px">{_unit_title(c, names)}</div>')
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
                        + (' · <span class="w-chip w-yel">대리점 상계 통지 필요</span>' if off else "") + '</div>')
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
                                      note=f'{rec.get("출처", "")} · 참고용 · 확정은 채권관리팀'))
        with t_card:
            st.markdown(card_html(c, rec, names, todo, brief_box=False))
            if c.get("보류 정리"):
                st.markdown(f'**보류 정리** — {_e(c["보류 정리"]["유형"])} · 해제 조건: {_e(c["보류 정리"]["해제 조건"])}')
            _details(st, c, names, f"{wid}-{k}")
        plan_note = {}
        with t_plan:
            if ch != "보류" and rem > 0:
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
        with t_doc:
            st.markdown(rollforward.mini_html(c["대리점"], ("장려금", "채권"), f'{_unit_title(c, names)} 장려금·채권 증감표 (1~6월, 천원)'))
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
                            + (" · 장기" if new.get("plan_why") else "") + " ('회수 계획' 탭)</div>")
            if blocked:
                st.caption("장기 계획(3회차 초과) 사유를 '회수 계획' 탭에 적어야 확인됩니다." if plan_note.get("need_why") and ch != "보류" else
                           "보류 해제 조건을 적어야 확인됩니다." if ch == "보류" else
                           "회수 계획이 검사를 통과해야 확인됩니다 ('회수 계획' 탭 안내 참고).")
            if st.button("이 결정으로 확인 → 요약", pri=True, key=f"arok-{wid}-{k}", disabled=blocked, wide=True):
                _save()
                stt["open"] = None
                raise Rerun
            if nxt and st.button(f"확인하고 다음 건 ({nxt}) →", key=f"arnext-{wid}-{k}", disabled=blocked, wide=True):
                _save()
                stt["open"] = nxt
                raise Rerun
            same = ch == cur["ai"]
            st.markdown(f'<div class="w-small" style="margin-bottom:12px">{ui.chip("AI 추천과 같음" if same else "AI 추천과 다름", "grn" if same else "yel")}'
                        f' AI 추천 {_e(cur["ai"])} · 이력에 남음</div>')
        return

    # ---------------- 요약 (목록)
    head = (f'<b>재검토</b> — 보류 뒤 다시 정하는 단계입니다. 보류는 다시 고를 수 없습니다. 확인 결과: {_e(d.get("확인 결과", ""))}'
            if stage == "재검토" else
            "대리점별(관련자 그룹은 그룹 한 번)로 정합니다. 건마다 <b>확인</b>을 눌러 상세를 보고 결정하세요. 결정은 AI 추천으로 미리 채워져 있습니다.")
    n_ok = sum(1 for c in important if c["단위"] in stt["ok"])
    st.markdown(f'<div class="w-q">{len(cards)}단위 장려금을 연체 채권과 상계하고 지급할까요?</div>'
                f'<div class="v-sec" style="margin-top:6px"><b>건별 처리</b><span>{len(cards)}단위 · 확인 {n_ok}/{len(important)} (확인할 곳) · '
                f'AI {_e(row["status"])}</span></div>'
                f'<div class="w-small" style="margin:-4px 0 8px">{head} · 기한 {w["due_date"]} · 상계는 채권 파일 잔액 기준 · 상계액은 송금에서 빠짐</div>')
    COLS = [2.2, 3.4, 1.0]

    def row_(c, tag):
        k = c["단위"]
        sel = sel_of(c)
        done = k in stt["ok"]
        with st.container(border=True):
            cc = st.columns(COLS, vc=True)
            cc[0].markdown(_unit_title(c, names) + f'<div style="white-space:nowrap">{_man(c["장려금"])}원 '
                           f'<span class="w-small">· 90일 초과 {_man(c["90일 초과 잔액"])}</span></div>')
            lab = _plan_text(sel)
            cc[1].markdown((f'<span class="w-chip w-grn">✓ {_e(lab)}</span> ' if done else f'<span class="w-chip w-yel">AI: {_e(lab)}</span> ')
                           + (" ".join(f'<span class="w-chip w-yel">{_e(x)}</span>' for x in _why(c))
                              or '<span class="w-small">예외 없음</span>'))
            if cc[2].button("다시 확인" if done else "확인", key=f"aropen-{wid}-{k}-{tag}", pri=not done, wide=True):
                stt["open"] = k
                raise Rerun

    for c in important:
        row_(c, "i")
    if rest:
        with st.container(border=True):
            cc = st.columns(COLS, vc=True)
            cc[0].markdown(f'<b>나머지 {len(rest)}단위</b><div style="white-space:nowrap">{_man(sum(c["장려금"] for c in rest))}원</div>')
            cc[1].markdown('<span class="w-chip w-grn">AI: 전액 상계(묶음)</span>'
                           '<div class="w-small">예외 없음 · AI 추천대로 묶어서 제출 (펼쳐서 건별로 바꿀 수 있음)</div>')
            if cc[2].button("접기" if stt.get("rest_open") else "펼치기", key=f"arrest-{wid}"):
                stt["rest_open"] = not stt.get("rest_open")
                raise Rerun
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
                + f'<div class="w-small" style="margin-top:6px">원본 기록 불일치 {len(rcs)}건 기록</div>')
    note = ""
    if differ or holds:
        note = st.text_input("사유 (필수 — 추천과 다르게 고르거나 보류함)", key=f"arnote-{wid}")
    why_blocked = (([f"확인할 곳 {len(left)}단위를 더 확인하세요"] if left else [])
                   + (["사유를 적으세요"] if (differ or holds) and not note.strip() else [])
                   + ([f"담당은 {w['assignee']}입니다. 오른쪽 위에서 역할을 바꾸세요"] if role != w["assignee"] else []))
    if why_blocked:
        st.caption(" · ".join(why_blocked))
    if st.button(f"결정 제출 ({len(cards)}단위) →", pri=True, key=f"arsubmit-{wid}", disabled=bool(why_blocked), busy=True):
        S.pop(f"arst-{wid}", None)
        submit({"work_id": wid, "decision": "대리점별 결정", "decided_by": role, "items": "", "condition": "", "note": note,
                "checked": "", "opinion": "", "agency_plan": ";".join(f"{k}={v}" for k, v in plan.items()),
                "holds": ";".join(f"{k}={v}" for k, v in holds.items()),
                "recovery_plans": json.dumps({k_: ({"분할": v_["plan"], "사유": v_["plan_why"]} if v_.get("plan_why") else v_["plan"])
                                              for k_, v_ in plans_.items()}, ensure_ascii=False),
                "recon_checks": ";".join(f"{k}={v}" for k, v in rcs.items())},
               f"{wid} 대리점별 결정 ({role}, 화면)")
    st.markdown(f'<div class="w-small">{ui.chip("AI 추천과 다름" if differ else "AI 추천과 같음", "yel" if differ else "grn")} 이력에 남음</div>')


def render_plan_check(st, S: dict, s, w, d: dict, role: str, names: dict, submit, today: date) -> None:
    """정상 건 회수 계획 확인 (조건 이행, 채권관리팀)."""
    wid = w["work_id"]
    cards, recs, row = _latest(s, wid)
    stt = S.setdefault(f"pcst-{wid}", {"open": None, "ok": [], "rc": {}})
    by_unit = {c["단위"]: c for c in cards}
    pre_rc = s.processor.recon_prefill(wid)
    if stt["open"] in by_unit:
        c = by_unit[stt["open"]]
        rec = recs.get(c["단위"], {})
        n_rc = len(c.get("확인할 대사", []))
        (t_ai, t_card, t_plan, t_rc, t_rf), R = _two_col(
            st, f"pc-{wid}-{c['단위']}", ["AI 브리핑", "채권 카드·연령분석", "회수 계획", f"원본 기록 불일치 확인 ({n_rc})", "증감표"])
        with t_ai:
            st.markdown(ui.brief_html("회수 계획 확인 후 그대로 지급", "<br>".join(_e(x) for x in (rec or {}).get("브리핑", [])[:3]),
                                      [("시점 위험", _e(e["사실"]), e["종류"]) for e in c.get("예외", [])],
                                      note=f'{rec.get("출처", "")} · 참고용 · 확정은 채권관리팀'))
        with t_card:
            st.markdown(card_html(c, rec, names, brief_box=False))
            _details(st, c, names, f"{wid}-{c['단위']}")
        with t_plan:
            _dr = rec.get("회수 계획 초안") or {}
            if _dr.get("분할"):
                plan_box(st, c, _dr, _dr["남은 90일 초과"], 0, names, f"{wid}-{c['단위']}", editable=False)
            else:
                st.caption("AI 회수 계획 초안이 없습니다.")
        with t_rc:
            def _back(v):
                r_, _, x_ = v.partition(" AR-")
                return {"결과": r_, "대상 채권": ("AR-" + x_) if x_ else ""}
            rc = _recon_inputs(st, c, {**pre_rc, **{k: _back(v) for k, v in stt["rc"].items()}}, f"{wid}-{c['단위']}")
            if not n_rc:
                st.caption("어긋난 원본 기록이 없습니다.")
        with t_rf:
            st.markdown(rollforward.mini_html(c["대리점"], ("장려금", "채권"), f'{_unit_title(c, names)} 장려금·채권 증감표 (1~6월, 천원)'))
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
                        + '<div class="w-small">상계 대상이 아님 · 회수 계획을 확인하고 장려금은 그대로 지급</div>')
            if st.button("이 곳 확인 → 요약", pri=True, key=f"pcok-{wid}", wide=True):
                stt["rc"].update(rc)
                if c["단위"] not in stt["ok"]:
                    stt["ok"].append(c["단위"])
                stt["open"] = None
                raise Rerun
            if nxt and st.button(f"확인하고 다음 곳 ({nxt}) →", key=f"pcnext-{wid}", wide=True):
                stt["rc"].update(rc)
                if c["단위"] not in stt["ok"]:
                    stt["ok"].append(c["단위"])
                stt["open"] = nxt
                raise Rerun
            st.markdown('<div class="w-small" style="margin-bottom:12px">결정은 요약 화면에서 모두 확인한 뒤 · 이력에 남음</div>')
        return
    # ---------------- 요약 목록
    st.markdown('<div class="w-ai">정상 건이지만 지급일에는 90일을 넘거나 미회수가 큰 곳입니다. <b>상계 대상이 아니고</b>, '
                '회수 계획을 확인한 뒤 장려금을 그대로 지급합니다. 곳마다 <b>확인</b>을 눌러 채권 카드를 보고, 모두 확인하면 결정합니다.</div>')
    tot_plan = sum((c.get("회수 계획 추천") or {}).get("금액", 0) for c in cards)
    st.markdown(f'<div class="v-sec"><b>회수 계획 확인 {len(cards)}곳</b><span>확인 {len(stt["ok"])}/{len(cards)} · '
                f'추천 회수 계획 합계 {tot_plan:,}원</span></div>')
    for c in cards:
        plan = c.get("회수 계획 추천") or {}
        late = max((r.get("지급일 기준 연체일") or 0 for r in c.get("채권", [])), default=0)
        done = c["단위"] in stt["ok"]
        with st.container(border=True):
            cc = st.columns([2.6, 1.6, 1.6, 2.2, 1.0], vc=True)
            cc[0].markdown(_unit_title(c, names))
            cc[1].markdown(f'<div class="w-small">지급일 기준 연체</div><b>{late}일</b>')
            cc[2].markdown(f'<div class="w-small">미회수 · 회수율</div><b>{_man(c.get("미회수 잔액", 0))}</b> · {c.get("회수율%", "-")}%')
            _sp = (recs.get(c["단위"], {}).get("회수 계획 초안") or {}).get("분할") or []
            cc[3].markdown(f'<div class="w-small">AI 추천 회수 계획</div><b>{plan.get("금액", 0):,}원</b> · '
                           + (f'{len(_sp)}회 · {_sp[-1]["기한"][5:]}까지' if _sp else f'{plan.get("날짜", "-")[5:]}까지')
                           + (' <span class="w-chip w-grn">✓ 확인</span>' if done else ""))
            if cc[4].button("다시 확인" if done else "확인", key=f"pcopen-{wid}-{c['단위']}", pri=not done):
                stt["open"] = c["단위"]
                raise Rerun
    all_ok = len(stt["ok"]) >= len(cards)
    if not all_ok:
        st.info(f"모든 곳을 확인하면 결정 칸이 나타납니다 (남은 확인 {len(cards) - len(stt['ok'])}곳).")
        return
    rcs = dict(stt["rc"])
    pre = s.processor.plan_prefill(wid)
    amt0, day0 = (pre.split("@") + [""])[:2] if pre else ("0", today.isoformat())
    with st.container(border=True):
        st.markdown('<div class="v-sec"><b>결정</b><span>AI 추천으로 미리 채움 · 다르면 사유</span></div>')
        dec = st.radio("결정", ["이행", "미이행"], horizontal=True, key=f"pcdec-{wid}")
        plan_txt = ""
        if dec == "이행":
            cc = st.columns(2)
            amt = cc[0].number_input("회수 계획 금액(원, 합계)", min_value=1, value=max(1, int(amt0 or 1)), step=100000, key=f"pcamt-{wid}")
            day = cc[1].date_input("회수 날짜까지", value=day0 or today.isoformat(), min_value=today.isoformat(), key=f"pcday-{wid}")
            plan_txt = f"{amt}@{day}"
            st.caption("AI 추천과 같음" if plan_txt == pre else f"추천({pre})과 다름 → 사유 필요")
        else:
            st.caption("회수 계획을 받지 못함 → 지급하지 않고 결재자에게 새 승인 작업이 생깁니다(R10)")
        note = st.text_input("사유 / 확인 내용", key=f"pcnote-{wid}")
        if st.button("확인 제출 →", pri=True, key=f"pcsubmit-{wid}", disabled=role != w["assignee"], busy=True):
            submit({"work_id": wid, "decision": dec, "decided_by": role, "items": "", "condition": "", "note": note,
                    "checked": "", "opinion": "", "recovery_plan": plan_txt,
                    "recon_checks": ";".join(f"{k}={v}" for k, v in rcs.items())}, f"{wid} 회수 계획 확인 {dec} ({role}, 화면)")
