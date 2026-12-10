"""지급기준 에이전트 (12/08) — 진단 에이전트가 찾은 것을 모두 반영해 C안 형식의 지급 기준안을 낸다.

    python -m w07.criteria_agent [출력 폴더]      (기본: docs)

입력: 진단 카드(w07.diag_agent) — 7개 기준 항목별로 근거 카드의 등급을 읽어 항목 상태를 정한다.
  확정 카드가 있으면 '근거로 정함', 가설만 있으면 '경영진 선택', 판단 보류·현업 질문뿐이면 '자료 보완 후'.
계산: 기본율 선택지(①C안 그대로 ②할인 반영 이익률 ③총 혜택 기준)를 w07.policy(C안 계산 함수)로 같은 정의로 비교.
진단에서 바뀐 것: 단가 할인(T3-2)을 혜택으로 셈, 성장 가산의 직거래 계절 지수 제거(T2-4), 할인 반영 부담·실질 공헌이익·
  손익이 0이 되는 판관비를 함께 보임(판 3).
범위: 지급 기준만. 통제(관련자 그룹 판정·승인 한도·가공 매출 방지)는 docs/장려금지급기준_안.md·통제 앱 그대로.
원칙: AI는 추천, 결정은 경영진(M1). G-01은 정황이며 부정 판단 아님, 소명 필요(M6).
"""
from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import diag_agent as da, diag_panels as dpn, policy

CONFIG = Path(__file__).with_name("criteria_agent.json")
STATUS = ("근거로 정함", "경영진 선택", "자료 보완 후")


@lru_cache(maxsize=1)
def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


pct = da.pct


def status_of(grades: list[str]) -> str:
    if "확정" in grades:
        return STATUS[0]
    if "가설" in grades:
        return STATUS[1]
    return STATUS[2]


def inputs(cards: dict) -> dict:
    """진단에서 가져오는 숫자: 단가 할인(대상 40곳 주문 비중 가중), 할인 반영 이익률, 판관비율, 시장 성장."""
    ids = da.eligible(False)
    gap = dpn.price_gap(cards, "대리점_대상", ids)                 # 예: −2.4%
    disc = -gap / (1 + gap)                                       # 대리점 매출 대비 할인액
    net = lambda g: 1 - (1 - g) / (1 + gap)                       # noqa: E731  할인 반영 매출총이익률
    return dict(gap=gap, disc=disc, ch_gpm=policy.CH_GPM, ch_gpm_net=net(policy.CH_GPM), net=net,
                opex=dpn.opex_rate(), market=cards["T3-1"]["값"]["market"])


def base_rate(how: str, share: float, x: dict) -> float:
    if how == "c":
        return share * x["ch_gpm"]
    if how == "net":
        return share * x["ch_gpm_net"]
    if how == "total":
        return share * x["ch_gpm"] - x["disc"]
    raise ValueError(how)


def options(x: dict, cfg: Optional[dict] = None) -> list[tuple[dict, policy.Policy]]:
    cfg = cfg or config()
    common = dict(share=cfg["share"], cap_share=cfg["cap_share"], bonus_rate=cfg["bonus_rate"], hold_days=cfg["hold_days"])
    out = [(dict(key="현행", name="재량 지급", formula="—"), policy.Policy(current=True, label="현행")),
           (dict(key="C안", name="원문 (계절 지수 1.09)", formula="할인 전 매출총이익률 × 몫"), policy.Policy(label="C안 원문", **common))]
    for o in cfg["base_options"]:
        r = base_rate(o["how"], cfg["share"], x)
        out.append((o, policy.Policy(base_rate=r, season=cfg["season"], label=f"{o['key']} {o['name']}", **common)))
    return out


def compare(x: dict, cfg: Optional[dict] = None) -> list[dict]:
    """선택지별 결과 — C안 계산 함수(compare_options)에 진단 숫자(할인 반영 부담·실질 공헌이익·손익 0 판관비)를 더함."""
    return measure(x, options(x, cfg))


def measure(x: dict, opts: list[tuple[dict, policy.Policy]]) -> list[dict]:
    """(설명, Policy) 목록을 같은 정의로 계산 — 기본율 선택지와 AI 후보(w07.criteria_candidates)가 함께 씀."""
    cards = policy.compare_options([p for _, p in opts])["cards"]
    rows = []
    for (o, p), c in zip(opts, cards):
        g = policy._d(None)["tot_gp"] / policy._d(None)["tot_s"]
        gn = x["net"](g)
        cm = gn - c["avg_rate"]
        # 총 혜택 = 장려금 + 단가 할인, 분모 = 직거래 단가로 팔았을 때의 매출총이익(= 할인 반영 이익 + 할인액)
        total = (c["avg_rate"] + x["disc"]) / (gn + x["disc"])
        rows.append(dict(key=o["key"], name=o["name"], formula=o.get("formula", "—"), recommend=bool(o.get("recommend")),
                         base_rate=c["base_rate"], equiv_share=(c["base_rate"] / x["ch_gpm"]) if c["base_rate"] is not None else None,
                         total_benefit=total,
                         avg_rate=c["avg_rate"], burden=c["rebate_to_gp"], burden_net=c["avg_rate"] / gn,
                         real_cm=cm, breakeven_opex=cm / x["opex"], annual_saving=c["annual_saving"], g01_rate=c["g01_rate"],
                         avg_change=c["agency_avg_change"], cut_n=c["agencies_decreased"],
                         bonus=c["growth_bonus"], bonus_n=len(c["growth_bonus_units"] or []), june_hold=c["june_hold"],
                         june_hold_n=c["june_hold_count"], june_after=c["june_after"], breakeven_sales=c["breakeven_sales_change"],
                         current=c["current"]))
    return rows


def items(cards: dict, cfg: Optional[dict] = None) -> list[dict]:
    out = []
    for it in (cfg or config())["items"]:
        ev = [dict(코드=k, 등급=cards[k]["등급"], 방향=cards[k]["방향"], 질문=cards[k]["질문"]) for k in it["cards"] if k in cards]
        st_ = STATUS[2] if it.get("hold") else status_of([e["등급"] for e in ev])   # 근거가 있어도 적용 자료가 없으면 보완 후
        out.append(dict(항목=it["item"], 상태=st_, 기준=it["rule"], C안과=it["vs_c"], 이유=it["why"] + (f" — {it['hold']}" if it.get("hold") else ""),
                        근거=ev))
    return out


def run(cards: Optional[dict] = None) -> dict:
    cards = cards or {c["코드"]: c for c in da.run(discover=False)["카드"]}
    cfg = config()
    x = inputs(cards)
    rows = compare(x, cfg)
    rec = next(r for r in rows if r["recommend"])
    fq = da.config()["field_questions"]
    field = [dict(질문=v["질문"], 가정=v["가정"]) for v in fq.values() if isinstance(v, dict)] + [dict(
        질문="G-01 3곳의 장려율이 16%대로 높은 이유(별도 약정 등)가 있나?", 가정="정당한 사유가 확인되기 전까지 같은 기본율 적용 — 정황이며 부정 판단 아님(M6)")]
    return dict(입력=x, 선택지=rows, 추천=rec, 항목=items(cards, cfg), 고를숫자=cfg["picks"], 현업질문=field,
                원칙="AI는 진단 카드를 읽어 기준안과 선택지를 계산·추천할 뿐, 확정은 경영진(M1). G-01은 정황, 소명 필요(M6).",
                범위="지급 기준만 — 관련자 그룹 판정·승인 한도·가공 매출 방지는 docs/장려금지급기준_안.md와 통제 앱 그대로")


# ---------------------------------------------------------------- 화면 판 (진단 화면과 같은 모양)

def _won(v) -> str:
    return da.won(v) if v is not None else "—"


def panels(r: dict) -> list[dict]:
    x, rows, rec = r["입력"], r["선택지"], r["추천"]
    cur = next(z for z in rows if z["current"])
    ps = []
    t_items = dict(열=["기준 항목", "상태", "기준", "C안과 다른 점"], 행=[[i["항목"], i["상태"], i["기준"], i["C안과"]] for i in r["항목"]])
    n = {s: sum(i["상태"] == s for i in r["항목"]) for s in STATUS}
    ps.append(dict(번호=1, 종류="기준", 강조=True, 제목="지급 기준안 한눈에", 답하는질문="진단 결과로 7개 기준 항목을 어떻게 정하나?",
                   표=t_items, 표2=None, 표3=None, 그래프=None,
                   근거=[],
                   핵심=[f"근거로 정함 {n[STATUS[0]]}개 · 경영진 선택 {n[STATUS[1]]}개 · 자료 보완 후 {n[STATUS[2]]}개 — 상태는 근거 카드 등급에서 자동으로 정함.",
                         f"AI 추천 기본율: {rec['key']} {rec['name']} {pct(rec['base_rate'], 2, False)} — 산식은 C안과 같고, 몫을 고를 때 단가 할인까지 합친 총 혜택을 함께 봄.",
                         "C안에서 바뀐 것: 성장 가산의 직거래 계절 지수 뺌 · 총 혜택(장려금+할인)·실질 공헌이익·손익이 0이 되는 판관비를 선택지마다 보임."],
                   주의=[r["범위"], r["원칙"]]))
    cols = ["선택지", "기본율", "할인 전 이익 기준 몫", "평균 장려율", "장려금 ÷ 매출총이익", "총 혜택(장려금+할인) ÷ 매출총이익",
            "실질 공헌이익률 (판관비 전)", "손익이 0이 되는 판관비 (직거래 대비)", "연 절감", "성장 가산 (곳 수)", "6월분 보류"]
    t_opt = dict(열=cols, 행=[[f"{z['key']} {z['name']}" + (" (AI 추천)" if z["recommend"] else ""),
                             pct(z["base_rate"], 2, False) if z["base_rate"] is not None else "재량",
                             pct(z["equiv_share"], 1, False) if z["equiv_share"] is not None else "—",
                             pct(z["avg_rate"], 2, False), pct(z["burden"], 1, False), pct(z["total_benefit"], 1, False),
                             pct(z["real_cm"], 1, False), f"{pct(z['breakeven_opex'], 0, False)}",
                             "—" if z["current"] else _won(z["annual_saving"]),
                             "—" if z["current"] else f"{_won(z['bonus'])} ({z['bonus_n']}곳)",
                             f"{_won(z['june_hold'])} ({z['june_hold_n']}곳)"] for z in rows])
    two, three = (next(z for z in rows if z["key"] == k) for k in ("②", "③"))
    ps.append(dict(번호=2, 종류="기준", 제목="기본율 선택지 비교", 답하는질문="단가 할인을 어떻게 셀지에 따라 장려금·회사 몫이 어떻게 달라지나?",
                   표=t_opt, 표2=dict(열=["진단에서 가져온 숫자", "값"], 행=[
                       ["단가 할인 (대상 40곳, 주문 비중 가중, T3-2)", pct(x["gap"], 1)],
                       ["할인 전 / 할인 반영 매출총이익률", f"{pct(x['ch_gpm'], 2, False)} / {pct(x['ch_gpm_net'], 2, False)}"],
                       ["장려금 몫 (원가 상승 전 2024H1)", pct(config()["share"], 1, False)],
                       ["판관비 ÷ 매출 (직거래 손익계산서)", pct(x["opex"], 1, False)]]), 표3=None, 그래프=None,
                   근거=[dict(코드="T3-2", 등급="확정"), dict(코드="T0-1", 등급="확정"), dict(코드="T2-4", 등급="확정")],
                   핵심=[f"현행: 장려금과 단가 할인을 합친 총 혜택이 매출총이익의 {pct(cur['total_benefit'], 1, False)} — 판관비 전에 {pct(cur['real_cm'], 1, False)}만 남음.",
                         f"추천 {rec['key']}: 기본율 {pct(rec['base_rate'], 2, False)}(G-01도 같은 율), 총 혜택 {pct(rec['total_benefit'], 1, False)}, 연 절감 {_won(rec['annual_saving'])}, "
                         f"대리점 판관비가 직거래의 {pct(rec['breakeven_opex'], 0, False)}까지 들어도 손해 아님.",
                         f"②·③은 새 산식이 아니라 몫을 낮춘 것과 같음: 할인 전 이익 기준으로 환산하면 ② {pct(two['equiv_share'], 1, False)}, ③ {pct(three['equiv_share'], 1, False)} "
                         f"(몫 55.7%는 원래 할인 전 이익으로 잰 값). 그래서 할인은 '몫을 고를 때 총 혜택을 함께 보는' 방식으로 반영 → ① 추천.",
                         "C안 원문과 ①의 기본율은 같고 차이는 성장 가산의 계절 보정뿐 — 계절 지수를 빼면 가산 대상이 2곳 → 13곳(가산 총액 상한 3%에 걸림)."],
                   주의=["연 절감 = 반기 × 2, 실적 반응 없음(0) 가정", "단가 할인이 2024H1과 지금 같다고 봄(T3-2는 24달 중 20~22달 할인)",
                         "보류는 지급 시점 이동이라 절감이 아님", "G-01은 정황이며 부정 판단 아님, 소명 필요(M6)"]))
    for k, i in enumerate(r["항목"], start=3):
        ps.append(dict(번호=k, 종류="기준", 제목=f"{i['항목']} — {i['상태']}", 답하는질문=i["기준"], 표=None, 표2=None, 표3=None, 그래프=None,
                       근거=[dict(코드=e["코드"], 등급=e["등급"]) for e in i["근거"]],
                       핵심=[f"왜: {i['이유']}", f"C안과: {i['C안과']}"]
                       + [f"{e['코드']} ({e['등급']}): {e['방향']}" for e in i["근거"] if e["등급"] in ("확정", "가설")][:3],
                       주의=["근거 카드 등급: " + ", ".join(f"{e['코드']} {e['등급']}" for e in i["근거"])]))
    ps.append(dict(번호=len(ps) + 1, 종류="기준", 제목="경영진이 고를 숫자 · 현업에 물을 것", 답하는질문="결정과 확인이 남은 것",
                   표=dict(열=["경영진이 고를 숫자"], 행=[[p] for p in r["고를숫자"]]),
                   표2=dict(열=["현업 질문", "답이 올 때까지 가정"], 행=[[q["질문"], q["가정"]] for q in r["현업질문"]]), 표3=None, 그래프=None,
                   근거=[], 핵심=["숫자는 모두 바꿀 수 있는 설정값(w07/criteria_agent.json) — 경영진이 고르면 같은 계산으로 다시 나옴."],
                   주의=[r["원칙"]]))
    return ps


def report_md(r: dict) -> str:
    L = ["# 대리점 판매장려금 지급 기준안 (지급기준 에이전트 출력, 자동 생성)", "",
         "> `python -m w07.criteria_agent`로 다시 만든다. 손으로 고치지 않는다. 상태: **안**(경영진 결정 전).",
         f"> {r['원칙']}", f"> 범위: {r['범위']}", "", "## 1. 기준 항목", "",
         "| 항목 | 상태 | 기준 | C안과 다른 점 | 근거 카드 |", "|---|---|---|---|---|"]
    for i in r["항목"]:
        L.append(f"| {i['항목']} | {i['상태']} | {i['기준']} | {i['C안과']} | " + ", ".join(f"{e['코드']} {e['등급']}" for e in i["근거"]) + " |")
    t = panels(r)[1]
    L += ["", "## 2. 기본율 선택지", "", "| " + " | ".join(t["표"]["열"]) + " |", "|" + "---|" * len(t["표"]["열"])]
    L += ["| " + " | ".join(str(c) for c in row) + " |" for row in t["표"]["행"]]
    L += [""] + [f"- {k}" for k in t["핵심"]] + [f"- 주의: {w}" for w in t["주의"]]
    L += ["", "## 3. 항목별 근거", ""]
    for i in r["항목"]:
        L += [f"### {i['항목']} — {i['상태']}", "", f"- 기준: {i['기준']}", f"- 왜: {i['이유']}", f"- C안과: {i['C안과']}"]
        L += [f"- {e['코드']} ({e['등급']}): {e['질문']} → {e['방향']}" for e in i["근거"]]
        L.append("")
    L += ["## 4. 경영진이 고를 숫자", ""] + [f"{k}. {p}" for k, p in enumerate(r["고를숫자"], 1)]
    L += ["", "## 5. 현업에 물을 것", ""] + [f"- {q['질문']} — 가정: {q['가정']}" for q in r["현업질문"]]
    return "\n".join(L) + "\n"


def write(out_dir: Optional[Path] = None, day: Optional[str] = None, cards: Optional[dict] = None) -> dict:
    from . import diag_panels_html as H
    out_dir = Path(out_dir or Path(__file__).resolve().parents[1] / "docs")
    day = day or dt.date.today().strftime("%Y%m%d")
    r = run(cards)
    ps = panels(r)
    files = dict(화면=out_dir / f"지급기준안_화면_{day}.html", 문서=out_dir / f"지급기준안_에이전트_{day}.md")
    out_dir.mkdir(parents=True, exist_ok=True)
    files["화면"].write_text(H.page(ps, "지급 기준안 (에이전트)"), encoding="utf-8")
    files["문서"].write_text(report_md(r), encoding="utf-8")
    return dict(files=files, result=r, panels=ps)


if __name__ == "__main__":  # pragma: no cover
    import sys
    w = write(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    for k, p in w["files"].items():
        print(f"{k} → {p}")
