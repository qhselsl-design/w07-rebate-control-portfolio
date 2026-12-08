"""진단 에이전트 — 주제별 판 8개 (사용자 12/08: 질문 카드가 아니라 경영진 진단 화면처럼).

판마다: 표(숫자, 읽기에 쓰는 숫자는 모두 표에), 핵심(읽기), 근거(질문 카드 등급·우연 확률), 주의(추정·표본 한계).
질문 카드(T0~T8)는 판 숫자 아래의 검증 근거로만 쓴다. 생산(가동률·클레임) 내용은 넣지 않는다. 대리점 취급 제품(PL-01·04·06)만.

비교 묶음 (사용자 12/08): 장려금 대상(G-01 제외) · G-01 · 비대상 · 직거래.
G-01은 장려율이 나머지와 크게 달라(판 7) 대상 묶음 통계를 흔들기 때문에 따로 보인다. 정황이며 부정 판단 아님, 소명 필요(M6).
대리점별 값은 어느 판에도 안 보인다 — 판 7도 비슷한 장려율끼리 묶은 구간으로 비교 (사용자 12/08).
"""
from __future__ import annotations

import statistics as st
from collections import defaultdict
from typing import Optional

from . import diag_agent as da, policy

HALVES = ("2024H2", "2025H1", "2025H2", "2026H1")
G01_NOTE = "G-01: 정황이며 부정 판단 아님, 소명 필요(M6)"


def g01_ref() -> str:
    """판 1~6 공통 한 줄: G-01을 따로 보는 이유 (2차 블라인드: 판 7을 먼저 안 읽으면 이유를 모름)."""
    rv = _rate_vals()
    g1 = set(da.g01())
    rest = [v for a, v in rv.items() if a not in g1]
    mu, sd = st.mean(rest), st.stdev(rest)
    z = sorted((rv[a] - mu) / sd for a in g1)
    return (f"G-01(3곳)을 따로 보는 이유: 장려율이 나머지 {len(rest)}곳 평균에서 표준편차 {z[0]:.0f}~{z[-1]:.0f}개만큼 떨어져 있어 묶음 통계를 흔듦 (판 7). "
            "묶음은 경영진 화면 표시 그대로. 정황이며 부정 판단 아님, 소명 필요(M6)")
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


def shown(g: str) -> str:
    """화면 등급 — '현업 질문'은 따로 보이지 않고 판단 보류로 (사용자 12/08: 현업 질문은 쓸모없음)."""
    return "판단 보류" if g == "현업 질문" else g


def _ev(cards: dict, *codes: str) -> list[dict]:
    return [dict(코드=k, 질문=cards[k]["질문"], 등급=shown(cards[k]["등급"]), 근거강도=cards[k]["근거강도"], 확실성=cards[k]["확실성"])
            for k in codes if k in cards]


def P(no: int, title: str, ask: str, cols: list[str], rows: list[list], key: list[str], ev: list[dict], warn: list[str],
      table2: Optional[dict] = None, chart=None, table3: Optional[dict] = None, summary: Optional[dict] = None) -> dict:
    return dict(번호=no, 제목=title, 답하는질문=ask, 표=dict(열=cols, 행=rows), 표2=table2, 표3=table3, 핵심=key, 근거=ev, 주의=warn, 그래프=chart,
                요약=summary)


def S(cards, text: str, code: str, head: str = "") -> dict:
    """진단 요약 한 줄 (사용자 12/08: '각 분석 결과 얻은 내용'을 맨 위에) — 기대는 카드의 등급을 같이 보임.
    head = 요약 카드의 굵은 한 줄 (정책 선택 진단 카드처럼, 사용자 12/08)."""
    return dict(글=text, 코드=code, 등급=shown(cards[code]["등급"]) if code in cards else "참고", 굵게=head or text)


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
             [f"대상 {c['대상'][0]}곳 · G-01 {c['G-01'][0]}곳 · 비대상 {c['비대상'][0]}곳. 주력 제품은 세 묶음 모두 PL-04가 가장 많음.",
              f"최근 1년 주문 중앙: 대상 {c['대상'][4]} vs 비대상 {c['비대상'][4]} — 대상이 큰 편이나 여러 조합 보정 뒤 판단 보류 (T9-1)."],
             _ev(cards, "T8-5", "T9-1", "T4-2"),
             ["규모 구분은 대상만 있음", "주력 제품 × 규모로 겹치면 칸마다 10곳 미만 → 유형 결론 못 냄 (T8-5)", g01_ref()],
             summary=S(cards, f"대상 대리점의 주문 규모(중앙 {c['대상'][4]})가 비대상({c['비대상'][4]})보다 크지만, 다른 조건을 맞추면 차이가 흔들림 "
                              "→ 어떤 유형의 대리점이 다른지는 아직 말 못 함", "T9-1",
                       f"주문 규모 중앙 대상 {c['대상'][4]} vs 비대상 {c['비대상'][4]}"))


def p2_trend(cards) -> dict:
    g = groups()
    series = {"직거래": [_direct_orders(h) for h in HALVES]}
    series.update({("대상(G-01 제외)" if k == "대상" else k): [_sum_orders(v, h) for h in HALVES] for k, v in g.items()})
    allag = [a for v in g.values() for a in v]
    series[f"대리점 전체 ({len(allag)}곳)"] = [_sum_orders(allag, h) for h in HALVES]
    t81 = cards["T8-1"]["값"]
    # 3차 블라인드: 직거래 1,300억대 금액이 대리점 숫자를 가림 → 반기 흐름은 지수(2024H2 = 100), 금액은 2026H1 한 칸만
    rows = [[k] + [f"{x / v[0] * 100:.0f}" if v[0] else "—" for x in v] + [won(v[3]), pct(_yoy(v[3], v[1]))] for k, v in series.items()]
    t31 = cards["T3-1"]["값"]
    rows.append(["시장 (외부 제품군 × 대리점 구성, 연)", "—", "—", "—", "—", "—", pct(t31["market"], 2)])
    perf = da.agency_perf_month()
    yo = {k: _yoy(v[3], v[1]) for k, v in series.items()}
    return P(2, "매출 추이", "채널별로 주문·실적이 어떻게 움직였나? 시장보다 빠른가?",
             ["묶음 (취급 제품 주문, 2024H2 = 100)"] + list(HALVES) + ["주문 금액 2026H1", "전년비 2026H1"], rows,
             [f"2026H1 같은 반기 전년비: 직거래 {pct(yo['직거래'])}, 대상 {pct(yo['대상(G-01 제외)'])}, G-01 {pct(yo['G-01'])}, 비대상 {pct(yo['비대상'])} "
              f"vs 시장 {pct(t31['market'], 2)}/년 — 시장보다 느린 묶음: {', '.join(k for k, v in yo.items() if v is not None and v < t31['market'])}"
              + (f"; 빠른 묶음: {', '.join(k for k, v in yo.items() if v is not None and v >= t31['market'])} (3곳뿐이라 시험 못 함)" if any(v is not None and v >= t31['market'] for v in yo.values()) else "") + ".",
              f"2년 흐름 (T8-1): 대리점 전체 주문 {HALVES[0]} → {HALVES[-1]} {pct(t81['change'])} (연 환산 {pct(t81['annual'])}), "
              f"같은 반기끼리(전년비)는 {pct(yo[next(k for k in yo if k.startswith('대리점 전체'))])} vs 시장 {pct(t31['market'], 2)}/년 — "
              + ("두 기준 모두 시장보다 느림." if max(t81['annual'], yo[next(k for k in yo if k.startswith('대리점 전체'))]) < t31['market']
                 else "기준점에 따라 시장보다 빠르기도 느리기도 함 → 채널 전체가 시장보다 빠른지 느린지 말 못 함 (반기 4개뿐)."),
              f"대상만 다시 뽑으면 범위 {pct(t31['ci'][0])} ~ {pct(t31['ci'][1])} → 0을 넘나들어 대상이 줄었다고 단정 못 함 (T3-1).",
              f"장려금 기준 매출 실적(대상 전체, G-01 포함 40곳) 2026년 1~6월 {won(perf[0])} → {won(perf[-1])}: 6개월 동안 흔들림이 작음 — 해마다 되풀이되는지는 자료가 6개월뿐이라 모름 (T2-2)."],
             _ev(cards, "T3-1", "T8-1", "T2-2"),
             ["주문은 실적의 약 1/4 표본 (흐름 대표로 가정)", "장려금 실적은 2026H1 6개월만 있음",
              "직거래 주문은 대리점의 수백 배 — 대리점 채널은 회사 전체에서 작음", g01_ref()],
             table2=dict(열=["월 (2026)"] + [f"{m}월" for m in range(1, 7)], 행=[["장려금 기준 매출 실적 (대상 전체, G-01 포함 40곳 — 비대상은 실적 없음)"] + [won(x) for x in perf]]),
             summary=S(cards, f"올해 상반기 주문은 전년보다 대상 {pct(yo['대상(G-01 제외)'])}, 비대상 {pct(yo['비대상'])}로 시장({pct(t31['market'], 2)}/년)보다 느림. "
                              "다만 대상만 다시 뽑으면 0을 넘나들어, 장려금 대상이 줄고 있다고 단정 못 함", "T3-1",
                       f"주문 전년비 대상 {pct(yo['대상(G-01 제외)'])} · 비대상 {pct(yo['비대상'])} vs 시장 {pct(t31['market'], 2)}/년"))


def opex_rate() -> float:
    """손익계산서 판관비 ÷ 매출 (취급 제품, 2026H1). 손익계산서는 직거래 매출만 담음(T0-5)."""
    o = r = 0.0
    for x in da.T("channel_product_month"):
        if x["channel"] == "회사_손익" and x["product_id"] in da.carried() and da.half(x["ym"]) == "2026H1":
            o += da.f(x["opex_krw"]) or 0
            r += da.f(x["revenue_krw"]) or 0
    return o / r


def price_gap(cards, channel: str, ids: Optional[list[str]] = None) -> float:
    """주문 단가가 직거래보다 낮은 정도 (T3-2 제품별 월 중앙을 묶음의 2026H1 주문 비중으로 가중).
    3차 블라인드: 제품별 중앙의 중앙(−2.1%)은 PL-04 비중(약 50%)을 못 담음 → 가중(약 −2.4%)."""
    v = cards["T3-2"]["값"]
    ps = [p for p in da.carried() if f"{p}|{channel}" in v]
    mix = _mix_agency(ids) if ids else {}
    tot = sum(mix.get(p, 0) for p in ps)
    if not tot:
        return st.median(v[f"{p}|{channel}"]["gap"] for p in ps)
    return sum(mix.get(p, 0) / tot * v[f"{p}|{channel}"]["gap"] for p in ps)


def real_cm(cards, name: str, ids: Optional[list[str]]) -> dict:
    """실질 공헌이익 (원본 calculation_definitions §1.4 구조를 대리점에 적용, 판관비 전).
    = 매출 − 매출원가(직거래 단가 기준 원가율을 할인된 단가로 환산) − 장려금(채널수수료 자리).
    쿠폰 자리 = 단가 할인, 광고·물류·반품 = 자료 없음(0)."""
    if name == "직거래":
        g, _ = gpm("직거래")
        return dict(gpm0=g, gap=0.0, gpm=g, rate=0.0, cm=g, S=None)
    gap = price_gap(cards, "대리점_비대상" if name == "비대상" else "대리점_대상", ids)
    g0, _ = gpm(name, ids)
    g = 1 - (1 - g0) / (1 + gap)
    m = money(ids)
    rate = m["rate"] if m else 0.0
    return dict(gpm0=g0, gap=gap, gpm=g, rate=rate, cm=g - rate, S=m["S"] if m else None)


OPEX_SCEN = (("A", 0.0, "판관비는 직거래에만"), ("B", 0.25, "직거래의 1/4"), ("C", 0.5, "직거래의 절반"), ("D", 1.0, "직거래와 같은 비율"))


def p3_contribution(cards) -> dict:
    g = groups()
    named = (("대상(G-01 제외)", "대상", g["대상"]), ("G-01", "G-01", g["G-01"]), ("대상 전체(G-01 포함)", "대상", g["대상"] + g["G-01"]),
             ("비대상", "비대상", g["비대상"]), ("직거래", "직거래", None))
    cm = {lab: real_cm(cards, key, ids) for lab, key, ids in named}
    rows = [[lab, won(c["S"]) if c["S"] else ("실적 자료 없음" if lab == "비대상" else "—"), pct(c["gpm0"], 1, False),
             pct(c["gap"], 1) if c["gap"] else "0", pct(c["gpm"], 1, False), pct(c["rate"], 2, False) if c["rate"] else "0",
             pct(c["cm"], 1, False), won(c["S"] * c["cm"]) if c["S"] else "—"] for lab, c in cm.items()]
    op = opex_rate()
    cols4 = ("직거래", "대상(G-01 제외)", "G-01", "비대상")
    scen = [[f"{k}. 대리점 판관비 {pct(op * x, 1, False)} ({t})"] +
            [pct(cm[c]["cm"] - (op if c == "직거래" else op * x), 1) for c in cols4] for k, x, t in OPEX_SCEN]
    scen.append(["손익이 0이 되는 대리점 판관비 (매출 대비)", "—"] +
                [f"{pct(cm[c]['cm'], 1, False)} (직거래의 {cm[c]['cm'] / op:.0%})" for c in cols4[1:]])
    halves = policy.diagnosis()["burden"]["halves"]
    rate_fixed = policy.diagnosis()["burden"]["current_rate"]
    t3 = dict(열=["반기", "매출총이익률 (대리점 구성, 직거래 단가)", f"장려금 ÷ 매출총이익 (장려율 {pct(rate_fixed, 2, False)} 고정 계산)"],
              행=[[h["half"], pct(h["gpm"], 1, False), pct(h["fixed_rebate_to_gp"], 1, False)] for h in halves])
    a, g1, d = cm["대상(G-01 제외)"], cm["G-01"], cm["직거래"]
    al_b = money(g["대상"] + g["G-01"])["burden"]
    return P(3, "장려금 지급 후 실질 공헌이익", "장려금과 할인을 주고 나면 채널에 이익이 얼마나 남나? 직거래와 비교하면?",
             ["묶음", "장려금 기준 매출 실적 2026H1", "매출총이익률 (직거래 단가 기준)", "단가 할인 (주문 비중 가중)", "할인 반영 매출총이익률",
              "장려금 ÷ 매출", "실질 공헌이익률 (판관비 전)", "실질 공헌이익 (판관비 전)"], rows,
             [f"대상(G-01 제외): 매출총이익률 {pct(a['gpm0'], 1, False)} → 단가 할인 반영 {pct(a['gpm'], 1, False)} → 장려금 {pct(a['rate'], 2, False)} 빼면 "
              f"실질 공헌이익률 {pct(a['cm'], 1, False)} (판관비 전).",
              f"할인까지 반영하면 장려금 ÷ 매출총이익은 대상 전체 {pct(cm['대상 전체(G-01 포함)']['rate'] / cm['대상 전체(G-01 포함)']['gpm'], 1, False)}"
              f" (경영진 화면 {pct(al_b, 1, False)}는 직거래 단가 기준이라 부담이 낮게 보임).",
              f"직거래는 판관비 {pct(op, 0, False)}를 빼면 {pct(d['cm'] - op, 1, False)} — 대상 대리점(판관비가 직거래에만 든다고 볼 때 {pct(a['cm'], 1, False)})과 비슷함. "
              f"직거래 판관비 자리를 대리점에서는 장려금 + 할인이 대신하는 셈.",
              f"대리점에도 판관비가 매출의 {pct(a['cm'], 1, False)} 넘게 들면(직거래의 {a['cm'] / op:.0%}) 대상 대리점은 손해. "
              f"G-01은 {pct(g1['cm'], 1, False)}(직거래의 {g1['cm'] / op:.0%})만 들어도 손해 — 대리점에 드는 회사 비용은 자료 없음."],
             _ev(cards, "T0-1", "T0-2", "T3-2"),   # T7-1(정률 대 이익 연동)은 기준 설계 에이전트 몫 (사용자 12/08)
             ["식: 실질 공헌이익 = 매출 − 매출원가 − 단가 할인 − 장려금 (판관비 전)",
              "단가 할인은 제품별 할인(판 4)을 묶음의 주문 비중으로 가중", "표3 반기 추이는 2024H1부터 (원가 기준 시점, 판 8과 같음)",
              "광고·판촉비, 배송·반품물류비, 반품은 채널별 자료 없음 → 0으로 둠 (그만큼 높게 나옴)",
              f"판관비는 손익계산서에 제품별 합계만 있고 매출의 {pct(op, 1, False)} 일괄 — 구성·채널 구분 없음 → 표2처럼 가정을 나눠 보임 (어느 줄도 결론 아님)",
              "매출원가율은 직거래 손익 기준 → 대리점 할인 단가로 환산", "비대상은 실적 자료가 없어 금액 비교 못 함", g01_ref()],
             table2=dict(열=["판관비 가정 (대리점에 드는 회사 비용)"] + [f"{c} 실질 공헌이익률" for c in cols4], 행=scen),
             table3=t3,
             summary=S(cards, f"장려금과 단가 할인을 주고 나면 대상 대리점에 남는 이익은 매출의 {pct(a['cm'], 1, False)}(판관비 전), G-01은 "
                              f"{pct(g1['cm'], 1, False)}. 할인까지 넣으면 장려금이 매출총이익의 "
                              f"{pct(cm['대상 전체(G-01 포함)']['rate'] / cm['대상 전체(G-01 포함)']['gpm'], 1, False)}를 가져감", "T0-1",
                       f"대상 대리점에 남는 이익 매출의 {pct(a['cm'], 1, False)} (G-01 {pct(g1['cm'], 1, False)})"))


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
            ["주문 단가 (직거래 대비, 월 중앙 — 채널 단위라 대상 칸은 G-01 포함 40곳)", gap("대리점_대상"), "따로 못 뺌", gap("대리점_비대상"), "기준"],
            ["매출총이익률 (직거래 단가 기준, 추정)"] + [pct(gp[k], 1, False) for k in order],
            ["30일 넘은 연체 ÷ 청구액 (금액)"] + [pct(od[k], 1, False) for k in order],
            ["계절 (2~3월 저점)", "6개월 흔들림 작음", "—", "—", "있음 (PL-01 등)"]]
    return P(4, "대리점 vs 직거래", "같은 제품을 파는 채널끼리 무엇이 다른가?", ["항목", "대상(G-01 제외)", "G-01", "비대상", "직거래"], rows,
             ["대상 대리점은 장려금에 더해 주문 단가도 직거래보다 약 2~3% 낮음 → 실제 혜택 = 장려금 + 가격 할인 (T3-2, 확정).",
              f"연체 금액 비율: 대상 {pct(od['대상'], 1, False)}, G-01 {pct(od['G-01'], 1, False)}, 비대상 {pct(od['비대상'], 1, False)} vs 직거래 {pct(od['직거래'], 1, False)} "
              "— 대리점 전체를 곳별로 보면 직거래와 차이가 확실하지 않음 (T3-6, 판단 보류)."],
             _ev(cards, "T3-1", "T3-2", "T3-6", "T2-1", "T2-2"),
             ["단가 비교는 채널 단위 자료라 G-01을 따로 못 뺌", "직거래는 12곳, 큰 고객 영향 확인 필요 (T3-5)", "대리점 주문은 실적 표본", g01_ref()],
             summary=S(cards, "대상 대리점은 장려금에 더해 같은 제품을 직거래보다 약 2~3% 싸게 삼 → 실제 혜택은 장려금 + 단가 할인", "T3-2",
                       "실제 혜택 = 장려금 + 단가 할인(직거래보다 약 2~3%)"))


def p5_eligible(cards) -> dict:
    g = groups()
    order = ("대상", "G-01", "비대상")
    ym = {k: yoy_median(v) for k, v in g.items()}
    gp = {k: gpm(k, v)[0] for k, v in g.items()}
    m = {k: money(v) for k, v in g.items()}
    rc = {k: real_cm(cards, k, v) for k, v in g.items()}
    rows = [["곳 수 (주문 있는 곳)"] + [f"{len(g[k])} ({ym[k][1]})" for k in order],
            ["주문 전년비 2026H1 (합계)"] + [pct(_yoy(_sum_orders(g[k], "2026H1"), _sum_orders(g[k], "2025H1"))) for k in order],
            ["주문 전년비 (곳별 중앙)"] + [pct(ym[k][0]) for k in order],
            ["장려율 (장려금 ÷ 실적)"] + [pct(m[k]["rate"], 2, False) if m[k] else "0.00%" for k in order],
            ["매출총이익률 (직거래 단가 기준, 추정)"] + [pct(gp[k], 1, False) for k in order],
            ["실질 공헌이익률 (판관비 전, 판 3)"] + [pct(rc[k]["cm"], 1, False) for k in order],
            ["30일 넘은 연체 ÷ 청구액 (곳별 중앙)"] + [pct(overdue_median(g[k]), 1, False) for k in order]]
    p = cards["T3-3"]["값"]["p"]
    return P(5, "장려금 대상 vs 비대상", "장려금을 받는 곳이 실적·주문·성장·이익에서 다른가? (장려금이 필요한가)",
             ["항목", "대상(G-01 제외)", "G-01", "비대상"], rows,
             [f"주문 전년비 곳별 중앙: 대상 {pct(ym['대상'][0])} vs 비대상 {pct(ym['비대상'][0])} — 차이는 크지만 비대상 {ym['비대상'][1]}곳이라 우연 확률 "
              f"{p:.2f} → 장려금이 주문을 지켜 준다고 말할 수 없음 (T3-3, 판단 보류).",
              f"실질 공헌이익률(판관비 전): 대상 {pct(rc['대상']['cm'], 1, False)} vs 비대상 {pct(rc['비대상']['cm'], 1, False)} — 비대상은 장려금이 없어 같은 매출에서 더 남김 (추정)."],
             _ev(cards, "T3-3", "T3-4", "T3-1", "T9-1"),
             ["비대상 10곳(주문 있는 곳 7곳), G-01 3곳 → 근거 약함", "비대상은 장려금 실적 자료가 없어 주문만 비교", "선후 모름: 대상이라 큰지, 커서 대상인지", g01_ref()],
             summary=S(cards, f"장려금을 받는 곳과 안 받는 곳의 주문 성장 차이(곳별 중앙 {pct(ym['대상'][0])} vs {pct(ym['비대상'][0])})는 우연일 수 있는 수준 "
                              "→ 장려금이 주문을 지켜 준다고 말할 수 없음", "T3-3",
                       f"주문 성장 곳별 중앙 대상 {pct(ym['대상'][0])} vs 비대상 {pct(ym['비대상'][0])} — 우연 수준"))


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
              행=[["장려율 높은 1/3 − 낮은 1/3 (주문 전년비 중앙 차; T4-6은 절반끼리 비교)", f"{pct(diff)} (우연 확률 {p:.2f})", "판단 보류"],
                  ["장려율(그달) ↔ 다음 달 실적 증감 상관", f"{t41['r']:+.3f} ({t41['n']}쌍, 범위 {t41['ci'][0]:+.2f} ~ {t41['ci'][1]:+.2f})", cards["T4-1"]["등급"]],
                  ["실적 규모 ↔ 장려율", t43["확실성"], t43["등급"]]])
    lo, hi = rows[0][2].split(" ~ ")[0], rows[2][2].split(" ~ ")[1]
    return P(6, "지급률별 실적 성장", "장려율이 높은 곳이 더 크는가?",
             ["장려율 구간", "곳 수", "장려율 범위", "실적 2026H1", "주문 전년비 중앙", "실적 2분기÷1분기 중앙", "장려금 ÷ 매출총이익"], rows,
             [f"달마다 보면 장려율과 다음 달 실적 증감의 상관 {t41['r']:+.3f} → 관측된 범위({lo} ~ {hi}) 안에서는 장려율을 올려도 실적이 늘지 않음 (T4-1, 가설).",
              "장려율이 높은 구간일수록 장려금이 매출총이익을 더 가져감 (표 맨 오른쪽 열).",
              f"구간별 주문 전년비는 들쭉날쭉하고 높은·낮은 구간 차이는 우연 확률 {p:.2f} → 판단 보류 (차이로 읽지 말 것)."],
             _ev(cards, "T4-1", "T4-6", "T4-2", "T4-3"),
             ["구간마다 12~13곳, G-01 3곳", "장려율 폭 좁음 → 크게 올렸을 때는 모름", g01_ref()], table2=t2,
             summary=S(cards, f"장려율을 올려도 실적이 늘지 않음 (지금 장려율 범위 {lo} ~ {hi} 안에서, 장려율과 다음 달 실적 증감의 상관 {t41['r']:+.2f})", "T4-1",
                       f"장려율–다음 달 실적 상관 {t41['r']:+.2f} (거의 무관)"))


BAND = 0.005     # 장려율 묶음 폭 0.5%p (사용자 12/08: 대리점별이 아니라 비슷한 장려율끼리 묶어 비교)


def rate_bands(rv: dict[str, float], width: float = BAND, min_n: int = 3) -> list[dict]:
    """장려율을 width 폭 구간으로 묶음. 곳이 없는 구간이 이어지면 한 줄('비어 있음')로 합쳐 빈 틈을 보인다."""
    lo = int(min(rv.values()) / width)
    hi = int(max(rv.values()) / width)
    out = []
    for b in range(lo, hi + 1):
        ids = sorted(a for a, v in rv.items() if b * width <= v < (b + 1) * width)
        if not ids and out and not out[-1]["ids"]:
            out[-1]["hi"] = (b + 1) * width
            continue
        out.append(dict(lo=b * width, hi=(b + 1) * width, ids=ids))
    # 3곳 미만 구간은 붙어 있는 이웃 구간과 합침 — 한두 곳짜리 줄은 사실상 대리점별 값이 됨
    merged = []
    for b in out:
        prev = merged[-1] if merged else None
        if prev and b["ids"] and prev["ids"] and (len(b["ids"]) < min_n or len(prev["ids"]) < min_n):
            prev.update(hi=b["hi"], ids=sorted(prev["ids"] + b["ids"]))
        else:
            merged.append(dict(b))
    return merged


def p7_rate_by_agency(cards) -> dict:
    """장려율 구간별 비교 — 비슷한 장려율끼리 묶어 G-01을 따로 보는 이유를 보인다 (사용자 12/08). 대리점 번호는 안 보임."""
    pr, rv, d = da.profile(), _rate_vals(), policy._d(None)
    g1 = set(da.g01())
    el = sorted(rv, key=lambda a: -rv[a])
    rest = [rv[a] for a in el if a not in g1]
    mu, sd = st.mean(rest), st.stdev(rest)
    bands = rate_bands(rv)
    rows = []
    for b in bands:
        ids = b["ids"]
        lab = f"{pct(b['lo'], 1, False)} ~ {pct(b['hi'], 1, False)}"
        if not ids:
            rows.append([lab, "0", "비어 있음", "—", "—", "—", "—", "—"])
            continue
        if len(ids) < 3:                                    # 이웃과 못 합친 외딴 구간: 곳 수만 (대리점별 값이 되므로)
            rows.append([lab, str(len(ids)), "3곳 미만 — 값 숨김", "—", "—", "—", "—", "—"])
            continue
        m = money(ids)
        y, ny = yoy_median(ids)
        mains = {p: sum(pr[a]["main_product"] == p for a in ids) for p in da.carried()}
        n1 = sum(a in g1 for a in ids)
        rows.append([lab, str(len(ids)), ("G-01" if n1 == len(ids) else f"대상 {len(ids) - n1}" + (f" · G-01 {n1}" if n1 else "")),
                     f"{(st.mean(rv[a] for a in ids) - mu) / sd:+.1f}", won(m["S"]), pct(m["burden"], 1, False),
                     pct(y) if y is not None else "—", " / ".join(f"{p} {n}" for p, n in mains.items() if n)])
    g = groups()
    a, gg, al = money(g["대상"]), money(g["G-01"]), money(g["대상"] + g["G-01"])
    med_all, med_ex = st.median(rv[x] for x in el), st.median(rest)
    t2 = dict(열=["통계", "G-01 넣으면", "G-01 빼면"],
              행=[["장려율 중앙", pct(med_all, 2, False), pct(med_ex, 2, False)],
                  ["장려율 범위", f"{pct(min(rv.values()), 2, False)} ~ {pct(max(rv.values()), 2, False)}", f"{pct(min(rest), 2, False)} ~ {pct(max(rest), 2, False)}"],
                  ["장려금 ÷ 매출총이익 (묶음 합계)", pct(al["burden"], 1, False), pct(a["burden"], 1, False)],
                  ["장려금 합계", won(al["R"]), won(a["R"])]])
    c44 = cards["T4-4"]["값"]
    t3 = dict(열=["몰림 (T4-4, 장려금 많은 순)", "장려금 몫", "같은 곳들의 실적 몫", "곳 수 비율"],
              행=[["상위 5곳", pct(c44["top5"], 1, False), pct(c44["perf5"], 1, False), pct(c44["even5"], 1, False)],
                  ["상위 10곳", pct(c44["top10"], 1, False), pct(c44["perf10"], 1, False), pct(c44["even10"], 1, False)],
                  ["G-01 (3곳)", pct(c44["g01_rebate"], 1, False), pct(c44["g01_perf"], 1, False), pct(3 / c44["n"], 1, False)]])
    zs = [(rv[x] - mu) / sd for x in g1]
    gap_rows = [r for r in rows if r[2] == "비어 있음"]
    return P(7, "장려율 구간별 비교 (G-01을 따로 보는 이유)", "비슷한 장려율끼리 묶으면 어떻게 나뉘나? G-01은 왜 따로 보나?",
             [f"장려율 구간 2026H1 ({pct(BAND, 1, False)}p 폭)", "곳 수", "묶음", "평균과 거리 (표준편차)", "실적 2026H1",
              "장려금 ÷ 매출총이익", "주문 전년비 중앙", "주력 제품"], rows,
             [f"G-01 제외 {len(rest)}곳은 {pct(min(rest), 2, False)} ~ {pct(max(rest), 2, False)} 구간 {sum(1 for r in rows if r[2].startswith('대상'))}개에 모여 있고, "
              + (f"{gap_rows[0][0]}는 한 곳도 없는 빈 틈. " if gap_rows else "")
              + f"G-01 {len(g1)}곳만 {pct(min(rv[x] for x in g1), 2, False)} ~ {pct(max(rv[x] for x in g1), 2, False)} — 나머지 평균에서 표준편차 {min(zs):.1f}~{max(zs):.1f}개만큼 떨어짐.",
              f"그래서 대상 묶음에 섞으면 평균·범위·상관이 G-01 3곳에 끌려감 → 묶음 통계는 G-01을 빼고, G-01은 따로 보임. "
              f"G-01은 장려금이 매출총이익의 {pct(gg['burden'], 1, False)} (나머지 {pct(a['burden'], 1, False)}).",
              f"G-01을 넣으면 '장려금 ÷ 매출총이익' {pct(al['burden'], 1, False)}, 빼면 {pct(a['burden'], 1, False)} — 경영진 화면은 넣은 값.",
              f"몰림 (T4-4): 장려금 상위 5곳이 {pct(c44['top5'], 1, False)}를 받지만 그 5곳의 실적 몫도 {pct(c44['perf5'], 1, False)} — "
              + ("장려금 몰림은 대부분 실적 몰림 그대로. " if c44["top5"] - c44["perf5"] < 0.02 else "실적 몫보다 장려금이 더 몰림. ")
              + f"G-01은 실적 {pct(c44['g01_perf'], 1, False)}에 장려금 {pct(c44['g01_rebate'], 1, False)} — 장려율 차이만큼 더 받음."],
             _ev(cards, "T4-2", "T4-3", "T4-4"),
             [f"구간은 {pct(BAND, 1, False)}p 폭으로 고정 (곳 수가 적은 구간은 숫자가 흔들림 — 구간 사이 차이로 읽지 말 것)",
              "장려율은 2026H1 반기 (장려금 ÷ 실적)", G01_NOTE, "G-01 판단(관련 여부)은 통제 쪽 업무 — 이 진단은 장려율 숫자만 봄"], table2=t2, table3=t3,
             chart=dict(종류="막대", x=[r[0] for r in rows], 계열={"곳 수": [int(r[1]) for r in rows]},
                        강조=[r[0] for r in rows if "G-01" in r[2]]),
             summary=S(cards, f"G-01 3곳만 장려율이 {pct(min(rv[x] for x in g1), 1, False)}대로 나머지와 동떨어져, 장려금이 매출총이익의 {pct(gg['burden'], 1, False)}"
                              f"(나머지 {pct(a['burden'], 1, False)}). 그 밖에 장려금이 몇 곳에 몰린 것은 실적이 몰린 만큼"
                              " — G-01은 정황이며 부정 판단 아님, 소명 필요", "T4-2",
                       f"G-01 장려율 {pct(min(rv[x] for x in g1), 1, False)}대 · 장려금 ÷ 매출총이익 {pct(gg['burden'], 1, False)} (나머지 {pct(a['burden'], 1, False)})"))


def p8_product(cards) -> dict:
    """2차 블라인드: 원가 분해 용어가 어려움(읽기 2점) → 본표는 '환율 → 장려금 부담' 중심, 분해는 표3(자세히)으로."""
    v11, v13, mk = cards["T1-1"]["값"], cards["T1-3"]["값"], cards["T5-1"]["값"]["market"]
    names = {r["product_id"]: r for r in da.T("product")}
    sc = v13["scenarios"]
    s1, s10 = sc.get("0.01") or sc[0.01], sc.get("0.1") or sc[0.1]
    base = cards["T0-1"]["값"]["rebate_to_gp"]
    mix = cards["T5-3"]["값"]["mix"]
    t2 = dict(열=["환율", "대리점 구성 매출총이익률", "장려금 ÷ 매출총이익 (G-01 포함)"],
              행=[["지금", "—", pct(base, 1, False)], ["+1%", pct(s1["gpm"], 2, False), pct(s1["burden"], 1, False)],
                  ["+10%", pct(s10["gpm"], 2, False), pct(s10["burden"], 1, False)]])
    rows, t3 = [], []
    for p in da.carried():
        c = v11[p]
        cur = names[p].get("material_currency", "")
        rows.append([p, pct(v13["weights"][p], 0, False), pct(mk[p], 0), "달러 (환율 영향 받음)" if cur == "USD" else "원화",
                     f"{pct(c['gpm0'], 1, False)} → {pct(c['gpm1'], 1, False)}"])
        t3.append([p, pct(c["mat_share"], 0, False), (pct(c["price"], 1) + "p" if abs(c["price"]) >= 0.0005 else "0.0%p")
                   + (f" (환율 몫 {pct(c['fx_share'], 0, False)})" if "fx_share" in c else ""), pct(c["usage"], 1) + "p", pct(c["other"], 1) + "p",
                   pct(c["gpm1"] - c["gpm0"], 1) + "p"])
    rows.append(["대리점 구성 전체", "100%", pct(cards["T3-1"]["값"]["market"], 2) + " (회사 구성보다 " + pct(mix, 2) + "p)", "—", "—"])
    p1 = v11["PL-01"]
    return P(8, "취급 제품 구성 · 환율 위험", "대리점이 파는 제품 구성은 어떤가? 환율이 장려금 부담을 얼마나 키우나?",
             ["제품", "대리점 주문 비중", "외부 시장 성장 (연)", "주원료 값", "매출총이익률 2024H1 → 2026H1"], rows,
             [f"환율이 10% 오르면 장려금 ÷ 매출총이익 {pct(base, 1, False)} → {pct(s10['burden'], 1, False)} — 장려율이 매출의 일정 비율이라 "
              "환율로 오른 원가가 그대로 장려금 부담이 됨.",
              f"원인은 PL-01 (대리점 주문의 {pct(v13['weights']['PL-01'], 0, False)}): 주원료를 달러로 사서 매출총이익률이 "
              f"{pct(p1['gpm0'], 1, False)} → {pct(p1['gpm1'], 1, False)}. 주원료 값 상승이 {pct(p1['price'], 1)}p, 그중 약 {pct(p1['fx_share'], 0, False)}가 환율.",
              f"대리점 제품 구성의 시장 성장은 회사 구성보다 {pct(mix, 2)}p 느림 → 장려금으로 못 푸는 부분 (T5-3)."],
             _ev(cards, "T1-1", "T1-3", "T5-1", "T5-3", "T5-2"),
             ["원가 기준 시점은 2024H1 (환율 기준월 2024-07), 다른 판은 2024H2부터", "환율 효과는 '환율이 오른 만큼 주원료 값이 오른다' 가정",
              "분해 합계와 이익률 변화는 반올림으로 0.1%p 다를 수 있음", "기타 원가 구성은 자료 없음", "원가는 생산 투입 기록에서 계산하지만 생산 내용은 다루지 않음"],
             table2=t2,
             summary=S(cards, f"장려율이 매출에 고정돼 있어 환율이 10% 오르면 장려금이 매출총이익에서 가져가는 몫이 {pct(base, 1, False)} → "
                              f"{pct(s10['burden'], 1, False)}로 커짐 (원가 상승을 회사가 다 떠안음)", "T1-3",
                       f"환율 +10%면 장려금 ÷ 매출총이익 {pct(base, 1, False)} → {pct(s10['burden'], 1, False)}"))   # 3차 블라인드: 원가 분해 표(표3)는 장려금 판단에 너무 자세함 → 핵심 한 줄로만 (분해 숫자는 카드 T1-1에 남음)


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
    return [dict(번호=p["번호"], 제목=p["제목"], 답하는질문=p["답하는질문"], 표=p["표"], 표2=strip(p["표2"]), 표3=strip(p.get("표3")), 주의=p["주의"],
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
