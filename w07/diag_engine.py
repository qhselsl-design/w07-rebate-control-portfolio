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
    de.run()["questions"]          # 질문 42개의 답 (섹터 A 경영진 진단 · B 통제)
    de.diagnose()                  # 진단 에이전트 출력: 섹터 A(경영진 진단)만, 통제 제외 (12/08)
    de.run()["화면"]               # 경영진 카드(전제) · 통제 목록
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
    # 질문표 v2 (12/07)
    "product": "01_corevia/master/m_product_cv.csv",
    "capacity": "01_corevia/production/strat_capacity_cv.csv",
    "claims": "01_corevia/quality/qc_claims_cv.csv",
    "industry": "05_external/benchmark/ext_industry_benchmark.csv",
    "approval": "00_common/approval_authority_policy.md",   # 표가 아니라 _limit()이 읽음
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


def _ans(text: str, values: Optional[dict] = None, status: str = "확인됨", flags=(), sources=(), signal: bool = False,
         agencies=()) -> dict:
    """질문 답. 대리점 = 이 답이 짚은 대리점 (여러 질문에 겹치는 곳을 run()이 모은다, 핵심 확장 ①)."""
    return dict(답=text, 값=values or {}, 상태=status, 표시=list(flags), 자료=list(sources), 신호=signal, 대리점=list(agencies))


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


def _loo(vals: dict, z_min: float, upper_only: bool = False) -> list[dict]:
    """대리점 하나 빼기: 나머지의 중앙값·MAD로 robust z. 벗어난 곳 목록 (값 없는 곳은 건너뜀)."""
    keys = [a for a, v in vals.items() if v is not None]
    out = []
    for a in keys:
        others = [vals[b] for b in keys if b != a]
        if len(others) < 3:
            continue
        med = st.median(others)
        mad = st.median(abs(x - med) for x in others) * 1.4826
        if not mad:
            continue
        z = (vals[a] - med) / mad
        if z >= z_min or (not upper_only and z <= -z_min):
            out.append(dict(대리점=a, 값=vals[a], 나머지중앙=med, z=z))
    return sorted(out, key=lambda x: -abs(x["z"]))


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


def _group_cand(J, gname, members, rest, mname, mt) -> Optional[dict]:
    vals = mt["v"]
    pct = _random_pct(vals, members, rest, J["draws"], J["seed"])
    if pct is None:
        return None
    gv, ov = _med(vals[a] for a in members), _med(vals[a] for a in rest)
    amount = abs(gv - ov) * sum(mt["base"](a) for a in members)
    rare = pct < J["rare"] or pct > 1 - J["rare"]
    rep = _rep_same(mt["rep"], members, rest)
    flags = list(mt["flags"]) + (["작은 묶음 (R3)"] if len(members) < J["small_group"] else [])
    return dict(종류="묶음", 묶음=gname, 지표=mname, 곳수=len(members), 묶음값=gv, 나머지값=ov, 무작위_이상확률=pct,
                영향금액=round(amount), 반복=rep, 등급=judge(rare, amount, rep), 표시=flags)


def _single_cands(J, A, mname, mt) -> list[dict]:
    out = []
    for o in _loo(mt["v"], J["outlier_z"]):
        a, med = o["대리점"], o["나머지중앙"]
        amount = abs(o["값"] - med) * mt["base"](a)
        rep = None
        if mt["rep"]:
            q = []
            for k in (0, 1):
                mine, rest_k = mt["rep"][a][k], _med(mt["rep"][b][k] for b in A if b != a)
                q.append(None if mine is None or rest_k is None else mine - rest_k)
            rep = None if None in q else (q[0] > 0) == (q[1] > 0)
        out.append(dict(종류="대리점", 묶음=a, 지표=mname, 곳수=1, 묶음값=o["값"], 나머지값=med, z=o["z"],
                        영향금액=round(amount), 반복=rep, 등급=judge(True, amount, rep),
                        표시=list(mt["flags"]) + ["대리점 하나 (나머지와 비교)"]))
    return out


def scan() -> dict:
    """대리점 지표 × 묶음 자동 비교 + 대리점 하나 빼기 비교. 결과는 등급·드묾·금액 순.
    한 조합이 계산 오류를 내도 멈추지 않고 '오류'에 기록한다 (블라인드 1회차 교훈)."""
    J = _judge()
    A = facts()["A"]
    M, G = agency_metrics(), scan_groups()
    cands, skipped, errors, n = [], [], [], 0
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
            try:
                c = _group_cand(J, gname, members, rest, mname, mt)
            except Exception as e:  # noqa: BLE001 - 진단 도구는 이상한 자료에서 멈추면 안 됨
                errors.append(dict(묶음=gname, 지표=mname, 오류=f"{type(e).__name__}: {e}"))
                continue
            if c:
                cands.append(c)
    for mname, mt in M.items():
        if mt.get("single") is False:
            skipped.append(dict(묶음="대리점 하나", 지표=mname, 이유="R3 대리점 하나의 반기 주문은 몇 건뿐 → 묶음 비교(무작위)로만 봄"))
            continue
        n += sum(1 for v in mt["v"].values() if v is not None)
        try:
            cands.extend(_single_cands(J, A, mname, mt))
        except Exception as e:  # noqa: BLE001
            errors.append(dict(묶음="대리점 하나", 지표=mname, 오류=f"{type(e).__name__}: {e}"))
    order = {"확정": 0, "가설": 1, "버린 신호": 2}

    def strength(c):
        if "z" in c:
            return abs(c["z"]) / 10
        return abs(c["무작위_이상확률"] - 0.5) * 2

    cands.sort(key=lambda c: (order[c["등급"]], -strength(c), -c["영향금액"]))
    return dict(candidates=cands, 비교수=n, 제외=skipped, 오류=errors,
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
    # 묶음 합계는 한 곳에 흔들림 → 가장 크게 움직인 한 곳을 빼고도 같은 방향인지 (블라인드 1회차 교훈)
    tg = F["ex"]
    q12 = lambda ms: sum(d["sales"][a][m] for a in ms for m in policy.Q2) / max(1, sum(d["sales"][a][m] for a in ms for m in policy.Q1)) - 1
    full = q12(tg)
    infl = max(tg, key=lambda a: abs(sum(d["sales"][a][m] for m in policy.Q2) - sum(d["sales"][a][m] for m in policy.Q1)))
    wo = q12([a for a in tg if a != infl])
    flip = (full > 0) != (wo > 0)
    return _ans(f"2분기÷1분기 실적: 직거래 {_p(perf['직거래']['2분기÷1분기'], 1, True)}, 대상(G-01 제외) "
                f"{_p(perf['대상(G-01 제외)']['2분기÷1분기'], 1, True)} ({infl} 빼면 {_p(wo, 1, True)}"
                + (" — 한 곳 때문에 방향이 바뀜" if flip else "") + f"), G-01 {_p(perf['G-01']['2분기÷1분기'], 1, True)} "
                f"(회사 예년 2분기÷1분기 +{(policy.SEASON_Q1Q2 - 1) * 100:.1f}%). 판정 단위 {len(gv)}개 계절 보정 성장 중앙값 {_p(med, 1, True)}, "
                f"0% 초과 {over0}곳, 분기 시장 {_p(MARKET_QTR, 2)} 초과 {over_m}곳",
                dict(직거래=perf["직거래"]["2분기÷1분기"], 대상=perf["대상(G-01 제외)"]["2분기÷1분기"], G01=perf["G-01"]["2분기÷1분기"],
                     단위수=len(gv), 중앙값=med, 영초과=over0, 시장초과=over_m, 한곳빼면=wo, 가장큰곳=infl, 방향바뀜=flip),
                status="확인할 거리" if med < 0 else "확인됨", flags=["1·2분기 한 번 비교 (반복 확인은 다음 반기)"],
                sources=["rebate", "income"], signal=med < 0, agencies=[infl] if flip else [])


def c_rate_response():
    F = facts()
    d, A, P = F["d"], F["A"], policy.PERIODS
    x, y = [], []
    for a in A:
        for i in range(5):
            s0, s1 = d["sales"][a][P[i]], d["sales"][a][P[i + 1]]
            if s0 and s1:                              # 실적 0인 달은 건너뜀 (자료 이상은 Q6-3)
                x.append(d["rebate"][a][P[i]] / s0)
                y.append(s1 / s0 - 1)
    c = st.correlation(x, y)
    rates = [r for r in (_rate(d, a) for a in F["ex"]) if r is not None]
    lo, hi = st.quantiles(rates, n=20)[0], st.quantiles(rates, n=20)[-1]
    return _ans(f"장려율과 다음 달 실적 증감의 상관 {c:+.3f} ({len(x)}쌍) → "
                + ("지금 자료로는 효과가 보이지 않음" if abs(c) < 0.1 else "관계가 보임 (원인인지는 따로 확인)")
                + f". 단 실적 6개월뿐, G-01 제외 장려율이 대부분 {_p(lo, 1)}~{_p(hi, 1)}로 거의 고정 → 효과가 있어도 드러나기 어려움",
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
    """반기 장려율 분포 + 대리점 하나 빼기 (블라인드 1회차: G-01만 보던 규칙 → 어느 대리점이든)."""
    J = _judge()
    F = facts()
    d = F["d"]
    rates = {a: _rate(d, a) for a in F["A"]}
    ex = [rates[a] for a in F["ex"] if rates[a] is not None]
    g = [rates[a] for a in F["g01"] if rates[a] is not None]
    out = _loo(rates, J["outlier_z"])
    ag = [o["대리점"] for o in out]
    return _ans(f"반기 장려율: G-01 제외 {len(ex)}곳 중앙값 {_p(st.median(ex), 2)} (범위 {_p(min(ex), 2)}~{_p(max(ex), 2)}), "
                f"G-01 {len(g)}곳 {_p(min(g), 2)}~{_p(max(g), 2)}. 나머지와 크게 다른 곳(하나 빼기 |z|≥{J['outlier_z']}) {len(out)}곳"
                + (": " + ", ".join(f"{o['대리점']} {_p(o['값'], 2)}" for o in out) if out else "") + ". 정해진 식 없이 재량 지급",
                dict(제외_최소=min(ex), 제외_최대=max(ex), 제외_중앙=st.median(ex), g01_최소=min(g), g01_최대=max(g), 벗어남=out),
                status="확인할 거리" if out else "확인됨", flags=["정황이며 부정 판단 아님 (M6)"], sources=["rebate"],
                signal=bool(out), agencies=ag)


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
                sources=["rebate", "agency", "income", "orders"], signal=rare, agencies=F["g01"] if rare else [])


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
    by_u = {u: sum(d["ar_long"][a] for a in ms) for u, ms in units.items()}
    v = sorted((x for x in by_u.values() if x > 0), reverse=True)
    s = sum(v)
    t5, t10 = (sum(v[:5]) / s, sum(v[:10]) / s) if s else (0, 0)
    every = sum(x for x in d["ar_long"].values() if x > 0)
    top = sorted(((u, x) for u, x in by_u.items() if x > 0), key=lambda t: -t[1])[:5]
    paid = {u: sum(d["R"][a] for a in units[u]) for u, _ in top}
    names = [a for u, _ in top for a in units[u]]
    return _ans(f"장려금 대상의 90일 초과 연체 잔액 {_w(s)} ({len(v)}단위)의 {_p(t10, 0)}가 상위 10단위, {_p(t5, 0)}가 상위 5단위에 집중 "
                f"(비대상 포함 대리점 전체 {_w(every)}). 상위 5단위와 상반기 장려금: "
                + ", ".join(f"{u} 연체 {_w(x)}·장려금 {_w(paid[u])}" for u, x in top),
                dict(합계=s, 단위수=len(v), 상위5=t5, 상위10=t10, 전체대리점=every,
                     상위=[dict(단위=u, 연체90=x, 장려금=paid[u]) for u, x in top]),
                status="확인할 거리" if t10 > 0.5 else "확인됨", sources=["ar", "rebate"], signal=t10 > 0.5, agencies=names)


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
    who = sorted({r["agency_id"] for r in rows if r["rebate_id"] in bad})
    unpaid = [r["rebate_id"] for r in rows if not paid(r) and r["approval_status"] == "승인"]
    ok = not bad and not unpaid
    return _ans(("점검함 · 이상 없음: " if ok else "확인할 거리: ")
                + ", ".join(f"{s} {n}건({'지급일 있음' if p else '지급일 없음'})" for (s, p), n in sorted(c.items()))
                + (f" · 승인 없이 지급 {len(bad)}건" if bad else "") + (f" · 승인 후 미지급 {len(unpaid)}건" if unpaid else ""),
                dict(구성={f"{s}/{'지급' if p else '미지급'}": n for (s, p), n in c.items()}, 승인없이지급=bad, 승인후미지급=unpaid),
                status="이상 없음" if ok else "확인할 거리", sources=["rebate"], signal=not ok, agencies=who)


def c_approver_split():
    """승인 권한 (블라인드 1회차: '한 부서뿐인가'만 보던 규칙 → 정해진 승인 부서 밖 승인도 봄)."""
    designated = _judge()["approver"]
    rows = [r for r in _read("rebate") if r["approval_status"] == "승인"]
    c = Counter(r["approver"] for r in rows)
    other = [r for r in rows if r["approver"] != designated]
    single = len(c) == 1
    ag = sorted({r["agency_id"] for r in other})
    text = f"승인 {len(rows)}건의 승인자: " + ", ".join(f"{k} {v}건" for k, v in c.items())
    if other:
        text += (f" → 정해진 승인 부서({designated}) 밖 승인 {len(other)}건 ({', '.join(ag)}): 권한 없는 승인 또는 "
                 "이해관계 부서의 자기 승인 가능성 (권한표 확인)")
    if single:
        text += " → 한 부서가 모두 승인 (지급을 요청·정산하는 부서와 같음)"
    return _ans(text, dict(승인자=dict(c), 정해진승인부서=designated, 부서밖승인=[r["rebate_id"] for r in other]),
                status="확인할 거리" if (single or other) else "확인됨", sources=["rebate"], signal=bool(single or other),
                agencies=ag, flags=["정해진 승인 부서는 diag_questions.json judge.approver [예시값]"])


def c_eligible_pay():
    elig = {r["agency_id"]: r["rebate_eligible"] == "True" for r in _read("agency")}
    rows = _read("rebate")
    bad = sorted({r["agency_id"] for r in rows if not elig.get(r["agency_id"], False)})
    return _ans(("점검함 · 이상 없음: " if not bad else "확인할 거리: ") + f"장려금 {len(rows)}건 중 마스터 비대상 대리점 {len(bad)}곳",
                dict(건수=len(rows), 비대상지급=bad, 대상수=sum(elig.values())),
                status="이상 없음" if not bad else "확인할 거리", sources=["rebate", "agency"], signal=bool(bad), agencies=bad)


def c_policy_gap():
    d = facts()["d"]
    try:
        c = policy._card(d, policy.Policy())
    except ZeroDivisionError:
        bad = [a for a in d["agencies"] if any(not d["sales"][a][m] for m in policy.PERIODS)]
        return _ans(f"C안 시뮬레이션 계산 불가: 실적이 0인 달이 있는 대리점 {', '.join(bad)} (자료 이상 → Q6-3)",
                    dict(자료이상=bad), status="자료 이상", sources=["rebate"], agencies=bad)
    tot_c = sum(c["pay"].values())
    over = sum(1 for a in d["agencies"] if d["R"][a] > c["pay"][a])
    return _ans(f"2026H1 결재 장려금 {_w(d['tot_r'])} vs C안 시뮬레이션 {_w(tot_c)} (차이 {_w(d['tot_r'] - tot_c)}). "
                f"결재액이 C안보다 많은 곳 {over}곳 / {len(d['agencies'])}곳",
                dict(결재=d["tot_r"], C안=round(tot_c), 차이=round(d["tot_r"] - tot_c), 초과곳=over),
                flags=["C안은 확정 정책이 아니라 시뮬레이션 (지금은 재량 지급)", f"추정: {EST}"], sources=["rebate", "income", "orders", "ar"])


def c_order_ratio_loo():
    J = _judge()
    v = agency_metrics()["주문÷실적(2년)"]["v"]
    out = _loo(v, J["outlier_z"])
    vv = [x for x in v.values() if x is not None]
    return _ans(f"2년 주문(반기 평균)÷실적 {min(vv):.2f}~{max(vv):.2f} (중앙값 {st.median(vv):.2f}). "
                f"그 대리점을 뺀 나머지와 비교(하나 빼기, |z|≥{J['outlier_z']}): 벗어난 곳 {len(out)}곳"
                + (": " + ", ".join(f"{o['대리점']} {o['값']:.2f}" for o in out) if out else " → 부풀림 흔적 없음"),
                dict(최소=min(vv), 최대=max(vv), 벗어남=out), status="이상 없음" if not out else "확인할 거리",
                flags=["주문은 실적의 약 4분의 1 표본"], sources=["orders", "rebate"], signal=bool(out),
                agencies=[o["대리점"] for o in out])


def c_volatility():
    J = _judge()
    v = agency_metrics()["월 실적 변동성"]["v"]
    out = _loo(v, J["outlier_z"], upper_only=True)
    med = st.median(x for x in v.values() if x is not None)
    return _ans(f"월 실적 변화율의 흔들림(표준편차) 중앙값 {_p(med)}. 나머지보다 크게 흔들리는 곳(z≥{J['outlier_z']}) {len(out)}곳"
                + (": " + ", ".join(f"{o['대리점']} {_p(o['값'])}" for o in out) if out else ""),
                dict(중앙값=med, 벗어남=out), status="확인할 거리" if out else "이상 없음",
                flags=["정황이며 부정 판단 아님 (M6)", "6개월 자료"], sources=["rebate"], signal=bool(out),
                agencies=[o["대리점"] for o in out])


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
    """입금 계좌 ↔ 마스터 계좌. 다른 대리점의 마스터 계좌면 그 대리점을 특정한다 (블라인드 1회차 보완)."""
    acct = {r["agency_id"]: r["bank_account_no"] for r in _read("agency")}
    owner = defaultdict(list)
    for a, b in acct.items():
        owner[b].append(a)
    rows = _read("deposit")
    diff = []
    for r in rows:
        if acct.get(r["agency_id"]) != r["bank_account_no"]:
            others = [a for a in owner.get(r["bank_account_no"], []) if a != r["agency_id"]]
            diff.append(dict(입금=r["deposit_id"], 대리점=r["agency_id"], 계좌주인=others))
    def line(x):
        return f"{x['입금']}({x['대리점']}" + (f" ← {'·'.join(x['계좌주인'])} 계좌" if x["계좌주인"] else ", 마스터에 없는 계좌") + ")"
    ag = sorted({x["대리점"] for x in diff} | {o for x in diff for o in x["계좌주인"]})
    return _ans(f"입금 {len(rows)}건 중 마스터 계좌와 다른 계좌 {len(diff)}건"
                + (": " + ", ".join(line(x) for x in diff) if diff else " → 이상 없음"),
                dict(건수=len(rows), 다름=diff), status="확인할 거리" if diff else "이상 없음",
                flags=["마스터 현재 값 기준 (계좌 변경 이력은 앱의 정보변경 화면)", "정황이며 부정 판단 아님 (M6)"],
                sources=["deposit", "agency"], signal=bool(diff), agencies=ag)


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


def c_product_margin():
    """제품 × 월 매출총이익률이 그 제품 자기 추세보다 최근 3개월 크게 낮은가 (반기·합산에 묻히는 급락)."""
    gap_min = _judge()["product_gpm_gap"]
    rows = _read("income")
    by = defaultdict(dict)
    oploss = defaultdict(list)
    for r in rows:
        rev, gp = int(r["revenue_krw"]), int(r["gross_profit_krw"])
        if rev:
            by[r["product_id"]][r["period_ym"]] = gp / rev
        if int(r["operating_profit_krw"]) < 0:
            oploss[r["product_id"]].append(r["period_ym"])
    mix = facts()["d"]["all_mix"]
    out = []
    for p, s in sorted(by.items()):
        ms = sorted(s)
        if len(ms) < 12:
            continue
        hist, last = ms[:-3], ms[-3:]
        lr = st.linear_regression(range(len(hist)), [s[m] for m in hist])
        pred = st.mean(lr.intercept + lr.slope * (len(hist) + i) for i in range(3))
        act = st.mean(s[m] for m in last)
        # 새 영업손실: 최근 3개월에 손실이 있고 그 앞 6개월에는 없었음 (늘 손실인 제품은 '급변'이 아님)
        new_loss = [m for m in last if m in oploss[p]] if not any(m in oploss[p] for m in hist[-6:]) else []
        if act - pred <= -gap_min or new_loss:
            out.append(dict(제품=p, 최근3개월=act, 추세예상=pred, 차이=act - pred, 영업손실월=new_loss, 대리점취급=p in mix))
    return _ans(("제품별 매출총이익률이 자기 추세보다 최근 3개월 "
                 f"{gap_min * 100:.0f}%p 넘게 낮거나 새로 영업손실이 난 제품: ")
                + (", ".join(f"{o['제품']}{'(대리점 취급)' if o['대리점취급'] else ''} {_p(o['최근3개월'], 1)} vs 추세 {_p(o['추세예상'], 1)}"
                             + (f", 새 영업손실 {len(o['영업손실월'])}개월" if o['영업손실월'] else "") for o in out) if out else "없음"),
                dict(제품=out), status="확인할 거리" if out else "이상 없음", signal=bool(out),
                flags=["반기·제품 합산(Q1-2)에 묻히는 제품 하나의 급락을 따로 봄", "기준 [예시값] judge.product_gpm_gap"],
                sources=["income", "orders"])


def c_duplicate_pay():
    rows = _read("rebate")
    c = Counter((r["agency_id"], r["period_ym"]) for r in rows)
    dup = [dict(대리점=a, 귀속월=m, 건수=n, 건=[r["rebate_id"] for r in rows if (r["agency_id"], r["period_ym"]) == (a, m)])
           for (a, m), n in sorted(c.items()) if n > 1]
    return _ans(("점검함 · 이상 없음: " if not dup else "확인할 거리: ")
                + f"같은 대리점·같은 귀속월 장려금이 2건 이상인 경우 {len(dup)}건"
                + (": " + ", ".join(f"{x['대리점']} {x['귀속월']} ({'·'.join(x['건'])})" for x in dup) if dup else ""),
                dict(중복=dup), status="확인할 거리" if dup else "이상 없음", sources=["rebate"], signal=bool(dup),
                agencies=sorted({x["대리점"] for x in dup}))


def c_pay_timing():
    """지급 시기: 귀속월이 끝나기 전 지급(마감 전) · 그 귀속월의 정기 지급일(가장 많은 날)과 다른 날 지급."""
    rows = [r for r in _read("rebate") if r["payment_date"][:2] == "20"]
    regular = {}
    for m in sorted({r["period_ym"] for r in rows}):
        regular[m] = Counter(r["payment_date"] for r in rows if r["period_ym"] == m).most_common(1)[0][0]
    early = [r for r in rows if r["payment_date"][:7] <= r["period_ym"]]
    off = [r for r in rows if r["payment_date"] != regular[r["period_ym"]] and r not in early]
    def ln(r):
        return f"{r['rebate_id']}({r['agency_id']} {r['period_ym']}분 {r['payment_date']})"
    text = (f"마감 전 지급(귀속월 안에 지급) {len(early)}건" + (": " + ", ".join(ln(r) for r in early) if early else "")
            + f" · 정기 지급일 밖 지급 {len(off)}건" + (": " + ", ".join(ln(r) for r in off) if off else ""))
    bad = early + off
    return _ans(("점검함 · 이상 없음: " if not bad else "확인할 거리: ") + text,
                dict(정기지급일=regular, 마감전=[r["rebate_id"] for r in early], 정기밖=[r["rebate_id"] for r in off]),
                status="확인할 거리" if bad else "이상 없음", sources=["rebate"], signal=bool(bad),
                agencies=sorted({r["agency_id"] for r in bad}))


def c_row_rate():
    """건별(월) 장려율: 100% 초과는 무조건, 아니면 같은 달 다른 대리점과 하나 빼기 비교."""
    J = _judge()
    rows = _read("rebate")
    hard, soft = [], []
    by_m = defaultdict(dict)
    for r in rows:
        s, x = int(r["sales_performance_krw"]), int(r["rebate_amount_krw"])
        if s <= 0:
            continue
        if x / s > 1:
            hard.append(dict(건=r["rebate_id"], 대리점=r["agency_id"], 귀속월=r["period_ym"], 장려율=x / s))
        by_m[r["period_ym"]][r["rebate_id"]] = x / s
    who = {r["rebate_id"]: (r["agency_id"], r["period_ym"]) for r in rows}
    for m, vals in by_m.items():
        for o in _loo(vals, J["outlier_z"] * 2, upper_only=True):      # 같은 달 장려율은 G-01 때문에 넓음 → 기준 두 배
            if o["대리점"] not in {h["건"] for h in hard}:
                soft.append(dict(건=o["대리점"], 대리점=who[o["대리점"]][0], 귀속월=m, 장려율=o["값"], z=o["z"]))
    bad = hard + soft
    return _ans(("점검함 · 이상 없음: " if not bad else "확인할 거리: ")
                + f"장려금이 실적보다 큰 건(장려율 100% 초과) {len(hard)}건, 같은 달 다른 곳보다 크게 높은 건 {len(soft)}건"
                + (": " + ", ".join(f"{x['건']}({x['대리점']} {x['귀속월']} {_p(x['장려율'], 1)})" for x in bad) if bad else ""),
                dict(초과100=hard, 크게높음=soft), status="확인할 거리" if bad else "이상 없음", sources=["rebate"],
                signal=bool(bad), agencies=sorted({x["대리점"] for x in bad}), flags=["입력 오류·한도 초과 점검 (결재 전 막을 규칙 후보)"])


def c_registration():
    """마스터 등록일 ↔ 첫 거래(주문·장려금 귀속월·채권 청구). 등록 전 거래가 있으면 확인할 거리."""
    reg = {r["agency_id"]: r["registered_date"] for r in _read("agency")}
    first = {}
    def upd(a, dt, src):
        if a in reg and (a not in first or dt < first[a][0]):
            first[a] = (dt, src)
    for r in _read("orders"):
        if r["agency_id"] != "NONE":
            upd(r["agency_id"], r["order_date"], "주문")
    for r in _read("rebate"):
        upd(r["agency_id"], r["period_ym"] + "-01", "장려금 귀속월")
    for r in _read("ar"):
        if r["agency_id"] != "NONE":
            upd(r["agency_id"], r["invoice_date"], "채권 청구")
    bad = [dict(대리점=a, 등록일=reg[a], 첫거래=first[a][0], 자료=first[a][1]) for a in sorted(first) if first[a][0] < reg[a]]
    unknown = sorted(a for a in {r["agency_id"] for r in _read("rebate")} if a not in reg)
    return _ans(("점검함 · 이상 없음: " if not (bad or unknown) else "확인할 거리: ")
                + f"마스터 등록일보다 앞선 거래가 있는 대리점 {len(bad)}곳"
                + (": " + ", ".join(f"{x['대리점']} 등록 {x['등록일']} · 첫 {x['자료']} {x['첫거래']}" for x in bad) if bad else "")
                + (f" · 마스터에 없는 대리점 지급 {', '.join(unknown)}" if unknown else ""),
                dict(등록전거래=bad, 마스터없음=unknown), status="확인할 거리" if (bad or unknown) else "이상 없음",
                sources=["agency", "orders", "rebate", "ar"], signal=bool(bad or unknown),
                agencies=sorted({x["대리점"] for x in bad} | set(unknown)), flags=["② 마스터 관리 ↔ 영업·정산 인계"])


def c_data_quality():
    """장려금 자료 자체의 이상: 빠진 달·실적 0·음수. 다른 계산이 멈추지 않도록 먼저 드러낸다."""
    rows = _read("rebate")
    months = defaultdict(set)
    zero, neg = [], []
    for r in rows:
        months[r["agency_id"]].add(r["period_ym"])
        s, x = int(r["sales_performance_krw"]), int(r["rebate_amount_krw"])
        if s == 0:
            zero.append(r["rebate_id"])
        if s < 0 or x < 0:
            neg.append(r["rebate_id"])
    full = set(policy.PERIODS)
    short = {a: sorted(full - ms) for a, ms in months.items() if full - ms}
    bad = bool(short or zero or neg)
    return _ans(("점검함 · 이상 없음: " if not bad else "확인할 거리: ")
                + f"1~6월 중 빠진 달이 있는 대리점 {len(short)}곳"
                + (" (" + ", ".join(f"{a}: {len(m)}개월 없음" for a, m in sorted(short.items())) + ")" if short else "")
                + f" · 실적 0 {len(zero)}건 · 음수 {len(neg)}건",
                dict(빠진달=short, 실적0=zero, 음수=neg), status="확인할 거리" if bad else "이상 없음", sources=["rebate"],
                signal=bad, agencies=sorted(short), flags=["빠진 달이 있는 대리점은 성장·추세 계산에서 왜곡될 수 있음"])


# ---------------------------------------------------------------- 질문표 v2 신규 (12/07): 경영진 진단 = 지급기준 근거 (A0~A6), 통제 B1-8
# 질문표: docs/진단질문표_경영진기준근거·통제_20261207.md. 원본에 있는 자료만 쓴다. 외부 업계 평균은 '참고 기준선'으로 표시.

def _need(*keys):
    """필요한 파일이 없으면 FileNotFoundError → answer()가 '자료 없음'으로 답한다."""
    miss = _missing(*keys)
    if miss:
        raise FileNotFoundError(", ".join(FILES[k] for k in miss))


def _master():
    return {r["agency_id"]: r for r in _read("agency")}


def _eligible_split():
    M = _master()
    el = sorted(a for a, r in M.items() if r["rebate_eligible"] == "True")
    return el, sorted(a for a in M if a not in el)


def _order_halves(members) -> dict:
    """대리점 주문 표본 합계 (반기별)."""
    O = facts()["orders"]
    return {h: sum(O[a][h] for a in members) for h in HALF_ORDERS}


def _q_cogs_rates() -> dict:
    """제품 × 분기 원가율 (손익계산서)."""
    rv, cg = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for r in _read("income"):
        q = f"{r['period_ym'][:4]}Q{(int(r['period_ym'][5:7]) - 1) // 3 + 1}"
        rv[q][r["product_id"]] += int(r["revenue_krw"])
        cg[q][r["product_id"]] += int(r["cogs_krw"])
    return {q: {p: cg[q][p] / v for p, v in ps.items() if v} for q, ps in rv.items()}


def _agency_mix(period_of) -> dict:
    """대리점 × 기간 × 제품 주문 금액. period_of(order_date) → 기간 키 또는 None."""
    mix = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
    for r in _read("orders"):
        if r["agency_id"] != "NONE":
            k = period_of(r["order_date"])
            if k:
                mix[r["agency_id"]][k][r["product_id"]] += int(r["order_amount_krw"])
    return mix


def _wcogs(m: dict, rates: dict) -> Optional[float]:
    tot = sum(v for p, v in m.items() if p in rates)
    return sum(v / tot * rates[p] for p, v in m.items() if p in rates) if tot else None


def c_industry_gpm():
    """A0-3 회사 매출총이익률 vs 업계 평균 (외부 참고)."""
    _need("industry")
    d = facts()["d"]
    bm = {r["metric"]: float(r["value"]) / 100 for r in _read("industry") if r["metric"] == "gpm_pct"}
    ind = bm.get("gpm_pct")
    hs = sorted(d["rev_h"])
    gpm = {h: 1 - sum(d["cogs_h"][h].values()) / sum(d["rev_h"][h].values()) for h in hs if sum(d["rev_h"][h].values())}
    last = gpm["2026H1"]
    gap = last - ind
    return _ans(f"회사 매출총이익률 2026H1 {_p(last)} vs 업계 평균 {_p(ind)} (외부 참고) → 차이 {gap * 100:+.1f}%p. "
                f"반기별 " + " → ".join(f"{h} {_p(v)}" for h, v in gpm.items())
                + (" → 장려금을 늘릴 여유가 업계보다 작음" if gap < 0 else ""),
                dict(회사=last, 업계=ind, 차이=gap, 반기별=gpm), status="확인할 거리" if gap < 0 else "확인됨",
                flags=["업계 평균은 외부 참고 기준선 (회사 실적 아님)"], sources=["income", "industry"], signal=gap < 0)


def c_eligible_orders():
    """A1-1 장려금 대상 vs 비대상 주문 추이 + 같은 크기 무작위 묶음 비교 (작은 묶음 표본 오차)."""
    J = _judge()
    el, non = _eligible_split()
    O = facts()["orders"]
    allag = sorted(set(el) | set(non))
    yoy = lambda ms: (lambda h: h["2026H1"] / h["2025H1"] - 1 if h["2025H1"] else None)(_order_halves(ms))
    g = {"대상": yoy(el), "비대상": yoy(non)}
    rnd = random.Random(J["seed"])
    draws = [yoy(rnd.sample(allag, len(non))) for _ in range(J["draws"])]
    draws = [x for x in draws if x is not None]
    pct = sum(x <= g["비대상"] for x in draws) / len(draws) if draws and g["비대상"] is not None else None
    rare = pct is not None and (pct < J["rare"] or pct > 1 - J["rare"])
    hv = {k: _order_halves(ms) for k, ms in (("대상", el), ("비대상", non))}
    line = lambda k: " → ".join(f"{v / 1e6:,.0f}" for v in hv[k].values())
    return _ans(f"대리점 주문 표본(백만 원, {HALF_ORDERS[0]}~{HALF_ORDERS[-1]}): 대상 {len(el)}곳 {line('대상')} "
                f"(2026H1÷2025H1 {_p(g['대상'], 1, True)}), 비대상 {len(non)}곳 {line('비대상')} ({_p(g['비대상'], 1, True)}). "
                f"무작위 {len(non)}곳 묶음이 비대상만큼 낮을 확률 {_p(pct)} → "
                + ("무작위로는 드문 차이 (장려금 유무와 실적이 함께 움직이는 근거, 원인은 따로 확인)" if rare else "표본 오차 범위 (근거 약함)"),
                dict(반기=hv, 증감=g, 무작위_이하확률=pct, 대상수=len(el), 비대상수=len(non)),
                status="확인할 거리" if rare else "확인됨",
                flags=["주문 표본 기준 (장려금 실적 아님)", f"작은 묶음 {len(non)}곳 (R3)", "장려금이 원인이라는 뜻은 아님"],
                sources=["orders", "agency"], signal=False)


def c_eligible_profile():
    """A1-2 대상 · 비대상 · 직거래의 취급 제품과 회수."""
    el, non = _eligible_split()
    mix = _agency_mix(lambda dt: "y" if dt >= "2025-07-01" and dt <= "2026-06-30" else None)
    def share(ms):
        t = defaultdict(int)
        for a in ms:
            for p, v in mix[a]["y"].items():
                t[p] += v
        s = sum(t.values())
        return {p: v / s for p, v in sorted(t.items())} if s else {}
    ar = _read("ar")
    def od(pred):
        rs = [r for r in ar if pred(r["agency_id"])]
        amt = sum(int(r["amount_krw"]) for r in rs)
        return (sum(int(r["outstanding_krw"]) for r in rs if int(r["aging_days"]) > 30) / amt if amt else None), len(rs)
    sel, snon = set(el), set(non)
    o = {"대상": od(lambda a: a in sel), "비대상": od(lambda a: a in snon), "직거래": od(lambda a: a == "NONE")}
    m = {"대상": share(el), "비대상": share(non)}
    worse = o["대상"][0] is not None and o["비대상"][0] is not None and o["대상"][0] > o["비대상"][0]
    fm = lambda s: ", ".join(f"{p} {_p(v, 0)}" for p, v in s.items())
    return _ans(f"취급 제품(최근 1년 주문): 대상 {fm(m['대상'])} / 비대상 {fm(m['비대상'])}. "
                f"30일 초과 채권 잔액÷청구: 대상 {_p(o['대상'][0])}({o['대상'][1]}건), 비대상 {_p(o['비대상'][0])}({o['비대상'][1]}건), "
                f"직거래 {_p(o['직거래'][0])}" + (" → 장려금 대상이 오히려 회수가 나쁨 (대상 선정에 회수 조건 검토 근거)" if worse else ""),
                dict(제품구성=m, 연체비율={k: v[0] for k, v in o.items()}, 건수={k: v[1] for k, v in o.items()}),
                status="확인할 거리" if worse else "확인됨", flags=["비대상 채권 건수 작음", "채권 6/30 스냅샷"],
                sources=["orders", "ar", "agency"], signal=False)


def c_tenure():
    """A1-3 거래 기간(마스터 등록 연도)별 장려율·이익률·성장·연체."""
    F = facts()
    d, M = F["d"], _master()
    by = defaultdict(list)
    for a in F["A"]:
        by[M[a]["registered_date"][:4] if a in M else "미상"].append(a)
    rows = {}
    for y, ms in sorted(by.items()):
        rows[y] = dict(곳수=len(ms), 장려율=_med(_rate(d, a) for a in ms), 이익률=_med(_margin(d, a) for a in ms),
                       성장=_med(_sgrowth(d, [a]) for a in ms), 연체30=sum(d["ar_maxage"][a] > 30 for a in ms) / len(ms))
    txt = "; ".join(f"{y}년 {r['곳수']}곳: 장려율 {_p(r['장려율'], 2)}, 이익률 {_p(r['이익률'], 2)}, 성장 {_p(r['성장'], 1, True)}, "
                    f"30일 초과 연체 보유 {_p(r['연체30'], 0)}" for y, r in rows.items())
    return _ans(f"등록 연도별 (중앙값): {txt}", rows, flags=["묶음마다 10곳 안팎 (작은 묶음)", f"이익률은 {EST}"],
                sources=["agency", "rebate", "ar"])


def c_size_rate():
    """A2-2 실적 규모 구간별 장려율 (G-01 제외)."""
    F = facts()
    d = F["d"]
    ex = sorted((a for a in F["ex"] if d["S"][a]), key=lambda a: d["S"][a])
    n = len(ex)
    tiers = {"하위": ex[: n // 3], "중위": ex[n // 3: 2 * n // 3], "상위": ex[2 * n // 3:]}
    val = {k: dict(곳수=len(ms), 실적_최소=d["S"][ms[0]], 실적_최대=d["S"][ms[-1]], 장려율=_med(_rate(d, a) for a in ms))
           for k, ms in tiers.items()}
    rank = lambda xs: {x: i for i, x in enumerate(sorted(xs))}
    rs, rr = rank([d["S"][a] for a in ex]), rank([_rate(d, a) for a in ex])
    c = st.correlation([rs[d["S"][a]] for a in ex], [rr[_rate(d, a)] for a in ex])
    return _ans("반기 실적 규모 3구간 장려율 중앙값: " + ", ".join(
                f"{k} {v['곳수']}곳({_w(v['실적_최소'])}~{_w(v['실적_최대'])}) {_p(v['장려율'], 2)}" for k, v in val.items())
                + f". 규모와 장려율 순위 상관 {c:+.2f} → " + ("규모가 클수록 장려율이 높음" if c > 0.3 else
                                                       "규모가 클수록 장려율이 낮음" if c < -0.3 else "규모와 장려율은 거의 관계없음 (지금은 구간 없이 지급)"),
                dict(구간=val, 순위상관=c), flags=["G-01 제외"], sources=["rebate"])


def _limit() -> tuple[int, bool]:
    """판매장려금 월 지급 한도(원)와 관련자 합산 여부 — 00_common/approval_authority_policy.md에서 읽는다."""
    import re
    p = policy.original_root() / FILES["approval"]
    if not p.is_file():
        raise FileNotFoundError(FILES["approval"])
    t = p.read_text(encoding="utf-8")
    sec = t.split("## 판매장려금 지급 한도", 1)[-1]
    m = re.search(r"월 지급액\s*(\d+)\s*백만원", sec)
    if not m:
        raise ValueError("승인 권한 문서에서 장려금 월 한도를 찾지 못함")
    return int(m.group(1)) * 1_000_000, "합산" in sec


def _over_limit():
    d = facts()["d"]
    lim, combine = _limit()
    over = []
    for ym in policy.PERIODS:
        for u, ms in policy._units(d, ym, combine).items():
            s = sum(d["rebate"][a][ym] for a in ms)
            if s > lim:
                over.append(dict(단위=u, 월=ym, 구성원=sorted(ms), 금액=s))
    row_max = max(int(r["rebate_amount_krw"]) for r in _read("rebate"))
    return lim, combine, over, row_max


def c_limit_scale():
    """A2-5 지급 한도 규정 ↔ 실제 지급 규모 (구간 상한을 결재 한도와 맞출지의 근거)."""
    lim, combine, over, row_max = _over_limit()
    units = sorted({o["단위"] for o in over})
    return _ans(f"규정: 거래처별 월 {_w(lim)} 이하 영업지원팀 전결, 초과는 영업임원 승인"
                + (", 동일 관련자 합산" if combine else "") + f". 건별 최대 {_w(row_max)}"
                + (" (모두 한도 이하)" if row_max <= lim else " (한도 초과 건 있음)")
                + (f". 관련자 합산 시 한도 초과 {len(units)}단위 {len(over)}개월: " + ", ".join(
                    f"{u} {_w(min(o['금액'] for o in over if o['단위'] == u))}~{_w(max(o['금액'] for o in over if o['단위'] == u))}"
                    for u in units) if over else ". 합산해도 초과 없음"),
                dict(한도=lim, 합산=combine, 건별최대=row_max, 초과=over), sources=["rebate", "agency", "approval"],
                flags=["통제 점검은 B1-8"])


def c_limit_approval():
    """B1-8 한도 초과(관련자 합산) 지급에 영업임원 승인 기록이 있는가. 아직 승인 전인 달은 '승인 시 영업임원 필요'로 따로 적는다."""
    lim, combine, over, _ = _over_limit()
    rows = defaultdict(list)
    for r in _read("rebate"):
        rows[(r["agency_id"], r["period_ym"])].append(r)
    bad, pending = [], []
    for o in over:
        rs = [r for a in o["구성원"] for r in rows[(a, o["월"])]]
        done = [r for r in rs if r["approval_status"] == "승인"]
        if not done:
            pending.append(o)
            continue
        who = sorted({r["approver"] for r in done})
        if not any("임원" in w for w in who):
            bad.append({**o, "승인자": who})
    ag = sorted({a for b in bad for a in b["구성원"]})
    desc = []
    for u in sorted({b["단위"] for b in bad}):
        bs = [b for b in bad if b["단위"] == u]
        desc.append(f"{u}({'·'.join(bs[0]['구성원'])}) {len(bs)}개월({bs[0]['월']}~{bs[-1]['월']}) 승인자 "
                    f"{'·'.join(sorted({w for b in bs for w in b['승인자']}))}")
    return _ans(("확인할 거리: " if bad else "점검함 · 이상 없음: ")
                + f"월 {_w(lim)} 초과" + ("(관련자 합산)" if combine else "") + f" 승인 완료 {len(over) - len(pending)}건 중 "
                f"영업임원 승인 기록 없는 것 {len(bad)}건" + (" — " + "; ".join(desc) if desc else "")
                + (f". 아직 승인 전 {len(pending)}건(" + ", ".join(f"{o['단위']} {o['월']} {_w(o['금액'])}" for o in pending)
                   + ")은 승인 시 영업임원 필요" if pending else "")
                + (". 승인 기록이 자료 밖(전자결재 등)에 있는지 현업 질문" if bad else ""),
                dict(한도=lim, 초과=over, 승인없음=bad, 승인전=pending), status="확인할 거리" if bad else "이상 없음",
                flags=["정황이며 부정 판단 아님 (M6)", "승인 기록은 장려금 지급 파일의 승인자 열만 봄"],
                sources=["rebate", "agency", "approval"], signal=bool(bad), agencies=ag)


def c_growth_baseline():
    """A3-2 성장 기준선 후보별로 '기준을 넘는 판정 단위' 수가 어떻게 바뀌는가."""
    from . import growth_compare as gc
    d = facts()["d"]
    units = policy._units(d, policy.LAST, True)
    gv = [v for v in (_sgrowth(d, ms) for ms in units.values()) if v is not None]
    mix, tot = d["all_mix"], sum(d["all_mix"].values())
    mk = sum(v / tot * d["market"][p] for p, v in mix.items())
    co = sum(w * d["market"][p] for p, w in d["prod_share"].items())
    q = lambda y: (1 + y) ** 0.25 - 1
    direct = (1 + gc.group_compare()["실적 2026년 1~6월"]["직거래"]["2분기÷1분기"]) / policy.SEASON_Q1Q2 - 1
    base = {"계절만 (0%)": 0.0, f"대리점 제품 시장 {_p(mk, 1)}/년": q(mk), f"회사 전체 시장 {_p(co, 1)}/년": q(co),
            "직거래 계절 보정 성장": direct}
    cnt = {k: sum(v > b for v in gv) for k, b in base.items()}
    return _ans(f"판정 단위 {len(gv)}개 계절 보정 성장(중앙값 {_p(st.median(gv), 1, True)})이 기준선을 넘는 수: "
                + ", ".join(f"{k}(분기 {_p(b, 2, True)}) {cnt[k]}곳" for k, b in base.items())
                + " → 기준선 선택에 따라 가산 받는 곳 수가 달라짐. 대리점은 성장 낮은 제품만 취급하므로 회사 전체 시장을 쓰면 대리점에 불리",
                dict(기준선={k: dict(분기=b, 넘는곳=cnt[k]) for k, b in base.items()}, 단위수=len(gv)),
                flags=["1·2분기 한 번 비교", "직거래는 C-101 영향 포함 (A3-3)"], sources=["rebate", "income", "orders"])


def c_direct_customer():
    """A3-3 직거래 주문(수주) 추이에서 가장 큰 고객 한 곳을 빼면 어떻게 되는가."""
    tot, by = defaultdict(int), defaultdict(lambda: defaultdict(int))
    for r in _read("orders"):
        if r["agency_id"] == "NONE" and "2024-07-01" <= r["order_date"] <= "2026-06-30":
            h = _half(r["order_date"][:7])
            tot[h] += int(r["order_amount_krw"])
            by[r["customer_id"]][h] += int(r["order_amount_krw"])
    top = max(by, key=lambda c: by[c]["2026H1"])
    g = lambda t: t["2026H1"] / t["2025H2"] - 1 if t["2025H2"] else None
    wo = {h: tot[h] - by[top][h] for h in HALF_ORDERS}
    gt, gtop, gwo = g(tot), g(by[top]), g(wo)
    big = gtop is not None and gwo is not None and abs(gtop - gwo) > 0.05
    return _ans(f"직거래 주문 2026H1÷2025H2: 전체 {_p(gt, 1, True)}, 가장 큰 고객 {top} {_p(gtop, 1, True)} "
                f"({_w(by[top]['2025H2'])} → {_w(by[top]['2026H1'])}), {top} 빼면 {_p(gwo, 1, True)}"
                + (f" → 직거래를 성장 기준선으로 쓸 때 {top}을 빼고도 계산해야 함" if big else ""),
                dict(전체=gt, 최대고객=top, 최대고객_증감=gtop, 빼면=gwo, 반기=dict(tot)),
                status="확인할 거리" if big else "확인됨", flags=["수주(주문일) 기준 — 재무 보고는 출하 기준 (sales_memo)"],
                sources=["orders"])


def c_margin_decomp():
    """A4-1 장려금 후 이익률 변화(1분기→2분기) 분해: 장려율 · 원가(제품 원가율) · 제품 구성."""
    F = facts()
    d = F["d"]
    rates = _q_cogs_rates()
    mix = _agency_mix(lambda dt: {"2026-01": "Q1", "2026-02": "Q1", "2026-03": "Q1",
                                  "2026-04": "Q2", "2026-05": "Q2", "2026-06": "Q2"}.get(dt[:7]))
    r1, r2 = rates["2026Q1"], rates["2026Q2"]
    out, agg = {}, defaultdict(float)
    wsum = 0
    for a in F["A"]:
        m1, m2 = mix[a]["Q1"] or mix[a]["Q2"], mix[a]["Q2"] or mix[a]["Q1"]
        if not m1 or _rate(d, a, policy.Q1) is None or _rate(d, a, policy.Q2) is None:
            continue
        c11, c12, c22 = _wcogs(m1, r1), _wcogs(m1, r2), _wcogs(m2, r2)
        e = dict(장려율=-(_rate(d, a, policy.Q2) - _rate(d, a, policy.Q1)), 원가=-(c12 - c11), 구성=-(c22 - c12))
        e["합계"] = sum(e.values())
        e["주원인"] = min(("장려율", "원가", "구성"), key=lambda k: e[k])
        out[a] = e
        w = d["S"][a]
        wsum += w
        for k in ("장려율", "원가", "구성", "합계"):
            agg[k] += e[k] * w
    agg = {k: v / wsum for k, v in agg.items()}
    fell = [a for a, e in out.items() if e["합계"] < 0]
    cause = Counter(out[a]["주원인"] for a in fell)
    # 장려금 전 대리점 매출총이익률 추세 (반기별 대리점 주문 구성 × 그 반기 제품 원가율)
    hmix = _agency_mix(lambda dt: _half(dt[:7]) if "2024-07-01" <= dt <= "2026-06-30" else None)
    trend = {}
    for h in HALF_ORDERS:
        hr = {p: d["cogs_h"][h][p] / v for p, v in d["rev_h"][h].items() if v}
        t = defaultdict(int)
        for a in hmix:
            for p, v in hmix[a][h].items():
                t[p] += v
        trend[h] = 1 - _wcogs(t, hr) if t else None
    return _ans(f"장려금 후 이익률 1분기→2분기 (실적 가중): 합계 {agg['합계'] * 100:+.2f}%p = 장려율 {agg['장려율'] * 100:+.2f}%p "
                f"+ 원가 {agg['원가'] * 100:+.2f}%p + 제품 구성 {agg['구성'] * 100:+.2f}%p. 이익률이 떨어진 {len(fell)}곳의 주원인: "
                + ", ".join(f"{k} {v}곳" for k, v in cause.most_common())
                + ". 장려금 전 대리점 매출총이익률 반기별: " + " → ".join(f"{h} {_p(v)}" for h, v in trend.items()),
                dict(합계=agg, 대리점별=out, 떨어진곳=len(fell), 주원인=dict(cause), 장려금전추세=trend),
                flags=[f"추정: {EST}", "1·2분기 한 번 비교 (반복은 다음 반기)"], sources=["rebate", "income", "orders"])


def c_product_level():
    """A4-2 제품별 매출총이익률 수준과 반기 추세."""
    d = facts()["d"]
    hs = [h for h in sorted(d["rev_h"]) if sum(d["rev_h"][h].values())]
    lv = {p: {h: 1 - d["cogs_h"][h][p] / d["rev_h"][h][p] for h in hs if d["rev_h"][h].get(p)} for p in d["rev_h"]["2026H1"]}
    sl = {}
    for p, s in lv.items():
        ys = list(s.values())
        sl[p] = st.linear_regression(range(len(ys)), ys).slope if len(ys) >= 3 else None
    carried = set(d["all_mix"])
    return _ans("2026H1 제품별 매출총이익률 (반기 추세): " + ", ".join(
                f"{p}{'*' if p in carried else ''} {_p(lv[p]['2026H1'])} ({sl[p] * 100:+.2f}%p/반기)" for p in sorted(lv))
                + " (* 대리점 취급 제품)",
                dict(수준={p: s["2026H1"] for p, s in lv.items()}, 추세=sl, 대리점취급=sorted(carried)), sources=["income", "orders"])


def c_agency_products():
    """A5-2 대리점 취급 제품의 시장 성장·이익률 vs 취급하지 않는 제품."""
    d = facts()["d"]
    mix, tot = d["all_mix"], sum(d["all_mix"].values())
    g = {p: 1 - d["cogs_h"]["2026H1"][p] / v for p, v in d["rev_h"]["2026H1"].items() if v}
    rows = {p: dict(대리점비중=mix.get(p, 0) / tot, 시장=d["market"].get(p), 이익률=g.get(p)) for p in sorted(g)}
    miss = [p for p, r in rows.items() if not r["대리점비중"]]
    best = max(rows, key=lambda p: (rows[p]["시장"] or 0))
    f = lambda p: f"{p} 시장 {_p(rows[p]['시장'], 0, True)}·이익률 {_p(rows[p]['이익률'])}"
    return _ans("대리점 취급: " + ", ".join(f"{f(p)}·비중 {_p(rows[p]['대리점비중'], 0)}" for p in rows if rows[p]["대리점비중"])
                + ". 미취급: " + ", ".join(f(p) for p in miss)
                + (f" → 시장 성장이 가장 큰 {best}은 대리점에 없음" if best in miss else ""),
                dict(제품=rows, 미취급=miss), flags=["대리점 비중은 주문 표본 기준"], sources=["orders", "income", "product"])


def c_capacity_quality():
    """A5-3 장려금으로 더 팔게 할 제품을 생산 여력·품질이 받쳐 주는가."""
    _need("capacity", "claims")
    J = _judge()
    d = facts()["d"]
    ut = {r["product_id"]: float(r["utilization_pct"]) / 100 for r in _read("capacity")}
    snap = max(r["snapshot_date"] for r in _read("capacity"))
    cl = Counter(r["product_id"] for r in _read("claims") if r["defect_confirmed"] == "True")
    med = st.median([cl.get(p, 0) for p in ut])
    carried = set(d["all_mix"])
    warn = sorted(p for p in ut if ut[p] >= J["capacity_high"] or cl.get(p, 0) > 3 * max(med, 1))
    return _ans(f"가동률({snap}): " + ", ".join(f"{p}{'*' if p in carried else ''} {_p(ut[p], 0)}" for p in sorted(ut))
                + ". 확정 품질 클레임: " + ", ".join(f"{p} {cl.get(p, 0)}건" for p in sorted(ut))
                + f" (* 대리점 취급). 가중 전 확인 필요: {', '.join(warn) or '없음'}"
                + ("" if not (set(warn) & carried) else " — 대리점 취급 제품 포함"),
                dict(가동률=ut, 클레임=dict(cl), 확인필요=warn), status="확인할 거리" if set(warn) & carried else "확인됨",
                flags=[f"가동률 {J['capacity_high'] * 100:.0f}% 이상 또는 클레임이 제품 중앙값의 3배 초과 = 확인 필요 (예시값)"],
                sources=["capacity", "claims", "orders"])


def c_collection_days():
    """A6-3 미회수 잔액이 청구 후 얼마나 지났나 — 업계 평균 회수 기간(DSO)을 넘긴 잔액 비중. 대리점 · 직거래."""
    _need("industry")
    from datetime import date
    ind = next(float(r["value"]) for r in _read("industry") if r["metric"] == "DSO_days")
    asof = date.fromisoformat(policy.AR_ASOF)
    out = {}
    for k in ("대리점", "직거래"):
        rs = [r for r in _read("ar") if (r["agency_id"] != "NONE") == (k == "대리점") and int(r["outstanding_krw"]) > 0]
        o = sum(int(r["outstanding_krw"]) for r in rs)
        age = {r["ar_id"]: (asof - date.fromisoformat(r["invoice_date"])).days for r in rs}
        over = sum(int(r["outstanding_krw"]) for r in rs if age[r["ar_id"]] > ind)
        out[k] = dict(잔액=o, 평균경과일=sum(int(r["outstanding_krw"]) * age[r["ar_id"]] for r in rs) / o if o else None,
                     업계초과비중=over / o if o else None)
    worse = (out["대리점"]["업계초과비중"] or 0) > (out["직거래"]["업계초과비중"] or 0)
    f = lambda k: (f"{k} 잔액 {_w(out[k]['잔액'])} 중 {_p(out[k]['업계초과비중'])} (잔액 가중 평균 청구 후 {out[k]['평균경과일']:.0f}일)")
    return _ans(f"미회수 잔액 중 청구 후 업계 평균 회수 기간 {ind:.0f}일(외부 참고)을 넘긴 비중: {f('대리점')}, {f('직거래')}"
                + (" → 대리점 잔액이 더 오래 묵음 (보류 기준 일수 근거)" if worse else ""),
                dict(**out, 업계=ind), status="확인할 거리" if worse else "확인됨",
                flags=["채권 6/30 스냅샷의 미회수 잔액만 사용 (회수된 건의 실제 회수일은 자료 없음)", "업계 평균은 외부 참고 기준선",
                       "직거래는 결제 조건이 길 수 있음 (고객 마스터 결제일)"],
                sources=["ar", "industry"], signal=False)


CALCS: dict[str, Callable[[], dict]] = {
    "channel_profit": c_channel_profit, "cost_trend": c_cost_trend, "cost_passthrough": c_cost_passthrough,
    "growth": c_growth, "rate_response": c_rate_response, "mix_gap": c_mix_gap,
    "rate_spread": c_rate_spread, "related_group": c_related_group, "rebate_concentration": c_rebate_concentration,
    "hold_overdue": c_hold_overdue, "overdue_vs_direct": c_overdue_vs_direct, "overdue_concentration": c_overdue_concentration,
    "cash_burden": c_cash_burden, "approval_pay": c_approval_pay, "approver_split": c_approver_split,
    "eligible_pay": c_eligible_pay, "policy_gap": c_policy_gap, "order_ratio_loo": c_order_ratio_loo,
    "volatility": c_volatility, "shipment_link": c_shipment_link, "deposit_account": c_deposit_account,
    "rebate_vs_opex": c_rebate_vs_opex,
    # 블라인드 1회차 뒤 추가 (12/07)
    "product_margin": c_product_margin, "duplicate_pay": c_duplicate_pay, "pay_timing": c_pay_timing,
    "row_rate": c_row_rate, "registration": c_registration, "data_quality": c_data_quality,
    # 질문표 v2 신규 (12/07)
    "industry_gpm": c_industry_gpm, "eligible_orders": c_eligible_orders, "eligible_profile": c_eligible_profile,
    "tenure": c_tenure, "size_rate": c_size_rate, "limit_scale": c_limit_scale, "limit_approval": c_limit_approval,
    "growth_baseline": c_growth_baseline, "direct_customer": c_direct_customer, "margin_decomp": c_margin_decomp,
    "product_level": c_product_level, "agency_products": c_agency_products, "capacity_quality": c_capacity_quality,
    "collection_days": c_collection_days,
}


def answer(qid: str) -> dict:
    q = next(x for x in config()["questions"] if x["id"] == qid)
    base_need = [k for k in ("rebate", "agency", "ar", "income", "orders") if _read(k) is None]
    try:
        a = _no_data(base_need) if base_need else CALCS[q["calc"]]()
    except FileNotFoundError as e:
        a = _ans(f"자료 없음: {e}", status="자료 없음")
    except Exception as e:  # noqa: BLE001 - 한 질문의 계산 오류가 진단 전체를 멈추면 안 됨 (블라인드 1회차 교훈)
        a = _ans(f"계산 오류: {type(e).__name__}: {e} — 자료 이상 가능성 (Q6-3 참고)", status="계산 오류",
                 flags=["엔진 보완 필요"])
    return {**q, **a}


def overlap(questions: list[dict]) -> list[dict]:
    """한 대리점이 신호 있는 질문 여러 개에 함께 짚였는지 (부서별로 따로 보던 신호를 한 줄로, 핵심 확장 ①)."""
    hit = defaultdict(list)
    for q in questions:
        if q.get("신호"):
            for a in q.get("대리점", []):
                hit[a].append(q["id"])
    return sorted(({"대리점": a, "질문": qs, "수": len(qs)} for a, qs in hit.items() if len(qs) >= 2),
                  key=lambda x: (-x["수"], x["대리점"]))


def _short(text: str, n: int = 90) -> str:
    t = text.split(". ")[0]
    return t if len(t) <= n else t[: n - 1] + "…"


def cards(questions: list[dict]) -> dict:
    """화면 나누기: 경영진 = 섹터 A 기준 카드(전제 = A0 중 확인할 거리 한 줄), 통제 = 섹터 B 목록.
    12/08: 경영진 카드에 통제 위험 줄을 붙이지 않는다 (진단 에이전트는 통제를 다루지 않음)."""
    secs = {k: v for k, v in config().get("sectors", {}).items() if not k.startswith("_")}
    premise = [f"{q['code']} {_short(q['답'])}" for q in questions if q.get("sector") == "A0" and q["상태"] == "확인할 거리"]
    exec_cards, control = [], []
    for sec, meta in secs.items():
        qs = [q for q in questions if q.get("sector") == sec]
        if meta.get("screen") == "경영진":
            exec_cards.append(dict(섹터=sec, 이름=meta["name"], 질문=[q["code"] for q in qs], 전제=premise if sec != "A0" else []))
        else:
            control.append(dict(섹터=sec, 이름=meta["name"], 질문=[q["code"] for q in qs],
                                확인할거리=[q["code"] for q in qs if q["상태"] in ("확인할 거리", "현업 질문", "자료 이상", "계산 오류")]))
    return dict(경영진=exec_cards, 통제=control)


CONTROL_GROUPS = ("G-01",)   # 관련자 판정으로 만든 묶음 → 통제 영역. 진단에서는 장려율이 높은 '현상'으로만 (A2-1 하나 빼기)


def diagnose(with_scan: bool = True) -> dict:
    """진단 에이전트 출력 (사용자 12/08): 지급기준을 바꾸기 위해 대리점 채널에 무슨 일이 일어나고 무엇이 문제인지.
    섹터 A(경영진 진단) 질문과 카드만 낸다. 통제(섹터 B, 겹침, 관련자 묶음 비교)는 넣지 않는다 — 통제는 run()."""
    a_ids = [q["id"] for q in config()["questions"] if q.get("sector", "").startswith("A")]
    qs = [answer(i) for i in a_ids]
    out = dict(questions=qs, 카드=cards(qs)["경영진"], 기준=f"{policy.PERIODS[0]}~{policy.LAST} · 채권 {policy.AR_ASOF}",
               원칙="AI는 추천, 결정은 경영진(M1~M4) · 정황은 부정 판단이 아님(M6)")
    if with_scan:
        sc = scan()
        out["scan"] = {**sc, "candidates": [c for c in sc["candidates"]
                                         if not str(c.get("묶음", "")).startswith(CONTROL_GROUPS)]}
    return out


def run(with_scan: bool = True) -> dict:
    """질문 전체 + 자동 훑기. 화면·AI가 같은 결과를 쓴다."""
    qs = [answer(q["id"]) for q in config()["questions"]]
    out = dict(questions=qs, 겹침=overlap(qs), 화면=cards(qs), 기준=f"{policy.PERIODS[0]}~{policy.LAST} · 채권 {policy.AR_ASOF}",
               판정기준=_judge(), 원칙="정황은 부정 판단이 아님(M6) · AI는 추천, 결정은 권한 있는 사람(M1~M4)")
    if with_scan:
        out["scan"] = scan()
    return out


def _main():  # pragma: no cover - 사람이 보는 요약
    r = run()
    for q in r["questions"]:
        print(f"[{q.get('code', q['id'])} ({q['id']}) · {q['priority']} · {q['상태']}] {q['q']}\n    {q['답']}")
    s = r["scan"]
    print(f"\n자동 훑기: 비교 {s['비교수']}개 · 제외 {len(s['제외'])}개 · 후보 {len(s['candidates'])}개")
    for c in s["candidates"][:12]:
        extra = f"z {c['z']:+.1f}" if "z" in c else f"무작위 이상확률 {c['무작위_이상확률']:.3f}"
        print(f"  {c['등급']:5} {c['묶음']} × {c['지표']}: {c['묶음값']:.4f} vs {c['나머지값']:.4f} ({extra}, 영향 {c['영향금액']:,}원, 반복 {c['반복']})")


if __name__ == "__main__":  # pragma: no cover
    _main()
