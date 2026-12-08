"""통합표 (전처리 데이터, 12/08) — 진단 에이전트가 읽는 손질된 표.

원본(04_원본데이터)을 읽기만 하고, 질문에 필요한 표 4개로 합쳐 data/integrated/에 저장한다.
  ① agency_month.csv          대리점 × 월   : 대상 여부·등록일·장려금 실적·장려금·장려율·승인 상태·주문(금액·건수·제품별)
  ② channel_product_month.csv 채널 × 제품 × 월: 직거래(주문·출고), 대리점 대상·비대상(주문), 회사(손익) + 수량·단가·대리점 취급
  ③ ar_item.csv               채권 1건      : 거래 상대 구분(대리점 대상·비대상·직거래), 청구·약정, 잔액, 경과일, 매칭 입금
  ④ constants.csv             기준 숫자     : 코드에 적어 둔 숫자 + 원본으로 다시 계산한 값 + 출처·승인 상태
  ⑤ material_fx_month.csv     원료 × 월     : 외화 단가·적용 환율·원화 단가·시장 환율, 쓰는 제품, 대리점 취급 여부
  ⑥ product.csv               제품 1개      : 시장 성장(내부·외부 일치), 대리점 취급·주문 비중, 가동률, 확정 클레임, 주원료 통화, 이익률
  ⑦ customer_month.csv        직거래 고객 × 월: 수주·출고·수주 전년비, 고객 유형·원가 연동 조항·결제 조건
  ⑧ seasonal_index.csv        제품 × 월     : 손익 매출 계절 지수(2024·2025), 대리점취급합·회사전체 줄
  ⑨ agency_profile.csv        대리점 1곳    : 대상 여부·거래 연수·규모 구간·장려율·성장·주력 제품·주문 증감·연체
  ⑩ benchmark.csv             외부 기준선 1개: 업계 평균·채널 벤치마크·제품군 시장 성장 + 관련도(직접/간접)·비교 대상·주의
  ⑫ qual_docs.csv             정성 문서 1개 : 회의록·메모·입찰 요청서·보도 등 — 주제·관련 제품·관련도·확정 여부·한 줄 요지(w07/qual_sources.json)·지문
  manifest.json               원본 파일 지문(sha256)·행 수·만든 시각 (감사 증적, 핵심 확장 ④)

원칙: 원본에 없는 값은 만들지 않는다. 통제용 판정(관련자 묶음, 계좌 일치 등)은 넣지 않는다(사용자 12/08).
사용: python -m w07.integrated   (다시 만들기)  ·  from w07 import integrated as it; it.build()
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from . import policy

OUT = Path(__file__).resolve().parents[1] / "data" / "integrated"
SRC = {
    "rebate": "01_corevia/sales/sales_rebate_payment_cv.csv",
    "agency": "01_corevia/master/m_agency_cv.csv",
    "orders": "01_corevia/sales/sales_orders_cv.csv",
    "shipments": "01_corevia/sales/sales_shipments_cv.csv",
    "customer": "01_corevia/master/m_customer_cv.csv",
    "income": "01_corevia/financials/fin_income_statement_cv.csv",
    "ar": "01_corevia/financials/fin_ar_aging_cv.csv",
    "deposit": "01_corevia/financials/fin_collection_history_cv.csv",
    "product": "01_corevia/master/m_product_cv.csv",
    # 12/08 추가
    "purchase": "01_corevia/procurement/procurement_material_purchase_cv.csv",
    "material": "01_corevia/master/m_material_cv.csv",
    "fx": "05_external/fx/ext_fx_daily.csv",
    "capacity": "01_corevia/production/strat_capacity_cv.csv",
    "claims": "01_corevia/quality/qc_claims_cv.csv",
    "cust_sum": "01_corevia/sales/sales_customer_summary_cv.csv",
    "category": "05_external/market/ext_category_growth.csv",
    "industry": "05_external/benchmark/ext_industry_benchmark.csv",
    "channel_bm": "05_external/benchmark/ext_channel_benchmark.csv",
    "consumption": "01_corevia/production/production_material_consumption_cv.csv",
}
QUAL = Path(__file__).with_name("qual_sources.json")
PRODUCTS = ("PL-01", "PL-02", "PL-03", "PL-04", "PL-05", "PL-06")


def _rows(root: Path, key: str) -> list[dict]:
    with open(root / SRC[key], encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _n(x) -> Optional[int]:
    return None if x in (None, "", "NONE") else int(x)


# ---------------------------------------------------------------- ① 대리점 × 월

def agency_month(root: Path) -> list[dict]:
    ag = {r["agency_id"]: r for r in _rows(root, "agency")}
    reb = {(r["agency_id"], r["period_ym"]): r for r in _rows(root, "rebate")}
    od = defaultdict(lambda: defaultdict(int))
    oc = defaultdict(int)
    for r in _rows(root, "orders"):
        if r["agency_id"] != "NONE":
            k = (r["agency_id"], r["order_date"][:7])
            od[k][r["product_id"]] += int(r["order_amount_krw"])
            oc[k] += 1
    months = sorted({k[1] for k in od} | {k[1] for k in reb})
    out = []
    for a in sorted(ag):
        for ym in months:
            rb, o = reb.get((a, ym)), od.get((a, ym), {})
            if not rb and not o:
                continue
            s, x = (_n(rb["sales_performance_krw"]), _n(rb["rebate_amount_krw"])) if rb else (None, None)
            row = dict(agency_id=a, ym=ym, rebate_eligible=ag[a]["rebate_eligible"] == "True",
                       registered_date=ag[a]["registered_date"],
                       sales_performance_krw=s, rebate_krw=x, rebate_rate=round(x / s, 6) if s and x is not None else None,
                       approval_status=rb["approval_status"] if rb else None,
                       payment_date=None if not rb or rb["payment_date"] == "NONE" else rb["payment_date"],
                       order_krw=sum(o.values()), order_count=oc.get((a, ym), 0))
            row.update({f"order_{p}": o.get(p, 0) for p in PRODUCTS})
            out.append(row)
    return out


# ---------------------------------------------------------------- ② 채널 × 제품 × 월

def carried_products(root: Path) -> set:
    """대리점 취급 제품 = 대리점 주문이 한 건이라도 있는 제품 (원본 주문에서 자동 판정)."""
    return {r["product_id"] for r in _rows(root, "orders") if r["agency_id"] != "NONE"}


def channel_product_month(root: Path) -> list[dict]:
    elig = {r["agency_id"]: r["rebate_eligible"] == "True" for r in _rows(root, "agency")}
    carried = carried_products(root)
    v = defaultdict(lambda: defaultdict(int))
    for r in _rows(root, "orders"):
        a = r["agency_id"]
        ch = "직거래" if a == "NONE" else ("대리점_대상" if elig.get(a) else "대리점_비대상")
        k = (ch, r["product_id"], r["order_date"][:7])
        v[k]["order_krw"] += int(r["order_amount_krw"])
        v[k]["order_qty"] += int(r["order_qty"])
    for r in _rows(root, "shipments"):
        k = ("직거래", r["product_id"], r["ship_date"][:7])
        v[k]["shipment_revenue_krw"] += int(r["revenue_krw"])
        v[k]["shipped_qty"] += int(r["shipped_qty"])
    for r in _rows(root, "income"):
        k = ("회사_손익", r["product_id"], r["period_ym"])
        for c in ("revenue_krw", "cogs_krw", "gross_profit_krw", "opex_krw", "operating_profit_krw"):
            v[k][c] += int(r[c])
    cols = ("order_krw", "order_qty", "shipment_revenue_krw", "shipped_qty", "revenue_krw", "cogs_krw", "gross_profit_krw",
            "opex_krw", "operating_profit_krw")
    out = []
    for (ch, p, ym) in sorted(v):
        m = v[(ch, p, ym)]
        row = dict(channel=ch, product_id=p, ym=ym, agency_carried=p in carried, **{c: m.get(c) for c in cols})
        row["order_unit_price"] = round(m["order_krw"] / m["order_qty"], 2) if m.get("order_qty") else None
        row["shipment_unit_price"] = round(m["shipment_revenue_krw"] / m["shipped_qty"], 2) if m.get("shipped_qty") else None
        row["gpm"] = round(m["gross_profit_krw"] / m["revenue_krw"], 6) if m.get("revenue_krw") else None
        out.append(row)
    return out


# ---------------------------------------------------------------- ③ 채권 1건

def ar_item(root: Path) -> list[dict]:
    elig = {r["agency_id"]: r["rebate_eligible"] == "True" for r in _rows(root, "agency")}
    terms = {r["customer_id"]: _n(r["payment_terms_days"]) for r in _rows(root, "customer")}
    dep = defaultdict(lambda: [0, 0])
    for r in _rows(root, "deposit"):
        dep[r["matched_ar_id"]][0] += 1
        dep[r["matched_ar_id"]][1] += int(r["amount_krw"])
    asof = date.fromisoformat(policy.AR_ASOF)
    out = []
    for r in _rows(root, "ar"):
        a = r["agency_id"]
        party = "직거래" if a == "NONE" else ("대리점_대상" if elig.get(a) else "대리점_비대상")
        aging = int(r["aging_days"])
        out.append(dict(ar_id=r["ar_id"], party_type=party, agency_id=None if a == "NONE" else a,
                        customer_id=None if r["customer_id"] == "NONE" else r["customer_id"],
                        invoice_date=r["invoice_date"], due_date=r["due_date"],
                        terms_days=(date.fromisoformat(r["due_date"]) - date.fromisoformat(r["invoice_date"])).days,
                        customer_terms_days=terms.get(r["customer_id"]),
                        amount_krw=int(r["amount_krw"]), outstanding_krw=int(r["outstanding_krw"]),
                        aging_days=aging, days_since_invoice=(asof - date.fromisoformat(r["invoice_date"])).days,
                        overdue_bucket="미도래" if aging <= 0 else "1~30" if aging <= 30 else "31~90" if aging <= 90 else "90초과",
                        deposit_count=dep[r["ar_id"]][0], deposit_krw=dep[r["ar_id"]][1]))
    return out



# ---------------------------------------------------------------- ⑤ 원료·환율 × 월

def material_fx_month(root: Path) -> list[dict]:
    """원료 × 월 구매: 외화 단가(수량 가중), 적용 환율, 원화 단가 + 시장 환율(USD/KRW 월평균). 원료 → 쓰는 제품."""
    mat = {r["material_id"]: r for r in _rows(root, "material")}
    used = defaultdict(set)
    for r in _rows(root, "product"):
        used[r["main_material_id"]].add(r["product_id"])
    carried = carried_products(root)
    fx = defaultdict(list)
    for r in _rows(root, "fx"):
        fx[r["date"][:7]].append(float(r["usdkrw_close"]))
    agg = defaultdict(lambda: dict(qty=0.0, fx_amt=0.0, krw=0, fxr=0.0, n=0))
    for r in _rows(root, "purchase"):
        k = (r["material_id"], r["purchase_date"][:7])
        q = float(r["qty"])
        a = agg[k]
        a["qty"] += q
        a["fx_amt"] += q * float(r["unit_price_fx"])
        a["krw"] += int(r["amount_krw"])
        a["fxr"] += q * float(r["fx_rate_applied"])
        a["n"] += 1
    out = []
    for (m, ym) in sorted(agg):
        a, mm = agg[(m, ym)], mat.get(m, {})
        out.append(dict(material_id=m, ym=ym, material_name=mm.get("material_name"), sourcing_region=mm.get("sourcing_region"),
                        currency=mm.get("currency"), used_in_products="·".join(sorted(used[m])),
                        agency_carried=bool(used[m] & carried), purchase_count=a["n"], qty=round(a["qty"], 2),
                        unit_price_fx=round(a["fx_amt"] / a["qty"], 4), fx_rate_applied=round(a["fxr"] / a["qty"], 4),
                        unit_price_krw=round(a["krw"] / a["qty"], 2), amount_krw=a["krw"],
                        market_usdkrw_avg=round(sum(fx[ym]) / len(fx[ym]), 2) if fx.get(ym) else None))
    return out


# ---------------------------------------------------------------- ⑬ 제품 × 월 원가 구성

FX_BASE_YM, FX_BASE = "2024-07", 1320.0     # 원본 필수 계산 정의 1.1: Baseline 2024-07, 환율 1,320


def product_cost_month(root: Path) -> list[dict]:
    """손익 원가를 '주원료(생산 투입 기록 × 적용 단가)'와 '기타 원가'로 나눈다.
    원본 정의: COGS는 production_material_consumption_cv.applied_unit_cost_krw 기준 (data_dictionary §3).
    외화 원료는 필수 계산 정의 1.1로 단위당 환율 효과·단가 효과를 낸다 (실효환율 = 적용 단가 ÷ 외화 단가 → 잔차 0)."""
    mat = {r["material_id"]: r for r in _rows(root, "material")}
    carried = carried_products(root)
    inc = {(r["product_id"], r["period_ym"]): r for r in _rows(root, "income")}
    cons = defaultdict(lambda: dict(q=0.0, c=0.0, m=set()))
    for r in _rows(root, "consumption"):
        a = cons[(r["product_id"], r["consumption_date"][:7])]
        q = float(r["consumed_qty"])
        a["q"] += q
        a["c"] += q * float(r["applied_unit_cost_krw"])
        a["m"].add(r["material_id"])
    pf = defaultdict(lambda: [0.0, 0.0])
    for r in _rows(root, "purchase"):
        k = (r["material_id"], r["purchase_date"][:7])
        pf[k][0] += float(r["qty"]) * float(r["unit_price_fx"])
        pf[k][1] += float(r["qty"])
    fxm = defaultdict(list)
    for r in _rows(root, "fx"):
        fxm[r["date"][:7]].append(float(r["usdkrw_close"]))

    def fxp(m, ym):
        v = pf.get((m, ym))
        return v[0] / v[1] if v and v[1] else None

    base_unit = {}
    for (p, ym), a in cons.items():
        if ym == FX_BASE_YM and a["q"]:
            base_unit[p] = a["c"] / a["q"]
    out = []
    for (p, ym) in sorted(inc):
        i, a = inc[(p, ym)], cons.get((p, ym))
        m = sorted(a["m"])[0] if a and a["m"] else None
        cur = mat.get(m, {}).get("currency")
        rev, cogs = int(i["revenue_krw"]), int(i["cogs_krw"])
        mc = round(a["c"]) if a else None
        unit = a["c"] / a["q"] if a and a["q"] else None
        row = dict(product_id=p, ym=ym, agency_carried=p in carried, main_material_id=m, material_currency=cur,
                   revenue_krw=rev, cogs_krw=cogs, material_cost_krw=mc, other_cost_krw=None if mc is None else cogs - mc,
                   material_share_of_cogs=None if mc is None else round(mc / cogs, 4),
                   material_to_revenue=None if mc is None else round(mc / rev, 4),
                   consumed_qty=None if not a else round(a["q"], 2), applied_unit_cost_krw=None if unit is None else round(unit, 2),
                   unit_price_fx=None, effective_fx=None, usdkrw_close_avg=round(sum(fxm[ym]) / len(fxm[ym]), 2) if fxm.get(ym) else None,
                   fx_impact_per_unit=None, unit_price_impact_per_unit=None, residual_per_unit=None)
        if cur == "USD" and unit is not None:
            f, fb = fxp(m, ym), fxp(m, FX_BASE_YM)
            if f and fb and p in base_unit:
                eff = unit / f
                row.update(unit_price_fx=round(f, 4), effective_fx=round(eff, 2),
                           fx_impact_per_unit=round(f * (eff - FX_BASE), 2),
                           unit_price_impact_per_unit=round((f - fb) * FX_BASE, 2),
                           residual_per_unit=round(unit - base_unit[p] - f * (eff - FX_BASE) - (f - fb) * FX_BASE, 2))
        out.append(row)
    return out


# ---------------------------------------------------------------- ⑥ 제품

def product(root: Path) -> list[dict]:
    """제품 1개: 시장 성장(내부 마스터·외부 제품군), 가동률, 품질 클레임, 주원료·통화, 대리점 취급, 손익 이익률."""
    mat = {r["material_id"]: r for r in _rows(root, "material")}
    ext = {r["category"]: float(r["annual_growth_pct"]) for r in _rows(root, "category")}
    cap = {r["product_id"]: r for r in _rows(root, "capacity")}
    carried = carried_products(root)
    cl_all, cl_12 = defaultdict(int), defaultdict(int)
    for r in _rows(root, "claims"):
        if r["defect_confirmed"] == "True":
            cl_all[r["product_id"]] += 1
            if r["claim_date"] >= "2025-07-01":
                cl_12[r["product_id"]] += 1
    ag_ord = defaultdict(int)
    for r in _rows(root, "orders"):
        if r["agency_id"] != "NONE":
            ag_ord[r["product_id"]] += int(r["order_amount_krw"])
    tot_ag = sum(ag_ord.values())
    rv, gp = defaultdict(int), defaultdict(int)
    for r in _rows(root, "income"):
        h = f"{r['period_ym'][:4]}H{1 if int(r['period_ym'][5:7]) <= 6 else 2}"
        rv[(r["product_id"], h)] += int(r["revenue_krw"])
        gp[(r["product_id"], h)] += int(r["gross_profit_krw"])
    g = lambda p, h: round(gp[(p, h)] / rv[(p, h)], 6) if rv.get((p, h)) else None
    out = []
    for r in _rows(root, "product"):
        p, m = r["product_id"], mat.get(r["main_material_id"], {})
        mg, eg = float(r["market_growth_pct"]), ext.get(r["product_name"])
        out.append(dict(product_id=p, product_name=r["product_name"], revenue_share_pct=float(r["revenue_share_pct"]),
                        market_growth_pct=mg, ext_category_growth_pct=eg, market_matches_external=None if eg is None else mg == eg,
                        agency_carried=p in carried, agency_order_share=round(ag_ord[p] / tot_ag, 6) if tot_ag else None,
                        production_line=r["production_line"], utilization_pct=float(cap[p]["utilization_pct"]) if p in cap else None,
                        capacity_snapshot=cap[p]["snapshot_date"] if p in cap else None,
                        confirmed_claims_all=cl_all[p], confirmed_claims_12m=cl_12[p],
                        main_material_id=r["main_material_id"], material_currency=m.get("currency"), material_region=m.get("sourcing_region"),
                        revenue_2026H1_krw=rv[(p, "2026H1")], gpm_2024H1=g(p, "2024H1"), gpm_2026H1=g(p, "2026H1")))
    return out


# ---------------------------------------------------------------- ⑦ 직거래 고객 × 월

def customer_month(root: Path) -> list[dict]:
    cm = {r["customer_id"]: r for r in _rows(root, "customer")}
    out = []
    for r in _rows(root, "cust_sum"):
        c = cm.get(r["customer_id"], {})
        out.append(dict(customer_id=r["customer_id"], ym=r["period_ym"], channel_type=c.get("channel_type"),
                        cost_linked_clause=c.get("cost_linked_clause") == "True", payment_terms_days=_n(c.get("payment_terms_days")),
                        booking_krw=int(r["booking_amount_krw"]), shipment_revenue_krw=int(r["shipment_revenue_krw"]),
                        booking_yoy_pct=None if r["booking_yoy_pct"] == "NONE" else float(r["booking_yoy_pct"])))
    return out


# ---------------------------------------------------------------- ⑧ 계절 지수

def seasonal_index(root: Path) -> list[dict]:
    """제품 × 월 계절 지수 = 그 달 손익 매출 ÷ 그 해 월평균, 2024·2025 평균. '대리점취급합'·'회사전체' 줄 포함."""
    carried = carried_products(root)
    rv = defaultdict(int)
    for r in _rows(root, "income"):
        y, m = r["period_ym"][:4], int(r["period_ym"][5:7])
        if y in ("2024", "2025"):
            for key in (r["product_id"], "회사전체") + (("대리점취급합",) if r["product_id"] in carried else ()):
                rv[(key, y, m)] += int(r["revenue_krw"])
    keys = sorted({k for k, _, _ in rv})
    out = []
    for k in keys:
        idx = {}
        for y in ("2024", "2025"):
            ms = [rv.get((k, y, m), 0) for m in range(1, 13)]
            if all(ms):
                avg = sum(ms) / 12
                idx[y] = [v / avg for v in ms]
        for m in range(1, 13):
            vals = [idx[y][m - 1] for y in idx]
            out.append(dict(product_id=k, month=m, index_2024=round(idx["2024"][m - 1], 4) if "2024" in idx else None,
                            index_2025=round(idx["2025"][m - 1], 4) if "2025" in idx else None,
                            index_avg=round(sum(vals) / len(vals), 4) if vals else None, years=len(vals)))
    return out


# ---------------------------------------------------------------- ⑨ 대리점 프로필

def agency_profile(root: Path) -> list[dict]:
    """대리점 1곳의 특성 요약 (①·③에서 만듦). 통제용 판정(관련자 묶음 등)은 넣지 않는다."""
    am = agency_month(root)
    ar = ar_item(root)
    asof = date.fromisoformat(policy.AR_ASOF)
    by = defaultdict(list)
    for r in am:
        by[r["agency_id"]].append(r)
    arb = defaultdict(list)
    for r in ar:
        if r["agency_id"]:
            arb[r["agency_id"]].append(r)
    half = lambda ym: f"{ym[:4]}H{1 if int(ym[5:7]) <= 6 else 2}"
    prof = []
    for a, rows in sorted(by.items()):
        s = sum(r["sales_performance_krw"] or 0 for r in rows)
        x = sum(r["rebate_krw"] or 0 for r in rows)
        q = lambda ms: sum(r["sales_performance_krw"] or 0 for r in rows if r["ym"] in ms)
        q1, q2 = q(policy.Q1), q(policy.Q2)
        oh = defaultdict(int)
        prodsum = defaultdict(int)
        for r in rows:
            oh[half(r["ym"])] += r["order_krw"]
            if r["ym"] >= "2024-07":
                for p in PRODUCTS:
                    prodsum[p] += r[f"order_{p}"]
        rs = arb.get(a, [])
        amt = sum(r["amount_krw"] for r in rs)
        reg = rows[0]["registered_date"]
        prof.append(dict(agency_id=a, rebate_eligible=rows[0]["rebate_eligible"], registered_date=reg,
                         tenure_years=round((asof - date.fromisoformat(reg)).days / 365.25, 1),
                         sales_2026H1_krw=s or None, rebate_2026H1_krw=x if s else None, rebate_rate_2026H1=round(x / s, 6) if s else None,
                         q2_over_q1=round(q2 / q1 - 1, 6) if q1 else None,
                         q2_over_q1_season_adj=round(q2 / (q1 * policy.SEASON_Q1Q2) - 1, 6) if q1 else None,
                         order_2y_krw=sum(v for h, v in oh.items() if h >= "2024H2"),
                         order_yoy_2026H1=round(oh["2026H1"] / oh["2025H1"] - 1, 6) if oh.get("2025H1") else None,
                         main_product=max(prodsum, key=prodsum.get) if any(prodsum.values()) else None,
                         ar_amount_krw=amt, ar_outstanding_krw=sum(r["outstanding_krw"] for r in rs),
                         ar_over30_ratio=round(sum(r["outstanding_krw"] for r in rs if r["aging_days"] > 30) / amt, 6) if amt else None,
                         ar_max_aging_days=max((r["aging_days"] for r in rs), default=None)))
    el = sorted((p for p in prof if p["sales_2026H1_krw"]), key=lambda p: p["sales_2026H1_krw"])
    n = len(el)
    for i, p in enumerate(el):
        p["size_tier"] = "하위" if i < n // 3 else "중위" if i < 2 * n // 3 else "상위"
    for p in prof:
        p.setdefault("size_tier", None)
    return prof


# ---------------------------------------------------------------- ⑩ 외부·참고 기준선

def benchmark(root: Path) -> list[dict]:
    """외부 기준선 1개 = 1줄. 관련도: 직접(대리점 채널·대리점 취급 제품) / 간접(회사·다른 채널·미취급 제품 비교)."""
    carried = carried_products(root)
    name_to_pid = {r["product_name"]: r["product_id"] for r in _rows(root, "product")}
    out = []
    ind = {"gpm_pct": ("매출총이익률", "%", "회사 매출총이익률 (손익)"), "DSO_days": ("매출채권 회수기간", "일", "채권 청구 후 경과일 (③)"),
           "return_rate_pct": ("반품률", "%", "자료 없음 (Corevia 반품 자료 없음)"),
           "inventory_cover_weeks": ("재고 커버", "주", "자료 없음 (Corevia 재고 자료 없음)"),
           "repurchase_rate_pct": ("90일 재구매율", "%", "자료 없음 (B2B·대리점에 해당 없음)")}
    for r in _rows(root, "industry"):
        nm, unit, cmp_ = ind.get(r["metric"], (r["metric"], "", ""))
        out.append(dict(source=SRC["industry"], kind="업계 평균", subject="업계 전체", metric=nm, value=float(r["value"]), value_unit=unit,
                        related_products="", agency_carried=None, relevance="간접", compare_with=cmp_, note=r["note"]))
    nm = {"return_rate_pct": ("반품률", "%"), "repurchase_rate_pct": ("재구매율", "%"), "contribution_margin_pct": ("공헌이익률", "%")}
    for r in _rows(root, "channel_bm"):
        for c, (m, unit) in nm.items():
            out.append(dict(source=SRC["channel_bm"], kind="채널 벤치마크", subject=r["channel_type"], metric=m, value=float(r[c]), value_unit=unit,
                            related_products="", agency_carried=None, relevance="직접" if r["channel_type"] == "대리점" else "간접",
                            compare_with="대리점 장려금 후 이익률 (추정)" if c == "contribution_margin_pct" and r["channel_type"] == "대리점" else "",
                            note=r["source"] + " — 공헌이익 정의가 회사 계산과 다를 수 있음"))
    for r in _rows(root, "category"):
        pid = name_to_pid.get(r["category"], "")
        out.append(dict(source=SRC["category"], kind="제품군 시장 성장", subject=r["category"], metric="연 시장 성장률",
                        value=float(r["annual_growth_pct"]), value_unit="%", related_products=pid, agency_carried=pid in carried,
                        relevance="직접" if pid in carried else "간접", compare_with="채널·제품별 실제 성장 (②)",
                        note="외부 제품군 성장 (제품 마스터 market_growth_pct와 같음)"))
    return out


# ---------------------------------------------------------------- ⑫ 정성 자료 목록

def qual_docs(root: Path) -> list[dict]:
    """정성 문서 1개 = 1줄 (요지는 사람이 쓴 한 줄, w07/qual_sources.json). 문서 지문을 함께 남긴다."""
    carried = carried_products(root)
    cfg = json.loads(QUAL.read_text(encoding="utf-8"))
    out = []
    for q in cfg["sources"]:
        p = root / q["path"]
        title = next((ln.lstrip("# ").strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.startswith("#")), "")
        prods = q["products"]
        out.append(dict(path=q["path"], title=title, kind=q["kind"], company=q["company"], topics="·".join(q["topics"]),
                        related_products="·".join(prods), agency_carried_products="·".join(p_ for p_ in prods if p_ in carried),
                        relevance=q["relevance"], certainty=q["certainty"], summary=q["summary"], sha256=_sha(p)))
    return out


# ---------------------------------------------------------------- ④ 기준 숫자

def constants(root: Path) -> list[dict]:
    """코드에 적어 둔 기준 숫자를 원본으로 다시 계산해 나란히 둔다 (재계산 불가면 그 이유)."""
    d = policy.load_data(str(root)) if root != policy.original_root() else policy.load_data()
    mix = set(d["all_mix"])
    rv = defaultdict(int)
    for r in _rows(root, "income"):
        if r["product_id"] in mix:
            rv[(r["period_ym"][:4], (int(r["period_ym"][5:7]) - 1) // 3 + 1)] += int(r["revenue_krw"])
    q21 = {y: rv[(y, 2)] / rv[(y, 1)] for y in ("2024", "2025") if rv.get((y, 1))}
    season = sum(q21.values()) / len(q21) if q21 else None
    tot_mix = sum(d["all_mix"].values())
    mk_year = sum(v / tot_mix * d["market"][p] for p, v in d["all_mix"].items())
    mk_q = (1 + mk_year) ** 0.25 - 1
    w = {p: v / sum(d["all_mix"].values()) for p, v in d["all_mix"].items()}   # 대리점 주문 제품 구성 (가중치)
    gpm = {h: 1 - sum(w[p] * d["cogs_h"][h][p] / d["rev_h"][h][p] for p in w)
           for h in ("2024H1", "2026H1") if all(d["rev_h"][h].get(p) for p in w)}
    r0 = d["tot_r"] / d["tot_s"]
    J = json.loads((Path(__file__).with_name("diag_questions.json")).read_text(encoding="utf-8"))["judge"]
    C = [
        ("SEASON_Q1Q2", policy.SEASON_Q1Q2, season, "1→2분기 계절 지수",
         "손익계산서 대리점 취급 제품(PL-01·04·06) 매출 2분기÷1분기, 2024·2025 평균 "
         + ", ".join(f"{y} {v:.4f}" for y, v in q21.items()), "원본 계산"),
        ("CH_GPM", policy.CH_GPM, gpm.get("2026H1"), "대리점 채널 매출총이익률",
         "손익계산서 2026H1, 대리점 주문 제품 구성 가중 (주문 표본 기준 추정)", "원본 계산"),
        ("MARKET_Q", policy.MARKET_Q, 1 + mk_q + 0.03, "분기 시장 성장 + 여유 3%p",
         f"제품 마스터 시장 성장 × 대리점 주문 구성 = 연 {mk_year * 100:.2f}% → 분기 {mk_q * 100:.2f}%, 여유 3%p는 정책 선택",
         "원본 계산 + 정책 선택(여유 3%p)"),
        ("SHARE", policy.SHARE, r0 / gpm["2024H1"] if gpm.get("2024H1") else None, "장려금 몫 (이익 연동)",
         "현행 장려율(2026H1 장려금÷실적) ÷ 원가 상승 전(2024H1) 대리점 제품 구성 가중 매출총이익률. 2024H1 장려금 자료는 없음",
         "원본 계산 + 가정(현행 장려율이 2024H1에도 같았다)"),
        ("BONUS_RATE", policy.BONUS_RATE, None, "성장 가산율", "정책 선택 (원본으로 계산하는 값 아님)", "정책 선택 · 승인 전"),
        ("CAP_SHARE", policy.CAP_SHARE, None, "1곳 상한 (매출총이익 대비)", "정책 선택", "정책 선택 · 승인 전"),
        ("BONUS_POOL_CAP", policy.BONUS_POOL_CAP, None, "가산 총액 상한 (기본 장려금 대비)", "정책 선택", "정책 선택 · 승인 전"),
        ("HOLD_DAYS", 30, None, "연체 보류 기준 일수", "사용자 확정 12/06 (30일 초과)", "확정"),
    ] + [(f"judge.{k}", v, None, "진단 판정 기준", "docs/진단축_설정표 §7", "예시값 · M1 승인 전")
         for k, v in J.items() if not k.startswith("_") and isinstance(v, (int, float))]
    out = []
    for name, coded, recomputed, meaning, source, status in C:
        diff = None if recomputed is None or not isinstance(coded, (int, float)) else round(recomputed - coded, 6)
        out.append(dict(name=name, coded_value=coded, recomputed_value=None if recomputed is None else round(recomputed, 6),
                        diff=diff, matches=None if diff is None else abs(diff) < 5e-4, meaning=meaning, source=source, status=status))
    return out


# ---------------------------------------------------------------- 만들기 · 읽기

TABLES = {"agency_month": agency_month, "channel_product_month": channel_product_month, "ar_item": ar_item,
          "constants": constants, "material_fx_month": material_fx_month, "product": product,
          "customer_month": customer_month, "seasonal_index": seasonal_index, "agency_profile": agency_profile,
          "benchmark": benchmark, "qual_docs": qual_docs, "product_cost_month": product_cost_month}


def build(root: Optional[str] = None, out: Optional[Path] = None) -> dict:
    """원본 → 통합표 4개 + manifest. 원본 폴더는 읽기만 한다."""
    rt = Path(root) if root else policy.original_root()
    od = Path(out) if out else OUT
    od.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, fn in TABLES.items():
        rows = fn(rt)
        with open(od / f"{name}.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            for r in rows:
                w.writerow({k: "" if v is None else v for k, v in r.items()})
        counts[name] = len(rows)
    man = dict(made_at=datetime.now().isoformat(timespec="seconds"), source_root=rt.name, as_of=policy.AR_ASOF,
               sources={k: dict(path=p, sha256=_sha(rt / p), rows=len(_rows(rt, k))) for k, p in SRC.items()},
               tables=counts, note="원본 읽기만. 통제용 판정 열 없음. 다시 만들기: python -m w07.integrated")
    (od / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return man


def load(name: str, folder: Optional[Path] = None) -> list[dict]:
    """저장된 통합표 읽기 (값은 문자열 — 계산하는 쪽에서 형 변환)."""
    with open(Path(folder or OUT) / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":  # pragma: no cover
    m = build()
    print(json.dumps(m["tables"], ensure_ascii=False), "→", OUT)
