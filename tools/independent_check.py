"""독립 재계산 (J13 S3 버그 대책 ②, 결정목록 C2 B안).

엔진(w07/)을 전혀 쓰지 않고 원본 CSV에서 6월 미지급 건을 다시 분류한다. 엔진과 **계산 방법을 다르게** 했다.
- 엔진: 모든 쌍의 연결을 만든 뒤 Union-Find로 그룹 → 그룹 합산
- 여기: 대리점마다 "2개 이상 같은 상대"를 직접 세고, 상대의 상대를 계속 따라가며(너비 우선) 그룹을 넓힘
같은 함수를 두 번 부르면 같은 오답이 나오므로(재검사로 못 잡는 버그), 다른 방법으로 같은 답이 나오는지 본다.

정상(J10/G9) = 아래 표시가 하나도 없는 건
  관련자(2개 이상 일치 상대가 있음) / 영업임원(그룹 월 합산 > 200만원) / 90일 초과 연체(그룹) /
  입금계좌 정황(귀속월 말일까지 입금 중, 내 계좌가 아닌 다른 대리점 계좌로 들어온 것 — 낸 쪽과 계좌 주인 모두) /
  장려금 대상 아님
실행: python tools/independent_check.py
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
# 엔진(loader)과 독립적으로 찾는다: 데이터룸 04_원본데이터, 없으면 저장소 사본 data/original
ROOT = next((p / "04_원본데이터" for p in [APP, *APP.parents] if (p / "04_원본데이터").is_dir()), APP / "data" / "original")
C = ROOT / "01_corevia"
PERIOD = "2026-06"
PERIOD_END = "2026-06-30"
LIMIT = 2_000_000
OVERDUE = 90  # [가정 G5]


def rows(rel: str) -> list[dict]:
    with open(C / rel, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def classify(period: str = PERIOD, period_end: str = PERIOD_END) -> dict[str, dict]:
    agencies = {a["agency_id"]: a for a in rows("master/m_agency_cv.csv") if a["registered_date"] <= period_end}
    rebates = rows("sales/sales_rebate_payment_cv.csv")
    ar = rows("financials/fin_ar_aging_cv.csv")
    deposits = rows("financials/fin_collection_history_cv.csv")

    # 1) 대리점마다 2개 이상 같은 상대 (직접 세기)
    keys = ("representative_name", "address", "bank_account_no")
    partners = {aid: set() for aid in agencies}
    for aid, a in agencies.items():
        for bid, b in agencies.items():
            if aid != bid and sum(a[k] == b[k] for k in keys) >= 2:
                partners[aid].add(bid)

    # 2) 상대의 상대를 계속 따라가 그룹 넓히기
    def group(aid: str) -> set[str]:
        seen, todo = {aid}, [aid]
        while todo:
            for p in partners[todo.pop()]:
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
        return seen

    # 3) 귀속월 합산 (반려 제외)
    month_amount = {}
    for r in rebates:
        if r["period_ym"] == period and r["approval_status"] != "반려":
            month_amount[r["agency_id"]] = month_amount.get(r["agency_id"], 0) + int(r["rebate_amount_krw"])

    # 4) 90일 초과 연체 대리점
    overdue = {x["agency_id"] for x in ar if x["agency_id"] != "NONE" and int(x["aging_days"]) > OVERDUE}

    # 5) 입금계좌 정황: 귀속월 말일까지, 내 계좌가 아닌 '다른 대리점의 정산계좌'로 들어온 입금
    owner_of = {}
    for aid, a in agencies.items():
        owner_of.setdefault(a["bank_account_no"], set()).add(aid)
    deposit_flag = set()
    for d in deposits:
        if d["deposit_date"] > period_end or d["agency_id"] not in agencies:
            continue
        if d["bank_account_no"] == agencies[d["agency_id"]]["bank_account_no"]:
            continue
        owners = owner_of.get(d["bank_account_no"], set()) - {d["agency_id"]}
        if owners:
            deposit_flag |= owners | {d["agency_id"]}

    out = {}
    for r in rebates:
        if r["period_ym"] != period or r["approval_status"] != "미지급":
            continue
        aid = r["agency_id"]
        g = group(aid)
        total = sum(month_amount.get(m, 0) for m in g)
        reasons = []
        if len(g) > 1:
            reasons.append("관련자")
        if total > LIMIT:
            reasons.append("영업임원")
        if g & overdue:
            reasons.append("90일초과연체")
        if aid in deposit_flag:
            reasons.append("입금계좌정황")
        if agencies[aid]["rebate_eligible"] != "True":
            reasons.append("대상아님")
        out[r["rebate_id"]] = {"agency": aid, "amount": int(r["rebate_amount_krw"]), "group": sorted(g),
                               "group_sum": total, "reasons": reasons}
    return out


def main() -> int:
    res = classify()
    normal = sorted(k for k, v in res.items() if not v["reasons"])
    print(f"6월 미지급 {len(res)}건 → 정상 {len(normal)}건 {sum(res[k]['amount'] for k in normal):,}원, "
          f"예외 {len(res) - len(normal)}건")
    print("정상:", ", ".join(normal))
    for k, v in sorted(res.items()):
        if v["reasons"]:
            print(f"  예외 {k} {v['agency']} {v['amount']:,} 그룹 {'·'.join(v['group'])} 합산 {v['group_sum']:,} "
                  f"→ {', '.join(v['reasons'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
