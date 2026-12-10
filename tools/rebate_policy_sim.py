"""판매장려금 지급 기준안 시뮬레이션 (1~6월 실제 데이터, 원본 읽기만).

현행 장려금을 기준안 A~D로 다시 계산해 대리점별·관련자 그룹(G-01)·전체로 비교한다.
결과는 마크다운 표로 표준 출력에 찍는다. 파일을 쓰지 않는다 (`> 파일`로 받아서 쓰면 된다).

실행: python tools/rebate_policy_sim.py

정의 (data_dictionary §4 '실질 공헌이익'을 대리점에 맞춤)
- 실질 공헌이익 = 실적 − COGS − 장려금
- COGS = 실적 × 대리점 COGS율
- 대리점 COGS율 = 손익계산서 2026-01~06 제품별 COGS율(Σcogs/Σrevenue)을 그 대리점의 주문 제품 구성(주문 금액)으로 가중
  · 주문은 표본(대리점 주문 전 기간 2024-07~2026-06)이라 금액이 아니라 '구성비'로만 쓴다
  · 주문이 없는 대리점은 대리점 전체 주문 구성비를 쓴다
- 관련자 그룹은 앱의 판정 함수(w07.engine: 대표자·주소·계좌 중 2개 이상 일치, 전이 연결)를 그대로 쓴다.
- 장려금 합계는 청구 240건 전부(승인·미지급·반려 포함)다. 현행 '청구된 장려금'을 기준으로 비교하기 위함.

시나리오
- 현행: 원본 rebate_amount_krw
- A  매출 정률: 모든 대리점 같은 장려율, 총액 = 현행
- B  관련자 그룹 합산 실적 구간제 (월 판정단위 실적 사분위로 4구간, 총액 = 현행)
     B1 체감형(작을수록 높은 장려율) / B2 누진형(클수록 높은 장려율), 구간 간 차이 1%p
     쪼개기 차단액 = (같은 구간표를 대리점별로 따로 적용한 지급액) − (그룹 합산으로 적용한 지급액)
- C  공헌이익 기준: 매출총이익(실적−COGS)에 같은 비율 → C0 총액 동일 / C50 50% / C40 40%
- D  회수 기준 + 연체 보류: A 장려율 × 실적 × 회수율(채권 스냅샷의 Σ(금액−잔액)/Σ금액)
     나머지는 '회수 후 지급'으로 이월. 6월 말 90일 초과 연체 채권이 있는 판정단위(그룹은 그룹 전체)는
     6월분(7월 지급 예정) 지급액을 '보류'로 따로 표시. 상계는 쓰지 않는다.
- E  혼합형: 매출 기본율 + 공헌이익 가산(판정단위 매출총이익률이 전체 가중 기준을 넘는 매출총이익의 50%, 달성 시만)
     + 관련자 그룹 합산 판정 + 연체 비례 보류(6월분 × 90일 초과 잔액/채권 잔액, 완납 시 지급)
     E1 총액 동일 / E2 매출총이익의 50%
- 민감도: 현행 장려율 ±1·±2%p
- 쪼개기 이득 = 0 검사: 기준안마다 (대리점 단위 적용 − 관련자 그룹 단위 적용), G-01 승인 한도(월 200만원) 회피 월별 표,
  상한·정액 보너스 예시와 '5억 이상 x%' 가상 계산
- 장려율과 실적의 관계: 이번 달 장려율 vs 다음 달 실적 증가율(200쌍), 대리점 안 편차, 4분위, 평균 장려율 vs 6개월 추세
- 반응 가정 민감도: 장려율 1%p당 실적 0/1/3% 반응(대칭)일 때 장려금 후 매출총이익 변화와 손익분기
- 3구간 연체 보류 (A·E1·E2 6월분): 판정단위 최대 연체일 0~30일 보류 없음 / 31~90일 × 연체 잔액÷채권 잔액 /
  90일 초과 전액(한도 = 연체 잔액). 완납 시 다음 정산 지급, 상계 없음. 기존 D·E 보류와 비교
- 경영진 선택지 카드 A~D: docs/장려금지급기준_안.md 확정 규칙(채널 이익률 기본율·성장 가산·상한·90일 보류)
- 적격 대리점 추정: 대상 아님 10곳은 실적이 없어 주문 금액 × (대상 대리점의 실적/주문 비율)로 추정 (추정치)
"""
from __future__ import annotations

import csv
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from w07 import engine  # noqa: E402  관련자 판정 함수 재사용
from w07.loader import load_original  # noqa: E402

ROOT = next((p / "04_원본데이터" for p in [APP, APP / "rawdata", *APP.parents] if (p / "04_원본데이터").is_dir()), None)
if ROOT is None:
    sys.exit("04_원본데이터 폴더를 찾지 못했습니다 (손익계산서·주문 파일이 필요합니다).")
C = ROOT / "01_corevia"

PERIODS = [f"2026-{m:02d}" for m in range(1, 7)]
H1 = ("2026-01", "2026-06")
OVERDUE = engine.OVERDUE_DAYS  # 90
STEP = 0.01  # 구간 간 장려율 차이 1%p
SENS = (-0.02, -0.01, 0.01, 0.02)


def rows(rel: str) -> list[dict]:
    with open(C / rel, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def won(x: float) -> str:
    return f"{int(round(x)):,}"


def pct(x: float, d: int = 2) -> str:
    return f"{x * 100:.{d}f}%"


def signed(x: float) -> str:
    v = int(round(x))
    return f"{v:+,}"


# ---------------------------------------------------------------- 데이터

def load():
    ds = load_original(ROOT)
    reb = rows("sales/sales_rebate_payment_cv.csv")
    sales = defaultdict(lambda: defaultdict(int))   # agency -> ym -> 실적
    rebate = defaultdict(lambda: defaultdict(int))  # agency -> ym -> 장려금
    status = defaultdict(int)
    for r in reb:
        sales[r["agency_id"]][r["period_ym"]] += int(r["sales_performance_krw"])
        rebate[r["agency_id"]][r["period_ym"]] += int(r["rebate_amount_krw"])
        status[r["approval_status"]] += int(r["rebate_amount_krw"])
    agencies = sorted(sales)

    # 손익계산서 2026 상반기 제품별 COGS율
    inc = [r for r in rows("financials/fin_income_statement_cv.csv") if H1[0] <= r["period_ym"] <= H1[1]]
    rev, cogs = defaultdict(int), defaultdict(int)
    for r in inc:
        rev[r["product_id"]] += int(r["revenue_krw"])
        cogs[r["product_id"]] += int(r["cogs_krw"])
    cogs_rate = {p: cogs[p] / rev[p] for p in rev}

    # 대리점 주문 제품 구성 (표본, 구성비로만 사용)
    orders = [r for r in rows("sales/sales_orders_cv.csv") if r["agency_id"] != "NONE"]
    mix = defaultdict(lambda: defaultdict(int))
    order_h1 = defaultdict(int)
    for r in orders:
        mix[r["agency_id"]][r["product_id"]] += int(r["order_amount_krw"])
        if "2026-01-01" <= r["order_date"] <= "2026-06-30":
            order_h1[r["agency_id"]] += int(r["order_amount_krw"])
    all_mix = defaultdict(int)
    for a in mix:
        for p, v in mix[a].items():
            all_mix[p] += v

    def weighted(m: dict) -> float:
        tot = sum(m.values())
        return sum(v / tot * cogs_rate[p] for p, v in m.items())

    agency_cogs = {a: weighted(mix[a]) if mix[a] else weighted(all_mix) for a in agencies}
    no_order = [a for a in agencies if not mix[a]]

    # 관련자 그룹: 월마다 귀속월 말일 기준 마스터로 판정 (R8, 엔진 함수 그대로)
    unit_of = {}  # (agency, ym) -> 판정단위 ID (그룹이면 G-nn, 아니면 대리점 ID)
    group_members = {}
    for ym in PERIODS:
        master = engine.master_as_of(ds.agencies, engine.period_end(ym))
        links, _ = engine.build_links(master)
        groups = engine.build_groups(master, links)
        g_of = {m: g.group_id for g in groups for m in g.members}
        for g in groups:
            group_members[g.group_id] = g.members
        for a in agencies:
            unit_of[(a, ym)] = g_of.get(a, a)

    # 채권 스냅샷 (aging_days 기준일 2026-06-30)
    ar = [r for r in rows("financials/fin_ar_aging_cv.csv") if r["agency_id"] != "NONE"]
    ar_amt, ar_out, ar_long = defaultdict(int), defaultdict(int), defaultdict(int)
    ar_maxage, ar_due = defaultdict(int), defaultdict(int)
    for r in ar:
        a = r["agency_id"]
        ar_amt[a] += int(r["amount_krw"])
        ar_out[a] += int(r["outstanding_krw"])
        if int(r["aging_days"]) > OVERDUE and int(r["outstanding_krw"]) > 0:
            ar_long[a] += int(r["outstanding_krw"])
        if int(r["outstanding_krw"]) > 0:
            ar_maxage[a] = max(ar_maxage[a], int(r["aging_days"]))
            if int(r["aging_days"]) > 0:
                ar_due[a] += int(r["outstanding_krw"])  # 약정일 지난 잔액 (연체 잔액)

    master_now = engine.master_as_of(ds.agencies, engine.period_end(PERIODS[-1]))
    ineligible = sorted(a for a, x in master_now.items() if not x.rebate_eligible)

    return dict(agencies=agencies, sales=sales, rebate=rebate, status=status, cogs_rate=cogs_rate,
                rev=rev, cogs=cogs, agency_cogs=agency_cogs, no_order=no_order, mix=mix, all_mix=all_mix,
                unit_of=unit_of, group_members=group_members, ar_amt=ar_amt, ar_out=ar_out, ar_long=ar_long, ar_maxage=ar_maxage, ar_due=ar_due,
                ineligible=ineligible, order_h1=order_h1, weighted=weighted)


# ---------------------------------------------------------------- 시나리오

def tier_index(x: float, bounds: list[float]) -> int:
    for i, b in enumerate(bounds):
        if x <= b:
            return i
    return len(bounds)


def round_bound(x: float) -> float:
    return round(x / 1_000_000) * 1_000_000  # 백만원 단위


def simulate(d: dict) -> dict:
    A = d["agencies"]
    S = {a: sum(d["sales"][a].values()) for a in A}
    R = {a: sum(d["rebate"][a].values()) for a in A}
    tot_s, tot_r = sum(S.values()), sum(R.values())
    GP = {a: S[a] * (1 - d["agency_cogs"][a]) for a in A}
    tot_gp = sum(GP.values())
    out = {"S": S, "R": R, "GP": GP, "tot_s": tot_s, "tot_r": tot_r, "tot_gp": tot_gp}
    sc = {"현행": dict(R)}

    # A 매출 정률
    rate_a = tot_r / tot_s
    out["rate_a"] = rate_a
    sc["A 매출 정률"] = {a: S[a] * rate_a for a in A}

    # B 구간제: 판정단위(그룹은 합산) 월 실적
    unit_sales = defaultdict(int)  # (unit, ym) -> 실적
    for a in A:
        for ym in PERIODS:
            unit_sales[(d["unit_of"][(a, ym)], ym)] += d["sales"][a][ym]
    vals = sorted(unit_sales.values())
    q = lambda p: vals[min(len(vals) - 1, int(p * (len(vals) - 1) + 0.5))]  # noqa: E731
    bounds = [round_bound(q(0.25)), round_bound(q(0.5)), round_bound(q(0.75))]
    out["bounds"] = bounds
    out["unit_count"] = len(vals)
    out["unit_tier_n"] = [sum(1 for v in vals if tier_index(v, bounds) == i) for i in range(4)]

    def tier_pay(offsets: list[float], base: float, by_group: bool) -> dict:
        pay = defaultdict(float)
        for a in A:
            for ym in PERIODS:
                x = unit_sales[(d["unit_of"][(a, ym)], ym)] if by_group else d["sales"][a][ym]
                pay[a] += d["sales"][a][ym] * (base + offsets[tier_index(x, bounds)])
        return pay

    def solve_base(offsets: list[float]) -> float:
        # 지급액은 base에 대해 선형: total(base) = total(0) + base × 총실적
        t0 = sum(tier_pay(offsets, 0.0, True).values())
        return (tot_r - t0) / tot_s

    for name, offs in (("B1 그룹합산 구간(체감)", [1.5 * STEP, 0.5 * STEP, -0.5 * STEP, -1.5 * STEP]),
                       ("B2 그룹합산 구간(누진)", [-1.5 * STEP, -0.5 * STEP, 0.5 * STEP, 1.5 * STEP])):
        base = solve_base(offs)
        grp = tier_pay(offs, base, True)
        ind = tier_pay(offs, base, False)
        sc[name] = dict(grp)
        out.setdefault("tiers", {})[name] = [base + o for o in offs]
        out.setdefault("split_block", {})[name] = (sum(ind.values()) - sum(grp.values()), ind)

    # C 공헌이익 기준
    k0 = tot_r / tot_gp
    out["k0"] = k0
    sc["C0 공헌이익 비례(총액 동일)"] = {a: GP[a] * k0 for a in A}
    sc["C50 매출총이익의 50%"] = {a: GP[a] * 0.5 for a in A}
    sc["C40 매출총이익의 40%"] = {a: GP[a] * 0.4 for a in A}

    # D 회수 기준 + 연체 보류
    coll = {a: (d["ar_amt"][a] - d["ar_out"][a]) / d["ar_amt"][a] if d["ar_amt"][a] else 1.0 for a in A}
    long_unit = {d["unit_of"][(a, PERIODS[-1])] for a in A if d["ar_long"][a] > 0}
    d_due = {a: S[a] * rate_a * coll[a] for a in A}            # 회수분 기준 장려금 (상반기)
    d_carry = {a: S[a] * rate_a * (1 - coll[a]) for a in A}    # 미회수분 → 회수 후 지급 (이월)
    held_unit = {a: d["unit_of"][(a, PERIODS[-1])] in long_unit for a in A}
    d_hold = {a: d["sales"][a][PERIODS[-1]] * rate_a * coll[a] if held_unit[a] else 0.0 for a in A}
    d_hold_h1 = {a: d_due[a] if held_unit[a] else 0.0 for a in A}
    sc["D 회수 기준(이번 반기 지급)"] = {a: d_due[a] for a in A}
    out.update(coll=coll, d_carry=d_carry, d_hold=d_hold, d_hold_h1=d_hold_h1, held=held_unit, long_unit=long_unit)

    # E 혼합형: 매출 기본율 + 공헌이익 가산(달성 시만) + 그룹 합산 판정 + 연체 비례 보류
    g_star = tot_gp / tot_s  # 기준 매출총이익률 = 대리점 전체 가중 매출총이익률
    out["g_star"] = g_star

    def e_run(base: float, by_group: bool = True):
        pay, bonus, month = defaultdict(float), defaultdict(float), defaultdict(dict)
        for ym in PERIODS:
            units = defaultdict(list)
            for a in A:
                units[d["unit_of"][(a, ym)] if by_group else a].append(a)
            for ms in units.values():
                s = sum(d["sales"][a][ym] for a in ms)
                gp = sum(d["sales"][a][ym] * (1 - d["agency_cogs"][a]) for a in ms)
                bu = E_SHARE * max(0.0, gp - s * g_star)  # 기준보다 높은 매출총이익의 일부를 가산 (미달 시 감액 없음)
                for a in ms:
                    sh = d["sales"][a][ym] / s if s else 0.0
                    v = d["sales"][a][ym] * base + bu * sh
                    pay[a] += v
                    bonus[a] += bu * sh
                    month[a][ym] = v
        return pay, bonus, month

    _, bonus0, _ = e_run(0.0)
    bonus_tot = sum(bonus0.values())
    out["e_bonus_total"] = bonus_tot
    # 연체 비례 보류: 판정단위의 6월 말 90일 초과 잔액 / 채권 잔액 비율만큼 6월분(7월 지급 예정)을 보류, 완납 시 지급
    ov_unit = defaultdict(lambda: [0, 0])
    for a in A:
        u = d["unit_of"][(a, PERIODS[-1])]
        ov_unit[u][0] += d["ar_long"][a]
        ov_unit[u][1] += d["ar_out"][a]
    ov_ratio = {a: (lambda x: x[0] / x[1] if x[1] else 0.0)(ov_unit[d["unit_of"][(a, PERIODS[-1])]]) for a in A}
    out["ov_ratio"] = ov_ratio
    out["e_base"], out["e_month"], out["e_hold"] = {}, {}, {}
    for name, target in ((E1, tot_r), (E2, 0.5 * tot_gp)):
        base = (target - bonus_tot) / tot_s
        pay, _, month = e_run(base)
        sc[name] = dict(pay)
        out["e_base"][name] = base
        out["e_month"][name] = month
        out["e_hold"][name] = {a: month[a][PERIODS[-1]] * ov_ratio[a] for a in A}

    out["sc"] = sc
    return out


E_SHARE = 0.5  # 공헌이익 가산: 기준 매출총이익률을 넘는 매출총이익의 50%
E1 = "E1 혼합형(총액 동일)"
E2 = "E2 혼합형(매출총이익의 50%)"
LIMIT = engine.THRESHOLD_KRW  # 월 200만원 전결 한도 (그룹 합산 초과 → 영업임원)
CAP_EX = 2_000_000  # 예시: 판정단위 월 상한
BONUS_EX = 100_000  # 예시: 판정단위당 월 정액 보너스


def split_checks(d: dict, o: dict) -> list[tuple]:
    """기준안마다 '대리점 단위 적용 지급액 − 관련자 그룹 단위 적용 지급액'(쪼개기 이득)을 잰다.

    정책 f(판정단위의 월 실적·매출총이익·회수율·90일 초과 여부) → 지급액.
    대리점 단위: 대리점마다 f(자기 값). 그룹 단위: 그룹은 구성원을 합친 값으로 f 한 번.
    """
    A = d["agencies"]
    r = o["rate_a"]
    cg = d["agency_cogs"]

    def coll_of(ms):
        amt = sum(d["ar_amt"][a] for a in ms)
        return (amt - sum(d["ar_out"][a] for a in ms)) / amt if amt else 1.0

    def units(ym, by_group):
        if not by_group:
            return [[a] for a in A]
        u = defaultdict(list)
        for a in A:
            u[d["unit_of"][(a, ym)]].append(a)
        return list(u.values())

    def total(f, by_group, months=PERIODS):
        t = 0.0
        for ym in months:
            for ms in units(ym, by_group):
                s = sum(d["sales"][a][ym] for a in ms)
                gp = sum(d["sales"][a][ym] * (1 - cg[a]) for a in ms)
                long_ = any(d["ar_long"][a] > 0 for a in ms)
                out_ = sum(d["ar_out"][a] for a in ms)
                ov = sum(d["ar_long"][a] for a in ms) / out_ if out_ else 0.0
                t += f(s, gp, coll_of(ms), long_, ov)
        return t

    b = o["bounds"]
    tb1, tb2 = o["tiers"]["B1 그룹합산 구간(체감)"], o["tiers"]["B2 그룹합산 구간(누진)"]
    k0 = o["k0"]
    policies = [
        ("A 매출 정률", lambda s, gp, c, l, ov=0.0: s * r, None, "정률이라 나눠도 합이 같음"),
        ("B1 그룹합산 구간(체감)", lambda s, gp, c, l, ov=0.0: s * tb1[tier_index(s, b)], None,
         "구간: 작을수록 장려율이 높아 나누면 높은 구간을 받음"),
        ("B2 그룹합산 구간(누진)", lambda s, gp, c, l, ov=0.0: s * tb2[tier_index(s, b)], None,
         "구간: 나누면 낮은 구간으로 내려가 오히려 손해 (쪼갤 동기는 없음, 그룹 합산 시 더 받음)"),
        ("C0 공헌이익 비례(총액 동일)", lambda s, gp, c, l, ov=0.0: gp * k0, None, "매출총이익에 비례해 나눠도 합이 같음"),
        ("C50 매출총이익의 50%", lambda s, gp, c, l, ov=0.0: gp * 0.5, None, "같음"),
        ("C40 매출총이익의 40%", lambda s, gp, c, l, ov=0.0: gp * 0.4, None, "같음"),
        ("D 회수 기준(이번 반기 지급)", lambda s, gp, c, l, ov=0.0: s * r * c, None,
         "회수율: 그룹은 구성원 채권을 합쳐 회수율을 다시 계산해 가중이 달라짐 (G-01은 원 단위 차이, 쪼갤수록 손해 방향). 구성원 회수율 차이가 크면 대리점별 적용 시 회수 잘 된 곳이 연체 구성원과 분리돼 더 받을 수 있음"),
        ("D 6월분 보류액", lambda s, gp, c, l, ov=0.0: s * r * c if l else 0.0, [PERIODS[-1]],
         "보류: G-01은 세 곳 모두 90일 초과 연체라 보류 대상은 같고, 차이는 위 회수율 가중 차이뿐. 연체 없는 구성원이 있으면 대리점별 적용 시 그 곳은 보류를 피함 → 그룹 판정 필요"),
        (E1, lambda s, gp, c, l, ov=0.0: s * o["e_base"][E1] + E_SHARE * max(0.0, gp - s * o["g_star"]), None,
         "가산(달성 시만 지급, 미달 감액 없음)의 비대칭: 구성원 중 기준을 넘는 곳만 따로 가산을 받음"),
        (E2, lambda s, gp, c, l, ov=0.0: s * o["e_base"][E2] + E_SHARE * max(0.0, gp - s * o["g_star"]), None, "같음"),
        (f"{E1} 6월분 비례 보류액",
         lambda s, gp, c, l, ov=0.0: (s * o["e_base"][E1] + E_SHARE * max(0.0, gp - s * o["g_star"])) * ov,
         [PERIODS[-1]], "보류 비율: 대리점별이면 연체 비율이 낮은 구성원은 덜 보류됨"),
        (f"(예시) A + 판정단위 월 상한 {CAP_EX:,}", lambda s, gp, c, l, ov=0.0: min(s * r, CAP_EX), None,
         "상한: 나누면 곳마다 상한을 따로 받음"),
        (f"(예시) A + 판정단위 월 정액 보너스 {BONUS_EX:,}", lambda s, gp, c, l, ov=0.0: s * r + BONUS_EX, None,
         "정액 보너스: 곳 수만큼 더 받음"),
    ]
    res = []
    for name, f, months, why in policies:
        ms = months or PERIODS
        ind, grp = total(f, False, ms), total(f, True, ms)
        res.append((name, ind, grp, ind - grp, why))
    return res


def monthly_pay(d: dict, o: dict, members: list[str]) -> dict:
    """기준안별 구성원의 월 지급액 {기준안: {대리점: {월: 금액}}} (그룹 구간은 그룹 합산 실적으로 판정)."""
    r, b, k0, cg = o["rate_a"], o["bounds"], o["k0"], d["agency_cogs"]
    gs = {ym: sum(d["sales"][a][ym] for a in members) for ym in PERIODS}
    t1, t2 = o["tiers"]["B1 그룹합산 구간(체감)"], o["tiers"]["B2 그룹합산 구간(누진)"]
    fs = {
        "현행": lambda a, ym, s: d["rebate"][a][ym],
        "A 매출 정률": lambda a, ym, s: s * r,
        "B1 그룹합산 구간(체감)": lambda a, ym, s: s * t1[tier_index(gs[ym], b)],
        "B2 그룹합산 구간(누진)": lambda a, ym, s: s * t2[tier_index(gs[ym], b)],
        "C0 공헌이익 비례(총액 동일)": lambda a, ym, s: s * (1 - cg[a]) * k0,
        "C50 매출총이익의 50%": lambda a, ym, s: s * (1 - cg[a]) * 0.5,
        "C40 매출총이익의 40%": lambda a, ym, s: s * (1 - cg[a]) * 0.4,
        "D 회수 기준(이번 반기 지급)": lambda a, ym, s: s * r * o["coll"][a],
        E1: lambda a, ym, s: o["e_month"][E1][a][ym],
        E2: lambda a, ym, s: o["e_month"][E2][a][ym],
    }
    return {n: {a: {ym: f(a, ym, d["sales"][a][ym]) for ym in PERIODS} for a in members} for n, f in fs.items()}


RESPONSE = (0.0, 0.01, 0.03)  # 장려율 1%p 변화당 실적 반응 (가정, 대칭)


def rate_sales_check(d: dict, g01: list[str], P) -> None:
    """장려율과 실적의 관계 (1~6월만 있음, 이전 장려금 데이터 없음)."""
    A = d["agencies"]
    rate = {a: [d["rebate"][a][ym] / d["sales"][a][ym] for ym in PERIODS] for a in A}
    x, xd, y = [], [], []
    for a in A:
        m5 = st.mean(rate[a][:5])  # 쌍으로 쓰는 1~5월 평균
        for i in range(5):
            x.append(rate[a][i])
            xd.append(rate[a][i] - m5)
            y.append(d["sales"][a][PERIODS[i + 1]] / d["sales"][a][PERIODS[i]] - 1)
    qs = sorted(x)
    cuts = [qs[len(qs) * k // 4] for k in (1, 2, 3)]
    quart = defaultdict(list)
    for xi, yi in zip(x, y):
        quart[sum(xi >= c for c in cuts)].append(yi)

    def trend(a):
        v = [d["sales"][a][ym] for ym in PERIODS]
        return st.linear_regression(range(1, 7), v).slope / st.mean(v)

    tr = {a: trend(a) for a in A}
    mr = {a: st.mean(rate[a]) for a in A}
    P("## 9. 장려율과 실적의 관계 (데이터 확인)")
    P()
    P("자료는 2026-01~06 장려금뿐이다 (이전 장려금 데이터 없음). 이번 달 장려율과 다음 달 실적 증가율을 짝지어 본다.")
    P()
    P("| 검사 | 값 |")
    P("|---|---:|")
    P(f"| 이번 달 장려율 vs 다음 달 실적 증가율 상관 ({len(x)}쌍) | {st.correlation(x, y):.3f} |")
    P(f"| 같은 대리점 안 장려율 편차(1~5월 평균 대비) vs 다음 달 증가율 상관 | {st.correlation(xd, y):.3f} |")
    P(f"| 대리점별 평균 장려율 vs 6개월 실적 추세(선형 기울기/평균) 상관 ({len(A)}곳) | "
      f"{st.correlation([mr[a] for a in A], [tr[a] for a in A]):.3f} |")
    P()
    P("| 장려율 4분위 | 쌍 수 | 장려율 범위 | 다음 달 실적 증가율 평균 |")
    P("|---|---:|---|---:|")
    bounds = [min(x)] + cuts + [max(x)]
    for k in range(4):
        P(f"| Q{k + 1} | {len(quart[k])} | {pct(bounds[k])} ~ {pct(bounds[k + 1])} | {st.mean(quart[k]) * 100:+.1f}% |")
    P()
    others = [tr[a] for a in A if a not in g01]
    P("G-01 실적 추세 (월 기울기 / 평균): " + " · ".join(f"{a} {tr[a] * 100:+.1f}%" for a in g01)
      + f" (다른 37곳 중앙값 {st.median(others) * 100:+.1f}%)")
    P()


def response_sensitivity(o: dict, P) -> None:
    """반응 가정: 장려율 1%p 변화당 실적이 β% 같은 방향으로 변한다. 장려금 후 매출총이익 변화와 손익분기."""
    S, r0 = o["tot_s"], o["tot_r"] / o["tot_s"]
    g = o["tot_gp"] / o["tot_s"]
    base = S * (g - r0)
    P("## 10. 반응 가정 민감도와 손익분기 (모든 기준안)")
    P()
    P(f"장려금 후 매출총이익(= 실질 공헌이익) 현행 {won(base)}원, 매출총이익률 {pct(g)}. "
      "새 실적 = 실적 × (1 + β × 평균 장려율 변화 %p), 새 이익 = 새 실적 × (매출총이익률 − 새 장려율).")
    P()
    P("| 기준안 | 평균 장려율 | 변화 | " + " | ".join(f"이익 변화 (반응 {b * 100:.0f}%/%p)" for b in RESPONSE)
      + " | 손익분기 실적 변화 | 손익분기 반응률 |")
    P("|---|---:|---:|" + "---:|" * len(RESPONSE) + "---:|---:|")
    for name, pay in o["sc"].items():
        if name == "현행":
            continue
        tot = sum(pay.values())
        if name.startswith("D"):
            tot = o["tot_r"]  # D는 지급 시점 이연: 회수되면 전액 지급 → 최종 장려율은 A와 같음
        nr = tot / S
        dpp = (nr - r0) * 100
        cells = []
        for b in RESPONSE:
            s2 = S * (1 + b * dpp)
            cells.append(signed(s2 * (g - nr) - base))
        if abs(dpp) < 1e-9:
            be, ber = "해당 없음 (총액 동일)", "—"
        else:
            x = (g - r0) / (g - nr) - 1
            be, ber = f"{x * 100:+.1f}%", f"{x / dpp * 100:.1f}%/%p"
        P(f"| {name} | {pct(nr)} | {dpp:+.2f}%p | " + " | ".join(cells) + f" | {be} | {ber} |")
    P()
    P("손익분기 실적 변화 = 새 기준의 이익이 현행과 같아지는 실적 변화율. 손익분기 반응률 = 그 변화를 장려율 변화 %p로 나눈 값 "
      "(실제 반응이 이보다 작으면 새 기준이 이익). D는 이연이라 최종 장려율이 A와 같아 0으로 둔다. "
      "총액 동일 안(A·B·C0·E1)은 평균 장려율이 그대로라 반응 가정의 영향이 없다 (대리점 간 재배분 효과는 반영하지 않음).")
    P()


TIER_NAMES = ("미도래", "1~30일", "31~90일", "90일 초과")


def age_tier(age: int) -> int:
    return 0 if age <= 0 else 1 if age <= 30 else 2 if age <= OVERDUE else 3


def three_tier_hold(d: dict, june: dict, by_group: bool = True) -> tuple[dict, dict]:
    """3구간 보류 (6월분, 상계 없음). 판정단위(그룹은 그룹 내 최대 연체)의 최대 연체일로 구간을 정한다.
    0~30일 보류 없음 / 31~90일 장려금 × 연체 잔액 ÷ 채권 잔액 / 90일 초과 전액(한도 = 판정단위 연체 잔액).
    반환: (대리점별 보류액, 대리점별 구간)
    """
    A = d["agencies"]
    units = defaultdict(list)
    for a in A:
        units[d["unit_of"][(a, PERIODS[-1])] if by_group else a].append(a)
    hold, tier = {}, {}
    for ms in units.values():
        t = age_tier(max(d["ar_maxage"][a] for a in ms))
        pay = sum(june[a] for a in ms)
        due = sum(d["ar_due"][a] for a in ms)
        out_ = sum(d["ar_out"][a] for a in ms)
        if t <= 1:
            h = 0.0
        elif t == 2:
            h = pay * (due / out_ if out_ else 0.0)
        else:
            h = min(pay, due)
        for a in ms:
            hold[a] = h * (june[a] / pay if pay else 0.0)
            tier[a] = t
    return hold, tier


def three_tier_report(d: dict, o: dict, g01: list[str], P) -> None:
    A, last = d["agencies"], PERIODS[-1]
    junes = {
        "현행(참고)": {a: float(d["rebate"][a][last]) for a in A},
        "A 매출 정률": {a: d["sales"][a][last] * o["rate_a"] for a in A},
        E1: {a: o["e_month"][E1][a][last] for a in A},
        E2: {a: o["e_month"][E2][a][last] for a in A},
    }
    P("## 11. 3구간 연체 보류 (6월분 = 7월 지급 예정, 상계 없음)")
    P()
    P("연체일 = 원본 aging_days (약정일 = 청구 후 60일 기준 경과일, 기준일 2026-06-30). 판정단위(관련자 그룹은 그룹 내 최대 연체)의 "
      "최대 연체일로 구간을 정한다. 0~30일 보류 없음(알림) / 31~90일 장려금 × 연체 잔액 ÷ 채권 잔액 / "
      "90일 초과 전액(한도 = 판정단위 연체 잔액). 완납 시 다음 정산에 지급(지급 시기 연기).")
    P()
    res = {n: three_tier_hold(d, j) for n, j in junes.items()}
    tier = res[E2][1]
    P("| 구간 (최대 연체일) | 대리점 수 | " + " | ".join(f"{n} 6월분 | {n} 보류" for n in junes) + " |")
    P("|---|---:|" + "---:|---:|" * len(junes))
    for t in range(4):
        ms = [a for a in A if tier[a] == t]
        P(f"| {TIER_NAMES[t]} | {len(ms)} | " + " | ".join(
            f"{won(sum(junes[n][a] for a in ms))} | {won(sum(res[n][0][a] for a in ms))}" for n in junes) + " |")
    P(f"| 합계 | {len(A)} | " + " | ".join(
        f"{won(sum(junes[n].values()))} | {won(sum(res[n][0].values()))}" for n in junes) + " |")
    P()
    P("보류 방식 비교 (6월분)")
    P()
    P("| 방식 | 기준 | 6월분 장려금 | 보류액 | 보류 비율 | 보류 대리점 수 |")
    P("|---|---|---:|---:|---:|---:|")
    for n in ("A 매출 정률", E1, E2):
        j, h = junes[n], res[n][0]
        P(f"| 3구간 보류 | {n} | {won(sum(j.values()))} | {won(sum(h.values()))} | "
          f"{pct(sum(h.values()) / sum(j.values()), 1)} | {sum(1 for a in A if h[a] > 0.5)} |")
    dj = {a: d["sales"][a][last] * o["rate_a"] * o["coll"][a] for a in A}
    P(f"| 전액 보류 (D) | D 회수 기준 | {won(sum(dj.values()))} | {won(sum(o['d_hold'].values()))} | "
      f"{pct(sum(o['d_hold'].values()) / sum(dj.values()), 1)} | {sum(1 for a in A if o['d_hold'][a] > 0.5)} |")
    for n in (E1, E2):
        h = o["e_hold"][n]
        P(f"| 비례 보류 (E, 90일 초과 잔액 비율) | {n} | {won(sum(junes[n].values()))} | {won(sum(h.values()))} | "
          f"{pct(sum(h.values()) / sum(junes[n].values()), 1)} | {sum(1 for a in A if h[a] > 0.5)} |")
    P()
    P("G-01 판정 (그룹 내 최대 연체)")
    P()
    P("| 대리점 | 최대 연체일 | 연체 잔액 | 채권 잔액 | A 6월분 | A 보류 | E2 6월분 | E2 보류 |")
    P("|---|---:|---:|---:|---:|---:|---:|---:|")
    for a in g01:
        P(f"| {a} | {d['ar_maxage'][a]} | {won(d['ar_due'][a])} | {won(d['ar_out'][a])} | "
          f"{won(junes['A 매출 정률'][a])} | {won(res['A 매출 정률'][0][a])} | {won(junes[E2][a])} | {won(res[E2][0][a])} |")
    P(f"| G-01 | {max(d['ar_maxage'][a] for a in g01)} ({TIER_NAMES[tier[g01[0]]]}) | "
      f"{won(sum(d['ar_due'][a] for a in g01))} | {won(sum(d['ar_out'][a] for a in g01))} | "
      f"{won(sum(junes['A 매출 정률'][a] for a in g01))} | {won(sum(res['A 매출 정률'][0][a] for a in g01))} | "
      f"{won(sum(junes[E2][a] for a in g01))} | {won(sum(res[E2][0][a] for a in g01))} |")
    P()
    P("쪼개기 이득 검사 (대리점별 판정 보류액 − 그룹 판정 보류액, 음수 = 대리점별 판정이면 덜 보류)")
    P()
    P("| 기준 | 그룹 판정 보류 | 대리점별 판정 보류 | 차이 | 검사 |")
    P("|---|---:|---:|---:|---|")
    for n in ("A 매출 정률", E1, E2):
        hg = sum(res[n][0].values())
        hi = sum(three_tier_hold(d, junes[n], by_group=False)[0].values())
        P(f"| {n} | {won(hg)} | {won(hi)} | {signed(hi - hg)} | {'0 통과' if abs(hi - hg) < 1 else '⚠ 경고'} |")
    # 가상: 연체 없는 구성원이 있는 그룹
    P()
    P("가상 예시 (원본 아님): 그룹 X·Y 6월분 각 1,500,000원, X는 120일 연체(연체 잔액 5,000,000원), Y는 연체 없음 → "
      "그룹 판정 보류 3,000,000원, 대리점별 판정 보류 1,500,000원 → Y를 떼어 내면 1,500,000원을 먼저 받음 (쪼개기 이득).")
    P()
    # 31~90일 구간의 비율이 거의 1인 이유와 대안 (분모 = 청구액)
    mid = [a for a in A if tier[a] == 2]
    r_out = sum(d["ar_due"][a] for a in mid) / sum(d["ar_out"][a] for a in mid)
    alt = sum(junes[E2][a] * d["ar_due"][a] / d["ar_amt"][a] for a in mid)
    P(f"31~90일 구간 {len(mid)}곳의 연체 잔액 ÷ 채권 잔액 = {pct(r_out, 1)} (남은 잔액 대부분이 이미 약정일을 지남) "
      f"→ 비례 보류가 사실상 전액 보류. (대안 참고) 분모를 청구액으로 하면 E2 31~90일 보류 {won(alt)}, "
      f"E2 총 보류 {won(sum(res[E2][0][a] for a in A if tier[a] == 3) + alt)}.")
    P()
    P("3구간 보류 대리점 (E2 기준, 보류액 큰 순)")
    P()
    P("| 대리점 | 구간 | 최대 연체일 | E2 6월분 | E2 보류 |")
    P("|---|---|---:|---:|---:|")
    for a in sorted((a for a in A if res[E2][0][a] > 0.5), key=lambda a: -res[E2][0][a]):
        P(f"| {a} | {TIER_NAMES[tier[a]]} | {d['ar_maxage'][a]} | {won(junes[E2][a])} | {won(res[E2][0][a])} |")
    P()


# ---------------------------------------------------------------- 경영진 선택지 카드 (docs/장려금지급기준_안.md 확정 규칙)
CH_GPM = 0.1926       # 채널 매출총이익률 (지급 기준 안의 현재 추정값, 모든 대리점 같은 기본율)
SEASON_Q1Q2 = 1.0897  # 1→2분기 계절 지수 (2024~25 평균)
MARKET_Q = 1.0383     # 분기 시장 성장 0.83% + 여유 3%p
BONUS_RATE = 0.10     # 성장 가산율
CAP_SHARE = 0.65      # 판정단위별 상한: 기본 + 가산 ≤ 매출총이익(채널 이익률 기준)의 65%
BONUS_CAP = 0.03      # 가산 총액 ≤ 그 분기 기본 장려금 총액의 3%
Q1, Q2 = PERIODS[:3], PERIODS[3:]


def hold_rule(d: dict, june: dict, hold_days: int = OVERDUE, by_group: bool = True) -> tuple[dict, dict]:
    """6월분 보류 (상계 없음, 지급 시점 이동). 판정단위(그룹은 합산) 안에 약정일 경과 hold_days일 초과 미회수 잔액이
    있으면 6월분을 판정단위 연체 잔액(약정일 지난 잔액) 한도로 보류. hold_days=0이면 연체 전체, 30·90일도 가능.
    반환: (대리점별 보류액, 판정단위별 {구성원, 6월분, 연체 잔액, 보류액, 한도 걸림})
    """
    A = d["agencies"]
    units = defaultdict(list)
    for a in A:
        units[d["unit_of"][(a, PERIODS[-1])] if by_group else a].append(a)
    hold, info = {}, {}
    for u, ms in units.items():
        ju = sum(june[a] for a in ms)
        due = sum(d["ar_due"][a] for a in ms)
        on = any(d["ar_maxage"][a] > hold_days for a in ms)
        hu = min(ju, due) if on else 0.0
        for a in ms:
            hold[a] = hu * (june[a] / ju if ju else 0.0)
        info[u] = dict(members=ms, june=ju, due=due, hold=hu, bound=on and due < ju,
                       maxage=max(d["ar_maxage"][a] for a in ms))
    return hold, info


def card_policy(d: dict, base_rate: float, by_group: bool = True, ch_gpm: float = CH_GPM,
                bonus_rate: float = BONUS_RATE, cap_share: float = CAP_SHARE, hold_days: int = OVERDUE) -> dict:
    """확정 규칙으로 대리점별 지급액을 계산한다.

    기본 = 월 실적 × 기본율. 성장 가산 = max(0, 2분기 − 1분기 × 1.0897 × 1.0383) × 10% (판정단위, 미달 감액 없음).
    상한: 분기마다 판정단위의 기본 + 가산 ≤ 0.65 × 채널 매출총이익률 × 분기 실적, 가산 총액 ≤ 2분기 기본 총액 × 3%.
    6월분 = 6월 기본 (가산은 분기 정산이라 7월 이후 지급). 보류: 판정단위에 90일 초과 연체가 있으면
    6월분을 판정단위 연체 잔액 한도로 보류 (지급 시점 이동). 판정단위 안에서는 실적 비중으로 나눈다.
    """
    A, last = d["agencies"], PERIODS[-1]
    units = defaultdict(list)
    for a in A:
        units[d["unit_of"][(a, last)] if by_group else a].append(a)
    sq = lambda ms, q: sum(d["sales"][a][ym] for a in ms for ym in q)  # noqa: E731
    cap_rate = cap_share * ch_gpm
    # 1) 판정단위 가산 (상한 1: 판정단위 분기 상한)
    raw, info = {}, {}
    for u, ms in units.items():
        s1, s2 = sq(ms, Q1), sq(ms, Q2)
        thr = s1 * SEASON_Q1Q2 * MARKET_Q
        b = bonus_rate * max(0.0, s2 - thr)
        b = min(b, max(0.0, cap_rate * s2 - base_rate * s2))
        raw[u] = b
        info[u] = (s1, s2, thr, s2 / (s1 * SEASON_Q1Q2) - 1 if s1 else 0.0)
    # 2) 가산 총액 상한
    base_q2 = sum(base_rate * sq(ms, Q2) for ms in units.values())
    tot_b = sum(raw.values())
    scale = min(1.0, BONUS_CAP * base_q2 / tot_b) if tot_b else 1.0
    pay, june, bonus, hold = {}, {}, {}, {}
    for u, ms in units.items():
        su = sq(ms, PERIODS)
        s2 = sq(ms, Q2)
        b = raw[u] * scale
        # 분기 상한을 기본에도 적용 (기본율이 상한율을 넘는 경우)
        base_q = {tuple(q): min(base_rate, cap_rate) * sq(ms, q) for q in (Q1, Q2)}
        ju = min(base_rate, cap_rate) * sum(d["sales"][a][last] for a in ms)
        long_ = any(d["ar_maxage"][a] > hold_days for a in ms)  # hold_rule()과 같은 판정
        hu = min(ju, sum(d["ar_due"][a] for a in ms)) if long_ else 0.0
        for a in ms:
            sh = sum(d["sales"][a][ym] for ym in PERIODS) / su if su else 0.0
            sh2 = sum(d["sales"][a][ym] for ym in Q2) / s2 if s2 else 0.0
            shj = d["sales"][a][last] / sum(d["sales"][m][last] for m in ms)
            bonus[a] = b * sh2
            pay[a] = sum(base_q.values()) * sh + bonus[a]
            june[a] = ju * shj
            hold[a] = hu * shj
    return dict(pay=pay, june=june, bonus=bonus, hold=hold, units=units, info=info, raw=raw, scale=scale,
                base_q2=base_q2, bonus_units=[u for u in units if raw[u] > 0])


def card_report(d: dict, o: dict, g01: list[str], P) -> None:
    A, S, R = d["agencies"], o["S"], o["R"]
    tot_s, tot_r, gp = o["tot_s"], o["tot_r"], o["tot_gp"]
    g = gp / tot_s
    r0 = tot_r / tot_s
    s_g = sum(S[a] for a in g01)
    cards = [("A 현행", None), ("B 매출 정률 12.47%", o["rate_a"]),
             ("C 이익 연동 55.7%", CH_GPM * 0.557), ("D 이익 연동 50%", CH_GPM * 0.50)]
    P("## 12. 경영진 선택지 카드 A~D (확정 규칙, docs/장려금지급기준_안.md)")
    P()
    P(f"공통 조건(B·C·D): 관련자 그룹 합산 판정 / 성장 가산 = max(0, 2분기 − 1분기 × {SEASON_Q1Q2} × {MARKET_Q}) × "
      f"{BONUS_RATE:.0%} (그룹 단위, 미달 감액 없음, 1~6월은 2분기 1회) / 상한: 판정단위 기본 + 가산 ≤ 매출총이익의 "
      f"{CAP_SHARE:.0%} (채널 이익률 {pct(CH_GPM)} 기준 = 실적의 {pct(CAP_SHARE * CH_GPM)}), 가산 총액 ≤ 2분기 기본 총액의 "
      f"{BONUS_CAP:.0%} / 6월분 90일 초과 연체 판정단위는 연체 잔액 한도로 보류 (지급 시점 이동, 절감 아님).")
    P(f"기본율은 채널 매출총이익률 {pct(CH_GPM)}(지급 기준 안의 추정값)로 정했다. 이익·손익분기는 이 문서의 추정 매출총이익 "
      f"{won(gp)}원(이익률 {pct(g)})으로 계산했다.")
    P()
    rows_, res = [], {}
    for name, rate in cards:
        if rate is None:
            pay = {a: float(R[a]) for a in A}
            june = {a: float(d["rebate"][a][PERIODS[-1]]) for a in A}
            c = dict(pay=pay, june=june, hold=None, bonus=None, split=None, split_hold=None)
        else:
            c = card_policy(d, rate)
            ci = card_policy(d, rate, by_group=False)
            c["split"] = sum(ci["pay"].values()) - sum(c["pay"].values())
            c["split_hold"] = sum(ci["hold"].values()) - sum(c["hold"].values())
            c["base"] = rate
        c["hold0"], c["hold0_info"] = hold_rule(d, c["june"], 0)
        c["split_hold0"] = (sum(hold_rule(d, c["june"], 0, by_group=False)[0].values()) - sum(c["hold0"].values())
                            if c["split"] is not None else None)
        res[name] = c
    for name, c in res.items():
        pay = c["pay"]
        tot = sum(pay.values())
        nr = tot / tot_s
        chg = [(pay[a] - R[a]) / R[a] for a in A]
        gpay = sum(pay[a] for a in g01)
        be = (g - r0) / (g - nr) - 1 if abs(nr - r0) > 1e-12 else None
        jt = sum(c["june"].values())
        row = {
            "기본율": pct(c["base"]) if "base" in c else "기준 없음 (10~17%)",
            "평균 장려율": pct(nr),
            "장려금 ÷ 매출총이익": pct(tot / gp, 1),
            "반기 장려금": won(tot),
            "연 환산 장려금": won(2 * tot),
            "연 절감": won(2 * (tot_r - tot)),
            "회사에 남는 이익 (매출총이익 − 장려금, 반기)": won(gp - tot),
            "G-01 반기 지급 (장려율)": f"{won(gpay)} ({pct(gpay / s_g, 2)})",
            "대리점 평균 변화율": "—" if c["split"] is None else f"{st.mean(chg) * 100:+.1f}%",
            "감소 대리점 수": "—" if c["split"] is None else f"{sum(1 for x in chg if x < -1e-9)}곳",
            "손익분기 (실적이 몇 % 줄면 현행보다 이익 감소)": "—" if be is None else f"{be * 100:+.1f}%",
            "쪼개기 이득 (대리점 단위 − 그룹 단위, 반기)": "재량 지급" if c["split"] is None else signed(c["split"]),
            "6월분 지급 (보류 전)": won(jt),
            "6월분 보류액 (대상 수)": "—" if c["hold"] is None else
            f"{won(sum(c['hold'].values()))} ({sum(1 for a in A if c['hold'][a] > 0.5)}곳)",
            "6월분 지급 (보류 후)": "—" if c["hold"] is None else won(jt - sum(c["hold"].values())),
            "6월분 보류액 · 연체 전체 기준 (대상 수)": ("(참고) " if c["split"] is None else "") +
            f"{won(sum(c['hold0'].values()))} ({sum(1 for a in A if c['hold0'][a] > 0.5)}곳)",
            "6월분 지급 (보류 후) · 연체 전체 기준": ("(참고) " if c["split"] is None else "") +
            won(jt - sum(c["hold0"].values())),
            "연체액 한도에 걸린 판정단위 · 연체 전체 기준": ", ".join(
                u for u, x in c["hold0_info"].items() if x["bound"]) or "없음",
            "성장 가산 총액 (대상)": "—" if c["bonus"] is None else
            f"{won(sum(c['bonus'].values()))} ({', '.join(c['bonus_units']) or '없음'})",
        }
        rows_.append((name, row))
    keys = list(rows_[0][1])
    P("| 항목 | " + " | ".join(n for n, _ in rows_) + " |")
    P("|---|" + "---:|" * len(rows_))
    for k in keys:
        P(f"| {k} | " + " | ".join(r[k] for _, r in rows_) + " |")
    P()
    # 가산 상세
    c = res["C 이익 연동 55.7%"]
    P("성장 가산 판정 (2분기, 판정단위별, 계절 보정 성장률 = 2분기 ÷ (1분기 × 계절 지수) − 1)")
    P()
    P("| 판정단위 | 1분기 실적 | 2분기 실적 | 문턱 실적 | 계절 보정 성장률 | 가산 전 금액 (상한 1 적용) |")
    P("|---|---:|---:|---:|---:|---:|")
    show = sorted(c["units"], key=lambda u: -c["info"][u][3])[:5] + [u for u in c["units"] if u.startswith("G-")]
    for u in dict.fromkeys(show):
        s1, s2, thr, gr = c["info"][u]
        P(f"| {u} | {won(s1)} | {won(s2)} | {won(thr)} | {gr * 100:+.1f}% | {won(c['raw'][u])} |")
    P()
    for name in ("B 매출 정률 12.47%", "C 이익 연동 55.7%", "D 이익 연동 50%"):
        cc = res[name]
        P(f"- {name}: 가산 합계 {won(sum(cc['raw'].values()))} → 총액 상한(2분기 기본 {won(cc['base_q2'])} × 3% = "
          f"{won(BONUS_CAP * cc['base_q2'])}) 적용 배율 {cc['scale']:.3f}, 쪼개기 보류 차이 {signed(cc['split_hold'])}")
    P()
    # 연체 전체 기준 상세
    P("보류 기준 '연체 전체'(약정일 지난 미회수 잔액이 있으면 6월분을 연체 잔액 한도로 보류) 상세")
    P()
    cC = res["C 이익 연동 55.7%"]
    on = [u for u, x in cC["hold0_info"].items() if x["hold"] > 0.5]
    off = [u for u, x in cC["hold0_info"].items() if x["hold"] <= 0.5]
    P(f"보류 판정단위 {len(on)}개 (대리점 {sum(len(cC['hold0_info'][u]['members']) for u in on)}곳), "
      f"제외 {len(off)}개 (약정일 전: {', '.join(sorted(off))})")
    P()
    P("연체액 한도에 걸리는 판정단위 (연체 잔액 < 6월분)")
    P()
    P("| 판정단위 | 최대 연체일 | 연체 잔액 | B 6월분 → 보류 | C 6월분 → 보류 | D 6월분 → 보류 |")
    P("|---|---:|---:|---|---|---|")
    bound = sorted({u for n in ("B 매출 정률 12.47%", "C 이익 연동 55.7%", "D 이익 연동 50%")
                    for u, x in res[n]["hold0_info"].items() if x["bound"]})
    for u in bound:
        xs = [res[n]["hold0_info"][u] for n in ("B 매출 정률 12.47%", "C 이익 연동 55.7%", "D 이익 연동 50%")]
        P(f"| {u} | {xs[0]['maxage']} | {won(xs[0]['due'])} | " + " | ".join(
            f"{won(x['june'])} → {won(x['hold'])}" for x in xs) + " |")
    if not bound:
        P("| 없음 | | | | | |")
    P()
    P("G-01 (그룹 판정, 최대 연체 " + str(cC["hold0_info"]["G-01"]["maxage"]) + "일, 연체 잔액 "
      + won(cC["hold0_info"]["G-01"]["due"]) + "): " + " / ".join(
        f"{n.split()[0]} 6월분 {won(res[n]['hold0_info']['G-01']['june'])} → 보류 {won(res[n]['hold0_info']['G-01']['hold'])}"
        for n in ("B 매출 정률 12.47%", "C 이익 연동 55.7%", "D 이익 연동 50%")))
    P()
    P("쪼개기 이득 (연체 전체 기준 보류, 대리점별 판정 − 그룹 판정): " + " / ".join(
        f"{n.split()[0]} {signed(res[n]['split_hold0'])}" for n in ("B 매출 정률 12.47%", "C 이익 연동 55.7%", "D 이익 연동 50%")))
    P()
    # ※ 추정치 대조
    P("경영진 보고 3-1 ※ 추정치와 대조")
    P()
    P("| 항목 | ※ 추정 | 확정 계산 | 차이 |")
    P("|---|---:|---:|---:|")
    cC, cB = res["C 이익 연동 55.7%"], res["B 매출 정률 12.47%"]
    totC = sum(cC["pay"].values())
    gC = sum(cC["pay"][a] for a in g01)
    beC = (g - r0) / (g - totC / tot_s) - 1
    jB = sum(cB["june"].values())
    for k, est, val, fmt in (
        ("C 연 절감", 65_000_000, 2 * (tot_r - totC), won),
        ("C 회사에 남는 이익 (반기)", 160_000_000, gp - totC, won),
        ("C G-01 반기", 16_900_000, gC, won),
        ("B 6월분 즉시 지급 (보류 전)", 38_000_000, jB, won),
    ):
        P(f"| {k} | 약 {won(est)} | {fmt(val)} | {signed(val - est)} |")
    P(f"| C 손익분기 | 약 −18% | {beC * 100:+.1f}% | {(beC * 100 + 18):+.1f}%p |")
    P()


# ---------------------------------------------------------------- What-if · 민감도 · 목표 역산 (앱으로 옮기기 쉽게 함수로 분리)
BASE_POLICY = dict(share=0.557, bonus_rate=BONUS_RATE, cap_share=CAP_SHARE, hold_days=OVERDUE, ch_gpm=CH_GPM,
                   response=0.0)


def what_if(d: dict, o: dict, policy: dict, response: Optional[float] = None) -> dict:
    """정책 하나의 결과 (반기·연 환산).

    policy: share(장려금 몫) · bonus_rate · cap_share · hold_days · ch_gpm(채널 이익률) · response(장려율 1%p당 실적 반응).
    채널 이익률을 바꾸면 기본율·상한과 함께 실제 매출총이익률도 같은 폭으로 바뀐다고 본다 (원가 시나리오).
    실적 반응: 새 실적 = 실적 × (1 + 반응률 × (새 평균 장려율 − 현행 장려율, %p)), 장려금도 같은 비율로 변한다.
    """
    pol = {**BASE_POLICY, **policy}
    beta = pol["response"] if response is None else response
    rate = pol.get("base_rate") or pol["ch_gpm"] * pol["share"]
    c = card_policy(d, rate, ch_gpm=pol["ch_gpm"], bonus_rate=pol["bonus_rate"], cap_share=pol["cap_share"],
                    hold_days=pol["hold_days"])
    S, r0 = o["tot_s"], o["tot_r"] / o["tot_s"]
    g = o["tot_gp"] / S + (pol["ch_gpm"] - CH_GPM)
    T = sum(c["pay"].values())
    nr = T / S
    k = 1 + beta * (nr - r0) * 100
    S2, T2 = S * k, T * k
    profit = S2 * (g - nr)
    june = sum(c["june"].values())
    return dict(policy=pol, response=beta, base_rate=rate, avg_rate=nr, sales=S2, rebate=T2, gp=S2 * g,
                profit=profit, annual_profit=2 * profit, annual_saving=2 * (o["tot_r"] - T2),
                company_share=1 - T2 / (S2 * g), june=june, hold=sum(c["hold"].values()),
                hold_n=sum(1 for v in c["hold"].values() if v > 0.5), bonus=sum(c["bonus"].values()),
                pay=c["pay"], bonus_units=c["bonus_units"])


def sensitivity(d: dict, o: dict, base: dict, deltas: list[tuple]) -> tuple[dict, list[dict]]:
    """토네이도 데이터. deltas = [(이름, 키, 낮은 값, 높은 값)]. 연 회사 이익 변화가 큰 순으로 돌려준다."""
    b = what_if(d, o, base)
    rows_ = []
    for label, key, lo, hi in deltas:
        rl, rh = what_if(d, o, {**base, key: lo}), what_if(d, o, {**base, key: hi})
        dl, dh = rl["annual_profit"] - b["annual_profit"], rh["annual_profit"] - b["annual_profit"]
        rows_.append(dict(label=label, key=key, lo=lo, hi=hi, res_lo=rl, res_hi=rh, d_lo=dl, d_hi=dh,
                          swing=abs(dh - dl)))
    rows_.sort(key=lambda r: -r["swing"])
    return b, rows_


def goal_seek(fn, target: float, lo: float, hi: float, tol: float = 1e-7) -> Optional[float]:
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


TORNADO = [
    ("장려금 몫 50.7% ↔ 60.7%", "share", 0.507, 0.607),
    ("가산율 5% ↔ 15%", "bonus_rate", 0.05, 0.15),
    ("상한 이익의 60% ↔ 70%", "cap_share", 0.60, 0.70),
    ("보류 기준 연체 전체(0일) ↔ 90일 초과", "hold_days", 0, 90),
    ("채널 이익률 17.76% ↔ 20.76%", "ch_gpm", 0.1776, 0.2076),
    ("실적 반응률 0% ↔ 1%p당 3%", "response", 0.0, 0.03),
]
SHARE_RANGE = (0.0, 1.0)


def whatif_report(d: dict, o: dict, g01: list[str], P) -> None:
    base = dict(BASE_POLICY)
    b, rows_ = sensitivity(d, o, base, TORNADO)
    cur_profit = 2 * (o["tot_gp"] - o["tot_r"])

    def fmt(key, v):
        return ("연체 전체" if v == 0 else f"{v}일 초과") if key == "hold_days" else (f"{v * 100:.0f}%" if key == "response" else pct(v, 2 if key in ("share", "ch_gpm") else 0))

    P("## 13. C안 민감도와 목표 역산")
    P()
    P(f"기준: C안 (몫 55.7%, 가산율 10%, 상한 이익의 65%, 90일 보류, 채널 이익률 19.26%, 실적 반응 0%). "
      f"연 회사 이익(매출총이익 − 장려금, 연 환산) {won(b['annual_profit'])}원, 평균 장려율 {pct(b['avg_rate'])}.")
    P("채널 이익률을 바꾸면 기본율·상한과 함께 실제 매출총이익률도 같은 폭으로 바뀐다고 본다(원가 시나리오). "
      "실적 반응은 현행 장려율(12.47%) 대비 평균 장려율 변화 1%p당 실적이 그 비율만큼 같은 방향으로 변한다(대칭).")
    P()
    P("### 13-1. 민감도 (토네이도 데이터, 영향 큰 순)")
    P()
    P("| 순위 | 변수 | 낮은 값 | 높은 값 | 연 이익 (낮은 값) | 연 이익 (높은 값) | 변화 (낮은 값) | 변화 (높은 값) | 폭 | 6월분 보류액 (낮은 값 → 높은 값) |")
    P("|---:|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for i, r in enumerate(rows_, 1):
        P(f"| {i} | {r['label']} | {fmt(r['key'], r['lo'])} | {fmt(r['key'], r['hi'])} | "
          f"{won(r['res_lo']['annual_profit'])} | {won(r['res_hi']['annual_profit'])} | {signed(r['d_lo'])} | "
          f"{signed(r['d_hi'])} | {won(r['swing'])} | {won(r['res_lo']['hold'])} ({r['res_lo']['hold_n']}곳) → "
          f"{won(r['res_hi']['hold'])} ({r['res_hi']['hold_n']}곳) |")
    P()
    P(f"기준 6월분 보류액 {won(b['hold'])} ({b['hold_n']}곳). 보류는 지급 시점 이동이라 이익 변화가 0이다.")
    P()
    P("보류 기준일별 C안 6월분 (이익 변화 0, hold_days 파라미터)")
    P()
    P("| 보류 기준 | 보류 대상 | 6월분 (보류 전) | 보류액 | 보류 후 지급 |")
    P("|---|---:|---:|---:|---:|")
    for hd in (0, 30, 90):
        r = what_if(d, o, {**base, "hold_days": hd})
        P(f"| {fmt('hold_days', hd)} | {r['hold_n']}곳 | {won(r['june'])} | {won(r['hold'])} | {won(r['june'] - r['hold'])} |")
    P()
    P("### 13-2. 목표 역산 (장려금 몫을 풀어서)")
    P()
    lo, hi = SHARE_RANGE
    f_save = lambda x: what_if(d, o, {**base, "share": x})["annual_saving"]  # noqa: E731
    f_cshare = lambda x: what_if(d, o, {**base, "share": x})["company_share"]  # noqa: E731
    f_profit3 = lambda x: what_if(d, o, {**base, "share": x, "response": 0.03})["annual_profit"]  # noqa: E731
    cur3 = cur_profit  # 반응률 3%에서 현행(장려율 변화 0)의 이익 = 현행 이익
    goals = [
        ("연 절감 1억원", goal_seek(f_save, 100_000_000, lo, hi), 0.0),
        ("연 절감 5,000만원", goal_seek(f_save, 50_000_000, lo, hi), 0.0),
        ("회사 몫 ≥ 40% (장려금 ÷ 매출총이익 ≤ 60%) — 최대 몫", goal_seek(f_cshare, 0.40, lo, hi), 0.0),
        ("반응률 3%에서 연 이익 ≥ 현행 — 경계 몫", goal_seek(f_profit3, cur3, 0.30, hi), 0.03),
    ]
    P("| 목표 | 장려금 몫 | 기본율 | 평균 장려율 | 장려금 ÷ 매출총이익 | 연 장려금 | 연 절감 | 연 회사 이익 | G-01 반기 | 6월분 (보류 전) |")
    P("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for label, x, beta in goals:
        if x is None:
            P(f"| {label} | 불가능 (몫 {pct(lo, 0)}~{pct(hi, 0)} 밖) | | | | | | | | |")
            continue
        r = what_if(d, o, {**base, "share": x, "response": beta})
        P(f"| {label} | {pct(x, 2)} | {pct(r['base_rate'])} | {pct(r['avg_rate'])} | {pct(1 - r['company_share'], 1)} | "
          f"{won(2 * r['rebate'])} | {won(r['annual_saving'])} | {won(r['annual_profit'])} | "
          f"{won(sum(r['pay'][a] for a in g01))} | {won(r['june'])} |")
    P()
    x3 = goals[3][1]
    p0 = what_if(d, o, {**base, "share": 0.0, "response": 0.03})["annual_profit"]
    P(f"반응률 3%: 몫 {pct(x3, 2) if x3 else '—'} 이하이면 연 이익이 현행 이상이다. 몫을 낮출수록 이익이 늘어 "
      f"이 범위 안에서는 하한이 없다 (몫 0%에서도 연 이익 {won(p0)} ≥ 현행 {won(cur3)}; 선형 반응 가정이 큰 인하에는 맞지 않음).")
    # 손익분기 반응률: C안이 현행과 같은 이익이 되는 반응률
    f_beta = lambda bta: what_if(d, o, {**base, "response": bta})["annual_profit"]  # noqa: E731
    bb = goal_seek(f_beta, cur3, 0.0, 0.5)
    P(f"참고: C안이 현행과 같은 이익이 되는 실적 반응률 = 장려율 1%p당 {bb * 100:.1f}%" if bb else "참고: 손익분기 반응률 없음")
    P()


def contrib(out: dict, pay: dict) -> dict:
    return {a: out["GP"][a] - pay[a] for a in out["GP"]}


def ranks(values: dict) -> dict:
    order = sorted(values, key=lambda a: -values[a])
    return {a: i + 1 for i, a in enumerate(order)}


# ---------------------------------------------------------------- 출력

def main() -> None:
    d = load()
    o = simulate(d)
    A, S, R = d["agencies"], o["S"], o["R"]
    d["sales_tot"] = S
    g01 = list(d["group_members"].get("G-01", ()))
    P = print

    P("# 판매장려금 지급 기준안 시뮬레이션 — 스크립트 출력")
    P()
    P("## 1. 기초 숫자 (2026-01~06, 대상 대리점 40곳, 청구 240건)")
    P()
    P("| 항목 | 값 |")
    P("|---|---:|")
    P(f"| 총 실적 | {won(o['tot_s'])} |")
    P(f"| 총 장려금 (청구 기준) | {won(o['tot_r'])} |")
    for k in ("승인", "미지급", "반려"):
        P(f"| └ {k} | {won(d['status'].get(k, 0))} |")
    P(f"| 장려금 / 실적 | {pct(o['tot_r'] / o['tot_s'])} |")
    P(f"| 추정 COGS | {won(o['tot_s'] - o['tot_gp'])} |")
    P(f"| 추정 매출총이익 | {won(o['tot_gp'])} |")
    P(f"| 장려금 / 매출총이익 | {pct(o['tot_r'] / o['tot_gp'], 1)} |")
    P(f"| 실질 공헌이익 (매출총이익 − 장려금) | {won(o['tot_gp'] - o['tot_r'])} |")
    P()
    P("제품별 COGS율 (손익계산서 2026-01~06) 과 대리점 주문 구성비 (대리점 주문 전 기간)")
    P()
    P("| 제품 | COGS율 | 대리점 주문 구성비 |")
    P("|---|---:|---:|")
    tm = sum(d["all_mix"].values())
    for p in sorted(d["cogs_rate"]):
        P(f"| {p} | {pct(d['cogs_rate'][p], 1)} | {pct(d['all_mix'].get(p, 0) / tm, 1)} |")
    cr = sorted(d["agency_cogs"].values())
    P()
    P(f"대리점 COGS율 범위 {pct(cr[0], 1)} ~ {pct(cr[-1], 1)}, 주문 없는 대리점(전체 구성비 적용): "
      f"{', '.join(d['no_order']) or '없음'}")
    P()

    # 시나리오 요약
    gp_g = sum(o["GP"][a] for a in g01)
    s_g = sum(S[a] for a in g01)
    P("## 2. 시나리오 요약 (상반기)")
    P()
    P("| 기준안 | 총 지급액 | 현행 대비 | 연 환산 차이 | 실적 대비 | 실질 공헌이익 | G-01 지급 | G-01 장려율 | G-01 공헌이익 순위 |")
    P("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for name, pay in o["sc"].items():
        tot = sum(pay.values())
        cb = contrib(o, pay)
        rk = ranks(cb)
        gpay = sum(pay[a] for a in g01)
        P(f"| {name} | {won(tot)} | {signed(tot - o['tot_r'])} | {signed(2 * (tot - o['tot_r']))} | "
          f"{pct(tot / o['tot_s'])} | {won(sum(cb.values()))} | {won(gpay)} | {pct(gpay / s_g, 1)} | "
          f"{'·'.join(str(rk[a]) for a in g01)} |")
    P()
    P(f"G-01 = {' · '.join(g01)} (실적 {won(s_g)}, 추정 매출총이익 {won(gp_g)}). 순위는 40곳 중 실질 공헌이익 큰 순.")
    P(f"A 정률 장려율 = {pct(o['rate_a'], 3)}. C0 비율 = 매출총이익의 {pct(o['k0'], 1)}.")
    P("D는 이번 반기에 지급할 금액만 넣었다. 미회수분은 회수 후 지급(이월)이라 비용이 사라지는 것이 아니다 (4장). "
      "그래서 D의 실질 공헌이익·순위는 이월분을 빼고 계산한 값이다.")
    P("현행 대비 지급액 차이는 다른 조건이 같으면 그대로 영업이익 차이(부호 반대)다.")
    P()
    g_cur = sum(R[a] for a in g01)
    g_a = sum(o["sc"]["A 매출 정률"][a] for a in g01)
    P("### 2-1. 해석용 숫자")
    P()
    P("| 항목 | 값 |")
    P("|---|---:|")
    P(f"| G-01 현행 지급 − A 정률 지급 (기준율 초과분, 반기) | {won(g_cur - g_a)} |")
    P(f"| 같은 금액 연 환산 | {won(2 * (g_cur - g_a))} |")
    P(f"| 현행에서 G-01을 뺀 37곳 장려율 | {pct((o['tot_r'] - g_cur) / (o['tot_s'] - s_g))} |")
    gp_rate = o["tot_gp"] / o["tot_s"]
    for name in ("C50 매출총이익의 50%", "C40 매출총이익의 40%"):
        tot = sum(o["sc"][name].values())
        save = o["tot_r"] - tot
        margin = gp_rate - tot / o["tot_s"]  # 실적 1원이 줄 때 잃는 공헌이익
        be = save / margin
        P(f"| {name}: 절감액이 사라지는 실적 감소 (손익분기) | {won(be)} ({pct(be / o['tot_s'], 1)}) |")
    P()

    # B 구간표와 쪼개기 차단액
    b = o["bounds"]
    P("## 3. B 관련자 그룹 합산 구간제")
    P()
    P(f"판정단위 = 관련자 그룹(합산) 또는 단독 대리점, 월 실적 기준. 판정단위-월 {o['unit_count']}개의 사분위를 백만원 단위로 반올림.")
    P()
    labels = [f"{won(b[0])} 이하", f"{won(b[0])} 초과 ~ {won(b[1])}", f"{won(b[1])} 초과 ~ {won(b[2])}", f"{won(b[2])} 초과"]
    P("| 구간 (판정단위 월 실적) | 판정단위-월 수 | B1 체감 장려율 | B2 누진 장려율 |")
    P("|---|---:|---:|---:|")
    t1, t2 = o["tiers"]["B1 그룹합산 구간(체감)"], o["tiers"]["B2 그룹합산 구간(누진)"]
    for i in range(4):
        P(f"| {labels[i]} | {o['unit_tier_n'][i]} | {pct(t1[i])} | {pct(t2[i])} |")
    P()
    P("쪼개기 차단액 = 같은 구간표를 대리점별로 따로 적용한 지급액 − 그룹 합산으로 적용한 지급액")
    P()
    P("| 기준안 | 대리점별 적용 시 G-01 | 그룹 합산 시 G-01 | 쪼개기 차단액 (반기) | 연 환산 |")
    P("|---|---:|---:|---:|---:|")
    for name in ("B1 그룹합산 구간(체감)", "B2 그룹합산 구간(누진)"):
        blk, ind = o["split_block"][name]
        gi = sum(ind[a] for a in g01)
        gg = sum(o["sc"][name][a] for a in g01)
        P(f"| {name} | {won(gi)} | {won(gg)} | {signed(blk)} | {signed(2 * blk)} |")
    P()
    P("G-01 월별 판정 (그룹 합산 실적과 구간)")
    P()
    P("| 월 | " + " | ".join(g01) + " | 그룹 합산 | 대리점별 구간 | 그룹 구간 |")
    P("|---|" + "---:|" * (len(g01) + 1) + "---|---|")
    for ym in PERIODS:
        xs = [d["sales"][a][ym] for a in g01]
        P(f"| {ym} | " + " | ".join(won(x) for x in xs) + f" | {won(sum(xs))} | "
          + "·".join(str(tier_index(x, b) + 1) for x in xs) + f" | {tier_index(sum(xs), b) + 1} |")
    P()

    # D
    P("## 4. D 회수 기준 + 연체 보류")
    P()
    due = sum(o["sc"]["D 회수 기준(이번 반기 지급)"].values())
    carry, hold, hold_h1 = sum(o["d_carry"].values()), sum(o["d_hold"].values()), sum(o["d_hold_h1"].values())
    held_ag = [a for a in A if o["held"][a]]
    P("| 항목 | 금액 |")
    P("|---|---:|")
    P(f"| A 정률 기준 장려금 (상반기) | {won(o['tot_r'])} |")
    P(f"| 회수분 기준 지급 (상반기) | {won(due)} |")
    P(f"| 미회수분 → 회수 후 지급 (이월) | {won(carry)} |")
    P(f"| 가중 회수율 | {pct(due / (due + carry), 1)} |")
    P(f"| 90일 초과 연체 판정단위의 6월분 보류액 (7월 지급 예정분) | {won(hold)} |")
    P(f"| (참고) 같은 판정단위의 상반기 회수분 기준 전액 | {won(hold_h1)} |")
    P()
    P(f"보류 대상 대리점 {len(held_ag)}곳: {', '.join(held_ag)}")
    P(f"6월 말 90일 초과 연체 잔액 합계: {won(sum(d['ar_long'][a] for a in A))}")
    gh = sum(o["d_hold"][a] for a in g01)
    P(f"G-01 6월분 보류액: {won(gh)} (세 곳 모두 90일 초과 연체 보유)")
    P()

    # 민감도
    P("## 5. 민감도 (현행 장려율에 ±%p 일괄 적용)")
    P()
    base_cb = o["tot_gp"] - o["tot_r"]
    P("| 장려율 변화 | 총 지급액 (반기) | 지급액 변화 (반기) | 지급액 변화 (연 환산) | 실질 공헌이익 (반기) | 공헌이익 변화율 |")
    P("|---|---:|---:|---:|---:|---:|")
    for dp in SENS:
        delta = o["tot_s"] * dp
        P(f"| {dp * 100:+.0f}%p | {won(o['tot_r'] + delta)} | {signed(delta)} | {signed(2 * delta)} | "
          f"{won(base_cb - delta)} | {(-delta / base_cb) * 100:+.1f}% |")
    P()

    # 적격 대리점 추정
    P("## 6. 대상 아님 10곳 (추정치)")
    P()
    elig_order = sum(d["order_h1"][a] for a in A)
    ratio = o["tot_s"] / elig_order if elig_order else 0
    P(f"대상 40곳의 상반기 실적 / 상반기 주문 금액 = {ratio:.2f}배 (주문은 표본, 대리점별 상관 약함 → 추정치).")
    P()
    P("| 대리점 | 상반기 주문 (표본) | 추정 실적 | A 정률 적용 시 추정 장려금 | 추정 COGS율 |")
    P("|---|---:|---:|---:|---:|")
    est_s = est_r = 0.0
    for a in d["ineligible"]:
        m = d["mix"].get(a)
        c = d["weighted"](m) if m else d["weighted"](d["all_mix"])
        s = d["order_h1"][a] * ratio
        est_s += s
        est_r += s * o["rate_a"]
        P(f"| {a} | {won(d['order_h1'][a])} | {won(s)} | {won(s * o['rate_a'])} | {pct(c, 1)} |")
    P(f"| 합계 | {won(sum(d['order_h1'][a] for a in d['ineligible']))} | {won(est_s)} | {won(est_r)} | |")
    P()
    P(f"10곳을 대상에 넣으면 장려금이 약 {won(est_r)}원(반기, 추정) 늘어 총 {won(o['tot_r'] + est_r)}원.")
    P()

    # E 혼합형
    P("## 7. E 혼합형 (매출 기본율 + 공헌이익 가산 + 그룹 합산 판정 + 연체 비례 보류)")
    P()
    P(f"기준 매출총이익률 = 대리점 전체 가중 {pct(o['g_star'])}. 판정단위(그룹은 합산)의 매출총이익률이 이보다 높으면 "
      f"넘는 매출총이익의 {E_SHARE:.0%}를 가산 (달성 시 추가 지급만, 미달 시 기본분 감액 없음).")
    P("연체 비례 보류 = 6월분(7월 지급 예정) × 판정단위의 6월 말 90일 초과 잔액 / 채권 잔액. 완납 시 지급, 상계 없음.")
    P()
    P("| 항목 | E1 총액 동일 | E2 매출총이익의 50% |")
    P("|---|---:|---:|")
    P(f"| 매출 기본율 | {pct(o['e_base'][E1], 3)} | {pct(o['e_base'][E2], 3)} |")
    P(f"| 공헌이익 가산 합계 (반기) | {won(o['e_bonus_total'])} | {won(o['e_bonus_total'])} |")
    gb = sum(o["sc"][E1][a] - d["sales_tot"][a] * o["e_base"][E1] for a in g01)
    P(f"| G-01 가산 (그룹 합산 판정) | {won(gb)} | {won(gb)} |")
    t1, t2 = sum(o["sc"][E1].values()), sum(o["sc"][E2].values())
    P(f"| 총 지급액 (반기, 보류 포함) | {won(t1)} | {won(t2)} |")
    P(f"| 현행 대비 (반기) | {signed(t1 - o['tot_r'])} | {signed(t2 - o['tot_r'])} |")
    h1, h2 = sum(o["e_hold"][E1].values()), sum(o["e_hold"][E2].values())
    P(f"| 6월분 비례 보류액 | {won(h1)} | {won(h2)} |")
    P(f"| (비교) D 6월분 전액 보류 방식 | {won(sum(o['d_hold'].values()))} | |")
    P(f"| G-01 지급 (반기) | {won(sum(o['sc'][E1][a] for a in g01))} | {won(sum(o['sc'][E2][a] for a in g01))} |")
    P(f"| G-01 6월분 보류액 | {won(sum(o['e_hold'][E1][a] for a in g01))} | {won(sum(o['e_hold'][E2][a] for a in g01))} |")
    P()
    gr = sum(o["GP"][a] for a in g01) / s_g
    P(f"G-01 그룹 매출총이익률 {pct(gr)} (기준 {pct(o['g_star'])}). G-01 90일 초과/채권 잔액 비율 "
      f"{pct(o['ov_ratio'][g01[0]], 1)}.")
    nb = sum(1 for a in A if o["sc"][E1][a] - S[a] * o["e_base"][E1] > 0.5)
    nh = sum(1 for a in A if o["e_hold"][E1][a] > 0.5)
    P(f"가산을 받는 대리점 {nb}곳, 비례 보류 대상 {nh}곳.")
    P()
    P("대리점별 증감 (E − 현행, 반기) 큰 순 상·하위 5곳")
    P()
    P("| 대리점 | 현행 | E1 | E1 − 현행 | E2 | E2 − 현행 |")
    P("|---|---:|---:|---:|---:|---:|")
    diff = sorted(A, key=lambda a: o["sc"][E1][a] - R[a], reverse=True)
    for a in diff[:5] + diff[-5:]:
        P(f"| {a} | {won(R[a])} | {won(o['sc'][E1][a])} | {signed(o['sc'][E1][a] - R[a])} | "
          f"{won(o['sc'][E2][a])} | {signed(o['sc'][E2][a] - R[a])} |")
    P()

    # 쪼개기 이득 = 0 검사
    P("## 8. 쪼개기 이득 = 0 검사")
    P()
    P(f"### 8-1. G-01 승인 한도 회피 (월 {LIMIT:,}원 전결 한도, 현행 장려금)")
    P()
    P("| 월 | " + " | ".join(g01) + " | 대리점별 최대 | 그룹 합산 | 대리점별 판정 | 그룹 합산 판정 |")
    P("|---|" + "---:|" * (len(g01) + 2) + "---|---|")
    for ym in PERIODS:
        xs = [d["rebate"][a][ym] for a in g01]
        P(f"| {ym} | " + " | ".join(won(x) for x in xs) + f" | {won(max(xs))} | {won(sum(xs))} | "
          f"{'모두 영업지원팀 전결' if max(xs) <= LIMIT else '영업임원'} | "
          f"{'영업임원' if sum(xs) > LIMIT else '영업지원팀 전결'} |")
    P()
    P("기준안별로 '대리점마다는 한도 이하인데 그룹 합산은 한도 초과'인 달 수 (G-01, 6개월 중)")
    P()
    P("| 기준안 | 회피 가능 달 수 | G-01 그룹 월 합산 범위 |")
    P("|---|---:|---|")
    for name, pay_m in monthly_pay(d, o, g01).items():
        evade = sum(1 for ym in PERIODS if max(pay_m[a][ym] for a in g01) <= LIMIT
                    and sum(pay_m[a][ym] for a in g01) > LIMIT)
        sums = [sum(pay_m[a][ym] for a in g01) for ym in PERIODS]
        P(f"| {name} | {evade} | {won(min(sums))} ~ {won(max(sums))} |")
    P()
    P("### 8-2. 기준안별 쪼개기 이득 (대리점 단위 적용 − 관련자 그룹 단위 적용)")
    P()
    P("| 기준안 | 대리점 단위 적용 | 그룹 단위 적용 | 쪼개기 이득 (반기) | 검사 | 원인 |")
    P("|---|---:|---:|---:|---|---|")
    for name, ind, grp, gain, why in split_checks(d, o):
        ok = abs(gain) < 1
        P(f"| {name} | {won(ind)} | {won(grp)} | {signed(gain)} | {'0 통과' if ok else '⚠ 경고'} | {why} |")
    P()
    P("### 8-3. 가상 계산: '5억 이상이면 x%' 구간제에서 20억을 5억 4곳으로 나누면")
    P()
    P("가정 x = 3%, 5억 미만 2%. 판정을 대리점 단위로 할 때 (가상 숫자, 원본 데이터 아님)")
    P()
    P("| 설계 | 20억 한 곳 | 5억 × 4곳 | 쪼개기 이득 |")
    P("|---|---:|---:|---:|")
    E = 100_000_000
    hypo = [
        ("5억 이상 3% (구간만)", lambda s: s * (0.03 if s >= 5 * E else 0.02)),
        ("+ 대리점당 장려금 상한 3천만원", lambda s: min(s * (0.03 if s >= 5 * E else 0.02), 30_000_000)),
        ("+ 5억 달성 정액 보너스 1천만원", lambda s: s * (0.03 if s >= 5 * E else 0.02) + (10_000_000 if s >= 5 * E else 0)),
        ("체감형: 10억 이상 2% (5억 이상 3%)",
         lambda s: s * (0.02 if s >= 10 * E else 0.03 if s >= 5 * E else 0.02)),
    ]
    for name, f in hypo:
        one, four = f(20 * E), 4 * f(5 * E)
        P(f"| {name} | {won(one)} | {won(four)} | {signed(four - one)} |")
    P()

    # 대리점별
    rate_sales_check(d, g01, P)
    response_sensitivity(o, P)

    three_tier_report(d, o, g01, P)
    card_report(d, o, g01, P)
    whatif_report(d, o, g01, P)

    P("## 14. 대리점별 비교 (상반기, 원)")
    P()
    cur_cb = contrib(o, R)
    cur_rk = ranks(cur_cb)
    keys = list(o["sc"])
    short = ["A", "B1", "B2", "C0", "C50", "C40", "D지급", "E1", "E2"]
    P("| 대리점 | 그룹 | 실적 | COGS율 | 현행 | 현행율 | 현행 공헌이익 | 순위 | " + " | ".join(short) + " | D보류(6월) | E1보류(6월) |")
    P("|---|---|---:|---:|---:|---:|---:|---:|" + "---:|" * (len(short) + 2))
    for a in sorted(A, key=lambda a: cur_rk[a]):
        unit = d["unit_of"][(a, PERIODS[-1])]
        P(f"| {a} | {unit if unit != a else ''} | {won(S[a])} | {pct(d['agency_cogs'][a], 1)} | {won(R[a])} | "
          f"{pct(R[a] / S[a], 1)} | {won(cur_cb[a])} | {cur_rk[a]} | "
          + " | ".join(won(o["sc"][k][a]) for k in keys[1:]) + f" | {won(o['d_hold'][a])} | {won(o['e_hold'][E1][a])} |")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
