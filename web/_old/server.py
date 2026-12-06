"""W07 판매장려금 지급통제 화면 (12/02, Flask + HTML).

실행: python -m web.server   (또는 시연시작.bat — 서버 + Cloudflare 터널)
원칙: 화면은 판단하지 않는다. 사건을 session.submit으로 넘기고 결과를 보여 줄 뿐이다.
     거부·권한 검사·재검사는 모두 처리기(w07/workflow.py)가 하고, 거부되면 아무것도 기록하지 않는다.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import date
from functools import wraps

from flask import Flask, abort, flash, redirect, render_template, request, session as fsession, url_for

from w07 import config, ui
from w07.enums import EventType
from w07.session import SubmitError, effects
from w07.workflow import add_bdays

from . import data as D
from . import state

app = Flask(__name__)
app.secret_key = os.environ.get("W07_WEB_SECRET") or "w07-demo-" + os.environ.get("W07_DEMO_PASSWORD", "w07")  # 서버를 다시 켜도 접속 유지
app.config["TEMPLATES_AUTO_RELOAD"] = True  # 화면 파일을 고치면 서버를 다시 켜지 않아도 반영
PASSWORD = os.environ.get("W07_DEMO_PASSWORD", "w07")  # 공개 주소(터널)로 열리므로 시연용 비밀번호를 둔다
app.jinja_env.filters.update(won=D.won, num=D.num, md=D.md, rd=D.rd)


# ------------------------------------------------------------------ 공통
def login_required(fn):
    @wraps(fn)
    def inner(*a, **k):
        if not fsession.get("role"):
            return redirect(url_for("login", next=request.path))
        return fn(*a, **k)
    return inner


@app.context_processor
def common():
    role = fsession.get("role")
    out = {"role": role, "roles": D.ROLES, "menu": D.MENU, "initial": D.initial(role or "")}
    if role:
        out["today"] = state.today()
    return out


def role() -> str:
    return fsession["role"]


def submit(event_type: EventType, payload: dict, ref: str, reason: str, **kw):
    """사건 접수 → 성공하면 사건, 거부되면 None (이유는 화면 위 알림으로)."""
    try:
        _, ev = state.submit(event_type, payload, ref, reason, role(), **kw)
        return ev
    except SubmitError as e:
        flash(ui.readable(str(e)), "err")
        return None


def back(default: str):
    return redirect(request.form.get("back") or request.referrer or default)


# ------------------------------------------------------------------ 접속
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if PASSWORD and request.form.get("password", "") != PASSWORD:
            flash("비밀번호가 다릅니다.", "err")
            return redirect(url_for("login"))
        fsession["role"] = request.form.get("role") if request.form.get("role") in D.ROLES else D.ROLES[0]
        return redirect(request.args.get("next") or url_for("home"))
    return render_template("login.html", need_pw=bool(PASSWORD))


@app.post("/role")
@login_required
def switch_role():
    r = request.form.get("role")
    if r in D.ROLES:
        fsession["role"] = r
    return back(url_for("home"))


@app.post("/logout")
def logout():
    fsession.clear()
    return redirect(url_for("login"))


# ------------------------------------------------------------------ 업무 요약
@app.get("/")
@login_required
def home():
    from w07 import intake_view
    s, today, names = state.store(), state.today(), state.names()
    tab = request.args.get("tab", "today")
    ctx = {"tab": tab, "active": "home"}
    if tab == "intake":
        d = intake_view.load(s, names)
        rows = intake_view.order(d["rows"])
        for r in rows:
            r["heat"] = intake_view.heat(r["gsum"] if r["rel"] else r["amt"])
            if r["ai"]:
                r["ai_color"] = D.STAGE.get(r["ai"].get("limit") or 1, D.STAGE[1])[1]
        normal, combo = d["normal"], d.get("combo") or []  # 12/02 규칙 통과 / 부서 신호 겹침 / 규칙 예외
        exc = [r for r in rows if r not in normal and r not in combo]
        ctx.update(rows=rows, normal=normal, combo=combo, exc=exc, run=d["run"], works_n=d["works"], files=intake_view.SRC_FILES,
                   rel_n=sum(r["rel"] for r in rows), ovd_n=sum(r["ovd"] and not r["rel"] for r in rows),
                   ai_n=sum(1 for r in normal if r["ai"]))
    elif tab == "flow":
        ctx.update(flow=D.flow(s, role(), today), counts=D.status_counts(s),
                   total_n=s.one("SELECT COUNT(*) n FROM claim WHERE period_ym=?", (D.PERIOD,))["n"])
    elif tab == "pay":
        from markupsafe import Markup
        from w07 import rollforward
        claims = s.q("SELECT * FROM claim WHERE period_ym=? ORDER BY status, rebate_id", (D.PERIOD,))
        sent = {r["rebate_id"]: r["amount"] for r in s.q("SELECT rebate_id, amount FROM payment WHERE result='성공'")}
        # 12/02 거래처 증감표 (장려금·채권 기초·증가·감소·기말) — 고른 대리점 또는 관련자 그룹, 기본은 첫 관련자 그룹
        groups = {g["group_id"]: [m.strip() for m in (g["group_members"] or "").split(",") if m.strip()]
                  for g in s.q("SELECT DISTINCT group_id, group_members FROM claim_eval WHERE group_id IS NOT NULL")}
        pick = request.args.get("rf") or next(iter(sorted(groups)), "")
        members = groups.get(pick) or ([pick] if pick else [])
        rf = ""
        if members:
            rollforward.set_live(s)
            label = ui.GROUPS.get(pick, names.get(pick, pick))
            rf = Markup(rollforward.mini_html(members, title=f"{label} 장려금·채권 증감표 (1~6월, 천원)"))
        ctx.update(claims=[dict(c, name=names.get(c["agency_id"], c["agency_id"]), sent=sent.get(c["rebate_id"])) for c in claims],
                   counts=D.status_counts(s), rf=rf, rf_pick=pick, rf_groups=sorted(groups),
                   rf_labels={g: ui.GROUPS.get(g, g) for g in groups})
    else:
        mine = [D.summary(s, w, role(), today) for w in s.open_works() if w["assignee"] == role()]
        others = [D.summary(s, w, role(), today) for w in s.open_works() if w["assignee"] != role()]
        mine.sort(key=lambda x: (x["due"] or "9999", x["wid"]))
        ctx.update(mine=mine, others=others, gaps=D.gaps(s, today, names), counts=D.status_counts(s))
    return render_template("home.html", **ctx)


# ------------------------------------------------------------------ 목록 (결재 · 소명 · 채권 협의 · 사후검토)
LISTS = {"approvals": ("결재", ("승인", "에스컬레이션")), "inquiries": ("소명", ("소명요청",)),
         "ar": ("채권 협의", ("채권협의", "조건이행")), "post": ("사후검토", ("사후검토",))}


@app.get("/list/<name>")
@login_required
def work_list(name):
    if name not in LISTS:
        abort(404)
    title, kinds = LISTS[name]
    items = D.works(state.store(), kinds, role(), state.today())
    return render_template("list.html", title=title, items=items, active=name)


@app.get("/approvals")
@login_required
def approvals():
    return work_list("approvals")


@app.get("/inquiries")
@login_required
def inquiries():
    return work_list("inquiries")


@app.get("/ar")
@login_required
def ar():
    return work_list("ar")


@app.get("/post")
@login_required
def post():
    return work_list("post")


# ------------------------------------------------------------------ 작업 한 건
@app.get("/work/<wid>")
@login_required
def work(wid):
    s, today, names = state.store(), state.today(), state.names()
    w = s.one("SELECT * FROM work_item WHERE work_id=?", (wid,))
    if not w:
        abort(404)
    active = D.menu_of(w)
    if w["kind"] == "승인":
        a = D.approval(s, w, role(), today, names, state.agencies())
        return render_template("approval.html", a=a, active=active, sm=D.summary(s, w, role(), today))
    d = D.detail(w)
    ctx = {"w": w, "d": d, "sm": D.summary(s, w, role(), today), "active": active, "review": D.review(s, w["work_id"]),
           "signals": D.signals(s, wid), "allowed": [], "lines": []}
    from w07.workflow import allowed_decisions
    if w["status"] in D.OPEN:
        ctx["allowed"] = [x.value for x in allowed_decisions(w)]
    for l in s.active_lines(wid):
        c = s.claim(l["rebate_id"])
        ctx["lines"].append({"rid": l["rebate_id"], "name": names.get(c["agency_id"], c["agency_id"]), "amount": c["amount"],
                             "status": c["status"], "result": l["result"]})
    ctx["can"] = w["assignee"] == role() and w["status"] in D.OPEN
    if w["kind"] == "채권협의":
        ctx["units"] = D.ar_units(s, w, names)
    if w["kind"] == "소명요청":
        ctx["questions"] = d.get("questions") or []
        ctx["replies"] = d.get("replies") or []
        ctx["can_reply"] = bool(d.get("발송일")) and w["status"] in D.OPEN and role() == config.TEAM_SALES_SUPPORT
        ctx["classified"] = _CLASSIFY.get(wid)
        r = s.one("SELECT raw_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
        items = json.loads(r["raw_json"] or "{}").get("items") or [] if r else []
        ctx["review_items"] = {i.get("id"): i for i in items if isinstance(i, dict)}  # AI 질문별 대조 (회신 뒤)
    ctx["parent"] = s.one("SELECT * FROM work_item WHERE work_id=?", (w["parent_work_id"],)) if w["parent_work_id"] else None
    ctx["stmt_sum"], ctx["stmt_known"], ctx["note_min"] = config.POST_STMT_SUM, config.POST_STMT_KNOWN, config.RISK_NOTE_MIN
    ctx["conditions"] = config.CONDITION_OPTIONS
    ctx["detail_view"] = {k: v for k, v in d.items() if isinstance(v, (str, int)) and k not in ("묶음",)}
    return render_template("work.html", **ctx)


def _base(wid: str, decision: str) -> dict:
    f = request.form
    return {"work_id": wid, "decision": decision, "decided_by": role(), "items": "", "condition": "",
            "note": f.get("note", "").strip(), "extend_to": f.get("extend_to", ""), "opinion": "", "checked": "",
            "form": "c19", "check": f.get("check", "").strip(), "item_conditions": "", "draft": ""}


@app.post("/work/<wid>/decide")
@login_required
def decide(wid):
    s = state.store()
    w = s.work(wid)
    f = request.form
    decision = f.get("decision", "")
    p = _base(wid, decision)
    if w["kind"] == "승인" and f.get("mode") == "batch":
        # 건별 결정: 통과 / 조건(건별 조건) / 보류 / 반려 → items · item_conditions
        rids = [l["rebate_id"] for l in s.active_lines(wid)]
        hold, reject, cond = [], [], {}
        whys = []
        for rid in rids:
            pick = f.get(f"pick_{rid}", "통과")
            if pick == "보류":
                hold.append(rid)
            elif pick == "반려":
                reject.append(rid)
            elif pick == "조건":
                cond[rid] = f.get(f"cond_{rid}") or config.CONDITION_OPTIONS[0]
            if f.get(f"why_{rid}", "").strip():
                whys.append(f"{ui.REBATES.get(rid, rid)}: {f.get(f'why_{rid}').strip()}")
        if decision != "반려":
            items = ";".join([f"{x}=보류" for x in hold] + [f"{x}=반려" for x in reject])
            p["items"] = items + ";*=통과" if items else ""
            p["item_conditions"] = ";".join(f"{k}={v}" for k, v in cond.items())
        p["note"] = " / ".join(x for x in whys + [p["note"]] if x)
        p["form"] = "c19-items"
    elif w["kind"] == "승인":
        p["condition"] = ";".join(f.getlist("condition"))
        p["checked"] = ";".join(f.getlist("checked"))
        if decision == "상신":
            p["draft"] = f.get("draft_orig", "")
    elif w["kind"] == "채권협의":
        if decision == "대리점별 결정":
            plan = [(k[5:], v) for k, v in f.items() if k.startswith("unit_")]
            p["agency_plan"] = ";".join(f"{k}={v}" for k, v in plan)
            longs = {k[5:]: {"사유": v.strip()} for k, v in f.items() if k.startswith("long_") and v.strip()}
            if longs:  # 장기 회수 계획 사유 (일정은 AI 초안 그대로, G54)
                p["recovery_plans"] = json.dumps(longs, ensure_ascii=False)
    else:
        p["condition"] = ";".join(f.getlist("condition"))
        p["checked"] = ";".join(f.getlist("checked"))
        if f.get("stmt_sum"):
            p.update(stmt_sum=f.get("stmt_sum"), stmt_known=f.get("stmt_known", ""))
    ev = submit(EventType.작업결정, p, f"work_item#{wid}", f"{wid} {decision} ({role()}, 화면)")
    if not ev:
        return redirect(url_for("work", wid=wid))
    return redirect(url_for("done", eid=ev.event_id, wid=wid))


_CLASSIFY: dict = {}  # 12/02 소명 회신 자료 분류 결과 (접수 전 확인용, 작업 번호별). 접수하면 지운다


@app.post("/work/<wid>/classify")
@login_required
def classify(wid):
    """대리점이 보낸 회신 자료를 올리면 AI가 파일마다 어느 질문의 답인지 나눈다 (app.py 소명 회신과 같은 로직).
    질문과 대리점·입금 번호가 다른 자료는 '해당 없음'으로 미리 빼 두고 이유를 보여 준다. 접수는 사람이 확인한 뒤."""
    from w07 import ai, attachments
    s = state.store()
    qs = D.detail(s.work(wid)).get("questions") or []
    body = request.form.get("text", "").strip()
    try:
        refs = [attachments.save(f.filename, f.read()) for f in request.files.getlist("files") if f and f.filename]
    except ValueError as e:
        flash(f"첨부 파일을 받을 수 없습니다: {e}", "err")
        return redirect(url_for("work", wid=wid))
    if not refs and not body:
        flash("회신 자료나 본문을 넣어 주세요.", "err")
        return redirect(url_for("work", wid=wid))
    res = ai.assign_files(qs, refs, body)
    qtext = {q["id"]: q["text"] for q in qs}
    for f in res["files"]:
        if not f.get("mismatch") and f["question"] in qtext:
            f["mismatch"] = ai.id_mismatch(qtext[f["question"]], f["summary"])
        elif f["question"] == ai.NO_MATCH:  # AI가 뺀 자료: 어느 질문과 번호가 어긋나는지 보여 준다
            f["mismatch"] = next((f"{q} — {m}" for q, t in qtext.items() if (m := ai.id_mismatch(t, f["summary"]))), "")
            f["dropped"] = True
        f["pick"] = ai.NO_MATCH if f.get("mismatch") else f["question"]
    extra = next((q["id"] for q in qs if q.get("trigger") and q.get("type") == "추가자료"), None)
    _CLASSIFY[wid] = dict(res, body=body, no_match=ai.NO_MATCH, extra_q=extra)
    return redirect(url_for("work", wid=wid) + "#reply")


@app.post("/work/<wid>/reply")
@login_required
def reply(wid):
    got = _CLASSIFY.get(wid)
    if got:  # 자료 분류를 거친 회신: 사람이 고른 질문대로 answers를 만든다
        answers: dict = {}
        extra = got.get("extra_q")  # 추가자료 회차: 원래 질문에 넣은 자료는 이번 결정 항목(추가 자료 요청)의 답이기도 하다
        for i, f in enumerate(got["files"]):
            q = request.form.get(f"pick_{i}", f["pick"])
            if q == got["no_match"]:
                continue
            for qq in dict.fromkeys([q] + ([extra] if extra else [])):
                a = answers.setdefault(qq, {"text": [], "files": []})
                if f["ref"] not in a["files"]:
                    a["files"].append(f["ref"])
                if f["summary"]:
                    a["text"].append(f"{f['name']}: {f['summary']}")
        bq = request.form.get("pick_body", got.get("text_question"))
        if got["body"] and bq != got["no_match"]:
            answers.setdefault(bq, {"text": [], "files": []})["text"].insert(0, got["body"])
        if not answers:
            flash("질문에 넣은 자료가 없습니다. 질문을 고르거나 다시 올려 주세요.", "err")
            return redirect(url_for("work", wid=wid) + "#reply")
        answers = {k: {"text": " / ".join(v["text"]), "files": v["files"]} for k, v in answers.items()}
        ev = submit(EventType.소명회신, {"work_id": wid, "answers": json.dumps(answers, ensure_ascii=False)},
                    f"work_item#{wid}", f"{wid} 소명 회신 (화면, AI 질문 배정)")
        if ev:
            _CLASSIFY.pop(wid, None)
        return redirect(url_for("work", wid=wid) if ev else url_for("work", wid=wid) + "#reply")
    text = request.form.get("text", "").strip()
    if not text:
        flash("회신 내용을 적어 주세요.", "err")
        return redirect(url_for("work", wid=wid))
    ev = submit(EventType.소명회신, {"work_id": wid, "text": text, "attachments": ""}, f"work_item#{wid}",
                f"{wid} 소명 회신 입력 ({role()}, 화면)")
    return redirect(url_for("done", eid=ev.event_id, wid=wid) if ev else url_for("work", wid=wid))


@app.post("/work/<wid>/classify/clear")
@login_required
def classify_clear(wid):
    _CLASSIFY.pop(wid, None)
    return redirect(url_for("work", wid=wid) + "#reply")


@app.get("/done/<eid>")
@login_required
def done(eid):
    s, today = state.store(), state.today()
    eff = effects(s, eid)
    ev = s.one("SELECT * FROM event WHERE event_id=?", (eid,))
    if not ev:
        abort(404)
    wid = request.args.get("wid")
    w = s.one("SELECT * FROM work_item WHERE work_id=?", (wid,)) if wid else None
    new = [D.summary(s, x, role(), today) for x in s.q("SELECT * FROM work_item WHERE created_event=?", (eid,))]
    changed = {}
    for r in s.q("SELECT before, after, COUNT(*) n FROM audit_log WHERE event_id=? AND action='상태 변경' "
                 "GROUP BY before, after", (eid,)):
        changed[(r["before"], r["after"])] = r["n"]
    log = s.q("SELECT * FROM audit_log WHERE event_id=? ORDER BY log_id", (eid,))
    return render_template("done.html", ev=ev, eff=eff, w=w, sm=D.summary(s, w, role(), today) if w else None,
                           new=new, changed=changed, log=log, active=D.menu_of(w) if w else "home")


# ------------------------------------------------------------------ 대리점 정보 정정 · 지급 · 날짜 · 처음으로
FIX_FIELDS = [("bank_account", "bank_account_no", "정산계좌"), ("address", "address", "주소"),
              ("representative", "representative_name", "대표자")]


@app.route("/fix", methods=["GET", "POST"])
@login_required
def fix():
    ags = state.agencies()
    if request.method == "POST":
        aid = request.form.get("agency_id", "")
        changes = {col: request.form.get(f, "").strip() for f, col, _ in FIX_FIELDS
                   if request.form.get(f, "").strip() and request.form.get(f, "").strip() != getattr(ags.get(aid), f, "")}
        reason = request.form.get("reason", "").strip()
        if not aid or not changes:
            flash("바꿀 값을 하나 이상 적어 주세요.", "err")
            return redirect(url_for("fix", agency=aid))
        if not reason:
            flash("정정 사유를 적어 주세요.", "err")
            return redirect(url_for("fix", agency=aid))
        eff = request.form.get("effective") or state.today().isoformat()
        ev = submit(EventType.마스터정정, {"agency_id": aid, **changes}, f"m_agency_cv.csv#{aid}", reason,
                    occurred=state.today(), effective=date.fromisoformat(eff))
        return redirect(url_for("done", eid=ev.event_id) if ev else url_for("fix", agency=aid))
    aid = request.args.get("agency") or "D-037"
    a = ags.get(aid)
    s = state.store()
    open_w = []
    for r in s.q("SELECT rebate_id FROM claim WHERE agency_id=?", (aid,)):
        open_w += [ui.name(w) for w in s.open_works_of_claim(r["rebate_id"])]
    e = s.one("SELECT ce.group_id, ce.group_members FROM claim c JOIN claim_eval ce ON ce.run_id=c.last_run_id "
              "AND ce.rebate_id=c.rebate_id WHERE c.agency_id=? ORDER BY c.period_ym DESC LIMIT 1", (aid,))
    return render_template("fix.html", ags=sorted(ags.values(), key=lambda x: x.agency_id), a=a, aid=aid, fields=FIX_FIELDS,
                           open_works=sorted(set(open_w)), grp=e, active="home")


@app.post("/pay")
@login_required
def pay():
    pick = request.form.getlist("rid")
    result = request.form.get("result", "성공")
    if not pick:
        flash("이체 결과를 넣을 건을 하나 이상 고르세요.", "err")
        return redirect(url_for("home", tab="pay"))
    ev = submit(EventType.은행회신, {"rebate_ids": ";".join(pick), "result": result},
                f"sales_rebate_payment_cv.csv#{';'.join(pick)}", f"은행 회신 {result} (모의, 화면)")
    return redirect(url_for("done", eid=ev.event_id) if ev else url_for("home", tab="pay"))


@app.post("/advance")
@login_required
def advance():
    to = request.form.get("to")
    nxt = date.fromisoformat(to) if to else add_bdays(state.today(), 1)
    if nxt <= state.today():
        flash("오늘보다 뒤 날짜를 고르세요.", "err")
        return back(url_for("home"))
    if submit(EventType.날짜진행, {"to": nxt.isoformat()}, "-", f"업무일을 {nxt}로 진행", received=nxt):
        flash(f"업무일을 {D.md(nxt)}로 옮겼습니다. 기한이 지난 업무는 상위자에게 올라갑니다.", "ok")
    return back(url_for("home"))


@app.post("/reset")
@login_required
def reset():
    moved = state.reset()
    flash("처음 상태로 돌렸습니다." + (f" 이전 기록은 보관함에 옮겼습니다 ({moved.name})." if moved else ""), "ok")
    return redirect(url_for("home", tab="intake"))


# ------------------------------------------------------------------ 이력
@app.get("/history")
@login_required
def history():
    s = state.store()
    q = request.args.get("q", "").strip()
    who = request.args.get("who", "")
    sql, args = "SELECT * FROM audit_log WHERE 1=1", []
    if who:
        sql += " AND actor_type=?"
        args.append(who)
    if q:
        sql += " AND (target_id LIKE ? OR action LIKE ? OR reason LIKE ? OR actor LIKE ?)"
        args += [f"%{q}%"] * 4
    rows = s.q(sql + " ORDER BY log_id DESC LIMIT 300", args)
    events = s.q("SELECT * FROM event ORDER BY seq DESC")
    return render_template("history.html", rows=rows, events=events, q=q, who=who, active="history")


@app.errorhandler(404)
def nf(_):
    return render_template("message.html", title="찾을 수 없습니다", body="주소를 확인해 주세요.", active=""), 404


def main():
    port = int(os.environ.get("W07_PORT", "8507"))
    state.store()  # 첫 접속이 느리지 않게 미리 만든다
    print(f"\n  W07 화면: http://localhost:{port}   (시연 비밀번호: {PASSWORD or '없음'})\n", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False, threaded=False)


if __name__ == "__main__":
    main()
