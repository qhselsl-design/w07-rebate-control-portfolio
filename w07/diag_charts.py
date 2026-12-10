"""진단 판 → 그래프 설명 (사용자 12/08: '정책 선택 그래프처럼 표 대신 한눈에', 세부내역에도 그래프).

숫자는 판 표에 이미 나온 값을 그대로 읽어 옮길 뿐 — 새로 계산하거나 지어내지 않는다.
그래프 하나 = dict(제목, 종류 bar|hbar|line, x, 계열{이름: 값들}, 단위 %|만|곳|지수, 강조[x 이름], 주).
"""
from __future__ import annotations

import re
from typing import Optional


def num(s) -> Optional[float]:
    """'−7.7%'·'+3.35%'·'12' → 숫자 (% 는 숫자 그대로 7.7). 없으면 None."""
    m = re.search(r"([+\-−]?\d[\d,]*(?:\.\d+)?)", str(s))
    return float(m.group(1).replace(",", "").replace("−", "-")) if m else None


def won(s) -> Optional[float]:
    """'3억 1,455만 원' → 31455 (만 원 단위), '2,281만 원' → 2281."""
    t = str(s)
    m = re.search(r"(?:(\d[\d,]*)억)?\s*(?:([\d,]+)만)?\s*원", t)
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int((m.group(1) or "0").replace(",", "")) * 1e4 + int((m.group(2) or "0").replace(",", ""))


def _row(t: dict, start: str) -> list:
    return next(r for r in t["행"] if str(r[0]).startswith(start))


def _col(t: dict, start: str) -> int:
    return next(i for i, c in enumerate(t["열"]) if str(c).startswith(start))


def C(title, kind, x, series, unit="%", hot=(), note="") -> dict:
    return dict(제목=title, 종류=kind, x=list(x), 계열={k: [None if v is None else round(v, 2) for v in vs] for k, vs in series.items()},
                단위=unit, 강조=list(hot), 주=note)


def by_panel(ps: list[dict]) -> dict[int, list[dict]]:
    """판 번호 → 세부내역 그래프들."""
    P = {p["번호"]: p for p in ps}
    out: dict[int, list[dict]] = {}
    if 1 in P:
        t = P[1]["표"]; r = _row(t, "최근 1년 주문")
        out[1] = [C("최근 1년 주문 중앙 (곳당)", "bar", t["열"][1:4], {"주문": [won(v) for v in r[1:4]]}, "만", ["G-01"])]
        n, a = _row(t, "곳 수"), _row(t, "30일 넘은 연체")       # 12/10: 판마다 그래프 2개 — 곳 수 대비 비율 (표의 곳 수 그대로 나눔)
        out[1].append(C("30일 넘은 연체가 있는 곳 (곳 수 대비)", "bar", t["열"][1:4], {"비율": [num(a[i]) / num(n[i]) * 100 for i in (1, 2, 3)]}, "%", ["G-01"],
                        " · ".join(f"{t['열'][i]} {a[i]}/{n[i]}곳" for i in (1, 2, 3))))
    if 2 in P:
        t = P[2]["표"]; rows = [r for r in t["행"] if num(r[1]) is not None and not str(r[0]).startswith("대리점 전체")]
        out[2] = [C("취급 제품 주문 지수 (2024H2 = 100)", "line", t["열"][1:5], {r[0]: [num(v) for v in r[1:5]] for r in rows}, "지수", ["G-01"])]
        i = _col(t, "전년비")
        yo = [("시장 (연)", "시장"), ("직거래", "직거래"), ("대상(G-01 제외)", "대상(G-01 제외)"), ("비대상", "비대상")]
        out[2].append(C("주문 전년비 2026H1 vs 시장", "hbar", [a for a, _ in yo], {"전년비": [num(_row(t, b)[i]) for _, b in yo]}, "%"))
    if 3 in P:
        t = P[3]["표"]; i = _col(t, "실질 공헌이익률"); rows = t["행"]
        keep = [r for r in rows if not str(r[0]).startswith("대상 전체")]
        r = _row(t, "대상(G-01")
        gm, gd, rb = num(r[_col(t, "매출총이익률")]), num(r[_col(t, "할인 반영")]), num(r[_col(t, "장려금 ÷ 매출")])
        out[3] = [C(f"대상(G-01 제외) 매출 100원에서 남는 이익", "bar", ["매출총이익", "단가 할인", "장려금", "남는 이익"],
                    {"매출 대비": [gm, gd - gm, -rb, num(r[i])]}, "%", ["단가 할인", "장려금"], "판관비 전 · 빨강 = 빠져나가는 몫"),
                  C("실질 공헌이익률 (장려금·할인 뒤, 판관비 전)", "hbar", [r[0] for r in keep], {"매출 대비": [num(r[i]) for r in keep]}, "%", ["G-01"])]
    if 4 in P:
        t = P[4]["표"]; r = _row(t, "30일 넘은 연체")
        out[4] = [C("30일 넘은 연체 ÷ 청구액", "bar", t["열"][1:5], {"연체 비율": [num(v) for v in r[1:5]]}, "%", ["G-01"])]
        u = _row(t, "주문 단가")
        prods = re.findall(r"(PL-\d+)", str(u[1]))
        price = lambda cell: [num(re.search(rf"{pr}\s*([+\-−]?\d+(?:\.\d+)?)%", str(cell)).group(1)) for pr in prods]   # noqa: E731
        out[4].insert(0, C("주문 단가 — 직거래 대비 (월 중앙)", "bar", prods, {"대상": price(u[1]), "비대상": price(u[3])}, "%", (),
                           "대상 칸은 G-01 포함 40곳 (채널 단위 자료)"))
    if 5 in P:
        t = P[5]["표"]; r = _row(t, "주문 전년비 (곳별 중앙)")
        out[5] = [C("주문 전년비 2026H1 (곳별 중앙)", "bar", t["열"][1:4], {"전년비": [num(v) for v in r[1:4]]}, "%", ["G-01"])]
        c = _row(t, "실질 공헌이익률")
        out[5].append(C("실질 공헌이익률 (판관비 전)", "bar", t["열"][1:4], {"매출 대비": [num(v) for v in c[1:4]]}, "%", ["G-01"],
                        "비대상은 장려금이 없어 같은 매출에서 더 남김 (추정)"))
    if 6 in P:
        t = P[6]["표"]; i = _col(t, "실적 2분기"); j = _col(t, "장려금 ÷ 매출총이익")
        x = [f"{r[0]} ({r[2]})" for r in t["행"]]
        hot = [v for v in x if v.startswith("G-01")]
        out[6] = [C("장려율 구간별 장려금 ÷ 매출총이익", "bar", x, {"장려금 ÷ 매출총이익": [num(r[j]) for r in t["행"]]}, "%", hot)]
        rr = next((r for r in (P[6].get("표2") or {}).get("행", []) if "다음 달" in str(r[0])), None)
        m = rr and re.search(r"([+\-−]?\d+\.\d+).*범위\s*([+\-−]?\d+\.\d+)\s*~\s*([+\-−]?\d+\.\d+)", str(rr[1]))
        if m:                                             # 12/10: 상관 하나를 '거의 무관 구간' 위 점·범위로 (그래프가 아닌 HTML 막대)
            from .diag_agent import J
            est, lo, hi = (num(g) for g in m.groups())
            band = J()["null_band"]
            out[6].insert(0, dict(제목="장려율(그달) ↔ 다음 달 실적 증감 상관", 종류="범위", 값=est, 범위=[lo, hi], 무관=band,
                                  주=f"{rr[1]} · 범위가 ±{band:g} 안이면 '거의 무관'"))
    if 7 in P:
        g = P[7].get("그래프") or {}
        out[7] = []
        if g:
            out[7].append(C("장려율 구간별 곳 수 (빨강 = G-01)", "bar", g["x"], {k: [float(v) for v in vs] for k, vs in g["계열"].items()}, "곳", g.get("강조", [])))
        if P[7].get("표3"):
            t3 = P[7]["표3"]
            out[7].append(C("장려금 몫 vs 같은 곳들의 실적 몫", "hbar", [r[0] for r in t3["행"]],
                            {"장려금 몫": [num(r[1]) for r in t3["행"]], "실적 몫": [num(r[2]) for r in t3["행"]]}, "%"))
    if 8 in P:
        t2 = P[8].get("표2")
        out[8] = []
        if t2:
            out[8].append(C("환율이 오르면 장려금 ÷ 매출총이익", "bar", [r[0] for r in t2["행"]], {"장려금 ÷ 매출총이익": [num(r[2]) for r in t2["행"]]}, "%",
                            [t2["행"][-1][0]]))
        t = P[8]["표"]; i = _col(t, "매출총이익률")
        rows = [r for r in t["행"] if "→" in str(r[i])]
        out[8].append(C("제품별 매출총이익률 2024H1 → 2026H1", "bar", [r[0] for r in rows],
                        {"2024H1": [num(str(r[i]).split("→")[0]) for r in rows], "2026H1": [num(str(r[i]).split("→")[1]) for r in rows]}, "%"))
    return out


def overview(ps: list[dict]) -> list[dict]:
    """진단 요약 밑 한눈 그래프 4개 (정책 선택 진단 그래프처럼 메시지 + 그래프 + 한 줄 주)."""
    P = {p["번호"]: p for p in ps}
    out = []
    if 2 in P:
        t = P[2]["표"]; i = _col(t, "전년비")
        names = [("시장", "시장"), ("직거래", "직거래"), ("대상(G-01 제외)", "대상(G-01 제외)"), ("비대상", "비대상")]
        x, v = [], []
        for lab, start in names:
            r = _row(t, start)
            x.append(lab); v.append(num(r[i]))
        g = num(_row(t, "G-01")[i])
        out.append(dict(C("주문 전년비 2026H1 (시장은 연 성장률)", "hbar", x, {"전년비": v}, "%"),
                        메시지="대리점 주문이 시장보다 느립니다", 근거=P[2]["요약"]["등급"],
                        주=f"G-01(전년비 {g:+.1f}%)은 판 7에서 따로 · 대상만 다시 뽑으면 0을 넘나듦"))
    if 3 in P and P[3].get("표3"):
        t3 = P[3]["표3"]
        out.append(dict(C("장려금 ÷ 매출총이익 (장려율 고정 시, 반기)", "line", [r[0] for r in t3["행"]], {"장려금 ÷ 매출총이익": [num(r[2]) for r in t3["행"]]}, "%"),
                        메시지="장려금이 이익을 점점 더 가져갑니다", 근거=P[3]["요약"]["등급"],
                        주="원가가 오르는데 장려율은 매출에 고정 — 환율 +10%면 더 커짐 (판 8)"))
        t = P[3]["표"]; i = _col(t, "실질 공헌이익률")
        keep = [r for r in t["행"] if not str(r[0]).startswith("대상 전체")]
        out.append(dict(C("실질 공헌이익률 (장려금·할인 뒤, 판관비 전)", "hbar", [r[0] for r in keep], {"매출 대비": [num(r[i]) for r in keep]}, "%", ["G-01"]),
                        메시지="장려금을 주고 나면 대상 대리점에 남는 이익이 가장 작습니다", 근거=P[3]["요약"]["등급"],
                        주="판관비를 넣기 전 — 대리점 판관비가 이 값을 넘으면 손해 (판 3)"))
    if 6 in P:
        t = P[6]["표"]; i = _col(t, "실적 2분기")
        x = [f"{r[0]} ({r[2]})" for r in t["행"]]
        out.append(dict(C("장려율 구간별 실적 2분기÷1분기 (중앙)", "bar", x, {"실적 변화": [num(r[i]) for r in t["행"]]}, "%",
                          [v for v in x if v.startswith("G-01")]),
                        메시지="장려율을 더 줘도 실적이 늘지 않습니다", 근거=P[6]["요약"]["등급"],
                        주="빨강 = G-01 (정황이며 부정 판단 아님, 소명 필요)"))
    return out
