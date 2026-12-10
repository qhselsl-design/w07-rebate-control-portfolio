"""정책 조합식 해석기 — 지급 기준을 코드가 아니라 '재료 + 연산'의 조합식(JSON)으로 적고 계산한다.

설계: docs/동적구조_설계.md §2. 새 구조의 기준(구간제·조건부 가산 등)도 조합식만 바꾸면 계산된다.
목록에 없는 재료·연산·기간이 오면 SpecError로 거부한다 (임의 코드 실행 없음).

조합식 = 리스트 ["연산", 인자...] 또는 숫자.

    ["mat", 재료, 기간, 묶기]   판정단위(또는 대리점)의 재료 값. 기간: Q1·Q2·H1·YYYY-MM (월별 재료만),
                                 묶기: sum(기본)·max·min — 구성원 사이를 어떻게 합칠지
    ["p", 이름]                  정책의 숫자 칸 (params)
    ["ref", 이름]                같은 판정단위에서 먼저 정의한 값 (let 또는 구성요소 id, june)
    ["total", 식]                모든 판정단위에서 식을 계산해 더함
    ["add"|"sub"|"mul"|"div"|"min"|"max", 식, 식, ...]
    ["tier", 식, [경계...], [값...]]   식 < 경계1 → 값1, ... 마지막 경계 이상 → 마지막 값 (값은 경계보다 1개 많음)
    ["if", 조건, 식, 식]         조건 = [">"|">="|"<"|"<="|"==", 식, 식]

정책 = dict
    label, unit("group" 관련자 그룹 합산 | "agency" 대리점 따로), params{}, let{이름: 식}
    pay:   [{id, amount: 식, split: 식, pool_limit?: 식}]  반기 지급 구성요소. 판정단위 금액을 split 비율로 구성원에게 나눔.
           pool_limit가 있으면 그 구성요소 총액이 한도를 넘을 때 같은 비율로 줄임
    june:  {amount, split}       6월분 지급액 (보류 판정 대상)
    hold:  {when: 조건, amount: 식, split: 식}   (선택) 6월분 보류
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from . import policy as P

MATERIALS = {
    "sales": ("monthly", "월 매출 실적(원)"),
    "rebate": ("monthly", "월 청구 장려금(원)"),
    "ar_due": ("snapshot", "약정일 지난 미회수 잔액(원, 6/30)"),
    "ar_out": ("snapshot", "미회수 잔액(원, 6/30)"),
    "ar_long": ("snapshot", "90일 초과 미회수 잔액(원, 6/30)"),
    "ar_maxage": ("snapshot", "가장 오래된 약정일 경과일(6/30)"),
}
PERIODS = {"Q1": P.Q1, "Q2": P.Q2, "H1": P.PERIODS, **{m: (m,) for m in P.PERIODS}}
AGGS = {"sum": sum, "max": max, "min": min}
ARITH = {"add", "sub", "mul", "div", "min", "max"}
CMPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b, "==": lambda a, b: a == b}
UNITS = ("group", "agency")


class SpecError(ValueError):
    pass


# ---------------------------------------------------------------- 검사

def check_expr(e, names: set, params: set, path: str = "식") -> None:
    if isinstance(e, bool):
        raise SpecError(f"{path}: 참/거짓은 식이 아님")
    if isinstance(e, (int, float)):
        return
    if not isinstance(e, list) or not e or not isinstance(e[0], str):
        raise SpecError(f"{path}: 숫자 또는 [연산, ...] 이어야 함: {e!r}")
    op, args = e[0], e[1:]
    if op == "mat":
        if len(args) not in (2, 3) or args[0] not in MATERIALS:
            raise SpecError(f"{path}: 없는 재료 {args[:1]} (있는 것: {', '.join(MATERIALS)})")
        kind = MATERIALS[args[0]][0]
        if kind == "monthly" and args[1] not in PERIODS:
            raise SpecError(f"{path}: 월별 재료 {args[0]}의 기간은 {', '.join(PERIODS)} 중 하나")
        if kind == "snapshot" and args[1] is not None:
            raise SpecError(f"{path}: {args[0]}는 스냅샷 재료라 기간을 null로")
        if len(args) == 3 and args[2] not in AGGS:
            raise SpecError(f"{path}: 묶기는 {', '.join(AGGS)} 중 하나")
    elif op == "p":
        if len(args) != 1 or args[0] not in params:
            raise SpecError(f"{path}: 정의되지 않은 숫자 칸 {args}")
    elif op == "ref":
        if len(args) != 1 or args[0] not in names:
            raise SpecError(f"{path}: 정의되지 않은 이름 {args}")
    elif op == "total":
        if len(args) != 1:
            raise SpecError(f"{path}: total은 식 하나")
        check_expr(args[0], names, params, path + ".total")
    elif op in ARITH:
        if len(args) < 2:
            raise SpecError(f"{path}: {op}은 식 둘 이상")
        for i, a in enumerate(args):
            check_expr(a, names, params, f"{path}.{op}[{i}]")
    elif op == "tier":
        if len(args) != 3 or not isinstance(args[1], list) or not isinstance(args[2], list) \
                or len(args[2]) != len(args[1]) + 1 or args[1] != sorted(args[1]):
            raise SpecError(f"{path}: tier는 [식, 오름차순 경계, 값(경계+1개)]")
        check_expr(args[0], names, params, path + ".tier")
        for v in args[2]:
            check_expr(v, names, params, path + ".tier값")
    elif op == "if":
        if len(args) != 3:
            raise SpecError(f"{path}: if는 [조건, 참일 때, 거짓일 때]")
        check_cond(args[0], names, params, path + ".if")
        check_expr(args[1], names, params, path + ".then")
        check_expr(args[2], names, params, path + ".else")
    else:
        raise SpecError(f"{path}: 없는 연산 {op!r}")


def check_cond(c, names, params, path) -> None:
    if not isinstance(c, list) or len(c) != 3 or c[0] not in CMPS:
        raise SpecError(f"{path}: 조건은 [비교, 식, 식], 비교는 {', '.join(CMPS)}")
    check_expr(c[1], names, params, path)
    check_expr(c[2], names, params, path)


def _refs(e) -> set:
    if not isinstance(e, list) or not e:
        return set()
    if e[0] == "ref":
        return {e[1]}
    return set().union(*(_refs(a) for a in e[1:])) if len(e) > 1 else set()


def _no_cycle(let: dict) -> None:
    state: dict = {}

    def visit(k, path):
        if state.get(k) == 1:
            raise SpecError(f"let 순환 참조: {' → '.join(path + [k])}")
        if state.get(k) == 2 or k not in let:
            return
        state[k] = 1
        for r in _refs(let[k]):
            visit(r, path + [k])
        state[k] = 2

    for k in let:
        visit(k, [])


def check(spec: dict) -> dict:
    """정책 조합식이 재료·연산 목록 안에 있는지. 통과하면 그대로 돌려준다."""
    for k in ("label", "unit", "pay", "june"):
        if k not in spec:
            raise SpecError(f"칸이 빠짐: {k}")
    if spec["unit"] not in UNITS:
        raise SpecError(f"판정 단위는 {UNITS} 중 하나")
    params = set(spec.get("params", {}))
    for k, v in spec.get("params", {}).items():
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise SpecError(f"숫자 칸 {k}는 숫자여야 함")
    let = spec.get("let", {})
    names: set = set(let)  # let은 순서와 관계없이 서로 참조할 수 있다 (JSON 저장 때 순서가 바뀌어도 됨). 순환만 막는다
    for k, e in let.items():
        check_expr(e, names, params, f"let.{k}")
    _no_cycle(let)
    for comp in spec["pay"]:
        for k in ("id", "amount", "split"):
            if k not in comp:
                raise SpecError(f"pay 구성요소에 {k}가 빠짐")
        check_expr(comp["amount"], names, params, f"pay.{comp['id']}.amount")
        check_expr(comp["split"], set(), params, f"pay.{comp['id']}.split")
        if "pool_limit" in comp:
            check_expr(comp["pool_limit"], names, params, f"pay.{comp['id']}.pool_limit")
        names.add(comp["id"])
    check_expr(spec["june"]["amount"], names, params, "june.amount")
    check_expr(spec["june"]["split"], set(), params, "june.split")
    names.add("june")
    if spec.get("hold"):
        h = spec["hold"]
        check_cond(h["when"], names, params, "hold.when")
        check_expr(h["amount"], names, params, "hold.amount")
        check_expr(h["split"], set(), params, "hold.split")
    return spec


# ---------------------------------------------------------------- 계산

class _Ctx:
    def __init__(self, spec: dict, d: dict, units: dict[str, list[str]]):
        self.spec, self.d, self.units = spec, d, units
        self.params = spec.get("params", {})
        self.let = spec.get("let", {})
        self.memo: dict = {}

    def mat(self, members, name, period, agg="sum"):
        kind = MATERIALS[name][0]
        if kind == "monthly":
            vals = [sum(self.d[name][a][ym] for ym in PERIODS[period]) for a in members]
        else:
            vals = [self.d[name][a] for a in members]
        return AGGS[agg](vals) if vals else 0

    def ev(self, e, key: Optional[str], members: Optional[list[str]]):
        if isinstance(e, (int, float)):
            return e
        op, args = e[0], e[1:]
        if op == "mat":
            if members is None:
                raise SpecError("판정단위 밖에서 재료를 쓸 수 없음 (total 안에 넣을 것)")
            return self.mat(members, *args)
        if op == "p":
            return self.params[args[0]]
        if op == "ref":
            return self.ref(args[0], key)
        if op == "total":
            return sum(self.ev(args[0], u, ms) for u, ms in self.units.items())
        if op in ARITH:
            v = [self.ev(a, key, members) for a in args]
            if op == "add":
                return sum(v)
            if op == "mul":
                out = 1
                for x in v:
                    out *= x
                return out
            if op == "sub":
                return v[0] - sum(v[1:])
            if op == "div":
                out = v[0]
                for x in v[1:]:
                    out = out / x if x else 0.0
                return out
            return min(v) if op == "min" else max(v)
        if op == "tier":
            x = self.ev(args[0], key, members)
            i = sum(1 for b in args[1] if x >= b)
            return self.ev(args[2][i], key, members)
        if op == "if":
            return self.ev(args[1] if self.cond(args[0], key, members) else args[2], key, members)
        raise SpecError(f"없는 연산 {op!r}")

    def cond(self, c, key, members):
        return CMPS[c[0]](self.ev(c[1], key, members), self.ev(c[2], key, members))

    def ref(self, name, key):
        k = (name, key)
        if k not in self.memo:
            members = self.units.get(key)
            if name in self.let:
                self.memo[k] = self.ev(self.let[name], key, members)
            elif name == "june":
                self.memo[k] = self.ev(self.spec["june"]["amount"], key, members)
            else:
                comp = next(c for c in self.spec["pay"] if c["id"] == name)
                self.memo[k] = self.ev(comp["amount"], key, members)
        return self.memo[k]

    def split(self, expr, key) -> dict[str, float]:
        ms = self.units[key]
        tot = self.ev(expr, key, ms)
        return {a: (self.ev(expr, None, [a]) / tot if tot else 0.0) for a in ms}


def units_of(d: dict, unit: str, month: str = P.LAST) -> dict[str, list[str]]:
    units = defaultdict(list)
    for a in d["agencies"]:
        units[d["unit_of"][(a, month)] if unit == "group" else a].append(a)
    return dict(units)


def evaluate(spec: dict, data: Optional[dict] = None) -> dict:
    """정책 조합식으로 대리점별 반기 지급액·구성요소·6월분·보류를 낸다 (policy._card와 같은 모양의 핵심 칸)."""
    check(spec)
    d = data if data is not None else P.load_data()
    units = units_of(d, spec["unit"])
    cx = _Ctx(spec, d, units)
    pay = {a: 0.0 for a in d["agencies"]}
    parts: dict[str, dict[str, float]] = {}
    for comp in spec["pay"]:
        raw = {u: cx.ref(comp["id"], u) for u in units}
        scale = 1.0
        if "pool_limit" in comp:
            tot = sum(raw.values())
            lim = cx.ev(comp["pool_limit"], None, None)
            scale = min(1.0, lim / tot) if tot else 1.0
        part = {}
        for u, ms in units.items():
            sh = cx.split(comp["split"], u)
            for a in ms:
                part[a] = raw[u] * scale * sh[a]
                pay[a] += part[a]
        parts[comp["id"]] = part
    june, hold = {}, {a: 0.0 for a in d["agencies"]}
    for u, ms in units.items():
        ju = cx.ref("june", u)
        sh = cx.split(spec["june"]["split"], u)
        for a in ms:
            june[a] = ju * sh[a]
        if spec.get("hold") and cx.cond(spec["hold"]["when"], u, ms):
            hu = cx.ev(spec["hold"]["amount"], u, ms)
            hs = cx.split(spec["hold"]["split"], u)
            for a in ms:
                hold[a] = hu * hs[a]
    return dict(label=spec["label"], pay=pay, parts=parts, june=june, hold=hold, units=units)


# ---------------------------------------------------------------- 지금 선택지 A~D를 조합식으로

def _linked(label: str, share: Optional[float] = None, base_rate_expr=None, unit: str = "group",
            hold_days: int = 30) -> dict:
    """B·C·D 공통 골격 (= policy._card): 기본 + 성장 가산(상한·총액 상한) + 6월분 + 연체 보류."""
    params = dict(ch_gpm=P.CH_GPM, bonus_rate=P.BONUS_RATE, cap_share=P.CAP_SHARE, pool_cap=P.BONUS_POOL_CAP,
                  season_q1q2=P.SEASON_Q1Q2, market_q=P.MARKET_Q, hold_days=hold_days)
    if share is not None:
        params["share"] = share
    rate = base_rate_expr if base_rate_expr is not None else ["mul", ["p", "ch_gpm"], ["p", "share"]]
    s1, s2 = ["mat", "sales", "Q1"], ["mat", "sales", "Q2"]
    return {
        "label": label, "unit": unit, "params": params,
        "let": {
            "rate": rate,
            "cap_rate": ["mul", ["p", "cap_share"], ["p", "ch_gpm"]],
            "eff_rate": ["min", ["ref", "rate"], ["ref", "cap_rate"]],
        },
        "pay": [
            {"id": "base", "amount": ["mul", ["ref", "eff_rate"], ["mat", "sales", "H1"]],
             "split": ["mat", "sales", "H1"]},
            {"id": "bonus",
             "amount": ["min",
                        ["mul", ["p", "bonus_rate"],
                         ["max", 0, ["sub", s2, ["mul", s1, ["p", "season_q1q2"], ["p", "market_q"]]]]],
                        ["max", 0, ["sub", ["mul", ["ref", "cap_rate"], s2], ["mul", ["ref", "rate"], s2]]]],
             "pool_limit": ["mul", ["p", "pool_cap"], ["total", ["mul", ["ref", "rate"], s2]]],
             "split": s2},
        ],
        "june": {"amount": ["mul", ["ref", "eff_rate"], ["mat", "sales", P.LAST]], "split": ["mat", "sales", P.LAST]},
        "hold": {"when": [">", ["mat", "ar_maxage", None, "max"], ["p", "hold_days"]],
                 "amount": ["min", ["ref", "june"], ["mat", "ar_due", None]],
                 "split": ["mat", "sales", P.LAST]},
    }


SPEC_A = {
    "label": "A 현행", "unit": "agency",
    "pay": [{"id": "claim", "amount": ["mat", "rebate", "H1"], "split": ["mat", "rebate", "H1"]}],
    "june": {"amount": ["mat", "rebate", P.LAST], "split": ["mat", "rebate", P.LAST]},
}


def spec_b(data: Optional[dict] = None) -> dict:
    """B 매출 정률: 확정할 때의 현행 평균 장려율(전체 청구 ÷ 전체 매출)을 숫자로 고정한다.
    조합식 안에서 청구로 계산하면 청구를 부풀릴 때 기본율이 같이 올라 실제 B와 달라진다 (12/07 구멍 찾기에서 확인)."""
    d = data if data is not None else P.load_data()
    sp = _linked("B 매출 정률 (현행 평균 장려율)", base_rate_expr=["p", "base_rate"])
    sp["params"]["base_rate"] = d["tot_r"] / d["tot_s"]
    return sp


SPEC_C = _linked("C 이익 연동 55.7%", share=P.SHARE)
SPEC_D = _linked("D 이익 연동 50%", share=0.50)


def from_policy(pol, label: Optional[str] = None) -> dict:
    """지금 화면의 Policy(또는 as_dict 결과)를 조합식으로. 실적 반응률(response)은 지급 규칙이 아니라 What-If 가정이라 넣지 않는다."""
    p = pol if isinstance(pol, dict) else pol.as_dict()
    if p.get("current"):
        return dict(SPEC_A, label=label or p.get("label") or SPEC_A["label"])
    sp = _linked(label or p.get("label") or "확정 기준", share=None if p.get("base_rate") is not None else p["share"],
                 base_rate_expr=["p", "base_rate"] if p.get("base_rate") is not None else None,
                 hold_days=int(p.get("hold_days", 30)))
    sp["params"].update(ch_gpm=p.get("ch_gpm", P.CH_GPM), bonus_rate=p.get("bonus_rate", P.BONUS_RATE),
                        cap_share=p.get("cap_share", P.CAP_SHARE), pool_cap=p.get("bonus_pool_cap", P.BONUS_POOL_CAP))
    if p.get("base_rate") is not None:
        sp["params"]["base_rate"] = p["base_rate"]
    return sp


def describe(spec: dict) -> str:
    """사람이 읽는 한 줄 (2번 화면·감사 이력용)."""
    if spec["pay"] and spec["pay"][0]["amount"] == ["mat", "rebate", "H1"]:
        return "청구한 금액 그대로 지급 (현행 재량, 산식 없음)"
    pr = spec.get("params", {})
    rate = spec.get("let", {}).get("rate")
    if isinstance(rate, list) and rate[0] == "tier":
        r = f"판정단위 실적 구간별 장려율 ({len(rate[3])}구간)"
    elif "base_rate" in pr:
        r = f"매출의 {pr['base_rate'] * 100:.2f}% 고정"
    elif "share" in pr:
        r = f"채널 매출총이익률 {pr['ch_gpm'] * 100:.2f}% × 몫 {pr['share'] * 100:.1f}%"
    else:
        r = "조합식 기본율"
    unit = "관련자 그룹 합산" if spec["unit"] == "group" else "대리점 따로"
    hold = f"약정일 지나 {pr['hold_days']}일 초과 연체 시 6월분 보류" if spec.get("hold") and "hold_days" in pr else "보류 없음"
    bonus = " · 성장 가산 " + f"{pr['bonus_rate'] * 100:g}%" if any(c["id"] == "bonus" for c in spec["pay"]) else ""
    return f"{unit} · 기본 {r}{bonus} · {hold}"


def tiered_example(bounds: list[float], step: float = 0.01) -> dict:
    """새 구조 예시: 그룹 합산 분기 실적 구간제(누진). 기본율 자리에 구간 블록만 갈아 끼운다 (코드 수정 없음).
    구간별 장려율 = C안 기본율 + (구간 번호 − 1.5) × step. 가산·보류는 C와 같음."""
    sp = _linked("D′ 그룹 합산 분기 구간제(누진)", share=P.SHARE)
    base = ["mul", ["p", "ch_gpm"], ["p", "share"]]
    n = len(bounds) + 1
    vals = [["add", base, (i - (n - 1) / 2) * step] for i in range(n)]
    avg_q = ["div", ["mat", "sales", "H1"], 2]
    sp["let"]["rate"] = ["tier", avg_q, list(bounds), vals]
    return sp
