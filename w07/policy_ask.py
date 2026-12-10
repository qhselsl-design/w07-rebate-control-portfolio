"""경영진 화면 'AI에게 묻기' (12/07, 최소 범위 제한 버전).

흐름: 질문 → ① AI가 부를 도구와 조건을 고름(JSON) → ② 코드가 도구를 실행 → ③ AI가 결과만 보고 답을 씀.
- AI는 숫자를 계산하지 않는다. 숫자는 도구 결과에서만 가져오고, 답 속 숫자는 결과와 자동 대조해 경고만 띄운다.
- 범위 제한(최소): 아래 TOOLS로 답할 수 없는 질문은 '이 앱 자료로는 답할 수 없음'으로 돌려보낸다.
  나머지 제약은 시험해 보며 덧붙인다(사용자 12/07).
- 가짜 모드(config.AI_MODE != 'gemini')·AI 실패: 낱말로 도구를 고르고, 결과를 정해진 문장으로 정리한다.
- AI는 추천만, 결정은 경영진(M1). G-01은 정황이며 소명 필요(M6).
"""
from __future__ import annotations

import contextvars
import json
import re
from dataclasses import replace
from typing import Any, Callable, Optional

from . import ai, config, verify
from . import policy as _policy
from . import policy_memo

ASK_PROMPT_VERSION = "q9-20261209"  # q9: 기본 조건이 C안이 아니라 화면 기준안(AI 추천 후보) · q2: 묻지 않은 내용·주의 문구 줄임, 숫자 반올림 · q5: 금액을 만원·억 글로 넘김 · q6: 칸 이름 한국어·비율 % 글 · q7·q8: 버튼 시험 반영(되풀이 금지, 보류·신호 도구 규칙, 조건 이어받기)
MAX_CALLS = 4

TOOLS = {
    "what_if": "정책 하나의 결과(반기·연). 조건: share_pct(장려금 몫 %, 기본 {share}), hold_days(연체 보류 기준 일, 기본 {hold}), "
               "bonus_pct(성장 가산율 %, 기본 {bonus}), response_pct(장려율 1%p당 실적 반응 %, 가정값, 기본 {resp}), ch_gpm_pct(채널 이익률 %, 기본 {gpm}). "
               "조건을 안 준 칸은 기준안({label}) 그대로",
    "compare_options": "정책 선택 화면의 선택지(현행과 지급 기준안 탭의 AI 후보) 비교, 추천 표시 포함. 조건 없음",
    "goal_seek": "목표를 맞추는 장려금 몫 역산. 조건: metric(annual_saving 연 절감 원 / annual_profit 연 회사 이익 원 / "
                 "company_share 회사 몫 0~1 / avg_rate 평균 장려율 0~1), target(목표 값). 다른 조건은 what_if와 같음",
    "sensitivity": "변수별 연 회사 이익 변화 폭(민감도). 조건: what_if와 같음(기준안)",
    "diagnosis": "지금 문제 진단: 장려금÷매출총이익, 원가 전망, 성장 vs 시장, 장려율과 실적 관계, G-01 비교, 90일 초과 연체 집중. 조건 없음",
    "hold_rule": "6월분에 연체 보류를 적용한 결과(보류 금액·곳 수·보류 대리점). 조건: hold_days, share_pct",
    "fraud_signals": "부정 진단 신호표(식별정보 일치·장려율 이탈·한도 근접·대납 입금, 대리점별). 조건: month(2026-04~2026-12, "
                     "7~12월은 가정 데이터, 기본 2026-06)",
}

SYSTEM = """당신은 화장품 제조사 Corevia의 대리점 판매장려금 정책을 경영진에게 설명하는 보조자입니다. 쉬운 한국어 합쇼체로 짧게 씁니다.
당신이 쓸 수 있는 자료는 이 앱의 계산 도구 결과뿐입니다."""

PLAN_RULES = """할 일: 질문에 답하려면 어떤 도구를 어떤 조건으로 불러야 하는지 고릅니다. 직접 계산하지 않습니다.
- 도구로 답할 수 없는 질문(이 앱 자료 밖, 일반 상식, 다른 회사, 법률 판단)이면 in_scope=false, calls는 빈 목록, out_reason에 한 줄 이유.
- 도구는 최대 4번. 두 안을 비교하려면 what_if를 조건만 바꿔 여러 번 부릅니다.
- 퍼센트 조건은 % 숫자 그대로(55.7%면 55.7). goal_seek의 target은 원 단위(1억 = 100000000) 또는 0~1 비율.
- '그럼 60%는?'처럼 앞 질문을 잇는 질문이면 '직전 질문'의 조건을 이어받습니다.
- 연체 보류 기준(일)을 묻는 질문은 hold_rule을 부릅니다(직전 장려금 몫이 있으면 share_pct도 넘김). 장려금 몫만 묻는 질문은 what_if. 화면에서는 장려금 몫을 '매출총이익 배분율'(또는 '배분율')이라고 부르니 같은 말로 알아듣습니다(share_pct).
- '진단'·'문제'를 묻는 질문은 diagnosis, '의심 신호'를 묻는 질문은 fraud_signals(질문에 나온 달, 없으면 2026-06).
도구 목록:
"""

ANSWER_RULES = """할 일: '도구 결과'만 보고 질문에 답합니다.
1) 숫자는 도구 결과에 있는 값만 씁니다. 새로 더하거나 빼거나 나눠 만든 숫자는 쓰지 않습니다. 비율은 % 소수 한두 자리(0.507은 50.7%), 금액은 '43,260만원' 또는 '4.33억원'처럼 한 단위로 반올림해 씁니다('4억 3,260만원', '99,999,979원'처럼 쓰지 않음).
2) answer: 1~4줄. 첫 줄에 질문에 대한 답, 이어서 그 답의 근거만 씁니다. 질문이 묻지 않은 다른 지표·다른 대리점·다른 주제는 여기에 쓰지 않습니다.
   도구 결과의 칸 이름('낮은 값일 때 연 이익 변화' 등)을 그대로 옮기지 말고 경영진이 읽는 문장으로 풀어 씁니다. 여러 행이 있으면 질문에 중요한 상위 2~3개만 씁니다.
   선택지 비교 질문이면 안마다 같은 지표(연 절감액, 평균 장려율)를 같은 순서로 씁니다.
   같은 숫자나 같은 내용을 두 줄에 되풀이하지 않습니다. 도구 결과의 '설명' 문장을 그대로 옮겨 적지 않습니다.
   insight(함께 볼 점): 질문은 안 했지만 경영진의 결정을 바꿀 만한 사실이 도구 결과에 있으면 1줄만 씁니다(예: 이 안이면 대리점 모두 장려금이 줄어듦). 없으면 빈 목록. 같은 숫자 규칙을 지킵니다.
3) 주의 문구는 답에 그 내용이 직접 나올 때만 한 번 씁니다: 실적 반응률을 0이 아닌 값으로 썼으면 '가정값', 보류 금액을 말했으면 '보류는 지급 시점 이동', 7~12월 신호를 말했으면 '가정 데이터', G-01의 장려율이나 의심 신호 대리점을 말했으면 '정황이며 부정 판단 아님, 소명 필요'(보류 대상으로만 나오면 붙이지 않음). 그 밖에는 주의 문구를 붙이지 않습니다.
4) 인사말·맺음말 없이 바로 답합니다. 결정은 경영진이 합니다. G-01을 부정이라고 단정하지 않습니다."""

_ARGS = {"type": "object", "properties": {
    "share_pct": {"type": "number"}, "hold_days": {"type": "integer"}, "bonus_pct": {"type": "number"},
    "response_pct": {"type": "number"}, "ch_gpm_pct": {"type": "number"},
    "metric": {"type": "string", "enum": list(_policy.GOAL_METRICS)}, "target": {"type": "number"},
    "month": {"type": "string"}}}
PLAN_SCHEMA = {"type": "object", "properties": {
    "in_scope": {"type": "boolean"}, "out_reason": {"type": "string"},
    "calls": {"type": "array", "items": {"type": "object", "properties": {
        "tool": {"type": "string", "enum": list(TOOLS)}, "args": _ARGS}, "required": ["tool"]}}},
    "required": ["in_scope", "calls"]}
ANSWER_SCHEMA = {"type": "object", "properties": {"answer": {"type": "array", "items": {"type": "string"}},
                                                  "insight": {"type": "array", "items": {"type": "string"}}},
                 "required": ["answer", "insight"]}

OUT_OF_SCOPE = "이 앱의 자료(장려금 정책 계산·진단·연체 보류·부정 진단 신호)로는 답할 수 없는 질문입니다."


# ---------------------------------------------------------------- 도구 실행

def _clip(v: Any, lo: float, hi: float, d: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return d
    return min(max(x, lo), hi)


# 도구 조건을 안 준 칸의 기준안. 화면이 extra["base_policy"]로 AI 추천 후보를 넘긴다 (12/09 — 전에는 늘 C안 55.7%·보류 30일).
_BASE: contextvars.ContextVar = contextvars.ContextVar("policy_ask_base", default=None)


def _base() -> _policy.Policy:
    return _BASE.get() or _policy.Policy()


def _defaults(base: Optional[_policy.Policy] = None) -> dict:
    """기준안의 조건 값 (% 숫자). 정률 기준안(몫 없음)은 share_pct 없음."""
    b = base or _base()
    return {"share_pct": None if b.base_rate is not None else round(b.share * 100, 2), "hold_days": b.hold_days,
            "bonus_pct": round(b.bonus_rate * 100, 2), "response_pct": round(b.response * 100, 2), "ch_gpm_pct": round(b.ch_gpm * 100, 2)}


def tools_text() -> str:
    d, b = _defaults(), _base()
    fill = dict(share=d["share_pct"] if d["share_pct"] is not None else f"없음 — 매출 정률 {b.base_rate * 100:.2f}%",
                hold="보류 없음" if b.hold_days >= 10 ** 6 else d["hold_days"], bonus=f"{d['bonus_pct']:g}", resp=f"{d['response_pct']:g}",
                gpm=f"{d['ch_gpm_pct']:g}", label=b.label)
    return "\n".join(f"- {k}: {v.format(**fill) if k == 'what_if' else v}" for k, v in TOOLS.items())


def _pol(a: dict) -> _policy.Policy:
    base = _base()
    share = _clip(a.get("share_pct"), 0, 100, None)
    pol = replace(base, hold_days=int(_clip(a.get("hold_days"), 0, 365, base.hold_days)),
                  bonus_rate=round(_clip(a.get("bonus_pct"), 0, 50, base.bonus_rate * 100) / 100, 6),
                  response=round(_clip(a.get("response_pct"), 0, 50, base.response * 100) / 100, 6),
                  ch_gpm=round(_clip(a.get("ch_gpm_pct"), 10, 30, base.ch_gpm * 100) / 100, 6))
    if share is None:
        return pol
    pol = replace(pol, share=round(share / 100, 6), base_rate=None)   # 몫을 주면 이익 연동 (정률 기준안도)
    if base.label.startswith("C "):
        return replace(pol, label=f"이익 연동 {share:g}%")
    return replace(pol, label=f"{base.label} · 몫 {share:g}%")


_WI_KEYS = ("label", "base_rate", "avg_rate", "rebate_to_gp", "company_share", "annual_rebate", "annual_profit",
            "annual_saving", "g01_pay", "june_before", "hold", "hold_count", "june_after", "bonus", "assumption")
_CARD_KEYS = ("label", "key", "avg_rate", "rebate_to_gp", "annual_rebate", "annual_saving", "half_profit_left",
              "agencies_decreased", "note")
# 비교 카드는 안마다 같은 지표만 (12/07 버튼 시험: G-01 장려율·평균 변화율·6월분 보류를 안마다 다르게 골라 써서 답이 들쭉날쭉)


def _wi(pol: _policy.Policy) -> dict:
    """what_if 결과. 질문이 건드리지 않은 칸은 뺀다 (12/07 버튼 시험: '몫 50%면?'에 보류 금액·'반응 0은 가정값'을 덧붙임).
    - 보류 칸: 보류 기준을 기본(30일)에서 바꿨을 때만. 실적 반응: 0이 아닐 때만(가정값 문구 포함)."""
    return _pick(_policy.what_if(pol), pol)


def _pick(w: dict, pol: _policy.Policy) -> dict:
    base = _base()
    skip = {"g01_pay", "bonus"}  # 몫 질문에 G-01 금액·성장 가산(48만원)을 덧붙여서 뺌 (G-01은 진단·비교에서 다룸)
    if pol.hold_days == base.hold_days:
        skip |= {"june_before", "hold", "hold_count", "june_after"}
    if not pol.response:
        skip.add("assumption")
    out = {k: w[k] for k in _WI_KEYS if k not in skip}
    out["조건"] = {k: getattr(pol, k) for k in ("share", "hold_days", "bonus_rate", "response", "ch_gpm")
                 if not (k == "response" and not pol.response)}
    return out


def run_tool(name: str, args: Optional[dict], extra: Optional[dict] = None) -> dict:
    """도구 하나 실행. 결과는 AI에 넘길 작은 dict (대리점별 긴 목록은 뺌)."""
    a = args or {}
    if name == "what_if":
        return _wi(_pol(a))
    if name == "compare_options":  # 화면이 선택지(현행 + AI 후보)를 넘기면 그것으로 (12/08)
        cmp = extra["compare_options"]() if extra and "compare_options" in extra else _policy.compare_options()
        return {"추천": cmp["recommended"], "기간": cmp["period"],
                "카드": [{k: c.get(k) for k in _CARD_KEYS} for c in cmp["cards"]]}
    if name == "goal_seek":
        metric = a.get("metric") if a.get("metric") in _policy.GOAL_METRICS else "annual_saving"
        try:
            target = float(a.get("target"))
        except (TypeError, ValueError):
            return {"오류": "target(목표 값)이 필요합니다"}
        bp = replace(_pol(a), base_rate=None)   # 몫을 찾으니 이익 연동으로 (정률 기준안도)
        g = _policy.goal_seek(target, var="share", metric=metric, base=bp, lo=0.0, hi=1.0)
        out = {"목표": g["metric_label"], "target": target, "found": g["found"]}
        if g["found"]:
            out["장려금_몫"] = g["value"]
            out["결과"] = {k: v for k, v in _pick(g["result"], replace(bp, share=g["value"])).items() if k != "조건"}
            b = _base()   # 역산 기준안 이름(55.7%)이 그대로 남지 않게
            out["결과"]["label"] = (f"이익 연동 {g['value'] * 100:.1f}%" if b.label.startswith("C ")
                                   else f"{b.label} · 몫 {g['value'] * 100:.1f}%")
        else:
            out["message"] = g["message"]
        return out
    if name == "sensitivity":
        s = _policy.sensitivity(_pol(a))
        return {"기준안 연 회사 이익": s["base_annual_profit"], "note": s["note"],
                "행": [{"rank": r["rank"], "변수(낮은 값 ↔ 높은 값)": r["label"]} | {k: r[k] for k in ("delta_lo", "delta_hi", "swing")}
                   for r in s["rows"]]}
    if name == "diagnosis":
        d = _policy.diagnosis()
        cmp = _policy.compare_options()
        return policy_memo.facts(d, cmp, _policy.what_if())["진단"]
    if name == "hold_rule":
        h = _policy.hold_rule(policy=_pol(a))
        return {k: h[k] for k in ("month", "asof", "hold_days", "amount_before", "hold_total", "amount_after",
                                  "held_agencies")} | {
            "보류_상위": [{k: u[k] for k in ("unit", "members", "max_overdue_days", "hold", "reason")}
                       for u in h["units"] if u["held"]][:10]}
    if name == "fraud_signals" and extra and "fraud_signals" in extra:
        return extra["fraud_signals"](str(a.get("month") or "2026-06"))
    return {"오류": f"없는 도구: {name}"}


# ---------------------------------------------------------------- 가짜 모드: 낱말로 도구 고르기

_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_DAYS = re.compile(r"(\d+)\s*일")
_MONEY = re.compile(r"(\d+(?:\.\d+)?)\s*(억|천만|만)")


def fake_plan(q: str, last: Optional[dict] = None) -> dict:
    p, dd, mm = _PCT.findall(q), _DAYS.findall(q), _MONEY.findall(q)
    args: dict = {k: v for k, v in ((last or {}).get("args") or {}).items() if k in ("share_pct", "hold_days", "bonus_pct", "response_pct", "ch_gpm_pct")}
    if p:
        args["share_pct"] = float(p[0])
    if dd:
        args["hold_days"] = int(dd[0])
    if mm and any(w in q for w in ("절감", "아끼", "줄이")):
        v, u = mm[0]
        args.update(metric="annual_saving", target=float(v) * {"억": 1e8, "천만": 1e7, "만": 1e4}[u])
        return {"in_scope": True, "calls": [{"tool": "goal_seek", "args": args}]}
    if any(w in q for w in ("신호", "의심", "쪼개", "대납")):
        m = re.search(r"(\d{1,2})\s*월", q)
        return {"in_scope": True, "calls": [{"tool": "fraud_signals", "args": {"month": f"2026-{int(m.group(1)):02d}" if m else "2026-06"}}]}
    if dd or "보류" in q or "연체" in q:
        return {"in_scope": True, "calls": [{"tool": "hold_rule", "args": args}]}
    if "민감" in q:
        return {"in_scope": True, "calls": [{"tool": "sensitivity", "args": args}]}
    if p or "몫" in q or "배분율" in q or (last and q.strip().startswith("그럼")):
        return {"in_scope": True, "calls": [{"tool": "what_if", "args": args}]}
    if any(w in q for w in ("비교", "선택지", "추천", "어떤 안", "무슨 안")):
        return {"in_scope": True, "calls": [{"tool": "compare_options", "args": {}}]}
    if any(w in q for w in ("진단", "문제", "G-01", "G‑01", "원가", "매출총이익", "성장")):
        return {"in_scope": True, "calls": [{"tool": "diagnosis", "args": {}}]}
    return {"in_scope": False, "calls": [], "out_reason": "가짜 모드는 정해진 질문 유형(몫 %, 보류 일, 절감 목표, 비교, 민감도, 진단, 부정 신호)만 알아듣습니다"}


# ---------------------------------------------------------------- 정해진 문장 (가짜 모드·AI 실패)

pct, man = policy_memo.pct, policy_memo.man


def fake_answer(results: list[dict]) -> list[str]:
    lines: list[str] = []
    for r in results:
        t, x = r["tool"], r["result"]
        if "오류" in x:
            lines.append(f"{t}: {x['오류']}")
        elif t == "what_if":
            lines.append(f"{x['label']}: 평균 장려율 {pct(x['avg_rate'], 2)}, 장려금÷매출총이익 {pct(x['rebate_to_gp'])}, "
                         f"연 절감 {man(x['annual_saving'])}."
                         + (f" 6월분 보류 {x['hold_count']}곳({man(x['hold'])}), 보류는 지급 시점 이동." if "hold" in x else "")
                         + (f" {x['assumption']}." if "assumption" in x else ""))
        elif t == "compare_options":
            for c in x["카드"]:
                lines.append(f"{c['label']}: 평균 장려율 {pct(c['avg_rate'], 2)}, 연 절감 {man(c['annual_saving'])}"
                             + (" ← 추천" if c["key"] == x["추천"] else ""))
        elif t == "goal_seek":
            if x["found"]:
                lines.append(f"{x['목표']} {man(x['target']) if x['target'] > 1 else pct(x['target'])}을 맞추려면 장려금 몫 "
                             f"{pct(x['장려금_몫'])}입니다. 이때 평균 장려율 {pct(x['결과']['avg_rate'], 2)}, 연 절감 {man(x['결과']['annual_saving'])}.")
            else:
                lines.append(x["message"])
        elif t == "sensitivity":
            top = x["행"][:3]
            lines.append("연 회사 이익을 가장 크게 흔드는 변수: " + ", ".join(
                f"{y['변수(낮은 값 ↔ 높은 값)']}(폭 {man(y['swing'])})" for y in top) + ". " + x["note"])
        elif t == "diagnosis":
            lines.append(f"장려금이 매출총이익의 {pct(x['장려금÷매출총이익_지금'])}를 가져가고, 전망은 {pct(x['장려금÷매출총이익_전망'])}입니다.")
            lines.append(f"G-01 반기 장려율 {pct(x['G01_반기장려율'])}, 평균보다 {man(x['G01_평균대비_더받은금액'])} 더 받음 — 정황이며 소명 필요.")
        elif t == "hold_rule":
            lines.append(f"보류 기준 {x['hold_days']}일: 6월분 {x['held_agencies']}곳 {man(x['hold_total'])} 보류"
                         f"(지급 {man(x['amount_before'])} → {man(x['amount_after'])}). 보류는 지급 시점 이동(완납 시 다음 정산 지급)이며 절감이 아닙니다.")
        elif t == "fraud_signals":
            rows = x.get("rows", [])
            two = [y for y in rows if y["n"] >= 2]
            lines.append(f"{x['test']} 신호 2개 이상 겹친 곳 {len(two)}곳: " + (", ".join(f"{y['id']}({y['n']}개)" for y in two) or "없음")
                         + (" — 가정 데이터" if x.get("gasang") else "") + ". 정황이며 소명 필요.")
    return lines or ["결과가 없습니다."]


# ---------------------------------------------------------------- 숫자 표기 정리 (코드 규칙)

_FILLER = re.compile(r"(보고드립니다|말씀드리겠습니다|안녕하십니까|알려드리겠습니다)[.。]?$")
_CALL = re.compile(r"^(Corevia\s*)?경영진(님[,，]?|께[,，]|[,，])\s*")  # 부름말만 ('경영진이 결정'은 그대로)


def _two_list(sig: dict) -> list[dict]:
    return [r for r in sig.get("rows", []) if r.get("n", 0) >= 2]


def _check_names(lines: list[str], calls: list[dict]) -> list[str]:
    """의심 신호 답에 신호 2개 이상 대리점이 모두 정확히 나왔는지 코드가 확인한다 (12/07: AI가 '태평상사39'를 '태평상사4종'으로 씀).
    하나라도 빠지거나 틀리면 첫 줄을 코드가 만든 목록으로 바꾼다."""
    for c in calls:
        if c.get("tool") != "fraud_signals" or not (c.get("result") or {}).get("rows"):
            continue
        two = _two_list(c["result"])
        text = " ".join(lines)
        if not all(r["id"] in text or r["name"] in text for r in two):
            m = int(str(c["result"].get("test", "2026-06"))[5:7])
            head = f"{m}월 의심 신호가 2개 이상 겹친 곳은 {len(two)}곳입니다: " + (
                ", ".join(f"{r['name']}({r['id']}, 신호 {r['n']}개)" for r in two) or "없음") + "."
            lines = [head]
    return lines


def _caveats(lines: list[str], calls: list[dict]) -> list[str]:
    """꼭 붙어야 할 주의 문구를 코드가 확인해 빠졌으면 덧붙인다 (12/07 버튼 시험: 지시해도 의심 신호 답에 '소명 필요'를 빠뜨림).
    M6(정황은 부정 판단 아님)·보류는 절감 아님·가정 데이터 표시는 AI에 맡기지 않는다."""
    text = " ".join(lines)
    out = list(lines)
    tools = {c.get("tool"): c.get("result") or {} for c in calls}
    sig = tools.get("fraud_signals")
    if sig and sig.get("rows"):
        if sig.get("gasang") and "가정" not in text:
            out.append(f"{int(str(sig.get('test', '2026-07'))[5:7])}월 자료는 가정 데이터입니다.")
        if "소명" not in text:
            out.append("신호는 정황이며 부정 판단이 아닙니다. 대리점 소명을 받아 확인해야 합니다.")
    if "hold_rule" in tools and "지급 시점" not in text:
        out.append("보류는 지급 시점 이동이며 절감이 아닙니다.")
    return out


def _clean(lines: list[str]) -> list[str]:
    """답 줄 다듬기 (코드 규칙, 저장한 답을 꺼낼 때도 적용): '…보고드립니다' 머리말 줄 빼기, '경영진님,' 부름말 빼기, 숫자 표기 정리."""
    out = [x for x in lines if not _FILLER.search(x)] or lines
    return [tidy(_CALL.sub("", x)) for x in out]
_LONG = re.compile(r"(?<![\d,.])(\d+\.\d{3,})(\s*%p?)?")


def tidy(text: str) -> str:
    """AI 답의 숫자 표기를 고친다 (12/07). 소수 3자리 넘는 수: '%'가 붙었으면 소수 2자리, 0~1 사이면 %로(0.507045 → 50.7%),
    그 밖은 소수 2자리. 금액은 policy_memo.one_unit(섞어 쓴 금액·원 단위 큰 금액·소수 만원 → 한 단위)."""
    def fix(m: re.Match) -> str:
        x, unit = float(m.group(1)), m.group(2)
        if "상관" in m.string[max(0, m.start() - 15):m.start()]:  # 상관계수(−0.003)는 %로 바꾸지 않음 (12/07: '-0.3%'로 바뀌던 버그)
            return f"{x:.3f}"
        if unit:
            return f"{x:.2f}".rstrip("0").rstrip(".") + unit
        if 0 < x < 1:
            return pct(x)
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return policy_memo.one_unit(_LONG.sub(fix, text))


# AI에 넘길 칸 이름 (영어 약어를 AI가 멋대로 옮기지 않게, 12/07). 비율(0~1) 칸은 '50.7%' 글로 바꾼다.
KEY_KO = {
    "label": "안", "key": "기호", "base_rate": "기본 장려율", "avg_rate": "평균 장려율", "rebate_to_gp": "장려금÷매출총이익",
    "company_share": "회사 몫(매출총이익 중)", "annual_rebate": "연 장려금", "annual_profit": "연 회사 이익",
    "annual_saving": "연 절감액(현행 대비)", "g01_pay": "G-01 반기 장려금", "june_before": "6월분 지급 예정(보류 전)",
    "hold": "6월분 보류 금액", "hold_count": "6월분 보류 곳 수", "june_after": "6월분 지급(보류 후)", "bonus": "성장 가산 금액(반기)",
    "assumption": "가정", "half_profit_left": "반기 회사에 남는 매출총이익", "g01_half": "G-01 반기 장려금",
    "g01_rate": "G-01 반기 장려율", "agency_avg_change": "대리점 평균 장려금 변화율", "agencies_decreased": "장려금이 줄어드는 대리점 수",
    "breakeven_sales_change": "손익분기 매출 변화율", "june_hold": "6월분 보류 금액", "june_hold_count": "6월분 보류 곳 수", "note": "설명",
    "month": "대상 달", "asof": "연체 기준일", "hold_days": "보류 기준(연체 일)", "amount_before": "6월분 지급 예정(보류 전)",
    "hold_total": "6월분 보류 금액", "amount_after": "6월분 지급(보류 후)", "held_agencies": "보류 대리점 수", "held_units": "보류 단위 수",
    "unit": "대리점(묶음)", "members": "구성 대리점", "max_overdue_days": "최장 연체 일", "reason": "보류 이유",
    "rank": "순위", "행": "변수별 결과(변동 폭 큰 순)", "delta_lo": "낮은 값일 때 연 이익 변화", "delta_hi": "높은 값일 때 연 이익 변화", "swing": "변동 폭",
    "target": "목표 값", "found": "찾음", "message": "설명",
    "share": "장려금 몫", "test": "검증 달", "train": "기준선 학습 기간", "gasang": "가정 데이터 여부", "id": "대리점",
    "name": "대리점명", "n": "신호 수", "rows": "신호 있는 대리점", "bonus_rate": "성장 가산율", "response": "실적 반응률(1%p당)", "ch_gpm": "채널 이익률",
}
_RATIO = {"base_rate", "avg_rate", "rebate_to_gp", "company_share", "g01_rate", "agency_avg_change", "breakeven_sales_change",
          "share", "bonus_rate", "response", "ch_gpm", "장려금_몫"}

_RATIO_WORDS = ("비중", "률", "율", "성장", "÷", "변화")  # 진단 칸(한국어 이름) 중 비율 — 상관계수는 제외


def for_ai(obj: Any, key: str = "") -> Any:
    """AI에 넘길 도구 결과 (12/07): 칸 이름은 한국어로, 1만 이상 금액(원)은 '3,597만원'·'1.05억원' 글로, 비율(0~1)은 '50.7%' 글로.
    AI가 원 단위 긴 숫자를 직접 만원·억으로 바꾸다 자릿수를 틀리는 일(35,970,656원 → '3.6억')을 막는다.
    숫자 대조는 원래 결과(원 단위)로 한다."""
    if isinstance(obj, bool) or obj is None:
        return obj
    if isinstance(obj, (int, float)) and (key in _RATIO or (
            isinstance(obj, float) and abs(obj) < 1 and "상관" not in key and any(w in key for w in _RATIO_WORDS))):
        return pct(obj, 2) if abs(obj) < 0.1 else pct(obj)
    if isinstance(obj, (int, float)) and abs(obj) >= 1e4:
        return ("−" if obj < 0 else "") + policy_memo.man(abs(obj))
    if isinstance(obj, dict):
        return {KEY_KO.get(k, k): for_ai(v, k) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [for_ai(v, key) for v in obj]
    return obj


# ---------------------------------------------------------------- 실행

def _gem(system: str, payload: dict, schema: dict) -> dict:
    return ai._call(system, json.dumps(payload, ensure_ascii=False, default=str), schema)


def cache_key(q: str, last: Optional[dict], options: Optional[list] = None, base: Optional[dict] = None) -> str:
    """저장한 답의 열쇠: 질문 글 + 직전 질문(글·도구·조건) + 지시문 판 + 모델. 계산 데이터는 원본 고정이라 넣지 않는다.
    options = 화면 선택지(라벨·추천). 12/08부터 선택지가 AI 후보라 바뀔 수 있어 열쇠에 넣는다 (옛 A~D 답이 나오지 않게)."""
    prev = None
    if last:
        prev = {"질문": last.get("question"), "도구": [(c.get("tool"), c.get("args")) for c in last.get("calls") or []]}
    facts = {"질문": " ".join(q.split()), "직전": prev, "_prompt": ASK_PROMPT_VERSION}
    if options is not None:
        facts["_선택지"] = options
    if base is not None:
        facts["_기준안"] = base
    return verify.cache_key("정책 질문", facts, f"Gemini {config.GEMINI_MODEL}")


def ask(question: str, last: Optional[dict] = None, extra: Optional[dict[str, Callable]] = None) -> dict:
    """질문 하나 (gemini 모드면 저장한 답 먼저). 같은 질문·같은 직전 질문이면 AI를 부르지 않고 저장한 답을 쓴다.
    발표 직전에 시연 질문을 한 번 돌려 두면 발표 중 호출 0번. 저장은 AI가 도구 선택·답 쓰기를 모두 해내고 숫자 대조를 통과한 답만.
    지시문을 고치면 ASK_PROMPT_VERSION을 올려 예전 답을 버린다."""
    tok = _BASE.set(extra["base_policy"]() if extra and "base_policy" in extra else None)
    try:
        return _ask(question, last, extra)
    finally:
        _BASE.reset(tok)


def _ask(question: str, last: Optional[dict], extra: Optional[dict[str, Callable]]) -> dict:
    if config.AI_MODE != "gemini":
        return _ask_live(question, last, extra)
    q = question.strip()[:500]
    opts = None
    if extra and "compare_options" in extra:
        cmp = extra["compare_options"]()
        opts = [[c["label"] for c in cmp["cards"]], cmp["recommended"]]
    base = _BASE.get().as_dict() if _BASE.get() is not None else None
    path = config.AI_CACHE_DIR / f"{cache_key(q, last, opts, base)}.json"
    if path.exists():
        try:
            res = json.loads(path.read_text(encoding="utf-8"))["answer"]
            return dict(res, answer=_caveats(_check_names(_clean(res["answer"]), res.get("calls") or []), res.get("calls") or []), source="Gemini(저장한 답)", note="")
        except (ValueError, KeyError):
            pass
    res = _ask_live(question, last, extra)
    if res["source"] == "Gemini" and res["check"]["ok"]:  # 숫자 대조 경고가 있는 답은 저장하지 않음 (다음에 다시 물음)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "정책 질문", "model": res.get("model"), "prompt": ASK_PROMPT_VERSION,
                                    "answer": res}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return res


def _last_call(last: Optional[dict]) -> Optional[dict]:
    """직전 질문의 마지막 도구·조건. 목표 역산이었으면 찾은 장려금 몫을 share_pct로 넣는다
    (12/07 버튼 시험: '연 1억 아끼려면?' 다음 '보류 90일이면?'이 50.7%가 아닌 기본 55.7%로 계산됨)."""
    if not (last or {}).get("calls"):
        return None
    c = last["calls"][-1]
    args = {k: v for k, v in (c.get("args") or {}).items() if k not in ("metric", "target")}
    r = c.get("result") or {}
    if c.get("tool") == "goal_seek" and r.get("found"):
        args["share_pct"] = round(r["장려금_몫"] * 100, 2)
    return {"tool": c.get("tool"), "args": args}


_POLICY_ARGS = ("share_pct", "hold_days", "bonus_pct", "response_pct", "ch_gpm_pct")
_TOOL_ARGS = {"what_if": _POLICY_ARGS, "sensitivity": _POLICY_ARGS, "hold_rule": ("share_pct", "hold_days"),
              "goal_seek": _POLICY_ARGS + ("metric", "target"), "fraud_signals": ("month",)}


def _tidy_args(tool: str, args: Optional[dict], last_call: Optional[dict], q: str = "") -> dict:
    """도구 조건 정리 (12/07 버튼 시험): 그 도구가 안 쓰는 조건은 버리고, 정책 조건이 빠졌으면 직전 질문 조건을 이어받는다.
    AI가 '그럼 50%는?' 다음 '보류 90일이면?'에서 몫 50%를 빠뜨려 기본 55.7%로 계산하던 일을 막는다. 기본값과 같은 조건은 지운다."""
    keep = _TOOL_ARGS.get(tool, ())
    base = {k: v for k, v in _defaults().items() if v is not None}   # 화면 기준안 (12/09)
    def strip(d: dict) -> dict:
        return {k: v for k, v in d.items() if k in keep and v is not None
                and not (k in base and _clip(v, -1e9, 1e9, -1) == base[k] and f"{float(v):g}" not in q)}
    out = strip(args or {})  # AI가 기본값을 채워 넣은 조건은 '안 바꿈'으로 본다
    if tool in ("what_if", "sensitivity", "hold_rule", "goal_seek"):
        for k, v in strip((last_call or {}).get("args") or {}).items():
            if k in _POLICY_ARGS:
                out.setdefault(k, v)
    return out


def _ask_live(question: str, last: Optional[dict] = None, extra: Optional[dict[str, Callable]] = None) -> dict:
    """질문 하나. 결과: question, in_scope, answer(줄들), insight(함께 볼 점, 0~1줄), calls(도구·조건·결과), check(숫자 대조), source, note.
    last = 직전 질문 결과(이어지는 질문용). extra = 화면 쪽에서 넘기는 추가 도구(fraud_signals)."""
    q = question.strip()[:500]
    last_call = _last_call(last)
    gem = config.AI_MODE == "gemini"
    source, note, plan = "", "", None
    if q in BUTTONS:  # 버튼 질문은 문구가 정해져 있어 도구·조건을 코드가 고른다 (AI 호출 1번, 고르기 실수 없음)
        plan, source = fake_plan(q, last_call), ("Gemini" if gem else "가짜 AI(정해진 유형)")
    elif gem:
        try:
            plan = _gem(SYSTEM + "\n\n" + PLAN_RULES + tools_text(),
                        {"질문": q, "직전 질문": {"질문": last.get("question"), "조건": last_call} if last else None},
                        PLAN_SCHEMA)
            source = "Gemini"
        except Exception as e:  # noqa: BLE001
            note = f"AI 호출 실패({type(e).__name__}) → 정해진 유형으로 대신"
    if not isinstance(plan, dict) or "calls" not in plan:
        plan, source = fake_plan(q, last_call), "가짜 AI(정해진 유형)"
    if not plan.get("in_scope") or not plan.get("calls"):
        return dict(question=q, in_scope=False, answer=[OUT_OF_SCOPE] + ([plan["out_reason"]] if plan.get("out_reason") else []),
                    calls=[], check=dict(checked=0, unknown=[], ok=True), source=source, note=note)
    calls = []
    for c in plan["calls"][:MAX_CALLS]:
        c = dict(c, args=_tidy_args(c.get("tool", ""), c.get("args"), last_call, q))
        try:
            res = run_tool(c.get("tool", ""), c.get("args"), extra)
        except Exception as e:  # noqa: BLE001
            res = {"오류": f"{type(e).__name__}: {e}"}
        calls.append(dict(tool=c.get("tool", ""), args=c.get("args") or {}, result=res))
    answer, insight = None, []
    if gem and source == "Gemini":
        try:
            got = _gem(SYSTEM + "\n\n" + ANSWER_RULES, {"질문": q, "도구 결과": [dict(c, result=for_ai(c["result"])) for c in calls]}, ANSWER_SCHEMA)
            answer = [str(x).strip() for x in (got.get("answer") or []) if str(x).strip()] or None
            insight = [str(x).strip() for x in (got.get("insight") or []) if str(x).strip()][:1]
        except Exception as e:  # noqa: BLE001
            note = f"AI 답 쓰기 실패({type(e).__name__}) → 정해진 문장으로 대신"
    if answer is None:
        answer = fake_answer(calls)
        if source == "Gemini":
            source = "Gemini(도구 선택) + 정해진 문장"
    answer = _caveats(_check_names(_clean(answer), calls), calls)
    insight = [tidy(x) for x in insight]
    check = policy_memo.check_numbers({"diagnosis": answer + insight}, [c["result"] for c in calls] + [c["args"] for c in calls]
                                  + [{k: v / 100 for k, v in c["args"].items() if k.endswith("_pct") and isinstance(v, (int, float))}
                                     for c in calls])  # '몫 50%' 같은 조건(% 숫자)도 대조 대상
    return dict(question=q, in_scope=True, answer=answer, insight=insight, calls=calls, check=check, source=source, note=note,
                model=f"Gemini {config.GEMINI_MODEL}" if gem else ai.MODEL_FAKE, prompt=ASK_PROMPT_VERSION)


# ---------------------------------------------------------------- 다음 질문 버튼 (바로가기, 12/07)

START = ["장려금 몫을 60%로 하면?", "연 1억 아끼려면 몫이 몇 %?", "선택지 중에 뭐가 제일 많이 아끼지?", "6월 의심 신호 겹친 곳은?"]


BUTTONS = set(START) | {"그럼 50%는?", "그럼 60%는?", "보류 기준을 90일로 하면?", "보류 기준을 0일로 하면?", "선택지 전체 비교해줘",
                        "장려금 몫을 50%로 하면?", "민감도 알려줘", "9월 의심 신호 겹친 곳은?", "진단 요약해줘"}


def followups(res: Optional[dict]) -> list[str]:
    """마지막 답 아래에 띄울 다음 질문 2~3개. 코드가 정한다(AI 아님) — 같은 순서로 누르면 저장한 답이 늘 맞음.
    마지막으로 부른 도구와 그 조건에 따라 고른다. 범위 밖이면 시작 질문."""
    if not res or not res.get("calls"):
        return START[:3]
    c = res["calls"][-1]
    t, a = c.get("tool"), c.get("args") or {}
    d = _defaults()
    share = _clip(a.get("share_pct"), 0, 100, d["share_pct"] if d["share_pct"] is not None else 0)
    hold = int(_clip(a.get("hold_days"), 0, 365, min(d["hold_days"], 365)))
    other_share = "그럼 50%는?" if abs(share - 50) > 1e-9 else "그럼 60%는?"
    other_hold = "보류 기준을 90일로 하면?" if hold != 90 else "보류 기준을 0일로 하면?"
    table = {
        "what_if": [other_share, other_hold, "선택지 전체 비교해줘"],
        "compare_options": ["장려금 몫을 50%로 하면?", "연 1억 아끼려면 몫이 몇 %?", "민감도 알려줘"],
        "goal_seek": ["선택지 전체 비교해줘", "민감도 알려줘", other_hold],
        "sensitivity": ["장려금 몫을 60%로 하면?", "선택지 전체 비교해줘"],
        "diagnosis": ["6월 의심 신호 겹친 곳은?", "선택지 전체 비교해줘", "연 1억 아끼려면 몫이 몇 %?"],
        "hold_rule": [other_hold, "장려금 몫을 50%로 하면?", "선택지 전체 비교해줘"],
        "fraud_signals": ["9월 의심 신호 겹친 곳은?" if a.get("month") != "2026-09" else "6월 의심 신호 겹친 곳은?",
                          "진단 요약해줘", "선택지 전체 비교해줘"],
    }
    return table.get(t, START[:3])
