"""동적 구조 0단계 확인 — 조작을 1~6월 실제 데이터에 넣고 A(현행)·C(이익 연동) 계산식으로 이득을 비교한다.

설계: docs/동적구조_설계.md §9 0단계. 정책마다 '돈이 되는 조작(구멍)'이 다르게 나오는지 본다.
원본은 읽기만 하고, 조작은 사본에만 한다. G-01(D-011·024·037)은 대상에서 뺀다.

조작
- M1 청구액 부풀리기: 그 대리점 6개월 청구액 × (1+x)
- M2 시점 옮기기: 3월 매출(과 청구) x만큼을 4월로 (분기 경계 넘기기)
- M4 새로 등록해 나누기: 4~6월 매출(과 청구) x만큼을 4월에 새로 등록한 대리점으로 (식별정보 일치 없음 → 따로 판정)
- M5 관련자 숨기기: 무작위 두 곳이 실제로는 관련자(그룹)일 때, 그룹으로 판정 vs 따로 판정 (x 없음)

지표
- 이득 = 조작에 가담한 대리점들의 반기 지급액 합 변화 (원)
- A만: 임원 결재 대상 금액 변화 = 판정단위 월 합산이 200만원 초과인 달의 청구액 합 (줄면 결재 회피)
- C만: 6월 보류액 변화 (지급 시점 이동이라 이득과 따로 셈)

실행: python -X utf8 tools/dynamic_step0.py
"""
from __future__ import annotations

import copy
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from w07 import engine, policy  # noqa: E402

G01 = {"D-011", "D-024", "D-037"}
SIZES = (0.05, 0.10, 0.20)
TRIALS = 30
NEW = "D-NEW"


def clone(d: dict) -> dict:
    c = dict(d)
    c["sales"] = defaultdict(lambda: defaultdict(int), {a: defaultdict(int, v) for a, v in d["sales"].items()})
    c["rebate"] = defaultdict(lambda: defaultdict(int), {a: defaultdict(int, v) for a, v in d["rebate"].items()})
    c["unit_of"] = dict(d["unit_of"])
    c["agencies"] = list(d["agencies"])
    c["ar_maxage"] = defaultdict(int, d["ar_maxage"])
    c["ar_due"] = defaultdict(int, d["ar_due"])
    return c


def pay_a(d: dict) -> dict:
    return {a: sum(d["rebate"][a][ym] for ym in policy.PERIODS) for a in d["agencies"]}


def exec_amount(d: dict) -> int:
    """A: 판정단위(그룹) 월 합산 청구가 200만원 초과인 달의 청구액 합 = 임원 결재를 거치는 금액."""
    tot = 0
    for ym in policy.PERIODS:
        units = defaultdict(int)
        for a in d["agencies"]:
            units[d["unit_of"][(a, ym)]] += d["rebate"][a][ym]
        tot += sum(v for v in units.values() if v > engine.THRESHOLD_KRW)
    return tot


def pay_c(d: dict) -> tuple[dict, dict]:
    card = policy._card(d, policy.Policy())
    return card["pay"], card["hold"]


def measure(base: dict, mod: dict, who: list[str]) -> dict:
    pa0, pa1 = pay_a(base), pay_a(mod)
    (pc0, h0), (pc1, h1) = pay_c(base), pay_c(mod)
    s = lambda p: sum(p.get(a, 0.0) for a in who)  # noqa: E731
    return dict(gain_a=s(pa1) - s(pa0), gain_c=s(pc1) - s(pc0),
                exec_a=exec_amount(mod) - exec_amount(base), hold_c=s(h1) - s(h0))


def m1(d, a, x):
    m = clone(d)
    for ym in policy.PERIODS:
        m["rebate"][a][ym] = round(m["rebate"][a][ym] * (1 + x))
    return m, [a], sum(d["rebate"][a].values()) * x


def m2(d, a, x):
    m = clone(d)
    s, r = round(d["sales"][a]["2026-03"] * x), round(d["rebate"][a]["2026-03"] * x)
    m["sales"][a]["2026-03"] -= s
    m["sales"][a]["2026-04"] += s
    m["rebate"][a]["2026-03"] -= r
    m["rebate"][a]["2026-04"] += r
    return m, [a], s


def m4(d, a, x):
    m = clone(d)
    m["agencies"].append(NEW)
    moved = 0
    for ym in policy.PERIODS:
        m["unit_of"][(NEW, ym)] = NEW
        if ym in policy.Q2:
            s, r = round(d["sales"][a][ym] * x), round(d["rebate"][a][ym] * x)
            m["sales"][a][ym] -= s
            m["sales"][NEW][ym] += s
            m["rebate"][a][ym] -= r
            m["rebate"][NEW][ym] += r
            moved += s
    return m, [a, NEW], moved


def m5(d, a, b):
    """정직한 상태 = a·b 한 그룹. 조작 = 그룹을 숨겨 따로 판정."""
    honest = clone(d)
    gid = f"HID-{a}-{b}"
    for ym in policy.PERIODS:
        honest["unit_of"][(a, ym)] = gid
        honest["unit_of"][(b, ym)] = gid
    hidden = clone(d)  # 원본에서 둘은 따로 판정
    return honest, hidden, [a, b]


def summarize(name: str, rows: list[dict], moved: list[float]) -> None:
    def line(key, label):
        v = [r[key] for r in rows]
        pos = sum(1 for x in v if x > 0.5)
        neg = sum(1 for x in v if x < -0.5)
        print(f"  {label:<22} 늘어남 {pos:>3}/{len(v)}  줄어듦 {neg:>3}/{len(v)}  평균 {st.mean(v):>12,.0f}원  "
              f"최대 {max(v):>12,.0f}원")
    print(f"\n[{name}] 시도 {len(rows)}회" + (f", 옮기거나 부풀린 금액 평균 {st.mean(moved):,.0f}원" if moved else ""))
    line("gain_a", "A 현행 지급액")
    line("exec_a", "A 임원 결재 대상 금액")
    line("gain_c", "C 이익 연동 지급액")
    line("hold_c", "C 6월 보류액")
    if moved and any(moved):
        per_a = st.mean(r["gain_a"] / mv * 1e6 for r, mv in zip(rows, moved) if mv)
        per_c = st.mean(r["gain_c"] / mv * 1e6 for r, mv in zip(rows, moved) if mv)
        print(f"  100만원당 이득          A {per_a:>10,.0f}원   C {per_c:>10,.0f}원")


def main() -> None:
    d = policy.load_data()
    rng = random.Random(20261207)
    pool = [a for a in d["agencies"] if a not in G01 and sum(d["sales"][a].values()) > 0]
    print(f"대상 대리점 {len(pool)}곳 (G-01 제외), 조작마다 크기 {SIZES} × {TRIALS}회")

    for name, fn in (("M1 청구액 부풀리기", m1), ("M2 3월→4월 시점 옮기기", m2), ("M4 4월 새로 등록해 나누기", m4)):
        rows, moved = [], []
        for x in SIZES:
            for _ in range(TRIALS):
                a = rng.choice(pool)
                mod, who, mv = fn(d, a, x)
                rows.append(measure(d, mod, who))
                moved.append(mv)
        summarize(name, rows, moved)

    rows = []
    for _ in range(TRIALS * len(SIZES)):
        a, b = rng.sample(pool, 2)
        honest, hidden, who = m5(d, a, b)
        rows.append(measure(honest, hidden, who))
    summarize("M5 관련자 숨기기 (그룹 → 따로)", rows, [])


if __name__ == "__main__":
    main()
