"""규칙 백테스트 (1~6월 실제 데이터, 원본 읽기만) — 최종 발표 2장 전처리 ②, 핵심 확장 ③.

지난 기간으로 기준값을 정하고, 처음 보는 다음 달에 적용해 본다. 학습 기간을 늘려 가는 방식:
  1~3월 → 4월, 1~4월 → 5월, 1~5월 → 6월 (검증 3회)

순환 논리를 막는 규칙: 기준값은 **분포 공식으로만** 정한다. G-01(D-011·024·037)은 기준을 정할 때 보지 않고,
결과에서 "몇 월에 처음 잡았나"를 확인하는 데만 쓴다.

검사하는 규칙
- R1 장려율 이탈: 이번 달 장려율 > 기준선. 기준선 후보 4가지
    F1 평균+2σ / F2 상위 5% / F3 중앙값+3×MAD / F4 튀는 대리점을 빼고 평균+2σ(반복). 누적 판정도 본다
- R2 한도 근접: 이번 달 장려금이 150만~200만원 AND 지난 기간에 같은 구간이 k회 이상 (k=1, 2)
- R3 식별정보 일치: 원본 M3(2개 이상 일치, 전이 연결) vs 보완(1개 일치라도 다른 신호가 겹치면 의심)
- R4 신호 겹침(1장 부정 의심 정의): 장려율·한도 근접·식별정보 1개 이상 일치·대납 입금 중 2개 이상 (달별 vs 누적)

C(연체 예측)는 실제 데이터로 하지 않는다: 채권 파일이 6/30 미결 목록뿐이고, 입금이 청구보다 앞서거나
(예: DP-00002 2/4 입금 → 6/16 청구 AR-D00077) 청구액−입금액이 잔액과 맞지 않아 달별 미회수 상태를 되살릴 수 없다.

실행: python tools/rule_backtest.py   (결과는 마크다운으로 표준 출력)
"""
from __future__ import annotations

import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from w07 import engine  # noqa: E402
from w07.loader import load_original  # noqa: E402

G01 = {"D-011", "D-024", "D-037"}  # 결과 확인용으로만 쓴다
MONTHS = [f"2026-{m:02d}" for m in range(1, 7)]
WINDOWS = [(MONTHS[:k], MONTHS[k]) for k in (3, 4, 5)]
BAND = (1_500_000, 2_000_000)


def pct(values, q):
    s = sorted(values)
    i = (len(s) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


def trimmed_line(items):
    """F4: 평균+2σ로 선을 긋고, 학습 기간 평균 장려율이 선을 넘는 대리점을 빼고 다시 긋기를 멈출 때까지 반복.

    정답(G-01)을 쓰지 않는다. 규칙 스스로 튀는 대리점을 걸러 내 '정상 분포'로 선을 긋는다.
    """
    excluded: set[str] = set()
    while True:
        rates = [v for a, v in items if a not in excluded]
        line = st.mean(rates) + 2 * st.pstdev(rates)
        by_agency = defaultdict(list)
        for a, v in items:
            by_agency[a].append(v)
        new = {a for a, vs in by_agency.items() if st.mean(vs) > line}
        if new <= excluded:
            return line, excluded
        excluded |= new


def thresholds(items):
    rates = [v for _, v in items]
    med = st.median(rates)
    mad = st.median(abs(r - med) for r in rates) * 1.4826
    return {
        "F1 평균+2σ": st.mean(rates) + 2 * st.pstdev(rates),
        "F2 상위 5%": pct(rates, 0.95),
        "F3 중앙값+3MAD": med + 3 * mad,
        "F4 튀는 대리점 빼고 평균+2σ": trimmed_line(items)[0],
    }


def fmt_ids(ids):
    ids = sorted(ids)
    if not ids:
        return "-"
    return ", ".join(f"**{a}**" if a in G01 else a for a in ids)


def main():
    d = load_original()
    rb = [r for r in d.rebates if r.sales]
    rate = {(r.agency_id, r.period_ym): r.amount / r.sales * 100 for r in rb}
    amt = {(r.agency_id, r.period_ym): r.amount for r in rb}
    master = {a.agency_id: a for a in d.agencies}
    links, near = engine.build_links(master)
    groups = engine.build_groups(master, links)
    in_group = {m for g in groups for m in g.members}
    id_touch = {x for l in links for x in (l.a, l.b)} | {x for n in near for x in (n.a, n.b)}

    out = ["# 규칙 백테스트 결과 (1~6월 실제 데이터)", "",
           "학습 기간을 늘려 가며 기준값을 정하고 다음 달에 첫 적용. **굵게** = G-01(기준을 정할 때 보지 않음).", ""]

    # ---------------- R1
    out += ["## R1 장려율 이탈", "", "| 학습 → 검증 | 공식 | 기준선 | 검증 달 경보 | G-01 아닌 경보 |", "|---|---|---|---|---|"]
    r1_hits = defaultdict(dict)  # formula -> test month -> set
    lines = {}
    for train, test in WINDOWS:
        tr = [(a, v) for (a, p), v in rate.items() if p in train]
        lines[test] = thresholds(tr)
        for name, th in lines[test].items():
            hit = {a for (a, p), v in rate.items() if p == test and v > th}
            r1_hits[name][test] = hit
            out.append(f"| {train[0][5:]}~{train[-1][5:]}월 → {test[5:]}월 | {name} | {th:.2f}% | {fmt_ids(hit)} | {len(hit - G01)} |")
    # 누적 판정: 검증 달까지 대리점 평균 장려율 > F4 선 (달마다 흔들림을 줄인다)
    out += ["", "누적 판정 — 검증 달까지의 대리점 평균 장려율이 F4 선을 넘으면 경보:", "",
            "| 검증 달 | F4 선 | 경보 | G-01 아닌 경보 | 빼고 그은 대리점(규칙이 스스로 고름) |", "|---|---|---|---|---|"]
    r1_cum = {}
    for train, test in WINDOWS:
        seen = train + [test]
        avg = {a: st.mean(v for (b, p), v in rate.items() if b == a and p in seen) for a in {a for a, _ in rate}}
        line, excl = trimmed_line([(a, v) for (a, p), v in rate.items() if p in train])
        r1_cum[test] = {a for a, v in avg.items() if v > line}
        out.append(f"| {test[5:]}월 | {line:.2f}% | {fmt_ids(r1_cum[test])} | {len(r1_cum[test] - G01)} | {fmt_ids(excl)} |")
    # G-01이 기준선을 얼마나 끌어올리나 (참고)
    tr = [(a, v) for (a, p), v in rate.items() if p in MONTHS[:5]]
    tr_wo = [(a, v) for (a, v) in tr if a not in G01]
    w, wo = thresholds(tr), thresholds(tr_wo)
    out += ["", "참고: 1~5월 기준선이 G-01 포함/제외로 얼마나 바뀌나 (튀는 값에 덜 흔들리는 공식이 낫다)", "",
            "| 공식 | 포함 | 제외 | 차이 |", "|---|---|---|---|"]
    out += [f"| {k} | {w[k]:.2f}% | {wo[k]:.2f}% | {w[k] - wo[k]:+.2f}%p |" for k in w]

    # ---------------- R2
    out += ["", "## R2 한도 근접 (150만~200만원)", "",
            "검증 달 장려금이 구간 안 AND 학습 기간에 같은 구간 k회 이상", "",
            "| 학습 → 검증 | k=1 경보 | k=2 경보 |", "|---|---|---|"]
    r2_hits = {}
    for train, test in WINDOWS:
        cnt = Counter(a for (a, p), v in amt.items() if p in train and BAND[0] <= v < BAND[1])
        now = {a for (a, p), v in amt.items() if p == test and BAND[0] <= v < BAND[1]}
        k1 = {a for a in now if cnt[a] >= 1}
        k2 = {a for a in now if cnt[a] >= 2}
        r2_hits[test] = k1
        out.append(f"| {train[0][5:]}~{train[-1][5:]}월 → {test[5:]}월 | {fmt_ids(k1)} | {fmt_ids(k2)} |")
    over = sum(1 for v in amt.values() if v > engine.THRESHOLD_KRW)
    out += ["", f"참고: 6개월 240건 중 200만원 초과는 {over}건 — 원본 결재 규칙(M2)만으로는 임원 결재가 한 번도 생기지 않는다."]

    # ---------------- R3
    out += ["", "## R3 식별정보 일치", "",
            f"- 원본 M3(2개 이상, 전이 연결) 그룹: {', '.join(fmt_ids(g.members) for g in groups)}",
            "- 1개만 일치하는 쌍: " + "; ".join(f"{fmt_ids((n.a, n.b))} ({'·'.join(n.matched)})" for n in near)]

    deposits_other = {e.payer_agency for e in engine.deposit_evidence(master, d.deposits, engine.period_end(MONTHS[-1]))}

    # ---------------- R4
    out += ["", "## R4 신호 겹침 (2개 이상 → 부정 의심 후보)", "",
            "신호 4개: 장려율 이탈 · 한도 근접 · 식별정보 1개 이상 일치 · 등록 계좌와 다른 입금(검증 달 말까지)", "",
            "- 달별: 이번 달 신호만 (장려율 F1 월 판정, 한도 근접 k=1)",
            "- 누적: 검증 달까지 쌓인 신호 (장려율 누적 판정, 한도 근접 누적 2회 이상)", "",
            "| 검증 달 | 방식 | 신호 2개 이상 | 신호 1개(의심으로 올리지 않음) |", "|---|---|---|---|"]
    for train, test in WINDOWS:
        dep = {e.payer_agency for e in engine.deposit_evidence(master, d.deposits, engine.period_end(test))}
        band_cum = Counter(a for (a, p), v in amt.items() if p in train + [test] and BAND[0] <= v < BAND[1])
        for mode, r1s, r2s in (("달별", r1_hits["F1 평균+2σ"][test], r2_hits[test]),
                               ("누적", r1_cum[test], {a for a, c in band_cum.items() if c >= 2})):
            sig = Counter({a: (a in r1s) + (a in r2s) + (a in id_touch) + (a in dep) for a in master})
            two = {a for a, n in sig.items() if n >= 2}
            one = {a for a, n in sig.items() if n == 1}
            out.append(f"| {test[5:]}월 | {mode} | {fmt_ids(two)} | {fmt_ids(one)} |")

    # 보완 M3: 1개 일치 + 다른 신호
    out += ["", "R3 보완안(1개 일치 + 다른 신호 1개 이상) 결과:"]
    for n in near:
        others = []
        for x in (n.a, n.b):
            o = []
            if any(x in r1_cum[t] for _, t in WINDOWS):
                o.append("장려율 이탈")
            if any(x in r2_hits[t] for _, t in WINDOWS):
                o.append("한도 근접")
            if x in deposits_other:
                o.append("대납")
            others.append(f"{x}: {'·'.join(o) or '없음'}")
        verdict = "의심 후보" if any(": 없음" not in s for s in others) else "올리지 않음(동명이인 가능)"
        out.append(f"- {fmt_ids((n.a, n.b))} → {verdict} ({'; '.join(others)})"
                   + (" — 원본 M3로도 이미 그룹(전이 연결)" if {n.a, n.b} <= in_group else ""))

    print("\n".join(out))


if __name__ == "__main__":
    main()
