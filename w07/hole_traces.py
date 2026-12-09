"""구멍의 흔적 계산 — 조작을 넣으면 데이터의 어디가 얼마나 움직이는지 (12/09, 2 규칙 검증 AI 추천의 근거).

5 정책 선택의 진단 카드 자리에 해당한다: 사람이 정한 조작(w07.policy_holes) → 코드가 구멍 계산 → **코드가 흔적 계산(이 파일)**
→ AI가 흔적을 근거로 규칙 묶음 추천(w07.rule_agent) → 코드 채점(hole_rules.Exam.score) → 마스터관리담당 채택.

흔적 = 구멍(조작)마다 × 조건 재료(hole_rules.FEATURES)마다, 효과가 난 시도에서 가담 대리점의 값이
    움직인 비율: 조작 전보다 그 재료의 방향(커짐·작아짐)으로 움직인 시도의 비율
    정상 밖 비율: 조작 전에는 정상 범위 안이었는데 조작 뒤 정상 범위(손대지 않은 실제 데이터의 상위·하위 5% 선) 밖으로 나간 비율
    이동 크기: 움직인 양 ÷ 정상 데이터의 표준편차 (중앙값)
등급: 뚜렷(정상 밖 30% 이상) · 약함(정상 밖 10% 이상, 또는 절반 넘게 움직였지만 정상 범위 안) · 없음 · 계산 불가(구간 경계가 없는 정책)
정상 범위는 손대지 않은 1~6월 실제 데이터로만 긋는다. 정황이지 부정 판단이 아님(M6).
"""
from __future__ import annotations

import statistics as st
from typing import Optional

from . import hole_rules as HR

OUT_CLEAR, OUT_WEAK, MOVED_WEAK = 0.30, 0.10, 0.50
GRADES = ("뚜렷", "약함", "없음", "계산 불가")


def features() -> list[dict]:
    """흔적을 볼 재료 = 규칙 조각과 같은 FEATURES (이름·단위·식·방향)."""
    out = []
    for name, unit, e, opts in HR.FEATURES:
        up = opts[0][0] in (">", ">=")
        out.append(dict(name=name, unit=unit, expr=e, up=up))
    return out


def _owner(f: HR.Features, unit: str) -> dict[str, str]:
    return {a: u for u, ms in f.units[unit].items() for a in ms}


def _tail(xs: list[float], up: bool) -> Optional[float]:
    return HR._pct(xs, 0.95 if up else 0.05) if len(xs) >= 3 else None


def trace(exam: HR.Exam, key: str, ft: dict) -> dict:
    """구멍 하나 × 재료 하나."""
    gap = isinstance(ft["expr"], list) and ft["expr"][:1] == ["gap"]
    if gap and exam.bounds is None:
        return dict(feature=ft["name"], unit=ft["unit"], grade="계산 불가", note="이 정책에는 구간 경계가 없음")
    base = [v for v in exam.base.values(ft["unit"], ft["expr"]).values() if v is not None]
    line = _tail(base, ft["up"])
    sd = st.pstdev(base) if len(base) >= 2 else 0.0
    beyond = (lambda v: v > line) if ft["up"] else (lambda v: v < line)
    recs = exam.effective.get(key, [])
    moved = out = 0
    shifts = []
    for r in recs:
        fb, fa = exam.feat(r["honest"]), exam.feat(r["mod"])
        vb, va = fb.values(ft["unit"], ft["expr"]), fa.values(ft["unit"], ft["expr"])
        ob, oa = _owner(fb, ft["unit"]), _owner(fa, ft["unit"])
        m = o = False
        best = None
        for a in r["who"]:
            before = vb.get(ob.get(a)) if a in ob else None
            after = va.get(oa.get(a)) if a in oa else None
            if after is None:
                continue
            if before is not None:
                d = (after - before) if ft["up"] else (before - after)
                if d > 1e-9:
                    m = True
                    if sd:
                        best = max(best or 0.0, d / sd)
            elif line is not None and beyond(after):
                m = True            # 조작으로 새로 생긴 판정단위(새 대리점 등)
            if line is not None and beyond(after) and not (before is not None and beyond(before)):
                o = True
        moved += m
        out += o
        if best is not None:
            shifts.append(best)
    n = len(recs)
    ms, os_ = (moved / n, out / n) if n else (0.0, 0.0)
    grade = "뚜렷" if os_ >= OUT_CLEAR else "약함" if (os_ >= OUT_WEAK or ms > MOVED_WEAK) else "없음"
    return dict(feature=ft["name"], unit=ft["unit"], up=ft["up"], n=n, moved=ms, out=os_,
                shift=st.median(shifts) if shifts else 0.0, line=line, grade=grade)


def traces(exam: HR.Exam) -> dict:
    """구멍마다 재료별 흔적 (정상 밖 비율 높은 순) + 구멍의 흔적 등급(재료 중 가장 높은 등급)."""
    fts = features()
    out = {}
    for k in exam.holes["holes"]:
        rows = [trace(exam, k, ft) for ft in fts]
        rows.sort(key=lambda t: (GRADES.index(t["grade"]), -t.get("out", 0.0), -t.get("moved", 0.0)))
        top = min((GRADES.index(t["grade"]) for t in rows), default=2)
        out[k] = dict(rows=rows, grade=GRADES[min(top, 2)], n=len(exam.effective.get(k, [])))
    return out


def grade_of(tr: dict, key: str, feature: str) -> str:
    for t in (tr.get(key) or {}).get("rows", []):
        if t["feature"] == feature:
            return t["grade"]
    return "없음"


if __name__ == "__main__":   # python -X utf8 -m w07.hole_traces
    from . import policy_spec as PS
    for sp in (PS.SPEC_A, PS.SPEC_C):
        ex = HR.Exam(sp)
        print(f"\n[{sp['label']}]")
        for k, v in traces(ex).items():
            print(f"  {k} 흔적 {v['grade']} (효과 난 시도 {v['n']}회)")
            for t in v["rows"]:
                if t["grade"] == "계산 불가":
                    print(f"     {t['feature']}: 계산 불가")
                    continue
                print(f"     {t['feature']:<10} {t['grade']:<3} 정상 밖 {t['out']:.0%} · 움직임 {t['moved']:.0%} · 이동 {t['shift']:.1f}σ")
