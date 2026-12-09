"""W07 판매장려금 지급통제 화면 (12/06, Flask + HTML).

기준: 1202_streamlit 폴더의 Streamlit 화면(app.py). 구현은 달라도 보이는 결과와 조작 경험은 같게 한다 (docs/flask전환_대조표.md).
실행: python -m web.server   (또는 시연시작.bat — 서버 + Cloudflare 터널)
원칙: 화면은 판단하지 않는다. 사건을 session.submit으로 넘기고 결과를 보여 줄 뿐이다.
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import date
from functools import wraps
from urllib.parse import unquote

import pandas  # noqa: F401  (app.py와 같은 의존성 — 표 만들기에 쓸 수 있게)
from flask import Flask, Response, abort, redirect, render_template, request, session as fsession, url_for
from markupsafe import Markup

from w07 import config, session, ui
from w07.enums import ClaimStatus, EventType, WorkKind, WorkStatus
from w07.workflow import add_bdays

from . import inq as inqv, pages as pagesv, shell, state, stx
from . import work as workv
from .policy_view import bp as policy_bp

app = Flask(__name__)
app.secret_key = os.environ.get("W07_WEB_SECRET") or "w07-demo"  # 역할·장면 기억용 (서버를 다시 켜도 유지)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.globals.update(colw=shell.colw)
app.jinja_env.filters.update(nm=lambda t: Markup(shell.nm(t)), md=shell.md, mdi=shell.mdi, esc=shell.esc, man=ui.man)
app.register_blueprint(policy_bp)  # 경영진 화면 /policy (web/policy_view.py)


# ------------------------------------------------------------------ 공통
def gate(fn):
    @wraps(fn)
    def inner(*a, **k):
        fsession.setdefault("role", shell.ROLES[0])
        fsession.setdefault("scene", "—")
        if request.method == "GET":  # app.py 주소 ?role=…&scene=… (녹화 도구가 화면을 바로 연다)
            if request.args.get("role") in shell.ROLES:
                fsession["role"] = request.args["role"]
            if request.args.get("scene") in [x[0] for x in shell.SCENES]:
                fsession["scene"] = request.args["scene"]
        return fn(*a, **k)
    return inner


def role() -> str:
    return fsession.get("role") or shell.ROLES[0]


_UIS: dict = {}  # 화면 상태 (Streamlit session_state 자리): 브라우저마다 하나, 서버 메모리에


def uis() -> dict:
    sid = fsession.get("sid") or uuid.uuid4().hex
    fsession["sid"] = sid
    return _UIS.setdefault(sid, {})


def submit(event_type: EventType, payload: dict, ref: str, reason: str, head_word: str = "처리됨", **kw):
    """사건 접수 (app.py do_submit). 결과는 다음 화면 맨 위 알림으로 보인다. 성공하면 사건, 거부되면 None."""
    try:
        s, ev = state.submit(event_type, payload, ref, reason, role(), **kw)
        fsession["flash"] = shell.flash_ok(session.effects(s, ev.event_id), f"{ev.event_id} {ev.event_type}", head_word)
        return ev
    except session.SubmitError as e:
        fsession["flash"] = shell.flash_err(str(e), event_type.value)
        return None


def back(default: str = "/"):
    return redirect(request.form.get("back") or request.referrer or default)


@app.context_processor
def common():
    if not fsession.get("role"):
        return {}
    s, today = state.store(), state.today()
    r = role()
    open_all = s.open_works()
    new = [w for w in s.q("SELECT w.* FROM work_item w JOIN event e ON e.event_id=w.created_event "
                          "WHERE e.source='모의' AND w.status IN ('열림','검토중','기한경과') ORDER BY w.work_id DESC")
           if not shell.cd_with_iq(w)]
    cnt = {x: sum(1 for w in open_all if w["assignee"] == x) for x in shell.ROLES}
    newc = {x: sum(1 for w in new if w["assignee"] == x) for x in shell.ROLES}
    sb_tab = fsession.get("sb_tab", "대기")
    if sb_tab == "완료":
        dept = fsession.get("sb_dept") or r
        lst = s.q("SELECT * FROM work_item WHERE assignee=? AND status IN ('완료','취소') "
                  "ORDER BY COALESCE(decided_at, created_at) DESC, work_id DESC", (dept,))
        sb_cap = f"{dept} 완료 {len(lst)}건" + ("" if dept == r else " · 열람만")
    else:
        dept = r
        lst = sorted((w for w in open_all if w["assignee"] == r and not shell.cd_with_iq(w)),
                     key=lambda w: (w["due_date"] or "9999", w["work_id"]))
        sb_cap = f"{r} 대기 {len(lst)}건"
    sb_rows = [{"wid": w["work_id"], "top": shell.top_of_work(w), "title": ui.readable(w["title"])[:30],
                "tail": (w["decision"] or w["status"]) if sb_tab == "완료" else f"기한 {(w['due_date'] or '-')[5:]}"}
               for w in lst[:12]]
    n_input = sum(1 for _ in open(config.SESSION_FILE, encoding="utf-8")) - 1 if config.SESSION_FILE.exists() else 0
    scene = fsession.get("scene", "—")
    names = [x[0] for x in shell.SCENES]
    i = names.index(scene) if scene in names else 0
    return {
        "role": r, "roles": shell.ROLES, "tops": shell.TOP, "top_url": shell.TOP_URL, "today": today,
        "today_s": f"{today:%m-%d} ({shell.WEEK[today.weekday()]})", "today_full": f"{today:%Y-%m-%d} ({shell.WEEK[today.weekday()]})",
        "next_bday": add_bdays(today, 1), "min_to": add_bdays(today, 1), "def_to": add_bdays(today, 6),
        "alarm": {"new": new, "cnt": cnt, "newc": newc,
                  "new_rows": [{"wid": w["work_id"], "who": w["assignee"], "title": ui.readable(w["title"])[:34]} for w in new[:6]]},
        "sb": {"tab": sb_tab, "dept": dept, "cap": sb_cap, "rows": sb_rows, "more": max(0, len(lst) - 12)},
        "scenes": names, "scene": scene, "scene_labels": {n: ui.named(n, ui.NAMES) for n in names},
        "scene_nav": shell.SCENE_NAV.get(scene), "scene_next": names[i + 1] if i + 1 < len(names) else None,
        "scene_text": shell.SCENE_TEXT.get(scene, "") if scene != "표지" else "",
        "n_input": n_input, "ui_css": Markup(ui.CSS), "flash": shell.flash_view(fsession.pop("flash", None)),
    }


def page(tpl: str, top: str | None, sub: str | None = None, stage: str = shell.CONTROL, **ctx):
    """위쪽 메뉴·하위 화면 띠와 함께 그린다. 결재·작업 화면이 아니면 그 화면의 위젯 값은 버린다 (Streamlit과 같다)."""
    if tpl != "work.html":
        S = uis()
        S.get("w", {}).clear()
        workv.reset_open(S)
    subs = shell.SUBS.get(top)
    return render_template(tpl, top=top, subs=subs, sub=sub or (subs[0][0] if subs else None), stage=stage,
                           stages=shell.STAGES, **ctx)


# ------------------------------------------------------------------ 위쪽 띠 · 사이드바 조작
@app.post("/role")
@gate
def switch_role():
    if request.form.get("role") in shell.ROLES:
        fsession["role"] = request.form["role"]
    return back()


@app.post("/sb")
@gate
def sidebar_set():
    """사이드바 '업무 관리' 대기/완료 · 완료 부서."""
    if request.form.get("tab") in ("대기", "완료"):
        fsession["sb_tab"] = request.form["tab"]
    if request.form.get("dept") in shell.ROLES:
        fsession["sb_dept"] = request.form["dept"]
    return back()


@app.post("/advance")
@gate
def advance():
    to = date.fromisoformat(request.form.get("to") or add_bdays(state.today(), 1).isoformat())
    submit(EventType.날짜진행, {"to": to.isoformat()}, "-", f"업무일을 {to}로 진행", received=to)
    return back()


@app.post("/scene")
@gate
def scene_set():
    """장면 고르기 · 이 장면 화면 · 다음 장면 (app.py 사이드바 🎬 시연)."""
    names = [x[0] for x in shell.SCENES]
    act = request.form.get("act")
    sc = request.form.get("scene") if request.form.get("scene") in names else fsession.get("scene", "—")
    if act == "next":
        i = names.index(sc)
        if i + 1 < len(names):
            sc = names[i + 1]
            nav = shell.SCENE_NAV[sc]
            fsession["scene"] = sc
            if nav:
                fsession["role"] = nav[1]
                return redirect(shell.scene_url(nav))
        return back()
    fsession["scene"] = sc
    if act == "go" and shell.SCENE_NAV.get(sc):
        nav = shell.SCENE_NAV[sc]
        fsession["role"] = nav[1]
        return redirect(shell.scene_url(nav))
    return back()


@app.post("/reset")
@gate
def reset():
    if request.form.get("sure") != "1":
        return back()
    moved = state.reset()
    fsession["flash"] = shell.flash_ok(session.Effects("초기화"), "처음 상태로" + (f" · 보관 {moved.name}" if moved else ""))
    fsession.update(scene="표지", role="영업지원팀")
    return redirect("/")


@app.get("/open/<wid>")
@gate
def open_work(wid):
    """사이드바·알림의 '열기' (역할을 바꿔서 열 때는 ?as=역할)."""
    if request.args.get("as") in shell.ROLES:
        fsession["role"] = request.args["as"]
    workv.reset_open(uis())
    return redirect(shell.work_url(wid))


# ------------------------------------------------------------------ 업무 요약
def _work_amount(s, wid: str) -> tuple[int, int]:
    r = s.one("SELECT COUNT(*) n, COALESCE(SUM(c.amount),0) amt FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
              "WHERE l.work_id=? AND (l.result IS NULL OR l.result != '제외')", (wid,))
    return r["n"], r["amt"]


def _ai_count(s, wid: str) -> int:
    pt = s.one("SELECT status, findings_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
    return len(json.loads(pt["findings_json"])) if pt and pt["status"] in ("AI", "저장한 답") else 0


def _dday(due, today: date) -> str:
    if not due:
        return "-"
    d = (date.fromisoformat(due) - today).days
    return "D-day" if d == 0 else (f"D-{d}" if d > 0 else f"D+{-d} 경과")


@app.get("/")
@gate
def home():
    from w07 import home_view
    s, today, r = state.store(), state.today(), role()
    opened = s.open_works()
    open_ids = {w["work_id"] for w in opened}
    # 업무흐름 (home_view.render와 같은 값)
    works = [w for w in s.q("SELECT * FROM work_item ORDER BY work_id") if w["kind"] in home_view.ROUTE_KINDS]
    n_all = s.one("SELECT COUNT(*) n FROM claim WHERE period_ym='2026-06'")["n"]
    flow = []
    for w in works:
        d = json.loads(w["detail"] or "{}")
        n_, amt_ = _work_amount(s, w["work_id"])
        tag, col = home_view._tag(w, d)
        left, act = home_view._what(w, d)
        is_open = w["work_id"] in open_ids
        flow.append(dict(wid=w["work_id"], tag=tag, col=col, left=left, act=act, k=_ai_count(s, w["work_id"]), is_open=is_open,
                         mine=is_open and w["assignee"] == r, sub=f'{n_}건 · {"합산 " if tag == "관련자" else ""}{amt_:,}원',
                         assignee=w["assignee"], due=(w["due_date"] or "")[5:] or "-", done=w["decision"] or w["status"]))
    kids = [w for w in s.q("SELECT * FROM work_item ORDER BY due_date, work_id")
            if w["kind"] not in home_view.ROUTE_KINDS and w["work_id"] in open_ids and w["assignee"] == r
            and not (w["kind"] == "조건이행" and json.loads(w["detail"] or "{}").get("소명"))]
    kids = [dict(wid=w["work_id"], red=w["kind"] == "에스컬레이션", title=w["title"], due=(w["due_date"] or "-")[5:],
                 label={"에스컬레이션": "기한 경과", "소명요청": "소명", "조건이행": "조건 확인"}.get(w["kind"], w["kind"])) for w in kids]
    rows = s.q("SELECT status, COUNT(*) n FROM claim WHERE period_ym='2026-06' GROUP BY status ORDER BY n DESC")
    tot = sum(x["n"] for x in rows) or 1
    bar = [dict(w=f'{x["n"] / tot * 100:.1f}', c=home_view.ST_COLOR.get(x["status"].replace(" ", ""), "#64748b"),
                t=f'{x["status"]} {x["n"]}') for x in rows]

    # 내 대기 업무 (접힌 칸)
    mine = [w for w in opened if w["assignee"] == r and not shell.cd_with_iq(w)]
    mine.sort(key=lambda w: (w["due_date"] or "9999", -_work_amount(s, w["work_id"])[1]))
    cards = []
    for w in mine:
        wid = w["work_id"]
        n_, amt_ = _work_amount(s, wid)
        a = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
        ai_part = ""
        if a and a["source"] == "시스템 규칙":
            ai_part = " · 규칙 추천 " + ui.chip(a["recommendation"], ui.rec_color(a["recommendation"]))
            k = _ai_count(s, wid)
            if k:
                ai_part += " · " + ui.chip(f"AI 확인할 점 {k}개", "gry")
        elif a:
            ai_part = " · AI 추천 " + ui.chip(f"{a['recommendation']} · 확신 {a['rec_conf']}", ui.rec_color(a["recommendation"]))
        cards.append(dict(wid=wid, html=f'<p>{ui.due_chip(w["due_date"], today)} <span class="w-title">{ui.esc(ui.headline(w))}</span></p>'
                                        f'<div class="w-sub">업무: {ui.esc(ui.todo(w))} · {ui.man(amt_)} ({n_}건){ai_part}</div><p></p>'))

    # 전체 현황 자세히
    jun = {x["status"]: (x["n"], x["amt"]) for x in s.q(
        "SELECT status, COUNT(*) n, SUM(amount) amt FROM claim WHERE period_ym='2026-06' GROUP BY status")}
    order = [ClaimStatus.승인대기, ClaimStatus.소명대기, ClaimStatus.채권협의대기, ClaimStatus.조건이행대기,
             ClaimStatus.지급예정, ClaimStatus.지급완료, ClaimStatus.지급실패, ClaimStatus.반려]
    metrics = [(ui.plain(st_.value), f"{jun.get(st_.value, (0, 0))[0]}건",
                ui.man(jun[st_.value][1]) if jun.get(st_.value, (0, 0))[0] else "　") for st_ in order]
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type='작업결정'")["n"]
    actors = {x["actor_type"]: x["n"] for x in s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")}
    stat_cap = (f"열린 작업 {len(opened)}건 · 사람 결정 {decisions}번(40건을 작업 단위로 결정) · "
                f"이력 {sum(actors.values())}줄 (시스템 {actors.get('시스템', 0)} · AI {actors.get('AI', 0)} · 사람 {actors.get('사람', 0)})")
    table = []
    for w in opened:
        n_, amt_ = _work_amount(s, w["work_id"])
        a = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (w["work_id"],))
        table.append({"작업": w["work_id"], "제목": ui.name(w), "담당": w["assignee"], "금액": ui.man(amt_), "_amt": amt_,
                      "기한": w["due_date"], "D-day": _dday(w["due_date"], today), "상태": w["status"],
                      "추천": ((("규칙 " if a["source"] == "시스템 규칙" else "AI ") + a["recommendation"]) if a else ""),
                      "AI 신뢰도": ("-" if a["source"] == "시스템 규칙" else f"사실 {a['fact_conf']} · 권고 {a['rec_conf']}") if a else ""})
    table.sort(key=lambda x: (x["기한"] or "9999", -x["_amt"]))
    overdue = [w for w in opened if w["status"] == WorkStatus.기한경과]
    return page("home.html", "업무 요약", "오늘 업무", works=works, n_all=n_all,
                first=(min(w["created_at"] for w in works) or "")[5:10] if works else "", flow=flow, kids=kids, bar=bar, tot=tot,
                cards=cards, n_mine=len(mine), metrics=metrics, stat_cap=stat_cap, table=table,
                cols=["작업", "제목", "담당", "금액", "기한", "D-day", "상태", "추천", "AI 신뢰도"], overdue=len(overdue))


@app.get("/intake")
@gate
def intake():
    from w07 import intake_view as iv
    s = state.store()
    d = iv.load(s, ui.NAMES)
    rows = iv.order(d["rows"])
    normal = d["normal"]
    groups = [("전체", rows), ("예외", [x for x in rows if x not in normal]), ("정상", [x for x in rows if x in normal]),
              ("AI 확인", [x for x in rows if x["ai"]])]
    # 보기 칸을 바꾸면 화면이 다시 그려지는 대신 표만 바꿔 끼운다 (보이는 결과는 같다)
    tables = {f"{k} {len(v)}": Markup(iv.table_html(v)) for k, v in groups}
    lines = [dict(rid=x["rid"], key=f'{x["name"]} {x["ag"]}') for x in rows]
    return page("intake.html", "업무 요약", "적재·판정", css=Markup(iv.CSS), files=iv.SRC_FILES, n=len(d["rows"]), run=d["run"],
                tiles=Markup(iv.tiles_html(d)), tables=tables, rows=rows,
                ai_n=sum(1 for x in normal if x["ai"]), works_n=d["works"], lines=lines)


@app.post("/intake/filter")
@gate
def intake_filter():
    """판정 결과 표만 다시 (보기·검색)."""
    from w07 import intake_view as iv
    s = state.store()
    d = iv.load(s, ui.NAMES)
    rows = iv.order(d["rows"])
    normal = d["normal"]
    pick, q = request.form.get("pick", ""), request.form.get("q", "").strip()
    sets = {"전체": rows, "예외": [x for x in rows if x not in normal], "정상": [x for x in rows if x in normal],
            "AI 확인": [x for x in rows if x["ai"]]}
    shown = [x for x in sets.get(pick.rsplit(" ", 1)[0], rows) if not q or q in x["name"] or q in x["ag"]]
    return shell.nm(iv.table_html(shown))


# ------------------------------------------------------------------ 결재·작업 (web/work.py)
def _work_view(S: dict, wid: str | None) -> str:
    """app.py _last_view: 화면이 바뀌면(업무·건 상세 열고 닫기) 맨 위부터, 위젯만 바뀌면 제자리."""
    return repr((wid, bool(S.get("iq_review")), sorted((str(k), str(v.get("open"))) for k, v in S.items()
                             if str(k).startswith(("itst-", "arst-", "pcst-")) and isinstance(v, dict))))


REPLY_PATHS = ("/inquiries/reply", "/fix")


def _apply_nav(S: dict, wid: str | None = None) -> None:
    """app.py go(): 다른 화면에서 왔거나 단추가 이동을 적어 뒀으면(_goto) 기본값(열린 건 닫기 · iq_review 끔 …)을 놓고
    넘긴 상태로 덮는다. 같은 화면 안의 다시 그리기는 그대로."""
    g = S.pop("_goto", None)
    ref = (request.referrer or "").split("?")[0]
    if g is None and ref.endswith(request.path):
        return
    workv.reset_open(S)
    g = dict(g or {})
    S["iq_review"] = False
    S["iq_pick"] = wid if str(wid or "").startswith("IQ-") and not g.get("iq_review") else None
    if not (request.path in REPLY_PATHS and g):
        S["reply_focus"] = False
        S["fix_done"] = False
    r = g.pop("role", None)
    if r in shell.ROLES:
        fsession["role"] = r
    S.update(g)


def _stx_run(fn, after_post: str):
    """stx로 그리는 화면 공통: 이동(Go) · 다시 그리기(Rerun) · 제출(Submit)을 처리한다. 그린 HTML 또는 응답."""
    S = uis()
    try:
        return fn(S)
    except stx.Go as g:
        return redirect(g.url)
    except stx.Rerun:
        return redirect(after_post)
    except workv.Submit as x:
        dest = x.then["url"] if x.then else request.path  # 알림은 도착한 화면 기준 (app.py show_flash)
        ok = submit(x.event, x.payload, x.ref, x.reason,
                    head_word="접수됨" if dest in REPLY_PATHS else "처리됨", **x.kw)
        if ok and x.then:
            then = dict(x.then)
            url = then.pop("url")
            S["_goto"] = {"reply_focus": False, "fix_done": False, **then}
            return redirect(url)
        return redirect(after_post)


def _post_common(S: dict) -> str:
    """POST 공통: 위젯 값(act=set)이면 넣고 빈 문자열, 단추면 그 key. 단추와 함께 온 글 칸 값(pk/pv)을 먼저 넣는다."""
    act = request.form.get("act", "")
    if act == "set":
        stx.set_widget(S, request.form, request.files)
        return ""
    for k, v in zip(request.form.getlist("pk"), request.form.getlist("pv")):
        S.setdefault("w", {})[k] = v
    return act


def _work_page(top: str, wid: str | None, click: str = ""):
    out = _stx_run(lambda S: workv.render(S, role(), top, wid, click), request.path)
    if not isinstance(out, str):
        return out
    if request.method == "POST":
        return redirect(request.path)
    sub = "소명 회신" if top == "소명" and uis().get("iq_review") else None
    return page("work.html", top, sub, body=Markup(out), view=_work_view(uis(), wid), wid=wid)


@app.get("/dl/<key>")
@gate
def download(key):
    """st.download_button 파일 (그린 화면이 세션 상태에 넣어 둔 것)."""
    got = (uis().get("_files") or {}).get(key)
    if not got:
        abort(404)
    data, name, mime = got
    from urllib.parse import quote as _q
    return Response(data, mimetype=mime or "application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_q(name)}"})


@app.get("/t/<path:top>")
@gate
def top_menu(top):
    """위쪽 메뉴 (app.py _top_changed): 열어 둔 업무를 비우고 그 메뉴의 첫 대기 업무."""
    top = unquote(top)
    if top not in shell.TOP:
        abort(404)
    if top in shell.SUBS or top not in workv.DONE_TOPS:
        return redirect(shell.TOP_URL.get(top, "/"))
    workv.reset_open(uis())
    return _work_page(top, None)


@app.route("/work/<wid>", methods=["GET", "POST"])
@gate
def work(wid):
    s = state.store()
    try:
        w = s.work(wid)
    except Exception:  # noqa: BLE001
        abort(404)
    top = shell.top_of_work(w)
    if top not in workv.DONE_TOPS:
        return page("todo.html", top, wid=wid)
    S = uis()
    if request.method == "POST":
        act = _post_common(S)
        if not act:
            return redirect(request.path)
        return _work_page(top, wid, click=act)
    _apply_nav(S, wid)
    return _work_page(top, wid)


def _inq_page(kind: str, top: str, mod=None):
    """소명 요청 목록 · 소명 회신 · 소명 완료 · 정보변경 (web/inq.py) · 지급 · 이력 (web/pages.py)."""
    mod = mod or inqv
    S = uis()
    click = ""
    if request.method == "POST":
        click = _post_common(S)
        if not click:
            return redirect(request.path)
    else:
        _apply_nav(S)
    out = _stx_run(lambda S_: mod.render(kind, S_, role(), request.path, click), request.path)
    if not isinstance(out, str):
        return out
    if request.method == "POST":
        return redirect(request.path)
    sub = next((x for x, u in shell.SUBS.get(top, []) if u == request.path), None)
    return page("work.html", top, sub, body=Markup(out), view=repr((request.path,)))


for _p, _kind, _top in [("/inquiries", "list", "소명"), ("/inquiries/reply", "reply", "소명"), ("/inquiries/done", "done", "소명"),
                        ("/fix", "fix", "정보변경")]:
    app.add_url_rule(_p, "inq_" + _kind, gate(lambda _kind=_kind, _top=_top: _inq_page(_kind, _top)), methods=["GET", "POST"])

for _p, _kind, _top in [("/pay", "pay", "지급"), ("/history", "history", "이력"), ("/history/claims", "claims", "이력"),
                        ("/history/rollforward", "rollforward", "이력"), ("/history/raw", "raw", "이력")]:
    app.add_url_rule(_p, "pg_" + _kind, gate(lambda _kind=_kind, _top=_top: _inq_page(_kind, _top, pagesv)),
                     methods=["GET", "POST"])


# ------------------------------------------------------------------ 순환 메뉴 1·2·5 (12/06, 3번은 12/07 삭제)
def _work_of(agency_ids) -> dict:
    """대리점 → 관련 업무(승인 건 먼저). 화면의 '관련 업무 열기'."""
    s = state.store()
    out: dict = {}
    for r in s.q("SELECT l.work_id, c.agency_id, w.assignee FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
                 "JOIN work_item w ON w.work_id=l.work_id ORDER BY l.work_id DESC"):
        if r["agency_id"] in agency_ids:
            out[r["agency_id"]] = (r["work_id"], r["assignee"])
    return out


@app.get("/diag")
@gate
def diag():
    from . import cycle
    rs = cycle.adopted()
    m = cycle.month_rs(cycle.REAL_LAST, rs)
    return page("diag.html", None, stage="1 부정 진단", m=m, rs=rs, overdue=cycle.overdue(), hh=cycle.hole_hits(),
                work=_work_of({r["id"] for r in m["rows"] if r["hit"]}))


def _with_line(rs: dict, t: str):
    """검증 달 t의 장려율 기준선(앞 달 전부, 튀는 대리점 빼고 평균+2σ)을 고정한 묶음과 그 기준선. 기준선을 못 그으면 (rs, None)."""
    from w07 import rules_spec as R
    r1 = next(r for r in R.check_set(R.RS001)["rules"] if r["id"] == "R1")
    line = R.threshold(r1, t)
    if line is None:
        return rs, None
    fixed = dict(r1, vs="fixed", threshold={"fixed": round(line, 2)})
    return dict(rs, rules=[fixed if r["id"] == "R1" else r for r in rs["rules"]]), round(line, 2)


@app.get("/rules")
@gate
def rules():
    from w07 import rules_spec
    from . import cycle
    rs = cycle.adopted()
    t = request.args.get("m") if request.args.get("m") in cycle.TEST_MONTHS else cycle.REAL_LAST
    cand, line = _with_line(rs, t)
    r1 = next((r for r in rs["rules"] if r["id"] == "R1"), {})
    now_line = r1.get("threshold", {}).get("fixed")
    return page("rules.html", None, stage="2 규칙 검증", rs=rs, t=t, months=cycle.TEST_MONTHS, line=line, now_line=now_line,
                m=cycle.month_rs(t, cand), score=rules_spec.score(cand), can_adopt=role() == config.TEAM_MASTER,
                pc=cycle.confirmed_policy(), hv=cycle.hole_view())


@app.post("/rules/hole_adopt")
@gate
def rules_hole_adopt():
    """동적 구조 5단계: 확정 정책의 구멍 하나에 흔적 규칙 후보 하나를 채택 (마스터관리담당)."""
    from . import cycle
    if role() != config.TEAM_MASTER:
        fsession["flash"] = shell.flash_err("흔적 규칙 채택은 마스터관리담당만 할 수 있습니다", "흔적 규칙 채택")
        return redirect("/rules#holes")
    try:
        item = cycle.hole_item(request.form.get("hole", ""), int(request.form.get("i", "-1")))
    except ValueError:
        item = None
    if item is None:
        fsession["flash"] = shell.flash_err("채택할 후보를 찾지 못했습니다 (계산이 끝난 뒤 다시 눌러 주세요)", "흔적 규칙 채택")
        return redirect("/rules#holes")
    sc = item["score"]
    submit(EventType.흔적규칙채택, {"item": json.dumps(item, ensure_ascii=False), "policy": cycle.hole_view()["policy"],
                                 "summary": f"{item['hole_name']} — 넣은 조작 {sc['caught']}/{sc['n']} 잡음, "
                                            f"실제 대리점 잘못 잡음 {len(sc['wrong'])}곳",
                                 "by": role()},
           "-", f"2 규칙 검증 흔적 규칙 채택 ({item['hole']})", head_word="채택됨")
    return redirect("/rules#holes")


@app.post("/rules/bundle_adopt")
@gate
def rules_bundle_adopt():
    """12/09: AI(또는 코드)가 낸 규칙 묶음 하나를 통째로 채택 (마스터관리담당)."""
    from . import cycle
    if role() != config.TEAM_MASTER:
        fsession["flash"] = shell.flash_err("규칙 묶음 채택은 마스터관리담당만 할 수 있습니다", "흔적 규칙 채택")
        return redirect("/rules#bundles")
    try:
        got = cycle.bundle_items(int(request.form.get("i", "-1")))
    except ValueError:
        got = None
    if not got or not got[1]:
        fsession["flash"] = shell.flash_err("채택할 묶음을 찾지 못했습니다 (계산이 끝난 뒤 다시 눌러 주세요)", "흔적 규칙 채택")
        return redirect("/rules#bundles")
    b, items = got
    summary = f"{b['name']}({b['kind']}{', AI 추천' if b['recommend'] else ''}) — 규칙 {len(items)}개, 실제 대리점 잘못 잡음 {len(b['wrong'])}곳"
    submit(EventType.흔적규칙채택, {"items": json.dumps(items, ensure_ascii=False), "policy": cycle.hole_view()["policy"],
                                 "bundle": f"{b['name']} ({b['kind']})", "summary": summary, "by": role()},
           "-", f"2 규칙 검증 규칙 묶음 채택 ({b['kind']})", head_word="채택됨")
    return redirect("/rules#bundles")


@app.post("/rules/agent_retry")
@gate
def rules_agent_retry():
    """AI 묶음 계산이 실패했을 때 다시 시작."""
    from w07 import hole_rules as HR
    from w07 import policy_spec as PS
    from . import cycle
    HR.ensure_agent(cycle.confirmed_policy().get("spec") or PS.SPEC_A, retry=True)
    return redirect("/rules#bundles")


@app.post("/rules/adopt")
@gate
def rules_adopt():
    from . import cycle
    t = request.form.get("m") if request.form.get("m") in cycle.TEST_MONTHS else cycle.REAL_LAST
    if role() != config.TEAM_MASTER:
        fsession["flash"] = shell.flash_err("기준 채택은 마스터관리담당만 할 수 있습니다", "기준 채택")
        return redirect(f"/rules?m={t}")
    cand, line = _with_line(cycle.adopted(), t)
    if line is None:
        fsession["flash"] = shell.flash_err("이 달은 기준선을 그을 학습 데이터가 없습니다", "기준 채택")
        return redirect(f"/rules?m={t}")
    train = cycle.month_rs(t, cand)["train"]
    body = {"rules": cand["rules"], "combine": cand["combine"]}
    submit(EventType.기준채택, {"rules": json.dumps(body, ensure_ascii=False, sort_keys=True),
                              "summary": f"장려율 기준선 {line:.2f}% (학습 {train})",
                              "basis": "튀는 대리점을 빼고 다시 그은 평균+2σ", "by": role()},
           "-", "2 규칙 검증 장려율 기준선 채택 (화면)", head_word="채택됨")
    return redirect(f"/rules?m={t}")


@app.errorhandler(404)
def nf(_):
    return "찾을 수 없습니다. 주소를 확인해 주세요.", 404


# 화면 개발 모드 (W07_DEV=1, 12/09) — web/devmode.py. 시연(시연시작.bat)은 이 값을 안 켜므로 그대로.
from . import devmode  # noqa: E402

DEV = devmode.DEV
_DEV_JS = ("<script>(function(){var b=null;function t(){fetch('/__dev/boot',{cache:'no-store'}).then(function(r){return r.text()})"
           ".then(function(v){if(b===null)b=v;else if(v!==b){location.reload();return}setTimeout(t,500)})"
           ".catch(function(){setTimeout(t,500)})}t()})();</script>")

if DEV:
    import logging
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    logging.getLogger("werkzeug").addFilter(lambda r: "/__dev/boot" not in r.getMessage())  # 0.5초마다 묻는 줄은 로그에서 숨김

    @app.get("/__dev/boot")
    def _dev_boot():
        return Response(devmode.token, mimetype="text/plain")

    @app.after_request
    def _dev_inject(resp):
        if resp.mimetype == "text/html" and not resp.direct_passthrough:
            body = resp.get_data(as_text=True)
            if "</body>" in body:
                resp.set_data(body.replace("</body>", _DEV_JS + "</body>", 1))
        return resp


def main():
    port = int(os.environ.get("W07_PORT", "8507"))
    if not DEV:  # 개발 모드는 서버가 다른 스레드에서 돌아 DB 연결을 첫 요청 때 연다 (SQLite는 만든 스레드에서만 씀)
        state.store()
    print(f"W07 화면: http://localhost:{port}{' (개발 모드: 저장하면 자동 새로고침)' if DEV else ''}", flush=True)
    if DEV:
        if os.environ.get("WERKZEUG_RUN_MAIN") == "true":  # 다시 켜지는 쪽(실제 서버)에서만 화면 파일을 지켜봄
            devmode.start_watch()
        skip = [str(f) for f in devmode.screen_files()]
        app.run(host="127.0.0.1", port=port, debug=False, threaded=False, use_reloader=True,
                extra_files=devmode.restart_files(), exclude_patterns=skip)
    else:
        app.run(host="127.0.0.1", port=port, debug=False, threaded=False)


if __name__ == "__main__":
    main()
