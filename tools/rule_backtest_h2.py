"""규칙 백테스트 — 7~12월 [가정] 데이터에 적용 (정답표를 열기 전).

1~6월 실제 데이터로 정해 커밋(363b4c9)해 둔 규칙을 **고치지 않고** 7~12월에 적용한다.
학습 기간을 늘려 가는 방식: 1~6월 → 7월, 1~7월 → 8월, … 1~11월 → 12월.
정답표(저장소 밖 봉인)는 이 스크립트에서 읽지 않는다. 채점은 따로 한다.

B. 부정 의심 (고정 규칙, `tools/rule_backtest.py`와 같은 정의)
  - 장려율 이탈: 검증 달까지 대리점 평균 장려율 > F4 선(튀는 대리점을 빼고 평균+2σ, 학습 기간으로 계산)
  - 한도 근접: 검증 달까지 150만~200만원 구간 2회 이상
  - 식별정보: 검증 달 말 기준 마스터에서 다른 대리점과 1개 이상 일치 (앞날의 변경은 보지 않음)
  - 대납: 검증 달 말까지 등록 계좌와 다른, 다른 대리점 계좌에서 들어온 입금
  - 신호 2개 이상 → 부정 의심 후보, 1개 → 올리지 않음

다음 달 연체 예측(C)은 뺐다(12/6): 60일 넘게 연체된 대리점이 한 달 더 안 내면 저절로 90일을 넘는,
날짜 계산으로 나오는 결과라 규칙 개선의 근거가 되지 않는다.

실행: python tools/rule_backtest_h2.py   (마크다운 표준 출력)
"""
from __future__ import annotations

import csv
import statistics as st
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "tools"))

from rule_backtest import BAND, trimmed_line  # noqa: E402  1~6월에 확정한 정의를 그대로 쓴다
from w07 import engine  # noqa: E402
from w07.loader import _agency_from_row, load_original  # noqa: E402
from w07.models import Deposit  # noqa: E402

H2 = APP / "data" / "scenario" / "2026H2"
MONTHS = [f"2026-{m:02d}" for m in range(1, 13)]
TESTS = MONTHS[6:]
FIELD = {"representative_name": "representative", "address": "address", "bank_account_no": "bank_account"}


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def d_(s):
    return None if s in ("", "NONE") else date.fromisoformat(s)


def fmt(ids):
    return ", ".join(sorted(ids)) if ids else "-"


def load():
    h1 = load_original()
    master_end = {r["agency_id"]: _agency_from_row(r, date.fromisoformat(r["registered_date"]), "가정")
                  for r in read(H2 / "m_agency_h2.csv")}
    changes = sorted(read(H2 / "m_agency_change_h2.csv"), key=lambda r: r["changed_date"], reverse=True)

    def master_at(day):
        m = dict(master_end)
        for c in changes:  # 12/31 값에서 거꾸로, day 뒤의 변경을 되돌린다
            if date.fromisoformat(c["changed_date"]) > day:
                m[c["agency_id"]] = replace(m[c["agency_id"]], **{FIELD[c["field"]]: c["old_value"]})
        return {a: x for a, x in m.items() if x.valid_from <= day}

    rebates = [(r.agency_id, r.period_ym, r.sales, r.amount, r.status) for r in h1.rebates]
    rebates += [(r["agency_id"], r["period_ym"], int(r["sales_performance_krw"]), int(r["rebate_amount_krw"]),
                 r["approval_status"]) for r in read(H2 / "sales_rebate_payment_h2.csv")]
    deposits = list(h1.deposits) + [
        Deposit(r["deposit_id"], r["agency_id"], date.fromisoformat(r["deposit_date"]), int(r["amount_krw"]),
                r["bank_account_no"], r["matched_ar_id"]) for r in read(H2 / "fin_collection_history_h2.csv")]
    return master_at, rebates, deposits


def signals(master_at, rebates, deposits, test):
    """검증 달 하나의 신호 (학습 = 그 앞 달 전부). 앱 '2 규칙 검증' 화면도 이 함수를 쓴다."""
    rate = {(a, p): amt / s * 100 for a, p, s, amt, _ in rebates if s}
    amt = {(a, p): x for a, p, _, x, _ in rebates}
    train = MONTHS[:MONTHS.index(test)]
    seen = train + [test]
    end = engine.period_end(test)
    master = master_at(end)
    line, _ = trimmed_line([(a, v) for (a, p), v in rate.items() if p in train])
    by_a = defaultdict(list)
    for (a, p), v in rate.items():
        if p in seen:
            by_a[a].append(v)
    avg = {a: st.mean(vs) for a, vs in by_a.items()}
    r1 = {a for a, v in avg.items() if v > line}
    band = Counter(a for (a, p), v in amt.items() if p in seen and BAND[0] <= v < BAND[1])
    r2 = {a for a, c in band.items() if c >= 2}
    links, near = engine.build_links(master)
    idm = {x for l in links for x in (l.a, l.b)} | {x for n in near for x in (n.a, n.b)}
    dep = {e.payer_agency for e in engine.deposit_evidence(master, deposits, end)}
    sig = Counter({a: (a in r1) + (a in r2) + (a in idm) + (a in dep) for a in master})
    return {"train": train, "line": line, "avg": avg, "band": band, "r1": r1, "r2": r2, "idm": idm, "dep": dep,
            "links": links, "near": near, "two": {a for a, n in sig.items() if n >= 2},
            "one": {a for a, n in sig.items() if n == 1}, "sig": sig}


def part_b(master_at, rebates, deposits):
    out = ["## B. 부정 의심 (1~6월에 확정한 규칙 그대로)", "",
           "| 학습 → 검증 | 장려율 선 | 장려율 이탈 | 한도 근접 2회+ | 식별정보 일치 | 대납 | **신호 2개 이상** | 신호 1개 |",
           "|---|---|---|---|---|---|---|---|"]
    first = {}
    for test in TESTS:
        x = signals(master_at, rebates, deposits, test)
        for a in x["two"]:
            first.setdefault(a, test)
        out.append(f"| ~{x['train'][-1][5:]}월 → {test[5:]}월 | {x['line']:.2f}% | {fmt(x['r1'])} | {fmt(x['r2'])} | "
                   f"{fmt(x['idm'])} | {fmt(x['dep'])} | **{fmt(x['two'])}** | {fmt(x['one'])} |")
    out += ["", "부정 의심 후보로 처음 올라간 달 (채점 때 정답표와 맞춰 본다):", "",
            "| 대리점 | 처음 올라간 달 |", "|---|---|"]
    out += [f"| {a} | {m[5:]}월 |" for a, m in sorted(first.items(), key=lambda x: (x[1], x[0]))]
    return out, first


def main():
    master_at, rebates, deposits = load()
    out = ["# 규칙 백테스트 — 7~12월 [가정] 데이터 (정답표 열기 전)", "",
           "1~6월에 확정한 규칙(커밋 363b4c9)을 고치지 않고 적용. 데이터는 가정(`data/scenario/2026H2/`).", ""]
    b, _ = part_b(master_at, rebates, deposits)
    out += b
    print("\n".join(out))


if __name__ == "__main__":
    main()
