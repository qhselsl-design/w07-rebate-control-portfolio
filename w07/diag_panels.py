"""진단 에이전트 — 주제별 판 7개 (사용자 12/08: 질문 카드가 아니라 경영진 진단 화면처럼).

판마다: 표(숫자), 핵심(읽기), 근거(질문 카드 등급·곳 수·우연 확률), 주의(추정·표본 한계).
질문 카드(T0~T8)는 판 숫자 아래의 검증 근거로만 쓴다. 생산(가동률·클레임) 내용은 넣지 않는다.
대리점 취급 제품(PL-01·04·06)만. G-01은 묶음에서 빼고 따로 표시하지 않는다(정황 ≠ 부정, M6).
"""
from __future__ import annotations

import statistics as st
from collections import defaultdict
from typing import Optional

from . import diag_agent as da, policy

HALVES = ("2024H2", "2025H1", "2025H2", "2026H1")


# ---------------------------------------------------------------- 공통

def _groups() -> dict[str, list[str]]:
    return {"대상": da.eligible(), "비대상": da.non_eligible()}


def _sum_orders(ids: list[str], h: str, p: str = "합") -> float:
    o = da.agency_orders()
    return sum(o.get((a, h, p), 0) for a in ids)


def _direct_orders(h: str) -> float:
    return sum(v for ym, v in da.cp_series({"직거래"}, "order_krw", da.carried()).items() if da.half(ym) == h)


def _cogs_rate(h: str) -> dict[str, float]:
    c, r = defaultdict(float), defaultdict(float)
    for x in da.T("channel_product_month"):
        if x["channel"] == "회사_손익" and da.half(x["ym"]) == h:
            c[x["product_id"]] += da.f(x["cogs_krw"]) or 0
            r[x["product_id"]] += da.f(x["revenue_krw"]) or 0
    return {p: c[p] / r[p] for p in r if r[p]}


def _gpm_by_mix(mix: dict[str, float], h: str = "2026H1") -> Optional[float]:
    cr, tot = _cogs_rate(h), sum(mix.values())
    return 1 - sum(v / tot * cr[p] for p, v in mix.items()) if tot else None


def _mix_agency(ids: list[str], h: str = "2026H1") -> dict[str, float]:
    return {p: _sum_orders(ids, h, p) for p in da.carried()}


def _mix_direct(h: str = "2026H1") -> dict[str, float]:
    s = defaultdict(float)
    for x in da.T("channel_product_month"):
        if x["channel"] == "직거래" and x["product_id"] in da.carried() and da.half(x["ym"]) == h:
            s[x["product_id"]] += da.f(x["order_krw"]) or 0
    return dict(s)


def _yoy(cur: float, prev: float) -> Optional[float]:
    return cur / prev - 1 if prev else None


def _cards() -> dict:
    return {c["코드"]: c for c in da.run(discover=True)["카드"]}


def _ev(cards: dict, *codes: str) -> list[dict]:
    return [dict(코드=k, 질문=cards[k]["질문"], 등급=cards[k]["등급"], 근거강도=cards[k]["근거강도"], 확실성=cards[k]["확실성"])
            for k in codes if k in cards]


def _ov(ids: list[str]) -> dict[str, float]:
    ratio, _, _ = da.overdue_ratio_by_party()
    return {a: ratio[a] for a in ids if a in ratio}


def P(no: int, title: str, ask: str, cols: list[str], rows: list[list], key: list[str], ev: list[dict], warn: list[str], chart=None) -> dict:
    return dict(번호=no, 제목=title, 답하는질문=ask, 표=dict(열=cols, 행=rows), 핵심=key, 근거=ev, 주의=warn, 그래프=chart)


pct, won = da.pct, da.won


# ---------------------------------------------------------------- 판 1~7

def p1_profile(cards) -> dict:
    pr, g = da.profile(), _groups()
    def col(ids):
        tiers = {t: sum(pr[a]["size_tier"] == t for a in ids) for t in ("상위", "중위", "하위")}
        mains = {p: sum(pr[a]["main_product"] == p for a in ids) for p in da.carried()}
        y1 = [v for v in (sum(da.agency_orders().get((a, h, "합"), 0) for h in ("2025H2", "2026H1")) for a in ids) if v]
        rates = [da.f(pr[a]["rebate_rate_2026H1"]) for a in ids if da.f(pr[a]["rebate_rate_2026H1"]) is not None]
        return [len(ids), " / ".join(f"{t} {n}" for t, n in tiers.items()) if any(tiers.values()) else "구분 없음",
                " / ".join(f"{p} {n}" for p, n in mains.items()),
                f"{st.median(da.f(pr[a]['tenure_years']) for a in ids):.1f}년",
                won(st.median(y1)) if y1 else "—", pct(st.median(rates), 2, False) if rates else "지급 없음",
                f"{sum((da.f(pr[a]['ar_over30_ratio']) or 0) > 0 for a in ids)}곳"]
    a, b = col(g["대상"]), col(g["비대상"])
    labels = ["곳 수", "규모(상·중·하)", "주력 제품", "거래 기간 중앙", "최근 1년 주문 중앙", "장려율 중앙(2026H1)", "30일 넘은 연체 있는 곳"]
    return P(1, "대리점 특성", "대리점은 어떤 곳들인가?", ["항목", "장려금 대상", "비대상"],
             [[l, x, y] for l, x, y in zip(labels, a, b)],
             [f"대상 {a[0]}곳·비대상 {b[0]}곳. 주력 제품은 대상 {a[2]}, 비대상 {b[2]}.",
              f"최근 1년 주문 중앙: 대상 {a[4]} vs 비대상 {b[4]} — 대상이 큰 편 (질문 밖 발견 T9-1, 여러 조합 보정 뒤에는 판단 보류)."],
             _ev(cards, "T8-5", "T9-1"),
             ["규모 구분은 대상만 있음", "주력 제품 × 규모로 겹치면 칸마다 10곳 미만 → 유형 결론 못 냄 (T8-5)", "G-01 3곳은 묶음에서 뺌"])


def p2_trend(cards) -> dict:
    g = _groups()
    series = {"직거래": [_direct_orders(h) for h in HALVES], "장려금 대상": [_sum_orders(g["대상"], h) for h in HALVES],
              "비대상": [_sum_orders(g["비대상"], h) for h in HALVES]}
    rows = [[k] + [won(x) for x in v] + [pct(_yoy(v[3], v[1]))] for k, v in series.items()]
    perf = da.agency_perf_month()
    t31 = cards["T3-1"]["값"]
    return P(2, "매출 추이", "채널별로 주문·실적이 어떻게 움직였나? 시장보다 빠른가?",
             ["채널 (취급 제품 주문)"] + list(HALVES) + ["전년비 2026H1"], rows,
             [f"2026H1 같은 반기 전년비: 직거래 {pct(_yoy(series['직거래'][3], series['직거래'][1]))}, "
              f"대상 {pct(_yoy(series['장려금 대상'][3], series['장려금 대상'][1]))}, 비대상 {pct(_yoy(series['비대상'][3], series['비대상'][1]))} "
              f"vs 시장 {pct(t31['market'], 2)}/년 — 세 채널 모두 시장보다 느림.",
              f"대상 대리점 장려금 실적 2026년 1~6월 {won(perf[0])} → {won(perf[-1])}: 직거래 같은 2~3월 저점 없이 평평 (T2-2).",
              f"대상만 다시 뽑으면 범위가 {pct(t31['ci'][0])} ~ {pct(t31['ci'][1])}로 0을 넘나듦 → 대상이 줄었다고 단정 못 함 (T3-1)."],
             _ev(cards, "T3-1", "T8-1", "T2-2"),
             ["주문은 실적의 약 1/4 표본 (현업 답 모름 → 흐름 대표로 가정)", "장려금 실적은 2026H1 6개월만 있음", "G-01 3곳 제외"],
             chart=dict(종류="선", x=list(HALVES), 계열={k: v for k, v in series.items()}, 보조=dict(실적_월=perf)))


def p3_contribution(cards) -> dict:
    d = policy._d(None)
    g, ex = _groups(), set(da.g01())
    el = [a for a in d["agencies"] if a not in ex]
    S, R, GP = (sum(d[k][a] for a in el) for k in ("S", "R", "GP"))
    gpm_non, gpm_dir = _gpm_by_mix(_mix_agency(g["비대상"])), _gpm_by_mix(_mix_direct())
    burden = sorted(d["R"][a] / d["GP"][a] for a in el if d["GP"][a])
    q = lambda p: burden[int(p * (len(burden) - 1))]
    halves = policy.diagnosis()["burden"]["halves"]
    rows = [["장려금 대상", won(S), pct(GP / S, 1, False), pct(R / S, 2, False), pct((GP - R) / S, 1, False), won(GP - R), pct(R / GP, 1, False)],
            ["비대상 (주문 구성)", "실적 자료 없음", pct(gpm_non, 1, False), "0.00%", pct(gpm_non, 1, False), "—", "—"],
            ["직거래 (주문 구성)", "—", pct(gpm_dir, 1, False), "—", pct(gpm_dir, 1, False), "—", "—"]]
    return P(3, "장려금 지급 후 공헌이익", "장려금을 주고 나면 채널에 이익이 얼마나 남나?",
             ["채널", "실적(매출) 2026H1", "매출총이익률(추정)", "장려금 ÷ 매출", "장려금 후 이익률", "장려금 후 이익", "장려금 ÷ 매출총이익"], rows,
             [f"대상 대리점: 매출총이익률 {pct(GP / S, 1, False)} 중 장려금이 {pct(R / S, 2, False)} → 남는 이익률 {pct((GP - R) / S, 1, False)} "
              f"(장려금이 매출총이익의 {pct(R / GP, 1, False)}).",
              f"대리점별 '장려금 ÷ 매출총이익' 중간 50%: {pct(q(.25), 1, False)} ~ {pct(q(.75), 1, False)}, 가장 높은 곳 {pct(burden[-1], 1, False)}.",
              f"지금 장려율을 그대로 두면 매출총이익률이 반기마다 낮아져 '장려금 ÷ 매출총이익'이 "
              f"{pct(halves[0]['fixed_rebate_to_gp'], 1, False)}({halves[0]['half']}) → {pct(halves[-1]['fixed_rebate_to_gp'], 1, False)}({halves[-1]['half']}) (T0-2)."],
             _ev(cards, "T0-1", "T0-2", "T7-1"),
             ["공헌이익 = 매출총이익 − 장려금 (채널별 판관비 자료 없음)",
              f"G-01 3곳을 빼서 경영진 화면(G-01 포함 {pct(cards['T0-1']['값']['rebate_to_gp'], 1, False)})과 숫자가 다름", "매출총이익률은 회사 제품별 이익률 × 주문 구성 추정",
              "채널 가격 차이(대리점 단가가 직거래보다 약 2% 낮음, T3-2)는 이익률에 따로 반영 안 됨", "비대상은 실적 자료가 없어 금액 비교 못 함"],
             chart=dict(종류="막대", x=[h["half"] for h in halves], 계열={"장려금 ÷ 매출총이익(장려율 고정)": [h["fixed_rebate_to_gp"] for h in halves]}))


def p4_direct(cards) -> dict:
    g = _groups()
    ag = g["대상"] + g["비대상"]
    cur_a, prev_a = sum(_sum_orders(ag, h) for h in ("2026H1",)), _sum_orders(ag, "2025H1")
    v32, v36 = cards["T3-2"]["값"], cards["T3-6"]["현상"]
    gaps = {p: v32.get(f"{p}|대리점_대상", {}).get("gap") for p in da.carried()}
    ratio, amt, ty = da.overdue_ratio_by_party()
    def agg(kind):
        ks = [k for k, t in ty.items() if t.startswith(kind)]
        return sum(amt["od"][k] for k in ks) / sum(amt["amt"][k] for k in ks)
    rows = [["주문 전년비 2026H1 (합계)", pct(_yoy(cur_a, prev_a)), pct(_yoy(_direct_orders("2026H1"), _direct_orders("2025H1")))],
            ["주문 단가 (직거래 대비, 대상 중앙)", " / ".join(f"{p} {pct(x)}" for p, x in gaps.items() if x is not None), "기준"],
            ["매출총이익률 (주문 구성 추정)", pct(_gpm_by_mix(_mix_agency(ag)), 1, False), pct(_gpm_by_mix(_mix_direct()), 1, False)],
            ["30일 넘은 연체 ÷ 청구액 (금액)", pct(agg("대리점"), 1, False), pct(agg("직거래"), 1, False)],
            ["계절 (2~3월 저점)", "장려금 실적에 없음", "있음 (PL-01 등)"]]
    return P(4, "대리점 vs 직거래", "같은 제품을 파는 두 채널은 무엇이 다른가?", ["항목", "대리점", "직거래"], rows,
             ["대리점은 장려금에 더해 주문 단가도 직거래보다 약 2~3% 낮음 → 실제 혜택 = 장려금 + 가격 할인 (T3-2, 확정).",
              f"연체 금액 비율은 대리점이 직거래의 약 2.4배지만 곳별로 보면 차이가 확실하지 않음 (T3-6, 판단 보류)."],
             _ev(cards, "T3-1", "T3-2", "T3-6", "T2-1", "T2-2"),
             ["직거래는 12곳, 큰 고객 영향 확인 필요 (T3-5)", "대리점 주문은 실적 표본"])


def p5_eligible(cards) -> dict:
    g = _groups()
    A, B = g["대상"], g["비대상"]
    yo = lambda ids: pct(_yoy(_sum_orders(ids, "2026H1"), _sum_orders(ids, "2025H1")))
    med = lambda ids: [x for x in (da.yoy(a, "2026H1", "2025H1") for a in ids) if x is not None]
    ma, mb = med(A), med(B)
    v32 = cards["T3-2"]["값"]
    gap = lambda ch: st.median(v32[f"{p}|{ch}"]["gap"] for p in da.carried() if f"{p}|{ch}" in v32)
    oa, ob = _ov(A), _ov(B)
    d = policy._d(None)
    el = [a for a in d["agencies"] if a in set(A)]
    S, R, GP = (sum(d[k][a] for a in el) for k in ("S", "R", "GP"))
    rows = [["곳 수 (주문 있는 곳)", f"{len(A)} ({len(ma)})", f"{len(B)} ({len(mb)})"],
            ["주문 전년비 2026H1 (합계)", yo(A), yo(B)],
            ["주문 전년비 (곳별 중앙)", pct(st.median(ma)), pct(st.median(mb))],
            ["주문 단가 직거래 대비 (제품 중앙)", pct(gap("대리점_대상")), pct(gap("대리점_비대상"))],
            ["매출총이익률 (주문 구성 추정)", pct(_gpm_by_mix(_mix_agency(A)), 1, False), pct(_gpm_by_mix(_mix_agency(B)), 1, False)],
            ["장려금 후 이익률", pct((GP - R) / S, 1, False), pct(_gpm_by_mix(_mix_agency(B)), 1, False) + " (장려금 없음)"],
            ["30일 넘은 연체 ÷ 청구액 (곳별 중앙)", pct(st.median(oa.values()), 1, False), pct(st.median(ob.values()), 1, False)]]
    return P(5, "장려금 대상 vs 비대상", "장려금을 받는 곳이 실적·주문·성장·이익에서 다른가? (장려금이 필요한가)",
             ["항목", "대상", "비대상"], rows,
             [f"주문 전년비 곳별 중앙: 대상 {pct(st.median(ma))} vs 비대상 {pct(st.median(mb))} — 차이는 크지만 비대상 {len(mb)}곳이라 우연 확률 "
              f"{cards['T3-3']['값']['p']:.2f} → 장려금이 주문을 지켜 준다고 말할 수 없음 (T3-3, 판단 보류).",
              f"장려금 후 이익률은 대상 {pct((GP - R) / S, 1, False)} vs 비대상 {pct(_gpm_by_mix(_mix_agency(B)), 1, False)} — 비대상이 같은 매출에서 회사에 더 많이 남김 (추정)."],
             _ev(cards, "T3-3", "T3-4", "T3-1", "T9-1"),
             ["비대상은 10곳(주문 있는 곳 7곳) → 근거 약함", "비대상은 장려금 실적 자료가 없어 주문만 비교", "선후 모름: 대상이라 큰지, 커서 대상인지"])


def p6_rate(cards) -> dict:
    pr, d = da.profile(), policy._d(None)
    el = sorted((a for a in da.eligible() if da.f(pr[a]["rebate_rate_2026H1"]) is not None), key=lambda a: da.f(pr[a]["rebate_rate_2026H1"]))
    n = len(el)
    tiers = {"낮음": el[: n // 3], "중간": el[n // 3: 2 * n // 3], "높음": el[2 * n // 3:]}
    rows, yo = [], {}
    for t, ids in tiers.items():
        rates = [da.f(pr[a]["rebate_rate_2026H1"]) for a in ids]
        yo[t] = [x for x in (da.yoy(a, "2026H1", "2025H1") for a in ids) if x is not None]
        q2 = [da.f(pr[a]["q2_over_q1"]) for a in ids if da.f(pr[a]["q2_over_q1"]) is not None]
        S, R, GP = (sum(d[k].get(a, 0) for a in ids) for k in ("S", "R", "GP"))
        rows.append([t, len(ids), f"{pct(min(rates), 2, False)} ~ {pct(max(rates), 2, False)}", won(S), pct(st.median(yo[t])),
                     pct(st.median(q2)), pct(R / GP, 1, False)])
    diff, p = da.perm_median(yo["높음"], yo["낮음"])
    t41 = cards["T4-1"]["값"]
    return P(6, "지급률별 실적 성장", "장려율이 높은 곳이 더 크는가?",
             ["장려율 구간", "곳 수", "장려율 범위", "실적 2026H1", "주문 전년비 중앙", "실적 2분기÷1분기 중앙", "장려금 ÷ 매출총이익"], rows,
             [f"장려율 높은 구간 vs 낮은 구간 주문 전년비 차 {pct(diff)}, 우연 확률 {p:.2f} → 구간 차이 확실하지 않음.",
              f"달마다 보면 장려율과 다음 달 실적 증감의 상관 {t41['r']:+.3f} ({t41['n']}쌍) → 장려율을 올려도 실적이 늘지 않음 (T4-1, 확정).",
              f"반기 장려율이 {rows[0][2].split(' ~ ')[0]} ~ {rows[-1][2].split(' ~ ')[1]}로 좁게 몰려 있어 '크게 올렸을 때'는 자료로 알 수 없음."],
             _ev(cards, "T4-1", "T4-6", "T4-2", "T4-3"),
             ["구간마다 12~13곳", "장려율 폭 좁음 → 근거 약함", "G-01 제외"])


def p7_product(cards) -> dict:
    v11, v13, mk = cards["T1-1"]["값"], cards["T1-3"]["값"], cards["T5-1"]["값"]["market"]
    names = {r["product_id"]: r for r in da.T("product")}
    rows = []
    for p in da.carried():
        c = v11[p]
        rows.append([p, pct(v13["weights"][p], 0, False), pct(mk[p], 0), f"{pct(c['gpm0'], 1, False)} → {pct(c['gpm1'], 1, False)}",
                     pct(c["mat_share"], 0, False), names[p].get("material_currency", ""),
                     (pct(c["price"], 1) + "p" if abs(c["price"]) >= 0.0005 else "0.0%p") + (f" (환율 몫 {pct(c['fx_share'], 0, False)})" if "fx_share" in c else "")])
    sc = v13["scenarios"]
    s1, s10 = sc.get("0.01") or sc[0.01], sc.get("0.1") or sc[0.1]
    return P(7, "취급 제품 구성 · 환율 위험", "대리점이 파는 제품 구성은 어떤가? 어느 제품이 원가 부담을 키우나?",
             ["제품", "대리점 주문 비중", "외부 시장 성장", "이익률 2024H1 → 2026H1", "주원료 ÷ 원가", "주원료 통화", "주원료 단가 영향"], rows,
             [f"PL-01만 주원료가 달러: 이익률 {pct(v11['PL-01']['gpm0'], 1, False)} → {pct(v11['PL-01']['gpm1'], 1, False)}, "
              f"그중 주원료 단가 {pct(v11['PL-01']['price'], 1)}p (환율 몫 약 {pct(v11['PL-01']['fx_share'], 0, False)}).",
              f"환율 +10%면 대리점 구성 이익률 {pct(s10['gpm'], 2, False)}, 장려금 ÷ 매출총이익 {pct(s10['burden'], 1, False)} "
              f"(+1%면 {pct(s1['burden'], 1, False)}) — 장려율이 고정이라 환율 상승이 그대로 장려금 부담으로 옴.",
              f"대리점 제품 구성의 시장 성장은 회사 구성보다 {pct(cards['T5-3']['값']['mix'], 2)}p 느림 → 장려금으로 못 푸는 부분 (T5-3)."],
             _ev(cards, "T1-1", "T1-3", "T5-1", "T5-3", "T5-2"),
             ["환율 효과는 '환율이 오른 만큼 주원료 단가가 오른다' 가정", "기타 원가 구성은 현업 답 모름", "PL-01 비중 31%"])


PANELS = (p1_profile, p2_trend, p3_contribution, p4_direct, p5_eligible, p6_rate, p7_product)


def panels(cards: Optional[dict] = None) -> list[dict]:
    cards = cards or _cards()
    return [fn(cards) for fn in PANELS]


def blind(ps: list[dict]) -> list[dict]:
    """블라인드 테스트용: 엔진의 등급·읽기(핵심)를 지우고 표·주의·시험 수치만 남긴다."""
    return [dict(번호=p["번호"], 제목=p["제목"], 답하는질문=p["답하는질문"], 표=p["표"], 주의=p["주의"],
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
