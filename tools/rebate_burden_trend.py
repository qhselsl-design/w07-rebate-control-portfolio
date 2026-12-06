"""전처리 ① — 장려금이 회사에 남는 이익의 몇 %인가, 원가 추세대로면 어디까지 가나 (원본 읽기만).

원본은 장려금을 '매출 대비 장려율'로만 보여 준다. 그런데 원가는 제품 단위(손익계산서), 장려금은 대리점 단위,
대리점의 제품 구성은 주문 파일에만 있어서 어느 부서 자료에도 '대리점에서 회사에 남는 이익'이 없다.
세 자료를 대리점 단위로 합쳐 장려금을 이익 대비로 다시 본다.

계산
- 반기별 제품 매출총이익률(GPM) = 손익계산서 Σ매출총이익 / Σ매출 (2024H1 ~ 2026H1, 반기 5개)
- 대리점 제품 구성비 = 대리점 주문(agency_id ≠ NONE) 전 기간 주문 금액 구성비
  · 주문 파일은 표본이라 금액이 아니라 구성비로만 쓴다. 구성은 기간 내내 같다고 둔다
- 대리점 매출총이익률(반기) = Σ 제품 구성비 × 제품 GPM(반기)
- 추세: 반기 5개에 직선(최소제곱)을 맞춰 2026H2 ~ 2027H2로 연장 (환율·원료 단가 추세가 이어진다는 가정)
- 장려율 고정: 2026 상반기 실제 평균 장려율(장려금 ÷ 실적)을 그대로 둘 때 장려금 ÷ 이익, 회사 몫(GPM − 장려율)
- 이익 연동: 2024H1의 장려금 ÷ 이익 비율을 유지하도록 장려율을 맞출 때의 장려율, 회사 몫

실행: python tools/rebate_burden_trend.py   (마크다운 표준 출력)
대조: 방향 문서 §3-4-3f ① (26H1 64.7%, 27H2 73.6%, 반기당 −0.81%p, R² 0.98)
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
ROOT = next((p / "04_원본데이터" for p in [APP, APP / "rawdata", *APP.parents] if (p / "04_원본데이터").is_dir()), None)
if ROOT is None:
    sys.exit("04_원본데이터 폴더를 찾지 못했습니다 (손익계산서·주문 파일이 필요합니다).")
C = ROOT / "01_corevia"

HALVES = ["2024H1", "2024H2", "2025H1", "2025H2", "2026H1"]
FUTURE = ["2026H2", "2027H1", "2027H2"]


def rows(rel):
    with open(C / rel, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def half(ym):
    return f"{ym[:4]}H{1 if int(ym[5:7]) <= 6 else 2}"


def main():
    rev, gp = defaultdict(int), defaultdict(int)
    for r in rows("financials/fin_income_statement_cv.csv"):
        h = half(r["period_ym"])
        rev[(h, r["product_id"])] += int(r["revenue_krw"])
        gp[(h, r["product_id"])] += int(r["gross_profit_krw"])

    mix = defaultdict(int)
    for r in rows("sales/sales_orders_cv.csv"):
        if r["agency_id"] != "NONE":
            mix[r["product_id"]] += int(r["order_amount_krw"])
    tot = sum(mix.values())
    share = {p: v / tot for p, v in mix.items()}

    gpm = {h: sum(s * gp[(h, p)] / rev[(h, p)] for p, s in share.items()) * 100 for h in HALVES}

    reb = rows("sales/sales_rebate_payment_cv.csv")
    rate = sum(int(r["rebate_amount_krw"]) for r in reb) / sum(int(r["sales_performance_krw"]) for r in reb) * 100

    # 직선 맞추기
    xs = list(range(len(HALVES)))
    ys = [gpm[h] for h in HALVES]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    icpt = my - slope * mx
    ss_res = sum((y - (icpt + slope * x)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    r2 = 1 - ss_res / ss_tot
    for i, h in enumerate(FUTURE, start=len(HALVES)):
        gpm[h] = icpt + slope * i

    link = rate / gpm[HALVES[0]]  # 2024H1의 장려금 ÷ 이익 비율을 유지

    out = ["# 전처리 ① 장려금 부담 추세 (원본 손익계산서 × 대리점 제품 구성)", "",
           "대리점 제품 구성비 (대리점 주문 전 기간, 표본이라 구성비로만 사용): "
           + ", ".join(f"{p} {s:.1%}" for p, s in sorted(share.items())), "",
           f"2026 상반기 평균 장려율 (240건 청구 기준): **{rate:.2f}%**", "",
           f"추세: 반기당 **{slope:+.2f}%p**, R² **{r2:.2f}** (2024H1~2026H1, 반기 5개)", "",
           f"이익 연동 비율: 2024H1 장려금 ÷ 이익 = **{link:.1%}** 유지", "",
           f"| 반기 | 대리점 매출총이익률 | {rate:.2f}% 고정: 장려금÷이익 | 고정: 회사 몫 | {link:.1%} 연동: 장려율 | 연동: 회사 몫 |",
           "|---|---|---|---|---|---|"]
    for h in HALVES + FUTURE:
        g = gpm[h]
        tag = f"{h}(전망)" if h in FUTURE else h
        out.append(f"| {tag} | {g:.2f}% | {rate / g:.1%} | {g - rate:.2f}% | {g * link:.2f}% | {g * (1 - link):.2f}% |")

    out += ["", "제품별 매출총이익률 (반기, 손익계산서)", "",
            "| 제품 | " + " | ".join(HALVES) + " |", "|---|" + "---|" * len(HALVES)]
    for p in sorted(share):
        out.append(f"| {p} | " + " | ".join(f"{gp[(h, p)] / rev[(h, p)] * 100:.1f}%" for h in HALVES) + " |")

    print("\n".join(out))


if __name__ == "__main__":
    main()
