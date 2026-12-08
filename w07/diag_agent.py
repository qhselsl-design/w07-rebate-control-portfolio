"""진단 에이전트 v3 (12/08) — 대리점 장려금 지급기준을 바꾸기 위해 대리점 채널에 무슨 일이 일어나는지 진단한다.

질문 = docs/진단질문표_주제별_20261208.md (설정 w07/diag_agent.json)
판정 = docs/진단표_주제별_20261208.md — 등급(확정/가설/판단 보류/현업 질문) · 근거 강도(강함/보통/약함) · 방향
데이터 = 통합표 data/integrated/ (w07/integrated.py). 통합표 밖 값은 두 군데서만 빌린다:
         ① 정책 계산 함수 policy.diagnosis() — 경영진 화면과 같은 숫자(잠식률·회사 몫·시장 구성)와 G-01 명단
         ② 이전 엔진 diag_engine.answer() — 자금·이익률 분해·C안 비교 등 (카드에 '빌린 값' 표시)
통제(승인 점검·관련자 판정·부서 간 대조·정보 변경)는 다루지 않는다 (사용자 12/08).

카드 6칸: 현상 · 원인 후보 · 기준 항목 · 방향 · 근거 강도 · 판정 상태(승인 전 예시값) — 기준 설계 에이전트의 입력.
원칙: AI는 추천, 결정은 권한 있는 사람(M1~M4). 정황은 부정 판단이 아니다(M6). 판정 표시는 코드가 붙이며 AI가 지우지 못한다.

    from w07 import diag_agent as da
    da.run()["카드"]            # 질문별 카드
    python -m w07.diag_agent    # 요약 출력
"""
from __future__ import annotations

import json
import math
import random
import statistics as st
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import integrated, policy

CONFIG = Path(__file__).with_name("diag_agent.json")
CARRIED_DEFAULT = ("PL-01", "PL-04", "PL-06")


# ---------------------------------------------------------------- 설정·자료

@lru_cache(maxsize=1)
def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def J() -> dict:
    return config()["judge"]


@lru_cache(maxsize=None)
def T(name: str) -> list[dict]:
    return integrated.load(name)


def f(x) -> Optional[float]:
    return None if x in (None, "", "None", "NONE", "nan") else float(x)


def half(ym: str) -> str:
    return f"{ym[:4]}H{1 if int(ym[5:7]) <= 6 else 2}"


@lru_cache(maxsize=1)
def carried() -> tuple:
    return tuple(sorted(r["product_id"] for r in T("product") if r["agency_carried"] == "True")) or CARRIED_DEFAULT


@lru_cache(maxsize=1)
def pol() -> dict:
    return policy.diagnosis()


@lru_cache(maxsize=1)
def g01() -> tuple:
    return tuple(sorted(policy._g01(policy._d(None))))


def eligible(ex_g01: bool = True) -> list[str]:
    return [r["agency_id"] for r in T("agency_profile") if r["rebate_eligible"] == "True" and not (ex_g01 and r["agency_id"] in g01())]


def non_eligible() -> list[str]:
    return [r["agency_id"] for r in T("agency_profile") if r["rebate_eligible"] != "True"]


def profile() -> dict:
    return {r["agency_id"]: r for r in T("agency_profile")}


def pct(x: Optional[float], nd: int = 1, sign: bool = True) -> str:
    if x is None:
        return "—"
    return f"{x * 100:{'+' if sign else ''}.{nd}f}%"


def won(x: float) -> str:
    x = round(x)
    if abs(x) >= 1e8:
        e, m = divmod(abs(x), 10 ** 8)
        s = f"{e}억" + (f" {m // 10 ** 4:,}만" if m >= 10 ** 4 else "")
    else:
        s = f"{abs(x) // 10 ** 4:,}만"
    return ("−" if x < 0 else "") + s + " 원"


# ---------------------------------------------------------------- 시험 (표본 오차)

def perm_median(a: list[float], b: list[float]) -> tuple[float, float]:
    """두 묶음 중앙값 차와 우연 확률 (같은 곳 수로 무작위 재배치)."""
    d = st.median(a) - st.median(b)
    al, n, k = a + b, len(a), 0
    rnd = random.Random(J()["seed"])
    for _ in range(J()["draws_perm"]):
        rnd.shuffle(al)
        k += abs(st.median(al[:n]) - st.median(al[n:])) >= abs(d) - 1e-12
    return d, k / J()["draws_perm"]


def boot_ratio(units: list, num, den) -> tuple[Optional[float], float, float]:
    """묶음 합계 비율 − 1 과 대리점을 다시 뽑은 범위 (ci)."""
    def agg(s):
        a, b = sum(den(x) for x in s), sum(num(x) for x in s)
        return b / a - 1 if a else None
    v = agg(units)
    rnd = random.Random(J()["seed"])
    bs = sorted(x for x in (agg([rnd.choice(units) for _ in units]) for _ in range(J()["draws_boot"])) if x is not None)
    t = (1 - J()["ci"]) / 2
    return v, bs[int(t * len(bs))], bs[int((1 - t) * len(bs)) - 1]


def sign_p(k: int, n: int) -> float:
    """부호 검정 양쪽 우연 확률."""
    m = max(k, n - k)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(m, n + 1)) / 2 ** n)


def corr_ci(r: float, n: int) -> tuple[float, float]:
    z, se = math.atanh(max(min(r, 0.999999), -0.999999)), 1 / math.sqrt(max(n - 3, 1))
    q = 1.6449 if abs(J()["ci"] - 0.90) < 1e-9 else 1.96
    return math.tanh(z - q * se), math.tanh(z + q * se)


def perm_corr(a: list[float], b: list[float]) -> float:
    c, bb, k = st.correlation(a, b), b[:], 0
    rnd = random.Random(J()["seed"])
    for _ in range(J()["draws_perm"]):
        rnd.shuffle(bb)
        k += st.correlation(a, bb) >= c - 1e-12
    return k / J()["draws_perm"]


def spearman(a: list[float], b: list[float]) -> float:
    def rk(v):
        o = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        for i, j in enumerate(o):
            r[j] = i
        return r
    return st.correlation(rk(a), rk(b))


def R(text: str, *, values=None, test=None, census=False, size_ok=None, repeat=None, alt=(), flags=(), signal=None,
      ref=False, no_data=False, causes=(), sources=()) -> dict:
    """계산 결과. test = dict(설명, 통과) — 통과는 '확실성' 시험 결과."""
    return dict(text=text, values=values or {}, test=test, census=census, size_ok=size_ok, repeat=repeat, alt=list(alt),
                flags=list(flags), signal=signal, ref=ref, no_data=no_data, causes=list(causes), sources=list(sources))


# ---------------------------------------------------------------- 공통 계산

@lru_cache(maxsize=1)
def agency_orders() -> dict:
    """(대리점, 반기, 제품|'합') → 주문 금액."""
    o = defaultdict(float)
    for r in T("agency_month"):
        h = half(r["ym"])
        o[(r["agency_id"], h, "합")] += f(r["order_krw"]) or 0
        for p in carried():
            o[(r["agency_id"], h, p)] += f(r.get(f"order_{p}")) or 0
    return dict(o)


def yoy(a: str, h1: str, h0: str, p: str = "합") -> Optional[float]:
    o = agency_orders()
    x0, x1 = o.get((a, h0, p), 0), o.get((a, h1, p), 0)
    return x1 / x0 - 1 if x0 else None


def season_check(series: dict, w1: list, w2: list) -> dict:
    """두 해(창)의 월 지수 모양이 같은지: 상관, 우연 확률, 진폭."""
    def idx(w):
        m = st.mean(series.get(y, 0) for y in w)
        return [series.get(y, 0) / m for y in w] if m else None
    a, b = idx(w1), idx(w2)
    if not a or not b:
        return dict(ok=False)
    return dict(ok=True, r=st.correlation(a, b), p=perm_corr(a, b),
                amp=(max(a) + max(b)) / 2 - (min(a) + min(b)) / 2,
                low=[w1[i][5:] for i in sorted(range(12), key=lambda i: a[i] + b[i])[:2]],
                high=[w1[i][5:] for i in sorted(range(12), key=lambda i: -(a[i] + b[i]))[:2]])


def months(y: int) -> list[str]:
    return [f"{y}-{m:02d}" for m in range(1, 13)]


W1 = [f"2024-{m:02d}" for m in range(7, 13)] + [f"2025-{m:02d}" for m in range(1, 7)]
W2 = [f"2025-{m:02d}" for m in range(7, 13)] + [f"2026-{m:02d}" for m in range(1, 7)]
H1_26 = [f"2026-{m:02d}" for m in range(1, 7)]


def cp_series(channels: set, col: str, products) -> dict:
    s = defaultdict(float)
    for r in T("channel_product_month"):
        if r["channel"] in channels and r["product_id"] in products:
            s[r["ym"]] += f(r[col]) or 0
    return dict(s)


def season_index_avg(pid: str) -> dict:
    return {int(r["month"]): float(r["index_avg"]) for r in T("seasonal_index") if r["product_id"] == pid}


def agency_perf_month() -> list[float]:
    v = defaultdict(float)
    for r in T("agency_month"):
        if r["ym"] in H1_26:
            v[r["ym"]] += f(r["sales_performance_krw"]) or 0
    return [v[m] for m in H1_26]


def overdue_ratio_by_party() -> tuple[dict, dict, dict]:
    """거래 상대별 (30일 초과 잔액 ÷ 청구액), 금액 합계, 거래 상대 구분."""
    amt, od, ty = defaultdict(float), defaultdict(float), {}
    for r in T("ar_item"):
        k = r["agency_id"] if r["agency_id"] not in ("", "NONE") else r["customer_id"]
        ty[k] = r["party_type"]
        amt[k] += f(r["amount_krw"]) or 0
        if (f(r["aging_days"]) or 0) > 30:
            od[k] += f(r["outstanding_krw"]) or 0
    return {k: od[k] / amt[k] for k in amt if amt[k]}, dict(amt=amt, od=od), ty


# ---------------------------------------------------------------- 질문별 계산 (T0~T8)

def c_burden_now(q):
    b = pol()["burden"]
    v = b["rebate_to_gp_now"]
    return R(f"장려금 ÷ 매출총이익 {pct(v, sign=False)} (장려금 {won(b['rebate'])}, 대리점 매출총이익 추정 {won(b['gross_profit'])}, "
             f"장려금 후 남는 이익 {won(b['gross_profit'] - b['rebate'])}). "
             f"기준 {pct(J()['burden_high'], 0, False)} 이상이면 부담 큼",
             values=dict(rebate_to_gp=v), census=True, repeat=None, signal=v >= J()["burden_high"], flags=["추정", "한 기간"],  # 수준(한 시점 집계)은 반복 확인 대상 아님
             causes=["장려율이 이익률과 무관하게 고정", "대리점 제품 이익률 하락"], sources=["정책 계산 함수"])


def c_burden_outlook(q):
    b = pol()["burden"]
    return R(f"지금 장려율을 그대로 두면 장려금 ÷ 매출총이익 {pct(b['rebate_to_gp_now'], sign=False)} → {b['outlook_half']} "
             f"{pct(b['rebate_to_gp_outlook'], sign=False)} (매출총이익률 {pct(b['gpm_now'], sign=False)} → {pct(b['gpm_outlook'], sign=False)}, "
             f"반기 {pct(b['slope_per_half'], 2)}p 추세, R² {b['r2']:.3f})",
             values=dict(outlook=b["rebate_to_gp_outlook"], gpm_outlook=b["gpm_outlook"]), census=True, repeat=True,
             signal=b["rebate_to_gp_outlook"] >= J()["burden_high"], flags=["추정", "전망"], alt=["추세가 꺾일 가능성(환율·원료 단가)"],
             sources=["정책 계산 함수"])


def c_industry_gpm(q):
    g = defaultdict(lambda: [0.0, 0.0])
    for r in T("channel_product_month"):
        if r["channel"] == "회사_손익":
            g[half(r["ym"])][0] += f(r["gross_profit_krw"]) or 0
            g[half(r["ym"])][1] += f(r["revenue_krw"]) or 0
    hs = sorted(g)
    gp = [g[h][0] / g[h][1] for h in hs]
    ind = next(f(r["value"]) / 100 for r in T("benchmark") if r["kind"] == "업계 평균" and r["metric"] == "매출총이익률")
    drops = sum(1 for a, b in zip(gp, gp[1:]) if b < a)
    gap = gp[-1] - ind
    return R(f"회사 매출총이익률 {hs[-1]} {pct(gp[-1], sign=False)} vs 업계 평균 {pct(ind, sign=False)} (차이 {pct(gap)}p). 반기 "
             + " → ".join(pct(x, sign=False) for x in gp) + f" ({drops}번 하락)",
             values=dict(gpm=gp[-1], industry=ind, gap=gap), census=True, repeat=drops >= 2, size_ok=abs(gap) >= 0.01,
             signal=gap <= J()["industry_gap"], flags=["외부 참고"])


def c_is_scope(q):
    s = cp_series({"회사_손익"}, "revenue_krw", set(integrated.PRODUCTS))
    d = cp_series({"직거래"}, "shipment_revenue_krw", set(integrated.PRODUCTS))
    same = abs(sum(s.values()) - sum(d.values())) < 1
    return R(f"손익계산서 매출 합계 {won(sum(s.values()))} {'=' if same else '≠'} 직거래 출고 매출 {won(sum(d.values()))} → "
             + ("대리점 매출은 손익계산서에 따로 없음. 대리점 이익은 손익 제품 이익률 × 대리점 주문 구성으로 추정한다 (모든 대리점 이익 값에 '추정')."
                if same else "대리점 매출이 일부 들어 있음"), ref=True)


def _cost_half(p: str) -> dict:
    out = defaultdict(lambda: defaultdict(float))
    for r in T("product_cost_month"):
        if r["product_id"] == p and r["material_cost_krw"]:
            h = out[half(r["ym"])]
            for c in ("revenue_krw", "cogs_krw", "material_cost_krw", "consumed_qty"):
                h[c] += f(r[c]) or 0
    return out


def c_cost_decomp(q):
    a, b = "2024H1", "2026H1"
    parts, big, vals = [], [], {}
    for p in carried():
        h = _cost_half(p)
        if a not in h or b not in h:
            continue
        x0, x1 = h[a], h[b]
        g0, g1 = 1 - x0["cogs_krw"] / x0["revenue_krw"], 1 - x1["cogs_krw"] / x1["revenue_krw"]
        u0, u1 = x0["material_cost_krw"] / x0["consumed_qty"], x1["material_cost_krw"] / x1["consumed_qty"]
        q0, q1 = x0["consumed_qty"] / x0["revenue_krw"], x1["consumed_qty"] / x1["revenue_krw"]
        price, usage = -(u1 - u0) * q1, -(q1 - q0) * u0
        other = -((x1["cogs_krw"] - x1["material_cost_krw"]) / x1["revenue_krw"] - (x0["cogs_krw"] - x0["material_cost_krw"]) / x0["revenue_krw"])
        vals[p] = dict(gpm0=g0, gpm1=g1, price=price, usage=usage, other=other, mat_share=x1["material_cost_krw"] / x1["cogs_krw"])
        parts.append(f"{p} 이익률 {pct(g0, sign=False)} → {pct(g1, sign=False)} ({pct(g1 - g0)}p) = 주원료 단가 {pct(price)}p, "
                     f"주원료 사용량/매출 {pct(usage)}p, 기타 원가 {pct(other)}p (주원료 = 원가의 {pct(vals[p]['mat_share'], 0, False)})")
        if abs(price) >= J()["material_effect_min"]:
            big.append(p)
    fx = [r for r in T("product_cost_month") if r["product_id"] in carried() and r["ym"] == "2026-06" and r["fx_impact_per_unit"]]
    for r in fx:
        tot = f(r["fx_impact_per_unit"]) + f(r["unit_price_impact_per_unit"])
        parts.append(f"{r['product_id']} 주원료({r['main_material_id']}, USD) 적용 단가 2024-07 → 2026-06 변동 중 환율 효과 "
                     f"{f(r['fx_impact_per_unit']) / tot:.0%}, 외화 단가 효과 {f(r['unit_price_impact_per_unit']) / tot:.0%} (필수 계산 정의 1.1)")
        vals[r["product_id"]].update(fx_share=f(r["fx_impact_per_unit"]) / tot)
    krw = [p for p in carried() if next((r["material_currency"] for r in T("product_cost_month") if r["product_id"] == p), "") == "KRW"]
    parts.append(f"KRW 원료 제품({'·'.join(krw)})은 주원료 단가 변동 없음")
    return R(" / ".join(parts), values=vals, census=True, repeat=True, size_ok=bool(big), signal=bool(big),
             flags=["현업 모름"],   # 기타 원가 원인 미상은 결론(주원료 단가 영향)을 뒤집지 않음 → 대안 설명 아님 (블라인드 12/08)
             causes=["주원료 외화 단가 상승", "환율 상승", "기타 원가 증가(원인 미상)"])


def c_fx_sensitivity(q):
    h26 = defaultdict(lambda: defaultdict(float))
    for r in T("product_cost_month"):
        if r["product_id"] in carried() and r["ym"] in H1_26:
            for c in ("revenue_krw", "cogs_krw", "material_cost_krw"):
                h26[r["product_id"]][c] += f(r[c]) or 0
            h26[r["product_id"]]["usd"] = r["material_currency"] == "USD"
    mix = defaultdict(float)
    for r in T("channel_product_month"):
        if r["channel"].startswith("대리점") and r["product_id"] in carried():
            mix[r["product_id"]] += f(r["order_krw"]) or 0
    tot = sum(mix.values())
    w = {p: mix[p] / tot for p in mix}
    g0 = sum(w[p] * (1 - h26[p]["cogs_krw"] / h26[p]["revenue_krw"]) for p in w)
    burden0 = pol()["burden"]["rebate_to_gp_now"]
    rows, vals = [], {}
    for s in J()["fx_scenarios"]:
        g1 = sum(w[p] * (1 - (h26[p]["cogs_krw"] + (s * h26[p]["material_cost_krw"] if h26[p]["usd"] else 0)) / h26[p]["revenue_krw"]) for p in w)
        vals[s] = dict(gpm=g1, burden=burden0 * g0 / g1)
        rows.append(f"환율 +{s:.0%}: 대리점 구성 이익률 {pct(g0, 2, False)} → {pct(g1, 2, False)}, 장려금 ÷ 매출총이익 {pct(burden0, sign=False)} → {pct(burden0 * g0 / g1, sign=False)}")
    exp = {p: h26[p]["material_cost_krw"] / h26[p]["revenue_krw"] for p in w if h26[p]["usd"]}
    txt = (f"USD 주원료 제품은 {'·'.join(exp)} (주원료 ÷ 매출 " + ", ".join(pct(v, sign=False) for v in exp.values())
           + f", 대리점 주문 비중 " + ", ".join(pct(w[p], 0, False) for p in exp) + "). " + " / ".join(rows)
           + ". 가정: 환율이 오른 만큼 주원료 적용 단가가 오른다(실효환율 연동), 장려율·판가 그대로.")
    top = vals[max(J()["fx_scenarios"])]["burden"]
    return R(txt, values=dict(scenarios=vals, exposure=exp, weights=w), census=True, repeat=None,
             signal=top >= J()["burden_high"], flags=["추정", "현업 모름"], causes=["기초(PL-01) 주원료 USD"])


def c_cost_lead(q):
    """구매 단가(⑤, 발주 시점)가 원가에 쓰이는 적용 단가(⑬, 투입 시점)보다 먼저 움직이면 기준 재검토 신호로 쓸 수 있다."""
    pu = {r["ym"]: f(r["unit_price_krw"]) for r in T("material_fx_month") if r["material_id"] == "M-A"}
    ap = {r["ym"]: f(r["applied_unit_cost_krw"]) for r in T("product_cost_month") if r["product_id"] == "PL-01" and r["applied_unit_cost_krw"]}
    yms = sorted(set(pu) & set(ap))
    du = [pu[b] - pu[a] for a, b in zip(yms, yms[1:])]
    da_ = [ap[b] - ap[a] for a, b in zip(yms, yms[1:])]
    lags = {lag: st.correlation(du[:len(du) - lag], da_[lag:]) for lag in range(0, 7)}
    best = max(range(0, 7), key=lambda k: lags[k])
    p = perm_corr(du[:len(du) - best], da_[best:])
    ok = best > 0 and lags[best] >= 0.4 and p <= J()["p_max"]
    return R(f"기초 주원료(M-A) 구매 원화 단가 → 적용 단가, 월 변화끼리 시차 상관: " + ", ".join(f"{k}개월 {v:+.2f}" for k, v in lags.items())
             + f" → 가장 큰 {best}개월 {lags[best]:+.2f} (우연 확률 {p:.3f})"
             + (f" — 구매 단가가 원가에 {best}개월 먼저 나타남" if ok else " — 앞서 움직이는 신호로 쓰기 어려움"),
             values=dict(lags=lags, best=best), test=dict(설명=f"시차 {best}개월 상관 {lags[best]:+.2f}, 우연 확률 {p:.3f}", 통과=ok),
             repeat=None, signal=ok)


def c_season_products(q):
    s = defaultdict(dict)
    for r in T("channel_product_month"):
        if r["channel"] == "회사_손익":
            s[r["product_id"]][r["ym"]] = s[r["product_id"]].get(r["ym"], 0) + (f(r["revenue_krw"]) or 0)
    res, have = {}, []
    for p in integrated.PRODUCTS:
        c = season_check(s[p], months(2024), months(2025))
        si = season_index_avg(p)
        v = [s[p].get(m, 0) for m in H1_26]
        mu = st.mean(v)
        hold = st.correlation([x / mu for x in v], [si[m] for m in range(1, 7)])
        c["holdout"] = hold
        c["has"] = c["p"] <= J()["p_max"] and hold >= J()["season_holdout_min"]
        res[p] = c
        if c["has"]:
            have.append(p)
    txt = " / ".join(f"{p}{'*' if p in carried() else ''} 상관 {c['r']:+.2f} (우연 {c['p']:.3f}), 2026H1 다시 맞음 {c['holdout']:+.2f} → "
                     f"{'계절 있음 (낮은 달 ' + '·'.join(c['low']) + ', 높은 달 ' + '·'.join(c['high']) + ')' if c['has'] else '확인 안 됨'}"
                     for p, c in res.items())
    return R(txt + " (* 대리점 취급)", values=res, test=dict(설명=f"계절 있는 제품: {', '.join(have) or '없음'}", 통과=bool(have)),
             repeat=True, signal=bool(set(have) & set(carried())))


def c_season_agency(q):
    """계절은 제품 수요에서 생긴다고 보고(사용자 12/08), 대리점 쪽을 '같은 제품의 손익 계절 지수'에 대어 본다.
    ① 제품별 대리점 주문 24개월이 그 제품 지수를 따르나 ② 장려금 실적 1~6월이 대리점 제품 구성으로 기대되는 모양을 따르나."""
    yms = W1 + W2
    orders = {}
    for p in carried():
        si = season_index_avg(p)
        o = cp_series({"대리점_대상", "대리점_비대상"}, "order_krw", {p})
        m1, m2 = st.mean(o.get(y, 0) for y in W1), st.mean(o.get(y, 0) for y in W2)
        v = [o.get(y, 0) / (m1 if y in W1 else m2) for y in yms]
        e = [si[int(y[5:])] for y in yms]
        orders[p] = dict(r=st.correlation(v, e), p=perm_corr(e, v))
    mix = defaultdict(float)
    for r in T("channel_product_month"):
        if r["channel"].startswith("대리점") and r["product_id"] in carried() and r["ym"] in H1_26:
            mix[r["product_id"]] += f(r["order_krw"]) or 0
    w = {p: v / sum(mix.values()) for p, v in mix.items()}
    exp = [sum(w[p] * season_index_avg(p)[m] for p in w) for m in range(1, 7)]
    perf = agency_perf_month()
    mu = st.mean(perf)
    act = [x / mu for x in perf]
    amp_e, amp_a = max(exp) / min(exp) - 1, max(perf) / min(perf) - 1
    rc = st.correlation(exp, act)
    none = amp_a < amp_e / 2 and rc < 0.3
    follows = [p for p, v in orders.items() if v["p"] <= J()["p_max"]]
    return R("① 대리점 주문이 같은 제품의 손익 계절 지수를 따르나 (24개월): "
             + ", ".join(f"{p} 상관 {v['r']:+.2f} (우연 {v['p']:.3f})" for p, v in orders.items())
             + f" → {'따름: ' + ', '.join(follows) if follows else '약하게 같은 방향이나 확실하지 않음'}. "
             f"② 대리점 장려금 실적 2026년 1~6월 " + " / ".join(f"{x / 1e8:.2f}" for x in perf)
             + f"억 원 — 제품 구성(취급 3개 주문 비중)으로 기대되는 흔들림 {pct(amp_e)}에 비해 실제 {pct(amp_a)}, 모양 상관 {rc:+.2f}. "
             "→ 계절이 안 보이는 것은 대리점 수요가 아니라 장려금 실적 자료 쪽 (이유는 현업 질문, 정황 ≠ 부정 M6)",
             values=dict(orders=orders, expected=exp, actual=act, amp_expected=amp_e, amp_actual=amp_a, r=rc),
             test=dict(설명="실적 흔들림 < 기대의 절반, 모양 상관 < 0.3", 통과=none),
             repeat=False, signal=not none, flags=["주문 표본", "한 기간"],  # 실적 6개월 → 해마다 되풀이 확인 불가 (블라인드 12/08)
             causes=["제품 계절은 있음(기초 확실, 색조·바디 약함)", "실적 집계 방식(모름)"])


def c_season_direct_orders(q):
    o = cp_series({"직거래"}, "order_krw", set(carried()))
    c = season_check(o, W1, W2)
    ok = c["p"] <= J()["p_max"]
    return R(f"직거래 주문(취급 제품) 두 해 상관 {c['r']:+.2f} (우연 확률 {c['p']:.3f}), 낮은 달 {'·'.join(c['low'])}, 높은 달 {'·'.join(c['high'])}. "
             "출고(손익)의 높은 달 7·12월과 다름 → 주문이 출고보다 먼저 움직일 가능성 (확실하지 않으면 가설)",
             values=c, test=dict(설명=f"우연 확률 {c['p']:.3f}", 통과=ok), repeat=True, signal=ok)


def c_season_adjust_effect(q):
    v = agency_perf_month()
    si = season_index_avg("대리점취급합")
    k = [si[m] for m in range(1, 7)]
    raw = st.linear_regression(range(1, 7), v).slope / st.mean(v) * 12
    adj_v = [a / b for a, b in zip(v, k)]
    adj = st.linear_regression(range(1, 7), adj_v).slope / st.mean(adj_v) * 12
    return R(f"대리점 장려금 실적 1~6월 추세 연 환산: 그대로 {pct(raw)} → 직거래 계절 지수로 보정 {pct(adj)}. "
             "장려금 실적에는 제품 구성으로 기대되는 계절이 나타나지 않으므로(T2-2) 보정하면 하락을 부풀린다",
             values=dict(raw=raw, adjusted=adj), census=True, repeat=None, size_ok=abs(adj - raw) >= 0.02,
             signal=abs(adj - raw) >= 0.02, flags=["한 기간"])


def c_season_scope(q):
    c = {r["name"]: r for r in T("constants")}
    return R(f"2분기 ÷ 1분기 (2년 평균): 대리점 취급 제품 {c['SEASON_Q1Q2']['recomputed_value']} (= 코드 SEASON_Q1Q2), 회사 전체 1.0799. "
             "분기 지수는 거의 같음. 계절 지수는 취급 제품 기준으로 정의하되, 장려금 실적 보정에는 쓰지 않는다 (T2-2)", ref=True)


def c_channel_growth(q):
    o = agency_orders()
    el, ne = eligible(), non_eligible()
    num = lambda a: o.get((a, "2026H1", "합"), 0)
    den = lambda a: o.get((a, "2025H1", "합"), 0)
    ve, lo, hi = boot_ratio(el, num, den)
    vn, nlo, nhi = boot_ratio(ne, num, den)
    vall = sum(num(a) for a in eligible(False)) / sum(den(a) for a in eligible(False)) - 1
    d = cp_series({"직거래"}, "order_krw", set(carried()))
    vd = sum(d.get(m, 0) for m in H1_26) / sum(d.get(m.replace("2026", "2025"), 0) for m in H1_26) - 1
    mk = pol()["growth"]["market"]
    ok = hi < 0
    return R(f"같은 반기 전년비 (2026H1 ÷ 2025H1, 묶음 합계, 취급 제품 주문): 직거래 {pct(vd)} (전수), 대상 {pct(vall)} "
             f"(G-01 빼면 {pct(ve)}, 다시 뽑기 {J()['ci']:.0%} 범위 {pct(lo)} ~ {pct(hi)}, {len(el)}곳), 비대상 {pct(vn)} "
             f"(범위 {pct(nlo)} ~ {pct(nhi)}, {len(ne)}곳). 시장(외부 제품군 × 대리점 구성) {pct(mk, 2)}/년. "
             f"보조: 대리점 장려금 실적 6개월 추세 {pct(pol()['growth']['channel'])}/년 (경영진 화면과 같은 정의)",
             values=dict(direct=vd, eligible=vall, eligible_ex_g01=ve, ci=(lo, hi), non=vn, market=mk),
             test=dict(설명=f"대상(G-01 제외) 범위 {pct(lo)} ~ {pct(hi)} {'— 0 아래' if ok else '— 0을 넘나듦'}", 통과=ok),
             repeat=False, signal=ok and ve - mk <= J()["market_gap"], flags=["주문 표본", "한 기간"],
             causes=["시장 구성(T5-3)", "주력 제품 차이(T8-2)"])


def c_channel_price(q):
    up = defaultdict(dict)
    for r in T("channel_product_month"):
        if r["order_unit_price"] not in ("", "0", "0.0") and r["channel"] in ("직거래", "대리점_대상", "대리점_비대상"):
            up[(r["product_id"], r["channel"])][r["ym"]] = f(r["order_unit_price"])
    parts, oks, gaps = [], [], {}
    for p in carried():
        for ch in ("대리점_대상", "대리점_비대상"):
            ms = sorted(set(up[(p, ch)]) & set(up[(p, "직거래")]))
            if not ms:
                continue
            k = sum(up[(p, ch)][m] < up[(p, "직거래")][m] for m in ms)
            g = st.median(up[(p, ch)][m] / up[(p, "직거래")][m] - 1 for m in ms)
            sp = sign_p(k, len(ms))
            gaps[(p, ch)] = dict(k=k, n=len(ms), gap=g, p=sp)
            parts.append(f"{p} {ch.replace('대리점_', '')} 싼 달 {k}/{len(ms)} (차 중앙 {pct(g)}, 우연 {sp:.4f})")
            if ch == "대리점_대상":
                oks.append(sp <= J()["p_max"] and k / len(ms) >= J()["sign_min_share"])
    big = all(abs(v["gap"]) >= J()["price_gap_min"] for (p, ch), v in gaps.items() if ch == "대리점_대상")
    return R("주문 단가가 직거래보다 낮은 달: " + " / ".join(parts), values={f"{p}|{c}": v for (p, c), v in gaps.items()},
             test=dict(설명="대상 대리점: 세 제품 모두 부호 검정 통과" if all(oks) else "일부 제품 통과 못 함", 통과=all(oks)),
             repeat=True, size_ok=big, signal=all(oks) and big, causes=["대리점 공급 가격 할인 (장려금과 별도)"])


def _pt(a: list[str], b: list[str], val, label_a: str, label_b: str) -> tuple[str, float, float, int, int]:
    xa = [v for v in (val(x) for x in a) if v is not None]
    xb = [v for v in (val(x) for x in b) if v is not None]
    d, p = perm_median(xa, xb)
    return (f"{label_a} {len(xa)}곳 중앙 {pct(st.median(xa))} vs {label_b} {len(xb)}곳 {pct(st.median(xb))}, 차 {pct(d)}p, 우연 확률 {p:.2f}",
            d, p, len(xa), len(xb))


def c_eligible_vs_non(q):
    y = lambda a: yoy(a, "2026H1", "2025H1")
    t, d, p, na, nb = _pt(eligible(), non_eligible(), y, "대상(G-01 제외)", "비대상(주문 있는 곳)")
    small = min(na, nb) < J()["small_group"]
    return R(f"대리점별 주문 전년비: {t}. 대리점별 값은 크게 흩어짐(R13) → 묶음 합계(T3-1)·장려율 높은/낮은 절반(T4-6)과 함께 본다",
             values=dict(diff=d, p=p), test=dict(설명=f"우연 확률 {p:.2f}", 통과=p <= J()["p_max"]),
             repeat=False, signal=d > 0, flags=(["곳 수 10 미만"] if small else []) + ["주문 표본"])


def _overdue_compare(A: list[str], B: list[str], la: str, lb: str, amt_a: float, amt_b: float):
    ratio, _, _ = overdue_ratio_by_party()
    xa, xb = [ratio[k] for k in A if k in ratio], [ratio[k] for k in B if k in ratio]
    d, p = perm_median(xa, xb)
    amt_x = amt_a / amt_b if amt_b else None
    txt = (f"30일 초과 잔액 ÷ 청구액 — 금액 합계: {la} {pct(amt_a, sign=False)} vs {lb} {pct(amt_b, sign=False)}"
           + (f" ({amt_x:.1f}배)" if amt_x else "") + f" / 곳별 중앙: {la} {len(xa)}곳 {pct(st.median(xa), sign=False)} vs {lb} {len(xb)}곳 "
           f"{pct(st.median(xb), sign=False)}, 우연 확률 {p:.2f}. 금액과 곳 수의 결론이 다르면 낮은 등급(R14)")
    return txt, d, p, amt_x, len(xa), len(xb)


def _amount_ratio(keys: list[str]) -> float:
    _, m, _ = overdue_ratio_by_party()
    a = sum(m["amt"][k] for k in keys if k in m["amt"])
    return sum(m["od"][k] for k in keys if k in m["od"]) / a if a else 0


def c_overdue_eligible(q):
    _, _, ty = overdue_ratio_by_party()
    A = [k for k, t in ty.items() if t == "대리점_대상"]
    B = [k for k, t in ty.items() if t == "대리점_비대상"]
    txt, d, p, x, na, nb = _overdue_compare(A, B, "대상", "비대상", _amount_ratio(A), _amount_ratio(B))
    return R(txt, values=dict(diff=d, p=p, amount_x=x), test=dict(설명=f"곳별 우연 확률 {p:.2f}", 통과=p <= J()["p_max"]),
             repeat=False, signal=(x or 0) >= J()["overdue_ratio_x"], flags=["한 기간"] + (["곳 수 10 미만"] if min(na, nb) < J()["small_group"] else []))


def c_direct_customer(q):
    return bridge("A3-3")


def c_overdue_channel(q):
    _, _, ty = overdue_ratio_by_party()
    A = [k for k, t in ty.items() if t.startswith("대리점")]
    B = [k for k, t in ty.items() if t == "직거래"]
    txt, d, p, x, na, nb = _overdue_compare(A, B, "대리점", "직거래", _amount_ratio(A), _amount_ratio(B))
    return R(txt, values=dict(diff=d, p=p, amount_x=x), test=dict(설명=f"곳별 우연 확률 {p:.2f}", 통과=p <= J()["p_max"]),
             repeat=False, signal=(x or 0) >= J()["overdue_ratio_x"], flags=["한 기간", "금액 기준만"] if p > J()["p_max"] else ["한 기간"],
             alt=["소수 큰 잔액"])


def c_rate_response(q):
    ex = set(g01())
    by = defaultdict(dict)
    for r in T("agency_month"):
        if r["rebate_eligible"] == "True" and r["agency_id"] not in ex and r["ym"] in H1_26:
            by[r["agency_id"]][r["ym"]] = (f(r["rebate_rate"]), f(r["sales_performance_krw"]))
    xs, ys, rates = [], [], []
    for a, m in by.items():
        for m0, m1 in zip(H1_26, H1_26[1:]):
            if m0 in m and m1 in m and m[m0][0] is not None and m[m0][1]:
                xs.append(m[m0][0])
                ys.append(m[m1][1] / m[m0][1] - 1)
                rates.append(m[m0][0])
    r = st.correlation(xs, ys)
    lo, hi = corr_ci(r, len(xs))
    q1, q3 = st.quantiles(rates, n=4)[0], st.quantiles(rates, n=4)[2]
    span = max(rates) - min(rates)
    nul = -J()["null_band"] < lo and hi < J()["null_band"]
    flags = ["한 기간"] + (["장려율 폭 좁음"] if span < J()["rate_span_narrow"] else [])
    return R(f"장려율(그달)과 다음 달 실적 증감의 상관 {r:+.3f} ({len(xs)}쌍, G-01 제외), {J()['ci']:.0%} 범위 {lo:+.2f} ~ {hi:+.2f} "
             f"→ {'효과 없음 (범위가 ±' + str(J()['null_band']) + ' 안)' if nul else '판단 어려움'}. 장려율 폭 {pct(min(rates), 2, False)} ~ {pct(max(rates), 2, False)} "
             f"(중간 50% {pct(q1, 2, False)} ~ {pct(q3, 2, False)})",
             values=dict(r=r, ci=(lo, hi), n=len(xs), span=span),
             test=dict(설명=f"효과 없음 시험: 범위 {lo:+.2f} ~ {hi:+.2f}", 통과=nul), repeat=None, signal=False if nul else None,
             flags=flags, alt=["'효과 없음'은 관측된 장려율 범위 안에서만 — 크게 올렸을 때는 모름"])


def c_rate_spread(q):
    pr = profile()
    allr = {a: f(pr[a]["rebate_rate_2026H1"]) for a in eligible(False) if f(pr[a]["rebate_rate_2026H1"]) is not None}
    out = []
    for a, v in allr.items():
        rest = [x for k, x in allr.items() if k != a]
        z = (v - st.mean(rest)) / st.stdev(rest)
        if abs(z) >= J()["outlier_z"]:
            out.append((a, v, z))
    ex = [v for a, v in allr.items() if a not in g01()]
    return R(f"반기 장려율: G-01 제외 {len(ex)}곳 중앙 {pct(st.median(ex), 2, False)} (범위 {pct(min(ex), 2, False)} ~ {pct(max(ex), 2, False)}), "
             f"G-01 넣으면 나머지와 크게 다른 곳(하나 빼기 |z| ≥ {J()['outlier_z']}) {len(out)}곳: "
             + ", ".join(f"{a} {pct(v, 2, False)}" for a, v, z in sorted(out, key=lambda x: -x[1]))
             + ". 규모와도 무관(T4-3) → 정해진 식 없이 재량 지급. (관련자 판정은 통제 쪽)",
             values=dict(outliers=[a for a, _, _ in out], median=st.median(ex)), census=True, repeat=False, signal=bool(out))


def c_size_rate(q):
    pr = profile()
    el = [a for a in eligible() if f(pr[a]["rebate_rate_2026H1"]) is not None]
    s = [f(pr[a]["sales_2026H1_krw"]) for a in el]
    r = [f(pr[a]["rebate_rate_2026H1"]) for a in el]
    rho = spearman(s, r)
    lo, hi = corr_ci(rho, len(el))
    tiers = defaultdict(list)
    for a in el:
        tiers[pr[a]["size_tier"]].append(f(pr[a]["rebate_rate_2026H1"]))
    nul = -J()["null_band"] < lo and hi < J()["null_band"]
    return R(f"규모(반기 실적)와 장려율 순위 상관 {rho:+.2f} ({len(el)}곳, {J()['ci']:.0%} 범위 {lo:+.2f} ~ {hi:+.2f}). 규모 구간 장려율 중앙: "
             + ", ".join(f"{t} {pct(st.median(v), 2, False)}" for t, v in sorted(tiers.items()))
             + (" → 관계 없음" if nul else " → 곳 수가 적어 '관계 없음'까지는 확정 못 함"),
             values=dict(rho=rho, ci=(lo, hi)), test=dict(설명=f"관계 없음 시험: 범위 {lo:+.2f} ~ {hi:+.2f}", 통과=nul), repeat=False,
             signal=False if nul else None)


def c_concentration(q):
    pr = profile()
    """장려금 몰림. 장려금은 실적에 비례하므로 '고르게(곳 수 비율)'뿐 아니라 같은 곳들의 실적 비중과도 견준다 —
    장려금 몫이 실적 몫보다 크면 장려율 차이 때문에 더 몰린 것."""
    d = policy._d(None)
    ids = [a for a in eligible(False) if a in d["R"]]
    top = sorted(ids, key=lambda a: -d["R"][a])
    tr, ts = sum(d["R"][a] for a in ids), sum(d["S"][a] for a in ids)
    sh = lambda xs, k, t: sum(d[k][a] for a in xs) / t
    s5, s10 = sh(top[:5], "R", tr), sh(top[:10], "R", tr)
    p5, p10 = sh(top[:5], "S", ts), sh(top[:10], "S", ts)
    e5, e10 = 5 / len(ids), 10 / len(ids)
    g1 = [a for a in g01() if a in d["R"]]
    gr, gs = sh(g1, "R", tr), sh(g1, "S", ts)
    return R(f"장려금 {len(ids)}곳 중 상위 5곳 {pct(s5, sign=False)}, 상위 10곳 {pct(s10, sign=False)} (곳 수 비율이면 {pct(e5, sign=False)}·{pct(e10, sign=False)}; "
             f"같은 곳들의 실적 비중 {pct(p5, sign=False)}·{pct(p10, sign=False)}). G-01 {len(g1)}곳은 실적 {pct(gs, sign=False)}에 장려금 {pct(gr, sign=False)}",
             values=dict(top5=s5, top10=s10, perf5=p5, perf10=p10, even5=e5, even10=e10, g01_rebate=gr, g01_perf=gs, n=len(ids)),
             census=True, repeat=False, signal=s5 / e5 >= J()["concentration_x"])


def c_rate_halves(q):
    pr = profile()
    el = sorted((a for a in eligible() if f(pr[a]["rebate_rate_2026H1"]) is not None), key=lambda a: f(pr[a]["rebate_rate_2026H1"]))
    h = len(el) // 2
    lo, hi = el[:h], el[-h:]
    y = lambda a: yoy(a, "2026H1", "2025H1")
    t, d, p, na, nb = _pt(hi, lo, y, "장려율 높은 절반", "낮은 절반")
    span = f(pr[el[-1]]["rebate_rate_2026H1"]) - f(pr[el[0]]["rebate_rate_2026H1"])
    return R(f"주문 전년비: {t}. 장려율 폭 {pct(span, 2, False)}p",
             values=dict(diff=d, p=p, span=span), test=dict(설명=f"우연 확률 {p:.2f}", 통과=p <= J()["p_max"]), repeat=False,
             signal=d > 0, flags=["주문 표본"] + (["장려율 폭 좁음"] if span < J()["rate_span_narrow"] else []))


def c_carried_products(q):
    pr = {r["product_id"]: r for r in T("product")}
    m = {p: f(pr[p]["ext_category_growth_pct"]) / 100 for p in carried()}
    txt = " / ".join(f"{p} {pr[p]['product_name']}: 외부 시장 {pct(m[p], 0)}, 이익률 {pct(f(pr[p]['gpm_2024H1']), sign=False)} → "
                     f"{pct(f(pr[p]['gpm_2026H1']), sign=False)}, 대리점 주문 비중 {pct(f(pr[p]['agency_order_share']), 0, False)}" for p in carried())
    gap = max(m.values()) - min(m.values())
    return R(txt, values=dict(market=m), census=True, repeat=None, signal=gap >= 0.02, flags=["외부 참고"])


def c_product_vs_market(q):
    pr = {r["product_id"]: r for r in T("product")}
    el, parts, oks = eligible(), [], []
    o = agency_orders()
    for p in carried():
        v, lo, hi = boot_ratio(el, lambda a: o.get((a, "2026H1", p), 0), lambda a: o.get((a, "2025H1", p), 0))
        mk = f(pr[p]["ext_category_growth_pct"]) / 100
        ok = hi < mk or lo > mk
        oks.append(ok)
        parts.append(f"{p} {pct(v)} (범위 {pct(lo)} ~ {pct(hi)}) vs 시장 {pct(mk, 0)} → {'차이 확실' if ok else '범위 안 — 확정 못 함'}")
    return R("대상 대리점(G-01 제외) 제품별 주문 같은 반기 전년비: " + " / ".join(parts), test=dict(설명=f"{sum(oks)}개 제품 확실", 통과=any(oks)),
             repeat=False, signal=any(oks), flags=["주문 표본", "한 기간"])


def c_mix_effect(q):
    g = pol()["growth"]
    return R(f"외부 제품군 시장 성장: 대리점 주문 구성 가중 {pct(g['market'], 2)}/년 vs 회사 매출 구성 가중 {pct(g['market_company_mix'], 2)}/년 "
             f"→ 구성 효과 {pct(g['mix_effect'], 2)}p. 장려금으로는 못 푸는 부분(제품 구성 문제). 회사 같은 제품 손익 매출 {pct(g['company_same_products'])}",
             values=dict(mix=g["mix_effect"]), census=True, repeat=None, size_ok=abs(g["mix_effect"]) >= 0.01,
             signal=g["mix_effect"] <= -0.01, flags=["외부 참고"], sources=["정책 계산 함수"])


def c_product_gpm(q):
    g = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    for r in T("channel_product_month"):
        if r["channel"] == "회사_손익":
            x = g[r["product_id"]][half(r["ym"])]
            x[0] += f(r["gross_profit_krw"]) or 0
            x[1] += f(r["revenue_krw"]) or 0
    parts = []
    for p in integrated.PRODUCTS:
        hs = sorted(g[p])
        v = [g[p][h][0] / g[p][h][1] for h in hs]
        sl = st.linear_regression(range(len(v)), v).slope
        parts.append(f"{p}{'*' if p in carried() else ''} {pct(v[-1], sign=False)} ({pct(sl, 2)}p/반기)")
    return R("2026H1 제품별 매출총이익률 (반기 추세): " + ", ".join(parts) + " (* 대리점 취급)", ref=True)


def c_capacity_quality(q):
    pr = {r["product_id"]: r for r in T("product")}
    parts, hi = [], []
    for p in carried():
        u = f(pr[p]["utilization_pct"]) / 100
        c = int(f(pr[p]["confirmed_claims_12m"]) or 0)
        parts.append(f"{p} 가동률 {pct(u, 0, False)}, 확정 클레임 12개월 {c}건")
        if u >= J()["capacity_high"] or c >= J()["claims_many"]:
            hi.append(p)
    return R(" / ".join(parts), census=True, repeat=None, signal=bool(hi), values=dict(constrained=hi))


def c_uncarried(q):
    pr = {r["product_id"]: r for r in T("product")}
    mmax = max(f(pr[p]["ext_category_growth_pct"]) for p in carried())
    opp = []
    for p, r in pr.items():
        if p in carried():
            continue
        m = f(r["ext_category_growth_pct"])
        u, c = f(r["utilization_pct"]) / 100, int(f(r["confirmed_claims_12m"]) or 0)
        opp.append((p, r["product_name"], m, f(r["gpm_2026H1"]), u, c))
    good = [x for x in opp if x[2] >= mmax + 5]
    txt = " / ".join(f"{p} {n}: 외부 시장 {m:+.0f}%, 이익률 {pct(g, sign=False)}, 가동률 {pct(u, 0, False)}, 확정 클레임 12개월 {c}건" for p, n, m, g, u, c in opp)
    cons = [p for p, n, m, g, u, c in good if u >= J()["capacity_high"] or c >= J()["claims_many"]]
    return R(txt + f". 취급 제품 최고 시장 {mmax:+.0f}%보다 5%p 넘게 빠른 미취급: {', '.join(p for p, *_ in good) or '없음'}"
             + (f" — 단 {', '.join(cons)}는 생산·품질 제약" if cons else ""),
             census=True, repeat=None, signal=bool(good), alt=["생산·품질 제약"] if cons else [], flags=["외부 참고"])


def c_dso_vs_industry(q):
    d = J()["dso_industry_days"]
    tot, over, wd = defaultdict(float), defaultdict(float), defaultdict(float)
    for r in T("ar_item"):
        g = "대리점" if r["party_type"].startswith("대리점") else "직거래"
        o = f(r["outstanding_krw"]) or 0
        tot[g] += o
        wd[g] += o * (f(r["days_since_invoice"]) or 0)
        if (f(r["days_since_invoice"]) or 0) > d:
            over[g] += o
    s = {g: over[g] / tot[g] for g in tot if tot[g]}
    return R(f"미회수 잔액 중 청구 후 업계 평균 회수 기간 {d}일을 넘긴 비중: 대리점 {pct(s['대리점'], sign=False)} (잔액 {won(tot['대리점'])}, "
             f"가중 평균 {wd['대리점'] / tot['대리점']:.0f}일) vs 직거래 {pct(s['직거래'], sign=False)} ({wd['직거래'] / tot['직거래']:.0f}일)",
             values=s, census=True, repeat=False, signal=s["대리점"] >= J()["overdue_ratio_x"] * s["직거래"], flags=["외부 참고", "금액 기준만"])


def c_overdue_size(q):
    pr = profile()
    el = eligible()
    top = [a for a in el if pr[a]["size_tier"] == "상위"]
    low = [a for a in el if pr[a]["size_tier"] == "하위"]
    txt, d, p, x, na, nb = _overdue_compare(top, low, "규모 상위", "하위", _amount_ratio(top), _amount_ratio(low))
    return R(txt, values=dict(diff=d, p=p, amount_x=x), test=dict(설명=f"곳별 우연 확률 {p:.2f}", 통과=p <= J()["p_max"]),
             repeat=False, signal=(x or 0) >= 1.5, flags=["한 기간"], alt=["소수 큰 잔액"])


def c_fixed_vs_linked(q):
    b = pol()["burden"]
    c = {r["name"]: r for r in T("constants")}
    return R(f"{b['outlook_half']} 전망 기준 회사에 남는 몫: 정률 유지 {pct(b['fixed_company_margin_outlook'], 2, False)} vs 이익 연동 "
             f"{pct(b['linked_company_margin_outlook'], 2, False)}. 이익 연동은 정책 몫 {c['SHARE']['coded_value']} — "
             "'2024H1에도 장려율이 지금과 같았다'는 가정 위의 값",
             values=dict(fixed=b["fixed_company_margin_outlook"], linked=b["linked_company_margin_outlook"]), census=True, repeat=False,
             signal=b["linked_company_margin_outlook"] > b["fixed_company_margin_outlook"], flags=["추정", "전망", "정책 가정"],
             sources=["정책 계산 함수"])


def c_baseline_options(q):
    g = pol()["growth"]
    return R(f"성장 가산의 기준선 후보: 외부 제품군 시장(대리점 구성) {pct(g['market'], 2)}/년 — 외부 자료, 대리점 통제 밖 변화만 걸러 냄 / "
             f"직거래 같은 제품 주문 전년비(T3-1) — 같은 회사 안 비교지만 큰 고객 변동이 섞임(T3-5) / 계절 보정 — 장려금 실적에 계절이 나타나지 않아 쓰지 않음(T2-2·T2-4)",
             ref=True)


def c_channel_overview(q):
    o = agency_orders()
    hs = ("2024H2", "2025H1", "2025H2", "2026H1")
    """채널 전체 2년 흐름 (3차 블라인드: 판에 결과가 '—' → 숫자를 값으로 남김).
    대리점 전체(대상+G-01+비대상) 주문 반기 합계, 2년(2024H2→2026H1) 변화와 연 환산, 장려금 실적 6개월 추세."""
    el, allag = eligible(False), eligible(False) + non_eligible()
    tot = {h: sum(o.get((a, h, "합"), 0) for a in el) for h in hs}
    tall = {h: sum(o.get((a, h, "합"), 0) for a in allag) for h in hs}
    chg = tall[hs[-1]] / tall[hs[0]] - 1
    ann = (1 + chg) ** (1 / 1.5) - 1                                   # 2024H2 → 2026H1 = 1.5년
    perf = agency_perf_month()
    g = pol()["growth"]
    return R(f"대리점 전체({len(allag)}곳) 주문(반기): " + " → ".join(f"{h} {tall[h] / 1e8:.2f}억" for h in hs)
             + f" — {hs[0]}→{hs[-1]} {pct(chg)} (연 환산 {pct(ann)}). 그중 대상(G-01 포함) " + " → ".join(f"{tot[h] / 1e8:.2f}억" for h in hs)
             + f" / 장려금 실적 2026년 월 {perf[0] / 1e8:.2f}억 → {perf[-1] / 1e8:.2f}억 원 (6개월 추세 {pct(g['channel'])}/년, "
             f"G-01 빼면 {pct(g['channel_ex_g01'])}). 주문은 실적의 약 1/4 표본",
             values=dict(orders_all={h: tall[h] for h in hs}, orders_eligible={h: tot[h] for h in hs}, change=chg, annual=ann,
                         perf_trend=g["channel"], perf_trend_ex_g01=g["channel_ex_g01"]), census=True, ref=True)


def c_main_product(q):
    pr = profile()
    el = eligible()
    mk = {r["product_id"]: f(r["ext_category_growth_pct"]) for r in T("product")}
    groups = defaultdict(list)
    for a in el:
        groups[pr[a]["main_product"]].append(a)
    top = max(groups, key=lambda p: mk.get(p, -99))
    rest = [a for a in el if pr[a]["main_product"] != top]
    t1, d1, p1, na, nb = _pt(groups[top], rest, lambda a: yoy(a, "2026H1", "2025H1"), f"{top} 주력", "나머지")
    t0, d0, p0, *_ = _pt(groups[top], rest, lambda a: yoy(a, "2025H2", "2024H2"), f"{top} 주력", "나머지")
    meds = " / ".join(f"{p} 주력 {len(v)}곳 중앙 {pct(st.median([y for y in (yoy(a, '2026H1', '2025H1') for a in v) if y is not None]))} (시장 {mk[p]:+.0f}%)"
                      for p, v in sorted(groups.items()))
    rep = p0 <= J()["p_max"] and (d0 > 0) == (d1 > 0)
    return R(f"주문 전년비 (2026H1): {meds}. 시험 — 2026H1: {t1} / 2025H2: {t0}",
             values=dict(d=d1, p=p1, d_prev=d0, p_prev=p0), test=dict(설명=f"2026H1 우연 확률 {p1:.2f}", 통과=p1 <= J()["p_max"]),
             repeat=rep, signal=p1 <= J()["p_max"] and d1 > 0, flags=["주문 표본"],
             causes=[f"{top} 시장이 가장 빠름 (외부 {mk[top]:+.0f}%)"], alt=[] if rep else ["앞 반기에서는 같은 결과가 확실하지 않음"])


def c_size_growth(q):
    pr = profile()
    el = eligible()
    low = [a for a in el if pr[a]["size_tier"] == "하위"]
    rest = [a for a in el if pr[a]["size_tier"] != "하위"]
    t, d, p, *_ = _pt(low, rest, lambda a: yoy(a, "2026H1", "2025H1"), "규모 하위", "나머지")
    return R(f"주문 전년비: {t}", values=dict(d=d, p=p), test=dict(설명=f"우연 확률 {p:.2f}", 통과=p <= J()["p_max"]), repeat=False,
             signal=p <= J()["p_max"], flags=["주문 표본"])


def c_tenure_growth(q):
    pr = profile()
    el = eligible()
    new = [a for a in el if (f(pr[a]["tenure_years"]) or 99) < 3]
    old = [a for a in el if (f(pr[a]["tenure_years"]) or 0) >= 3]
    if len(new) < 2:
        return R(f"거래 3년 미만 {len(new)}곳 — 비교 불가", no_data=True, flags=["곳 수 10 미만"])
    t, d, p, *_ = _pt(new, old, lambda a: yoy(a, "2026H1", "2025H1"), "거래 3년 미만", "3년 이상")
    return R(f"주문 전년비: {t}", values=dict(d=d, p=p), test=dict(설명=f"우연 확률 {p:.2f}", 통과=p <= J()["p_max"]), repeat=False,
             signal=p <= J()["p_max"], flags=["주문 표본"] + (["곳 수 10 미만"] if len(new) < J()["small_group"] else []))


def c_agency_types(q):
    pr = profile()
    c = defaultdict(int)
    for a in eligible():
        c[(pr[a]["main_product"], pr[a]["size_tier"])] += 1
    mx = max(c.values())
    ok = mx >= J()["small_group"]
    return R("주력 제품 × 규모 칸별 곳 수: " + ", ".join(f"{p}·{t} {n}" for (p, t), n in sorted(c.items()))
             + (f" → 10곳 넘는 칸 없음(최대 {mx}) — 두 축을 겹친 유형 결론은 못 냄, 한 축씩만 (T8-2)" if not ok else ""),
             no_data=not ok, flags=["곳 수 10 미만"] if not ok else [])


# ---------------------------------------------------------------- 이전 엔진에서 빌린 값

def bridge(code: str, judge: Optional[dict] = None) -> dict:
    from . import diag_engine as de
    ids = {q["code"]: q["id"] for q in de.config()["questions"]}
    a = de.answer(ids[code])
    if a.get("상태") == "자료 없음":
        return R(a["답"], no_data=True, sources=[f"이전 엔진 {code}"])
    jd = judge or {}
    return R(a["답"], values=a.get("값") or {}, census=jd.get("census", False), repeat=jd.get("repeat"), signal=jd.get("signal"),
             flags=jd.get("flags", []), test=None if jd.get("census", True) else dict(설명="곳 수가 적어 확실성 시험 못 함", 통과=False),
             ref=judge is None, sources=[f"이전 엔진 {code} (통합표 밖 원본)"])


CALCS = {name[2:]: fn for name, fn in globals().items() if name.startswith("c_") and callable(fn)}


# ---------------------------------------------------------------- 판정 (진단표 §1~§3)

def strength(flags: list[str]) -> tuple[str, list[str]]:
    s = config()["strength"]
    weak = [x for x in flags if x in s["약함"]]
    mid = [x for x in flags if x in s["보통"]]
    return ("약함", weak) if weak else (("보통", mid) if mid else ("강함", []))


def grade(r: dict) -> str:
    if r["ref"]:
        return "참고"
    if r["no_data"]:
        return "현업 질문"
    sure = r["census"] or bool(r["test"] and r["test"]["통과"])
    if not sure:
        return "판단 보류"
    if r["size_ok"] is not False and r["repeat"] is not False and not r["alt"]:
        return "확정"
    return "가설"


def direction(q: dict, g: str, s: str, signal) -> str:
    if g in ("참고",):
        return "—"
    if g in ("판단 보류", "현업 질문") or signal is None:
        return "판단 보류"
    d = q.get("dir", {}).get("신호" if signal else "신호 없음", "판단 보류")
    if g == "가설":
        d = "검토: " + d
    if s == "약함":
        d += " (자료 보완 후)"
    return d


def qual_context(q: dict) -> list[dict]:
    tp = set(q.get("topics", []))
    prods = set(carried()) if q["scope"].startswith("취급") else set(integrated.PRODUCTS)
    out = []
    for d in T("qual_docs"):
        dt = set(d["topics"].split("·")) if d["topics"] else set()
        dp = set(d["related_products"].split("·")) if d["related_products"] else set()
        if tp & dt and (not dp or dp & prods):
            out.append(dict(문서=d["path"], 종류=d["kind"], 확정=d["certainty"], 요지=d["summary"],
                            쓰임="판단 근거 아님 (미확정 보도)" if d["certainty"] == "미확정 보도" else ("맥락" if d["relevance"] != "참고" else "참고 (주의)")))
    return out


def card(q: dict) -> dict:
    try:
        r = bridge(q["bridge"], judge=q.get("bridge_judge")) if q["calc"] == "bridge" else CALCS[q["calc"]](q)
    except Exception as e:  # 계산 오류는 카드로 남긴다 (조용히 빠지지 않게)
        r = R(f"계산 오류: {type(e).__name__}: {e}", no_data=True)
    fq = config()["field_questions"]
    flags = r["flags"] + (["현업 모름"] if q.get("field") and "현업 모름" not in r["flags"] else [])
    g = grade(r)
    s, why = strength(flags)
    return dict(코드=q["code"], 주제=config()["themes"][q["code"][:2]], 질문=q["q"], 범위=q["scope"], 우선=q["priority"], 통합표=q["tables"],
                현상=r["text"], 원인후보=r["causes"] + r["alt"], 기준항목=q.get("item", []), 방향=direction(q, g, s, r["signal"]),
                등급=g, 근거강도=s, 강도이유=why, 확실성=(r["test"] or {}).get("설명", "전수 집계" if r["census"] else "—"),
                판정상태=f"승인 전 예시값으로 판정 ({config()['judge']['_상태']})",
                현업질문=[dict(질문=fq[k]["질문"], 답=fq[k]["답"], 가정=fq[k]["가정"]) for k in q.get("field", [])],
                맥락=qual_context(q), 값=r["values"], 출처=r["sources"] or ["통합표"])


def run(codes: Optional[list[str]] = None, discover: bool = True) -> dict:
    """질문 카드(T0~T8) + 발견 층(T9, 질문 밖 자동 훑기)."""
    qs = [q for q in config()["questions"] if not codes or q["code"] in codes]
    cards = [card(q) for q in qs]
    found = None
    if discover and not codes:
        from . import diag_discover
        found = diag_discover.discover()
        cards += found["카드"]
    by_item = defaultdict(list)
    for c in cards:
        for it in c["기준항목"]:
            if c["등급"] in ("확정", "가설"):
                by_item[it].append(dict(코드=c["코드"], 방향=c["방향"], 등급=c["등급"], 근거강도=c["근거강도"]))
    return dict(카드=cards, 기준항목별=dict(by_item), 현업질문=config()["field_questions"],
                발견={k: v for k, v in found.items() if k != "카드"} if found else None,
                판정기준=config()["judge"], 등급수={g: sum(c["등급"] == g for c in cards) for g in ("확정", "가설", "판단 보류", "현업 질문", "참고")},
                원칙="AI는 추천, 결정은 권한 있는 사람(M1~M4). 정황은 부정 판단이 아님(M6). 통제 항목 없음.")


def report_md(out: Optional[dict] = None, interp: Optional[dict] = None) -> str:
    """엔진 출력 → 경영진용 결과 문서 (docs/진단에이전트_결과_*.md). interp = diag_interpret.write() 결과."""
    out = out or run()
    L = ["# 진단 에이전트 결과 (엔진 출력, 자동 생성)", "",
         "> `python -m w07.diag_agent --md <파일>`로 다시 만든다. 손으로 고치지 않는다.",
         "> 판정 기준은 모두 **승인 전 예시값**(M1). AI는 추천, 결정은 권한 있는 사람(M1~M4). 정황은 부정 판단이 아님(M6). 통제 항목 없음.",
         "", "등급 수: " + ", ".join(f"{k} {v}" for k, v in out["등급수"].items()), ""]
    if interp:
        L += [f"## AI 해석 ({interp['source']} · 숫자 대조 {interp['check']['numbers']['checked']}개 "
              f"{'통과' if interp['check']['ok'] else '실패'})", "",
              "> 카드만 읽고 쓴 글. 숫자는 카드에 있는 값만, 줄마다 근거 카드 코드. 등급은 바꾸지 않음." +
              (f" {interp['note']}" if interp["note"] else ""), ""]
        for title, lines in interp["sections"]:
            L += [f"**{title}**", ""] + [f"- {x}" for x in lines] + [""]
    L += ["## 기준 항목별 (기준 설계 에이전트 입력 — 확정·가설만)", "", "| 기준 항목 | 질문 · 등급 · 근거 강도 · 방향 |", "|---|---|"]
    for it in config()["items"]:
        xs = out["기준항목별"].get(it, [])
        L.append(f"| {it} | " + (" <br> ".join(f"{x['코드']} {x['등급']}·{x['근거강도']} — {x['방향']}" for x in xs) or "—") + " |")
    L += ["", "## 현업 질문 (답 모름 → 가정으로 진행)", ""]
    for k, v in out["현업질문"].items():
        if not k.startswith("_"):
            L.append(f"- **{v['질문']}** 답: {v['답']}. 가정: {v['가정']}")
    cur = None
    for c in out["카드"]:
        if c["주제"] != cur:
            cur = c["주제"]
            L += ["", f"## {c['코드'][:2]}. {cur}", ""]
            if c["코드"].startswith("T9") and out.get("발견"):
                L += [f"> {out['발견']['설명']} 후보 {out['발견']['후보']}개, 보정 뒤 남음 {out['발견']['보정후남음']}개.", ""]
        L += [f"### {c['코드']} {c['질문']}" + (f" (기존 질문 {c['겹침']}과 겹침)" if c.get("겹침") else ""),
              f"- **등급 {c['등급']} · 근거 강도 {c['근거강도']}**" + (f" ({', '.join(c['강도이유'])})" if c["강도이유"] else "")
              + f" · 범위 {c['범위']} · 우선 {c['우선']}",
              f"- 현상: {c['현상']}",
              f"- 확실성: {c['확실성']}"]
        if c["원인후보"]:
            L.append(f"- 원인 후보: {', '.join(c['원인후보'])}")
        if c["기준항목"]:
            L.append(f"- 기준 항목: {', '.join(c['기준항목'])} → **방향: {c['방향']}**")
        for m in c["맥락"]:
            L.append(f"- 맥락: {m['종류']} ({m['확정']}, {m['쓰임']}) — {m['요지']}")
        L.append(f"- 자료: {', '.join(c['통합표'])} · 출처: {', '.join(c['출처'])}")
    return "\n".join(L) + "\n"


if __name__ == "__main__":  # pragma: no cover
    import sys
    out = run()
    if len(sys.argv) > 2 and sys.argv[1] == "--md":
        from . import diag_interpret
        Path(sys.argv[2]).write_text(report_md(out, diag_interpret.write(out)), encoding="utf-8")
        print("→", sys.argv[2])
    else:
        for c in out["카드"]:
            print(f"[{c['코드']}] {c['등급']} · {c['근거강도']} · {c['방향']}\n    {c['현상'][:300]}")
    print(out["등급수"])
