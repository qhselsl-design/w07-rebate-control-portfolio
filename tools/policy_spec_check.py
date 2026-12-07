"""동적 구조 1단계 확인 — 조합식으로 적은 A·B·C·D가 지금 계산(policy._card·_current)과 원 단위까지 같은지.

설계: docs/동적구조_설계.md §2.3·§9. 이어서 새 구조(구간제)를 코드 수정 없이 계산하고, 목록 밖 조합식은 거부되는지 본다.
실행: python -X utf8 tools/policy_spec_check.py
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from w07 import policy as P  # noqa: E402
from w07 import policy_spec as S  # noqa: E402


def diff(name: str, ref: dict, got: dict, agencies) -> int:
    worst = max(abs(ref.get(a, 0.0) - got.get(a, 0.0)) for a in agencies)
    off = sum(1 for a in agencies if round(ref.get(a, 0.0)) != round(got.get(a, 0.0)))
    tot_r, tot_g = sum(ref.values()), sum(got.values())
    print(f"  {name:<6} 합계 {tot_r:>14,.0f} vs {tot_g:>14,.0f}  최대 차이 {worst:.6f}원  원 단위 다른 대리점 {off}곳")
    return off


def main() -> None:
    d = P.load_data()
    ag = d["agencies"]
    bad = 0
    rate_a = d["tot_r"] / d["tot_s"]
    cases = [
        ("A 현행", S.SPEC_A, P._current(d), None),
        ("B 매출 정률", S.spec_b(d), P._card(d, P.Policy(base_rate=rate_a)), None),
        ("C 이익 연동 55.7%", S.SPEC_C, P._card(d, P.Policy()), None),
        ("D 이익 연동 50%", S.SPEC_D, P._card(d, P.Policy(share=0.50)), None),
        ("C 대리점 따로 판정", dict(S.SPEC_C, unit="agency"), P._card(d, P.Policy(), by_group=False), None),
        ("C 보류 90일", S._linked("C90", share=P.SHARE, hold_days=90), P._card(d, P.Policy(hold_days=90)), None),
    ]
    print("[1] 지금 계산과 대조")
    for name, spec, ref, _ in cases:
        got = S.evaluate(spec, d)
        print(f"- {name}")
        bad += diff("지급", ref["pay"], got["pay"], ag)
        bad += diff("6월분", ref["june"], got["june"], ag)
        if "hold" in ref:
            bad += diff("보류", ref["hold"], got["hold"], ag)
        if "bonus" in ref:
            bad += diff("가산", ref["bonus"], got["parts"]["bonus"], ag)
    print(f"→ 원 단위 불일치 합계 {bad}건")

    print("\n[2] 새 구조: 그룹 합산 분기 구간제 (조합식만 바꿈, 코드 수정 없음)")
    c = S.evaluate(S.SPEC_C, d)
    units = S.units_of(d, "group")
    q = sorted(sum(d["sales"][a][m] for a in ms for m in P.PERIODS) / 2 for ms in units.values())
    bounds = [q[len(q) // 4], q[len(q) // 2], q[3 * len(q) // 4]]  # 판정단위 분기 평균 실적 사분위
    t = S.evaluate(S.tiered_example(bounds), d)
    print(f"  구간 경계(분기 평균 실적): {', '.join(f'{b:,.0f}' for b in bounds)}원, 구간 차이 1%p")
    print(f"  반기 총액 C {sum(c['pay'].values()):,.0f}원 → 구간제 {sum(t['pay'].values()):,.0f}원")
    up = sum(1 for a in ag if t["pay"][a] > c["pay"][a] + 0.5)
    dn = sum(1 for a in ag if t["pay"][a] < c["pay"][a] - 0.5)
    print(f"  C 대비 오르는 대리점 {up}곳, 내리는 대리점 {dn}곳")

    print("\n[3] 목록 밖 조합식은 거부")
    tries = {
        "없는 재료(반품)": dict(S.SPEC_A, pay=[{"id": "x", "amount": ["mat", "returns", "H1"], "split": 1}]),
        "없는 연산(exec)": dict(S.SPEC_A, pay=[{"id": "x", "amount": ["exec", "import os"], "split": 1}]),
        "없는 기간(2026-09)": dict(S.SPEC_A, pay=[{"id": "x", "amount": ["mat", "sales", "2026-09"], "split": 1}]),
        "정의 안 된 이름": dict(S.SPEC_A, pay=[{"id": "x", "amount": ["ref", "rate"], "split": 1}]),
    }
    for name, sp in tries.items():
        try:
            S.check(sp)
            print(f"  {name}: 통과됨 (문제)")
        except S.SpecError as e:
            print(f"  {name}: 거부 — {e}")


if __name__ == "__main__":
    main()
