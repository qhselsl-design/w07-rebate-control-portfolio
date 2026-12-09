"""구멍의 흔적 규칙 — 확정 정책의 구멍(w07.policy_holes)마다 그 흔적을 잡는 규칙 후보를 만들고 채점한다 (동적 구조 4단계).

설계: docs/동적구조_설계.md §3 ⑥·⑦·§5. 규칙도 정책과 같은 '재료 + 연산' 조합식(w07.policy_spec)으로 적는다.
→ 새 기준이 확정돼 새 구멍이 나와도 규칙 후보를 코드로 쓰지 않는다.

규칙 = dict
    id, name, for: [구멍 키], unit: "agency"(대리점마다) | "group"(관련자 그룹 합산)
    all: [{value: 식, cmp: ">"|">="|"<"|"<=", threshold: {fixed: 숫자} | {dist: p95|p5|mean+2sd|mean-2sd}}]  (모두 참이면 걸림)
    식 = policy_spec 조합식 (mat·사칙·min·max·tier·if — 숫자 칸 p·ref는 없음)
         + 맨 바깥에만 ["gap", 식, "policy"]: 확정 정책의 구간 경계 중 식 값 바로 아래 경계와의 거리 ÷ 경계.
           정책에 구간이 없으면 이 조건은 계산할 수 없음 → 규칙이 꺼짐 (규칙이 정책을 읽는다)
    분포 문턱은 손대지 않은 1~6월 실제 데이터(전 대리점)로만 정한다.

채점 (조작이 곧 정답 있는 시험)
    잡음: 효과가 난 시도(그 구멍의 모양 — 돈·결재 회피·보류 회피) 중 가담 대리점이 조작 뒤에 새로 걸린 비율
          (조작이 없어도 실제 데이터에서 걸리는 대리점이 걸린 것은 빼고 센다)
    잘못 잡음: 손대지 않은 실제 대리점(G-01 제외 37곳) 중 걸린 곳 — 실제 데이터라 가장 정직한 숫자
    남은 이득: 못 잡은 시도의 가담 대리점 이득 합
후보: 코드가 재료 조합을 전부 만들어 시험(code) 또는 AI(Gemini)가 조합식을 짬(ai). code 후보는 '넣은 조작에 맞춘 결과'다.
정황이지 부정 판단이 아님(M6). 채택은 마스터관리담당(M1~M4).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import statistics as st
from typing import Optional

from . import policy as P
from . import policy_holes as H
from . import policy_spec as PS

CMPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b}
DISTS = {"p95": "상위 5%", "p5": "하위 5%", "mean+2sd": "평균+2σ", "mean-2sd": "평균−2σ"}
MAX_WRONG = 2          # 잘못 잡음 허용: 37곳 중 2곳(약 5%)까지
_DUMMY = {"params": {}, "let": {}, "pay": [], "june": {}}


class RuleError(ValueError):
    pass


# ---------------------------------------------------------------- 검사

def _check_value(e, path: str) -> None:
    if isinstance(e, list) and e and e[0] == "gap":
        if len(e) != 3 or e[2] != "policy":
            raise RuleError(f"{path}: gap은 [\"gap\", 식, \"policy\"]")
        e = e[1]
    try:
        PS.check_expr(e, set(), set(), path)
    except PS.SpecError as x:
        raise RuleError(str(x)) from None


def check(rule: dict) -> dict:
    for k in ("id", "unit", "all"):
        if k not in rule:
            raise RuleError(f"칸이 빠짐: {k}")
    if rule["unit"] not in PS.UNITS:
        raise RuleError(f"unit은 {PS.UNITS} 중 하나")
    if not isinstance(rule["all"], list) or not rule["all"]:
        raise RuleError("all은 조건 하나 이상")
    for i, c in enumerate(rule["all"]):
        if not isinstance(c, dict) or not {"value", "cmp", "threshold"} <= set(c):
            raise RuleError(f"all[{i}]: value·cmp·threshold가 필요")
        _check_value(c["value"], f"all[{i}].value")
        if c["cmp"] not in CMPS:
            raise RuleError(f"all[{i}]: cmp는 {', '.join(CMPS)}")
        t = c["threshold"]
        if not isinstance(t, dict) or not (("fixed" in t) ^ ("dist" in t)):
            raise RuleError(f"all[{i}]: threshold는 {{fixed}} 또는 {{dist}} 중 하나")
        if "fixed" in t and (not isinstance(t["fixed"], (int, float)) or isinstance(t["fixed"], bool)):
            raise RuleError(f"all[{i}]: threshold.fixed는 숫자")
        if "dist" in t and t["dist"] not in DISTS:
            raise RuleError(f"all[{i}]: 없는 분포 문턱 {t['dist']} (있는 것: {', '.join(DISTS)})")
    return dict(rule, name=rule.get("name") or rule["id"], **{"for": list(rule.get("for") or [])})


# ---------------------------------------------------------------- 계산

def policy_bounds(spec: dict) -> Optional[list[float]]:
    """확정 정책 조합식 안의 첫 구간 경계 (없으면 None)."""
    def walk(e):
        if isinstance(e, list) and e:
            if e[0] == "tier":
                return list(e[2])
            for a in e[1:]:
                got = walk(a)
                if got is not None:
                    return got
        return None
    for e in list(spec.get("let", {}).values()) + [c["amount"] for c in spec.get("pay", [])]:
        got = walk(e)
        if got is not None:
            return got
    return None


class Features:
    """데이터 하나에서 (unit, 식) → {판정단위: 값}. 같은 식은 한 번만 계산한다."""

    def __init__(self, d: dict, bounds: Optional[list[float]]):
        self.d, self.bounds = d, bounds
        self.units = {u: PS.units_of(d, u) for u in PS.UNITS}
        self.cx = {u: PS._Ctx(_DUMMY, d, self.units[u]) for u in PS.UNITS}
        self.memo: dict = {}

    def values(self, unit: str, e) -> dict[str, Optional[float]]:
        k = (unit, json.dumps(e))
        if k not in self.memo:
            gap = isinstance(e, list) and e and e[0] == "gap"
            inner = e[1] if gap else e
            cx = self.cx[unit]
            out = {}
            for u, ms in self.units[unit].items():
                v = cx.ev(inner, u, ms)
                if gap:
                    below = [b for b in (self.bounds or []) if b <= v]
                    v = (v - below[-1]) / below[-1] if below and below[-1] else None
                out[u] = v
            self.memo[k] = out
        return self.memo[k]


def _pct(xs: list[float], q: float) -> float:
    s = sorted(xs)
    i = (len(s) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


def thresholds(rule: dict, base: Features) -> list[Optional[float]]:
    """조건마다 문턱. 분포 문턱은 손대지 않은 실제 데이터(base)로만."""
    out = []
    for c in rule["all"]:
        t = c["threshold"]
        if "fixed" in t:
            out.append(float(t["fixed"]))
            continue
        xs = [v for v in base.values(rule["unit"], c["value"]).values() if v is not None]
        if len(xs) < 3:
            out.append(None)
        elif t["dist"] == "p95":
            out.append(_pct(xs, 0.95))
        elif t["dist"] == "p5":
            out.append(_pct(xs, 0.05))
        else:
            sd = st.pstdev(xs)
            out.append(st.mean(xs) + (2 if t["dist"] == "mean+2sd" else -2) * sd)
    return out


def available(rule: dict, bounds: Optional[list[float]]) -> bool:
    uses_gap = any(isinstance(c["value"], list) and c["value"][:1] == ["gap"] for c in rule["all"])
    return bounds is not None or not uses_gap


def flagged(rule: dict, f: Features, lines: list[Optional[float]]) -> set[str]:
    if not available(rule, f.bounds) or any(x is None for x in lines):
        return set()
    hit = None
    for c, line in zip(rule["all"], lines):
        vals = f.values(rule["unit"], c["value"])
        ok = {u for u, v in vals.items() if v is not None and CMPS[c["cmp"]](v, line)}
        hit = ok if hit is None else hit & ok
    units = f.units[rule["unit"]]
    return {a for u in hit for a in units[u]}


# ---------------------------------------------------------------- 채점

class Exam:
    """확정 정책 하나의 시험장: 실제 데이터 + 3단계 구멍 찾기의 시도 기록. 규칙 후보는 몇 개든 같은 시도로 채점한다."""

    def __init__(self, spec: dict, d: Optional[dict] = None, trials: int = H.TRIALS, seed: int = H.SEED):
        PS.check(spec)
        self.spec = spec
        self.d = d if d is not None else P.load_data()
        self.bounds = policy_bounds(spec)
        self.recs = H.run_trials(spec, self.d, trials, seed)
        self.holes = H.find(spec, self.d, trials, seed, recs=self.recs)
        self.base = Features(self.d, self.bounds)
        self.pool = H.pool_of(self.d)
        self._feat: dict[int, Features] = {}
        kinds = {r["key"]: r["kinds"] for r in self.holes["rows"]}
        self.effective = {k: [r for r in recs if _effect(r, kinds[k])] for k, recs in self.recs.items()}

    def feat(self, d: dict) -> Features:
        k = id(d)
        if k not in self._feat:
            self._feat[k] = d is self.d and self.base or Features(d, self.bounds)
        return self._feat[k]

    def score(self, rule: dict, keys: Optional[list[str]] = None) -> dict:
        rule = check(rule)
        if not available(rule, self.bounds):
            return dict(rule=rule, say=say(rule), available=False, note="이 정책에는 구간 경계가 없어 계산할 수 없음")
        lines = thresholds(rule, self.base)
        base_hit = flagged(rule, self.base, lines)
        wrong = sorted(base_hit & set(self.pool))
        per = {}
        for k in keys or rule["for"] or self.holes["holes"]:
            eff = self.effective.get(k, [])
            caught, left = 0, 0.0
            for r in eff:
                before = flagged(rule, self.feat(r["honest"]), lines)
                after = flagged(rule, self.feat(r["mod"]), lines)
                if set(r["who"]) & (after - before - base_hit):  # 조작 없이도 걸리는 대리점이 걸린 것은 잡음으로 치지 않음
                    caught += 1
                else:
                    left += max(0.0, r["gain"])
            per[k] = dict(n=len(eff), caught=caught, share=caught / len(eff) if eff else 0.0, left=left)
        return dict(rule=rule, say=say(rule), available=True, lines=lines, wrong=wrong, g01=sorted(base_hit & H.G01),
                    per=per)


def _effect(r: dict, kinds: list[str]) -> bool:
    return (("돈" in kinds and r["gain"] > 0.5) or ("결재 회피" in kinds and r["exec"] < -0.5)
            or ("보류 회피" in kinds and r["hold"] < -0.5))


# ---------------------------------------------------------------- 후보: 코드가 조합 전부

S = lambda p: ["mat", "sales", p]  # noqa: E731
FEATURES = [
    # (이름, unit, 식, [(cmp, 문턱)...])
    ("분기 성장", "agency", ["div", S("Q2"), S("Q1")],
     [(">", {"dist": "p95"}), (">", {"dist": "mean+2sd"}), (">", {"fixed": 1.15}), (">", {"fixed": 1.2}), (">", {"fixed": 1.3})]),
    ("분기 감소", "agency", ["div", S("Q2"), S("Q1")],
     [("<", {"dist": "p5"}), ("<", {"dist": "mean-2sd"}), ("<", {"fixed": 0.85}), ("<", {"fixed": 0.8})]),
    ("4월÷3월", "agency", ["div", S("2026-04"), S("2026-03")],
     [(">", {"dist": "p95"}), (">", {"dist": "mean+2sd"}), (">", {"fixed": 1.3}), (">", {"fixed": 1.5})]),
    ("3월÷2월", "agency", ["div", S("2026-03"), S("2026-02")],
     [("<", {"dist": "p5"}), ("<", {"fixed": 0.8})]),
    ("1분기 실적 없음", "agency", S("Q1"), [("<=", {"fixed": 0})]),
    ("장려율", "agency", ["div", ["mat", "rebate", "H1"], S("H1")],
     [(">", {"dist": "p95"}), (">", {"dist": "mean+2sd"})]),
    ("그룹 분기 성장", "group", ["div", S("Q2"), S("Q1")],
     [(">", {"dist": "p95"}), (">", {"fixed": 1.1}), (">", {"fixed": 1.2})]),
    ("구간 경계 바로 위", "group", ["gap", ["div", S("H1"), 2], "policy"],
     [("<", {"fixed": 0.03}), ("<", {"fixed": 0.05}), ("<", {"fixed": 0.10})]),
]


def code_candidates() -> list[dict]:
    """재료 조합을 전부: 조건 하나, 또는 같은 단위의 서로 다른 두 조건(AND)."""
    conds = [(name, unit, {"value": e, "cmp": c, "threshold": t}) for name, unit, e, opts in FEATURES for c, t in opts]
    out = []
    for name, unit, c in conds:
        out.append(dict(unit=unit, all=[c], _names=[name]))
    for (n1, u1, c1), (n2, u2, c2) in itertools.combinations(conds, 2):
        if u1 == u2 and n1 != n2 and {n1, n2} != {"분기 성장", "분기 감소"}:
            out.append(dict(unit=u1, all=[c1, c2], _names=[n1, n2]))
    for i, r in enumerate(out, 1):
        r["id"] = f"C{i:03d}"
        r["name"] = " + ".join(r.pop("_names"))
    return out


def best_per_hole(exam: Exam, cands: list[dict], top: int = 2) -> dict[str, list[dict]]:
    """구멍마다: 잘못 잡음 2곳 이하 중 잡는 비율이 높은 순 (같으면 잘못 잡음 적은 것, 조건 적은 것).
    결과가 똑같은 후보는 조건이 적은 것 하나만. 위 목록에 잘못 잡음 0곳이 없으면 0곳 중 가장 나은 것을 덧붙인다."""
    scored = [s for s in (exam.score(c, exam.holes["holes"]) for c in cands) if s["available"]]
    out = {}
    for k in exam.holes["holes"]:
        ok = [s for s in scored if len(s["wrong"]) <= MAX_WRONG and s["per"][k]["caught"] > 0]
        ok.sort(key=lambda s: (-s["per"][k]["share"], len(s["wrong"]), len(s["rule"]["all"])))
        seen, pick = set(), []
        for s in ok:
            sig = (s["per"][k]["caught"], tuple(s["wrong"]))
            if sig in seen:
                continue
            seen.add(sig)
            pick.append(s)
        chosen = pick[:top]
        if not any(not s["wrong"] for s in chosen):
            chosen += [s for s in pick if not s["wrong"]][:1]
        out[k] = [dict(s, rule=dict(s["rule"], **{"for": [k]})) for s in chosen]
    return out


# ---------------------------------------------------------------- 후보: AI

AI_SYSTEM = """너는 판매장려금 지급 통제팀의 규칙 설계 보조다. 확정된 지급 기준에서 대리점이 돈을 더 받거나 통제를 피하는 조작(구멍)이 주어진다.
각 구멍의 흔적을 1~6월 데이터에서 잡는 규칙을 '재료 + 연산' 조합식으로만 적어라. 목록에 없는 재료·연산은 쓰지 마라.
정상 대리점을 잘못 잡으면 안 된다(손대지 않은 실제 대리점 37곳 중 2곳 이하). 정황을 찾는 규칙이지 부정 판단이 아니다."""

AI_SCHEMA = {
    "type": "object",
    "properties": {"rules": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "for": {"type": "string"}, "name": {"type": "string"}, "why": {"type": "string"},
            "unit": {"type": "string", "enum": list(PS.UNITS)},
            "all": {"type": "array", "items": {"type": "object", "properties": {
                "value_json": {"type": "string"}, "cmp": {"type": "string", "enum": list(CMPS)},
                "fixed": {"type": "number"}, "dist": {"type": "string", "enum": list(DISTS)}},
                "required": ["value_json", "cmp"]}}},
        "required": ["for", "name", "unit", "all"]}}},
    "required": ["rules"],
}


def ai_prompt(exam: Exam) -> str:
    holes = [dict(key=r["key"], name=r["name"], kinds=r["kinds"], 시도=r["tries"],
                  돈_시도=r["gain"]["n"], 결재회피_시도=r["exec"]["n"], 보류회피_시도=r["hold"]["n"],
                  이득_100만원당=round(r["per_million"] or 0))
             for r in exam.holes["rows"] if r["hole"]]
    return json.dumps({
        "확정 지급 기준": PS.describe(exam.spec),
        "구간 경계(있으면)": exam.bounds,
        "구멍": holes,
        "재료": {k: v[1] for k, v in PS.MATERIALS.items()},
        "기간": list(PS.PERIODS),
        "연산": ['["mat", 재료, 기간, 묶기(sum|max|min)] — 스냅샷 재료는 기간 null',
                 '["add"|"sub"|"mul"|"div"|"min"|"max", 식, 식, ...]',
                 '["tier", 식, [경계...], [값...]]', '["if", [비교, 식, 식], 식, 식]',
                 '["gap", 식, "policy"] — 맨 바깥에만: 확정 기준의 구간 경계 중 바로 아래 경계와의 거리 ÷ 경계'],
        "단위": {"agency": "대리점마다", "group": "관련자 그룹 합산"},
        "문턱": {"fixed": "숫자", "dist": DISTS},
        "출력": "구멍마다 규칙 1~3개. all의 조건은 모두 참일 때 걸림. value_json은 식을 JSON 문자열로. 문턱은 fixed나 dist 중 하나만.",
        "예": {"for": "M2", "name": "4월 매출이 3월보다 크게 뜀", "unit": "agency",
              "all": [{"value_json": '["div", ["mat", "sales", "2026-04"], ["mat", "sales", "2026-03"]]',
                       "cmp": ">", "dist": "p95"}]},
    }, ensure_ascii=False, indent=1)


def ai_candidates(exam: Exam, use_cache: bool = True) -> dict:
    """Gemini에 규칙 후보를 받는다. 형식이 틀린 후보는 이유와 함께 버린다. 같은 입력은 저장한 답을 쓴다."""
    from . import ai, config
    prompt = ai_prompt(exam)
    key = hashlib.sha256((AI_SYSTEM + prompt + config.GEMINI_MODEL).encode()).hexdigest()[:20]
    path = config.AI_CACHE_DIR / f"hole_rules_{key}.json"
    if use_cache and path.exists():
        got = json.loads(path.read_text(encoding="utf-8"))
    else:
        got = ai._call(AI_SYSTEM, prompt, AI_SCHEMA, temperature=0.0)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, indent=1), encoding="utf-8")
    ok, bad = [], []
    for i, r in enumerate(got.get("rules") or [], 1):
        try:
            conds = []
            for c in r["all"]:
                t = {"fixed": c["fixed"]} if c.get("fixed") is not None else {"dist": c.get("dist")}
                conds.append({"value": json.loads(c["value_json"]), "cmp": c["cmp"], "threshold": t})
            ok.append(check(dict(id=f"AI{i:02d}", name=r.get("name", ""), unit=r["unit"], all=conds,
                                 why=r.get("why", ""), **{"for": [r["for"]]})))
        except (KeyError, TypeError, ValueError, RuleError) as e:
            bad.append(dict(rule=r, error=str(e)))
    return dict(model=config.GEMINI_MODEL, ok=ok, bad=bad, cache=str(path))


# ---------------------------------------------------------------- 사람 말로

_VAL = {
    json.dumps(["div", S("Q2"), S("Q1")]): "2분기 매출 ÷ 1분기 매출",
    json.dumps(["div", S("2026-04"), S("2026-03")]): "4월 매출 ÷ 3월 매출",
    json.dumps(["div", S("2026-03"), S("2026-02")]): "3월 매출 ÷ 2월 매출",
    json.dumps(S("Q1")): "1분기 매출",
    json.dumps(S("Q2")): "2분기 매출",
    json.dumps(["div", ["mat", "rebate", "H1"], S("H1")]): "반기 청구 장려금 ÷ 반기 매출(장려율)",
    json.dumps(["gap", ["div", S("H1"), 2], "policy"]): "분기 평균 실적이 바로 아래 구간 경계를 넘은 정도(÷경계)",
}
_CMP = {">": "넘음", ">=": "이상", "<": "미만", "<=": "이하"}


def say(rule: dict) -> str:
    """규칙 → 한 줄. 예: '대리점마다 4월 매출 ÷ 3월 매출이 상위 5% 선 넘음'"""
    parts = []
    for c in rule["all"]:
        v = _VAL.get(json.dumps(c["value"]), json.dumps(c["value"], ensure_ascii=False))
        t = c["threshold"]
        th = f"{t['fixed']:g}" if "fixed" in t else DISTS[t["dist"]] + " 선"
        if "fixed" in t and t["fixed"] == 0 and c["cmp"] in ("<=", ">"):
            parts.append(f"{v} {'없음' if c['cmp'] == '<=' else '있음'}")
        else:
            parts.append(f"{v}이 {th} {_CMP[c['cmp']]}")
    unit = "관련자 그룹 합산으로 " if rule["unit"] == "group" else "대리점마다 "
    return unit + " 그리고 ".join(parts)


# ---------------------------------------------------------------- 화면용 요약 (2 규칙 검증) — 디스크에 저장해 다시 계산하지 않음

def spec_key(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def summary(spec: dict, d: Optional[dict] = None) -> dict:
    """확정 정책 하나: 구멍 표 + 구멍마다 채점한 규칙 후보 (JSON으로 저장할 수 있는 모양)."""
    ex = Exam(spec, d)
    best = best_per_hole(ex, code_candidates())
    rows = []
    for r in ex.holes["rows"]:
        rows.append(dict(key=r["key"], name=r["name"], hole=r["hole"], kinds=r["kinds"], tries=r["tries"],
                         money=r["gain"]["n"], exec=r["exec"]["n"], hold=r["hold"]["n"],
                         per_million=r["per_million"], excluded=r["excluded"],
                         effective=len(ex.effective[r["key"]]),
                         gain_total=sum(max(0.0, x["gain"]) for x in ex.effective[r["key"]])))
    cands = {}
    for k, ss in best.items():
        cands[k] = []
        for s in ss:
            rule = {x: s["rule"][x] for x in ("id", "name", "unit", "all", "for")}
            hits = sorted(flagged(rule, ex.base, s["lines"]))
            cands[k].append(dict(rule=rule, say=s["say"], lines=s["lines"], wrong=s["wrong"], g01=s["g01"], hits=hits,
                                 **s["per"][k]))
    return dict(key=spec_key(spec), label=spec["label"], say=PS.describe(spec), bounds=ex.bounds, rows=rows,
                holes=ex.holes["holes"], cands=cands, pool=len(ex.pool), trials=ex.holes["trials"],
                source="code", note="후보는 코드가 조건 24개를 하나 또는 둘로 전부 조합해 고른 것 — 넣은 조작에 맞춘 결과")


def _cache_path(spec: dict):
    from . import config
    return config.APP_DIR / "data" / "hole_cache" / f"{spec_key(spec)}.json"


# ---------------------------------------------------------------- 12/09 흔적 계산 → AI 규칙 묶음 추천 (2 규칙 검증만 부름)

def agent_summary(spec: dict, d: Optional[dict] = None) -> dict:
    """확정 정책 하나: 구멍마다 흔적(w07/hole_traces.py) + 성격이 다른 규칙 묶음 3개와 추천(w07/rule_agent.py)."""
    from . import hole_traces as HT
    from . import rule_agent as RA
    ex = Exam(spec, d)
    tr = HT.traces(ex)
    return dict(key=spec_key(spec), traces=tr, agent=RA.agent(ex, tr))


def _agent_path(spec: dict):
    from . import config
    # AI 모드가 다르면 따로 저장 (가짜 모드의 코드 묶음을 gemini 모드에서 다시 쓰지 않게)
    return config.APP_DIR / "data" / "hole_cache" / f"{spec_key(spec)}-agent-{config.AI_MODE}.json"


agent_failed: dict[str, str] = {}


def agent_error(spec: dict) -> Optional[str]:
    return agent_failed.get("agent-" + spec_key(spec))


def ensure_agent(spec: dict, wait: bool = False, retry: bool = False) -> Optional[dict]:
    """저장된 흔적·묶음이 있으면 돌려주고, 없으면 뒤에서 계산을 시작한다(약 1분, AI 차례 포함).
    앞 계산이 실패했으면 retry일 때만 다시 시작한다."""
    import threading
    p = _agent_path(spec)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    k = "agent-" + spec_key(spec)
    if k in agent_failed and not retry:
        return None

    def work():
        try:
            res = agent_summary(spec)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res, ensure_ascii=False, default=str), encoding="utf-8")
            agent_failed.pop(k, None)
        except Exception as e:  # noqa: BLE001 — 화면이 계속 기다리지 않게 실패를 남김 (저장은 안 해서 다시 열면 다시 계산)
            agent_failed[k] = f"{type(e).__name__}: {e}"
        finally:
            _running.discard(k)
    if wait:
        _running.add(k)
        work()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    if k not in _running:
        _running.add(k)
        threading.Thread(target=work, daemon=True).start()
    return None


def cached(spec: dict) -> Optional[dict]:
    p = _cache_path(spec)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


_running: set = set()


def ensure(spec: dict, wait: bool = False) -> Optional[dict]:
    """저장된 요약이 있으면 돌려주고, 없으면 뒤에서 계산을 시작한다(약 30초). wait면 끝날 때까지 기다린다."""
    import threading
    got = cached(spec)
    if got is not None:
        return got
    k = spec_key(spec)

    def work():
        try:
            res = summary(spec)
            p = _cache_path(spec)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        finally:
            _running.discard(k)
    if wait:
        _running.add(k)
        work()
        return cached(spec)
    if k not in _running:
        _running.add(k)
        threading.Thread(target=work, daemon=True).start()
    return None


def compare(before: dict, after: dict) -> dict:
    """두 요약 비교: 닫힌 구멍과 그 구멍을 맡던 규칙(= 빠지는 신호), 새 구멍, 그대로, 커진 구멍."""
    b, a = set(before["holes"]), set(after["holes"])
    pm = lambda s: {r["key"]: r["per_million"] or 0.0 for r in s["rows"]}  # noqa: E731
    pb, pa = pm(before), pm(after)
    names = {r["key"]: r["name"] for r in before["rows"] + after["rows"]}
    dropped = [dict(key=k, name=names[k], rule=(before["cands"].get(k) or [None])[0]) for k in sorted(b - a)]
    grown = sorted(k for k in a & b if pa[k] > 0 and pa[k] >= 2 * max(pb[k], 1.0))
    say_ = lambda ks: ", ".join(f"{k} {names[k]}" for k in ks) or "없음"  # noqa: E731
    return dict(closed=sorted(b - a), opened=sorted(a - b), kept=sorted(a & b), grown=grown, dropped=dropped,
                closed_say=say_(sorted(b - a)), opened_say=say_(sorted(a - b)), kept_say=say_(sorted(a & b)),
                grown_say=say_(grown))


def option_side_effects(spec: dict) -> Optional[dict]:
    """5 정책 선택 카드용: 이 기준을 그대로 시행하면 돈이 되는 조작(구멍)과, 규칙을 붙여도 남는 몫.
    계산이 아직이면 뒤에서 시작하고 None. 남는 몫 = 구멍마다 1순위 후보로도 못 잡은 이득 ÷ 효과가 난 시도의 이득 합.
    봉인 가상 데이터 시험(tools/dynamic_sealed_test.py)을 이 기준으로 했으면 그 결과 한 줄을 붙인다."""
    s = ensure(spec)
    if s is None:
        return None
    rows = {r["key"]: r for r in s["rows"]}
    holes, total, left, miss = [], 0.0, 0.0, []
    for k in s["holes"]:
        r, top = rows[k], (s["cands"].get(k) or [None])[0]
        g = r["gain_total"]
        lk = top["left"] if top else g
        total, left = total + g, left + lk
        holes.append(dict(key=k, name=r["name"], kinds=r["kinds"], share=top["share"] if top else 0.0,
                          wrong=len(top["wrong"]) if top else None, rule=top["say"] if top else None))
        if not top:
            miss.append(f"{k} {r['name']}")
    out = dict(holes=holes, total=total, left=left, left_share=left / total if total else 0.0, miss=miss, sealed=None)
    from . import config
    d = config.APP_DIR / "data" / "scenario" / "dynamic_sealed"
    try:
        fixed = json.loads((d / "rules_fixed.json").read_text(encoding="utf-8"))
        res = json.loads((d / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if fixed.get("spec_key") == s["key"]:
        bundles = [r for r in res["rows"] if r["hole"] == "묶음"]
        lo, hi = min(b["caught"] for b in bundles), max(b["caught"] for b in bundles)
        tlo, thi = min(b["traps"] for b in bundles), max(b["traps"] for b in bundles)
        out["sealed"] = dict(caught=f"{lo}~{hi}" if lo != hi else str(lo), cases=res["cases"],
                             wrong=max(b["wrong"] for b in bundles), normal=res["normal"],
                             traps=f"{tlo}~{thi}" if tlo != thi else str(tlo), trap_n=res["traps"])
    return out


def run_adopted(rules: list[dict], d: Optional[dict] = None) -> dict[str, list[str]]:
    """채택한 흔적 규칙을 1~6월 실제 데이터(6월 말)에 돌림: 대리점 → 켜진 규칙 이름들 (1 부정 진단 표시용)."""
    d = d if d is not None else P.load_data()
    out: dict[str, list[str]] = {}
    for item in rules:
        f = Features(d, item.get("bounds"))
        rule = check(item["rule"])
        for a in flagged(rule, f, item["lines"]):
            out.setdefault(a, []).append(item["hole_name"])
    return out


# ---------------------------------------------------------------- 실행 (python -X utf8 -m w07.hole_rules [--ai])

def _print(exam: Exam, best: dict, ai: Optional[dict] = None) -> None:
    print(f"\n[{exam.spec['label']}] 구멍 {', '.join(exam.holes['holes']) or '없음'}"
          + (f" · 구간 경계 {', '.join(f'{b / 1e6:,.1f}백만' for b in exam.bounds)}" if exam.bounds else ""))
    names = {r["key"]: r["name"] for r in exam.holes["rows"]}
    for k in exam.holes["holes"]:
        n = len(exam.effective[k])
        tot = sum(max(0.0, r["gain"]) for r in exam.effective[k])
        print(f"  {k} {names[k]} — 효과 난 시도 {n}회, 이득 합 {tot:,.0f}원")
        if not best[k]:
            print("     code: 잘못 잡음 2곳 이하로 잡는 조합 없음")
        for s in best[k]:
            p = s["per"][k]
            print(f"     code {s['rule']['id']}: 잡음 {p['caught']}/{p['n']} ({p['share']:.0%}) · 잘못 잡음 {len(s['wrong'])}곳"
                  f"{' ' + ','.join(s['wrong']) if s['wrong'] else ''} · G-01 {len(s['g01'])}/3 · 남은 이득 {p['left']:,.0f}원 — {s['say']}")
        for r in (ai or {}).get("ok", []):
            if r["for"] != [k]:
                continue
            s = exam.score(r)
            if not s["available"]:
                print(f"     ai   {r['id']}: {s['note']} — {s['say']}")
                continue
            p = s["per"][k]
            print(f"     ai   {r['id']}: 잡음 {p['caught']}/{p['n']} ({p['share']:.0%}) · 잘못 잡음 {len(s['wrong'])}곳 · "
                  f"G-01 {len(s['g01'])}/3 · 남은 이득 {p['left']:,.0f}원 — {r['name']} / {s['say']}")


if __name__ == "__main__":
    import sys
    d = P.load_data()
    units = PS.units_of(d, "group")
    q = sorted(sum(d["sales"][a][m] for a in ms for m in P.PERIODS) / 2 for ms in units.values())
    tier = PS.tiered_example([q[len(q) // 4], q[len(q) // 2], q[3 * len(q) // 4]])
    cands = code_candidates()
    print(f"code 후보 {len(cands)}개 (조건 {sum(len(o) for *_, o in FEATURES)}개 × 하나 또는 둘)")
    for sp in (PS.SPEC_A, PS.SPEC_C, tier):
        ex = Exam(sp, d)
        ai_res = None
        if "--ai" in sys.argv:
            try:
                ai_res = ai_candidates(ex)
                print(f"\n  AI({ai_res['model']}) 후보 {len(ai_res['ok'])}개, 형식 오류로 버림 {len(ai_res['bad'])}개")
                for b in ai_res["bad"]:
                    print(f"    버림: {b['error']}")
            except Exception as e:  # noqa: BLE001
                print(f"\n  AI 호출 실패: {type(e).__name__}: {e}")
        _print(ex, best_per_hole(ex, cands), ai_res)
