"""경영진 화면 /policy — 장려금 정책 선택지 비교 (12/06, Flask Blueprint).

구조: 통제 절차는 기준 하나, 경영진은 선택지를 비교해 고른다 (docs/경영진보고_장려금정책.md 3-0, 앱 명세 6절).
- 모든 숫자는 w07.policy 계산 결과에서만 가져온다 (화면은 계산하지 않고 고르고 모양만 낸다).
- AI 정책 메모는 w07.policy_memo (기존 AI 호출부 재사용, 가짜 모드 지원, 메모 숫자 자동 대조).
- 확정(초안 표시)은 경영진 역할만. 세션 상태에만 저장하고 사건 기록(w07/enums.py, replay)은 건드리지 않는다.
- 원칙: AI는 추천만, 결정은 경영진(M1). G-01은 정황이며 '소명 필요'(M6).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from urllib.parse import urlencode

from flask import Blueprint, jsonify, redirect, render_template, request, session as fsession

from w07 import policy, policy_ask, policy_memo, ui

from . import shell

bp = Blueprint("policy", __name__)

TOP = "장려금 정책"
STAGE = "5 정책 선택"  # 순환 띠의 5번 (web/shell.py STAGES)
EXEC_ROLE = "경영진"
SUBS = [("채널 진단", "/policy/diag"), ("지급 기준안", "/policy/criteria"), ("정책 선택", "/policy")]  # 12/08: 진단 → 기준안 → 선택
GPM_CHOICES = [(0.1926, "19.26% (현재 추정)"), (0.178, "17.8% (하한 시나리오)"), (0.168, "16.8%"), (0.158, "15.8% (하한 끝)")]
HOLD_CHOICES = [(0, "연체가 있으면 모두"), (30, "약정일 지나 30일 초과 (기본)"), (90, "90일 초과")]
HOLD_DEFAULT = policy.Policy().hold_days  # 30 (12/06 변경)
GOAL_CHOICES = [("annual_saving", "연 절감 목표 (만원)"), ("company_share", "회사 몫 최소 (%)")]
GOAL_HINTS = {"annual_saving": "예: 10000 (= 연 1억원)", "company_share": "예: 45 (= 45%)"}


def _goal_target(metric: str, raw: str):
    """12/07 입력 읽기: 쉼표·공백·'%'·'만원'·'원'을 지우고 숫자로. 회사 몫은 45 · 45% · 0.45를 모두 45%로 읽는다
    (1 이하는 비율로 봄 — 회사 몫은 35% 아래가 불가능해 0.45%와 헷갈릴 일이 없음). 숫자가 아니면 None."""
    s = raw.replace(",", "").replace(" ", "").replace("만원", "").replace("원", "").replace("%", "").strip()
    try:
        v = float(s)
    except ValueError:
        return None
    if metric == "annual_saving":
        return v * 10_000
    return v if v <= 1 else v / 100


def _goal_range_text(metric: str, pol) -> str:
    """목표마다 맞출 수 있는 범위 문장 (장려금 몫 0~100%를 다 움직였을 때, 나머지는 지금 What-If 값)."""
    lo, hi = policy.goal_range("share", metric, pol)
    if metric == "annual_saving":
        return f"가능한 범위 {lo / 10_000:,.0f}만원 ~ {hi / 10_000:,.0f}만원 (장려금 몫 100% ~ 0%)"
    return (f"가능한 범위 {lo * 100:.0f}% ~ {hi * 100:.0f}% "
            f"(장려금 상한이 매출총이익의 {pol.cap_share * 100:.0f}%라 회사 몫은 {lo * 100:.0f}% 아래로 못 내려감)")
# What-If 조절 칸 (이름, 기본값 %, 최소, 최대, 단계)
KNOBS = {"share": (55.7, 50.0, 65.0, 0.1), "bonus": (10.0, 5.0, 20.0, 0.5), "cap": (65.0, 55.7, 65.0, 0.1),
         "resp": (0.0, 0.0, 5.0, 0.5)}

_MEMO: dict = {}  # 브라우저(세션 sid)별 마지막 AI 메모 — 서버 메모리에만
_ASK: dict = {}  # 브라우저(세션 sid)별 'AI에게 묻기' 질문·답 목록 (최근 것이 앞) — 서버 메모리에만
ASK_KEEP = 10


# ------------------------------------------------------------------ 공통
def _gate() -> str:
    fsession.setdefault("role", shell.ROLES[0])
    if request.method == "GET" and request.args.get("role") in shell.ROLES:
        fsession["role"] = request.args["role"]
    return fsession["role"]


def _sid() -> str:
    sid = fsession.get("sid") or uuid.uuid4().hex
    fsession["sid"] = sid
    return sid


def _num(src, key: str) -> float:
    d, lo, hi, _ = KNOBS[key]
    try:
        v = float(src.get(key, d))
    except (TypeError, ValueError):
        v = d
    return min(max(v, lo), hi)


def knobs(src) -> dict:
    """조절 칸 값 (화면 단위 %). 범위를 벗어나면 끝값으로."""
    k = {x: _num(src, x) for x in KNOBS}
    try:
        k["hold"] = int(src.get("hold", HOLD_DEFAULT))
    except (TypeError, ValueError):
        k["hold"] = HOLD_DEFAULT
    if k["hold"] not in [h for h, _ in HOLD_CHOICES]:
        k["hold"] = HOLD_DEFAULT
    try:
        k["gpm"] = float(src.get("gpm", policy.CH_GPM))
    except (TypeError, ValueError):
        k["gpm"] = policy.CH_GPM
    if k["gpm"] not in [g for g, _ in GPM_CHOICES]:
        k["gpm"] = policy.CH_GPM
    return k


def to_policy(k: dict) -> policy.Policy:
    return policy.Policy(share=round(k["share"] / 100, 6), bonus_rate=round(k["bonus"] / 100, 6),
                         cap_share=round(k["cap"] / 100, 6), hold_days=k["hold"], ch_gpm=k["gpm"],
                         response=round(k["resp"] / 100, 6),
                         label=f"이익 연동 {k['share']:g}%" + ("" if is_default(k) else " (조절 값)"))


def _qs(k: dict) -> str:
    return urlencode({x: (f"{k[x]:g}" if isinstance(k[x], float) else k[x]) for x in ("share", "bonus", "cap", "hold", "gpm", "resp")})


def is_default(k: dict) -> bool:
    """조절 칸이 모두 기본값(C안)인지."""
    return all(abs(k[x] - KNOBS[x][0]) < 1e-9 for x in KNOBS) and k["hold"] == HOLD_DEFAULT and abs(k["gpm"] - policy.CH_GPM) < 1e-9


def pct(x, nd: int = 1, sign: bool = False) -> str:
    if x is None:
        return "—"
    return policy_memo.pct(x, nd, sign)


def man(won, sign: bool = False) -> str:
    if won is None:
        return "—"
    s = policy_memo.man(abs(won)) if won < 0 else policy_memo.man(won)
    return ("−" if won < 0 else ("+" if sign and won > 0 else "")) + s


# ------------------------------------------------------------------ 이번 달 적용 효과
def month_effect(pol: policy.Policy) -> dict:
    """6월분: 현행 청구액 vs 선택안 기본분(연체 보류 적용). 숫자는 hold_rule()과 원본 청구액(load_data)에서만."""
    hr = policy.hold_rule(policy=pol)
    data = policy.load_data()
    g01 = set(policy.diagnosis()["g01"]["members"])
    rows = []
    for a, x in hr["agencies"].items():
        cur = int(data["rebate"][a][policy.LAST])
        rows.append(dict(agency=a, name=ui.NAMES.get(a, a), current=cur, amount=x["amount"], diff=x["amount"] - cur,
                         rate=(x["amount"] - cur) / cur if cur else None, hold=x["hold"], pay=x["amount"] - x["hold"],
                         g01=a in g01))
    up = sorted(rows, key=lambda r: -r["diff"])[:5]
    down = sorted(rows, key=lambda r: r["diff"])[:5]
    cur_tot = sum(r["current"] for r in rows)
    return dict(up=up, down=down, g01=[r for r in rows if r["g01"]], n_up=sum(1 for r in rows if r["diff"] > 0),
                n_down=sum(1 for r in rows if r["diff"] < 0), current_total=cur_tot, rule=hr,
                held_units=[u for u in hr["units"] if u["held"]][:8])


def _side_effects(cmp: dict) -> dict:
    """선택지마다 '그대로 시행하면' 부작용: 돈이 되는 조작과 규칙을 붙여도 남는 몫 (12/07 동적 구조, w07/hole_rules.py).
    처음 열 때 선택지마다 뒤에서 계산(약 30초씩)하고 저장한다. 아직이면 None."""
    from w07 import hole_rules, policy_spec
    out = {c["key"]: hole_rules.option_side_effects(policy_spec.from_policy(c["policy"], label=c["label"]))
           for c in cmp["cards"]}
    now = next((out[c["key"]] for c in cmp["cards"] if c.get("current")), None)
    for c in cmp["cards"]:
        se = out[c["key"]]
        if se is not None and now is not None and not c.get("current"):
            mine = {h["key"] for h in se["holes"]}
            se["closed"] = [f"{h['key']} {h['name']}" for h in now["holes"] if h["key"] not in mine]  # 현행에서 닫히는 구멍
    return out


# ------------------------------------------------------------------ 화면
_DIAG: dict = {}  # 진단 결과 (자료가 바뀌지 않으니 서버가 켜져 있는 동안 한 번만 계산)


def diag_result() -> dict:
    if "r" not in _DIAG:
        from w07 import diag_run
        _DIAG["r"] = diag_run.compute()
    return _DIAG["r"]


def _grades(n: dict) -> dict:
    """화면 등급 수 — '현업 질문'은 판단 보류에 합침 (사용자 12/08)."""
    out = {k: v for k, v in n.items() if k != "현업 질문"}
    out["판단 보류"] = out.get("판단 보류", 0) + n.get("현업 질문", 0)
    return out


@bp.get("/policy/diag")
def diag_view():
    """채널 진단 (진단 에이전트, 12/08): 주제별 판 8개 + 진단 요약(판별 결과 → AI 해석·대응). 숫자는 w07.diag_panels 결과 그대로."""
    r = _gate()
    if not policy.available():
        return render_template("policy_diag.html", top=TOP, subs=SUBS, sub="채널 진단", stage=STAGE, stages=shell.STAGES,
                               view="policy_diag", missing=True, role=r, screen="")
    from markupsafe import Markup
    from w07 import diag_panels_html
    d = diag_result()
    return render_template("policy_diag.html", top=TOP, subs=SUBS, sub="채널 진단", stage=STAGE, stages=shell.STAGES,
                           view="policy_diag", missing=False, role=r,
                           screen=Markup(diag_panels_html.embed(d["panels"], reads=d["reads"])), grades=_grades(d["out"]["등급수"]))


@bp.get("/policy/criteria")
def criteria_view():
    """지급 기준안 (12/08): 후보 에이전트(w07.criteria_candidates — 진단 결과를 규칙 조각으로, 계산 도구를 써 가며 조합).
    사용자 12/08: 화면에 카드 코드 대신 질문 글, 기존 안 이야기 없음."""
    r = _gate()
    ctx = dict(top=TOP, subs=SUBS, sub="지급 기준안", stage=STAGE, stages=shell.STAGES, view="policy_criteria", role=r)
    if not policy.available():
        return render_template("policy_criteria.html", missing=True, screen="", **ctx)
    if "c" not in _DIAG:
        from w07 import criteria_candidates
        d = diag_result()
        cards = {c["코드"]: c for c in d["out"]["카드"]}
        _DIAG["c"] = criteria_candidates.app_panels(cards, d["panels"])
    from markupsafe import Markup
    from w07 import diag_panels_html
    return render_template("policy_criteria.html", missing=False, screen=Markup(diag_panels_html.embed(_DIAG["c"])), **ctx)


@bp.get("/policy")
def view():
    r = _gate()
    k = knobs(request.args)
    pol = to_policy(k)
    if not policy.available():
        return render_template("policy.html", top=TOP, subs=SUBS, sub="정책 선택", stage=STAGE, stages=shell.STAGES, view="policy", missing=True, role=r)
    diag = policy.diagnosis()
    cmp = policy.compare_options()
    wi = policy.what_if(pol)
    sens = policy.sensitivity(pol)
    goal = None
    gm = request.args.get("goal_metric")
    gv = request.args.get("goal_value", "").replace(",", "").strip()
    goal_ranges = {m_: _goal_range_text(m_, pol) for m_, _ in GOAL_CHOICES}  # 12/07 입력 칸 아래 '가능한 범위'
    if gm in dict(GOAL_CHOICES) and gv:
        target = _goal_target(gm, gv)
        if target is None:
            goal = dict(found=False, message=f"숫자를 넣어 주세요 · {goal_ranges[gm]}", input=gv)
        else:
            goal = policy.goal_seek(target, var="share", metric=gm, base=pol)
            goal["input"] = gv
            if not goal["found"]:
                goal["message"] = f"이 목표는 맞출 수 없습니다 · {goal_ranges[gm]}"
    memo = _MEMO.get(fsession.get("sid"))
    draft = fsession.get("policy_draft")
    msg = fsession.pop("policy_msg", None)
    opts = [(c["key"], c["label"]) for c in cmp["cards"]] + [("W", f"What-If 값: {pol.label}")]
    side = _side_effects(cmp)
    return render_template(
        "policy.html", top=TOP, subs=SUBS, sub="정책 선택", stage=STAGE, stages=shell.STAGES, view="policy:" + _qs(k), missing=False,
        diag=diag, cmp=cmp, wi=wi, sens=sens, goal=goal, goal_metric=gm or "annual_saving", goal_value=gv,
        goal_choices=GOAL_CHOICES, goal_ranges=goal_ranges, goal_hints=GOAL_HINTS, k=k, qs=_qs(k),
        default_k=is_default(k), gpm_choices=GPM_CHOICES, hold_choices=HOLD_CHOICES, knob_def=KNOBS,
        eff=month_effect(pol), memo=memo, asks=_ASK.get(fsession.get("sid"), []), followups=policy_ask.followups, draft=draft, msg=msg, can_confirm=r == EXEC_ROLE, exec_role=EXEC_ROLE,
        options=opts, pct=pct, man=man, side=side,
        charts=dict(growth=diag["charts"]["growth"], tiers=diag["charts"]["rate_tiers"], range=diag["charts"]["rate_range"],
                    tornado=[dict(label=x["label"], lo=x["delta_lo"], hi=x["delta_hi"]) for x in sens["rows"]]),
    )


def _wants_json() -> bool:
    """화면의 fetch 호출이면 JSON으로 칸만 돌려준다. 폼 제출(자바스크립트 없음·테스트)은 예전처럼 다시 그리기."""
    return request.headers.get("X-Requested-With") == "fetch"


@bp.post("/policy/memo")
def memo():
    _gate()
    k = knobs(request.form)
    pol = to_policy(k)
    res = policy_memo.write(policy.diagnosis(), policy.compare_options(), policy.what_if(pol))
    res["basis"] = pol.label
    res["at"] = datetime.now().strftime("%m-%d %H:%M")
    res["qs"] = _qs(k)
    _MEMO[_sid()] = res
    if _wants_json():
        html = render_template("_policy_memo.html", memo=res, qs=_qs(k))
        return jsonify(ok=True, html=html, check=dict(ok=res["check"]["ok"], checked=res["check"]["checked"],
                                                      unknown=res["check"]["unknown"]), source=res["source"])
    return redirect(f"/policy?{_qs(k)}#memo")


def _confirm_reply(k: dict, kind: str, text: str):
    """확정 결과: fetch면 알림·초안 칸 HTML(JSON), 폼 제출이면 세션에 알림을 남기고 다시 그리기."""
    if _wants_json():
        draft, r = fsession.get("policy_draft"), fsession.get("role")
        ctx = dict(msg=(kind, text), draft=draft, k=k, pct=pct, can_confirm=r == EXEC_ROLE)
        return jsonify(ok=kind == "ok", html=render_template("_policy_draft.html", **ctx),
                       top=render_template("_policy_draft_top.html", draft=draft))
    fsession["policy_msg"] = (kind, text)
    return redirect(f"/policy?{_qs(k)}#memo")


@bp.post("/policy/confirm")
def confirm():
    r = _gate()
    k = knobs(request.form)
    if request.form.get("act") == "clear":
        if r != EXEC_ROLE:
            return _confirm_reply(k, "err", f"초안은 '{EXEC_ROLE}' 역할만 지울 수 있습니다.")
        fsession.pop("policy_draft", None)
        return _confirm_reply(k, "ok", "확정 초안을 지웠습니다.")
    if r != EXEC_ROLE:
        return _confirm_reply(k, "err", f"확정 초안은 '{EXEC_ROLE}' 역할만 만들 수 있습니다. 위쪽 역할을 바꿔 주세요.")
    opt, reason = request.form.get("option", ""), request.form.get("reason", "").strip()
    cmp = policy.compare_options()
    labels = {c["key"]: c for c in cmp["cards"]}
    if opt == "W":
        pol = to_policy(k)
        chosen = dict(key="W", label=pol.label, policy=pol.as_dict())
    elif opt in labels:
        chosen = dict(key=opt, label=labels[opt]["label"], policy=labels[opt]["policy"])
    else:
        return _confirm_reply(k, "err", "선택안을 골라 주세요.")
    if not reason:
        return _confirm_reply(k, "err", "선택 이유를 적어 주세요. 이유는 결정 근거로 남습니다.")
    # 12/07 정책확정 사건: 기준을 조합식으로 남겨 2 규칙 검증이 읽는다 (docs/동적구조_설계.md §3 ④)
    from w07 import policy_spec, session
    from w07.enums import EventType

    from . import state
    spec = policy_spec.from_policy(chosen["policy"], label=chosen["label"])
    follows = opt == cmp["recommended"]
    try:
        _, ev = state.submit(EventType.정책확정,
                             {"spec": json.dumps(spec, ensure_ascii=False), "key": opt, "by": r,
                              "follows_ai": "예" if follows else f"아니요 (AI 추천 {cmp['recommended']})"},
                             "-", reason, r)
    except session.SubmitError as e:
        return _confirm_reply(k, "err", f"정책확정 기록이 거부됐습니다 — {e}")
    from w07 import hole_rules
    hole_rules.ensure(spec)  # 2 규칙 검증이 볼 구멍·흔적 규칙 후보를 뒤에서 미리 계산 (약 30초, 저장해 다시 쓰지 않음)
    fsession["policy_draft"] = dict(chosen, reason=reason, by=r, at=datetime.now().strftime("%Y-%m-%d %H:%M"),
                                    recommended=cmp["recommended"], follows_ai=follows, event_id=ev.event_id)
    return _confirm_reply(k, "ok", f"확정했습니다 — 사건 {ev.event_id} 정책확정으로 기록, 다음 정산부터 적용 예정. "
                                   "2 규칙 검증이 이 기준의 구멍과 흔적 규칙 후보를 계산합니다.")


# ------------------------------------------------------------------ AI에게 묻기 (12/07)
def _fraud_signals(month: str) -> dict:
    """부정 진단 신호표 (web/cycle.py 값 그대로). 4~12월만, 7~12월은 가정 데이터."""
    from . import cycle
    if month not in cycle.TEST_MONTHS:
        return {"오류": f"month는 {cycle.TEST_MONTHS[0]}~{cycle.TEST_MONTHS[-1]}만 있습니다: {month}"}
    rs = cycle.adopted()
    if rs.get("adopted"):  # 12/07 2 규칙 검증에서 채택한 묶음이 있으면 그 규칙으로 (칸 = 묶음의 규칙마다)
        g = cycle.month_rs(month, rs)
        return {"test": g["test"], "train": g["train"], "gasang": g["gasang"], "대리점수": g["total"],
                "규칙 묶음": f"{rs['version']} ({rs['adopted']['by']} {rs['adopted']['on']} 채택)",
                "규칙": [f"{r['name']}: {r['say']}" for r in g["rules"]],
                "의심 후보(신호 " + str(g["min"]) + "개 이상)": [r["id"] for r in g["rows"] if r["hit"]],
                "신호1개이상": len(g["rows"]),
                "rows": [dict({"id": r["id"], "name": r["name"], "n": r["n"]},
                              **{x["name"]: bool((r["cells"].get(x["id"]) or {}).get("on")) for x in g["rules"]})
                         for r in g["rows"]]}
    m = cycle.month(month)  # 채택 사건이 없으면 RS-001 고정 규칙 = 예전과 같은 표 (저장한 AI 답과 입력이 같게)
    return {"test": m["test"], "train": m["train"], "gasang": m["gasang"], "대리점수": m["total"],
            "장려율_기준선": f"{m['line']:.2f}%", "신호2개이상": m["two"], "신호1개이상": len(m["rows"]),
            "rows": [{"id": r["id"], "name": r["name"], "n": r["n"], "식별정보 일치": r["idm"], "장려율 이탈": r["r1"],
                      "누적 평균 장려율": None if r["rate"] is None else f"{r['rate']:.2f}%",
                      "한도 근접 2회 이상": r["r2"], "한도 근접 횟수": r["band"], "대납 입금": r["dep"]}
                     for r in m["rows"]]}


@bp.post("/policy/ask")
def ask():
    _gate()
    q = request.form.get("q", "").strip()
    sid = _sid()
    hist = _ASK.setdefault(sid, [])
    if request.form.get("act") == "clear":
        hist.clear()
    elif q:
        res = policy_ask.ask(q, last=hist[0] if hist else None, extra={"fraud_signals": _fraud_signals})
        res["at"] = datetime.now().strftime("%m-%d %H:%M")
        hist.insert(0, res)
        del hist[ASK_KEEP:]
    if _wants_json():
        return jsonify(ok=True, html=render_template("_policy_ask.html", asks=hist, man=man, pct=pct, followups=policy_ask.followups))
    return redirect("/policy#ask")
