"""정책 백테스트 — 지급 기준을 C안으로 바꾸면 지금 통제(지급 판정·부정 진단)가 어떻게 도는가 (원본 읽기만).

규칙·절차는 새로 만들지 않는다. 지금 엔진과 규칙 묶음을 그대로 두고 지급액만 바꿔 돌린다.
- 현행: 원본 청구 금액
- C안: 기본율(채널 매출총이익률 × 장려금 몫, w07.policy.Policy) × 그달 실적. 성장 가산은 넣지 않음

1) 지급 판정: w07.engine.evaluate (1~6월 실제 240건) — 표시(flag)별 건수, 임원 결재 대상, G-01 그룹 합산
2) 부정 진단: w07.rules_spec.run(RS001) — 검증 달마다 신호·의심 대리점 (7~12월은 가정 데이터)

실행: OPENBLAS_NUM_THREADS=1 python -X utf8 tools/policy_backtest.py
결과 문서: docs/발표/정책백테스트_결과.md
"""
from __future__ import annotations

import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from w07 import engine, policy  # noqa: E402
from w07 import rules_spec as R  # noqa: E402
from w07.loader import load_original  # noqa: E402

G01 = ("D-011", "D-024", "D-037")
BAND = (1_500_000, 2_000_000)
TESTS = ("2026-04", "2026-05", "2026-06", "2026-08", "2026-10", "2026-12")


def won(x: float) -> str:
    return f"{round(x):,}"


def payment(ds, label: str) -> None:
    res = engine.evaluate(ds)
    paid = sum(c.amount for c in res.claims if c.status != engine.STATUS_REJECTED)
    flags = Counter(f for c in res.claims for f in c.flags)
    print(f"\n### 지급 판정 — {label}\n")
    print(f"- 건수 {len(res.claims)}, 지급 대상 금액 합 {won(paid)}원")
    for f, n in flags.most_common():
        print(f"- {f}: {n}건")
    print(f"- 표시 없음: {sum(1 for c in res.claims if not c.flags)}건")
    ex = sorted({(c.period_ym, c.group_members, c.group_sum) for c in res.claims if engine.FLAG_EXEC in c.flags})
    print("- 임원 결재 대상: " + ", ".join(f"{p} {'·'.join(m)} {won(s)}" for p, m, s in ex))
    near = [r for r in ds.rebates if BAND[0] <= r.amount <= BAND[1]]
    print(f"- 한도 바로 아래(150만~200만원) {len(near)}건: {dict(Counter(r.agency_id for r in near))}")
    g = defaultdict(int)
    for r in ds.rebates:
        if r.agency_id in G01 and r.status != engine.STATUS_REJECTED:
            g[r.period_ym] += r.amount
    print("- G-01 월 합산: " + ", ".join(f"{p} {won(v)}" for p, v in sorted(g.items())))


def rules(label: str) -> None:
    print(f"\n### 부정 진단 RS-001 — {label}\n")
    print("| 검증 달 | R1 기준선 | 의심(신호 2개 이상) | 신호가 있는 대리점 |")
    print("|---|---|---|---|")
    for t in TESTS:
        R._run_cached.cache_clear()
        res = R.run(R.RS001, t)
        on = {a: [rid for rid, (_, ok, _) in x.items() if ok] for a, x in res["on"].items()}
        sig = ", ".join(f"{a} {'+'.join(v)}" for a, v in sorted(on.items()) if v)
        line = res["lines"].get("R1")
        print(f"| {t} | {line:.2f}% | {', '.join(sorted(res['flagged'])) or '-'} | {sig} |")


def main() -> None:
    rate = policy.Policy().rate()
    print(f"C안 기본율 {rate * 100:.2f}% (성장 가산 제외)")

    ds = load_original()
    payment(ds, "현행(청구 금액)")
    payment(replace(ds, rebates=tuple(replace(r, amount=round(r.sales * rate)) for r in ds.rebates)), "C안 금액")

    rules("현행(청구 금액)")
    m = R.data()["m"]
    for k, s in m["sales"].items():
        if k in m["rebate_amount"]:
            m["rebate_amount"][k] = round(s * rate)
            if s:
                m["rebate_rate"][k] = m["rebate_amount"][k] / s * 100
    rules("C안 금액")


if __name__ == "__main__":
    main()
