"""장려금 정책 계산 함수 (경영진 화면·통제 절차가 함께 쓰는 순수 계산).

규칙: docs/장려금지급기준_안.md. 계산 원본: tools/rebate_policy_sim.py (card_policy·hold_rule·what_if·sensitivity·
goal_seek). 이 모듈은 스크립트와 같은 숫자를 낸다 (tests/test_policy.py).

- 화면·AI 호출 없음. 원본 데이터(04_원본데이터/01_corevia)는 읽기만 한다.
- 관련자 그룹 판정은 w07.engine(대표자·주소·계좌 2개 이상 일치, 전이 연결)을 그대로 쓴다.
- 반환값은 화면이 바로 쓰는 dict/list. 금액은 원 단위 int, 비율은 float(0.1075 = 10.75%).
- 모든 결과에 사용한 Policy 값과 근거(이익률·계절 지수·문턱)를 'evidence'로 담는다 (핵심 확장 ④ 감사 증적).
- AI는 이 결과를 인용해 추천만 한다. 정책 확정은 경영진(M1).

예시
    from w07 import policy
    policy.compare_options()["cards"]                      # 선택지 A~D 카드
    policy.what_if(policy.Policy(share=0.52, response=0.01))
    policy.goal_seek(100_000_000)                          # 연 1억 절감에 필요한 장려금 몫
"""
from __future__ import annotations

import csv
import statistics as st
from collections import defaultdict
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import engine
from .loader import BUNDLED_DIR, find_original_dir, load_original

# ---------------------------------------------------------------- 기준 숫자 (docs/장려금지급기준_안.md)
PERIODS = tuple(f"2026-{m:02d}" for m in range(1, 7))
Q1, Q2 = PERIODS[:3], PERIODS[3:]
LAST = PERIODS[-1]
AR_ASOF = "2026-06-30"         # 채권 스냅샷 기준일 (aging_days = 약정일 경과일)
OVERDUE = engine.OVERDUE_DAYS  # 90

CH_GPM = 0.1926         # 채널 매출총이익률 (지급 기준 안의 현재 추정값)
SHARE = 0.557           # 장려금 몫 = 원가 상승 전 2024H1 장려금 ÷ 매출총이익
SEASON_Q1Q2 = 1.0897    # 1→2분기 계절 지수 (2024~25 평균)
MARKET_Q = 1.0383       # 분기 시장 성장 0.83% + 여유 3%p
BONUS_RATE = 0.10       # 성장 가산율
CAP_SHARE = 0.65        # 판정단위 기본 + 가산 ≤ 매출총이익(채널 이익률 기준)의 65%
BONUS_POOL_CAP = 0.03   # 가산 총액 ≤ 그 분기 기본 장려금 총액의 3%
# 12/07: 대리점 실적은 장려금 파일의 총액뿐(제품 구분 없음, 출고 기록 없음) → 제품 구성·원가율·매출총이익은 주문 표본(601건)으로 추정
EST_NOTE = "주문 표본 기준 추정"

G01 = "G-01"


@dataclass(frozen=True)
class Policy:
    """지급 기준 하나. 기본값은 추천안 C(이익의 55.7%), 보류는 약정일 지나 30일 초과 연체(hold_days=30, 12/06 변경).

    base_rate를 주면 몫 대신 그 기본율을 그대로 쓴다 (B 매출 정률). current=True는 현행(재량 지급, 원본 청구액).
    response는 장려율 1%p 변화당 실적 반응률 (데이터로 알 수 없는 가정값, 기본 0).
    """
    share: float = SHARE
    ch_gpm: float = CH_GPM
    bonus_rate: float = BONUS_RATE
    cap_share: float = CAP_SHARE
    bonus_pool_cap: float = BONUS_POOL_CAP
    hold_days: int = 30
    season: float = SEASON_Q1Q2  # 1→2분기 계절 지수. 12/08 진단 T2-4: 직거래 계절 지수로 대리점 보정 금지 → 지급기준 에이전트는 1.0
    response: float = 0.0
    base_rate: Optional[float] = None
    current: bool = False
    version: str = "안"
    label: str = "C 이익 연동 55.7%"

    def rate(self) -> float:
        """기본율 = 채널 매출총이익률 × 장려금 몫 (base_rate가 있으면 그 값)."""
        return self.base_rate if self.base_rate is not None else self.ch_gpm * self.share

    def as_dict(self) -> dict:
        return asdict(self)


def base_rate(policy: Policy) -> float:
    return policy.rate()


# ---------------------------------------------------------------- 데이터 (원본 읽기만)
_REL = {
    "rebate": "01_corevia/sales/sales_rebate_payment_cv.csv",
    "income": "01_corevia/financials/fin_income_statement_cv.csv",
    "orders": "01_corevia/sales/sales_orders_cv.csv",
    "ar": "01_corevia/financials/fin_ar_aging_cv.csv",
    "product": "01_corevia/master/m_product_cv.csv",
}


def _rows(root: Path, key: str) -> list[dict]:
    with open(root / _REL[key], encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def original_root() -> Path:
    """정책 계산에 필요한 원본 폴더 (손익계산서·주문·제품 마스터가 있어야 함)."""
    root = find_original_dir()
    missing = [r for r in _REL.values() if not (root / r).is_file()]
    app = Path(__file__).resolve().parents[1]
    # 12/07: 저장소 사본 data/original에 정책 계산용 3개(손익계산서·주문·제품 마스터)도 복사해 둠 → 다른 컴퓨터에서도 '원본 없음'이 안 됨
    for alt in (BUNDLED_DIR, app / "rawdata" / "04_원본데이터"):
        if missing and all((alt / r).is_file() for r in _REL.values()):
            return alt
    if missing:
        raise FileNotFoundError(f"정책 계산에 필요한 원본 파일이 없습니다 ({root}): {', '.join(missing)}")
    return root


def available() -> bool:
    try:
        original_root()
        return True
    except FileNotFoundError:
        return False


def _ar_stats(rows: Iterable[tuple[str, int, int, int]]) -> tuple[dict, dict, dict, dict, dict]:
    """채권 행 (대리점, 청구액, 미회수 잔액, 약정일 경과일)에서 대리점별 청구·미회수·90일 초과·최대 연체일·연체 잔액을 낸다.
    정책 계산(원본 CSV)과 통제 절차(앱 채권 + 입금 반영)가 같은 정의를 쓴다."""
    ar_amt, ar_out, ar_long = defaultdict(int), defaultdict(int), defaultdict(int)
    ar_maxage, ar_due = defaultdict(int), defaultdict(int)
    for a, amt, out, age in rows:
        if a == "NONE":
            continue
        ar_amt[a] += amt
        ar_out[a] += out
        if age > OVERDUE and out > 0:
            ar_long[a] += out
        if out > 0:
            ar_maxage[a] = max(ar_maxage[a], age)
            if age > 0:
                ar_due[a] += out
    return ar_amt, ar_out, ar_long, ar_maxage, ar_due


@lru_cache(maxsize=4)
def load_data(root: Optional[str] = None) -> dict:
    """원본을 읽어 계산용 데이터를 만든다 (tools/rebate_policy_sim.load()와 같은 정의). 결과는 캐시한다."""
    rt = Path(root) if root else original_root()
    ds = load_original(rt)
    sales = defaultdict(lambda: defaultdict(int))
    rebate = defaultdict(lambda: defaultdict(int))
    for r in _rows(rt, "rebate"):
        sales[r["agency_id"]][r["period_ym"]] += int(r["sales_performance_krw"])
        rebate[r["agency_id"]][r["period_ym"]] += int(r["rebate_amount_krw"])
    agencies = sorted(sales)

    # 손익계산서: 반기별 제품 매출·COGS (상반기 2026은 대리점 COGS율에 씀)
    rev_h, cogs_h = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for r in _rows(rt, "income"):
        ym = r["period_ym"]
        h = f"{ym[:4]}H{1 if int(ym[5:]) <= 6 else 2}"
        rev_h[h][r["product_id"]] += int(r["revenue_krw"])
        cogs_h[h][r["product_id"]] += int(r["cogs_krw"])
    cogs_rate = {p: cogs_h["2026H1"][p] / v for p, v in rev_h["2026H1"].items()}

    # 대리점 주문 제품 구성 (표본이라 구성비로만 씀)
    mix = defaultdict(lambda: defaultdict(int))
    for r in _rows(rt, "orders"):
        if r["agency_id"] != "NONE":
            mix[r["agency_id"]][r["product_id"]] += int(r["order_amount_krw"])
    all_mix = defaultdict(int)
    for a in mix:
        for p, v in mix[a].items():
            all_mix[p] += v

    def weighted(m: dict) -> float:
        tot = sum(m.values())
        return sum(v / tot * cogs_rate[p] for p, v in m.items())

    agency_cogs = {a: weighted(mix[a]) if mix[a] else weighted(all_mix) for a in agencies}

    # 관련자 그룹: 귀속월 말일 기준 마스터로 매달 판정 (R8, 엔진 그대로)
    unit_of, group_members = {}, {}
    for ym in PERIODS:
        master = engine.master_as_of(ds.agencies, engine.period_end(ym))
        links, _ = engine.build_links(master)
        groups = engine.build_groups(master, links)
        g_of = {m: g.group_id for g in groups for m in g.members}
        for g in groups:
            group_members[g.group_id] = list(g.members)
        for a in agencies:
            unit_of[(a, ym)] = g_of.get(a, a)

    # 채권 스냅샷 (2026-06-30)
    ar_amt, ar_out, ar_long, ar_maxage, ar_due = _ar_stats(
        (r["agency_id"], int(r["amount_krw"]), int(r["outstanding_krw"]), int(r["aging_days"])) for r in _rows(rt, "ar"))

    market = {r["product_id"]: float(r["market_growth_pct"]) / 100 for r in _rows(rt, "product")}
    prod_share = {r["product_id"]: float(r["revenue_share_pct"]) / 100 for r in _rows(rt, "product")}  # 회사 전체 매출 비중

    S = {a: sum(sales[a].values()) for a in agencies}
    R = {a: sum(rebate[a].values()) for a in agencies}
    GP = {a: S[a] * (1 - agency_cogs[a]) for a in agencies}
    return dict(agencies=agencies, sales=sales, rebate=rebate, agency_cogs=agency_cogs, all_mix=dict(all_mix),
                rev_h=rev_h, cogs_h=cogs_h, unit_of=unit_of, group_members=group_members,
                ar_amt=ar_amt, ar_out=ar_out, ar_long=ar_long, ar_maxage=ar_maxage, ar_due=ar_due, market=market, prod_share=prod_share,
                S=S, R=R, GP=GP, tot_s=sum(S.values()), tot_r=sum(R.values()), tot_gp=sum(GP.values()))


def _d(data: Optional[dict]) -> dict:
    return data if data is not None else load_data()


def _won(x: float) -> int:
    return int(round(x))


def _g01(d: dict) -> list[str]:
    return list(d["group_members"].get(G01, ()))


def evidence(policy: Optional[Policy] = None, data: Optional[dict] = None) -> dict:
    """계산 근거 (모든 결과에 붙임)."""
    d = _d(data)
    return dict(
        policy=(policy or Policy()).as_dict(),
        base_rate=(policy or Policy()).rate(),
        channel_gpm=CH_GPM,
        actual_gpm=d["tot_gp"] / d["tot_s"],
        current_rate=d["tot_r"] / d["tot_s"],
        season_index_q1q2=SEASON_Q1Q2,
        growth_threshold=MARKET_Q,
        period=f"{PERIODS[0]}~{LAST}",
        ar_asof=AR_ASOF,
        source="04_원본데이터/01_corevia (읽기만), 관련자 그룹 = w07.engine",
        rule_doc="docs/장려금지급기준_안.md",
    )


# ---------------------------------------------------------------- 핵심 계산 (tools/rebate_policy_sim.card_policy·hold_rule)

def _units(d: dict, ym: str, by_group: bool) -> dict[str, list[str]]:
    units = defaultdict(list)
    for a in d["agencies"]:
        units[d["unit_of"][(a, ym)] if by_group else a].append(a)
    return units


def _hold(d: dict, june: dict, hold_days: int, by_group: bool = True, month: str = LAST) -> tuple[dict, dict]:
    """보류 (상계 없음, 지급 시점 이동). 판정단위에 약정일 경과 hold_days일 초과 미회수 잔액이 있으면
    그 달 지급액을 판정단위 연체 잔액 한도로 보류한다. hold_days=0이면 연체 전체."""
    hold, info = {}, {}
    for u, ms in _units(d, month, by_group).items():
        ju = sum(june[a] for a in ms)
        due = sum(d["ar_due"][a] for a in ms)
        on = any(d["ar_maxage"][a] > hold_days for a in ms)
        hu = min(ju, due) if on else 0.0
        for a in ms:
            hold[a] = hu * (june[a] / ju if ju else 0.0)
        info[u] = dict(members=ms, june=ju, due=due, hold=hu, bound=on and due < ju,
                       maxage=max(d["ar_maxage"][a] for a in ms))
    return hold, info


def _card(d: dict, policy: Policy, by_group: bool = True) -> dict:
    """확정 규칙으로 대리점별 반기 지급액·6월분·가산·보류를 계산한다 (card_policy와 같은 식)."""
    rate = policy.rate()
    units = _units(d, LAST, by_group)
    sq = lambda ms, q: sum(d["sales"][a][ym] for a in ms for ym in q)  # noqa: E731
    cap_rate = policy.cap_share * policy.ch_gpm
    raw, info = {}, {}
    for u, ms in units.items():
        s1, s2 = sq(ms, Q1), sq(ms, Q2)
        thr = s1 * policy.season * MARKET_Q
        b = policy.bonus_rate * max(0.0, s2 - thr)
        b = min(b, max(0.0, cap_rate * s2 - rate * s2))
        raw[u] = b
        info[u] = (s1, s2, thr, s2 / (s1 * policy.season) - 1 if s1 else 0.0)
    base_q2 = sum(rate * sq(ms, Q2) for ms in units.values())
    tot_b = sum(raw.values())
    scale = min(1.0, policy.bonus_pool_cap * base_q2 / tot_b) if tot_b else 1.0
    pay, june, bonus, hold = {}, {}, {}, {}
    for u, ms in units.items():
        su, s2 = sq(ms, PERIODS), sq(ms, Q2)
        b = raw[u] * scale
        base_q = [min(rate, cap_rate) * sq(ms, q) for q in (Q1, Q2)]
        ju = min(rate, cap_rate) * sum(d["sales"][a][LAST] for a in ms)
        long_ = any(d["ar_maxage"][a] > policy.hold_days for a in ms)
        hu = min(ju, sum(d["ar_due"][a] for a in ms)) if long_ else 0.0
        for a in ms:
            sh = sum(d["sales"][a][ym] for ym in PERIODS) / su if su else 0.0
            sh2 = sum(d["sales"][a][ym] for ym in Q2) / s2 if s2 else 0.0
            shj = d["sales"][a][LAST] / sum(d["sales"][m][LAST] for m in ms)
            bonus[a] = b * sh2
            pay[a] = sum(base_q) * sh + bonus[a]
            june[a] = ju * shj
            hold[a] = hu * shj
    return dict(pay=pay, june=june, bonus=bonus, hold=hold, units=units, info=info, raw=raw, scale=scale,
                base_q2=base_q2, cap_rate=cap_rate, bonus_units=sorted(u for u in units if raw[u] > 0))


def _current(d: dict) -> dict:
    return dict(pay={a: float(d["R"][a]) for a in d["agencies"]},
                june={a: float(d["rebate"][a][LAST]) for a in d["agencies"]})


# ---------------------------------------------------------------- 보류

def hold_rule(month: str = LAST, policy: Optional[Policy] = None, data: Optional[dict] = None,
              hold_days: Optional[int] = None) -> dict:
    """귀속월 지급액(기본분)에 연체 보류를 적용한다. 채권은 2026-06-30 스냅샷 기준.

    policy.current=True면 원본 청구액(현행)에 적용한다 (참고용). hold_days를 주면 policy 값을 덮어쓴다.
    """
    d = _d(data)
    pol = policy or Policy()
    if hold_days is not None:
        pol = replace(pol, hold_days=hold_days)
    if month not in PERIODS:
        raise ValueError(f"귀속월은 {PERIODS[0]}~{LAST}만 있습니다: {month}")
    if pol.current:
        amt = {a: float(d["rebate"][a][month]) for a in d["agencies"]}
    else:
        r = min(pol.rate(), pol.cap_share * pol.ch_gpm)
        amt = {a: r * d["sales"][a][month] for a in d["agencies"]}
    return dict(_hold_table(d, amt, pol.hold_days, month), evidence=evidence(pol, d))


def _hold_table(d: dict, amt: dict, hold_days: int, month: str) -> dict:
    """_hold 결과를 화면·이체가 쓰는 표로 (판정단위별 최대 연체일·연체액·보류액·사유)."""
    hold, info = _hold(d, amt, hold_days, month=month)
    units = []
    for u, x in sorted(info.items(), key=lambda kv: (-kv[1]["hold"], kv[0])):
        on = x["maxage"] > hold_days
        reason = ("보류 없음 (약정일 전)" if x["maxage"] <= 0 else
                  f"보류 없음 (최대 연체 {x['maxage']}일 ≤ 기준 {hold_days}일)" if not on else
                  f"최대 연체 {x['maxage']}일 > 기준 {hold_days}일 → 연체 잔액 한도 보류"
                  + (" (한도 걸림)" if x["bound"] else ""))
        units.append(dict(unit=u, members=list(x["members"]), max_overdue_days=x["maxage"], overdue=_won(x["due"]),
                          amount=_won(x["june"]), hold=_won(x["hold"]), pay_now=_won(x["june"] - x["hold"]),
                          capped_by_overdue=x["bound"], held=x["hold"] > 0.5, reason=reason))
    before, held = sum(amt.values()), sum(hold.values())
    return dict(month=month, asof=AR_ASOF, hold_days=hold_days,
                amount_before=_won(before), hold_total=_won(held), amount_after=_won(before - held),
                held_agencies=sum(1 for v in hold.values() if v > 0.5), held_units=sum(1 for x in units if x["held"]),
                units=units, agencies={a: dict(amount=_won(amt[a]), hold=_won(hold[a])) for a in d["agencies"]},
                note="보류는 지급 시점 이동(완납 시 다음 정산 지급), 상계 없음. 절감이 아님.")


def hold_for(amounts: dict[str, int], unit_of: dict[str, str], receivables: Iterable, month: str,
             hold_days: int = Policy.hold_days) -> dict:
    """통제 절차(앱)용 30일 보류: 앱이 실제로 지급할 금액(대리점별 청구 장려금)에 hold_rule과 같은 규칙(_hold)을 적용한다.

    amounts: 대리점별 그 달 지급할 장려금, unit_of: 대리점 → 판정단위(관련자 그룹 ID 또는 대리점),
    receivables: 채권 목록(agency_id·amount·outstanding·aging_days). 7/1 이후 입금을 반영한 추정 잔액을 넘기면
    완납한 곳은 연체가 0이 되어 보류가 풀린다. 원본 6/30 스냅샷의 약정일 경과일(aging_days)을 그대로 쓴다.
    """
    ar_amt, ar_out, ar_long, ar_maxage, ar_due = _ar_stats(
        (r.agency_id, r.amount, r.outstanding, r.aging_days) for r in receivables)
    agencies = sorted(set(amounts) | set(unit_of))
    d = dict(agencies=agencies, unit_of={(a, month): unit_of.get(a, a) for a in agencies},
             ar_maxage=ar_maxage, ar_due=ar_due)
    return _hold_table(d, {a: float(amounts.get(a, 0)) for a in agencies}, hold_days, month)


# ---------------------------------------------------------------- What-if

def _what_if_raw(d: dict, pol: Policy) -> dict:
    c = _card(d, pol)
    S, r0 = d["tot_s"], d["tot_r"] / d["tot_s"]
    g = d["tot_gp"] / S + (pol.ch_gpm - CH_GPM)
    T = sum(c["pay"].values())
    nr = T / S
    k = 1 + pol.response * (nr - r0) * 100
    S2, T2 = S * k, T * k
    profit = S2 * (g - nr)
    return dict(c=c, gpm=g, avg_rate=nr, sales=S2, rebate=T2, profit=profit, annual_profit=2 * profit,
                annual_saving=2 * (d["tot_r"] - T2), company_share=1 - T2 / (S2 * g),
                june=sum(c["june"].values()), hold=sum(c["hold"].values()),
                hold_n=sum(1 for v in c["hold"].values() if v > 0.5), bonus=sum(c["bonus"].values()))


def what_if(policy: Optional[Policy] = None, data: Optional[dict] = None) -> dict:
    """정책 하나의 결과 (반기·연 환산).

    채널 이익률을 바꾸면 기본율·상한과 함께 실제 매출총이익률도 같은 폭으로 바뀐다고 본다 (원가 시나리오).
    실적 반응: 새 실적 = 실적 × (1 + 반응률 × (새 평균 장려율 − 현행 장려율, %p)), 장려금도 같은 비율로 변한다.
    """
    d = _d(data)
    pol = policy or Policy()
    x = _what_if_raw(d, pol)
    g01 = _g01(d)
    pay = x["c"]["pay"]
    return dict(
        label=pol.label, base_rate=pol.rate(), avg_rate=x["avg_rate"], gpm=x["gpm"],
        rebate_to_gp=1 - x["company_share"], company_share=x["company_share"],
        sales=_won(x["sales"]), rebate=_won(x["rebate"]), gross_profit=_won(x["sales"] * x["gpm"]),
        profit=_won(x["profit"]), annual_rebate=_won(2 * x["rebate"]), annual_profit=_won(x["annual_profit"]),
        annual_saving=_won(x["annual_saving"]),
        g01_pay=_won(sum(pay[a] for a in g01)),
        june_before=_won(x["june"]), hold=_won(x["hold"]), hold_count=x["hold_n"], june_after=_won(x["june"] - x["hold"]),
        bonus=_won(x["bonus"]), bonus_units=x["c"]["bonus_units"],
        pay={a: _won(v) for a, v in pay.items()},
        assumption="실적 반응률은 데이터로 알 수 없는 가정값" if pol.response else "실적 반응 없음(0)",
        evidence=evidence(pol, d),
    )


# ---------------------------------------------------------------- 선택지 카드

def default_options(data: Optional[dict] = None) -> list[Policy]:
    d = _d(data)
    rate_a = d["tot_r"] / d["tot_s"]
    return [
        Policy(current=True, label="A 현행"),
        Policy(base_rate=rate_a, label=f"B 매출 정률 {rate_a * 100:.2f}%"),
        Policy(share=SHARE, label="C 이익 연동 55.7%"),
        Policy(share=0.50, label="D 이익 연동 50%"),
    ]


def gpm_outlook(data: Optional[dict] = None, ahead: str = "2027H2") -> dict:
    """대리점 제품 매출총이익률 반기 추세 (손익계산서 제품별 GPM × 대리점 주문 제품 구성, 선형 추세)."""
    d = _d(data)
    mix = d["all_mix"]
    tot = sum(mix.values())
    halves = sorted(d["rev_h"])
    g = [sum(v / tot * (1 - d["cogs_h"][h][p] / d["rev_h"][h][p]) for p, v in mix.items()) for h in halves]
    lr = st.linear_regression(range(len(g)), g)
    y, hn = int(ahead[:4]), int(ahead[-1])
    y0, h0 = int(halves[0][:4]), int(halves[0][-1])
    x = (y - y0) * 2 + (hn - h0)
    return dict(halves=[dict(half=h, gpm=v) for h, v in zip(halves, g)], slope_per_half=lr.slope,
                r2=st.correlation(range(len(g)), g) ** 2, target=ahead, gpm_target=lr.intercept + lr.slope * x,
                note="환율·원료 단가 추세가 이어진다는 가정의 전망")


def compare_options(options: Optional[Iterable[Policy]] = None, data: Optional[dict] = None, recommended: str = "C") -> dict:
    """선택지 카드 (반기 2026-01~06 기준, 연 = ×2). 보류 항목은 각 Policy의 hold_days 기준.
    recommended = AI 추천 선택지의 key (라벨 첫 낱말). 앱은 지급 기준안 탭의 AI 후보를 넘긴다 (12/08)."""
    d = _d(data)
    opts = list(options) if options is not None else default_options(d)
    A, R = d["agencies"], d["R"]
    tot_s, tot_r, gp = d["tot_s"], d["tot_r"], d["tot_gp"]
    g, r0 = gp / tot_s, tot_r / tot_s
    g01 = _g01(d)
    s_g = sum(d["S"][a] for a in g01)
    out = gpm_outlook(d)
    g27 = out["gpm_target"]
    cards = []
    for pol in opts:
        if pol.current:
            c = _current(d)
            split = split_hold = None
        else:
            c = _card(d, pol)
            ci = _card(d, pol, by_group=False)
            split = sum(ci["pay"].values()) - sum(c["pay"].values())
            split_hold = sum(ci["hold"].values()) - sum(c["hold"].values())
        pay, june = c["pay"], c["june"]
        tot = sum(pay.values())
        nr = tot / tot_s
        chg = [(pay[a] - R[a]) / R[a] for a in A]
        gpay = sum(pay[a] for a in g01)
        be = (g - r0) / (g - nr) - 1 if abs(nr - r0) > 1e-12 else None
        jt = sum(june.values())
        holds = {}
        for hd in sorted({0, 30, OVERDUE, pol.hold_days}):
            h, info = _hold(d, june, hd)
            holds[hd] = dict(hold=_won(sum(h.values())), count=sum(1 for v in h.values() if v > 0.5),
                             after=_won(jt - sum(h.values())),
                             capped_units=sorted(u for u, x in info.items() if x["bound"]))
        sel = holds[pol.hold_days]
        linked = not pol.current and pol.base_rate is None
        rate27 = pol.share * g27 if linked else nr  # 이익 연동은 기본율이 이익률을 따라감, 고정 장려율은 그대로
        bonus = None if pol.current else _won(sum(c["bonus"].values()))
        cards.append(dict(
            label=pol.label, key=pol.label.split()[0], current=pol.current,
            base_rate=None if pol.current else pol.rate(),
            avg_rate=nr, rebate_to_gp=tot / gp,
            half_rebate=_won(tot), annual_rebate=_won(2 * tot), annual_saving=_won(2 * (tot_r - tot)),
            half_profit_left=_won(gp - tot),
            g01_half=_won(gpay), g01_rate=gpay / s_g if s_g else 0.0,
            agency_avg_change=None if pol.current else st.mean(chg),
            agencies_decreased=None if pol.current else sum(1 for x in chg if x < -1e-9),
            breakeven_sales_change=None if pol.current else be,
            split_gain=None if split is None else _won(split),
            split_gain_hold=None if split_hold is None else _won(split_hold),
            june_before=_won(jt), hold_days=pol.hold_days, june_hold=sel["hold"], june_hold_count=sel["count"],
            june_after=sel["after"], hold_by_days=holds,
            growth_bonus=bonus, growth_bonus_units=None if pol.current else c["bonus_units"],
            growth_bonus_by_unit=None if pol.current else {u: _won(c["raw"][u] * c["scale"]) for u in c["bonus_units"]},
            outlook=dict(half=out["target"], gpm=g27, rebate_rate=rate27, rebate_to_gp=rate27 / g27,
                         company_margin=g27 - rate27),
            note="재량 지급 (기준 없음, 10~17%). 보류는 참고" if pol.current else "",
            policy=pol.as_dict(),
        ))
    return dict(period=f"{PERIODS[0]}~{LAST}", gross_profit=_won(gp), gpm=g, current_rate=r0, cards=cards,
                recommended=recommended, note="AI는 비교·추천만, 정책 확정은 경영진(M1). 보류는 지급 시점 이동이라 절감이 아님.",
                evidence=evidence(Policy(), d))


# ---------------------------------------------------------------- 민감도·목표 역산

TORNADO = [   # C안(몫 55.7%) 기준의 고정 범위 — 앱은 tornado_for(기준안)로 기준을 가운데 둔 범위를 씀 (12/09)
    ("장려금 몫 50.7% ↔ 60.7%", "share", 0.507, 0.607),
    ("가산율 5% ↔ 15%", "bonus_rate", 0.05, 0.15),
    ("상한 이익의 60% ↔ 70%", "cap_share", 0.60, 0.70),
    ("보류 기준 연체 전체(0일) ↔ 90일 초과", "hold_days", 0, 90),
    ("채널 이익률 17.76% ↔ 20.76%", "ch_gpm", 0.1776, 0.2076),
    ("실적 반응률 0% ↔ 1%p당 3%", "response", 0.0, 0.03),
]


def _p(v: float, n: int = 1) -> str:
    return f"{v * 100:.{n}f}%"


def tornado_for(pol: Policy) -> list[tuple]:
    """기준안을 가운데 둔 민감도 범위 (12/09 — 고정 범위는 몫 37% 후보에서 두 끝이 모두 기준보다 높았음)."""
    out = []
    if pol.base_rate is None:
        lo, hi = max(0.0, pol.share - 0.05), pol.share + 0.05
        out.append((f"장려금 몫 {_p(lo)} ↔ {_p(hi)}", "share", lo, hi))
    else:
        lo, hi = max(0.0, pol.base_rate - 0.01), pol.base_rate + 0.01
        out.append((f"기본율 {_p(lo, 2)} ↔ {_p(hi, 2)}", "base_rate", lo, hi))
    lo, hi = max(0.0, pol.bonus_rate - 0.05), pol.bonus_rate + 0.05
    out.append((f"가산율 {_p(lo, 0)} ↔ {_p(hi, 0)}", "bonus_rate", lo, hi))
    if pol.cap_share < 1:
        lo, hi = max(0.0, pol.cap_share - 0.05), min(1.0, pol.cap_share + 0.05)
        out.append((f"상한 이익의 {_p(lo, 0)} ↔ {_p(hi, 0)}", "cap_share", lo, hi))
    else:
        out.append(("상한 이익의 65% ↔ 상한 없음", "cap_share", 0.65, pol.cap_share))
    out.append(("보류 기준 연체 전체(0일) ↔ 90일 초과", "hold_days", 0, 90))
    lo, hi = pol.ch_gpm - 0.015, pol.ch_gpm + 0.015
    out.append((f"채널 이익률 {_p(lo, 2)} ↔ {_p(hi, 2)}", "ch_gpm", lo, hi))
    out.append(("실적 반응률 0% ↔ 1%p당 3%", "response", 0.0, 0.03))
    return out


def sensitivity(base: Optional[Policy] = None, deltas: Optional[list[tuple]] = None,
                data: Optional[dict] = None) -> dict:
    """토네이도 데이터. deltas = [(이름, Policy 필드, 낮은 값, 높은 값)]. 연 회사 이익 변화 폭이 큰 순."""
    d = _d(data)
    pol = base or Policy()
    b = _what_if_raw(d, pol)
    rows = []
    for label, key, lo, hi in (deltas or tornado_for(pol)):
        rl, rh = _what_if_raw(d, replace(pol, **{key: lo})), _what_if_raw(d, replace(pol, **{key: hi}))
        dl, dh = rl["annual_profit"] - b["annual_profit"], rh["annual_profit"] - b["annual_profit"]
        rows.append(dict(label=label, key=key, lo=lo, hi=hi,
                         profit_lo=_won(rl["annual_profit"]), profit_hi=_won(rh["annual_profit"]),
                         delta_lo=_won(dl), delta_hi=_won(dh), swing=_won(abs(dh - dl)),
                         hold_lo=_won(rl["hold"]), hold_lo_count=rl["hold_n"],
                         hold_hi=_won(rh["hold"]), hold_hi_count=rh["hold_n"], _swing=abs(dh - dl)))
    rows.sort(key=lambda r: -r["_swing"])
    for i, r in enumerate(rows, 1):
        r.pop("_swing")
        r["rank"] = i
    return dict(base_annual_profit=_won(b["annual_profit"]), base_avg_rate=b["avg_rate"],
                base_hold=_won(b["hold"]), base_hold_count=b["hold_n"], rows=rows,
                note="보류는 지급 시점 이동이라 이익 변화 0. 실적 반응률은 가정값.",
                evidence=evidence(pol, d))


def _bisect(fn: Callable[[float], float], target: float, lo: float, hi: float, tol: float = 1e-7) -> Optional[float]:
    """fn(x) = target 인 x를 [lo, hi]에서 이분법으로 찾는다 (fn은 단조). 범위 밖이면 None."""
    flo, fhi = fn(lo) - target, fn(hi) - target
    if flo == 0:
        return lo
    if fhi == 0:
        return hi
    if flo * fhi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = fn(mid) - target
        if abs(hi - lo) < tol:
            break
        if (fm < 0) == (flo < 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


GOAL_METRICS = {
    "annual_saving": "연 절감",
    "annual_profit": "연 회사 이익",
    "company_share": "회사 몫 (1 − 장려금 ÷ 매출총이익)",
    "avg_rate": "평균 장려율",
}
GOAL_RANGES = {"share": (0.0, 1.0), "bonus_rate": (0.0, 0.5), "cap_share": (0.3, 1.0), "ch_gpm": (0.10, 0.30),
               "response": (0.0, 0.5)}


def goal_range(var: str = "share", metric: str = "annual_saving", base: Optional[Policy] = None,
               data: Optional[dict] = None) -> tuple[float, float]:
    """목표 역산에서 맞출 수 있는 목표 값의 범위 (var를 허용 범위 양 끝으로 놓았을 때 metric의 최소·최대).
    예: 회사 몫은 장려금 상한(매출총이익의 cap_share) 때문에 약 35%~100%. 화면이 입력 칸 아래에 보여 준다."""
    d = _d(data)
    pol = base or Policy()
    r_lo, r_hi = GOAL_RANGES[var]
    ends = [_what_if_raw(d, replace(pol, **{var: v}))[metric] for v in (r_lo, r_hi)]
    return min(ends), max(ends)


def goal_seek(target: float, var: str = "share", metric: str = "annual_saving", base: Optional[Policy] = None,
              lo: Optional[float] = None, hi: Optional[float] = None, data: Optional[dict] = None) -> dict:
    """목표(metric = target)를 맞추는 Policy 값(var)을 찾는다. 범위 안에 답이 없으면 found=False."""
    if metric not in GOAL_METRICS:
        raise ValueError(f"metric은 {', '.join(GOAL_METRICS)} 중 하나: {metric}")
    if var not in GOAL_RANGES:
        raise ValueError(f"var는 {', '.join(GOAL_RANGES)} 중 하나: {var}")
    d = _d(data)
    pol = base or Policy()
    r_lo, r_hi = GOAL_RANGES[var]
    lo = r_lo if lo is None else lo
    hi = r_hi if hi is None else hi
    x = _bisect(lambda v: _what_if_raw(d, replace(pol, **{var: v}))[metric], target, lo, hi)
    res = dict(target=target, metric=metric, metric_label=GOAL_METRICS[metric], var=var, range=(lo, hi),
               found=x is not None, value=x)
    if x is None:
        res["message"] = f"불가능: {var} {lo}~{hi} 범위에서 목표를 맞출 수 없습니다"
        res["evidence"] = evidence(pol, d)
    else:
        res["result"] = what_if(replace(pol, **{var: x}), d)
        res["evidence"] = res["result"]["evidence"]
    return res


# ---------------------------------------------------------------- 목표 맞추기·만약에 (12/10 사용자)
# 정책 선택 '민감도·목표 맞추기·만약에' 탭: ① 조정 항목별 대리점 영향 ② 원가 전망 ③ 대리점이 덜 팔면(손익분기) ④ 첫 반기 감소 상한.
# ①②③은 goal_seek·what_if 그대로, ④만 새 식. 대리점 영향은 지급 기준안(w07.criteria_candidates.impact)과 같은 기준:
# 후보 규칙의 반기 지급액(_card, 보류 전) vs 지금 받은 장려금.

LEVERS = (("share", "매출총이익 배분율"), ("cap_share", "지급한도 (매출총이익 대비)"), ("bonus_rate", "추가 지급률"))


def agency_impact(pol: Policy, data: Optional[dict] = None) -> dict:
    """대리점별 장려금 변화: 20% 넘게 줄어드는 곳 · 중앙 변화 · 합계 변화."""
    d = _d(data)
    pay = _card(d, pol)["pay"]
    cur = {a: float(d["R"][a]) for a in d["agencies"]}
    v = sorted(pay[a] / cur[a] - 1 for a in cur if cur[a] > 0)
    med = (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2 if v else 0.0
    return dict(n=len(v), down20=sum(x < -0.2 for x in v), median=med,
                total=sum(pay.values()) / sum(cur.values()) - 1 if cur else 0.0)


def _row(d: dict, pol: Policy) -> dict:
    x = _what_if_raw(d, pol)
    return dict(annual_saving=_won(x["annual_saving"]), annual_profit=_won(x["annual_profit"]), sales=_won(x["sales"]),
                company_share=x["company_share"], **agency_impact(pol, d))


def lever_compare(target: float, metric: str = "annual_saving", base: Optional[Policy] = None,
                  data: Optional[dict] = None) -> dict:
    """① 같은 목표를 조정 항목 하나씩만 바꿔 맞췄을 때 대리점 영향 (나머지 값은 그대로)."""
    d = _d(data)
    pol = base or Policy()
    rows = []
    for var, label in LEVERS:
        if var == "share" and pol.base_rate is not None:
            rows.append(dict(var=var, label=label, found=False, now=None, note="기본율이 매출 정률이라 배분율로 조정 안 됨"))
            continue
        g = goal_seek(target, var=var, metric=metric, base=pol, data=d)
        row = dict(var=var, label=label, found=g["found"], now=getattr(pol, var), value=g["value"])
        if g["found"]:
            row.update(_row(d, replace(pol, **{var: g["value"]})))
        else:
            row["range"] = goal_range(var, metric, pol, d)
        rows.append(row)
    ok = [r for r in rows if r["found"]]
    best = min(ok, key=lambda r: (r["down20"], -r["median"]))["var"] if ok else None
    return dict(target=target, metric=metric, metric_label=GOAL_METRICS[metric], base=_row(d, pol), rows=rows, best=best)


def cost_outlook(base: Optional[Policy] = None, data: Optional[dict] = None, ahead: str = "2027H2") -> dict:
    """② 원가 전망(매출총이익률 추세)을 넣으면: 배분율 그대로 / 대리점 영향을 지금처럼(연 절감 유지) / 회사 이익을 지금처럼."""
    d = _d(data)
    pol = base or Policy()
    out = gpm_outlook(d, ahead)
    now = _what_if_raw(d, pol)
    fut = replace(pol, ch_gpm=out["gpm_target"])
    rows = [dict(key="keep", label="그대로 두면", share=None if pol.base_rate is not None else pol.share, **_row(d, fut))]
    if pol.base_rate is None:
        for key, label, metric in (("dealer", "대리점 영향을 지금처럼 (연 절감 유지)", "annual_saving"),
                                   ("profit", "회사 이익을 지금처럼 (연 회사 이익 유지)", "annual_profit")):
            g = goal_seek(now[metric], var="share", metric=metric, base=fut, data=d)
            rows.append(dict(key=key, label=label, found=g["found"], share=g["value"],
                             **(_row(d, replace(fut, share=g["value"])) if g["found"] else {})))
    return dict(half=ahead, gpm_now=now["gpm"], gpm_target=out["gpm_target"] + (now["gpm"] - pol.ch_gpm),
                slope_per_half=out["slope_per_half"], r2=out["r2"], fixed_rate=pol.base_rate is not None,
                now=_row(d, pol), rows=rows, note=out["note"])


def breakeven_sales(base: Optional[Policy] = None, data: Optional[dict] = None) -> dict:
    """③ 장려금이 줄어 대리점 매출이 빠지면 언제 현행보다 손해인가 (실적 반응 = 가정값). drop = 손익분기 매출 감소율."""
    d = _d(data)
    pol = replace(base or Policy(), response=0.0)
    cur = _what_if_raw(d, Policy(current=True))
    b = _what_if_raw(d, pol)
    res = dict(current_profit=_won(cur["annual_profit"]), base_profit=_won(b["annual_profit"]),
               gain=_won(b["annual_profit"] - cur["annual_profit"]), sales=_won(b["sales"]), found=False)
    if b["annual_profit"] <= cur["annual_profit"]:
        res["note"] = "실적이 그대로여도 현행보다 회사 이익이 적음"
        return res
    if b["avg_rate"] >= cur["avg_rate"]:
        res["note"] = "평균 장려율이 현행보다 낮지 않아 실적이 줄어들 이유가 없음"
        return res
    g = goal_seek(cur["annual_profit"], var="response", metric="annual_profit", base=pol, data=d)
    if g["found"]:
        x = _what_if_raw(d, replace(pol, response=g["value"]))
        res.update(found=True, response=g["value"], sales_even=_won(x["sales"]), drop=1 - x["sales"] / b["sales"])
    else:
        res["note"] = "가정 범위(장려율 1%p당 실적 0~50%) 안에서는 현행보다 손해가 되지 않음"
    return res


def transition_cap(base: Optional[Policy] = None, caps: Iterable[float] = (0.20, 0.15, 0.10),
                   data: Optional[dict] = None) -> dict:
    """④ 첫 반기 감소 상한(경과 조치): 대리점별 반기 지급액이 '지금 × (1 − 상한)'보다 적으면 그만큼 채워 준다.
    반기 장려금(보류 전) 기준 — 연체 보류·실적 반응은 넣지 않음. 둘째 반기부터는 새 기준 그대로."""
    d = _d(data)
    pay = _card(d, base or Policy())["pay"]
    cur = {a: float(d["R"][a]) for a in d["agencies"] if float(d["R"][a]) > 0}
    cut = sum(cur.values()) - sum(pay[a] for a in cur)
    rows = []
    for c in caps:
        top = {a: max(0.0, cur[a] * (1 - c) - pay[a]) for a in cur}
        add = sum(top.values())
        rows.append(dict(cap=c, n=sum(1 for v in top.values() if v > 0.5), add=_won(add), cut=_won(cut - add)))
    return dict(cut=_won(cut), rows=rows)


# ---------------------------------------------------------------- 진단

def _trend(d: dict, ms: Iterable[str]) -> float:
    """6개월 실적 선형 기울기 ÷ 평균 (월 성장률)."""
    v = [sum(d["sales"][a][ym] for a in ms) for ym in PERIODS]
    return st.linear_regression(range(1, 7), v).slope / st.mean(v)


def diagnosis(data: Optional[dict] = None) -> dict:
    """진단 카드와 그래프 3개 데이터 (근거: docs/경영진보고_장려금정책.md 1·2절). 정황은 부정 판단이 아님(M6)."""
    d = _d(data)
    A, P = d["agencies"], PERIODS
    g01 = _g01(d)
    oth = [a for a in A if a not in g01]
    r0 = d["tot_r"] / d["tot_s"]
    g_now = d["tot_gp"] / d["tot_s"]

    # 1) 이익 잠식과 전망
    out = gpm_outlook(d)
    halves = [dict(half=h["half"], gpm=h["gpm"], fixed_rebate_to_gp=r0 / h["gpm"], fixed_company_margin=h["gpm"] - r0,
                   linked_rate=SHARE * h["gpm"], linked_company_margin=h["gpm"] * (1 - SHARE)) for h in out["halves"]]
    g27 = out["gpm_target"]
    burden = dict(rebate_to_gp_now=d["tot_r"] / d["tot_gp"], rebate_to_gp_outlook=r0 / g27, outlook_half=out["target"],
                  gpm_now=g_now, gpm_outlook=g27, slope_per_half=out["slope_per_half"], r2=out["r2"],
                  current_rate=r0, rebate=_won(d["tot_r"]), gross_profit=_won(d["tot_gp"]),
                  fixed_company_margin_outlook=g27 - r0, linked_company_margin_outlook=g27 * (1 - SHARE),
                  halves=halves, note=out["note"],
                  estimate_note=f"매출총이익 = 실적 × (1 − 대리점 주문 제품 구성 가중 원가율) · {EST_NOTE}")

    # 2) 성장: 시장 vs 회사 같은 제품 vs 채널
    mix, tot_mix = d["all_mix"], sum(d["all_mix"].values())
    market = sum(v / tot_mix * d["market"][p] for p, v in mix.items())
    market_co = sum(w * d["market"][p] for p, w in d["prod_share"].items())  # 회사 전체 제품 구성이면
    same = sum(d["rev_h"]["2026H1"][p] for p in mix) / sum(d["rev_h"]["2025H1"][p] for p in mix) - 1
    same_w = sum(v / tot_mix * (d["rev_h"]["2026H1"][p] / d["rev_h"]["2025H1"][p] - 1) for p, v in mix.items())
    ch, ch_x, ch_g = _trend(d, A) * 12, _trend(d, oth) * 12, _trend(d, g01) * 12
    growth = dict(market=market, company_same_products=same, company_same_products_weighted=same_w,
                  channel=ch, channel_ex_g01=ch_x, g01=ch_g, gap=ch - market,
                  market_company_mix=market_co, mix_effect=market - market_co,
                  note="시장 = 제품군 시장 성장률(m_product_cv) × 대리점 주문 구성, 채널 = 1~6월 추세 연 환산",
                  estimate_note=f"대리점 제품 구성은 {EST_NOTE} (대리점 실적에는 제품 구분이 없음)")

    # 3) 장려율과 실적 (tools/rebate_policy_sim.rate_sales_check와 같은 정의)
    rate = {a: [d["rebate"][a][ym] / d["sales"][a][ym] for ym in P] for a in A}
    x, xd, y = [], [], []
    for a in A:
        m5 = st.mean(rate[a][:5])
        for i in range(5):
            x.append(rate[a][i])
            xd.append(rate[a][i] - m5)
            y.append(d["sales"][a][P[i + 1]] / d["sales"][a][P[i]] - 1)
    tr = {a: _trend(d, [a]) for a in A}
    mr = {a: st.mean(rate[a]) for a in A}
    spreads = [max(rate[a]) - min(rate[a]) for a in A]
    # 같은 대리점에서 더 팔고 덜 받은 가장 큰 사례
    case = None
    for a in A:
        for i in P:
            for j in P:
                si, sj = d["sales"][a][i], d["sales"][a][j]
                ri, rj = d["rebate"][a][i], d["rebate"][a][j]
                if sj > si and rj < ri and (case is None or rj / ri - 1 < case["rebate_change"]):
                    case = dict(agency=a, month_a=i, sales_a=si, rebate_a=ri, rate_a=ri / si,
                                month_b=j, sales_b=sj, rebate_b=rj, rate_b=rj / sj, rebate_change=rj / ri - 1)
    relation = dict(corr_rate_next_growth=st.correlation(x, y), pairs=len(x),
                    corr_within_agency=st.correlation(xd, y),
                    corr_mean_rate_trend=st.correlation([mr[a] for a in A], [tr[a] for a in A]),
                    corr_mean_rate_trend_ex_g01=st.correlation([mr[a] for a in oth], [tr[a] for a in oth]),
                    monthly_spread_median=st.median(spreads), more_sold_less_paid=case)

    # 4) G-01
    g_rates = [r for a in g01 for r in rate[a]]
    o_rates = [r for a in oth for r in rate[a]]
    s_g = sum(d["S"][a] for a in g01)
    r_g = sum(d["R"][a] for a in g01)
    g01_card = dict(members=g01, min_rate=min(g_rates), max_rate=max(g_rates), others_min=min(o_rates),
                    others_max=max(o_rates), overlap=min(g_rates) <= max(o_rates), rate=r_g / s_g,
                    rebate=_won(r_g), excess_vs_avg=_won(r_g - s_g * r0),
                    max_overdue_days=max(d["ar_maxage"][a] for a in g01), trend_annual=ch_g,
                    note="정황이며 부정 확정 아님, 소명 필요(M6)")

    # 5) 장기 연체 집중 (판정단위 기준, 90일 초과 잔액)
    lu = defaultdict(int)
    for a in A:
        lu[d["unit_of"][(a, LAST)]] += d["ar_long"][a]
    tot_long = sum(lu.values())
    top = sorted(((v, u) for u, v in lu.items() if v > 0), reverse=True)
    overdue = dict(total=_won(tot_long), units_with_long=len(top),
                   top5_share=sum(v for v, _ in top[:5]) / tot_long if tot_long else 0.0,
                   top10_share=sum(v for v, _ in top[:10]) / tot_long if tot_long else 0.0,
                   top=[dict(unit=u, amount=_won(v), share=v / tot_long) for v, u in top[:10]])

    # 그래프 ① 연 성장률 4막대
    chart_growth = [dict(label="시장 (회사 전체 구성)", value=market_co, color="gray"),
                    dict(label="시장 (대리점 제품 구성)", value=market, color="gray"),
                    dict(label="회사 같은 제품", value=same, color="gray"),
                    dict(label="대리점 (G-01 제외)", value=ch_x, color="blue"),
                    dict(label="대리점 전체", value=ch, color="blue")]
    # 그래프 ② 장려율 4구간(37곳, 반기 장려율 순으로 10·9·9·9곳) 평균 월 실적 추세 + G-01
    rw = {a: d["R"][a] / d["S"][a] for a in A}
    srt = sorted(oth, key=lambda a: rw[a])
    n = len(srt)
    cuts = [-(-n * k // 4) for k in range(5)]
    names = ("하위", "중하", "중상", "상위")
    chart_tiers = []
    for k in range(4):
        grp = srt[cuts[k]:cuts[k + 1]]
        chart_tiers.append(dict(label=names[k], count=len(grp), rate_min=rw[grp[0]], rate_max=rw[grp[-1]],
                                trend_per_month=st.mean(tr[a] for a in grp), color="blue"))
    chart_tiers.append(dict(label="G-01", count=len(g01), rate_min=min(rw[a] for a in g01),
                            rate_max=max(rw[a] for a in g01), trend_per_month=st.mean(tr[a] for a in g01),
                            color="red"))
    # 그래프 ③ 월 장려율 범위
    chart_range = [dict(label=f"다른 대리점 {len(oth)}곳", min=min(o_rates), max=max(o_rates), color="gray"),
                   dict(label="G-01", min=min(g_rates), max=max(g_rates), color="red")]

    cards = [
        dict(key="burden", title="장려금이 이익을 잠식",
             headline=f"매출총이익의 {burden['rebate_to_gp_now'] * 100:.1f}% → {out['target']} {burden['rebate_to_gp_outlook'] * 100:.1f}%"),
        dict(key="growth", title="장려금이 성장을 사지 못함",
             headline=f"채널 {ch * 100:+.1f}%/년 vs 제품군 시장 {market * 100:+.2f}%/년"),
        dict(key="relation", title="장려율이 실적과 무관",
             headline=f"장려율–다음 달 실적 상관 {relation['corr_rate_next_growth']:.3f}"),
        dict(key="g01", title="G-01 장려율은 다른 대리점과 겹치지 않음",
             headline=f"G-01 최저 {g01_card['min_rate'] * 100:.2f}% > 다른 곳 최고 {g01_card['others_max'] * 100:.2f}%"),
        dict(key="overdue", title="장기 연체 집중",
             headline=f"90일 초과 잔액의 {overdue['top10_share'] * 100:.0f}%가 10곳 (상위 5곳 {overdue['top5_share'] * 100:.0f}%)"),
    ]
    return dict(cards=cards, burden=burden, growth=growth, relation=relation, g01=g01_card, overdue=overdue,
                charts=dict(growth=chart_growth, rate_tiers=chart_tiers, rate_range=chart_range),
                evidence=evidence(Policy(), d))
