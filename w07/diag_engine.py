"""경영진 진단 비교 엔진 (12/07). 설정: docs/진단축_설정표_초안_20261207.md · 질문: docs/경영진질문표_초안_20261207.md.

층
  1 자료   : 원본(04_원본데이터/01_corevia)을 읽기만 한다. 없는 파일은 '자료 없음'으로 답한다
             (저장소 사본 data/original에는 일부 파일만 있음).
  2 질문   : w07/diag_questions.json의 질문 하나 = CALCS에 등록된 계산 하나. 질문 추가·우선순위는 설정 파일만 고친다.
  3 자동 훑기(scan): 대리점 지표 × 묶음을 모두 조합해 같은 크기 무작위 묶음과 비교하고,
             대리점 하나는 나머지 대리점과 비교한다(하나 빼기). 사람이 조합을 하나하나 지시하지 않는다.
  4 판정   : 드묾(무작위 5% 밖) · 금액(장려금 합계 1% 이상) · 반복(1분기와 2분기 같은 방향) → 확정 / 가설 / 버린 신호.
             기준은 diag_questions.json 'judge' (예시값, 경영진 M1 승인 전). 반복을 볼 수 없는 지표는 '가설'까지만(R11).

원칙: 결과는 '확인할 거리'이며 부정 판단이 아니다(M6). AI는 이 결과를 인용해 추천만 하고, 결정은 권한 있는 사람(M1~M4).
안전 표시(추정·참고만·작은 묶음)는 코드가 붙이며 AI가 지우지 못한다.

예시
    from w07 import diag_engine as de
    de.run()["questions"]          # 질문 22개의 답
    de.scan()["candidates"][:5]     # 자동 훑기 상위 현상 후보
    python -m w07.diag_engine       # 요약 출력
"""
from __future__ import annotations

import csv
import json
import math
import random
import statistics as st
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from . import policy

CONFIG = Path(__file__).with_name("diag_questions.json")

FILES = {
    "rebate": "01_corevia/sales/sales_rebate_payment_cv.csv",
    "agency": "01_corevia/master/m_agency_cv.csv",
    "ar": "01_corevia/financials/fin_ar_aging_cv.csv",
    "deposit": "01_corevia/financials/fin_collection_history_cv.csv",
    "income": "01_corevia/financials/fin_income_statement_cv.csv",
    "cash": "01_corevia/financials/fin_cash_daily_cv.csv",
    "orders": "01_corevia/sales/sales_orders_cv.csv",
    "shipments": "01_corevia/sales/sales_shipments_cv.csv",
    "customer": "01_corevia/master/m_customer_cv.csv",
    "cust_sum": "01_corevia/sales/sales_customer_summary_cv.csv",
    "purchase": "01_corevia/procurement/procurement_material_purchase_cv.csv",
}
EST = policy.EST_NOTE
MARKET_QTR = policy.MARKET_Q - 1 - 0.03       # 분기 시장 성장 0.83% (MARKET_Q는 여유 3%p 포함)
HALF_ORDERS = ("2024H2", "2025H1", "2025H2", "2026H1")


# ---------------------------------------------------------------- 1 자료

@lru_cache(maxsize=1)
def config() -> dict:
    with open(CONFIG, encoding="utf-8") as f:
        return json.load(f)


def _judge() -> dict:
    return config()["judge"]


@lru_cache(maxsize=None)
def _read(key: str) -> Optional[tuple]:
    """원본 파일 행 (읽기만). 파일이 없으면 None."""
    p = policy.original_root() / FILES[key]
    if not p.is_file():
        return None
    with open(p, encoding="utf-8-sig", newline="") as f:
        return tuple(csv.DictReader(f, delimiter="|"))


def _half(ym: str) -> str:
    return f"{ym[:4]}H{1 if int(ym[5:7]) <= 6 else 2}"


@lru_cache(maxsize=1)
def facts() -> dict:
    """계산용 공통 자료. 정책 계산(policy.load_data)과 같은 정의를 그대로 쓴다."""
    d = policy.load_data()
    A = d["agencies"]
    g01 = policy._g01(d)
    orders = defaultdict(lambda: defaultdict(int))
    for r in _read("orders"):
        if r["agency_id"] != "NONE" and "2024-07-01" <= r["order_date"] <= "2026-06-30":
            orders[r["agency_id"]][_half(r["order_date"])] += int(r["order_amount_krw"])
    return dict(d=d, A=A, g01=g01, ex=[a for a in A if a not in g01], orders=orders)


def _missing(*keys: str) -> list[str]:
    return [k for k in keys if _read(k) is None]


def _ans(text: str, values: Optional[dict] = None, status: str = "확인됨", flags=(), sources=(), signal: bool = False) -> dict:
    return dict(답=text, 값=values or {}, 상태=status, 표시=list(flags), 자료=list(sources), 신호=signal)


def _no_data(keys: list[str]) -> dict:
    return _ans("자료 없음: " + ", ".join(FILES[k] for k in keys), status="자료 없음",
                flags=["원본 파일이 없어 계산하지 않음 (현업 질문 또는 원본 폴더에서 실행)"])


def _p(x: Optional[float], nd: int = 1, sign: bool = False) -> str:
    if x is None:
        return "-"
    return f"{x * 100:+.{nd}f}%" if sign else f"{x * 100:.{nd}f}%"


def _w(x: float) -> str:
    """원 → '1억 2,666만 원' (만 원 아래 버림)."""
    m = int(round(x / 10_000))
    eok, man = divmod(abs(m), 10_000)
    s = (f"{eok}억 " if eok else "") + (f"{man:,}만" if man or not eok else "")
    return ("−" if m < 0 else "") + s.strip() + " 원"


# ---------------------------------------------------------------- 대리점 지표 (자동 훑기와 질문이 함께 씀)

def _rate(d, a, ms=policy.PERIODS):
    s = sum(d["sales"][a][m] for m in ms)
    return sum(d["rebate"][a][m] for m in ms) / s if s else None


def _margin(d, a, ms=policy.PERIODS):
    s = sum(d["sales"][a][m] for m in ms)
    r = sum(d["rebate"][a][m] for m in ms)
    return (s * (1 - d["agency_cogs"][a]) - r) / s if s else None


def _sgrowth(d, members) -> Optional[float]:
    q1 = sum(d["sales"][a][m] for a in members for m in policy.Q1)
    q2 = sum(d["sales"][a][m] for a in members for m in policy.Q2)
    return q2 / (q1 * policy.SEASON_Q1Q2) - 1 if q1 else None


def _vol(d, a) -> Optional[float]:
    v = [d["sales"][a][m] for m in policy.PERIODS]
    ch = [v[i + 1] / v[i] - 1 for i in range(5) if v[i]]
    return st.pstdev(ch) if len(ch) >= 3 else None


def agency_metrics() -> dict[str, dict]:
    """자동 훑기 지표: 이름 → {값(대리점→수), 반복(1·2분기 값), 금액 기준, 표시}."""
    F = facts()
    d, A, O = F["d"], F["A"], F["orders"]
    m = {
        "장려율": dict(v={a: _rate(d, a) for a in A},
                    rep={a: (_rate(d, a, policy.Q1), _rate(d, a, policy.Q2)) for a in A},
                    base=lambda a: d["S"][a], flags=[]),
        "장려금 후 이익률": dict(v={a: _margin(d, a) for a in A},
                          rep={a: (_margin(d, a, policy.Q1), _margin(d, a, policy.Q2)) for a in A},
                          base=lambda a: d["S"][a], flags=[f"추정: {EST}"]),
        "계절 보정 성장": dict(v={a: _sgrowth(d, [a]) for a in A}, rep=None,
                         base=lambda a: sum(d["sales"][a][x] for x in policy.Q1), flags=["2026년 1·2분기 한 번뿐 → 반복 확인 불가"]),
        "주문÷실적(2년)": dict(v={a: sum(O[a][h] for h in HALF_ORDERS) / len(HALF_ORDERS) / d["S"][a] for a in A}, rep=None,
                           base=lambda a: d["S"][a], flags=["주문은 실적의 약 4분의 1 표본"]),
        "주문 증감(26H1÷25H1)": dict(v={a: (O[a]["2026H1"] / O[a]["2025H1"] - 1) if O[a]["2025H1"] else None for a in A},
                                rep=None, base=lambda a: O[a]["2026H1"], flags=["참고만: 대리점 주문은 반기 몇 건뿐 (R3)"],
                                single=False),
        "월 실적 변동성": dict(v={a: _vol(d, a) for a in A}, rep=None, base=lambda a: d["S"][a] / 6,
                         flags=["계절이 모든 곳에 같이 들어 있음 → 상대 비교만"]),
        "연체 잔액÷청구": dict(v={a: (d["ar_due"][a] / d["ar_amt"][a]) if d["ar_amt"][a] else 0.0 for a in A}, rep=None,
                         base=lambda a: d["ar_amt"][a], flags=["채권 6/30 스냅샷 한 시점"]),
    }
    return m


def scan_groups() -> dict[str, dict]:
    """자동 훑기 묶음: 이름 → {구성원, 쓰지 않을 지표(R8: 묶음을 만든 지표로 다시 비교하지 않음)}."""
    F = facts()
    d, A = F["d"], F["A"]
    over30 = [a for a in A if d["ar_maxage"][a] > 30 and d["ar_due"][a] > 0]
    long90 = [a for a in A if d["ar_long"][a] > 0]
    few = sorted(A, key=lambda a: sum(F["orders"][a].values()))[:10]
    return {
        "G-01 (관련자 그룹)": dict(m=F["g01"], skip=[]),
        "30일 초과 연체 보유": dict(m=over30, skip=["연체 잔액÷청구"]),
        "90일 초과 연체 보유": dict(m=long90, skip=["연체 잔액÷청구"]),
        "2년 주문 하위 10곳": dict(m=few, skip=["주문÷실적(2년)", "주문 증감(26H1÷25H1)"]),
    }


# ---------------------------------------------------------------- 3 자동 훑기 · 4 판정

def _med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def judge(rare: bool, amount: float, repeat: Optional[bool]) -> str:
    """드묾 · 금액 · 반복 → 등급 (설정표 §7, R11)."""
    if not rare:
        return "버린 신호"
    if amount >= _judge()["amount_ratio"] * facts()["d"]["tot_r"] and repeat is True:
        return "확정"
    return "가설"


def _random_pct(vals: dict, members: list, pool: list, draws: int, seed: int) -> Optional[float]:
    """무작위 같은 크기 묶음의 중앙값이 이 묶음 중앙값 이상일 확률."""
    obs = _med(vals[a] for a in members)
    pool = [a for a in pool if vals.get(a) is not None]
    if obs is None or len(pool) < len(members):
        return None
    rnd = random.Random(seed)
    sims = [_med(vals[a] for a in rnd.sample(pool, len(members))) for _ in range(draws)]
    return sum(s >= obs for s in sims) / draws


def _rep_same(rep: Optional[dict], members: list, rest: list) -> Optional[bool]:
    """1분기와 2분기 모두 같은 방향으로 나머지와 차이 나면 반복."""
    if not rep:
        return None
    sides = []
    for k in (0, 1):
        g, o = _med(rep[a][k] for a in members), _med(rep[a][k] for a in rest)
        if g is None or o is None:
            return None
        sides.append(g > o)
    return sides[0] == sides[1]


def scan() -> dict:
    """대리점 지표 × 묶음 자동 비교 + 대리점 하나 빼기 비교. 결과는 등급·드묾·금액 순."""
    J = _judge()
    F = facts()
    A = F["A"]
    M, G = agency_metrics(), scan_groups()
    cands, skipped, n = [], [], 0
    for gname, g in G.items():
        members = [a for a in g["m"] if a in A]
        rest = [a for a in A if a not in members]
        for mname, mt in M.items():
            if mname in g["skip"]:
                skipped.append(dict(묶음=gname, 지표=mname, 이유="R8 묶음을 만든 지표로 다시 비교하지 않음"))
                continue
            if not members:
                continue
            n += 1
            vals = mt["v"]
            pct = _random_pct(vals, members, rest, J["draws"], J["seed"])
            if pct is None:
                continue
            gv, ov = _med(vals[a] for a in members), _med(vals[a] for a in rest)
            amount = abs(gv - ov) * sum(mt["base"](a) for a in members)
            rare = pct < J["rare"] or pct > 1 - J["rare"]
            flags = list(mt["flags"]) + (["작은 묶음 (R3)"] if len(members) < J["small_group"] else [])
            cands.append(dict(종류="묶음", 묶음=gname, 지표=mname, 곳수=len(members), 묶음값=gv, 나머지값=ov,
                              무작위_이상확률=pct, 영향금액=round(amount), 반복=_rep_same(mt["rep"], members, rest),
                              등급=judge(rare, amount, _rep_same(mt["rep"], members, rest)), 표시=flags))
    # 대리점 하나 빼기: 나머지의 중앙값·MAD로 robust z
    for mname, mt in M.items():
        vals = mt["v"]
        if mt.get("single") is False:
            skipped.append(dict(묶음="대리점 하나", 지표=mname, 이유="R3 대리점 하나의 반기 주문은 몇 건뿐 → 묶음 비교(무작위)로만 봄"))
            continue
        for a in A:
            if vals.get(a) is None:
                continue
            others = [vals[b] for b in A if b != a and vals.get(b) is not None]
            n += 1
            med = st.median(others)
            mad = st.median(abs(x - med) for x in others) * 1.4826
            if not mad:
                continue
            z = (vals[a] - med) / mad
            if abs(z) < J["outlier_z"]:
                continue
            amount = abs(vals[a] - med) * mt["base"](a)
            rep = None
            if mt["rep"]:
                q = [(mt["rep"][a][k] - st.median(mt["rep"][b][k] for b in A if b != a)) for k in (0, 1)]
                rep = (q[0] > 0) == (q[1] > 0)
            cands.append(dict(종류="대리점", 묶음=a, 지표=mname, 곳수=1, 묶음값=vals[a], 나머지값=med, z=z,
                              영향금액=round(amount), 반복=rep, 등급=judge(True, amount, rep),
                              표시=list(mt["flags"]) + ["대리점 하나 (나머지와 비교)"]))
    order = {"확정": 0, "가설": 1, "버린 신호": 2}

    def strength(c):
        if "z" in c:
            return abs(c["z"]) / 10
        return abs(c["무작위_이상확률"] - 0.5) * 2

    cands.sort(key=lambda c: (order[c["등급"]], -strength(c), -c["영향금액"]))
    return dict(candidates=cands, 비교수=n, 제외=skipped,
                설명=f"지표 {len(M)}개 × 묶음 {len(G)}개 + 대리점 {len(A)}곳 하나 빼기. 판정 기준은 예시값(M1 승인 전).")


# ---------------------------------------------------------------- 2 질문별 계산 (CALCS)

def c_channel_profit():
    F = facts()
    d, A = F["d"], F["A"]
    gp, r, s = d["tot_gp"], d["tot_r"], d["tot_s"]
    mg = {a: _margin(d, a) for a in A}
    co = sum(d["rev_h"]["2026H1"].values())
    share = r / gp
    return _ans(f"2026H1 장려금 후 채널 이익 {_w(gp - r)} (매출총이익 {_w(gp)} − 장려금 {_w(r)}). "
                f"장려금÷매출총이익 {_p(share)} (정책 몫 {_p(policy.SHARE)}). 대리점별 장려금 후 이익률 "
                f"{_p(min(mg.values()), 2)}~{_p(max(mg.values()), 2)} (중앙값 {_p(st.median(mg.values()), 2)}). "
                f"대리점 채널 = 회사 매출의 {_p(s / co, 2)}",
                dict(채널이익=round(gp - r), 매출총이익=round(gp), 장려금=r, 장려금_매출총이익=share,
                     이익률_최소=min(mg.values()), 이익률_최대=max(mg.values()), 이익률_중앙=st.median(mg.values()), 채널비중=s / co),
                status="확인할 거리" if share > policy.SHARE else "확인됨", flags=[f"추정: {EST}"],
                sources=["rebate", "income", "orders"], signal=share > policy.SHARE)


def _purchase_index():
    """원료 원화 단가 분해: 원화 단가 = 외화 단가 × 환율. 분기별 지수(원료별 첫 분기 = 1, 금액 가중)."""
    rows = _read("purchase")
    by = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0, 0.0]))  # mat → 분기 → [qty, fx금액, krw, 건]
    w = defaultdict(float)
    for r in rows:
        dt = r["purchase_date"]
        q = f"{dt[:4]}Q{(int(dt[5:7]) - 1) // 3 + 1}"
        qty, ufx, fx, krw = float(r["qty"]), float(r["unit_price_fx"]), float(r["fx_rate_applied"]), float(r["amount_krw"])
        b = by[r["material_id"]][q]
        b[0] += qty
        b[1] += qty * ufx
        b[2] += qty * ufx * fx
        w[r["material_id"]] += krw
    qs = sorted({q for m in by.values() for q in m})
    tot = sum(w.values())
    idx = {}
    for q in qs:
        lf = lfx = 0.0
        ww = 0.0
        for mat, m in by.items():
            first = next((m[x] for x in qs if m[x][0]), None)
            if not m[q][0] or not first:
                continue
            p_fx, p0_fx = m[q][1] / m[q][0], first[1] / first[0]
            rate, rate0 = m[q][2] / m[q][1], first[2] / first[1]
            lf += w[mat] * math.log(p_fx / p0_fx)
            lfx += w[mat] * math.log(rate / rate0)
            ww += w[mat]
        idx[q] = dict(외화단가=math.exp(lf / ww), 환율=math.exp(lfx / ww), 원화=math.exp((lf + lfx) / ww))
    return qs, idx, tot


def c_cost_trend():
    F = facts()
    out = policy.gpm_outlook(F["d"])
    halves = ", ".join(f"{h['half']} {_p(h['gpm'], 2)}" for h in out["halves"])
    vals = dict(반기이익률={h["half"]: h["gpm"] for h in out["halves"]}, 기울기=out["slope_per_half"], r2=out["r2"],
                전망=out["gpm_target"])
    text = (f"대리점 판매 제품 매출총이익률 {halves} → 반기 {out['slope_per_half'] * 100:+.2f}%p (R² {out['r2']:.3f}), "
            f"이어지면 {out['target']} {_p(out['gpm_target'], 2)}.")
    status, signal, flags = "확인됨", False, ["대리점 제품 구성은 " + EST]
    if _missing("purchase"):
        flags.append("구매 자료 없음 → 원인 분해·선행 지표 계산 안 함")
    else:
        qs, idx, _ = _purchase_index()
        last = qs[-4:]
        ch = [idx[last[i]]["원화"] / idx[last[i - 1]]["원화"] - 1 for i in range(1, len(last))]
        a, b = idx[qs[0]], idx[qs[-1]]
        text += (f" 원가 원인(구매 {qs[0]}→{qs[-1]}, 금액 가중): 원화 단가 {_p(b['원화'] - 1, 1, True)} = "
                 f"외화 단가 {_p(b['외화단가'] / a['외화단가'] - 1, 1, True)} × 환율 {_p(b['환율'] / a['환율'] - 1, 1, True)}. "
                 f"선행 지표(원화 단가 분기 변화) 최근: {', '.join(_p(x, 1, True) for x in ch)}.")
        turned = len(ch) >= 2 and ch[-1] < 0 and ch[-2] < 0
        if turned:
            status, signal = "확인할 거리", True
            text += " → 두 분기 연속 하락: 원가 흐름 전환 신호 (장려금 기준 재검토 알림)."
        else:
            text += " → 전환 신호 없음 (두 분기 연속 하락이 아님)."
        vals.update(구매지수={q: idx[q] for q in qs}, 최근분기변화=ch, 전환신호=turned)
    return _ans(text, vals, status=status, flags=flags, sources=["income", "orders", "purchase"], signal=signal)


def c_cost_passthrough():
    miss = _missing("customer", "cust_sum")
    if miss:
        return _no_data(miss)
    link = {r["customer_id"]: r["cost_linked_clause"] == "True" for r in _read("customer")}
    rev = defaultdict(lambda: defaultdict(int))
    for r in _read("cust_sum"):
        rev[link.get(r["customer_id"])][_half(r["period_ym"])] += int(r["shipment_revenue_krw"])
    g = {k: rev[k]["2026H1"] / rev[k]["2025H1"] - 1 for k in (True, False) if rev[k]["2025H1"]}
    F = facts()
    est = {h: sum(F["orders"][a][h] for a in F["A"]) for h in ("2025H1", "2026H1")}
    ag = est["2026H1"] / est["2025H1"] - 1
    n = Counter(link.values())
    return _ans(f"출고 매출 26H1÷25H1: 원가 연동 조항 있는 직거래 {n[True]}곳 {_p(g.get(True), 1, True)}, "
                f"없는 {n[False]}곳 {_p(g.get(False), 1, True)}, 대리점(주문 기준) {_p(ag, 1, True)}. "
                "원본에 고객별 원가가 없어 이익률로 누가 떠안는지는 직접 비교할 수 없음 → 매출 흐름만 비교 (현업 질문: 조항 적용 실적)",
                dict(조항있음=g.get(True), 조항없음=g.get(False), 대리점주문=ag, 곳수=dict(n)),
                status="현업 질문", flags=["대리점은 주문 표본 기준 (참고)"], sources=["customer", "cust_sum", "orders"])


def c_growth():
    from . import growth_compare as gc
    F = facts()
    d = F["d"]
    perf = gc.group_compare()["실적 2026년 1~6월"]
    units = policy._units(d, policy.LAST, True)
    ug = {u: _sgrowth(d, ms) for u, ms in units.items()}
    gv = [v for v in ug.values() if v is not None]
    med = st.median(gv)
    over0, over_m = sum(v > 0 for v in gv), sum(v > MARKET_QTR for v in gv)
    return _ans(f"2분기÷1분기 실적: 직거래 {_p(perf['직거래']['2분기÷1분기'], 1, True)}, 대상(G-01 제외) "
                f"{_p(perf['대상(G-01 제외)']['2분기÷1분기'], 1, True)}, G-01 {_p(perf['G-01']['2분기÷1분기'], 1, True)} "
                f"(회사 예년 2분기÷1분기 +{(policy.SEASON_Q1Q2 - 1) * 100:.1f}%). 판정 단위 {len(gv)}개 계절 보정 성장 중앙값 {_p(med, 1, True)}, "
                f"0% 초과 {over0}곳, 분기 시장 {_p(MARKET_QTR, 2)} 초과 {over_m}곳",
                dict(직거래=perf["직거래"]["2분기÷1분기"], 대상=perf["대상(G-01 제외)"]["2분기÷1분기"], G01=perf["G-01"]["2분기÷1분기"],
                     단위수=len(gv), 중앙값=med, 영초과=over0, 시장초과=over_m),
                status="확인할 거리" if med < 0 else "확인됨", flags=["1·2분기 한 번 비교 (반복 확인은 다음 반기)"],
                sources=["rebate", "income"], signal=med < 0)


def c_rate_response():
    F = facts()
    d, A, P = F["d"], F["A"], policy.PERIODS
    x, y = [], []
    for a in A:
        for i in range(5):
            x.append(d["rebate"][a][P[i]] / d["sales"][a][P[i]])
            y.append(d["sales"][a][P[i + 1]] / d["sales"][a][P[i]] - 1)
    c = st.correlation(x, y)
    rates = [_rate(d, a) for a in F["ex"]]
    return _ans(f"장려율과 다음 달 실적 증감의 상관 {c:+.3f} ({len(x)}쌍) → "
                + ("지금 자료로는 효과가 보이지 않음" if abs(c) < 0.1 else "관계가 보임 (원인인지는 따로 확인)")
                + f". 단 실적 6개월뿐, G-01 제외 장려율 {_p(min(rates), 1)}~{_p(max(rates), 1)}로 거의 고정 → 효과가 있어도 드러나기 어려움",
                dict(상관=c, 쌍=len(x)), flags=["효과 없음 확정 아님"], sources=["rebate"])


def c_mix_gap():
    F = facts()
    d = F["d"]
    mix, tot = d["all_mix"], sum(d["all_mix"].values())
    mk = sum(v / tot * d["market"][p] for p, v in mix.items())
    co = sum(w * d["market"][p] for p, w in d["prod_share"].items())
    missing = sorted(p for p in d["prod_share"] if p not in mix)
    return _ans(f"시장 성장: 대리점 제품 구성 {_p(mk, 2, True)}/년 vs 회사 전체 구성 {_p(co, 2, True)}/년 → 차이 {(mk - co) * 100:+.2f}%p는 "
                f"취급 제품 탓 (대리점 주문에 없는 제품: {', '.join(missing)}). 장려금으로 풀 문제가 아님",
                dict(대리점구성=mk, 회사구성=co, 차이=mk - co, 미취급=missing), flags=[f"추정: {EST}"], sources=["orders", "income"])


def c_rate_spread():
    F = facts()
    d = F["d"]
    ex = [_rate(d, a) for a in F["ex"]]
    g = [_rate(d, a) for a in F["g01"]]
    return _ans(f"반기 장려율: G-01 제외 {len(ex)}곳 {_p(min(ex), 2)}~{_p(max(ex), 2)} (중앙값 {_p(st.median(ex), 2)}), "
                f"G-01 {len(g)}곳 {_p(min(g), 2)}~{_p(max(g), 2)}. 정해진 식 없이 재량 지급",
                dict(제외_최소=min(ex), 제외_최대=max(ex), 제외_중앙=st.median(ex), g01_최소=min(g), g01_최대=max(g)),
                status="확인할 거리" if min(g) > max(ex) else "확인됨", sources=["rebate"], signal=min(g) > max(ex))


def c_related_group():
    J = _judge()
    F = facts()
    M = agency_metrics()
    out, vals = [], {}
    for name in ("장려율", "장려금 후 이익률"):
        v = M[name]["v"]
        pct = _random_pct(v, F["g01"], F["ex"], J["draws"], J["seed"])
        gv = _med(v[a] for a in F["g01"])
        vals[name] = dict(G01=gv, 나머지=_med(v[a] for a in F["ex"]), 무작위_이상확률=pct)
        out.append(f"{name} G-01 중앙값 {_p(gv, 2)} vs 나머지 {_p(vals[name]['나머지'], 2)} (무작위 같은 크기가 이 값 이상일 확률 {_p(pct, 1)})")
    rare = any(x["무작위_이상확률"] < J["rare"] or x["무작위_이상확률"] > 1 - J["rare"] for x in vals.values())
    return _ans(" · ".join(out) + (" → 무작위로는 드문 차이" if rare else " → 표본 오차 범위"), vals,
                status="확인할 거리" if rare else "확인됨", flags=["정황이며 부정 판단 아님 (M6)", "작은 묶음 3곳 (R3)", f"이익률은 {EST}"],
                sources=["rebate", "agency", "income", "orders"], signal=rare)


def c_rebate_concentration():
    d = facts()["d"]
    v = sorted(d["R"].values(), reverse=True)
    s = sum(v)
    t5, t10 = sum(v[:5]) / s, sum(v[:10]) / s
    return _ans(f"2026H1 장려금 {len(v)}곳 중 상위 5곳 {_p(t5)}, 상위 10곳 {_p(t10)} (고르게 나누면 {_p(5 / len(v))}·{_p(10 / len(v))})",
                dict(상위5=t5, 상위10=t10, 곳수=len(v)), status="확인됨", sources=["rebate"])


def c_hold_overdue():
    d = facts()["d"]
    units = policy._units(d, policy.LAST, True)
    hit = {u: ms for u, ms in units.items() if any(d["ar_maxage"][a] > 30 for a in ms)}
    due = sum(d["ar_due"][a] for ms in hit.values() for a in ms)
    n_ag = sum(len(ms) for ms in hit.values())
    return _ans(f"보류 대상 연체(약정일 30일 초과 채권이 있는 판정 단위의 연체 잔액 전체): {n_ag}곳({len(hit)}단위), {_w(due)} "
                f"(장려금 대상 판정 단위 {len(units)}개 중)",
                dict(곳수=n_ag, 단위수=len(hit), 연체잔액=due, 전체단위=len(units)), status="확인할 거리" if hit else "이상 없음",
                flags=["채권 6/30 스냅샷 · 용어 정의는 질문표 참고"], sources=["ar", "rebate", "agency"], signal=bool(hit))


def c_overdue_vs_direct():
    rows = _read("ar")
    out = {}
    for k in ("대리점", "직거래"):
        rs = [r for r in rows if (r["agency_id"] != "NONE") == (k == "대리점")]
        amt = sum(int(r["amount_krw"]) for r in rs)
        o30 = sum(int(r["outstanding_krw"]) for r in rs if int(r["aging_days"]) > 30)
        out[k] = dict(건수=len(rs), 청구=amt, 초과30=o30, 비율=o30 / amt if amt else None,
                     곳수=len({r["agency_id"] if k == "대리점" else r["customer_id"] for r in rs if int(r["aging_days"]) > 30}))
    ratio = out["대리점"]["비율"] / out["직거래"]["비율"] if out["직거래"]["비율"] else None
    out["배수"] = ratio
    return _ans(f"30일 초과 채권 잔액 ÷ 청구액: 대리점 {_p(out['대리점']['비율'])} ({out['대리점']['곳수']}곳, {_w(out['대리점']['초과30'])}) "
                f"vs 직거래 {_p(out['직거래']['비율'])} → 대리점이 약 {ratio:.1f}배",
                out, status="확인할 거리" if ratio and ratio > 1.5 else "확인됨", flags=["청구 2025-11~2026-06, 6/30 스냅샷"],
                sources=["ar"], signal=bool(ratio and ratio > 1.5))


def c_overdue_concentration():
    d = facts()["d"]
    units = policy._units(d, policy.LAST, True)
    v = sorted((x for x in (sum(d["ar_long"][a] for a in ms) for ms in units.values()) if x > 0), reverse=True)
    s = sum(v)
    t5, t10 = (sum(v[:5]) / s, sum(v[:10]) / s) if s else (0, 0)
    every = sum(x for x in d["ar_long"].values() if x > 0)
    return _ans(f"장려금 대상의 90일 초과 연체 잔액 {_w(s)} ({len(v)}단위)의 {_p(t10, 0)}가 상위 10단위, {_p(t5, 0)}가 상위 5단위에 집중 "
                f"(비대상 포함 대리점 전체 {_w(every)})",
                dict(합계=s, 단위수=len(v), 상위5=t5, 상위10=t10, 전체대리점=every), status="확인할 거리" if t10 > 0.5 else "확인됨",
                sources=["ar"], signal=t10 > 0.5)


def c_cash_burden():
    miss = _missing("cash")
    if miss:
        return _no_data(miss)
    cash = {r["date"]: r for r in _read("cash")}
    paid = defaultdict(int)
    for r in _read("rebate"):
        if r["approval_status"] == "승인" and r["payment_date"][:2] == "20":
            paid[r["payment_date"]] += int(r["rebate_amount_krw"])
    paid = {k: v for k, v in paid.items() if k in cash}          # 자금 자료 기간(~6/30) 안의 지급만 (6월분은 7월 지급)
    days = [(dt, amt, int(cash[dt]["outflow_krw"]), int(cash[dt]["closing_balance"])) for dt, amt in sorted(paid.items())]
    tot = sum(paid.values())
    span = [r for k, r in cash.items() if min(paid) <= k <= max(paid)]
    out_tot = sum(int(r["outflow_krw"]) for r in span)
    worst = max(days, key=lambda x: x[1] / x[2]) if days else None
    min_bal = min(int(r["closing_balance"]) for r in span)
    return _ans(f"장려금 지급 {_w(tot)} ({min(paid)}~{max(paid)}, {len(days)}일) = 같은 기간 자금 유출의 {_p(tot / out_tot, 2)}. 지급일 하루 기준 최대 {_p(worst[1] / worst[2], 1)} "
                f"({worst[0]}). 기간 최저 잔액 {_w(min_bal)} → " + ("부담 작음" if tot / out_tot < 0.01 else "확인 필요"),
                dict(지급합계=tot, 유출합계=out_tot, 비중=tot / out_tot, 최대일=worst[0], 최대일비중=worst[1] / worst[2], 최저잔액=min_bal,
                     지급일수=len(days)),
                status="확인됨" if tot / out_tot < 0.01 else "확인할 거리", sources=["cash", "rebate"])


def c_approval_pay():
    rows = _read("rebate")
    paid = lambda r: r["payment_date"][:2] == "20"
    c = Counter((r["approval_status"], paid(r)) for r in rows)
    bad = [r["rebate_id"] for r in rows if paid(r) and r["approval_status"] != "승인"]
    unpaid = [r["rebate_id"] for r in rows if not paid(r) and r["approval_status"] == "승인"]
    ok = not bad and not unpaid
    return _ans(("점검함 · 이상 없음: " if ok else "확인할 거리: ")
                + ", ".join(f"{s} {n}건({'지급일 있음' if p else '지급일 없음'})" for (s, p), n in sorted(c.items()))
                + (f" · 승인 없이 지급 {len(bad)}건" if bad else "") + (f" · 승인 후 미지급 {len(unpaid)}건" if unpaid else ""),
                dict(구성={f"{s}/{'지급' if p else '미지급'}": n for (s, p), n in c.items()}, 승인없이지급=bad, 승인후미지급=unpaid),
                status="이상 없음" if ok else "확인할 거리", sources=["rebate"], signal=not ok)


def c_approver_split():
    rows = [r for r in _read("rebate") if r["approval_status"] == "승인"]
    c = Counter(r["approver"] for r in rows)
    single = len(c) == 1
    return _ans(f"승인 {len(rows)}건의 승인자: " + ", ".join(f"{k} {v}건" for k, v in c.items())
                + (" → 한 부서가 모두 승인 (지급을 요청·정산하는 부서와 같음)" if single else ""),
                dict(승인자=dict(c)), status="확인할 거리" if single else "확인됨", sources=["rebate"], signal=single)


def c_eligible_pay():
    elig = {r["agency_id"]: r["rebate_eligible"] == "True" for r in _read("agency")}
    rows = _read("rebate")
    bad = sorted({r["agency_id"] for r in rows if not elig.get(r["agency_id"], False)})
    return _ans(("점검함 · 이상 없음: " if not bad else "확인할 거리: ") + f"장려금 {len(rows)}건 중 마스터 비대상 대리점 {len(bad)}곳",
                dict(건수=len(rows), 비대상지급=bad, 대상수=sum(elig.values())),
                status="이상 없음" if not bad else "확인할 거리", sources=["rebate", "agency"], signal=bool(bad))


def c_policy_gap():
    d = facts()["d"]
    c = policy._card(d, policy.Policy())
    tot_c = sum(c["pay"].values())
    over = sum(1 for a in d["agencies"] if d["R"][a] > c["pay"][a])
    return _ans(f"2026H1 결재 장려금 {_w(d['tot_r'])} vs C안 시뮬레이션 {_w(tot_c)} (차이 {_w(d['tot_r'] - tot_c)}). "
                f"결재액이 C안보다 많은 곳 {over}곳 / {len(d['agencies'])}곳",
                dict(결재=d["tot_r"], C안=round(tot_c), 차이=round(d["tot_r"] - tot_c), 초과곳=over),
                flags=["C안은 확정 정책이 아니라 시뮬레이션 (지금은 재량 지급)", f"추정: {EST}"], sources=["rebate", "income", "orders", "ar"])


def c_order_ratio_loo():
    J = _judge()
    F = facts()
    v = agency_metrics()["주문÷실적(2년)"]["v"]
    out = []
    for a in F["A"]:
        others = [v[b] for b in F["A"] if b != a]
        med = st.median(others)
        mad = st.median(abs(x - med) for x in others) * 1.4826
        z = (v[a] - med) / mad if mad else 0
        if abs(z) >= J["outlier_z"]:
            out.append(dict(대리점=a, 값=v[a], 나머지중앙=med, z=z))
    return _ans(f"2년 주문(반기 평균)÷실적 {min(v.values()):.2f}~{max(v.values()):.2f} (중앙값 {st.median(v.values()):.2f}). "
                f"그 대리점을 뺀 나머지와 비교(하나 빼기, |z|≥{J['outlier_z']}): 벗어난 곳 {len(out)}곳"
                + (" → 부풀림 흔적 없음" if not out else ""),
                dict(최소=min(v.values()), 최대=max(v.values()), 벗어남=out), status="이상 없음" if not out else "확인할 거리",
                flags=["주문은 실적의 약 4분의 1 표본"], sources=["orders", "rebate"], signal=bool(out))


def c_volatility():
    J = _judge()
    F = facts()
    v = agency_metrics()["월 실적 변동성"]["v"]
    out = []
    for a in F["A"]:
        others = [v[b] for b in F["A"] if b != a and v[b] is not None]
        med = st.median(others)
        mad = st.median(abs(x - med) for x in others) * 1.4826
        z = (v[a] - med) / mad if mad and v[a] is not None else 0
        if z >= J["outlier_z"]:
            out.append(dict(대리점=a, 값=v[a], 나머지중앙=med, z=z))
    return _ans(f"월 실적 변화율의 흔들림(표준편차) 중앙값 {_p(st.median(x for x in v.values() if x is not None))}. "
                f"나머지보다 크게 흔들리는 곳(z≥{J['outlier_z']}) {len(out)}곳"
                + (": " + ", ".join(f"{o['대리점']} {_p(o['값'])}" for o in out) if out else ""),
                dict(중앙값=st.median(x for x in v.values() if x is not None), 벗어남=out),
                status="확인할 거리" if out else "이상 없음", flags=["정황이며 부정 판단 아님 (M6)", "6개월 자료"],
                sources=["rebate"], signal=bool(out))


def c_shipment_link():
    miss = _missing("shipments")
    if miss:
        return _no_data(miss)
    ag_orders = {r["order_id"] for r in _read("orders") if r["agency_id"] != "NONE"}
    ships = _read("shipments")
    linked = sum(1 for r in ships if r["order_id"] in ag_orders)
    return _ans(f"출고 {len(ships):,}건 중 대리점 주문에 연결된 출고 {linked}건 (대리점 주문 {len(ag_orders)}건) → "
                + ("장려금 실적을 출고로 확인할 수 없음 (현업 질문: 대리점 출고는 어디에 기록되나)" if not linked else "연결 있음"),
                dict(출고=len(ships), 연결=linked, 대리점주문=len(ag_orders)), status="현업 질문" if not linked else "확인됨",
                flags=["② 인계 누락 후보 (영업지원 ↔ 물류)"], sources=["shipments", "orders"], signal=not linked)


def c_deposit_account():
    acct = {r["agency_id"]: r["bank_account_no"] for r in _read("agency")}
    rows = _read("deposit")
    diff = [dict(입금=r["deposit_id"], 대리점=r["agency_id"]) for r in rows if acct.get(r["agency_id"]) != r["bank_account_no"]]
    return _ans(f"입금 {len(rows)}건 중 마스터 계좌와 다른 계좌 {len(diff)}건"
                + (": " + ", ".join(f"{x['입금']}({x['대리점']})" for x in diff) if diff else " → 이상 없음"),
                dict(건수=len(rows), 다름=diff), status="확인할 거리" if diff else "이상 없음",
                flags=["마스터 현재 값 기준 (계좌 변경 이력은 앱의 정보변경 화면)", "정황이며 부정 판단 아님 (M6)"],
                sources=["deposit", "agency"], signal=bool(diff))


def c_rebate_vs_opex():
    opex = defaultdict(int)
    for r in _read("income"):
        if r["period_ym"] in policy.PERIODS:
            opex[r["period_ym"]] += int(r["opex_krw"])
    d = facts()["d"]
    reb = {m: sum(d["rebate"][a][m] for a in d["agencies"]) for m in policy.PERIODS}
    share = sum(reb.values()) / sum(opex.values())
    return _ans(f"2026H1 장려금 {_w(sum(reb.values()))} = 손익 판관비 {_w(sum(opex.values()))}의 {_p(share, 2)}. "
                "손익계산서에 장려금 계정이 따로 없어 매출 차감인지 판관비인지 자료로 알 수 없음 → 현업 질문 (재무팀)",
                dict(장려금=sum(reb.values()), 판관비=sum(opex.values()), 비중=share), status="현업 질문",
                flags=["처리 방식에 따라 이익률 진단(Q1-1)이 달라짐"], sources=["income", "rebate"])


CALCS: dict[str, Callable[[], dict]] = {
    "channel_profit": c_channel_profit, "cost_trend": c_cost_trend, "cost_passthrough": c_cost_passthrough,
    "growth": c_growth, "rate_response": c_rate_response, "mix_gap": c_mix_gap,
    "rate_spread": c_rate_spread, "related_group": c_related_group, "rebate_concentration": c_rebate_concentration,
    "hold_overdue": c_hold_overdue, "overdue_vs_direct": c_overdue_vs_direct, "overdue_concentration": c_overdue_concentration,
    "cash_burden": c_cash_burden, "approval_pay": c_approval_pay, "approver_split": c_approver_split,
    "eligible_pay": c_eligible_pay, "policy_gap": c_policy_gap, "order_ratio_loo": c_order_ratio_loo,
    "volatility": c_volatility, "shipment_link": c_shipment_link, "deposit_account": c_deposit_account,
    "rebate_vs_opex": c_rebate_vs_opex,
}


def answer(qid: str) -> dict:
    q = next(x for x in config()["questions"] if x["id"] == qid)
    base_need = [k for k in ("rebate", "agency", "ar", "income", "orders") if _read(k) is None]
    try:
        a = _no_data(base_need) if base_need else CALCS[q["calc"]]()
    except FileNotFoundError as e:
        a = _ans(f"자료 없음: {e}", status="자료 없음")
    return {**q, **a}


def run(with_scan: bool = True) -> dict:
    """질문 전체 + 자동 훑기. 화면·AI가 같은 결과를 쓴다."""
    qs = [answer(q["id"]) for q in config()["questions"]]
    out = dict(questions=qs, 기준=f"{policy.PERIODS[0]}~{policy.LAST} · 채권 {policy.AR_ASOF}",
               판정기준=_judge(), 원칙="정황은 부정 판단이 아님(M6) · AI는 추천, 결정은 권한 있는 사람(M1~M4)")
    if with_scan:
        out["scan"] = scan()
    return out


def _main():  # pragma: no cover - 사람이 보는 요약
    r = run()
    for q in r["questions"]:
        print(f"[{q['id']} · {q['priority']} · {q['상태']}] {q['q']}\n    {q['답']}")
    s = r["scan"]
    print(f"\n자동 훑기: 비교 {s['비교수']}개 · 제외 {len(s['제외'])}개 · 후보 {len(s['candidates'])}개")
    for c in s["candidates"][:12]:
        extra = f"z {c['z']:+.1f}" if "z" in c else f"무작위 이상확률 {c['무작위_이상확률']:.3f}"
        print(f"  {c['등급']:5} {c['묶음']} × {c['지표']}: {c['묶음값']:.4f} vs {c['나머지값']:.4f} ({extra}, 영향 {c['영향금액']:,}원, 반복 {c['반복']})")


if __name__ == "__main__":  # pragma: no cover
    _main()
