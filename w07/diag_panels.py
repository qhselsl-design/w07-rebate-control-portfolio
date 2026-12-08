"""진단 에이전트 — 주제별 판 8개 (사용자 12/08: 질문 카드가 아니라 경영진 진단 화면처럼).

판마다: 표(숫자, 읽기에 쓰는 숫자는 모두 표에), 핵심(읽기), 근거(질문 카드 등급·우연 확률), 주의(추정·표본 한계).
질문 카드(T0~T8)는 판 숫자 아래의 검증 근거로만 쓴다. 생산(가동률·클레임) 내용은 넣지 않는다. 대리점 취급 제품(PL-01·04·06)만.

비교 묶음 (사용자 12/08): 장려금 대상(G-01 제외) · G-01 · 비대상 · 직거래.
G-01은 장려율이 나머지와 크게 달라(판 7) 대상 묶음 통계를 흔들기 때문에 따로 보인다. 정황이며 부정 판단 아님, 소명 필요(M6).
대리점별 값은 판 7(대리점별 장려율)에서만 보인다 (사용자 요청).
"""
from __future__ import annotations

import statistics as st
from collections import defaultdict
from typing import Optional

from . import diag_agent as da, policy

HALVES = ("2024H2", "2025H1", "2025H2", "2026H1")
G01_NOTE = "G-01: 정황이며 부정 판단 아님, 소명 필요(M6)"
pct, won = da.pct, da.won


# ---------------------------------------------------------------- 묶음·공통 계산

def groups() -> dict[str, list[str]]:
    """비교 묶음. '대상'은 G-01 제외."""
    return {"대상": da.eligible(), "G-01": list(da.g01()), "비대상": da.non_eligible()}


def _sum_orders(ids: list[str], h: str, p: str = "합") -> float:
    o = da.agency_orders()
    return sum(o.get((a, h, p), 0) for a in ids)


def _direct_orders(h: str) -> float:
    return sum(v for ym, v in da.cp_series({"직거래"}, "order_krw", da.carried()).items() if da.half(ym) == h)


def _yoy(cur: float, prev: float) -> Optional[float]:
    return cur / prev - 1 if prev else None


def _cogs_rate(h: str = "2026H1") -> dict[str, float]:
    c, r = defaultdict(float), defaultdict(float)
    for x in da.T("channel_product_month"):
        if x["channel"] == "회사_손익" and da.half(x["ym"]) == h:
            c[x["product_id"]] += da.f(x["cogs_krw"]) or 0
            r[x["product_id"]] += da.f(x["revenue_krw"]) or 0
    return {p: c[p] / r[p] for p in r if r[p]}


def _gpm_mix(mix: dict[str, float]) -> Optional[float]:
    cr, tot = _cogs_rate(), sum(mix.values())
    return 1 - sum(v / tot * cr[p] for p, v in mix.items()) if tot else None


def _mix_agency(ids: list[str]) -> dict[str, float]:
    return {p: _sum_orders(ids, "2026H1", p) for p in da.carried()}


def _mix_direct() -> dict[str, float]:
    s = defaultdict(float)
    for x in da.T("channel_product_month"):
        if x["channel"] == "직거래" and x["product_id"] in da.carried() and da.half(x["ym"]) == "2026H1":
            s[x["product_id"]] += da.f(x["order_krw"]) or 0
    return dict(s)


def money(ids: list[str]) -> Optional[dict]:
    """장려금 실적이 있는 묶음: 실적·장려금·추정 매출총이익 (정책 계산 함수와 같은 정의 — 대리점별 주문 구성 × 제품 원가율)."""
    d = policy._d(None)
    xs = [a for a in ids if a in d["S"]]
    if not xs:
        return None
    S, R, GP = (sum(d[k][a] for a in xs) for k in ("S", "R", "GP"))
    return dict(S=S, R=R, GP=GP, gpm=GP / S, rate=R / S, after=(GP - R) / S, burden=R / GP, n=len(xs))


def gpm(name: str, ids: Optional[list[str]] = None) -> tuple[float, str]:
    """묶음 매출총이익률 — 실적 있으면 실적 기준(판 3·5·6 같은 값), 없으면 주문 구성 기준."""
    m = money(ids) if ids else None
    if m:
        return m["gpm"], "실적 × 대리점별 제품 원가율"
    return (_gpm_mix(_mix_direct()) if name == "직거래" else _gpm_mix(_mix_agency(ids))), "주문 구성 × 제품 원가율"


def overdue_amount(ids: Optional[list[str]] = None, kind: Optional[str] = None) -> float:
    _, amt, ty = da.overdue_ratio_by_party()
    ks = [k for k in ty if (ids is not None and k in ids) or (kind and ty[k] == kind)]
    return sum(amt["od"][k] for k in ks) / sum(amt["amt"][k] for k in ks)


def overdue_median(ids: list[str]) -> float:
    ratio, _, _ = da.overdue_ratio_by_party()
    return st.median(ratio[a] for a in ids if a in ratio)


def yoy_median(ids: list[str]) -> tuple[Optional[float], int]:
    xs = [x for x in (da.yoy(a, "2026H1", "2025H1") for a in ids) if x is not None]
    return (st.median(xs) if xs else None), len(xs)


def _cards() -> dict:
    return {c["코드"]: c for c in da.run(discover=True)["카드"]}


def _ev(cards: dict, *codes: str) -> list[dict]:
    return [dict(코드=k, 질문=cards[k]["질문"], 등급=cards[k]["등급"], 근거강도=cards[k]["근거강도"], 확실성=cards[k]["확실성"])
            for k in codes if k in cards]


def P(no: int, title: str, ask: str, cols: list[str], rows: list[list], key: list[str], ev: list[dict], warn: list[str],
      table2: Optional[dict] = None, chart=None) -> dict:
    return dict(번호=no, 제목=title, 답하는질문=ask, 표=dict(열=cols, 행=rows), 표2=table2, 핵심=key, 근거=ev, 주의=warn, 그래프=chart)


def _rate_vals() -> dict[str, float]:
    pr = da.profile()
    return {a: da.f(pr[a]["rebate_rate_2026H1"]) for a in pr if da.f(pr[a]["rebate_rate_2026H1"]) is not None}


# ---------------------------------------------------------------- 판 1~8

def p1_profile(cards) -> dict:
    pr, g = da.profile(), groups()
    def col(ids):
        tiers = {t: sum(pr[a]["size_tier"] == t for a in ids) for t in ("상위", "중위", "하위")}
        mains = {p: sum(pr[a]["main_product"] == p for a in ids) for p in da.carried()}
        y1 = [v for v in (sum(da.agency_orders().get((a, h, "합"), 0) for h in ("2025H2", "2026H1")) for a in ids) if v]
        rates = [_rate_vals()[a] for a in ids if a in _rate_vals()]
        return [len(ids), " / ".join(f"{t} {n}" for t, n in tiers.items()) if any(tiers.values()) else "구분 없음",
                " / ".join(f"{p} {n}" for p, n in mains.items()), f"{st.median(da.f(pr[a]['tenure_years']) for a in ids):.1f}년",
                won(st.median(y1)) if y1 else "—", pct(st.median(rates), 2, False) if rates else "지급 없음",
                f"{sum((da.f(pr[a]['ar_over30_ratio']) or 0) > 0 for a in ids)}곳"]
    c = {k: col(v) for k, v in g.items()}
    labels = ["곳 수", "규모(상·중·하)", "주력 제품", "거래 기간 중앙", "최근 1년 주문 중앙", "장려율 중앙(2026H1)", "30일 넘은 연체 있는 곳"]
    return P(1, "대리점 특성", "대리점은 어떤 곳들인가?", ["항목", "대상(G-01 제외)", "G-01", "비대상"],
             [[l] + [c[k][i] for k in g] for i, l in enumerate(labels)],
             [f"대상 {c['대상'][0]}곳 · G-01 {c['G-01'][0]}곳 · 비대상 {c['비대상'][0]}곳. G-01은 3곳 모두 주력 PL-04이고 장려율 중앙 {c['G-01'][5]} (대상 {c['대상'][5]}).",
              f"최근 1년 주문 중앙: 대상 {c['대상'][4]} vs 비대상 {c['비대상'][4]} — 대상이 큰 편이나 여러 조합 보정 뒤 판단 보류 (T9-1)."],
             _ev(cards, "T8-5", "T9-1", "T4-2"),
             ["규모 구분은 대상만 있음", "주력 제품 × 규모로 겹치면 칸마다 10곳 미만 → 유형 결론 못 냄 (T8-5)", G01_NOTE])


def p2_trend(cards) -> dict:
    g = groups()
    series = {"직거래": [_direct_orders(h) for h in HALVES]}
    series.update({("대상(G-01 제외)" if k == "대상" else k): [_sum_orders(v, h) for h in HALVES] for k, v in g.items()})
    rows = [[k] + [won(x) for x in v] + [pct(_yoy(v[3], v[1]))] for k, v in series.items()]
    t31 = cards["T3-1"]["값"]
    rows.append(["시장 (외부 제품군 × 대리점 구성, 연)", "—", "—", "—", "—", pct(t31["market"], 2)])
    perf = da.agency_perf_month()
    yo = {k: _yoy(v[3], v[1]) for k, v in series.items()}
    return P(2, "매출 추이", "채널별로 주문·실적이 어떻게 움직였나? 시장보다 빠른가?",
             ["묶음 (취급 제품 주문)"] + list(HALVES) + ["전년비 2026H1"], rows,
             [f"2026H1 같은 반기 전년비: 직거래 {pct(yo['직거래'])}, 대상 {pct(yo['대상(G-01 제외)'])}, G-01 {pct(yo['G-01'])}, 비대상 {pct(yo['비대상'])} "
              f"vs 시장 {pct(t31['market'], 2)}/년 — 시장보다 느린 묶음: {', '.join(k for k, v in yo.items() if v is not None and v < t31['market'])}"
              + (f"; 빠른 묶음: {', '.join(k for k, v in yo.items() if v is not None and v >= t31['market'])} (3곳뿐이라 시험 못 함)" if any(v is not None and v >= t31['market'] for v in yo.values()) else "") + ".",
              f"대상만 다시 뽑으면 범위 {pct(t31['ci'][0])} ~ {pct(t31['ci'][1])} → 0을 넘나들어 대상이 줄었다고 단정 못 함 (T3-1).",
              f"대리점 장려금 실적(G-01 포함) 2026년 1~6월 {won(perf[0])} → {won(perf[-1])}: 6개월 동안 흔들림이 작음 — 해마다 되풀이되는지는 자료가 6개월뿐이라 모름 (T2-2)."],
             _ev(cards, "T3-1", "T8-1", "T2-2"),
             ["주문은 실적의 약 1/4 표본 (현업 답 모름 → 흐름 대표로 가정)", "장려금 실적은 2026H1 6개월만 있음",
              "직거래 주문은 대리점의 수백 배 — 대리점 채널은 회사 전체에서 작음", G01_NOTE],
             table2=dict(열=["월 (2026)"] + [f"{m}월" for m in range(1, 7)], 행=[["대리점 장려금 실적"] + [won(x) for x in perf]]))


def p3_contribution(cards) -> dict:
    g = groups()
    rows = []
    for name, ids in (("대상(G-01 제외)", g["대상"]), ("G-01", g["G-01"]), ("대상 전체(G-01 포함)", g["대상"] + g["G-01"])):
        m = money(ids)
        rows.append([name, won(m["S"]), pct(m["gpm"], 1, False), pct(m["rate"], 2, False), pct(m["after"], 1, False), won(m["GP"] - m["R"]), pct(m["burden"], 1, False)])
    for name, ids in (("비대상", g["비대상"]), ("직거래", None)):
        v, _ = gpm(name, ids)
        rows.append([name, "실적 자료 없음" if ids else "—", pct(v, 1, False), "0.00%" if ids else "—", pct(v, 1, False), "—", "—"])
    a, g1, al = money(g["대상"]), money(g["G-01"]), money(g["대상"] + g["G-01"])
    halves = policy.diagnosis()["burden"]["halves"]
    t2 = dict(열=["반기", "매출총이익률(대상 구성)", "장려금 ÷ 매출총이익 (장려율 고정)", "회사에 남는 몫"],
              행=[[h["half"], pct(h["gpm"], 1, False), pct(h["fixed_rebate_to_gp"], 1, False), pct(h["fixed_company_margin"], 2, False)] for h in halves])
    return P(3, "장려금 지급 후 공헌이익", "장려금을 주고 나면 채널에 이익이 얼마나 남나?",
             ["묶음", "실적(매출) 2026H1", "매출총이익률(추정)", "장려금 ÷ 매출", "장려금 후 이익률", "장려금 후 이익", "장려금 ÷ 매출총이익"], rows,
             [f"대상(G-01 제외): 매출총이익률 {pct(a['gpm'], 1, False)} 중 장려금 {pct(a['rate'], 2, False)} → 남는 이익률 {pct(a['after'], 1, False)} "
              f"(장려금이 매출총이익의 {pct(a['burden'], 1, False)}).",
              f"G-01은 장려금이 매출총이익의 {pct(g1['burden'], 1, False)} — 남는 이익률 {pct(g1['after'], 1, False)}. G-01을 넣으면 전체가 {pct(al['burden'], 1, False)} (경영진 화면 값).",
              f"장려율이 고정이라 매출총이익률이 내리면 부담이 커짐: {pct(halves[0]['fixed_rebate_to_gp'], 1, False)}({halves[0]['half']}) → "
              f"{pct(halves[-1]['fixed_rebate_to_gp'], 1, False)}({halves[-1]['half']}) (T0-2)."],
             _ev(cards, "T0-1", "T0-2", "T7-1"),
             ["공헌이익 = 매출총이익 − 장려금 (채널별 판관비 자료 없음)", "매출총이익률은 추정 (대상·G-01: 실적 × 대리점별 제품 원가율, 비대상·직거래: 주문 구성)",
              "대리점 주문 단가가 직거래보다 약 2% 낮은 점(T3-2)은 회사 제품 원가율에 이미 섞여 있어 따로 빼지 않음", "비대상은 실적 자료가 없어 금액 비교 못 함", G01_NOTE],
             table2=t2)


def p4_direct(cards) -> dict:
    g = groups()
    v32 = cards["T3-2"]["값"]
    gap = lambda ch: " / ".join(f"{p} {pct(v32[f'{p}|{ch}']['gap'])}" for p in da.carried() if f"{p}|{ch}" in v32)
    yo = {k: _yoy(_sum_orders(v, "2026H1"), _sum_orders(v, "2025H1")) for k, v in g.items()}
    yo["직거래"] = _yoy(_direct_orders("2026H1"), _direct_orders("2025H1"))
    gp = {k: gpm(k, v)[0] for k, v in g.items()}
    gp["직거래"] = gpm("직거래")[0]
    od = {k: overdue_amount(ids=v) for k, v in g.items()}
    od["직거래"] = overdue_amount(kind="직거래")
    order = ("대상", "G-01", "비대상", "직거래")
    rows = [["주문 전년비 2026H1 (합계)"] + [pct(yo[k]) for k in order],
            ["주문 단가 (직거래 대비, 월 중앙)", gap("대리점_대상") + " (G-01 포함)", "대상에 포함", gap("대리점_비대상"), "기준"],
            ["매출총이익률 (추정)"] + [pct(gp[k], 1, False) for k in order],
            ["30일 넘은 연체 ÷ 청구액 (금액)"] + [pct(od[k], 1, False) for k in order],
            ["계절 (2~3월 저점)", "6개월 흔들림 작음", "—", "—", "있음 (PL-01 등)"]]
    return P(4, "대리점 vs 직거래", "같은 제품을 파는 채널끼리 무엇이 다른가?", ["항목", "대상(G-01 제외)", "G-01", "비대상", "직거래"], rows,
             ["대상 대리점은 장려금에 더해 주문 단가도 직거래보다 약 2~3% 낮음 → 실제 혜택 = 장려금 + 가격 할인 (T3-2, 확정).",
              f"연체 금액 비율: 대상 {pct(od['대상'], 1, False)}, G-01 {pct(od['G-01'], 1, False)}, 비대상 {pct(od['비대상'], 1, False)} vs 직거래 {pct(od['직거래'], 1, False)} "
              "— 대리점 전체를 곳별로 보면 직거래와 차이가 확실하지 않음 (T3-6, 판단 보류)."],
             _ev(cards, "T3-1", "T3-2", "T3-6", "T2-1", "T2-2"),
             ["단가 비교는 채널 단위 자료라 G-01을 따로 못 뺌", "직거래는 12곳, 큰 고객 영향 확인 필요 (T3-5)", "대리점 주문은 실적 표본", G01_NOTE])


def p5_eligible(cards) -> dict:
    g = groups()
    order = ("대상", "G-01", "비대상")
    ym = {k: yoy_median(v) for k, v in g.items()}
    gp = {k: gpm(k, v)[0] for k, v in g.items()}
    m = {k: money(v) for k, v in g.items()}
    rows = [["곳 수 (주문 있는 곳)"] + [f"{len(g[k])} ({ym[k][1]})" for k in order],
            ["주문 전년비 2026H1 (합계)"] + [pct(_yoy(_sum_orders(g[k], "2026H1"), _sum_orders(g[k], "2025H1"))) for k in order],
            ["주문 전년비 (곳별 중앙)"] + [pct(ym[k][0]) for k in order],
            ["장려율 (장려금 ÷ 실적)"] + [pct(m[k]["rate"], 2, False) if m[k] else "0.00%" for k in order],
            ["매출총이익률 (추정)"] + [pct(gp[k], 1, False) for k in order],
            ["장려금 후 이익률"] + [pct(m[k]["after"] if m[k] else gp[k], 1, False) for k in order],
            ["30일 넘은 연체 ÷ 청구액 (곳별 중앙)"] + [pct(overdue_median(g[k]), 1, False) for k in order]]
    p = cards["T3-3"]["값"]["p"]
    return P(5, "장려금 대상 vs 비대상", "장려금을 받는 곳이 실적·주문·성장·이익에서 다른가? (장려금이 필요한가)",
             ["항목", "대상(G-01 제외)", "G-01", "비대상"], rows,
             [f"주문 전년비 곳별 중앙: 대상 {pct(ym['대상'][0])} vs 비대상 {pct(ym['비대상'][0])} — 차이는 크지만 비대상 {ym['비대상'][1]}곳이라 우연 확률 "
              f"{p:.2f} → 장려금이 주문을 지켜 준다고 말할 수 없음 (T3-3, 판단 보류).",
              f"장려금 후 이익률: 대상 {pct(m['대상']['after'], 1, False)}, G-01 {pct(m['G-01']['after'], 1, False)}, 비대상 {pct(gp['비대상'], 1, False)} (장려금 없음, 추정).",
              f"G-01 연체 비율 곳별 중앙 {pct(overdue_median(g['G-01']), 1, False)} — 대상 {pct(overdue_median(g['대상']), 1, False)}보다 높음 (3곳이라 시험 못 함)."],
             _ev(cards, "T3-3", "T3-4", "T3-1", "T9-1"),
             ["비대상 10곳(주문 있는 곳 7곳), G-01 3곳 → 근거 약함", "비대상은 장려금 실적 자료가 없어 주문만 비교", "선후 모름: 대상이라 큰지, 커서 대상인지", G01_NOTE])


def p6_rate(cards) -> dict:
    pr, rv = da.profile(), _rate_vals()
    el = sorted(da.eligible(), key=lambda a: rv[a])
    n = len(el)
    tiers = {"낮음": el[: n // 3], "중간": el[n // 3: 2 * n // 3], "높음": el[2 * n // 3:], "G-01": list(da.g01())}
    rows, yo = [], {}
    for t, ids in tiers.items():
        rates = [rv[a] for a in ids]
        yo[t], _ = yoy_median(ids)
        q2 = [da.f(pr[a]["q2_over_q1"]) for a in ids if da.f(pr[a]["q2_over_q1"]) is not None]
        m = money(ids)
        rows.append([t, len(ids), f"{pct(min(rates), 2, False)} ~ {pct(max(rates), 2, False)}", won(m["S"]), pct(yo[t]),
                     pct(st.median(q2)), pct(m["burden"], 1, False)])
    xs = lambda ids: [x for x in (da.yoy(a, "2026H1", "2025H1") for a in ids) if x is not None]
    diff, p = da.perm_median(xs(tiers["높음"]), xs(tiers["낮음"]))
    t41, t43 = cards["T4-1"]["값"], cards["T4-3"]
    t2 = dict(열=["시험", "값", "판정"],
              행=[["장려율 높은 구간 − 낮은 구간 (주문 전년비 중앙 차)", f"{pct(diff)} (우연 확률 {p:.2f})", "판단 보류"],
                  ["장려율(그달) ↔ 다음 달 실적 증감 상관", f"{t41['r']:+.3f} ({t41['n']}쌍, 범위 {t41['ci'][0]:+.2f} ~ {t41['ci'][1]:+.2f})", cards["T4-1"]["등급"]],
                  ["실적 규모 ↔ 장려율", t43["확실성"], t43["등급"]]])
    lo, hi = rows[0][2].split(" ~ ")[0], rows[2][2].split(" ~ ")[1]
    return P(6, "지급률별 실적 성장", "장려율이 높은 곳이 더 크는가?",
             ["장려율 구간", "곳 수", "장려율 범위", "실적 2026H1", "주문 전년비 중앙", "실적 2분기÷1분기 중앙", "장려금 ÷ 매출총이익"], rows,
             [f"장려율 높은 구간 vs 낮은 구간 주문 전년비 차 {pct(diff)}, 우연 확률 {p:.2f} → 구간 차이 확실하지 않음.",
              f"달마다 보면 장려율과 다음 달 실적 증감의 상관 {t41['r']:+.3f} → 관측된 범위({lo} ~ {hi}) 안에서는 장려율을 올려도 실적이 늘지 않음 (T4-1, 가설).",
              f"G-01은 장려율이 가장 높지만 주문 전년비 중앙 {pct(yo['G-01'])}, 장려금이 매출총이익의 {rows[3][6]}."],
             _ev(cards, "T4-1", "T4-6", "T4-2", "T4-3"),
             ["구간마다 12~13곳, G-01 3곳", "장려율 폭 좁음 → 크게 올렸을 때는 모름", G01_NOTE], table2=t2)


def p7_rate_by_agency(cards) -> dict:
    """대리점별 장려율 — G-01을 따로 보는 이유를 보이는 판 (사용자 12/08)."""
    pr, rv, d = da.profile(), _rate_vals(), policy._d(None)
    g1 = set(da.g01())
    el = sorted(rv, key=lambda a: -rv[a])
    rest = [rv[a] for a in el if a not in g1]
    mu, sd = st.mean(rest), st.stdev(rest)
    rows = [[a, "G-01" if a in g1 else "대상", pct(rv[a], 2, False), f"{(rv[a] - mu) / sd:+.1f}", won(d["S"].get(a, 0)),
             pct(d["R"][a] / d["GP"][a], 1, False) if d["GP"].get(a) else "—", pr[a]["main_product"], pr[a]["size_tier"] or "—"]
            for a in el]
    g = groups()
    a, gg, al = money(g["대상"]), money(g["G-01"]), money(g["대상"] + g["G-01"])
    med_all, med_ex = st.median(rv[x] for x in el), st.median(rest)
    t2 = dict(열=["통계", "G-01 넣으면", "G-01 빼면"],
              행=[["장려율 중앙", pct(med_all, 2, False), pct(med_ex, 2, False)],
                  ["장려율 범위", f"{pct(min(rv.values()), 2, False)} ~ {pct(max(rv.values()), 2, False)}", f"{pct(min(rest), 2, False)} ~ {pct(max(rest), 2, False)}"],
                  ["장려금 ÷ 매출총이익 (묶음 합계)", pct(al["burden"], 1, False), pct(a["burden"], 1, False)],
                  ["장려금 합계", won(al["R"]), won(a["R"])]])
    zs = [(rv[x] - mu) / sd for x in g1]
    return P(7, "대리점별 장려율 (G-01을 따로 보는 이유)", "대리점마다 장려율이 얼마나 다른가? G-01은 왜 따로 보나?",
             ["대리점", "묶음", "장려율 2026H1", "나머지와 거리(표준편차)", "실적 2026H1", "장려금 ÷ 매출총이익", "주력 제품", "규모"], rows,
             [f"G-01 제외 {len(rest)}곳의 장려율은 {pct(min(rest), 2, False)} ~ {pct(max(rest), 2, False)}로 좁게 몰려 있는데, "
              f"G-01 {len(g1)}곳은 {pct(min(rv[x] for x in g1), 2, False)} ~ {pct(max(rv[x] for x in g1), 2, False)} — 나머지 평균에서 표준편차 {min(zs):.1f}~{max(zs):.1f}배 떨어짐.",
              f"그래서 대상 묶음에 섞으면 평균·범위·상관이 G-01 3곳에 끌려감 → 묶음 통계는 G-01을 빼고, G-01은 따로 보임. "
              f"G-01은 장려금이 매출총이익의 {pct(gg['burden'], 1, False)} (나머지 {pct(a['burden'], 1, False)}).",
              f"G-01을 넣으면 '장려금 ÷ 매출총이익' {pct(al['burden'], 1, False)}, 빼면 {pct(a['burden'], 1, False)} — 경영진 화면은 넣은 값."],
             _ev(cards, "T4-2", "T4-3", "T4-4"),
             ["대리점별 값은 이 판에서만 보임 (사용자 요청)", "장려율은 2026H1 반기 (장려금 ÷ 실적)", G01_NOTE,
              "G-01 판단(관련 여부)은 통제 쪽 업무 — 이 진단은 장려율 숫자만 봄"], table2=t2,
             chart=dict(종류="막대", x=el, 계열={"장려율": [rv[x] for x in el]}, 강조=sorted(g1)))


def p8_product(cards) -> dict:
    v11, v13, mk = cards["T1-1"]["값"], cards["T1-3"]["값"], cards["T5-1"]["값"]["market"]
    names = {r["product_id"]: r for r in da.T("product")}
    rows = []
    for p in da.carried():
        c = v11[p]
        rows.append([p, pct(v13["weights"][p], 0, False), pct(mk[p], 0), f"{pct(c['gpm0'], 1, False)} → {pct(c['gpm1'], 1, False)} ({pct(c['gpm1'] - c['gpm0'], 1)}p)",
                     pct(c["mat_share"], 0, False), names[p].get("material_currency", ""),
                     (pct(c["price"], 1) + "p" if abs(c["price"]) >= 0.0005 else "0.0%p") + (f" (환율 몫 {pct(c['fx_share'], 0, False)})" if "fx_share" in c else ""),
                     pct(c["usage"], 1) + "p", pct(c["other"], 1) + "p"])
    sc = v13["scenarios"]
    s1, s10 = sc.get("0.01") or sc[0.01], sc.get("0.1") or sc[0.1]
    base = cards["T0-1"]["값"]["rebate_to_gp"]
    mix = cards["T5-3"]["값"]["mix"]
    t2 = dict(열=["상황", "대리점 구성 이익률", "장려금 ÷ 매출총이익"],
              행=[["지금 (G-01 포함, 경영진 화면)", "—", pct(base, 1, False)], ["환율 +1%", pct(s1["gpm"], 2, False), pct(s1["burden"], 1, False)],
                  ["환율 +10%", pct(s10["gpm"], 2, False), pct(s10["burden"], 1, False)],
                  ["대리점 구성 시장 성장 − 회사 구성 (연)", pct(mix, 2) + "p", "장려금으로 못 푸는 부분"]])
    p1 = v11["PL-01"]
    return P(8, "취급 제품 구성 · 환율 위험", "대리점이 파는 제품 구성은 어떤가? 어느 제품이 장려금 부담을 키우나?",
             ["제품", "대리점 주문 비중", "외부 시장 성장", "이익률 2024H1 → 2026H1", "주원료 ÷ 원가", "주원료 통화", "주원료 단가 영향", "사용량 영향", "기타 원가 영향"], rows,
             [f"PL-01만 주원료가 달러: 이익률 {pct(p1['gpm0'], 1, False)} → {pct(p1['gpm1'], 1, False)} = 주원료 단가 {pct(p1['price'], 1)}p "
              f"(환율 몫 약 {pct(p1['fx_share'], 0, False)}) + 사용량 {pct(p1['usage'], 1)}p + 기타 {pct(p1['other'], 1)}p.",
              f"환율 +10%면 대리점 구성 이익률 {pct(s10['gpm'], 2, False)}, 장려금 ÷ 매출총이익 {pct(base, 1, False)} → {pct(s10['burden'], 1, False)} "
              "— 장려율이 매출 정률로 고정이라 환율로 오른 원가가 그대로 장려금 부담이 됨.",
              f"대리점 제품 구성의 시장 성장은 회사 구성보다 {pct(mix, 2)}p 느림 → 장려금으로 못 푸는 부분 (T5-3)."],
             _ev(cards, "T1-1", "T1-3", "T5-1", "T5-3", "T5-2"),
             ["원가 기준 시점은 2024H1 (환율 기준월 2024-07, 다른 판은 2024H2부터)", "환율 효과는 '환율이 오른 만큼 주원료 단가가 오른다' 가정",
              "기타 원가 구성은 현업 답 모름", "원가는 생산 투입 기록에서 계산하지만 생산 내용은 다루지 않음"], table2=t2)


PANELS = (p1_profile, p2_trend, p3_contribution, p4_direct, p5_eligible, p6_rate, p7_rate_by_agency, p8_product)


def panels(cards: Optional[dict] = None) -> list[dict]:
    cards = cards or _cards()
    return [fn(cards) for fn in PANELS]


def blind(ps: list[dict]) -> list[dict]:
    """블라인드 테스트용: 엔진의 등급·읽기(핵심)를 지우고 표·주의·시험 수치만 남긴다 (표2의 '판정' 열도 지움)."""
    def strip(t):
        if not t:
            return None
        if "판정" in t["열"]:
            i = t["열"].index("판정")
            return dict(열=[c for j, c in enumerate(t["열"]) if j != i], 행=[[c for j, c in enumerate(r) if j != i] for r in t["행"]])
        return t
    return [dict(번호=p["번호"], 제목=p["제목"], 답하는질문=p["답하는질문"], 표=p["표"], 표2=strip(p["표2"]), 주의=p["주의"],
                 시험=[dict(코드=e["코드"], 질문=e["질문"], 확실성=e["확실성"]) for e in p["근거"]]) for p in ps]


if __name__ == "__main__":  # pragma: no cover
    import json
    import sys
    ps = panels()
    out = blind(ps) if "--blind" in sys.argv else ps
    path = next((a for a in sys.argv[1:] if not a.startswith("--")), None)
    text = json.dumps(out, ensure_ascii=False, indent=1, default=str)
    if path:
        open(path, "w", encoding="utf-8").write(text)
        print("→", path)
    else:
        print(text)
