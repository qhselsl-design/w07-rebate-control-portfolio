"""진단 에이전트 — 발견 층 (질문 밖, 자동 훑기).

사람이 정한 질문 44개(T0~T8) 말고, 엔진이 '대리점 묶음 × 지표' 조합을 모두 훑어서 튀는 것을 찾는다.

지키는 규칙 (진단표 §1, 사용자 12/08 '표본 오류 조심'):
- 조합마다 곳 수와 우연 확률(무작위 재배치)을 붙인다.
- 여러 조합을 한꺼번에 훑으면 우연히 튀는 것이 생기므로 다중 비교 보정(BH)을 한다. 보정 뒤에도 남아야 '확실'.
- 주문 지표는 앞 반기(2025H2 ÷ 2024H2)에서도 같은 방향이어야 '반복'.
- 주력 제품 구성이 다른 탓인지(가림 요인) 제품별로 나눠 다시 본다.
- 사람 검토 전이므로 최고 등급은 '가설'. 승인되면 질문표에 정식 질문(규칙)으로 올린다 (핵심 확장 ③).
- 대리점별 값은 보이지 않고 묶음 중앙값만 (R13). G-01과 통제 속성(관련자·계좌·승인자)은 쓰지 않는다.
"""
from __future__ import annotations

import statistics as st
from collections import defaultdict
from typing import Callable, Optional

from . import diag_agent as da


def D() -> dict:
    return da.config()["discover"]


# ---------------------------------------------------------------- 묶음(속성)과 지표

def _universe() -> list[str]:
    g = set(da.g01())
    return [r["agency_id"] for r in da.T("agency_profile") if r["agency_id"] not in g]


def attrs() -> dict[str, Callable[[str], Optional[bool]]]:
    """속성 이름 → (대리점 → 묶음 A 여부, 해당 없음이면 None)."""
    pr = da.profile()
    ten = st.median(da.f(pr[a]["tenure_years"]) for a in _universe() if da.f(pr[a]["tenure_years"]) is not None)
    out = {
        "대상 여부": lambda a: pr[a]["rebate_eligible"] == "True",
        "규모 상위": lambda a: (pr[a]["size_tier"] == "상위") if pr[a]["size_tier"] else None,
        "규모 하위": lambda a: (pr[a]["size_tier"] == "하위") if pr[a]["size_tier"] else None,
        "거래 기간 긺": lambda a: (da.f(pr[a]["tenure_years"]) > ten) if da.f(pr[a]["tenure_years"]) is not None else None,
        "30일 넘은 연체 있음": lambda a: (da.f(pr[a]["ar_over30_ratio"]) or 0) > 0,
    }
    for p in da.carried():
        out[f"주력 {p}"] = (lambda p: lambda a: pr[a]["main_product"] == p)(p)
    return {k: v for k, v in out.items() if k in D()["attrs"]}


def metrics() -> dict[str, tuple[Callable[[str], Optional[float]], Optional[Callable[[str], Optional[float]]], str]]:
    """지표 이름 → (값, 앞 반기 값(반복 확인용) 또는 None, 표시 방식)."""
    pr = da.profile()
    num = lambda col: lambda a: da.f(pr[a][col])
    out = {
        "주문 전년비": (lambda a: da.yoy(a, "2026H1", "2025H1"), lambda a: da.yoy(a, "2025H2", "2024H2"), "pct"),
        "장려율": (lambda a: da.f(pr[a]["rebate_rate_2026H1"]) if pr[a]["rebate_eligible"] == "True" else None, None, "pct"),
        "30일 넘은 연체 비율": (num("ar_over30_ratio"), None, "pct"),
        "실적 2분기÷1분기": (num("q2_over_q1"), None, "pct"),
        "최근 1년 주문액": (lambda a: _year(a, ("2025H2", "2026H1")), lambda a: _year(a, ("2024H2", "2025H1")), "won"),
    }
    return {k: v for k, v in out.items() if k in D()["metrics"]}


def _year(a: str, hs: tuple) -> Optional[float]:
    o = da.agency_orders()
    v = sum(o.get((a, h, "합"), 0) for h in hs)
    return v or None


def _show(x: float, how: str) -> str:
    return da.won(x) if how == "won" else da.pct(x, 1, sign=how == "pct")


def _split(attr, metric, units) -> tuple[list[str], list[str]]:
    A, B = [], []
    for a in units:
        g, v = attr(a), metric(a)
        if g is None or v is None:
            continue
        (A if g else B).append(a)
    return A, B


# ---------------------------------------------------------------- 보정

def bh(ps: list[float]) -> list[float]:
    """Benjamini–Hochberg 보정 확률 (여러 조합을 훑은 만큼 우연 확률을 키운다)."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q, run = [0.0] * m, 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        run = min(run, ps[i] * m / rank)
        q[i] = run
    return q


def _confound(attr_name: str, A: list[str], B: list[str], val, d: float) -> Optional[str]:
    """주력 제품별로 나눠도 같은 방향인가. 다르면 '주력 제품 구성 차이' 대안 설명."""
    if attr_name.startswith("주력"):
        return None
    pr = da.profile()
    same, n = 0, 0
    for p in da.carried():
        a = [val(x) for x in A if pr[x]["main_product"] == p]
        b = [val(x) for x in B if pr[x]["main_product"] == p]
        if len(a) >= 2 and len(b) >= 2:
            n += 1
            same += (st.median(a) - st.median(b)) * d > 0
    if n == 0:
        return "주력 제품별로 나눠 볼 곳 수가 모자람"
    return None if same * 2 > n else f"주력 제품별로 나누면 같은 방향이 {same}/{n}개 제품뿐 — 주력 제품 구성 차이로 설명될 수 있음"


# ---------------------------------------------------------------- 훑기

def scan() -> list[dict]:
    """모든 (속성, 지표) 조합을 비교. 결과: 조합마다 곳 수·중앙값·차이·우연 확률·보정 확률."""
    units = _universe()
    skip = {tuple(x) for x in D()["skip"]}
    rows = []
    for an, af in attrs().items():
        for mn, (mf, prev, how) in metrics().items():
            if (an, mn) in skip:
                continue
            A, B = _split(af, mf, units)
            if min(len(A), len(B)) < D()["min_group"]:
                continue
            a, b = [mf(x) for x in A], [mf(x) for x in B]
            d, p = da.perm_median(a, b)
            rows.append(dict(attr=an, metric=mn, how=how, A=A, B=B, nA=len(A), nB=len(B),
                             mA=st.median(a), mB=st.median(b), d=d, p=p, prev=prev, val=mf))
    for r, q in zip(rows, bh([r["p"] for r in rows])):
        r["q"] = q
    return rows


def _card(i: int, r: dict) -> dict:
    J, Dc = da.J(), D()
    rep, rep_txt = None, "앞 반기 자료 없음 (이 지표는 한 시점)"
    if r["prev"] is not None:
        A2, B2 = _split(attrs()[r["attr"]], r["prev"], r["A"] + r["B"])
        if min(len(A2), len(B2)) >= Dc["min_group"]:
            d2, p2 = da.perm_median([r["prev"](x) for x in A2], [r["prev"](x) for x in B2])
            rep = d2 * r["d"] > 0 and p2 <= Dc["repeat_p"]
            before = "앞 1년(2024H2~2025H1)" if r["how"] == "won" else "앞 반기(2025H2 ÷ 2024H2)"
            rep_txt = f"{before} 차이 {_show(d2, r['how'])}, 우연 확률 {p2:.2f} → {'같은 방향 반복' if rep else '반복 안 됨'}"
    conf = _confound(r["attr"], r["A"], r["B"], r["val"], r["d"])
    sure = r["q"] <= J["p_max"]
    small = min(r["nA"], r["nB"]) < J["small_group"]
    alt = ["자동 발견 — 사람 검토 전"] + ([conf] if conf else []) + \
          (["선후 모름 — 대상이라 커졌는지, 커서 대상이 됐는지 자료로 못 가림"] if r["attr"] == "대상 여부" else [])
    flags = ["자동 발견"] + (["곳 수 10 미만"] if small else []) + (["주문 표본"] if "주문" in r["metric"] else [])
    la, lb = {"대상 여부": ("장려금 대상", "비대상")}.get(r["attr"], (r["attr"], "나머지"))
    res = da.R(f"{la} {r['nA']}곳 중앙값 {_show(r['mA'], r['how'])} vs {lb} {r['nB']}곳 {_show(r['mB'], r['how'])} "
               f"(차이 {_show(r['d'], r['how'])}). {rep_txt}",
               values=dict(nA=r["nA"], nB=r["nB"], mA=r["mA"], mB=r["mB"], d=r["d"], p=r["p"], q=r["q"]),
               test=dict(설명=f"우연 확률 {r['p']:.3f} → 여러 조합 보정 후 {r['q']:.2f} (기준 {J['p_max']})", 통과=sure),
               size_ok=not small, repeat=rep, alt=alt, flags=flags, signal=sure,
               sources=["통합표 ⑨ agency_profile", "① agency_month"])
    g = da.grade(res)
    s, why = da.strength(flags)
    items = sorted(set(Dc["attrs"].get(r["attr"], [])) | set(Dc["metrics"].get(r["metric"], [])),
                   key=da.config()["items"].index)
    if g == "판단 보류":
        dirn = "판단 보류 (여러 조합을 훑은 만큼 보정하면 우연일 수 있음)" if r["p"] <= J["p_max"] else "판단 보류"
    else:
        dirn = f"검토: 이 차이를 {'·'.join(items) or '기준'} 설계에 쓸지 사람이 확인 → 승인되면 정식 질문(규칙)으로" + \
               (" (자료 보완 후)" if s == "약함" else "")
    ov = Dc["overlap"].get(f"{r['attr']}|{r['metric']}")
    return dict(코드=f"T9-{i}", 주제=da.config()["themes"]["T9"], 질문=f"{r['attr']}에 따라 {r['metric']}이(가) 다른가? (자동 발견)",
                범위="취급 제품 · 대리점 (G-01 제외)", 우선="—", 통합표=["agency_profile", "agency_month"],
                현상=res["text"], 원인후보=res["alt"], 기준항목=items, 방향=dirn, 등급=g, 근거강도=s, 강도이유=why,
                확실성=res["test"]["설명"], 판정상태=f"승인 전 예시값으로 판정 ({J['_상태']})", 현업질문=[], 맥락=[],
                값=res["values"], 출처=res["sources"], 겹침=ov or "", 새발견=not ov)


def discover() -> dict:
    """발견 층 결과: 훑은 조합 수, 후보 카드(우연 확률 candidate_p 이하), 보정 뒤 남은 수."""
    rows = scan()
    cand = sorted((r for r in rows if r["p"] <= D()["candidate_p"]), key=lambda r: (r["q"], r["p"]))
    cards = [_card(i, r) for i, r in enumerate(cand, 1)]
    return dict(훑은조합=len(rows), 후보=len(cards), 보정후남음=sum(r["q"] <= da.J()["p_max"] for r in rows),
                카드=cards, 속성=list(attrs()), 지표=list(metrics()),
                설명=f"대리점 묶음 {len(attrs())}가지 × 지표 {len(metrics())}가지 = {len(rows)}개 조합을 훑음. "
                     f"우연 확률 {D()['candidate_p']} 이하만 후보로 보이고, 여러 조합 보정(BH) 뒤에도 남아야 '가설'. 사람 검토 전.")
