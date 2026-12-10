"""영업지원팀 정산 지표 (docs/영업지원팀_정산지표.md §5 '결재 화면에 먼저 넣을 5개', 12/07).

결재자의 질문 다섯 개를 대리점별 숫자로 바꾼다.
  1 금액이 적정한가     → 장려율(결재 금액 ÷ 판매실적), 이번 달 중앙값과의 차이, 정책(C안) 기본 금액과의 차이
  2 회사에 이익인가     → 장려금 후 공헌이익(원)·이익률 = 실적 × (1 − 원가율) − 장려금
  3 정책 몫 안인가      → 장려금 ÷ 매출총이익 (정책 몫 55.7%)
  4 회수에 문제없나     → 30일 초과 연체 보류 예정액 (화면이 processor.hold_plan으로 넣음, 여기서는 받기만)
  5 실적을 믿을 수 있나 → 2년 대리점 주문(반기 평균) ÷ 1~6월 실적 (기준선 0.23~0.28)

- 순수 계산. 원본(04_원본데이터)은 읽기만 한다 (w07.policy.load_data와 같은 정의·캐시).
- 경고 기준은 예시값이다. 정책 확정 때 경영진(M1)이 함께 정한다. 경고는 '확인할 거리'이지 부정 판단이 아니다(M6).
- 정책 몫 55.7% 초과는 지금 재량 지급에서 대부분 대리점이 넘으므로 건별 경고로 쓰지 않고 요약에만 센다.
- 핵심 확장 ①: 영업(국내2팀) 주문 기록과 영업지원팀 정산을 한 줄에 엮는다.
"""
from __future__ import annotations

import statistics as st
from collections import defaultdict
from functools import lru_cache
from typing import Iterable, Optional

from . import policy

RATE_TOL = 0.03          # [예시값] 이번 달 장려율 중앙값보다 3%p 넘게 높으면 경고 (6월: G-01 세 곳만 해당)
MARGIN_MIN = 0.03        # [예시값] 장려금 후 이익률 3% 미만이면 경고 (지표 문서 §1)
ORDER_BAND = (0.20, 0.31)  # [예시값] 주문 ÷ 실적 기준선 0.23~0.28에서 크게 벗어나면 경고 (지금 40곳 모두 안)
ORDER_FROM, ORDER_TO = "2024-07-01", "2026-06-30"  # 주문 2년 = 반기 4개
SHARE = policy.SHARE     # 정책 몫 55.7%
EST = policy.EST_NOTE    # 원가율·이익은 주문 표본 기준 추정 (화면 표시용)


def available() -> bool:
    return policy.available()


@lru_cache(maxsize=1)
def _orders() -> dict[str, int]:
    """대리점별 2년 주문 합계 (원본 sales_orders_cv, 대리점 주문만)."""
    out = defaultdict(int)
    for r in policy._rows(policy.original_root(), "orders"):
        if r["agency_id"] != "NONE" and ORDER_FROM <= r["order_date"] <= ORDER_TO:
            out[r["agency_id"]] += int(r["order_amount_krw"])
    return dict(out)


def _pct(x: Optional[float], nd: int = 1) -> str:
    return "-" if x is None else f"{x * 100:.{nd}f}%"


def one(agency: str, period: str, amount: int, median: float, hold: int = 0, d: Optional[dict] = None) -> dict:
    """대리점 한 곳의 정산 지표. amount = 이번 결재 장려금(원), median = 이번 달 전체 장려율 중앙값, hold = 보류 예정액."""
    d = d or policy.load_data()
    sales = int(d["sales"].get(agency, {}).get(period, 0))
    cogs = d["agency_cogs"].get(agency)
    rate = amount / sales if sales else None
    pol_rate = policy.Policy().rate()
    pol_amt = round(sales * pol_rate) if sales else None
    gp = sales * (1 - cogs) if sales and cogs is not None else None
    contrib = round(gp - amount) if gp is not None else None
    margin = contrib / sales if contrib is not None and sales else None
    share = amount / gp if gp else None
    s_h1 = sum(d["sales"].get(agency, {}).get(m, 0) for m in policy.PERIODS)
    order_ratio = (_orders().get(agency, 0) / 4) / s_h1 if s_h1 else None
    warn = []
    if rate is not None and rate - median > RATE_TOL:
        warn.append(("장려율", f"장려율 {_pct(rate)} · 중앙값 +{(rate - median) * 100:.1f}%p"))
    if margin is not None and margin < MARGIN_MIN:
        warn.append(("이익", f"장려금 후 이익률 {_pct(margin)}"))
    if order_ratio is not None and not (ORDER_BAND[0] <= order_ratio <= ORDER_BAND[1]):
        warn.append(("실적 신뢰", f"주문÷실적 {order_ratio:.2f}"))
    return {"agency": agency, "period": period, "sales": sales, "amount": amount, "rate": rate,
            "rate_gap": None if rate is None else rate - median,
            "policy_amount": pol_amt, "policy_gap": None if pol_amt is None else amount - pol_amt,
            "cogs": cogs, "contrib": contrib, "margin": margin, "share": share, "over_share": share is not None and share > SHARE,
            "hold": int(hold or 0), "order_ratio": order_ratio, "warn": warn}


def month_median(period: str, d: Optional[dict] = None) -> float:
    """이번 달 장려금이 있는 전체 대리점 장려율의 중앙값 (원본 기준)."""
    d = d or policy.load_data()
    rates = [d["rebate"][a][period] / d["sales"][a][period] for a in d["agencies"]
             if d["rebate"][a].get(period) and d["sales"][a].get(period)]
    return st.median(rates) if rates else 0.0


def table(items: Iterable[tuple[str, str, int]], hold: Optional[dict[str, int]] = None) -> dict:
    """items: (대리점, 귀속월, 장려금) 목록 (같은 대리점 여러 건이면 더함). hold: 대리점 → 보류 예정액.
    결과: {rows, warn_rows, median, policy_rate, totals}. 화면과 AI 재료가 같이 쓴다."""
    d = policy.load_data()
    amt, per = defaultdict(int), {}
    for a, p, x in items:
        amt[a] += int(x or 0)
        per[a] = p
    hold = hold or {}
    meds = {p: month_median(p, d) for p in set(per.values())}
    rows = [one(a, per[a], amt[a], meds[per[a]], hold.get(a, 0), d) for a in sorted(amt)]
    sales = sum(r["sales"] for r in rows)
    gp = sum(r["sales"] * (1 - r["cogs"]) for r in rows if r["cogs"] is not None)
    tot = sum(r["amount"] for r in rows)
    return {"rows": rows, "warn_rows": [r for r in rows if r["warn"]],
            "median": meds[max(meds)] if meds else 0.0, "policy_rate": policy.Policy().rate(), "share_cap": SHARE,
            "totals": {"sales": sales, "amount": tot, "rate": tot / sales if sales else None,
                       "policy_amount": sum(r["policy_amount"] or 0 for r in rows),
                       "contrib": sum(r["contrib"] or 0 for r in rows), "share": tot / gp if gp else None,
                       "over_share": sum(r["over_share"] for r in rows), "hold": sum(r["hold"] for r in rows),
                       "hold_n": sum(1 for r in rows if r["hold"]),
                       "order_ok": all(not any(k == "실적 신뢰" for k, _ in r["warn"]) for r in rows),
                       "order_range": (min((r["order_ratio"] for r in rows if r["order_ratio"] is not None), default=None),
                                       max((r["order_ratio"] for r in rows if r["order_ratio"] is not None), default=None))}}


def ai_lines(agency: str, period: str, amount: int) -> list[tuple[str, bool]]:
    """부서 신호 영업지원팀 칸에 넣을 사실 줄 (지표 문서 §7 보완 1). 원본이 없으면 빈 목록."""
    try:
        r = one(agency, period, amount, month_median(period))
    except (FileNotFoundError, KeyError):
        return []
    if not r["sales"]:
        return []
    out = [(f"{agency} 정책(C안) 기본 금액 {r['policy_amount']:,}원 · 결재 금액과 차이 {r['policy_gap']:+,}원", False),
           (f"{agency} 장려금 후 공헌이익 {r['contrib']:,}원 (이익률 {_pct(r['margin'])}, 장려금÷매출총이익 {_pct(r['share'])}, 원가율은 추정값)",
            r["margin"] is not None and r["margin"] < MARGIN_MIN)]
    if r["order_ratio"] is not None:
        out.append((f"{agency} 2년 주문(반기 평균)÷1~6월 실적 {r['order_ratio']:.2f} (기준선 0.23~0.28)",
                    not (ORDER_BAND[0] <= r["order_ratio"] <= ORDER_BAND[1])))
    return out
