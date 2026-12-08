"""통합표 (전처리 데이터, 12/08) — 진단 에이전트가 읽는 손질된 표.

원본(04_원본데이터)을 읽기만 하고, 질문에 필요한 표 4개로 합쳐 data/integrated/에 저장한다.
  ① agency_month.csv          대리점 × 월   : 대상 여부·등록일·장려금 실적·장려금·장려율·승인 상태·주문(금액·건수·제품별)
  ② channel_product_month.csv 채널 × 제품 × 월: 직거래(주문·출고), 대리점 대상·비대상(주문), 회사(손익 매출·원가·매출총이익)
  ③ ar_item.csv               채권 1건      : 거래 상대 구분(대리점 대상·비대상·직거래), 청구·약정, 잔액, 경과일, 매칭 입금
  ④ constants.csv             기준 숫자     : 코드에 적어 둔 숫자 + 원본으로 다시 계산한 값 + 출처·승인 상태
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
}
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

def channel_product_month(root: Path) -> list[dict]:
    elig = {r["agency_id"]: r["rebate_eligible"] == "True" for r in _rows(root, "agency")}
    v = defaultdict(lambda: defaultdict(int))
    for r in _rows(root, "orders"):
        a = r["agency_id"]
        ch = "직거래" if a == "NONE" else ("대리점_대상" if elig.get(a) else "대리점_비대상")
        v[(ch, r["product_id"], r["order_date"][:7])]["order_krw"] += int(r["order_amount_krw"])
    for r in _rows(root, "shipments"):
        v[("직거래", r["product_id"], r["ship_date"][:7])]["shipment_revenue_krw"] += int(r["revenue_krw"])
    for r in _rows(root, "income"):
        k = ("회사_손익", r["product_id"], r["period_ym"])
        for c in ("revenue_krw", "cogs_krw", "gross_profit_krw", "opex_krw", "operating_profit_krw"):
            v[k][c] += int(r[c])
    cols = ("order_krw", "shipment_revenue_krw", "revenue_krw", "cogs_krw", "gross_profit_krw", "opex_krw", "operating_profit_krw")
    out = []
    for (ch, p, ym) in sorted(v):
        m = v[(ch, p, ym)]
        row = dict(channel=ch, product_id=p, ym=ym, **{c: m.get(c) for c in cols})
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
          "constants": constants}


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
