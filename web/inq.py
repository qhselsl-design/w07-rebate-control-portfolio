"""소명 요청 목록 · 소명 회신(정보변경과 같은 입력 화면) · 소명 완료 (app.py를 순서 그대로 옮김, 12/06).

app.py 위치: 소명 요청 목록 541~576 · 소명 회신/정보변경 1554~1811 · 소명 완료 1813~1853.
"""
from __future__ import annotations

import json
from datetime import date

from w07 import ai, attachments, config, fix_view, item_view, pdfdoc, report, session, ui
from w07.enums import EventType, WorkKind
from w07.loader import load_mock_events
from w07.workflow import post_only

from . import state, stx
from .stx import Rerun
from .work import Submit, _done_actions, ai_of, cond_of_iq, go, go_work, next_open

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
GROUP_Q_ORDER = ["관계", "입금계좌", "과거관계"]


def render(kind: str, S: dict, role: str, action: str, click: str = "") -> str:
    """kind: list · reply · fix · done. 이동·제출은 예외(Go · Rerun · Submit)."""
    s, today = state.store(), state.today()
    page = stx.Page(S, action=action, click=click)
    root = stx.Block(page, tag="")
    st = stx.Proxy(root)
    {"list": _list, "reply": _reply, "fix": _reply, "done": _done}[kind](st, S, s, role, today, kind)
    page.finish()
    return root.render()


# ------------------------------------------------------------------ 소명 요청 목록 (app.py 541)
def _list(st, S, s, role, today, _k):
    iqs_ = [w_ for w_ in s.open_works() if w_["kind"] == WorkKind.소명요청]
    st.markdown(ui.page_head("소명 › 소명 요청", "소명 요청", "요청서를 보내면 회신 대기 → 소명 회신에서 증빙·검토 → 소명 완료"))

    def _iq_state(d_):
        return "회신 들어옴" if ui.replied(d_) else "회신 대기" if d_.get("발송일") else "요청 전"
    _ds = {w_["work_id"]: json.loads(w_["detail"]) for w_ in iqs_}
    _n = {k_: sum(1 for x in _ds.values() if _iq_state(x) == k_) for k_ in ("요청 전", "회신 대기", "회신 들어옴")}
    st.markdown(ui.card("소명 요약", f"열린 소명 {len(iqs_)}건 · 담당 {config.TEAM_SALES_SUPPORT}",
                        ui.tiles([("요청 전", f"{_n['요청 전']}건", "요청서를 보내야 함", "warn" if _n["요청 전"] else ""),
                                  ("회신 대기", f"{_n['회신 대기']}건", "대리점 회신을 기다림"),
                                  ("회신 들어옴", f"{_n['회신 들어옴']}건", "소명 회신에서 검토·결정", "blu" if _n["회신 들어옴"] else "")])))
    if not iqs_:
        st.info("열린 소명 요청이 없습니다. 끝난 소명은 소명 완료 탭에서 봅니다.")
    for w_ in iqs_:
        d_ = _ds[w_["work_id"]]
        stt_ = _iq_state(d_)
        qs_ = d_.get("questions", [])
        with st.container(border=True):
            cc = st.columns([3.6, 1.6, 1.4, 1.4, 1.2], vc=True)
            cc[0].markdown(f'<b>{ui.esc(ui.name(w_))}</b>'
                           + (f'<div class="w-small">조건부 승인 조건 포함 ({ui.esc(cond_of_iq(s, w_["work_id"]))})</div>'
                              if cond_of_iq(s, w_["work_id"]) else ""))
            cc[1].markdown(f'<div class="w-small">질문</div>{len(qs_)}개 · 답함 {sum(q["status"] == "답함" for q in qs_)}')
            cc[2].markdown(ui.due_chip(w_["due_date"], today))
            cc[3].markdown(ui.chip(stt_, {"요청 전": "gry", "회신 대기": "yel", "회신 들어옴": "grn"}[stt_]))
            if stt_ == "회신 들어옴":
                if cc[4].button("검토", key=f"iql-rv-{w_['work_id']}", pri=True):
                    go_work(S, w_["work_id"], iq_review=True)
            elif cc[4].button("열기", key=f"iql-{w_['work_id']}", pri=stt_ == "요청 전"):
                go_work(S, w_["work_id"], iq_pick=w_["work_id"])


# ------------------------------------------------------------------ 소명 회신 / 대리점 정보변경 (app.py 1554)
def _reply(st, S, s, role, today, kind):
    iqs = [w for w in s.open_works() if w["kind"] == WorkKind.소명요청]
    on_fix = kind == "fix"
    st.markdown(ui.page_head("정보변경 › 대리점 정보변경", "대리점 정보변경", "정정을 넣으면 자동 재판정 · 변경 이력 보존")
                if on_fix else ui.page_head("소명 › 소명 회신", "소명 회신 접수", "받은 자료를 올리면 AI가 질문별로 나눔 → 검토"))
    fix_closed = S.get("fix_done")
    if on_fix and fix_closed and S.get("fix_aid"):
        _aid = S["fix_aid"]
        _orig = {a_.agency_id: a_ for a_ in session.dataset().agencies}
        _vers = sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a_: a_.valid_from)
        _after = {a_.agency_id: a_ for a_ in _vers}
        _lab = {"bank_account": "정산계좌", "address": "주소", "representative": "대표자"}
        _chg = [v_ for k_, v_ in _lab.items() if getattr(_orig[_aid], k_) != getattr(_after[_aid], k_)]
        fix_view.rejudge_panel(st, s, _aid, _orig, _after, ui.NAMES, "·".join(_chg) or "정보")
    new_t1 = ((lambda: st.expander("대리점 정보가 바뀌었나요? — 정정 접수됨 (하나 더 넣으려면 펼치기)")) if fix_closed
              else (lambda: st.container()))
    if S.get("reply_focus"):
        t2, t1 = st.container(), new_t1()
    else:
        t1, t2 = new_t1(), st.container()
    fix_ok = on_fix and session.can_input(EventType.마스터정정, role)
    reply_ok = not on_fix and session.can_input(EventType.소명회신, role)
    if not (fix_ok or reply_ok):
        st.info(f"이 화면은 {config.TEAM_MASTER if on_fix else config.TEAM_SALES_SUPPORT}이(가) 입력합니다. 오른쪽 위에서 역할을 바꾸세요.")
    with t1:
        if fix_ok:
            _fix_box(st, S, s, today)
    with t2:
        if reply_ok:
            _reply_box(st, S, s, today, iqs)
        else:
            st.caption(f"소명 회신은 {config.TEAM_SALES_SUPPORT}이 접수합니다.")


def _fix_box(st, S, s, today):
    names = {"bank_account": "정산계좌", "address": "주소", "representative": "대표자"}
    cols_of = {"bank_account": "bank_account_no", "address": "address", "representative": "representative_name"}
    original = {a.agency_id: a for a in session.dataset().agencies}
    agencies = sorted(original)
    prepared = {}
    for e in load_mock_events(config.APP_DIR / "data" / "mock" / "s2_master_change.csv"):
        org = original[e.payload["agency_id"]]
        for k, col in cols_of.items():
            if e.payload[col] != getattr(org, k):
                prepared[(org.agency_id, k)] = (e.payload[col], e)
    with st.container(border=True):
        st.markdown(ui.sec("대리점 정보 정정", f"입력 {config.TEAM_MASTER} · 원본에 변경 이력이 없어 모의 입력으로 기록"))
        c = st.columns(2)
        aid = c[0].selectbox("대리점", agencies, index=agencies.index("D-037"), key="fix-aid",
                             fmt=lambda x: f"{x} {original[x].name}")
        field = c[1].selectbox("바꿀 항목", list(names), key="fix-field", fmt=names.get)
        fixes = [a for a in s.processor.corrections if a.agency_id == aid]
        cur = sorted([original[aid], *fixes], key=lambda a: a.valid_from)[-1]
        fix_view.target_card(st, s, aid, cur, ui.NAMES)
        st.markdown(fix_view.fields_table(cur, field, names))
        st.caption(f"현재 적용 버전: {cur.valid_from}")
        if fixes:
            vers = sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a_: a_.valid_from)
            after = {a_.agency_id: a_ for a_ in vers if a_.valid_from <= max(today, fixes[-1].valid_from)}
            changed_k = [names[k] for k in names if getattr(original[aid], k) != getattr(cur, k)]
            fix_view.rejudge_panel(st, s, aid, original, after, ui.NAMES, "·".join(changed_k) or "정보")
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
        if mock and any(getattr(a, field) == fill_value for a in fixes):
            fill_value, mock = "", None
        effective_default = max(mock.effective_from if mock else date(2026, 6, 20), cur.valid_from)
        k_ = f"{aid}-{field}-{len(s.processor.corrections)}"
        c = st.columns(2)
        value = c[0].text_input("새 값", value=fill_value, key=f"fix-value-{k_}")
        reason = c[1].text_input("사유", value=mock.reason if mock else "", key=f"fix-reason-{k_}")
        occurred_default = mock.occurred_at if mock else date(2026, 6, 15)
        with st.expander(f"날짜: 발생 {occurred_default:%m/%d} · 적용 {effective_default:%m/%d} · "
                         f"접수 {today:%m/%d} (바꾸려면 펼치기)"):
            c = st.columns(2)
            occurred = c[0].date_input("발생일 (실제로 바뀐 날)", value=occurred_default.isoformat(), key=f"fix-occurred-{k_}")
            effective = c[1].date_input("적용일 (판정에 반영할 날)", value=effective_default.isoformat(), key=f"fix-effective-{k_}")
            st.caption("접수일은 오늘 업무일로 자동 기록됩니다.")
        st.markdown(fix_view.AFTER)
        err = S.pop("fix_err", None)
        if st.button("정정 저장 → 재판정", pri=True, key="fix-save", busy=True):
            if not reason.strip():
                S["fix_err"] = "사유를 적어 주세요. 접수하지 않았습니다."
                raise Rerun
            if mock and value.strip() != fill_value and reason.strip() == mock.reason.strip():
                S["fix_err"] = "새 값을 고쳤으니 사유도 고쳐 주세요. 접수하지 않았습니다."
                raise Rerun
            raise Submit({"agency_id": aid, cols_of[field]: value}, f"m_agency_cv.csv#{aid}", reason,
                         then={"url": "/fix", "fix_done": True, "fix_aid": aid, "keep": True}, event=EventType.마스터정정,
                         occurred=date.fromisoformat(occurred), effective=date.fromisoformat(effective))
        if err:
            st.alert(err, "err")


def _reply_box(st, S, s, today, iqs):
    with st.container(border=True):
        st.markdown(ui.sec("소명 회신 접수", f"입력 {config.TEAM_SALES_SUPPORT} · 자료를 올리면 AI가 질문별로 나눔 → 검토로 넘어감"))
        if not iqs:
            st.info("열린 소명 요청이 없습니다.")
            return
        ids = [w["work_id"] for w in iqs]
        if S.get("reply_iq") not in ids:
            S.pop("reply_iq", None)
        picked = S.get("w", {}).get("reply_iq") if S.get("w", {}).get("reply_iq") in ids else (S.get("reply_iq") or ids[0])
        st.markdown(f'<div class="w-small">소명 요청 {ui.due_chip(s.work(picked)["due_date"], today)}</div>')
        iq = st.selectbox("소명 요청", ids, index=ids.index(picked), key="reply_iq", hide_label=True,
                          fmt=lambda x: next(f"{ui.readable(w['title']).replace('그룹 합본 소명 요청 — ', '')}"
                                             f" · {w['work_id']}" for w in iqs if w["work_id"] == x))
        S["reply_iq"] = iq
        w_iq = s.work(iq)
        d_iq = json.loads(w_iq["detail"])
        qs_ = d_iq.get("questions", [])
        if ui.replied(d_iq):
            _na = sum(q["status"] == "답함" for q in qs_)
            c1_, c2_ = st.columns([3, 1.4], vc=True)
            c1_.markdown(f'{ui.chip("회신 접수됨", "grn")} 질문 {len(qs_)}개 중 답함 {_na}개')
            if post_only(d_iq):
                c2_.markdown(ui.chip("영업임원 사후검토에서 판단", "gry"))
            elif c2_.button("검토·결정 ▸", pri=True, key=f"rv-{iq}", wide=True):
                go_work(S, iq, iq_review=True)
        then = {"url": f"/work/{iq}", "iq_review": True}
        with (st.expander("추가 회신 넣기 (자료가 더 왔을 때만)") if ui.replied(d_iq) else st.container()):
            if not qs_:
                text = st.text_area("회신 내용", value="거래 은행 변경. 동일 대표가 운영하는 별도 법인", height=80, key=f"rtext-{iq}")
                attach = st.text_input("첨부 증빙 (파일 이름, 여러 개면 ';'로 구분, 없으면 비움)", key=f"rattach-{iq}")
                if st.button("회신 접수", pri=True, key=f"rsend-{iq}", busy=True):
                    raise Submit({"work_id": iq, "text": text, "attachments": attach},
                                 f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면)", then=then, event=EventType.소명회신)
                return
            groups = {}
            for q in sorted(qs_, key=lambda q: GROUP_Q_ORDER.index(q["type"]) if q["type"] in GROUP_Q_ORDER else len(GROUP_Q_ORDER)):
                groups.setdefault(q["type"], []).append(q)
            glabel = {t: GENERIC_Q.get(t, g[0]["text"]) for t, g in groups.items()}
            n_ans = sum(all(q["status"] == "답함" for q in g) for g in groups.values())
            with st.expander(f"물어본 질문 {len(groups)}개 (답함 {n_ans}개)"):
                for t, g in groups.items():
                    k_ans = sum(q["status"] == "답함" for q in g)
                    stt = "답함" if k_ans == len(g) else "일부 답함" if k_ans else "미답"
                    st.markdown(f'{ui.chip(stt, "grn" if stt == "답함" else "yel")}'
                                f'{ui.chip("결정 항목", "gry") if any(q["trigger"] for q in g) else ""}'
                                f'{ui.esc(glabel[t])}')
            up_ = st.file_uploader("대리점이 보낸 회신 자료", sorted(x.lstrip(".") for x in attachments.ALLOWED), key=f"u-{iq}",
                                   help=f"PDF·PNG·JPG·TXT, 한 파일 {attachments.MAX_BYTES // 1024 // 1024}MB. "
                                        "여러 파일을 한꺼번에 올리면 AI가 파일마다 어느 질문의 답인지 나눕니다.")
            body = st.text_area("회신 본문 (선택)", key=f"body-{iq}", height=70,
                                placeholder="메일 본문처럼 글로 온 답이 있으면 붙여 넣으세요")
            sk = f"assign-{iq}"
            sig = (tuple(sorted(u.name for u in up_ or [])), body.strip())
            if S.get(sk, {}).get("sig") != sig:
                S.pop(sk, None)
            if sk not in S:
                err = S.pop(f"uperr-{iq}", None)
                if st.button("자료 분류", pri=True, key=f"classify-{iq}", disabled=not (up_ or body.strip()), busy=True):
                    try:
                        refs = [attachments.save(u.name, u.getvalue()) for u in up_ or []]
                    except ValueError as e:
                        S[f"uperr-{iq}"] = f"첨부 파일을 받을 수 없습니다: {e}"
                    else:
                        S[sk] = dict(ai.assign_files(qs_, refs, body), sig=sig)
                    raise Rerun
                if err:
                    st.alert(err, "err")
                return
            res = S[sk]
            opts = list(groups) + [ai.NO_MATCH]
            type_of = {q["id"]: q["type"] for q in qs_}
            fmt = lambda x: x if x == ai.NO_MATCH else glabel[x][:50]  # noqa: E731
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
                            + (f' · <b>{ui.esc(f["mismatch"])}</b>' if f.get("mismatch") else "") + '</div>')
                picks.append(c2.selectbox("질문", opts, index=opts.index(type_of.get(f["question"], ai.NO_MATCH)),
                                          fmt=fmt, key=f"pick-{iq}-{k}", hide_label=True))
            text_q = type_of.get(res["text_question"], ai.NO_MATCH)
            if body.strip():
                c1, c2 = st.columns([3, 2])
                c1.markdown(f'✉️ <b>회신 본문</b><div class="w-small">{ui.esc(body.strip()[:80])}</div>')
                text_q = c2.selectbox("본문 질문", opts, index=opts.index(text_q), fmt=fmt, key=f"pick-{iq}-body", hide_label=True)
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
                            skipped.append(f"{f['name']}" + (f" {f['pages']}쪽" if f.get("pages") else "") + f" → {q['id']} 제외 ({why_})")
                            continue
                        if f["ref"] not in a["files"]:
                            a["files"].append(f["ref"])
                        if f["summary"]:
                            a["text"].append(f"{f['name']}" + (f" {f['pages']}쪽" if f.get("pages") else "") + f": {f['summary']}")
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
            if c1.button("회신 접수", pri=True, key=f"go-reply-{iq}", disabled=not answers, wide=True, busy=True):
                S.pop(sk, None)
                raise Submit({"work_id": iq, "answers": json.dumps(answers, ensure_ascii=False)},
                             f"work_item#{iq}", f"{iq} 소명 회신 (모의, 화면, AI 질문 배정)", then=then, event=EventType.소명회신)
            if c2.button("다시 분류", key=f"reclassify-{iq}", wide=True):
                S.pop(sk, None)
                raise Rerun


# ------------------------------------------------------------------ 소명 완료 (app.py 1813)
def _done(st, S, s, role, today, _k):
    closed = s.q("SELECT * FROM work_item WHERE kind='소명요청' AND status NOT IN ('열림','검토중','기한경과') ORDER BY work_id DESC")
    st.markdown(ui.page_head("소명 › 소명 완료", "소명 완료", "끝난 소명의 회신·대조·결정·결과 요약"))
    if not closed:
        st.info("아직 끝난 소명이 없습니다. 소명 회신 탭에서 회신을 검토하고 결정하면 여기에 요약이 남습니다.")
        return
    _ids = [x["work_id"] for x in closed]
    _pre = S.get("done_iq")
    _pick = st.selectbox("끝난 소명", _ids, index=_ids.index(_pre) if _pre in _ids else 0, key="done-pick",
                         fmt=lambda x: next(f'{ui.readable(c["title"])} · {c["decision"] or c["status"]} · {c["decided_at"] or ""}'
                                            for c in closed if c["work_id"] == x))
    w_ = s.work(_pick)
    d_ = json.loads(w_["detail"])
    r_ = ai_of(s, _pick)
    j_ = json.loads(r_["raw_json"]) if r_ else {}
    if d_.get("questions"):
        item_view.reply_panel(st, ui.name(w_), d_, {i["id"]: i for i in (j_ or {}).get("items", [])}, attachments.display, crumb="")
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
                        + (f'<div class="w-small" style="margin-top:8px"><b>사유</b> {ui.esc(w_["note"] or "-")}</div>')))
    _done_actions(st, S, _pick, next_open(s, role, _pick))
    if lines_:
        st.markdown(ui.card("지금 장려금 상태", f"{len(lines_)}건", "<table class='v-tbl'><tr><th>대리점</th><th style='text-align:right'>금액</th><th>상태</th></tr>"
                            + "".join(f"<tr><td>{ui.esc(ui.NAMES.get(l['agency_id'], l['agency_id']))}</td>"
                                      f"<td style='text-align:right'>{ui.won(l['amount'])}</td><td>{ui.status_chip(l['status'])}</td></tr>"
                                      for l in lines_) + "</table>"))
    st.download_button("소명 요청서 PDF (보낸 문서)", pdfdoc.md_to_pdf(report.inquiry_letter(s, _pick)),
                       file_name=f"소명요청서_{_pick}.pdf", mime="application/pdf", key=f"done-letter-{_pick}")
