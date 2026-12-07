"""경영진 화면 'AI에게 묻기' (12/07, 최소 범위 제한 버전).

흐름: 질문 → ① AI가 부를 도구와 조건을 고름(JSON) → ② 코드가 도구를 실행 → ③ AI가 결과만 보고 답을 씀.
- AI는 숫자를 계산하지 않는다. 숫자는 도구 결과에서만 가져오고, 답 속 숫자는 결과와 자동 대조해 경고만 띄운다.
- 범위 제한(최소): 아래 TOOLS로 답할 수 없는 질문은 '이 앱 자료로는 답할 수 없음'으로 돌려보낸다.
  나머지 제약은 시험해 보며 덧붙인다(사용자 12/07).
- 가짜 모드(config.AI_MODE != 'gemini')·AI 실패: 낱말로 도구를 고르고, 결과를 정해진 문장으로 정리한다.
- AI는 추천만, 결정은 경영진(M1). G-01은 정황이며 소명 필요(M6).
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any, Callable, Optional

from . import ai, config, verify
from . import policy as _policy
from . import policy_memo

ASK_PROMPT_VERSION = "q4-20261207"  # q2: 묻지 않은 내용·주의 문구 줄임, 숫자 반올림
MAX_CALLS = 4

TOOLS = {
    "what_if": "정책 하나의 결과(반기·연). 조건: share_pct(장려금 몫 %, 기본 55.7), hold_days(연체 보류 기준 일, 기본 30), "
               "bonus_pct(성장 가산율 %, 기본 10), response_pct(장려율 1%p당 실적 반응 %, 가정값, 기본 0), ch_gpm_pct(채널 이익률 %, 기본 19.26)",
    "compare_options": "선택지 A 현행·B 정률·C 이익 연동 55.7%(추천)·D 이익 연동 50% 비교. 조건 없음",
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
도구 목록:
"""

ANSWER_RULES = """할 일: '도구 결과'만 보고 질문에 답합니다.
1) 숫자는 도구 결과에 있는 값만 씁니다. 새로 더하거나 빼거나 나눠 만든 숫자는 쓰지 않습니다. 비율은 % 소수 한두 자리(0.507은 50.7%), 금액은 '43,260만원' 또는 '4.33억원'처럼 한 단위로 반올림해 씁니다('4억 3,260만원', '99,999,979원'처럼 쓰지 않음).
2) answer: 1~4줄. 첫 줄에 질문에 대한 답, 이어서 그 답의 근거만 씁니다. 질문이 묻지 않은 다른 지표·다른 대리점·다른 주제는 여기에 쓰지 않습니다.
   insight(함께 볼 점): 질문은 안 했지만 경영진의 결정을 바꿀 만한 사실이 도구 결과에 있으면 1줄만 씁니다(예: 이 안이면 대리점 모두 장려금이 줄어듦). 없으면 빈 목록. 같은 숫자 규칙을 지킵니다.
3) 주의 문구는 답에 그 내용이 직접 나올 때만 한 번 씁니다: 실적 반응률을 0이 아닌 값으로 썼으면 '가정값', 보류 금액을 말했으면 '보류는 지급 시점 이동', 7~12월 신호를 말했으면 '가정 데이터', G-01을 말했으면 '정황, 소명 필요'. 그 밖에는 주의 문구를 붙이지 않습니다.
4) 결정은 경영진이 합니다. G-01을 부정이라고 단정하지 않습니다."""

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


def _pol(a: dict) -> _policy.Policy:
    base = _policy.Policy()
    share = _clip(a.get("share_pct"), 0, 100, base.share * 100)
    pol = replace(base, share=round(share / 100, 6),
                  hold_days=int(_clip(a.get("hold_days"), 0, 365, base.hold_days)),
                  bonus_rate=round(_clip(a.get("bonus_pct"), 0, 50, base.bonus_rate * 100) / 100, 6),
                  response=round(_clip(a.get("response_pct"), 0, 50, 0) / 100, 6),
                  ch_gpm=round(_clip(a.get("ch_gpm_pct"), 10, 30, base.ch_gpm * 100) / 100, 6))
    return replace(pol, label=f"이익 연동 {share:g}%")


_WI_KEYS = ("label", "base_rate", "avg_rate", "rebate_to_gp", "company_share", "annual_rebate", "annual_profit",
            "annual_saving", "g01_pay", "june_before", "hold", "hold_count", "june_after", "bonus", "assumption")
_CARD_KEYS = ("label", "key", "base_rate", "avg_rate", "rebate_to_gp", "annual_rebate", "annual_saving", "half_profit_left",
              "g01_half", "g01_rate", "agency_avg_change", "agencies_decreased", "breakeven_sales_change",
              "june_hold", "june_hold_count", "note")


def _wi(pol: _policy.Policy) -> dict:
    w = _policy.what_if(pol)
    out = {k: w[k] for k in _WI_KEYS}
    out["조건"] = {k: getattr(pol, k) for k in ("share", "hold_days", "bonus_rate", "response", "ch_gpm")}
    return out


def run_tool(name: str, args: Optional[dict], extra: Optional[dict] = None) -> dict:
    """도구 하나 실행. 결과는 AI에 넘길 작은 dict (대리점별 긴 목록은 뺌)."""
    a = args or {}
    if name == "what_if":
        return _wi(_pol(a))
    if name == "compare_options":
        cmp = _policy.compare_options()
        return {"추천": cmp["recommended"], "기간": cmp["period"],
                "카드": [{k: c.get(k) for k in _CARD_KEYS} for c in cmp["cards"]]}
    if name == "goal_seek":
        metric = a.get("metric") if a.get("metric") in _policy.GOAL_METRICS else "annual_saving"
        try:
            target = float(a.get("target"))
        except (TypeError, ValueError):
            return {"오류": "target(목표 값)이 필요합니다"}
        g = _policy.goal_seek(target, var="share", metric=metric, base=_pol(a), lo=0.0, hi=1.0)
        out = {"목표": g["metric_label"], "target": target, "found": g["found"]}
        if g["found"]:
            out["장려금_몫"] = g["value"]
            out["결과"] = {k: g["result"][k] for k in _WI_KEYS}
        else:
            out["message"] = g["message"]
        return out
    if name == "sensitivity":
        s = _policy.sensitivity(_pol(a))
        return {"기준_연회사이익": s["base_annual_profit"], "note": s["note"],
                "행": [{k: r[k] for k in ("rank", "label", "delta_lo", "delta_hi", "swing")} for r in s["rows"]]}
    if name == "diagnosis":
        d = _policy.diagnosis()
        cmp = _policy.compare_options()
        return policy_memo.facts(d, cmp, _policy.what_if())["진단"]
    if name == "hold_rule":
        h = _policy.hold_rule(policy=_pol(a))
        return {k: h[k] for k in ("month", "asof", "hold_days", "amount_before", "hold_total", "amount_after",
                                  "held_agencies", "held_units", "note")} | {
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
    if p or "몫" in q or (last and q.strip().startswith("그럼")):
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
                         f"연 절감 {man(x['annual_saving'])}, 6월분 보류 {x['hold_count']}곳({man(x['hold'])}). {x['assumption']}.")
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
                f"{y['label']}(폭 {man(y['swing'])})" for y in top) + ". " + x["note"])
        elif t == "diagnosis":
            lines.append(f"장려금이 매출총이익의 {pct(x['장려금÷매출총이익_지금'])}를 가져가고, 전망은 {pct(x['장려금÷매출총이익_전망'])}입니다.")
            lines.append(f"G-01 반기 장려율 {pct(x['G01_반기장려율'])}, 평균보다 {man(x['G01_평균대비_더받은금액'])} 더 받음 — 정황이며 소명 필요.")
        elif t == "hold_rule":
            lines.append(f"보류 기준 {x['hold_days']}일: 6월분 {x['held_agencies']}곳 {man(x['hold_total'])} 보류"
                         f"(지급 {man(x['amount_before'])} → {man(x['amount_after'])}). {x['note']}")
        elif t == "fraud_signals":
            rows = x.get("rows", [])
            two = [y for y in rows if y["n"] >= 2]
            lines.append(f"{x['test']} 신호 2개 이상 겹친 곳 {len(two)}곳: " + (", ".join(f"{y['id']}({y['n']}개)" for y in two) or "없음")
                         + (" — 가정 데이터" if x.get("gasang") else "") + ". 정황이며 소명 필요.")
    return lines or ["결과가 없습니다."]


# ---------------------------------------------------------------- 숫자 표기 정리 (코드 규칙)

_LONG = re.compile(r"(?<![\d,.])(\d+\.\d{3,})(\s*%p?)?")


def tidy(text: str) -> str:
    """AI 답의 숫자 표기를 고친다 (12/07). 소수 3자리 넘는 수: '%'가 붙었으면 소수 2자리, 0~1 사이면 %로(0.507045 → 50.7%),
    그 밖은 소수 2자리. 금액은 policy_memo.one_unit(섞어 쓴 금액·원 단위 큰 금액·소수 만원 → 한 단위)."""
    def fix(m: re.Match) -> str:
        x, unit = float(m.group(1)), m.group(2)
        if unit:
            return f"{x:.2f}".rstrip("0").rstrip(".") + unit
        if 0 < x < 1:
            return pct(x)
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return policy_memo.one_unit(_LONG.sub(fix, text))


# ---------------------------------------------------------------- 실행

def _gem(system: str, payload: dict, schema: dict) -> dict:
    return ai._call(system, json.dumps(payload, ensure_ascii=False, default=str), schema)


def cache_key(q: str, last: Optional[dict]) -> str:
    """저장한 답의 열쇠: 질문 글 + 직전 질문(글·도구·조건) + 지시문 판 + 모델. 계산 데이터는 원본 고정이라 넣지 않는다."""
    prev = None
    if last:
        prev = {"질문": last.get("question"), "도구": [(c.get("tool"), c.get("args")) for c in last.get("calls") or []]}
    return verify.cache_key("정책 질문", {"질문": " ".join(q.split()), "직전": prev, "_prompt": ASK_PROMPT_VERSION},
                            f"Gemini {config.GEMINI_MODEL}")


def ask(question: str, last: Optional[dict] = None, extra: Optional[dict[str, Callable]] = None) -> dict:
    """질문 하나 (gemini 모드면 저장한 답 먼저). 같은 질문·같은 직전 질문이면 AI를 부르지 않고 저장한 답을 쓴다.
    발표 직전에 시연 질문을 한 번 돌려 두면 발표 중 호출 0번. 저장은 AI가 도구 선택·답 쓰기를 모두 해내고 숫자 대조를 통과한 답만.
    지시문을 고치면 ASK_PROMPT_VERSION을 올려 예전 답을 버린다."""
    if config.AI_MODE != "gemini":
        return _ask_live(question, last, extra)
    q = question.strip()[:500]
    path = config.AI_CACHE_DIR / f"{cache_key(q, last)}.json"
    if path.exists():
        try:
            res = json.loads(path.read_text(encoding="utf-8"))["answer"]
            return dict(res, source="Gemini(저장한 답)", note="")
        except (ValueError, KeyError):
            pass
    res = _ask_live(question, last, extra)
    if res["source"] == "Gemini" and res["check"]["ok"]:  # 숫자 대조 경고가 있는 답은 저장하지 않음 (다음에 다시 물음)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "정책 질문", "model": res.get("model"), "prompt": ASK_PROMPT_VERSION,
                                    "answer": res}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return res


def _ask_live(question: str, last: Optional[dict] = None, extra: Optional[dict[str, Callable]] = None) -> dict:
    """질문 하나. 결과: question, in_scope, answer(줄들), insight(함께 볼 점, 0~1줄), calls(도구·조건·결과), check(숫자 대조), source, note.
    last = 직전 질문 결과(이어지는 질문용). extra = 화면 쪽에서 넘기는 추가 도구(fraud_signals)."""
    q = question.strip()[:500]
    last_call = (last or {}).get("calls", [{}])[-1] if (last or {}).get("calls") else None
    gem = config.AI_MODE == "gemini"
    source, note, plan = "", "", None
    if gem:
        try:
            plan = _gem(SYSTEM + "\n\n" + PLAN_RULES + "\n".join(f"- {k}: {v}" for k, v in TOOLS.items()),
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
        try:
            res = run_tool(c.get("tool", ""), c.get("args"), extra)
        except Exception as e:  # noqa: BLE001
            res = {"오류": f"{type(e).__name__}: {e}"}
        calls.append(dict(tool=c.get("tool", ""), args=c.get("args") or {}, result=res))
    answer, insight = None, []
    if gem and source == "Gemini":
        try:
            got = _gem(SYSTEM + "\n\n" + ANSWER_RULES, {"질문": q, "도구 결과": calls}, ANSWER_SCHEMA)
            answer = [str(x).strip() for x in (got.get("answer") or []) if str(x).strip()] or None
            insight = [str(x).strip() for x in (got.get("insight") or []) if str(x).strip()][:1]
        except Exception as e:  # noqa: BLE001
            note = f"AI 답 쓰기 실패({type(e).__name__}) → 정해진 문장으로 대신"
    if answer is None:
        answer = fake_answer(calls)
        if source == "Gemini":
            source = "Gemini(도구 선택) + 정해진 문장"
    answer = [tidy(x) for x in answer]  # 숫자 표기 정리 (긴 소수·원 단위 금액·섞어 쓴 금액)
    insight = [tidy(x) for x in insight]
    check = policy_memo.check_numbers({"diagnosis": answer + insight}, [c["result"] for c in calls] + [c["args"] for c in calls])
    return dict(question=q, in_scope=True, answer=answer, insight=insight, calls=calls, check=check, source=source, note=note,
                model=f"Gemini {config.GEMINI_MODEL}" if gem else ai.MODEL_FAKE, prompt=ASK_PROMPT_VERSION)
