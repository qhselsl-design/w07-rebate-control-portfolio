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
import re
from dataclasses import replace
from datetime import datetime
from urllib.parse import urlencode

from flask import Blueprint, jsonify, redirect, render_template, request, session as fsession

from w07 import policy, policy_ask, policy_memo, ui
from w07.terms import apply as _T   # 12/10 사용자: 정책 화면(지급 기준안·정책 선택) 글을 실무 용어로 — 채널 진단은 안 씀

from . import shell

bp = Blueprint("policy", __name__)

TOP = "장려금 정책"
STAGE = "5 정책 선택"  # 순환 띠의 5번 (web/shell.py STAGES)
EXEC_ROLE = "경영진"
SUBS = [("채널 진단", "/policy/diag"), ("지급 기준안", "/policy/criteria"), ("정책 선택", "/policy")]  # 12/08: 진단 → 기준안 → 선택
NO_HOLD = 10 ** 6  # 연체 보류 조각을 안 고른 후보 (w07.criteria_candidates.NO_HOLD와 같은 값)
NO_CAP = 10.0      # 이익 상한 조각을 안 고른 후보 (w07.criteria_candidates.NO_CAP)
HOLD_DEFAULT = policy.Policy().hold_days  # 30 (12/06 변경)
# 12/10 민감도 탭을 What-If에 합침: 민감도에만 있던 연속 범위(연체 보류 일수 · 채널 이익률)를 슬라이더로 (선택 칸 대신)
HOLD_RANGE = (0, 120, 10)          # 약정일 지나 며칠 초과 연체면 보류 (0 = 연체가 있으면 모두)
GPM_RANGE = (0.150, 0.220, 0.001)  # 대리점 채널 매출총이익률 (현재 추정 19.26%)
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
# What-If 조절 칸 (이름, 기본값 %, 최소, 최대, 단계). 12/08: 기본값은 고른 기준안(AI 후보)의 값 → base_knobs()
# 상한 100% = 상한 없음 (이익 상한 조각을 안 고른 후보)
KNOBS = {"share": (55.7, 30.0, 80.0, 0.1), "bonus": (10.0, 0.0, 25.0, 0.5), "cap": (65.0, 50.0, 100.0, 0.5),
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


def base_knobs(base: policy.Policy) -> dict:
    """기준안(Policy)의 값을 조절 칸 단위(%)로. 이 값이 What-If의 기본값."""
    return dict(share=base.share * 100, bonus=base.bonus_rate * 100, cap=100.0 if base.cap_share >= 1 else base.cap_share * 100,
                resp=base.response * 100, hold=base.hold_days, gpm=base.ch_gpm)


def _num(src, key: str, d: float) -> float:
    _, lo, hi, _ = KNOBS[key]
    if src.get(key) in (None, ""):
        return d  # 안 넣었으면 기준안 값 그대로 (범위 밖이어도 자르지 않음)
    try:
        v = float(src.get(key))
    except (TypeError, ValueError):
        return d
    return min(max(v, lo), hi)


def knobs(src, opts: dict | None = None) -> dict:
    """조절 칸 값 (화면 단위 %) + base(What-If 기준안 key). 범위를 벗어나면 끝값으로. 안 넣은 칸은 기준안 값."""
    opts = opts or ai_options()
    base = src.get("base") if src.get("base") in opts["by_key"] else opts["recommended"]
    d = base_knobs(opts["by_key"][base])
    k = {x: _num(src, x, d[x]) for x in KNOBS}
    k["base"] = base
    try:
        k["hold"] = int(float(src.get("hold", d["hold"])))
    except (TypeError, ValueError):
        k["hold"] = d["hold"]
    if k["hold"] != NO_HOLD:                                 # 보류 없음(옛 후보)은 그대로, 나머지는 슬라이더 범위로
        k["hold"] = min(max(k["hold"], HOLD_RANGE[0]), HOLD_RANGE[1])
    try:
        k["gpm"] = float(src.get("gpm", d["gpm"]))
    except (TypeError, ValueError):
        k["gpm"] = d["gpm"]
    if abs(k["gpm"] - d["gpm"]) > 1e-9:                      # 기준안 값이 아니면 슬라이더 범위로
        k["gpm"] = round(min(max(k["gpm"], GPM_RANGE[0]), GPM_RANGE[1]), 4)
    return k


def to_policy(k: dict, opts: dict | None = None) -> policy.Policy:
    """기준안 + 조절 칸 값 → Policy. 기준안에 없는 조각(예: 성장 가산 없음)은 값을 바꿔도 결과가 같다."""
    opts = opts or ai_options()
    base = opts["by_key"][k["base"]]
    if is_default(k, opts):
        return base
    return replace(base, share=round(k["share"] / 100, 6), bonus_rate=round(k["bonus"] / 100, 6),
                   cap_share=NO_CAP if k["cap"] >= 100 else round(k["cap"] / 100, 6), hold_days=k["hold"], ch_gpm=k["gpm"],
                   response=round(k["resp"] / 100, 6), label=f"{base.label} (조절 값)")


# What-If 슬라이더별 변화 그림 (12/10): 슬라이더 하나만 범위 끝에서 끝까지 움직이고 나머지는 지금 값 그대로일 때의 결과 곡선.
# (key, 이름, 결과 지표, 지표 이름) — 보류는 지급 시점 이동이라 절감이 안 바뀌므로 6월분 보류액을 그림.
# 12/10 사용자: 상한·채널 이익률·실적 반응률은 곡선이 거의 직선·평평해 읽을 것이 없어 뺌 (슬라이더는 그대로).
CURVES = [("share", "장려금 몫", "annual_saving", "연 절감"), ("bonus", "성장 가산율", "annual_saving", "연 절감"),
          ("hold", "연체 보류 기준", "hold", "6월분 보류액")]


def _with(k: dict, key: str, v) -> dict:
    return dict(k, **{key: v})


def wi_curves(k: dict, opts: dict) -> list[dict]:
    """슬라이더마다 결과 곡선. 숫자는 계산 엔진(policy._what_if_raw) — 화면은 그리기만. 점 21개 + 지금 값·기준안 값."""
    d, base = policy._d(None), base_knobs(opts["by_key"][k["base"]])
    rng = {x: (lo, hi) for x, (_, lo, hi, _) in KNOBS.items()}
    rng["hold"], rng["gpm"] = HOLD_RANGE[:2], GPM_RANGE[:2]
    out = []
    for key, name, metric, mname in CURVES:
        lo, hi = rng[key]
        cur, b0 = k[key], base[key]
        if key == "hold" and NO_HOLD in (cur, b0):
            continue                                         # '보류 없음' 옛 후보는 곡선 대신 숫자만
        xs = sorted({round(lo + (hi - lo) * i / 20, 6) for i in range(21)} | {round(cur, 6), round(b0, 6)} - {None})
        xs = [x for x in xs if lo - 1e-9 <= x <= hi + 1e-9] or [cur]
        ys = [policy._what_if_raw(d, to_policy(_with(k, key, x), opts))[metric] for x in xs]
        out.append(dict(key=key, name=name, metric=mname, xs=xs, ys=[round(y) for y in ys], cur=cur, base=b0,
                        pct=key != "hold", gpm=key == "gpm"))
    return out


def _qs(k: dict) -> str:
    return urlencode({x: (f"{k[x]:g}" if isinstance(k[x], float) else k[x]) for x in ("base", "share", "bonus", "cap", "hold", "gpm", "resp")})


def is_default(k: dict, opts: dict | None = None) -> bool:
    """조절 칸이 모두 기준안 값인지."""
    opts = opts or ai_options()
    d = base_knobs(opts["by_key"][k["base"]])
    return all(abs(k[x] - d[x]) < 1e-4 for x in KNOBS) and k["hold"] == d["hold"] and abs(k["gpm"] - d["gpm"]) < 1e-9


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
    up = sorted((r for r in rows if r["diff"] > 0), key=lambda r: -r["diff"])[:5]   # 늘어나는 곳만 (12/09 — 없으면 빈 칸)
    down = sorted((r for r in rows if r["diff"] < 0), key=lambda r: r["diff"])[:5]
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
    if "r" in _DIAG:
        return _DIAG["r"]
    from . import devmode
    r = devmode.load("diag")  # 화면 개발 모드: 엔진·원본이 그대로면 저장한 결과 (서버를 다시 켜도 다시 계산 안 함)
    if r is not None:
        _DIAG["r"] = r
        return r
    from w07 import diag_run
    r = diag_run.compute()
    # AI 호출이 실패해 규칙 문장으로 대신한 결과는 남기지 않는다 → 새로고침하면 다시 시도 (12/08).
    # 성공한 답은 data/ai_cache에 저장되므로 다음 계산 때는 호출 없이 나온다.
    if "호출 실패" not in r["interp"]["note"] and "호출 실패" not in r["reads"]["note"]:
        _DIAG["r"] = r
        devmode.save("diag", r)
    return r


def current_goals() -> dict:
    """지금 쓰는 경영진 목표 (지급 기준안 탭에서 넣은 것, 처음엔 기본값 — 평균 감소 20% 이내)."""
    from w07 import criteria_candidates
    return _DIAG.get("goals", dict(criteria_candidates.DEFAULT_GOALS))


def set_goals(goals: dict) -> None:
    """목표를 바꾸면 지급 기준안·정책 선택 탭이 그 목표의 후보를 쓰도록 저장한 결과를 비움 (목표별 결과는 'crs'에 남겨 되돌아오면 바로)."""
    if goals != current_goals():
        _DIAG["goals"] = dict(goals)
        for k in ("cr", "c", "opts"):
            _DIAG.pop(k, None)


def criteria_result() -> dict:
    """지급 기준 후보 에이전트 결과 (지급 기준안 탭과 정책 선택 탭이 같이 씀) — 지금 경영진 목표 기준. AI 호출이 실패한 결과는 남기지 않음."""
    if "cr" in _DIAG:
        return _DIAG["cr"]
    from w07 import criteria_candidates
    goals = current_goals()
    key = tuple(sorted(goals.items()))
    r = _DIAG.setdefault("crs", {}).get(key)
    if r is None:
        d = diag_result()
        cards = {c["코드"]: c for c in d["out"]["카드"]}
        r = criteria_candidates.run(cards, None, d["panels"], goals or None)
        if "호출 실패" not in (r["제안"].get("note") or ""):
            _DIAG["crs"][key] = r
    if key in _DIAG["crs"]:
        _DIAG["cr"] = r
    _DIAG.pop("opts", None)
    return r


def _cand_label(i: int, name: str, used: set) -> str:
    """'후보2_종합안정형' → '후보2 종합안정형' (첫 낱말이 선택지 key). AI가 붙인 '후보N' 번호는 지급 기준안 탭과 같게 그대로 쓴다
    (12/09 — AI가 후보1·3·5로 이름 붙이면 '후보2 후보3'처럼 겹쳐 보였음). 번호가 없거나 겹치면 순서 번호."""
    m = re.match(r"(후보\d+)[\s_]*(.*)", name.strip())
    if m and m.group(1) not in used:
        head, rest = m.group(1), m.group(2)
    else:
        n = i
        while f"후보{n}" in used:
            n += 1
        head, rest = f"후보{n}", name
    used.add(head)
    rest = rest.replace("_", " ").strip()
    return f"{head} {rest}" if rest else head


def ai_options() -> dict:
    """정책 선택 탭 선택지 = A 현행 + 지급 기준안 탭의 AI 후보 (12/08 사용자).
    후보 Policy는 w07.criteria_candidates.policy_of 그대로. 이익 연동인데 기본율이 고정값으로 나온 후보(할인 반영·총 혜택 기준)는
    같은 기본율이 되는 '할인 전 매출총이익 기준 몫'으로 바꿔 둔다 → 숫자는 같고, What-If·민감도·목표 역산에서 몫을 움직일 수 있음."""
    if "opts" in _DIAG and "cr" in _DIAG:
        return _DIAG["opts"]
    from w07 import criteria_candidates
    r = criteria_result()
    pols, rec, pieces, names = [policy.Policy(current=True, label="A 현행")], None, {"A": []}, {}
    used: set = {"A"}
    for i, c in enumerate(r["제안"]["후보"], 1):
        p = criteria_candidates.policy_of(c, r["입력"])
        if p.base_rate is not None and "이익 연동" in (c.get("조각") or []):
            p = replace(p, share=p.base_rate / p.ch_gpm, base_rate=None)
        p = replace(p, label=_cand_label(i, c.get("이름", "?"), used))
        key = p.label.split()[0]
        pols.append(p)
        names[key] = c.get("이름", "?")
        pieces[key] = list(c.get("조각") or []) + [n for n in criteria_candidates.ALWAYS if n not in (c.get("조각") or [])]
        if c.get("추천") and rec is None:
            rec = key
    rec = rec or pols[1].label.split()[0]
    out = dict(policies=pols, by_key={p.label.split()[0]: p for p in pols}, recommended=rec, pieces=pieces, names=names,
               source=r["제안"].get("source", ""), note=r["제안"].get("note", ""))
    if "cr" in _DIAG:
        _DIAG["opts"] = out
    return out


def rec_policy() -> policy.Policy:
    """AI 추천 후보 — AI에게 묻기의 기준안 (조건을 안 준 칸은 이 안 그대로, 12/09)."""
    o = ai_options()
    return o["by_key"][o["recommended"]]


def criteria_cols(opts: dict | None = None) -> dict:
    """선택지 비교에 덧붙이는 지급 기준안 표의 열 (12/10 — 지급 기준안 '전체 열 보기'를 없애고 여기로 옮김).
    숫자는 후보 에이전트가 이미 계산해 둔 결과(criteria_result()['결과']) 그대로 — 다시 계산하지 않고 모양만 냄. 선택지 key → 글."""
    from w07 import criteria_candidates as cc
    opts = opts or ai_options()
    r = criteria_result()
    rows, goals = r["결과"], r.get("목표")
    by_name = {z["name"]: z for z in rows[1:]}
    zs = {"A": rows[0], **{k: by_name.get(n) for k, n in opts.get("names", {}).items()}}
    out = {}
    for key, z in zs.items():
        if z is None:
            continue
        im, cur = z.get("impact"), z["current"]
        miss = cc.unmet(cc._row_metrics(z), goals) if goals and im and not cur else []
        out[key] = dict(
            equiv_share="—" if z["equiv_share"] is None else pct(z["equiv_share"]),
            total_benefit=pct(z["total_benefit"]), real_cm=pct(z["real_cm"]),
            change="기준" if cur or not im else f"{im['장려금_합계_변화']} · {im['대리점별_중앙_변화']}",
            down20="—" if cur or not im else f"{im['20%넘게_내리는_곳']}곳 / {im['곳']}곳",
            goal="—" if cur or not im else ("못 맞춤: " + ", ".join(miss) if miss else "맞춤"),
            check=", ".join(z.get("주의", []) + z.get("참고", [])) or ("기준" if cur else "문제 없음"))
    return dict(cols=out, goals=", ".join(f"{a} {b}" for a, b in cc.goal_text(goals).items()))


def compare_now(opts: dict | None = None) -> dict:
    """선택지 비교 (현행 + AI 후보)."""
    opts = opts or ai_options()
    return policy.compare_options(opts["policies"], recommended=opts["recommended"])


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
                           screen=Markup(diag_panels_html.embed(_with_relation(d["panels"]), reads=d["reads"])), grades=_grades(d["out"]["등급수"]))


def _with_relation(panels: list) -> list:
    """판 6 핵심에 '같은 대리점 안에서도 장려금이 실적을 따라가지 않음' 두 줄을 덧붙인 사본 (12/10 — 정책 선택 진단 탭의 '관계' 카드를 옮김).
    숫자는 policy.diagnosis()['relation'] 그대로. 화면에서만 붙이므로 저장한 진단 결과·AI 해석·후보 에이전트 입력은 그대로."""
    rel = policy.diagnosis()["relation"]
    cs, lines = rel.get("more_sold_less_paid"), []
    if cs:
        mo = lambda ym: f"{int(ym[5:])}월"
        lines.append(f"같은 대리점 안에서도 장려금이 실적을 따라가지 않음 — 한 대리점은 {mo(cs['month_b'])}에 {mo(cs['month_a'])}보다 더 팔고"
                     f"({man(cs['sales_a'])} → {man(cs['sales_b'])}) 장려금은 {pct(-cs['rebate_change'], 0)} 덜 받음"
                     f"({man(cs['rebate_a'])} → {man(cs['rebate_b'])}).")
    lines.append(f"대리점마다 1~6월 장려율 최고−최저 폭의 중앙 {pct(rel['monthly_spread_median'])}p — 같은 곳도 달마다 장려율이 이만큼 오르내림.")
    out = []
    for p in panels:
        if p.get("번호") == 6:
            p = dict(p, 핵심=list(p["핵심"]) + lines)
        out.append(p)
    return out


@bp.get("/policy/criteria")
def criteria_view():
    """지급 기준안 (12/08): 후보 에이전트(w07.criteria_candidates — 진단 결과를 규칙 조각으로, 계산 도구를 써 가며 조합).
    사용자 12/08: 화면에 카드 코드 대신 질문 글, 기존 안 이야기 없음."""
    r = _gate()
    ctx = dict(top=TOP, subs=SUBS, sub="지급 기준안", stage=STAGE, stages=shell.STAGES, view="policy_criteria", role=r)
    if not policy.available():
        return _T(render_template("policy_criteria.html", missing=True, screen="", **ctx))
    if "g_set" in request.args:                             # 목표 칸을 보낸 경우만 바꿈 (그냥 열면 지금 목표 그대로)
        set_goals(criteria_goals(request.args)[0])
    from markupsafe import Markup
    from w07 import criteria_candidates
    if "c" not in _DIAG or "cr" not in _DIAG:
        _DIAG["c"] = criteria_candidates.screen_html(criteria_result())   # 12/10: 목표 → 추천 카드 → 비교 → 근거 → 다음 단계 (순서는 템플릿)
    cr = {k: Markup(v) for k, v in _DIAG["c"].items()}
    return _T(render_template("policy_criteria.html", missing=False, cr=cr,
                           goal=goals_form(current_goals()), goal_default=goals_form(criteria_candidates.DEFAULT_GOALS), **ctx))


_GOAL_FIELDS = (("g_save", "연절감", lambda v: round(v * 10000), lambda g: f"{g / 10000:g}"),
                ("g_down", "줄어드는곳", lambda v: int(v), lambda g: f"{int(g)}"),
                ("g_cut", "평균감소", lambda v: round(v / 100, 4), lambda g: f"{g * 100:g}"))


def criteria_goals(src) -> tuple[dict, dict]:
    """경영진 목표 입력 (12/09): 연 절감 최소(만 원), 20% 넘게 줄어드는 곳 최대(곳), 대리점 장려금 평균 감소 최대(%, 기본 20). 빈칸은 목표 없음.
    돌려줌: (엔진 단위 목표, 화면에 다시 보일 입력 값)."""
    goals, form = {}, {}
    for name, key, conv, _ in _GOAL_FIELDS:
        raw = str(src.get(name, "")).replace(",", "").strip()
        try:
            v = float(raw)
        except ValueError:
            continue
        if v < 0:
            continue
        goals[key], form[name] = conv(v), raw
    return goals, form


def goals_form(goals: dict) -> dict:
    """엔진 단위 목표 → 입력 칸 값."""
    return {name: back(goals[key]) for name, key, _, back in _GOAL_FIELDS if goals.get(key) is not None}


@bp.get("/policy")
def view():
    r = _gate()
    if not policy.available():
        return _T(render_template("policy.html", top=TOP, subs=SUBS, sub="정책 선택", stage=STAGE, stages=shell.STAGES, view="policy", missing=True, role=r))
    ao = ai_options()
    k = knobs(request.args, ao)
    pol = to_policy(k, ao)
    cmp = compare_now(ao)
    wi = policy.what_if(pol)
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
    # 12/10 '목표 맞추기·만약에' ①~④ (w07.policy — 엔진 계산만, AI 안 씀). ① 목표를 안 넣으면 예시로 연 절감 1억
    lv_metric, lv_target = (gm, _goal_target(gm, gv)) if (gm in dict(GOAL_CHOICES) and gv) else ("annual_saving", 100_000_000)
    whatif4 = dict(lever=policy.lever_compare(lv_target, lv_metric, pol) if lv_target is not None else None,
                   lever_example=not (gm in dict(GOAL_CHOICES) and gv),
                   cost=policy.cost_outlook(pol), even=policy.breakeven_sales(pol), trans=policy.transition_cap(pol))
    memo = _MEMO.get(fsession.get("sid"))
    draft = fsession.get("policy_draft")
    msg = fsession.pop("policy_msg", None)
    opts = [(c["key"], c["label"]) for c in cmp["cards"]] + [("W", f"What-If 값: {pol.label}")]
    base_pol = ao["by_key"][k["base"]]
    side = _side_effects(cmp)
    crx = criteria_cols(ao)
    return _T(render_template(
        "policy.html", top=TOP, subs=SUBS, sub="정책 선택", stage=STAGE, stages=shell.STAGES, view="policy:" + _qs(k), missing=False,
        cmp=cmp, wi=wi, goal=goal, w4=whatif4, goal_metric=gm or "annual_saving", goal_value=gv,
        goal_choices=GOAL_CHOICES, goal_ranges=goal_ranges, goal_hints=GOAL_HINTS, k=k, qs=_qs(k),
        default_k=is_default(k, ao), hold_range=HOLD_RANGE, gpm_range=GPM_RANGE, no_hold=NO_HOLD, base_label=base_pol.label, base_choices=[(p.label.split()[0], p.label) for p in ao["policies"] if not p.current],
        base_pieces=ao["pieces"].get(k["base"], []), fixed_rate=base_pol.base_rate is not None, ai_src=ao["source"], ai_note=ao["note"], knob_def=KNOBS,
        eff=month_effect(pol), memo=memo, asks=_ASK.get(fsession.get("sid"), []), followups=policy_ask.followups, draft=draft, msg=msg, can_confirm=r == EXEC_ROLE, exec_role=EXEC_ROLE,
        options=opts, pct=pct, man=man, side=side, crx=crx,
        charts=dict(curves=wi_curves(k, ao)),
    ))


def _wants_json() -> bool:
    """화면의 fetch 호출이면 JSON으로 칸만 돌려준다. 폼 제출(자바스크립트 없음·테스트)은 예전처럼 다시 그리기."""
    return request.headers.get("X-Requested-With") == "fetch"


@bp.post("/policy/memo")
def memo():
    _gate()
    ao = ai_options()
    k = knobs(request.form, ao)
    pol = to_policy(k, ao)
    res = policy_memo.write(policy.diagnosis(), compare_now(ao), policy.what_if(pol))
    res["basis"] = pol.label
    res["at"] = datetime.now().strftime("%m-%d %H:%M")
    res["qs"] = _qs(k)
    _MEMO[_sid()] = res
    if _wants_json():
        html = _T(render_template("_policy_memo.html", memo=res, qs=_qs(k)))
        return jsonify(ok=True, html=html, check=dict(ok=res["check"]["ok"], checked=res["check"]["checked"],
                                                      unknown=res["check"]["unknown"]), source=res["source"])
    return redirect(f"/policy?{_qs(k)}#memo")


def _confirm_reply(k: dict, kind: str, text: str):
    """확정 결과: fetch면 알림·초안 칸 HTML(JSON), 폼 제출이면 세션에 알림을 남기고 다시 그리기."""
    if _wants_json():
        draft, r = fsession.get("policy_draft"), fsession.get("role")
        ctx = dict(msg=(kind, text), draft=draft, k=k, pct=pct, can_confirm=r == EXEC_ROLE)
        return jsonify(ok=kind == "ok", html=_T(render_template("_policy_draft.html", **ctx)),
                       top=_T(render_template("_policy_draft_top.html", draft=draft)))
    fsession["policy_msg"] = (kind, text)
    return redirect(f"/policy?{_qs(k)}#confirm")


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
    cmp = compare_now()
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
        res = policy_ask.ask(q, last=hist[0] if hist else None, extra={"fraud_signals": _fraud_signals, "compare_options": compare_now,
                                                                     "base_policy": rec_policy})
        res["at"] = datetime.now().strftime("%m-%d %H:%M")
        hist.insert(0, res)
        del hist[ASK_KEEP:]
    if _wants_json():
        return jsonify(ok=True, html=_T(render_template("_policy_ask.html", asks=hist, man=man, pct=pct, followups=policy_ask.followups)))
    return redirect("/policy#ask")
