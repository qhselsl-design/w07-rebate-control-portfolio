"""대리점 묶음 성장 비교 · 표본 점검 (12/07, 진단 에이전트의 도구). 순수 계산, 원본은 읽기만.

- group_compare: 직거래 · 장려금 대상(G-01 제외) · G-01 · 비대상을 같은 잣대로 비교한다.
  ① 실적: 2026년 1~6월 월 실적의 2분기÷1분기 (회사 매출은 해마다 상반기에 오르므로 1~6월 추세가 아니라 계절 대비로 본다)
  ② 주문으로 되살린 실적: 주문 ÷ 실적 비율이 대리점마다 일정(2년 0.23~0.28)한 것을 다리로, 큰 묶음·반기 단위만 추정
  ③ 주문 1년 증감: 참고 (대리점 주문은 실적의 약 4분의 1 표본)
- sample_check: 작은 묶음의 반기 주문÷실적이 같은 크기 무작위 묶음과 비교해 드문지 (표본 오차인지) 본다.

안전 표시는 코드가 붙인다: 작은 묶음(곳 수 < SMALL)·분기 단위는 '참고만'. AI는 이 표시를 지우지 못한다.
근거: docs/주문실적_인사이트_20261207.md, 12/07 대화 분석(대상 −7.7% vs 회사 +1.6%, G-01 무작위 백분위 11.7%).
"""
from __future__ import annotations

import random
import statistics as st
from collections import defaultdict
from functools import lru_cache
from typing import Iterable, Optional

from . import policy
from .loader import load_original

SMALL = 10                      # 이보다 작은 묶음은 반기 주문 비교를 '참고만'
HALVES = ("2024H2", "2025H1", "2025H2", "2026H1")
DRAWS = 5000                    # 무작위 묶음 수 (seed 고정 → 같은 입력 같은 결과)


def _half(ym: str) -> str:
    return f"{ym[:4]}H{1 if int(ym[5:7]) <= 6 else 2}"


@lru_cache(maxsize=1)
def _data() -> dict:
    d = policy.load_data()
    rt = policy.original_root()
    all_ag = sorted({a.agency_id for a in load_original(rt).agencies})
    g01 = policy._g01(d)
    tgt = [a for a in d["agencies"] if a not in g01]
    non = [a for a in all_ag if a not in d["agencies"]]
    orders, n_orders = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for r in policy._rows(rt, "orders"):
        dt = r["order_date"]
        if not ("2024-07-01" <= dt <= "2026-06-30"):
            continue
        a = r["agency_id"]
        orders[a][_half(dt)] += int(r["order_amount_krw"])
        n_orders[a][_half(dt)] += 1
    rev = defaultdict(int)
    for r in policy._rows(rt, "income"):
        rev[r["period_ym"]] += int(r["revenue_krw"])
    return dict(d=d, g01=g01, tgt=tgt, non=non, orders=orders, n_orders=n_orders, rev=rev)


def _q2q1(v: list[float]) -> Optional[float]:
    return sum(v[3:6]) / sum(v[0:3]) - 1 if sum(v[0:3]) else None


def group_compare() -> dict:
    """직거래 · 대상 · G-01 · 비대상 비교 (위 ①②③). 금액은 원, 비율은 0~1."""
    X = _data()
    d, P = X["d"], policy.PERIODS
    ag_m = [sum(d["sales"][a][m] for a in d["agencies"]) for m in P]
    co_m = [X["rev"][m] for m in P]
    direct = [c - a for c, a in zip(co_m, ag_m)]
    groups = {"대상(G-01 제외)": X["tgt"], "G-01": X["g01"]}
    sales = {"직거래": direct} | {k: [sum(d["sales"][a][m] for a in g) for m in P] for k, g in groups.items()}
    season = {y: _q2q1([X["rev"][f"{y}-{m:02d}"] for m in range(1, 7)]) for y in ("2024", "2025")}
    perf = {k: {"곳 수": (len(groups[k]) if k in groups else None), "1~6월 실적": int(sum(v)),
                "2분기÷1분기": _q2q1(v), "6월÷1월": v[5] / v[0] - 1 if v[0] else None}
            for k, v in sales.items()}

    # ② 주문으로 되살린 실적 (대상 묶음만 — 26H1 실제 실적으로 검증)
    tg = X["tgt"]
    o = {h: sum(X["orders"][a][h] for a in tg) for h in HALVES}
    s26 = sum(d["S"][a] for a in tg)
    ratio2y = sum(o.values()) / len(HALVES) / s26
    est = {h: o[h] / ratio2y for h in HALVES}
    rev_h = defaultdict(int)
    for ym, v in X["rev"].items():
        rev_h[_half(ym + "-01")] += v
    bridge = {"묶음": "대상(G-01 제외)", "2년 주문÷실적": ratio2y, "26H1 추정 실적": int(est["2026H1"]), "26H1 실제 실적": int(s26),
              "검증 오차": est["2026H1"] / s26 - 1, "추정 26H1÷25H1": est["2026H1"] / est["2025H1"] - 1,
              "회사 매출 26H1÷25H1": rev_h["2026H1"] / rev_h["2025H1"] - 1,
              "규칙": "반기 · 큰 묶음만 (G-01 3곳은 26H1 검증 오차가 커서 쓰지 않음)"}

    # ③ 주문 1년 증감 (참고)
    og = {"직거래": ["NONE"], "대상(G-01 제외)": X["tgt"], "비대상": X["non"], "G-01": X["g01"]}
    orders = {}
    for k, g in og.items():
        v = [sum(X["orders"][a][h] for a in g) for h in HALVES]
        n = sum(X["n_orders"][a]["2026H1"] for a in g)
        small = k != "직거래" and len(g) < SMALL
        orders[k] = {"곳 수": None if k == "직거래" else len(g), "최근1년÷이전1년": (v[2] + v[3]) / (v[0] + v[1]) - 1,
                     "26H1÷25H1": v[3] / v[1] - 1, "26H1 주문 건수": n,
                     "표시": "참고만 (작은 묶음 · 주문은 표본)" if small else "참고 (주문은 실적의 약 4분의 1 표본)"}
    return {"실적 2026년 1~6월": perf, "회사 매출 예년 2분기÷1분기": season, "주문으로 되살린 실적": bridge, "주문 1년 증감": orders,
            "자료 없음": ["비대상 10곳은 판매실적 자료가 없음 (주문으로만, 참고)", "대리점 출고 연결 0건 (밀어내기 확인 불가)"],
            "설명": "회사 매출은 해마다 2분기가 1분기보다 높음(계절) → 1~6월 추세가 아니라 2분기÷1분기로 비교"}


def sample_check(agencies: Iterable[str], half: str = "2026H1", draws: int = DRAWS) -> dict:
    """묶음의 반기 주문÷실적을, 대상(G-01 제외) 중 같은 크기 무작위 묶음과 비교한다 (실적은 2026H1만 있음)."""
    X = _data()
    d = X["d"]
    g = [a for a in agencies if d["S"].get(a)]
    if not g:
        return {"오류": "판매실적이 있는 대리점이 없습니다 (비대상은 실적 자료 없음)"}
    if half != "2026H1":
        return {"오류": "실적이 있는 반기는 2026H1뿐입니다"}

    def ratio(gs):
        return sum(X["orders"][a][half] for a in gs) / sum(d["S"][a] for a in gs)
    pool = [a for a in X["tgt"] if a not in g]
    rnd = random.Random(7)
    sims = sorted(ratio(rnd.sample(pool, len(g))) for _ in range(draws)) if len(pool) >= len(g) else []
    r = ratio(g)
    above = sum(s >= r for s in sims) / len(sims) if sims else None
    lo, hi = (sims[int(draws * 0.05)], sims[int(draws * 0.95)]) if sims else (None, None)
    rare = above is not None and (above < 0.05 or above > 0.95)
    per = [{"대리점": a, "주문÷실적": X["orders"][a][half] / d["S"][a], "주문 건수": X["n_orders"][a][half]} for a in g]
    two = [{"대리점": a, "2년 주문÷실적": sum(X["orders"][a][h] for h in HALVES) / len(HALVES) / d["S"][a]} for a in g]
    return {"묶음": g, "곳 수": len(g), "반기": half, "주문÷실적": r, "무작위 같은 크기 중앙값": st.median(sims) if sims else None,
            "무작위 90% 범위": [lo, hi], "무작위가 이 값 이상일 확률": above,
            "판정": "드묾 — 확인할 거리" if rare else "표본 오차 범위 — 신호로 쓰지 않음",
            "대리점별": per, "2년 합계 비율(믿을 수 있는 값)": two,
            "설명": "대리점 주문은 반기 몇 건뿐이라 한두 건에 비율이 크게 흔들림. 믿을 수 있는 건 2년 합계(기준선 0.23~0.28)"}
