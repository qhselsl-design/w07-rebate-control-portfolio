"""지급 기준 후보 에이전트 (12/08, 사용자: '방안 2 — 진단을 바탕으로 쪼개서 C안처럼 복잡한 규칙도 후보를 만들 수 있게').

    python -m w07.criteria_candidates [출력 폴더]      (기본: docs → 지급기준후보_예상화면_YYYYMMDD.html)

1) 규칙 조각: 지급 기준을 조각 4개로 쪼갬 — 기본율 · 성장 가산 · 수익성 상한 · 연체 보류. 조각마다 고를 수 있는 값의 범위와
   관련 진단 카드가 정해져 있다. 조각을 모으면 C안 같은 복합 규칙이 된다 (C안 = 이익 연동 55.7% + 가산 10% + 상한 65% + 30일 보류).
2) AI 제안: 진단 결과(판별 요약 + 카드 등급·방향)를 받아 후보 3~5개를 조각 조합으로 낸다. 후보마다 근거 카드·이유, 하나는 추천.
3) 검증: 값 범위, 없는 카드 코드, C안에서 바꾼 조각은 그 조각의 확정·가설 카드를 근거로 대야 함, 이유 속 숫자, 금지 낱말, 추천 1개.
   떨어지거나 AI를 못 부르면 규칙 후보(진단 등급에서 만든 예시)로 대신한다.
4) 계산: 후보마다 C안과 같은 계산 함수(w07.policy)로 연 절감·총 혜택·실질 공헌이익·성장 가산·보류를 낸다 — AI는 숫자를 만들지 않음.
범위: 지급 기준만 (통제 제외). 원칙: AI는 후보·추천, 결정은 경영진(M1). G-01은 정황이며 부정 판단 아님, 소명 필요(M6).
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any, Callable, Optional

from . import ai, config, policy
from . import criteria_agent as ca, diag_agent as da

PROMPT_VERSION = "k1-20261208"
BANNED = ("승인자", "계좌", "관련자", "인계 누락", "부정행위", "횡령", "착복", "조작했")
GRADE_OK = ("확정", "가설")

# ---------------------------------------------------------------- 규칙 조각
# 값: (최소, 최대) 또는 고를 수 있는 목록. C안: C안 원문 값. 카드: 이 조각을 바꿀 때 근거로 댈 수 있는 진단 카드.
BLOCKS: dict[str, dict] = {
    "기본율": dict(
        설명="모든 대상에 같은 기본 장려율. 방식에 따라 매출총이익률에 연동하거나 매출의 고정 비율. 몫은 기준 이익에 따라 뜻이 다름 — "
             "같은 몫이라도 할인 반영 이익이나 총 혜택에 대면 할인 전 이익 기준으로는 더 낮은 몫과 같음",
        값={"방식": ["이익 연동", "할인 반영 이익 연동", "총 혜택 연동", "매출 정률"], "몫": (0.40, 0.65), "정률": (0.08, 0.13)},
        C안={"방식": "이익 연동", "몫": 0.557},
        카드=["T0-1", "T0-2", "T0-3", "T1-1", "T1-3", "T3-2", "T4-1", "T4-2", "T4-4", "T7-3"]),
    "성장 가산": dict(
        설명="직전 분기보다 시장(분기 0.83%) + 여유 3%p를 넘게 큰 실적에 가산율만큼 더 줌. 가산 총액은 기본 장려금의 일정 % 이하",
        값={"가산율": (0.0, 0.25), "계절 보정": [True, False], "총액 상한": (0.0, 0.10)},
        C안={"가산율": 0.10, "계절 보정": True, "총액 상한": 0.03},
        카드=["T2-4", "T2-2", "T4-1", "T5-3", "T5-1"]),
    "수익성 상한": dict(
        설명="기본 + 가산 ≤ 매출총이익의 일정 몫",
        값={"상한 몫": (0.50, 0.75)},
        C안={"상한 몫": 0.65},
        카드=["T0-1", "T0-2", "T0-3", "T1-3"]),
    "연체 보류": dict(
        설명="약정일 지나 며칠 넘게 연체한 잔액이 있으면 연체액 한도로 지급 보류 (지급 시점 이동, 절감 아님). "
             "0 = 약정일 지난 연체 전체를 보류(가장 엄격), 30 = 30일 넘은 것만, 90 = 90일 넘은 것만 — '보류 없음'은 고를 수 없음",
        값={"보류 일수": [0, 30, 90]},
        C안={"보류 일수": 30},
        카드=["T6-1", "T6-2", "T6-3"]),
}
HOW = {"이익 연동": "c", "할인 반영 이익 연동": "net", "총 혜택 연동": "total"}
NOT_BLOCKS = [("장려율 구간 차등", "T4-1·T4-4: 장려율을 올려도 실적이 늘지 않고 몰림은 실적 몰림 그대로 → 조각으로 두지 않음"),
              ("제품 가중", "T5-1 확정이나 정산 실적에 제품 구분이 없어 적용할 자료 없음 → 자료가 생기면 조각 추가"),
              ("대상 선정", "근거가 모두 판단 보류·현업 질문 → 지금 대상 40곳 그대로")]


def policy_of(c: dict, x: dict) -> policy.Policy:
    """후보(조각 조합) → 계산 엔진의 Policy."""
    b, g, cap, h = c["기본율"], c["성장 가산"], c["수익성 상한"], c["연체 보류"]
    share = b.get("몫", policy.SHARE)
    if b["방식"] == "매출 정률":
        rate = b["정률"]
    elif b["방식"] == "이익 연동":
        rate = None                                   # 엔진이 이익률 × 몫으로 (이익 연동 표시 유지)
    else:
        rate = ca.base_rate(HOW[b["방식"]], share, x)
    return policy.Policy(share=share, base_rate=rate, bonus_rate=g["가산율"], season=policy.SEASON_Q1Q2 if g["계절 보정"] else 1.0,
                         bonus_pool_cap=g["총액 상한"], cap_share=cap["상한 몫"], hold_days=h["보류 일수"], label=c["이름"])


def changed(c: dict) -> list[str]:
    """C안 원문에서 바뀐 조각."""
    return [k for k, s in BLOCKS.items() if any(c[k].get(f) != v for f, v in s["C안"].items())]


# ---------------------------------------------------------------- 입력 (진단 결과)

def facts(cards: dict, panels: Optional[list[dict]] = None, blind: bool = False) -> dict:
    """blind=True: C안 값을 빼고 진단만 — C안 맥락 없이도 후보를 만드는지 보는 블라인드 시험용 (사용자 12/08)."""
    keep = ("코드", "주제", "등급", "근거강도", "방향", "기준항목")
    return dict(
        진단요약=[dict(분석=p["제목"], 결과=p["요약"]["글"], 코드=p["요약"]["코드"], 등급=p["요약"]["등급"]) for p in (panels or []) if p.get("요약")],
        카드=[{k: c[k] for k in keep} for c in cards.values() if c["등급"] in GRADE_OK],
        기준숫자=base_facts(cards),
        조각={k: dict(설명=s["설명"], 값={f: (list(v) if isinstance(v, (tuple, list)) else v) for f, v in s["값"].items()},
                    카드=s["카드"]) | ({} if blind else dict(C안=s["C안"])) for k, s in BLOCKS.items()},
        조각이_아닌_것=[dict(항목=a, 이유=b) for a, b in NOT_BLOCKS])


def base_facts(cards: dict) -> dict:
    """진단 엔진이 낸 기준 숫자 (12/08 1차 블라인드: 몫을 고를 기준점이 입력에 없었음 → 반기별 부담 추이를 넣음). C안 값 아님."""
    b = policy.diagnosis()["burden"]
    x = ca.inputs(cards)
    return {"지금 평균 장려율 (장려금 ÷ 실적)": da.pct(b["current_rate"], 2, False),
            "반기별 매출총이익률과, 지금 장려율일 때 장려금 ÷ 매출총이익": {h["half"]: f"{da.pct(h['gpm'], 1, False)} → {da.pct(h['fixed_rebate_to_gp'], 1, False)}"
                                                         for h in b["halves"]},
            "대상 대리점 단가 할인 (직거래 대비)": da.pct(x["gap"], 1),
            "채널 매출총이익률 할인 전 / 할인 반영": f"{da.pct(x['ch_gpm'], 2, False)} / {da.pct(x['ch_gpm_net'], 2, False)}"}


SYSTEM = """당신은 화장품 제조사 대리점 판매장려금의 지급 기준 후보를 설계하는 보조자입니다. 쉬운 한국어 합쇼체로 씁니다.
받은 '진단요약'과 '카드'(확정·가설만)를 근거로, '조각'(기본율 · 성장 가산 · 수익성 상한 · 연체 보류)을 조합해 후보 3~5개를 냅니다.
규칙:
1) 후보마다 네 조각의 값을 모두 정합니다. 값은 각 조각 '값'의 범위·목록 안에서만 고릅니다. 기본율 방식이 '매출 정률'이면 '정률'을, 아니면 '몫'을 씁니다.
2) C안 값에서 바꾼 조각은 그 조각의 '카드' 목록 안에서 확정·가설 카드를 근거로 댑니다. 진단에 근거가 없으면 C안 값을 그대로 둡니다.
3) 후보끼리 서로 다른 생각을 담습니다 (예: 진단 반영 최소 변경, 성장에 돈을 옮기기, 할인까지 묶어 부담 줄이기). 같은 후보를 되풀이하지 않습니다.
4) 이유에는 숫자를 쓰지 않습니다 — 숫자는 계산 엔진이 냅니다. 가설 카드에 기댄 이유는 "~일 수 있어"로 씁니다.
5) 추천은 하나만 '추천': true. 추천 이유를 씁니다. 결정은 경영진이 합니다.
6) 통제 내용(승인·계좌·관련자)과 부정 단정 낱말은 쓰지 않습니다. G-01은 정황이며 부정 판단이 아닙니다.
답: {"후보": [{"이름", "생각", "기본율": {"방식", "몫"|"정률"}, "성장 가산": {"가산율", "계절 보정", "총액 상한"}, "수익성 상한": {"상한 몫"},
     "연체 보류": {"보류 일수"}, "근거": ["T…"], "이유", "추천"}]}"""

SCHEMA = {"type": "object", "properties": {"후보": {"type": "array", "items": {"type": "object", "properties": {
    "이름": {"type": "string"}, "생각": {"type": "string"},
    "기본율": {"type": "object", "properties": {"방식": {"type": "string"}, "몫": {"type": "number"}, "정률": {"type": "number"}}, "required": ["방식"]},
    "성장 가산": {"type": "object", "properties": {"가산율": {"type": "number"}, "계절 보정": {"type": "boolean"}, "총액 상한": {"type": "number"}},
              "required": ["가산율", "계절 보정", "총액 상한"]},
    "수익성 상한": {"type": "object", "properties": {"상한 몫": {"type": "number"}}, "required": ["상한 몫"]},
    "연체 보류": {"type": "object", "properties": {"보류 일수": {"type": "integer"}}, "required": ["보류 일수"]},
    "근거": {"type": "array", "items": {"type": "string"}}, "이유": {"type": "string"}, "추천": {"type": "boolean"}},
    "required": ["이름", "생각", "기본율", "성장 가산", "수익성 상한", "연체 보류", "근거", "이유", "추천"]}}}, "required": ["후보"]}


# ---------------------------------------------------------------- 규칙 후보 (AI 없이 · 진단 등급에서)

def template(cards: dict) -> list[dict]:
    """AI를 못 부를 때: 진단 카드 등급이 허락하는 만큼만 C안을 바꾼 후보들."""
    ok = lambda k: cards.get(k, {}).get("등급") in GRADE_OK          # noqa: E731
    season_on = not ok("T2-4")                                       # T2-4 확정·가설 → 계절 보정 뺌
    base = lambda **b: {"방식": "이익 연동", "몫": 0.557} | b           # noqa: E731
    g = lambda r=0.10, cap=0.03: {"가산율": r, "계절 보정": season_on, "총액 상한": cap}   # noqa: E731
    out = [dict(이름="가. 진단 반영 C안", 생각="C안 틀을 그대로 두고 진단이 확정한 것만 고침",
                기본율=base(), **{"성장 가산": g(), "수익성 상한": {"상한 몫": 0.65}, "연체 보류": {"보류 일수": 30}},
                근거=["T0-1", "T1-3", "T2-4"], 추천=True,
                이유="장려금이 이익을 더 가져가는 것은 확정이라 이익 연동을 지키고, 직거래 계절로 대리점 성장을 보정하면 안 된다는 것도 확정이라 계절 보정만 뺌. "
                     "몫을 바꿀 근거는 진단에 없어 그대로 둠")]
    if ok("T4-1"):
        out.append(dict(이름="나. 성장 쪽으로 옮기기", 생각="기본율을 조금 낮추고 아낀 돈을 성장 가산으로",
                        기본율=base(몫=0.50), **{"성장 가산": g(0.20, 0.08), "수익성 상한": {"상한 몫": 0.65}, "연체 보류": {"보류 일수": 30}},
                        근거=["T4-1", "T2-4", "T0-1"], 추천=False,
                        이유="장려율을 올려도 실적이 늘지 않을 수 있어, 모두에게 주는 기본율보다 시장보다 더 큰 성장에 주는 몫을 키움"))
    if ok("T3-2"):
        out.append(dict(이름="다. 할인까지 묶기", 생각="단가 할인을 장려금과 한 주머니로 보고 총 혜택을 몫에 맞춤",
                        기본율=base(방식="총 혜택 연동"), **{"성장 가산": g(), "수익성 상한": {"상한 몫": 0.65}, "연체 보류": {"보류 일수": 30}},
                        근거=["T3-2", "T0-1", "T2-4"], 추천=False,
                        이유="대리점은 장려금에 더해 단가 할인도 받는 것이 확정이라, 장려금과 할인을 합친 혜택이 이익의 같은 몫을 넘지 않게 함"))
    if ok("T6-1"):
        out.append(dict(이름="라. 연체에 엄격하게", 생각="가.에 연체 보류만 더 엄격하게",
                        기본율=base(), **{"성장 가산": g(), "수익성 상한": {"상한 몫": 0.65}, "연체 보류": {"보류 일수": 0}},
                        근거=["T6-1", "T2-4", "T0-1"], 추천=False,
                        이유="연체가 있는 곳에 장려금을 먼저 주는 것은 회수 위험을 키울 수 있어, 약정일이 지난 연체가 있으면 바로 보류"))
    return out


# ---------------------------------------------------------------- 검증

def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


SYSTEM_BLIND = SYSTEM.replace(
    "2) C안 값에서 바꾼 조각은 그 조각의 '카드' 목록 안에서 확정·가설 카드를 근거로 댑니다. 진단에 근거가 없으면 C안 값을 그대로 둡니다.",
    "2) 조각마다 값을 고른 근거로, 그 조각의 '카드' 목록 안에서 확정·가설 카드를 하나 이상 댑니다.").replace(
    "(예: 진단 반영 최소 변경, 성장에 돈을 옮기기, 할인까지 묶어 부담 줄이기)", "")


def check(cands: list[dict], cards: dict, blind: bool = False) -> dict:
    problems = []
    if not 3 <= len(cands) <= 5:
        problems.append(f"후보 수 {len(cands)}개 (3~5개)")
    if sum(bool(c.get("추천")) for c in cands) != 1:
        problems.append("추천이 하나가 아님")
    seen = set()
    for c in cands:
        n = c.get("이름", "?")
        for k, s in BLOCKS.items():
            blk = c.get(k)
            if not isinstance(blk, dict):
                problems.append(f"{n}: 조각 '{k}' 없음")
                continue
            for f, rng in s["값"].items():
                if k == "기본율" and ((f == "정률") != (blk.get("방식") == "매출 정률")):
                    continue                                   # 정률은 매출 정률일 때만, 몫은 아닐 때만
                v = blk.get(f)
                if isinstance(rng, tuple):
                    if _num(v) is None or not rng[0] - 1e-9 <= v <= rng[1] + 1e-9:
                        problems.append(f"{n}: {k}·{f} 값 {v} 범위 밖 ({rng[0]}~{rng[1]})")
                elif v not in rng:
                    problems.append(f"{n}: {k}·{f} 값 {v} 목록 밖")
        if any(p.startswith(n) for p in problems):
            continue
        sig = json.dumps([c[k] for k in BLOCKS], ensure_ascii=False, sort_keys=True)
        if sig in seen:
            problems.append(f"{n}: 다른 후보와 같은 조합")
        seen.add(sig)
        cited = c.get("근거") or []
        bad = [k for k in cited if k not in cards]
        if bad:
            problems.append(f"{n}: 없는 카드 {', '.join(bad)}")
        for k in (list(BLOCKS) if blind else changed(c)):      # 블라인드: 기준선(C안)이 없으니 모든 조각에 근거
            if not any(x in BLOCKS[k]["카드"] and cards.get(x, {}).get("등급") in GRADE_OK for x in cited):
                problems.append(f"{n}: '{k}'" + ("의 값에" if blind else "을 C안에서 바꿨는데") + " 그 조각의 확정·가설 카드 근거가 없음")
        text = f"{c.get('이름', '')} {c.get('생각', '')} {c.get('이유', '')}"
        if re.search(r"\d+(?:\.\d+)?\s*%", text):
            problems.append(f"{n}: 이유에 숫자(%) — 숫자는 계산 엔진이 냄")
        hit = [w for w in BANNED if w in text]
        if hit:
            problems.append(f"{n}: 쓰지 않는 낱말 {', '.join(hit)}")
    return dict(ok=not problems, problems=problems)


# ---------------------------------------------------------------- 실행

def propose(cards: dict, panels: Optional[list[dict]] = None, call: Optional[Callable[..., Any]] = None) -> dict:
    """후보 제안. call을 주면 그 함수로(테스트), Gemini 모드면 Gemini로, 아니면 규칙 후보."""
    f = facts(cards, panels)
    cands, source, note = None, "", ""
    if call is None and config.AI_MODE == "gemini":
        call = ai._call
        model = f"Gemini {config.GEMINI_MODEL}"
        from . import verify
        path = config.AI_CACHE_DIR / f"{verify.cache_key('지급 기준 후보', dict(f, _prompt=PROMPT_VERSION), model)}.json"
        if path.exists():
            call, source = (lambda *a, **k: json.loads(path.read_text(encoding="utf-8"))["answer"]), "Gemini(저장한 답)"
    else:
        path = None
    if call is not None:
        try:
            got = call(SYSTEM, json.dumps(f, ensure_ascii=False, default=str), SCHEMA)
            cands, source = list(got["후보"]), source or "AI"
        except Exception as e:  # noqa: BLE001 — 실패하면 규칙 후보로
            note = f"AI 호출 실패({type(e).__name__}) → 규칙 후보로 대신"
        if cands is not None:
            chk = check(cands, cards)
            if not chk["ok"]:
                note, cands = "AI 후보가 검증에 떨어짐(" + "; ".join(chk["problems"][:3]) + ") → 규칙 후보로 대신", None
            elif path is not None and not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"kind": "지급 기준 후보", "prompt": PROMPT_VERSION, "answer": {"후보": cands}}, ensure_ascii=False, indent=1),
                                encoding="utf-8")
    if cands is None:
        cands, source = template(cards), "규칙 후보(AI 없이)"
    return dict(후보=cands, source=source, note=note, check=check(cands, cards), inputs=f)


def run(cards: Optional[dict] = None, call: Optional[Callable[..., Any]] = None) -> dict:
    from . import diag_panels
    cards = cards or {c["코드"]: c for c in da.run(discover=False)["카드"]}
    ps = diag_panels.panels(cards)
    pr = propose(cards, ps, call)
    x = ca.inputs(cards)
    opts = [(dict(key="현행", name="재량 지급"), policy.Policy(current=True, label="현행")),
            (dict(key="C안", name="C안 원문"), policy.Policy(label="C안 원문"))]
    opts += [(dict(key=c["이름"].split(".")[0], name=c["이름"], recommend=bool(c.get("추천"))), policy_of(c, x)) for c in pr["후보"]]
    rows = ca.measure(x, opts)
    cur = rows[0]
    for z in rows[2:]:                                     # 계산 뒤 점검: 현행보다 나빠지는 후보는 주의
        z["주의"] = [m for m, bad in (("총 혜택이 현행보다 큼", z["total_benefit"] > cur["total_benefit"]),
                                    ("실질 공헌이익이 현행보다 작음", z["real_cm"] < cur["real_cm"])) if bad]
    return dict(제안=pr, 결과=rows, 입력=x, 카드=cards,
                원칙="AI는 진단을 읽어 후보를 조각 조합으로 제안·추천할 뿐, 숫자는 계산 엔진, 확정은 경영진(M1). G-01은 정황, 소명 필요(M6).")


# ---------------------------------------------------------------- 화면 판 (진단 화면과 같은 모양)

def _blk(c: dict) -> list[str]:
    b, g = c["기본율"], c["성장 가산"]
    base = f"{b['방식']} · 정률 {da.pct(b['정률'], 2, False)}" if b["방식"] == "매출 정률" else f"{b['방식']} · 몫 {da.pct(b['몫'], 1, False)}"
    return [base, f"가산율 {da.pct(g['가산율'], 0, False)} · 계절 보정 {'있음' if g['계절 보정'] else '없음'} · 총액 상한 {da.pct(g['총액 상한'], 0, False)}",
            f"이익의 {da.pct(c['수익성 상한']['상한 몫'], 0, False)}", f"{c['연체 보류']['보류 일수']}일 초과" if c["연체 보류"]["보류 일수"] else "연체 전체"]


def panels(r: dict) -> list[dict]:
    pr, rows, cards = r["제안"], r["결과"], r["카드"]
    cands = pr["후보"]
    rec = next(c for c in cands if c.get("추천"))
    C = dict(이름="C안 원문", **{k: s["C안"] for k, s in BLOCKS.items()})
    ps = [dict(번호=1, 종류="기준", 제목="규칙 조각 — 지급 기준을 쪼갠 것", 답하는질문="후보는 이 조각을 조합해 만듦 (C안 = 네 조각의 한 조합)",
               표=dict(열=["조각", "하는 일", "고를 수 있는 값", "C안 원문", "근거로 댈 진단 카드"],
                      행=[[k, s["설명"], " / ".join(f"{f} {v[0]:g}~{v[1]:g}" if isinstance(v, tuple) else f"{f} {'·'.join(map(str, v))}" for f, v in s["값"].items()),
                          _blk(C)[i], ", ".join(f"{x} {cards[x]['등급']}" for x in s["카드"] if x in cards)] for i, (k, s) in enumerate(BLOCKS.items())]),
               표2=dict(열=["조각으로 두지 않은 것", "이유"], 행=[list(t) for t in NOT_BLOCKS]), 표3=None, 그래프=None, 근거=[],
               핵심=["조각 값과 근거 카드 목록은 정해 두고, 조합은 AI가 진단을 보고 고름 → 검증 → 계산 엔진이 숫자를 냄.",
                     "C안에서 바꾼 조각은 그 조각의 확정·가설 카드를 근거로 대야 검증을 통과함 (판단 보류 카드로는 못 바꿈)."],
               주의=[f"후보 작성: {pr['source']}" + (f" ({pr['note']})" if pr["note"] else ""), "통제 쪽 내용(그룹 판정·승인 한도)은 다루지 않음 — 지급 기준만"])]
    ps.append(dict(번호=2, 종류="기준", 강조=True, 제목="AI가 만든 후보", 답하는질문="진단을 바탕으로 어떤 조합들을 냈나?",
                   표=dict(열=["후보", "생각", "기본율", "성장 가산", "수익성 상한", "연체 보류", "C안에서 바꾼 조각"],
                          행=[[c["이름"] + (" (AI 추천)" if c.get("추천") else ""), c["생각"], *_blk(c), ", ".join(changed(c)) or "없음"] for c in cands]),
                   표2=None, 표3=None, 그래프=None,
                   근거=[dict(코드=x, 등급=cards[x]["등급"]) for x in rec["근거"] if x in cards],
                   핵심=[f"AI 추천: {rec['이름']} — {rec['이유']}"] + [f"{c['이름']}: {c['이유']}" for c in cands if not c.get("추천")],
                   주의=["검증 통과" if pr["check"]["ok"] else "검증 문제: " + "; ".join(pr["check"]["problems"][:3]), r["원칙"]]))
    cols = ["후보", "기본율", "할인 전 이익 기준 몫", "평균 장려율", "장려금 ÷ 매출총이익", "총 혜택 ÷ 매출총이익", "실질 공헌이익률 (판관비 전)", "연 절감", "성장 가산 (곳 수)",
            "6월분 보류 (곳 수)", "계산 뒤 점검"]
    won = lambda v: da.won(v) if v is not None else "—"    # noqa: E731
    t = [[z["name"] + (" (AI 추천)" if z.get("recommend") else ""), da.pct(z["base_rate"], 2, False) if z["base_rate"] is not None else "재량",
          da.pct(z["equiv_share"], 1, False) if z["equiv_share"] is not None else "—",
          da.pct(z["avg_rate"], 2, False), da.pct(z["burden"], 1, False), da.pct(z["total_benefit"], 1, False), da.pct(z["real_cm"], 1, False),
          "—" if z["current"] else won(z["annual_saving"]), "—" if z["current"] else f"{won(z['bonus'])} ({z['bonus_n']}곳)",
          f"{won(z['june_hold'])} ({z['june_hold_n']}곳)", ", ".join(z.get("주의", [])) or ("기준" if z["current"] or z["key"] == "C안" else "문제 없음")]
         for z in rows]
    rz = next(z for z in rows if z.get("recommend"))
    ps.append(dict(번호=3, 종류="기준", 제목="후보별 결과 (계산 엔진)", 답하는질문="각 후보를 C안과 같은 계산으로 돌리면?",
                   표=dict(열=cols, 행=t), 표2=None, 표3=None, 그래프=None, 근거=[dict(코드="T3-2", 등급=cards["T3-2"]["등급"]), dict(코드="T0-1", 등급=cards["T0-1"]["등급"])],
                   핵심=[f"추천 {rz['name']}: 연 절감 {won(rz['annual_saving'])}, 총 혜택 {da.pct(rz['total_benefit'], 1, False)} (현행 {da.pct(rows[0]['total_benefit'], 1, False)}), "
                         f"성장 가산 {rz['bonus_n']}곳.",
                         "숫자는 모두 w07.policy 계산 — AI가 쓴 숫자 없음. 연 절감 = 반기 × 2, 실적 반응 없음 가정."],
                   주의=["보류는 지급 시점 이동이라 절감이 아님", "G-01은 정황이며 부정 판단 아님, 소명 필요(M6)"]))
    return ps


def write(out_dir: Optional[Path] = None, day: Optional[str] = None, call=None) -> dict:
    from . import diag_panels_html as H
    out_dir = Path(out_dir or Path(__file__).resolve().parents[1] / "docs")
    day = day or dt.date.today().strftime("%Y%m%d")
    r = run(call=call)
    path = out_dir / f"지급기준후보_예상화면_{day}.html"
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(H.page(panels(r), "지급 기준 후보 (AI 에이전트) — 예상 화면"), encoding="utf-8")
    return dict(file=path, result=r)


if __name__ == "__main__":  # pragma: no cover
    import sys
    w = write(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print("화면 →", w["file"], "· 후보 작성:", w["result"]["제안"]["source"], w["result"]["제안"]["note"])
