"""지급 기준 후보 에이전트 (12/08).

    python -m w07.criteria_candidates [출력 폴더]                 → 지급기준후보_예상화면_YYYYMMDD.html
    python -m w07.criteria_candidates step 상태.json [답.json]     → 밖의 AI가 한 차례씩 진행 (블라인드 시험)

사용자 12/08: '진단을 조각내서 지급 기준을 만든다' · '사용자는 기존 안을 모르므로 화면에 기존 안 이야기가 나오면 안 된다'.
1) 진단 조각: 진단 결과(카드) 하나하나에서 규칙 조각을 만든다 — 예: '장려율이 매출에 고정돼 원가가 오르면 부담이 커짐'
   → '기본율을 매출총이익에 연동'. 조각마다 근거 카드·규칙·정할 값이 있고, 근거 카드 등급으로 쓸 수 있는지가 정해진다
   (확정 → 근거 확실, 가설만 → 근거 약함, 그 밖 → 못 씀).
2) 에이전트: AI가 진단(판별 요약·카드·기준 숫자·조각)을 읽고, 조각을 골라 값을 정한 후보를 낸다. 계산 도구로 결과를 보고 고치다
   스스로 끝낸다(계산 최대 4·차례 최대 8). 끝낼 조건: 검증 통과 · 최종 후보 모두 계산해 본 것 · 추천안이 현행보다 총 혜택↓·실질 공헌이익↑.
3) 검증: 고른 조각만 값을 가짐 · 값 범위 · 쓸 수 없는 조각 금지 · 이유 속 숫자 · 금지 낱말 · 추천 1개.
4) 숫자는 모두 계산 엔진(w07.policy)이 낸다. AI가 없으면 규칙 에이전트가 같은 고리를 돈다.
범위: 지급 기준만 (통제 제외). 원칙: AI는 후보·추천, 결정은 경영진(M1). G-01은 정황이며 부정 판단 아님, 소명 필요(M6).
"""
from __future__ import annotations

import datetime as dt
import json
import time
import re
from pathlib import Path
from typing import Any, Callable, Optional

from . import ai, config, policy
from . import criteria_agent as ca, diag_agent as da

PROMPT_VERSION = "p6-20261209"  # p6: 팀원 1206_full과 합침, 평균 감소 20%는 경영진 목표 기본값  # p5: 빠진 확실한 조각 엔진 재시험  # p4: 역산·민감도·경영진 목표
BANNED = ("승인자", "계좌", "관련자", "인계 누락", "부정행위", "횡령", "착복", "조작했")
GRADE_OK = ("확정", "가설")
NO_CAP, NO_HOLD = 10.0, 10 ** 6            # 조각을 안 고르면: 상한 없음 (NO_HOLD는 옛 후보 호환용 — 12/09부터 보류는 늘 들어감)
MAX_CUT = 0.20                             # 대리점 장려금 평균 감소 20% 이내 (12/09 팀원 — 제약이 회사 쪽만 있어 깊게 깎을수록 유리했음)
# 12/09 사용자: 20%는 자료 근거가 없는 정책 판단이라 고정 제약이 아니라 '경영진 목표'의 기본값으로 둠 (화면에서 바꾸거나 지울 수 있음)
HOLD_DEFAULT = 30                          # 12/06 결정: 약정일 지나 30일 초과 연체

# ---------------------------------------------------------------- 진단 조각
# 조각 = 진단 결과(카드) → 규칙. 값: 이 조각을 고르면 정해야 하는 값 (범위 또는 목록). 항상: 엔진 구조상 늘 들어가는 조각.
PIECES: list[dict] = [
    dict(이름="같은 식",
         진단="장려율을 올려도 실적이 늘지 않고, 지금은 재량으로 정해 대리점마다 다르며 일부만 동떨어짐. 장려금 몰림은 실적 몰림 그대로",
         카드=["T4-1", "T4-2", "T7-3", "T4-4"], 규칙="모든 대상에 같은 식으로 같은 기본율 — 대리점별·구간별 차등 없음", 값={}, 항상=True),
    dict(이름="이익 연동",
         진단="장려율이 매출에 고정돼 있어 원가·환율이 오르면 장려금이 매출총이익을 더 가져감",
         카드=["T1-3", "T0-2", "T1-1"], 규칙="기본율 = 매출총이익률 × 몫 (반기마다 다시 계산)", 값={"몫": (0.40, 0.65)}),
    dict(이름="할인 합산",
         진단="대상 대리점은 장려금에 더해 같은 제품을 직거래보다 싸게 삼 → 실제 혜택은 장려금 + 단가 할인",
         카드=["T3-2"], 규칙="몫을 잴 이익에 단가 할인을 반영 (할인 반영 이익 또는 장려금+할인 총 혜택 기준)",
         값={"기준 이익": ["할인 반영", "총 혜택"]}, 필요="이익 연동"),
    dict(이름="성장 가산",
         진단="장려율을 올려도 실적이 늘지 않음. 직거래 계절로 대리점 성장을 보정하면 안 됨. 대리점 제품 구성의 시장은 회사보다 느림",
         카드=["T4-1", "T2-4", "T5-3", "T2-2"],
         규칙="더 주는 몫은 직전 분기보다 '대리점 구성 시장 성장 + 여유'를 넘게 큰 실적에만, 계절 보정 없이. 가산 총액은 기본 장려금의 일정 % 이하",
         값={"가산율": (0.0, 0.25), "가산 총액 상한": (0.0, 0.10)}),
    dict(이름="이익 상한",
         진단="장려금과 할인을 주고 나면 채널에 남는 이익이 얇고, 회사 이익률이 업계 평균보다 낮아 장려금을 늘릴 여유가 작음",
         카드=["T0-1", "T0-3"], 규칙="기본 + 가산 ≤ 매출총이익의 일정 몫", 값={"상한 몫": (0.50, 0.75)}),
    dict(이름="연체 보류",
         진단="약정일 지나 30일 넘게 연체한 대리점이 있고, 회수 기간이 업계보다 김",
         카드=["T6-1", "T6-2"], 규칙="약정일 지나 정한 날수를 넘긴 연체 잔액이 있으면 연체액 한도로 지급 보류 (지급 시점 이동, 절감 아님)",
         값={"보류 일수": [0, 30, 90]}, 항상=True,
         값설명="늘 들어감 (12/06 결정 30일). 0 = 약정일 지난 연체 전체를 보류(가장 엄격), 30·90 = 그 날수를 넘긴 것만"),
]
PIECE = {p["이름"]: p for p in PIECES}
ALWAYS = [p["이름"] for p in PIECES if p.get("항상")]


def chosen(c: dict) -> set:
    """후보가 쓰는 조각 = 고른 조각 + 항상 조각."""
    return set(c.get("조각") or []) | set(ALWAYS)
# 조각을 안 고르면 쓰는 값: 기본율은 지금처럼 매출의 고정 비율(정률)
RATE_RANGE = (0.08, 0.13)
NO_PIECE = [("대상 선정 (누구에게 줄지)", ["T3-3", "T3-4", "T8-4"], "대상과 비대상의 차이가 우연 수준이거나 곳 수가 모자람 → 지금 대상 그대로, 곳 수가 늘면 다시"),
            ("제품 가중", ["T5-1", "T8-2"], "제품별 시장 성장 차이는 확실하나 정산 실적에 제품 구분이 없어 적용할 자료 없음 → 자료가 생기면 조각으로")]


def piece_status(p: dict, cards: dict) -> str:
    gs = [cards[k]["등급"] for k in p["카드"] if k in cards]
    return "근거 확실" if "확정" in gs else ("근거 약함 (가설)" if "가설" in gs else "못 씀 (근거 없음)")


def usable(p: dict, cards: dict) -> bool:
    return not piece_status(p, cards).startswith("못 씀")


def with_always(cands: list[dict], cards: dict) -> list[dict]:
    """'항상' 조각(같은 식·연체 보류)을 후보 맨 앞에 채운다 — AI가 빼먹어도 늘 들어가게, 값이 없으면 검증이 돌려보냄 (12/09 실제 Gemini 점검)."""
    al = [p["이름"] for p in PIECES if p.get("항상") and usable(p, cards)]
    return [dict(c, 조각=al + [p for p in c.get("조각") or [] if p not in al]) if isinstance(c, dict) else c for c in cands]


def policy_of(c: dict, x: dict) -> policy.Policy:
    """후보(고른 조각 + 값) → 계산 엔진의 Policy."""
    ps, v = chosen(c), c.get("값") or {}
    share = v.get("몫", policy.SHARE)
    if "이익 연동" in ps:
        how = {"할인 반영": "net", "총 혜택": "total"}.get(v.get("기준 이익")) if "할인 합산" in ps else None
        rate = ca.base_rate(how, share, x) if how else None        # None → 엔진이 이익률 × 몫 (이익 연동)
    else:
        rate = v.get("정률")
    grow = "성장 가산" in ps
    return policy.Policy(share=share, base_rate=rate, season=1.0,
                         bonus_rate=v.get("가산율", 0.0) if grow else 0.0, bonus_pool_cap=v.get("가산 총액 상한", 0.0) if grow else 0.0,
                         cap_share=v.get("상한 몫", NO_CAP) if "이익 상한" in ps else NO_CAP,
                         hold_days=v.get("보류 일수", HOLD_DEFAULT), label=c.get("이름", "?"))


# ---------------------------------------------------------------- 입력 (진단만)

def base_facts(cards: dict) -> dict:
    """진단 엔진이 낸 기준 숫자 — 몫을 고를 때 볼 반기별 부담 추이와 단가 할인."""
    b = policy.diagnosis()["burden"]
    x = ca.inputs(cards)
    return {"지금 평균 장려율 (장려금 ÷ 실적)": da.pct(b["current_rate"], 2, False),
            "반기별 매출총이익률과, 지금 장려율일 때 장려금 ÷ 매출총이익": {h["half"]: f"{da.pct(h['gpm'], 1, False)} → {da.pct(h['fixed_rebate_to_gp'], 1, False)}"
                                                         for h in b["halves"]},
            "대상 대리점 단가 할인 (직거래 대비)": da.pct(x["gap"], 1),
            "채널 매출총이익률 할인 전 / 할인 반영": f"{da.pct(x['ch_gpm'], 2, False)} / {da.pct(x['ch_gpm_net'], 2, False)}"}


def _rng(v) -> Any:
    return list(v) if isinstance(v, (tuple, list)) else v


def facts(cards: dict, panels: Optional[list[dict]] = None, blind: bool = True) -> dict:
    keep = ("코드", "주제", "등급", "근거강도", "방향", "기준항목")
    return dict(
        진단요약=[dict(분석=p["제목"], 결과=p["요약"]["글"], 코드=p["요약"]["코드"], 등급=p["요약"]["등급"]) for p in (panels or []) if p.get("요약")],
        카드=[{k: c[k] for k in keep} for c in cards.values() if c["등급"] in GRADE_OK],
        기준숫자=base_facts(cards),
        조각=[dict(이름=p["이름"], 진단=p["진단"], 카드=p["카드"], 규칙=p["규칙"], 값={f: _rng(v) for f, v in p["값"].items()},
                  쓸수있나=piece_status(p, cards), **({"항상": True} if p.get("항상") else {}), **({"필요": p["필요"]} if p.get("필요") else {}),
                  **({"값설명": p["값설명"]} if p.get("값설명") else {})) for p in PIECES],
        조각을_안_고르면={"이익 연동": f"기본율은 매출의 고정 비율 '정률' ({RATE_RANGE[0]:g}~{RATE_RANGE[1]:g})", "성장 가산": "가산 없음",
                    "이익 상한": "상한 없음"},
        조각으로_못_만든_진단=[dict(항목=a, 이유=b) for a, _, b in NO_PIECE])


SYSTEM = """당신은 화장품 제조사 대리점 판매장려금의 지급 기준 후보를 설계하는 보조자입니다. 쉬운 한국어 합쇼체로 씁니다.
받은 '조각'은 진단 결과 하나하나에서 나온 규칙입니다. 진단요약·카드(확정·가설)·기준숫자를 읽고, 조각을 골라 값을 정해 지급 기준 후보 3~5개를 만듭니다.
규칙:
1) 후보 = {"조각": 고른 조각 이름들, "값": 고른 조각의 값}. '쓸수있나'가 '못 씀'인 조각은 고르지 않습니다. '항상' 조각은 늘 들어가고, 정할 값이 있으면(연체 보류의 보류 일수) 그 값도 넣습니다.
   '필요'가 있는 조각은 그 조각과 함께만 고릅니다. 고르지 않은 조각의 값은 넣지 않습니다. '이익 연동'을 안 고르면 '정률'을 정합니다.
2) 값은 조각의 범위·목록 안에서만 고릅니다. 비율은 소수(예: 0.12)로 씁니다.
3) 후보끼리 서로 다른 생각을 담습니다. 같은 조합을 되풀이하지 않습니다.
4) 이유에는 숫자를 쓰지 않습니다 — 숫자는 계산 엔진이 냅니다. 근거가 약한(가설) 조각에 기댄 이유는 "~일 수 있습니다"로 씁니다. 이유도 합쇼체(~습니다)로 끝냅니다.
5) 추천은 하나만 '추천': true. 결정은 경영진이 합니다.
6) 통제 내용(승인·계좌·관련자)과 부정 단정 낱말은 쓰지 않습니다. G-01은 정황이며 부정 판단이 아닙니다.
후보 형식: {"이름", "생각", "조각": [...], "값": {"몫"|"정률", "기준 이익", "가산율", "가산 총액 상한", "상한 몫", "보류 일수"}, "이유", "추천"}"""

CAND = {"type": "object", "properties": {
    "이름": {"type": "string"}, "생각": {"type": "string"}, "조각": {"type": "array", "items": {"type": "string"}},
    "값": {"type": "object", "properties": {"몫": {"type": "number"}, "정률": {"type": "number"}, "기준 이익": {"type": "string"},
                                          "가산율": {"type": "number"}, "가산 총액 상한": {"type": "number"}, "상한 몫": {"type": "number"},
                                          "보류 일수": {"type": "integer"}}},
    "이유": {"type": "string"}, "추천": {"type": "boolean"}}, "required": ["이름", "생각", "조각", "값", "이유", "추천"]}


# ---------------------------------------------------------------- 규칙 후보 (AI 없이)

def template(cards: dict) -> list[dict]:
    """AI를 못 부를 때: 쓸 수 있는 조각으로 만든 후보. 몫은 원가 상승 전 반기의 부담(기준숫자 맨 앞)."""
    share = round(policy.diagnosis()["burden"]["halves"][0]["fixed_rebate_to_gp"], 3)
    ok = lambda n: usable(PIECE[n], cards)                                     # noqa: E731
    base = ["같은 식", "이익 연동"] + [n for n in ("성장 가산", "이익 상한") if ok(n)] + ["연체 보류"]
    v = lambda **k: {"몫": share, "가산율": 0.10, "가산 총액 상한": 0.03, "상한 몫": 0.65, "보류 일수": 30} | k   # noqa: E731
    trim = lambda ps, d: {f: x for f, x in d.items() if any(f in PIECE[p]["값"] for p in set(ps) | set(ALWAYS))}   # noqa: E731
    out = [dict(이름="가. 진단 기본안", 생각="근거가 있는 조각을 모두 쓰고, 몫은 원가가 오르기 전 수준으로", 조각=base, 값=trim(base, v()), 추천=True,
                이유="장려금이 원가 상승분까지 가져가는 것은 확정이라 이익에 연동하고, 몫은 원가가 오르기 전의 부담으로 되돌림. 더 주는 몫은 계절 보정 없이 "
                     "시장보다 큰 성장에만 주고, 남는 이익이 얇아 상한을 둠. 할인 합산은 근거가 확실하지만 넣으면 모든 대리점의 장려금이 한꺼번에 크게 "
                     "줄어 기본안에서는 빼고 '다.'로 따로 보여 줌")]
    if ok("성장 가산"):
        out.append(dict(이름="나. 성장 쪽으로 옮기기", 생각="기본 몫을 조금 낮추고 아낀 돈을 성장 가산으로", 조각=base,
                        값=trim(base, v(몫=0.50, 가산율=0.20, **{"가산 총액 상한": 0.08})), 추천=False,
                        이유="장려율을 올려도 실적이 늘지 않을 수 있어, 모두에게 주는 기본보다 시장보다 더 큰 성장에 주는 몫을 키움"))
    if ok("할인 합산"):
        ps = base + ["할인 합산"]
        out.append(dict(이름="다. 할인까지 묶기", 생각="장려금과 단가 할인을 한 주머니로 보고 총 혜택을 몫에 맞춤", 조각=ps,
                        값=trim(ps, v(**{"기준 이익": "총 혜택"})), 추천=False,
                        이유="대리점은 장려금에 더해 단가 할인도 받는 것이 확정이라, 둘을 합친 혜택이 이익의 같은 몫을 넘지 않게 함"))
    out.append(dict(이름="라. 연체에 엄격하게", 생각="가.에 연체 보류만 더 엄격하게", 조각=base, 값=trim(base, v(**{"보류 일수": 0})), 추천=False,
                    이유="연체가 있는 곳에 장려금을 먼저 주면 회수 위험이 커질 수 있어, 약정일이 지난 연체가 있으면 바로 보류"))
    return out


# ---------------------------------------------------------------- 검증

SOFT = re.compile(r"다소|조금|약간|온화|완화|완만|부드러")       # 크게 줄어드는 안을 낮춰 부르는 말 (12/09 실제 Gemini 점검)
BANMAL = re.compile(r"(있어|해|야|거든|지)\s*[.!]?\s*$")
NOW_WORD = re.compile(r"현행|지금|기존")                       # 지금 지급은 늘 비교 기준으로 따로 들어감 (12/09 사용자)
SAME_GAP = 0.015                                                 # 결과가 이만큼도 안 다르면 '거의 같은 후보' (12/09 실제 Gemini 점검)
NAME_BAD = re.compile(r"후보\s*\d|[-_/]|^[A-Za-z0-9]")


def _num(v) -> Optional[float]:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def check(cands: list[dict], cards: dict, final: bool = True) -> dict:
    """final=False: 반복 중 '계산' 차례 — 후보 수·추천 규칙은 끝낼 때만 봄."""
    problems = []
    if final and not 3 <= len(cands) <= 5:
        problems.append(f"후보 수 {len(cands)}개 (3~5개)")
    if not final and not 1 <= len(cands) <= 6:
        problems.append(f"한 번에 계산할 후보 {len(cands)}개 (1~6개)")
    if final and sum(bool(c.get("추천")) for c in cands) != 1:
        problems.append("추천이 하나가 아님")
    seen = set()
    for c in cands:
        n, ps, v = c.get("이름", "?"), list(c.get("조각") or []), dict(c.get("값") or {})
        bad = [p for p in ps if p not in PIECE]
        if bad:
            problems.append(f"{n}: 없는 조각 {', '.join(bad)}")
            continue
        for p in ps:
            if not PIECE[p].get("항상") and not usable(PIECE[p], cards):
                problems.append(f"{n}: 근거 없는 조각 '{p}'")
            if PIECE[p].get("필요") and PIECE[p]["필요"] not in ps:
                problems.append(f"{n}: '{p}'은 '{PIECE[p]['필요']}'과 함께만")
        need = {f: r for p in set(ps) | set(ALWAYS) for f, r in PIECE[p]["값"].items()}
        if "이익 연동" not in ps:
            need["정률"] = RATE_RANGE
        for f, r in need.items():
            x = v.get(f)
            if isinstance(r, tuple):
                if _num(x) is None or not r[0] - 1e-9 <= x <= r[1] + 1e-9:
                    problems.append(f"{n}: {f} 값 {x} 범위 밖 ({r[0]:g}~{r[1]:g})")
            elif x not in r:
                problems.append(f"{n}: {f} 값 {x} 목록 밖")
        extra = [f for f in v if f not in need]
        if extra:
            problems.append(f"{n}: 고르지 않은 조각의 값 {', '.join(extra)}")
        sig = _sig(c)
        if sig in seen:
            problems.append(f"{n}: 다른 후보와 같은 조합")
        seen.add(sig)
        if final and NAME_BAD.search(n):
            problems.append(f"{n}: 이름은 경영진이 읽는 짧은 우리말로 (예: '원가 연동 기본안')")
        if final and NOW_WORD.search(n):
            problems.append(f"{n}: '현행·지금·기존'은 지금 지급(비교 기준)에만 씀 — 새 후보 이름에 쓰지 않음")
        if final and c.get("추천"):
            left = [p["이름"] for p in PIECES if not p.get("항상") and piece_status(p, cards) == "근거 확실"
                    and p["이름"] not in ps and p["이름"] not in str(c.get("이유", ""))]
            if left:
                problems.append(f"{n}: 추천안이 근거가 확실한 조각 {', '.join(left)}을 뺌 — 넣거나, 뺀 이유를 이유에 쓰세요")
        if final and BANMAL.search(str(c.get("이유", "")).strip()):
            problems.append(f"{n}: 이유는 합쇼체(~습니다)로")
        text = f"{n} {c.get('생각', '')} {c.get('이유', '')}"
        if not final:          # 글 검사(숫자·금지 낱말)는 끝낼 때만 — 도구 부를 때 차례를 날리지 않게 (12/09 실제 Gemini 점검)
            continue
        if re.search(r"\d+(?:\.\d+)?\s*%", text):
            problems.append(f"{n}: 이유에 숫자(%) — 숫자는 계산 엔진이 냄")
        hit = [w for w in BANNED if w in text]
        if hit:
            problems.append(f"{n}: 쓰지 않는 낱말 {', '.join(hit)}")
    return dict(ok=not problems, problems=problems)


def _sig(c: dict) -> str:
    return json.dumps([sorted(set(c.get("조각") or []) | {p["이름"] for p in PIECES if p.get("항상")}), c.get("값")], sort_keys=True, ensure_ascii=False)


def evidence(c: dict) -> list[str]:
    """후보의 근거 카드 = 고른 조각(+ 항상 조각)의 카드."""
    ps = [p["이름"] for p in PIECES if p.get("항상")] + [p for p in c.get("조각") or [] if p in PIECE]
    return list(dict.fromkeys(k for p in ps for k in PIECE[p]["카드"]))


# ---------------------------------------------------------------- 도구 · 반복 고리

MAX_TURNS, MAX_CALC, MIN_CALC = 12, 6, 2      # MIN_CALC: 첫 계산 뒤 결과를 보고 고친 계산이 한 번은 있어야 끝 (12/09 실제 Gemini 점검)
HARD = (("총 혜택이 현행보다 큼", lambda z, cur: z["total_benefit"] >= cur["total_benefit"]),
        ("실질 공헌이익이 현행보다 작음", lambda z, cur: z["real_cm"] <= cur["real_cm"]))

AGENT_RULES = """
[에이전트 방식] 한 번에 답하지 말고 도구를 쓰며 여러 차례에 걸쳐 후보를 다듬습니다. 차례마다 JSON 하나로 답합니다:
{"생각": 이번 차례에 무엇을 왜 하는지, "행동": "계산" | "영향" | "역산" | "민감도" | "카드" | "끝", "후보": [...] (계산·영향·역산·민감도·끝일 때), "값이름"·"목표"·"목표값" (역산일 때), "코드": [...] (카드일 때)}
- 계산: 후보 1~6개를 계산 엔진에 보냅니다. 다음 차례에 후보마다 할인 전 이익 기준 몫·평균 장려율·총 혜택 ÷ 매출총이익·실질 공헌이익률·연 절감·성장 가산 곳 수·보류 곳 수와 제약 위반·참고를 받습니다.
  계산 결과에는 후보마다 '대리점_영향'(장려금 합계 변화, 대리점별 중앙 변화, 오르는 곳·내리는 곳, 20%넘게_내리는_곳, G-01 변화)도 옵니다.
- 영향: 후보 1~3개(또는 "후보이름")의 대리점별 영향을 자세히 받습니다(가장 많이 내리는 곳 5곳, 오르는 곳 3곳). 계산 횟수에 들지 않습니다.
- 역산: 후보 1개(또는 이미 보낸 후보의 "후보이름")와 "값이름"(몫·정률·가산율·가산 총액 상한·상한 몫 중 그 후보에 있는 것), "목표"(연절감·줄어드는곳·평균감소, 또는 경영진 목표 전부를 한 번에 맞출 때 "모두"), "목표값"(모두일 때는 없음)을 보내면,
  그 값을 범위 안에서 훑어 목표를 맞추는 값의 범위와 그때 결과를 받습니다(못 맞추면 가장 가까운 값). 찾은 값으로 바꾼 후보('이 값으로 계산해 둔 후보')는 이미 계산된 것이라 그대로 끝에 넣을 수 있습니다.
  값을 짐작하지 말고 역산으로 정합니다. 계산 횟수에 들지 않습니다.
  목표값 단위: 연절감 = 원(예: 30000000), 줄어드는곳 = 곳 수(예: 5), 평균감소 = 소수(예: 0.20).
- 민감도: 후보 1개(또는 "후보이름")를 보내면 값마다 조금 낮추고 높였을 때 연 절감·줄어드는 곳·보류 곳이 얼마나 바뀌는지 받습니다. 계산 횟수에 들지 않습니다.
- 카드: 진단 카드 코드(최대 5개)의 자세한 값을 받습니다.
- 끝: 최종 후보 3~5개와 추천 하나. 계산해 보지 않은 후보가 있으면 엔진이 끝에서 계산해 검사합니다.
일하는 순서:
 1) 첫 계산 뒤에는 결과를 읽고 가장 약한 후보(제약 위반, 실질 공헌이익률이 낮음, 크게 내리는 대리점이 많음)를 고쳐 한 번 더 계산합니다. 계산은 최소 {min}번입니다.
 2) 대리점 장려금이 크게 줄어드는 후보는 '영향'으로 어느 곳이 얼마나 줄어드는지 보고, 줄이는 폭을 낮추거나 그 이유를 씁니다.
 3) 추천은 진단을 가장 잘 해결하는 안으로 고릅니다. 추천 이유에는 근거가 된 진단(무엇을 고치는지)과 맞바꾼 것(무엇을 얻고 무엇을 잃는지)을 씁니다.
    '근거 확실' 조각을 추천안에서 빼면, 그 조각 이름과 뺀 이유를 이유에 씁니다.
 4) 이름과 이유는 계산 결과와 맞게 씁니다. 대리점 절반 넘게 장려금이 20% 넘게 줄어드는 안을 '다소', '온화', '완화'처럼 낮춰 쓰지 않습니다.
 5) 이름은 경영진이 읽는 짧은 우리말로 씁니다(예: '원가 연동 기본안', '성장 보상 강화안'). '후보1', 기호(-, _), 영어는 쓰지 않습니다.
    '현행·지금·기존'은 지금 지급(재량)에만 쓰는 말이라 새 후보 이름에 쓰지 않습니다. 지금 지급은 비교 기준으로 화면에 늘 따로 들어갑니다.
 6) 후보끼리는 결과가 뚜렷이 달라야 합니다. 예: 더 아끼는 쪽, 대리점 영향을 줄이는 쪽, 성장에 더 주는 쪽. 결과가 거의 같은 후보는 끝에서 돌려보냅니다.
 7) '경영진_목표'가 있으면: 추천안은 목표를 모두 맞춰야 합니다. 값을 짐작하지 말고 첫 계산 뒤 '역산'으로 목표에 맞는 값을 찾고, 그 값으로 계산해 봅니다.
    목표가 둘 이상이면 하나를 역산으로 맞춘 뒤 다른 목표가 맞는지 계산 결과로 확인하고, 안 맞으면 다른 조각·값을 바꿔 다시 역산합니다.
    어떤 조합으로도 못 맞추면 가장 가까운 안을 추천하고 이유에 '○○ 목표는 못 맞춤'(○○ = 절감·줄어드는 곳·평균 감소)과 그 까닭(무엇과 맞바뀌는지)을 씁니다. 다른 후보는 목표와 다른 방향의 비교 안이어도 됩니다.
제약: 추천 후보는 총 혜택 ÷ 매출총이익이 현행보다 낮고 실질 공헌이익률이 현행보다 높아야 합니다.
참고(몫이 과거 범위보다 낮음·높음)는 판단 재료일 뿐 고칠 대상이 아닙니다. 몫 크기는 경영진이 고르므로, 몫이 서로 다른 후보(과거 범위 안과 그보다 낮은 것)를 함께 내고 각각의 장단을 이유에 씁니다.
계산은 최대 {calc}번, 차례는 최대 {turns}번입니다. 최소 계산 뒤 고칠 것이 없으면 일찍 끝내도 됩니다. 이유에는 여전히 숫자를 쓰지 않습니다."""

AGENT_SCHEMA = {"type": "object", "properties": {
    "생각": {"type": "string"}, "행동": {"type": "string", "enum": ["계산", "영향", "역산", "민감도", "카드", "끝"]},
    "후보": {"type": "array", "items": CAND}, "코드": {"type": "array", "items": {"type": "string"}},
    "값이름": {"type": "string"}, "목표": {"type": "string"}, "목표값": {"type": "number"}, "후보이름": {"type": "string"}}, "required": ["생각", "행동"]}


def agent_system(blind: bool = True) -> str:
    return SYSTEM + AGENT_RULES.replace("{calc}", str(MAX_CALC)).replace("{turns}", str(MAX_TURNS)).replace("{min}", str(MIN_CALC))


def share_band() -> tuple[float, float]:
    """몫 기준점: 반기별 '지금 장려율일 때 장려금 ÷ 매출총이익'의 범위 (원가 상승 전 ~ 지금). 정보로만 씀 (사용자 12/08)."""
    hs = [h["fixed_rebate_to_gp"] for h in policy.diagnosis()["burden"]["halves"]]
    return min(hs), max(hs)


def impact(pol: policy.Policy, detail: bool = False) -> dict:
    """대리점별 영향: 후보 규칙의 반기 지급액(엔진 _card, 보류 전) vs 지금 받은 장려금. 숫자는 모두 엔진 (12/09 약점 ⑶)."""
    d = policy._d(None)
    k = policy._card(d, pol)
    cur = {a: float(d["R"][a]) for a in d["agencies"]}
    ch = {a: k["pay"][a] / cur[a] - 1 for a in d["agencies"] if cur[a] > 0}
    g01 = [a for a in policy.diagnosis()["g01"]["members"] if a in cur]
    v = sorted(ch.values())
    med = (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2 if v else 0.0
    pc = lambda x: da.pct(x, 1)                                                     # noqa: E731
    out = {"곳": len(ch), "장려금_합계_변화": pc(sum(k["pay"].values()) / sum(cur.values()) - 1), "대리점별_중앙_변화": pc(med),
           "오르는_곳": sum(x > 0 for x in v), "내리는_곳": sum(x < 0 for x in v), "20%넘게_내리는_곳": sum(x < -0.2 for x in v),
           "G01_변화": pc(sum(k["pay"][a] for a in g01) / sum(cur[a] for a in g01) - 1) if g01 else "—",
           "_down20": sum(x < -0.2 for x in v), "_med": med, "_sum": sum(k["pay"].values()) / sum(cur.values()) - 1}
    if detail:
        r = sorted(ch.items(), key=lambda t: t[1])
        out["가장_많이_내리는_곳"] = [f"{a}{' (G-01)' if a in g01 else ''} {pc(x)}" for a, x in r[:5]]
        out["오르는_곳_예"] = [f"{a} {pc(x)}" for a, x in r[::-1][:3] if x > 0]
    return out


def _pub(m: dict) -> dict:
    return {k: v for k, v in m.items() if not k.startswith("_")}


def evaluate(cands: list[dict], x: dict) -> dict:
    """도구 '계산': 후보들을 계산 엔진으로 — 현행과 같은 정의. AI에 돌려줄 짧은 결과 + 화면용 원래 줄."""
    rows = ca.measure(x, [(dict(key="현행", name="현행"), policy.Policy(current=True, label="현행"))]
                      + [(dict(key=c.get("이름", "?"), name=c.get("이름", "?"), recommend=bool(c.get("추천"))), policy_of(c, x)) for c in cands])
    cur, (lo, hi) = rows[0], share_band()
    out = []
    for z, c in zip(rows[1:], cands):
        z["impact"] = impact(policy_of(c, x))
        z["주의"] = [m for m, bad in HARD if bad(z, cur)]
        es = z["equiv_share"]
        z["참고"] = ([] if es is None or lo - 1e-9 <= es <= hi + 1e-9
                    else [f"몫이 과거 범위보다 {'낮음' if es < lo else '높음'} (원가 상승 전 {da.pct(lo, 1, False)} ~ 지금 {da.pct(hi, 1, False)})"])
        out.append(dict(이름=z["name"], 할인전_기준_몫=da.pct(es, 1, False) if es else "—",
                        평균_장려율=da.pct(z["avg_rate"], 2, False), 총혜택_매출총이익=da.pct(z["total_benefit"], 1, False),
                        실질_공헌이익률=da.pct(z["real_cm"], 1, False), 연_절감=da.won(z["annual_saving"]),
                        대리점_평균_증감=da.pct(z["avg_change"], 1) if z["avg_change"] is not None else "—", 줄어드는_곳=z["cut_n"],
                        성장가산_곳=z["bonus_n"], 보류_곳=z["june_hold_n"], 대리점_영향=_pub(z["impact"]), 제약_위반=z["주의"], 참고=z["참고"]))
    now = dict(평균_장려율=da.pct(cur["avg_rate"], 2, False), 총혜택_매출총이익=da.pct(cur["total_benefit"], 1, False),
               실질_공헌이익률=da.pct(cur["real_cm"], 1, False), 몫_기준점=f"{da.pct(lo, 1, False)} ~ {da.pct(hi, 1, False)}")
    return dict(현행=now, 후보=out, rows=rows)


# ---------------------------------------------------------------- 경영진 목표 · 역산 · 민감도 (12/09)
# 목표: 경영진이 화면에 넣는 조건. 키 → (이름, 지표, 방향). 지표는 모두 엔진 값.
GOALS = {"연절감": ("연 절감 최소", "annual_saving", ">="), "줄어드는곳": ("20% 넘게 줄어드는 곳 최대", "down20", "<="),
         "평균감소": ("대리점 장려금 평균 감소 최대", "avg_cut", "<=")}
GOAL_WORD = {"연 절감 최소": "절감", "20% 넘게 줄어드는 곳 최대": "줄어드는 곳", "대리점 장려금 평균 감소 최대": "평균 감소"}
DEFAULT_GOALS = {"평균감소": MAX_CUT}     # 화면 처음 값 (경영진이 바꾸거나 지울 수 있음)   # 못 맞춘 목표를 이유에 쓸 때 들어갈 말
STEP = {"몫": 0.05, "정률": 0.01, "가산율": 0.05, "가산 총액 상한": 0.02, "상한 몫": 0.05}


def goal_text(goals: Optional[dict]) -> dict:
    """목표 → 화면·AI용 글 (예: {'연 절감 최소': '3,000만'})."""
    out = {}
    for k, v in (goals or {}).items():
        if v is None or k not in GOALS:
            continue
        out[GOALS[k][0]] = da.won(v) if k == "연절감" else (f"{int(v)}곳" if k == "줄어드는곳" else da.pct(v, 1, False))
    return out


def metrics(c: dict, x: dict) -> dict:
    """후보 하나의 목표 지표 (엔진)."""
    pol = policy_of(c, x)
    z = ca.measure(x, [(dict(key="m", name="m"), pol)])[0]
    m = impact(pol)
    return dict(annual_saving=z["annual_saving"], total_benefit=z["total_benefit"], real_cm=z["real_cm"],
                down20=m["_down20"], avg_cut=-(z["avg_change"] or 0), hold_n=z["june_hold_n"])


def _row_metrics(z: dict) -> dict:
    return dict(annual_saving=z["annual_saving"], down20=z["impact"]["_down20"], avg_cut=-(z["avg_change"] or 0))


def unmet(m: dict, goals: Optional[dict]) -> list[str]:
    """못 맞춘 목표 이름들."""
    bad = []
    for k, v in (goals or {}).items():
        if v is None or k not in GOALS:
            continue
        name, f, op = GOALS[k]
        if (m[f] < v - 1e-9) if op == ">=" else (m[f] > v + 1e-9):
            bad.append(name)
    return bad


def _brief(m: dict) -> dict:
    return dict(연_절감=da.won(m["annual_saving"]), 총혜택_매출총이익=da.pct(m["total_benefit"], 1, False),
                실질_공헌이익률=da.pct(m["real_cm"], 1, False), 장려금_평균_감소=da.pct(m["avg_cut"], 1, False), 줄어드는_곳_20퍼센트넘게=m["down20"])


def _with(c: dict, f: str, v) -> dict:
    return dict(c, 값=dict(c.get("값") or {}, **{f: v}))


def _range_of(c: dict, f: str):
    ps = set(c.get("조각") or [])
    return RATE_RANGE if f == "정률" and "이익 연동" not in ps else next((PIECE[p]["값"][f] for p in ps if p in PIECE and f in PIECE[p]["값"]), None)


def inverse(c: dict, f: str, goal: str, target: Optional[float], x: dict, n: int = 41, goals: Optional[dict] = None) -> dict:
    """도구 '역산': 후보의 값 f를 범위 안에서 훑어 목표(goal 지표 target)를 맞추는 값을 찾는다. goal='모두'면 경영진 목표 전부. 숫자는 엔진."""
    rng = _range_of(c, f)
    if not isinstance(rng, tuple):
        return dict(오류=f"'{f}'은 이 후보가 고른 조각의 비율 값이 아님 — 몫·정률·가산율·가산 총액 상한·상한 몫 중 후보에 있는 것")
    if goal == "모두" and goals:
        want, name = goals, "경영진 목표 모두"
    elif goal in GOALS and target is not None:
        want, name = {goal: target}, GOALS[goal][0]
    else:
        return dict(오류=f"목표는 {', '.join(GOALS)} 중 하나(목표값 필요) 또는 '모두'(경영진 목표가 있을 때)")
    grid = [round(rng[0] + (rng[1] - rng[0]) * i / (n - 1), 4) for i in range(n)]
    rows = [(v, metrics(_with(c, f, v), x)) for v in grid]
    ok = [(v, m) for v, m in rows if not unmet(m, want)]
    now = (c.get("값") or {}).get(f)
    if ok:
        v, m = min(ok, key=lambda t: abs(t[0] - (now if now is not None else t[0])))
        return dict(값이름=f, 목표=name, 맞는_값=f"{da.pct(min(t[0] for t in ok), 1, False)} ~ {da.pct(max(t[0] for t in ok), 1, False)} (범위 안 {len(ok)}/{n}점)",
                    지금_값에서_가장_가까운_맞는_값=v, 그때_결과=_brief(m))
    v, m = min(rows, key=lambda t: (len(unmet(t[1], want)), abs(t[0] - (now if now is not None else t[0]))))
    return dict(값이름=f, 목표=name, 못맞춘_목표=unmet(m, want), 못맞춤=f"'{f}' 범위({da.pct(rng[0], 0, False)}~{da.pct(rng[1], 0, False)}) 안에서는 못 맞춤 — 다른 조각·값을 함께 바꿔야 함",
                가장_가까운_값=v, 그때_결과=_brief(m))


TRY_VALUES = {"성장 가산": [{"가산율": 0.05, "가산 총액 상한": 0.03}, {"가산율": 0.10, "가산 총액 상한": 0.03}],
              "할인 합산": [{"기준 이익": "할인 반영"}, {"기준 이익": "총 혜택"}], "이익 상한": [{"상한 몫": 0.65}, {"상한 몫": 0.60}],
              "이익 연동": [{}]}


def retry_dropped(c: dict, cards: dict, x: dict, goals: dict) -> list[dict]:
    """빠진 '근거 확실' 조각 다시 넣어 보기 (12/09 사용자): AI가 확실한 조각을 빼며 '넣으면 목표를 못 맞춘다'고 써도
    엔진이 그 조각을 넣고 몫을 역산해(상한 몫도 두 가지) 목표를 맞추는 조합이 있는지 본다. 돌려줌: 조각마다 맞춘 후보(없으면 빈 목록)."""
    out = []
    for p in PIECES:
        if p.get("항상") or p["이름"] in (c.get("조각") or []) or piece_status(p, cards) != "근거 확실":
            continue
        add = [p["이름"]] + ([p["필요"]] if p.get("필요") and p["필요"] not in c["조각"] else [])
        ps = list(c["조각"]) + add
        base = {k: v for k, v in c["값"].items() if not (k == "정률" and "이익 연동" in ps)}
        if "이익 연동" in ps and "몫" not in base:
            base["몫"] = 0.557
        caps = [{"상한 몫": base.get("상한 몫", 0.65)}, {"상한 몫": 0.60}] if "이익 상한" in ps else [{}]
        found = None
        for tv in TRY_VALUES.get(p["이름"], [{}]):
            for cap in caps:
                c2 = dict(c, 조각=ps, 값=base | tv | cap, 추천=False)
                o = inverse(c2, "몫", "모두", None, x, goals=goals) if "몫" in c2["값"] else {}
                if "지금_값에서_가장_가까운_맞는_값" in o:
                    found = _with(c2, "몫", o["지금_값에서_가장_가까운_맞는_값"])
                    break
            if found:
                break
        out.append(dict(조각=p["이름"], 맞춘_후보=found))
    return out


def sensitivity(c: dict, x: dict) -> dict:
    """도구 '민감도': 후보의 값마다 정해진 폭(STEP)만큼 낮추고 높였을 때 결과가 얼마나 바뀌나. 흔들림 큰 순."""
    base = metrics(c, x)
    out = []
    for f, v in (c.get("값") or {}).items():
        if f in STEP and _num(v) is not None:
            lo, hi = _range_of(c, f) or (v - STEP[f], v + STEP[f])
            alts = [(lab, a) for lab, a in (("낮게", round(max(lo, v - STEP[f]), 4)), ("높게", round(min(hi, v + STEP[f]), 4))) if a != v]
        elif f == "보류 일수":
            alts = [(f"{d}일", d) for d in (0, 30, 90) if d != v]
        else:
            continue
        res = {}
        for lab, a in alts:
            m = metrics(_with(c, f, a), x)
            res[lab] = dict(값=a, 연_절감_변화=da.won(m["annual_saving"] - base["annual_saving"]), 줄어드는_곳=m["down20"], 보류_곳=m["hold_n"])
            res[lab]["_sw"] = abs(m["annual_saving"] - base["annual_saving"])
        if not res:
            continue
        sw = max(r.pop("_sw") for r in res.values())
        out.append((sw, dict(값이름=f, 지금=v, **res)))
    out.sort(key=lambda t: -t[0])
    return dict(기준=_brief(base), 값별=[r for _, r in out], 주="보류는 지급 시점 이동이라 연 절감은 그대로, 보류 곳 수만 바뀜")


def card_view(cards: dict, codes: list[str]) -> list[dict]:
    """도구 '카드 보기'."""
    return [dict(코드=k, 등급=cards[k]["등급"], 현상=cards[k]["현상"], 확실성=cards[k]["확실성"], 값=json.dumps(cards[k]["값"], ensure_ascii=False, default=str)[:400])
            if k in cards else dict(코드=k, 없음=True) for k in codes[:5]]


def _quota_wait(e: Exception, cap: float = 65.0) -> float:
    """Gemini 분당 호출 한도(429 RESOURCE_EXHAUSTED)면 기다릴 초 (오류 글의 'retry in Ns' + 1, 최대 cap). 아니면 0."""
    msg = str(e)
    if "429" not in msg and "RESOURCE_EXHAUSTED" not in msg:
        return 0.0
    m = re.search(r"retry in ([\d.]+)s", msg) or re.search(r"retryDelay'?: '?(\d+)s", msg)
    return min(cap, float(m.group(1)) + 1) if m else 30.0


def _call_retry(call, sysmsg: str, prompt: str, schema: dict, tries: int = 3):
    """한 차례 호출 — 일시 오류면 다시, 분당 호출 한도(무료 15번)면 알려 준 시간만큼 기다렸다 다시 (12/09 화면 점검: 진단 해석과 겹쳐 10차례에서 끊김)."""
    for i in range(tries):
        try:
            return call(sysmsg, prompt, schema)
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
            wait = _quota_wait(e)
            if wait:
                time.sleep(wait)
            ai.clear_pause()


def _gemini_caller() -> Callable[..., Any]:
    """Gemini 차례 호출 — 차례마다 입력 전체(지금까지 기록 포함)로 저장해 다시 돌리면 같은 답 (재현)."""
    from . import verify
    model = f"Gemini {config.GEMINI_MODEL}"

    def call(system, prompt, schema):
        path = config.AI_CACHE_DIR / f"{verify.cache_key('후보 에이전트 차례', dict(p=prompt, s=system, v=PROMPT_VERSION, k=schema), model)}.json"   # 도구 틀(보낸 이름 목록)도 키에
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["answer"]
        got = ai._call(system, prompt, schema)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "후보 에이전트 차례", "answer": got}, ensure_ascii=False, indent=1), encoding="utf-8")
        return got
    return call


def rule_agent(cards: dict, x: dict, goals: Optional[dict] = None) -> dict:
    """AI 없이: 규칙 후보를 계산 → 제약을 어긴 추천안은 몫을 0.05씩 고쳐 다시 계산 (최대 3번) → 끝.
    경영진 목표가 있으면 먼저 추천안의 몫을 역산으로 목표에 맞춤 (못 맞추면 이유에 적음)."""
    cands, log = template(cards), []
    if goals:
        rec = next(c for c in cands if c.get("추천"))
        if unmet(metrics(rec, x), goals) and "몫" in rec["값"]:
            o = inverse(rec, "몫", "모두", None, x, goals=goals)
            rec["값"]["몫"] = o.get("지금_값에서_가장_가까운_맞는_값", o.get("가장_가까운_값", rec["값"]["몫"]))
        miss = unmet(metrics(rec, x), goals)
        rec["이유"] += (f". 경영진 목표 중 {', '.join(miss)}는 몫만으로 못 맞춤 — 다른 목표와 맞바뀜" if miss else ". 몫은 경영진 목표에 맞춰 역산함")
        log.append(dict(차례=0, 생각="경영진 목표에 맞춰 추천안의 몫을 역산", 행동="역산", 결과=("못 맞춘 목표: " + ", ".join(miss)) if miss else "목표 모두 맞춤"))
    for n in range(1, 4):
        ev = evaluate(cands, x)
        log.append(dict(차례=n, 생각="후보를 계산 엔진에 보냄" if n == 1 else "제약을 어긴 추천안의 몫을 고쳐 다시 계산", 행동="계산",
                        결과=f"{len(cands)}개 계산 · 제약 위반 {sum(bool(o['제약_위반']) for o in ev['후보'])}개"))
        rec = next(c for c in cands if c.get("추천"))
        if not next(o for o in ev["후보"] if o["이름"] == rec["이름"])["제약_위반"]:
            break
        viol = next(o for o in ev["후보"] if o["이름"] == rec["이름"])["제약_위반"]
        if "몫" in rec["값"]:
            up = any("평균 감소" in m for m in viol)          # 너무 깎음 → 몫을 올림, 그 밖 → 낮춤
            rec["값"]["몫"] = round(min(0.65, rec["값"]["몫"] + 0.05) if up else max(0.40, rec["값"]["몫"] - 0.05), 3)
    log.append(dict(차례=len(log) + 1, 생각="추천안이 제약을 지킴 → 끝", 행동="끝", 결과=f"최종 {len(cands)}개"))
    return dict(후보=cands, rows=evaluate(cands, x)["rows"][1:], 기록=log)


def agent(cards: dict, panels: Optional[list[dict]] = None, call: Optional[Callable[..., Any]] = None, blind: bool = True,
          goals: Optional[dict] = None) -> dict:
    """후보 에이전트. call: (system, prompt, schema) → dict 한 차례 (테스트·블라인드). 없으면 Gemini 모드면 Gemini, 아니면 규칙 에이전트."""
    x = ca.inputs(cards)
    if call is None and config.AI_MODE == "gemini":
        call = _gemini_caller()
        ai.clear_pause()      # 앞 단계(진단 읽기)의 실패로 걸린 쉬는 시간 때문에 바로 포기하지 않게 (12/09)
    if call is None:
        r = rule_agent(cards, x, goals)
        return dict(r, source="규칙 에이전트(AI 없이)", note="", check=check(r["후보"], cards))
    f, sysmsg = facts(cards, panels), agent_system()
    hist, log, seen, ncalc, note, final, used_inv, sent, tried, warned, engine_note = [], [], {}, 0, "", None, False, {}, {}, set(), None
    for turn in range(1, MAX_TURNS + 1):
        prompt = json.dumps(dict(진단=f, **({"경영진_목표": goal_text(goals)} if goal_text(goals) else {}), 지금까지=hist,
                                 남은_계산=MAX_CALC - ncalc, 남은_차례=MAX_TURNS - turn + 1), ensure_ascii=False, default=str)
        schema = AGENT_SCHEMA                                         # 이미 보낸 후보 이름은 고르기만 하게 (12/09: 이름을 길게 지어내 차례를 날림)
        if sent:
            schema = json.loads(json.dumps(AGENT_SCHEMA))
            schema["properties"]["후보이름"] = {"type": "string", "enum": list(sent)[-12:]}
        try:
            got = _call_retry(call, sysmsg, prompt, schema)
        except Exception as e:  # noqa: BLE001
            note = f"AI 호출 실패({type(e).__name__}, {turn}차례)"
            break
        act, cands = got.get("행동"), with_always(list(got.get("후보") or []), cards)
        if not cands and got.get("후보이름"):                      # 도구는 이미 보낸 후보를 이름으로 불러도 됨 (12/09 실제 Gemini 점검)
            nm = str(got["후보이름"])
            hit = [k for k in sent if k == nm] or sorted((k for k in sent if k in nm), key=len, reverse=True)   # 이름에 군말이 붙어도 찾음
            cands = [sent[hit[0]]] if hit else []
        if not cands and act in ("역산", "민감도", "영향") and sent:   # 후보를 안 보내면 마지막에 보낸 후보 (결과에 어느 후보인지 적음)
            cands = [sent[list(sent)[-1]]]
        for c in cands:
            if isinstance(c, dict) and isinstance(c.get("값"), dict):   # 빈 값(null)은 안 보낸 것으로 (12/09 실제 Gemini 점검)
                c["값"] = {k: v for k, v in c["값"].items() if v is not None}
            if isinstance(c, dict) and c.get("이름"):
                sent[c["이름"]] = c
        if act == "계산":
            ck = check(cands, cards, final=False)
            if ncalc >= MAX_CALC:
                obs = dict(거절="계산 횟수를 다 씀 — 끝을 내세요")
            elif not ck["ok"]:
                obs = dict(검증_문제=ck["problems"])
            else:
                ncalc += 1
                ev = evaluate(cands, x)
                for c, z in zip(cands, ev["rows"][1:]):
                    seen[_sig(c)] = z
                obs = {k: v for k, v in ev.items() if k != "rows"}
            res = f"{len(cands)}개 " + ("계산" if "후보" in obs else "거절: " + "; ".join(obs.get("검증_문제", [obs.get("거절", "")]))[:120])
            if "후보" in obs:
                res += " · " + " / ".join(f"{o['이름']}: 총 혜택 {o['총혜택_매출총이익']}, 공헌 {o['실질_공헌이익률']}, 몫 {o['할인전_기준_몫']}"
                                           + (" ⚠" + ",".join(o["제약_위반"]) if o["제약_위반"] else "") for o in obs["후보"])
        elif act == "영향":
            ck = check(cands[:3], cards, final=False)
            if not ck["ok"]:
                obs = dict(검증_문제=ck["problems"])
            else:
                obs = dict(영향=[dict(이름=c.get("이름", "?"), **_pub(impact(policy_of(c, x), detail=True))) for c in cands[:3]])
            res = "대리점 영향 " + (f"{len(cands[:3])}개 봄" if "영향" in obs else "거절: " + "; ".join(obs["검증_문제"])[:120])
        elif act in ("역산", "민감도"):
            ck = check(cands[:1], cards, final=False)
            if not cands or not ck["ok"]:
                obs = dict(검증_문제=ck["problems"] or ["후보 1개를 보내세요"])
            elif act == "역산":
                used_inv = True
                try:
                    tv, fn, gl = got.get("목표값"), str(got.get("값이름") or ""), str(got.get("목표") or "")
                    if not fn:                                       # 값이름을 빼면 몫(없으면 첫 비율 값)
                        fn = next((k for k in ("몫", "정률", "가산율", "상한 몫") if k in cands[0].get("값", {})), "")
                    if not gl and goals:
                        gl = "모두"
                    o = inverse(cands[0], fn, gl, None if tv is None else float(tv), x, goals=goals)
                    o["후보"] = cands[0].get("이름", "?")
                    obs = dict(역산=o)
                    v = o.get("지금_값에서_가장_가까운_맞는_값", o.get("가장_가까운_값"))
                    if v is not None:                            # 찾은 값으로 바로 계산해 둠 — 이 후보 그대로 끝에 쓸 수 있음
                        c2 = _with(cands[0], o["값이름"], v)
                        z = evaluate([c2], x)["rows"][1]
                        seen[_sig(c2)] = z
                        sent[c2.get("이름", "?")] = c2
                        o["이 값으로 계산해 둔 후보"] = c2
                except (TypeError, ValueError):
                    obs = dict(검증_문제=["목표값이 숫자가 아님"])
            else:
                obs = dict(민감도=sensitivity(cands[0], x))
            if "검증_문제" in obs:
                res = f"{act} 거절: " + "; ".join(obs["검증_문제"])[:120]
            elif act == "역산":
                o = obs["역산"]
                res = f"역산 {o.get('값이름', '')} → {o.get('목표', '')}: " + (o.get("맞는_값") or o.get("못맞춤") or o.get("오류", ""))
            else:
                res = "민감도 " + " · ".join(r["값이름"] for r in obs["민감도"]["값별"])
        elif act == "카드":
            obs, res = dict(카드=card_view(cards, list(got.get("코드") or []))), "진단 카드 " + str(len((got.get("코드") or [])[:5])) + "장 봄"
        elif act == "끝":
            ck = check(cands, cards)
            todo = [c for c in cands if _sig(c) not in seen]
            if todo and check(todo, cards, final=False)["ok"]:     # 계산 안 해 본 후보는 엔진이 계산해 둠 (고친 계산 횟수에는 안 듦)
                for c, z in zip(todo, evaluate(todo, x)["rows"][1:]):
                    seen[_sig(c)] = z
            miss = [c.get("이름", "?") for c in cands if _sig(c) not in seen]
            rec = [c for c in cands if c.get("추천")]
            viol = seen[_sig(rec[0])]["주의"] if len(rec) == 1 and _sig(rec[0]) in seen else []
            probs = ck["problems"] + [f"계산 안 해 본 후보: {', '.join(miss)}"] * bool(miss) + [f"추천안 제약 위반: {', '.join(viol)}"] * bool(viol)
            for c in cands:
                m = seen.get(_sig(c), {}).get("impact")
                if m and m["_down20"] * 2 >= m["곳"] and SOFT.search(f"{c.get('이름', '')} {c.get('이유', '')}"):
                    probs.append(f"{c.get('이름', '?')}: 대리점 {m['_down20']}곳이 20% 넘게 줄어드는데 이름·이유가 낮춰 말함 — 계산 결과와 맞게")
            for i, a in enumerate(cands):
                for b in cands[i + 1:]:
                    za, zb = seen.get(_sig(a)), seen.get(_sig(b))
                    if za and zb and abs(za["total_benefit"] - zb["total_benefit"]) < SAME_GAP \
                            and abs(za["impact"]["_med"] - zb["impact"]["_med"]) < SAME_GAP and za["june_hold_n"] == zb["june_hold_n"]:
                        probs.append(f"{a.get('이름', '?')}·{b.get('이름', '?')}: 결과가 거의 같음 — 하나를 서로 다른 방향(더 아끼는 쪽·대리점 영향을 줄이는 쪽 등)으로 바꾸세요")
            rec, engine_note = [c for c in cands if c.get("추천")], None
            if goals and len(rec) == 1 and _sig(rec[0]) in seen:
                miss_g = unmet(_row_metrics(seen[_sig(rec[0])]), goals)
                better = [z["name"] for z in seen.values() if not unmet(_row_metrics(z), goals)]
                if miss_g and better:
                    probs.append(f"추천안이 경영진 목표({', '.join(miss_g)})를 못 맞추는데, 계산해 본 안 중 맞춘 안이 있음({better[0]}) — 그 안을 넣어 추천하세요")
                elif miss_g and not used_inv:
                    probs.append(f"추천안이 경영진 목표({', '.join(miss_g)})를 못 맞추는데 역산을 써 보지 않음 — 역산으로 값을 맞춰 계산해 보세요")
                elif miss_g and not ("못 맞" in str(rec[0].get("이유", "")) and all(GOAL_WORD[g] in str(rec[0].get("이유", "")) for g in miss_g)):
                    probs.append(f"추천안이 경영진 목표({', '.join(miss_g)})를 못 맞춤 — 이유에 '{' · '.join(GOAL_WORD[g] for g in miss_g)} 목표는 못 맞춤'과 그 까닭을 쓰세요")
                sg, new_warn, eng = _sig(rec[0]), False, None
                if sg not in tried:                                   # 빠진 확실한 조각: 엔진이 넣어 보고 맞추면 돌려보냄 (같은 추천안엔 한 번만)
                    tried[sg] = retry_dropped(rec[0], cards, x, goals)
                for t in tried[sg]:
                    if t["맞춘_후보"] and sg in warned:                # 한 번 알려 줬는데도 같은 추천안 → 받아 주되 화면에 엔진 확인으로 남김
                        z2 = seen.get(_sig(t["맞춘_후보"])) or evaluate([t["맞춘_후보"]], x)["rows"][1]
                        eng = (f"엔진 확인: 추천안이 뺀 '{t['조각']}'은 넣고도 경영진 목표를 맞추는 조합이 있음 "
                               f"(연 절감 {z2['annual_saving'] / 1e4:,.0f}만, 20% 넘게 줄어드는 곳 {z2['impact']['_down20']}곳) — AI는 알고도 뺌")
                    elif t["맞춘_후보"]:
                        c2 = t["맞춘_후보"]
                        seen.setdefault(_sig(c2), evaluate([c2], x)["rows"][1])
                        z2 = seen[_sig(c2)]
                        probs.append(f"추천안이 뺀 확실한 조각 '{t['조각']}'을 넣고도 경영진 목표를 맞추는 조합이 있음 — 엔진이 계산해 둠: "
                                     f"조각 {' + '.join(c2['조각'])}, 값 {json.dumps(c2['값'], ensure_ascii=False)} "
                                     f"(연 절감 {z2['annual_saving'] / 1e4:,.0f}만, 20% 넘게 줄어드는 곳 {z2['impact']['_down20']}곳). "
                                     f"이 조각·값 그대로 추천하거나, 넣었을 때 잃는 것을 계산 결과로 이유에 쓰세요")
                        new_warn = True
                if new_warn:
                    warned.add(sg)
                engine_note = eng
            if ncalc < MIN_CALC:
                probs.append(f"결과를 보고 고친 계산이 없음 — 가장 약한 후보를 고쳐 한 번 더 계산하세요 (계산 최소 {MIN_CALC}번)")
            if not probs:
                final, res = cands, f"끝 — 최종 {len(cands)}개"
                log.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 결과=res))
                break
            obs, res = dict(끝_거절=probs), "끝 거절: " + "; ".join(probs)[:160]
        else:
            obs, res = dict(오류="행동은 계산·영향·역산·민감도·카드·끝 중 하나"), "알 수 없는 행동"
        log.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 결과=res))
        hist.append(dict(차례=turn, 생각=got.get("생각", ""), 행동=act, 보낸_후보=cands if act in ("계산", "끝", "역산", "민감도") else None, **({"역산": {k: got.get(k) for k in ("값이름", "목표", "목표값")}} if act == "역산" else {}), 결과=obs))
    if final is None:
        r = rule_agent(cards, x, goals)
        return dict(r, source="규칙 에이전트(AI 없이)", note=(note or f"AI가 {MAX_TURNS}차례 안에 끝내지 못함") + " → 규칙 에이전트로 대신",
                    check=check(r["후보"], cards), AI기록=log)
    rows = [seen[_sig(c)] | dict(name=c.get("이름", "?"), key=c.get("이름", "?"), recommend=bool(c.get("추천"))) for c in final]   # 이름은 끝낼 때 것
    return dict(후보=final, rows=rows, 기록=log, source="AI 에이전트", note=note, check=check(final, cards), 엔진_확인=engine_note)


def run(cards: Optional[dict] = None, call: Optional[Callable[..., Any]] = None, diag_ps: Optional[list[dict]] = None,
        goals: Optional[dict] = None) -> dict:
    from . import diag_panels
    cards = cards or {c["코드"]: c for c in da.run(discover=False)["카드"]}
    ps = diag_ps or diag_panels.panels(cards)
    goals = {k: v for k, v in (goals or {}).items() if v is not None and k in GOALS} or None
    pr = agent(cards, ps, call, goals=goals)
    x = ca.inputs(cards)
    cur = ca.measure(x, [(dict(key="현행", name="현행 유지 (지금 재량 지급) — 비교 기준"), policy.Policy(current=True, label="현행"))])   # 12/09 사용자: 현행은 무조건 넣음
    return dict(제안=pr, 결과=cur + pr["rows"], 입력=x, 카드=cards, 목표=goals,
                원칙="AI는 진단 조각을 골라 후보를 만들고 계산 도구로 다듬어 추천할 뿐, 숫자는 계산 엔진, 확정은 경영진(M1). G-01은 정황, 소명 필요(M6).")


# ---------------------------------------------------------------- 화면 판 (진단 화면과 같은 모양) — 카드 코드 없이 글로

def card_label(card: dict, n: int = 34) -> str:
    """화면용 카드 이름 (12/08 사용자: 'T0-1'은 무슨 뜻인지 알기 어려움 → 질문 글로). 코드는 AI·검증·문서에만."""
    q = re.sub(r"\s*\(.*?\)", "", card["질문"]).strip()
    return q if len(q) <= n else q[:n].rsplit(" ", 1)[0] + "…"


def _ev(cards: dict, codes: list[str]) -> list[dict]:
    """판 머리 배지: 코드 대신 질문 글 + 등급."""
    return [dict(코드=card_label(cards[x], 22), 등급=cards[x]["등급"]) for x in codes if x in cards]


def _range(f: str, v) -> str:
    """고를 수 있는 값을 읽기 쉽게: 0.4~0.65 → 40~65%, 0·30·90 → 0·30·90일."""
    if isinstance(v, tuple):
        return f"{f} {v[0] * 100:g}~{v[1] * 100:g}%"
    return f"{f} " + "·".join(map(str, v)) + ("일" if f == "보류 일수" else "")


def _vals(c: dict) -> list[str]:
    """후보 값 → 화면 칸 [기본율, 성장 가산, 상한, 보류]."""
    ps, v = chosen(c), c.get("값") or {}
    if "이익 연동" in ps:
        base = f"이익 연동 · 몫 {da.pct(v['몫'], 1, False)}" + (f" ({v['기준 이익']} 기준)" if "할인 합산" in ps else "")
    else:
        base = f"매출 정률 {da.pct(v.get('정률', 0), 2, False)}"
    grow = f"가산율 {da.pct(v['가산율'], 0, False)} · 총액 상한 {da.pct(v['가산 총액 상한'], 0, False)}" if "성장 가산" in ps else "없음"
    cap = f"이익의 {da.pct(v['상한 몫'], 0, False)}" if "이익 상한" in ps else "없음"
    hd = v.get("보류 일수", HOLD_DEFAULT)
    hold = "연체 전체" if hd == 0 else f"{hd}일 초과"
    return [base, grow, cap, hold]


def panels(r: dict) -> list[dict]:
    pr, rows, cards, goals = r["제안"], r["결과"], r["카드"], r.get("목표")
    cands = pr["후보"]
    rec = next(c for c in cands if c.get("추천"))
    lab = lambda codes: " · ".join(f"{card_label(cards[k])} ({cards[k]['등급']})" for k in codes if k in cards)   # noqa: E731
    ps = [dict(번호=1, 종류="기준", 제목="진단에서 나온 규칙 조각", 답하는질문="진단 결과 하나하나를 지급 기준의 규칙으로 바꾸면?",
               표=dict(열=["조각", "진단 결과", "규칙", "정할 값", "근거가 된 진단", "쓸 수 있나"],
                      행=[[p["이름"], p["진단"], p["규칙"], " / ".join(_range(f, v) for f, v in p["값"].items()) or "없음 (늘 들어감)",
                          lab(p["카드"]), piece_status(p, cards)] for p in PIECES]),
               표2=dict(열=["조각으로 못 만든 진단", "근거가 된 진단", "이유"], 행=[[a, lab(cs), b] for a, cs, b in NO_PIECE]),
               표3=None, 그래프=None, 근거=[],
               핵심=["에이전트는 이 조각을 골라 값을 정해 지급 기준 후보를 조합함 → 계산 도구로 결과를 보고 고침 → 스스로 끝냄.",
                     "근거가 확실한 조각(확정)은 그대로 쓰고, 근거가 약한 조각(가설)은 '~일 수 있음'으로 씀. 근거가 없는 진단은 조각이 되지 않음."],
               주의=[f"후보 작성: {pr['source']}" + (f" ({pr['note']})" if pr["note"] else ""), "통제 쪽 내용(그룹 판정·승인 한도)은 다루지 않음 — 지급 기준만"])]
    ps.append(dict(번호=2, 종류="기준", 강조=True, 제목="AI가 조합한 후보", 답하는질문="어떤 조각을 골라 어떤 지급 기준을 만들었나?",
                   표=dict(열=["후보", "생각", "고른 조각", "기본율", "성장 가산", "수익성 상한", "연체 보류"],
                          행=[[c["이름"] + (" (AI 추천)" if c.get("추천") else ""), c["생각"],
                              " + ".join([p["이름"] for p in PIECES if p.get("항상")] + [p for p in c["조각"] if not PIECE.get(p, {}).get("항상")]),
                              *_vals(c)] for c in cands]),
                   표2=None, 표3=None, 그래프=None, 근거=_ev(cards, evidence(rec)[:3]),
                   핵심=[f"AI 추천: {rec['이름']} — {rec['이유']}"] + [f"{c['이름']}: {c['이유']}" for c in cands if not c.get("추천")],
                   주의=["검증 통과" if pr["check"]["ok"] else "검증 문제: " + "; ".join(pr["check"]["problems"][:3]), r["원칙"]]))
    cols = ["후보", "기본율", "할인 전 이익 기준 몫", "평균 장려율", "장려금 ÷ 매출총이익", "총 혜택 ÷ 매출총이익", "실질 공헌이익률 (판관비 전)", "연 절감",
            "대리점 평균 증감 (줄어드는 곳)",
            "성장 가산 (곳 수)", "6월분 보류 (곳 수)", "대리점 장려금 변화 (합계 · 중앙)", "20% 넘게 줄어드는 곳"] + (["경영진 목표"] if goals else []) + ["계산 뒤 점검 · 참고"]
    won = lambda v: da.won(v) if v is not None else "—"    # noqa: E731
    t = [[z["name"] + (" (AI 추천)" if z.get("recommend") else ""), da.pct(z["base_rate"], 2, False) if z["base_rate"] is not None else "재량",
          da.pct(z["equiv_share"], 1, False) if z["equiv_share"] is not None else "—",
          da.pct(z["avg_rate"], 2, False), da.pct(z["burden"], 1, False), da.pct(z["total_benefit"], 1, False), da.pct(z["real_cm"], 1, False),
          "—" if z["current"] else won(z["annual_saving"]),
          "—" if z["current"] else f"{da.pct(z['avg_change'], 1)} ({z['cut_n']}곳)",
          "—" if z["current"] else (f"{won(z['bonus'])} ({z['bonus_n']}곳)" if z["bonus_n"] else "없음"),
          f"{won(z['june_hold'])} ({z['june_hold_n']}곳)" if z["june_hold_n"] else "보류 없음",
          "기준" if z["current"] or not z.get("impact") else f"{z['impact']['장려금_합계_변화']} · {z['impact']['대리점별_중앙_변화']}",
          "—" if z["current"] or not z.get("impact") else f"{z['impact']['20%넘게_내리는_곳']}곳 / {z['impact']['곳']}곳",
          *([("—" if z["current"] or not z.get("impact") else ("맞춤" if not unmet(_row_metrics(z), goals) else "못 맞춤: " + ", ".join(unmet(_row_metrics(z), goals))))]
            if goals else []),
          ", ".join(z.get("주의", []) + z.get("참고", [])) or ("기준" if z["current"] else "문제 없음")]
         for z in rows]
    rz = next(z for z in rows if z.get("recommend"))
    ps.append(dict(번호=3, 종류="기준", 제목="후보별 결과 (계산 엔진)", 답하는질문="각 후보를 지금 지급과 같은 정의로 계산하면?",
                   표=dict(열=cols, 행=t), 표2=None, 표3=None, 그래프=None, 근거=_ev(cards, ["T3-2", "T0-1"]),
                   핵심=[f"추천 {rz['name']}: 연 절감 {won(rz['annual_saving'])}, 총 혜택 {da.pct(rz['total_benefit'], 1, False)} (지금 {da.pct(rows[0]['total_benefit'], 1, False)}), "
                         f"실질 공헌이익률 {da.pct(rz['real_cm'], 1, False)} (지금 {da.pct(rows[0]['real_cm'], 1, False)}), 성장 가산 {rz['bonus_n']}곳.",
                         *([pr["엔진_확인"]] if pr.get("엔진_확인") else []),
                         *([f"경영진 목표: {', '.join(f'{a} {b}' for a, b in goal_text(goals).items())} → 추천안 "
                            + ("모두 맞춤" if not unmet(_row_metrics(rz), goals) else "못 맞춤: " + ", ".join(unmet(_row_metrics(rz), goals)))]
                           if goals and rz.get("impact") else []),
                         "숫자는 모두 계산 엔진(w07.policy) — AI가 쓴 숫자 없음. 연 절감 = 반기 × 2, 실적 반응 없음 가정.",
                         "'몫이 과거 범위보다 낮음'은 경고가 아니라 정보 — 몫 크기는 경영진이 고름."],
                   주의=["보류는 지급 시점 이동이라 절감이 아님", "G-01은 정황이며 부정 판단 아님, 소명 필요(M6)"]))
    ps.append(dict(번호=4, 종류="기준", 제목="경영진이 고를 것", 답하는질문="결정이 남은 것",
                   표=dict(열=["경영진이 고를 것", "AI 추천안의 값"], 행=[[a, b] for a, b in zip(
                       ["후보 중 하나, 또는 현행 유지 (또는 조각을 바꿔 다시 계산)", "기본율 · 몫", "성장 가산", "수익성 상한", "연체 보류", "경영진 목표 (위 입력 칸)"],
                       [rec["이름"], *_vals(rec), ", ".join(f"{a} {b}" for a, b in goal_text(goals).items()) or "넣지 않음 — 넣으면 에이전트가 목표에 맞춰 다시 찾음"])]),
                   표2=None, 표3=None, 그래프=None,
                   근거=[], 핵심=["값은 모두 바꿀 수 있음 — 경영진이 고르면 같은 계산으로 다시 나옴. 옆 탭 '정책 선택'에서 숫자를 넣어 볼 수 있음."],
                   주의=[r["원칙"]]))
    return ps


def screen_html(r: dict) -> dict:
    """지급 기준안 화면 조각 (사용자 12/10): 순서는 템플릿이 정함 — 목표 → 추천 카드 → 후보 비교 → 근거 → 다음 단계.
    돌려줌: style · rec(추천 카드) · compare(후보 비교 + 접은 'AI가 조합한 후보') · evidence(조각 칩 + 접은 조각 표) · principle(원칙 한 줄).
    숫자는 모두 계산 결과(r['결과']) 그대로 — '볼 점' 글도 같은 숫자를 옮겨 쓴 것."""
    import html as _h
    from . import diag_panels_html as H
    E = lambda x: _h.escape(str(x))                       # noqa: E731
    won = lambda v: da.won(v) if v is not None else "—"   # noqa: E731
    pc = lambda v, d=1: da.pct(v, d, False)               # noqa: E731
    rows, cards, goals = r["결과"], r["카드"], r.get("목표")
    cur = rows[0]
    rz = next(z for z in rows if z.get("recommend"))
    rec = next(c for c in r["제안"]["후보"] if c.get("추천"))
    others = [z for z in rows if not z["current"] and z is not rz and z.get("impact")]
    d20 = lambda z: z["impact"]["_down20"] if z.get("impact") else None   # noqa: E731
    ok = lambda z: not unmet(_row_metrics(z), goals) if goals and z.get("impact") else None   # noqa: E731
    vals = _vals(rec)
    look = []
    if others and d20(rz) is not None:
        o20 = sorted({d20(z) for z in others})
        if d20(rz) > max(o20):
            look.append(f"장려금이 20% 넘게 줄어드는 대리점이 {d20(rz)}곳 — 다른 안({'·'.join(f'{x}곳' for x in o20)})보다 많음")
        if all((rz["annual_saving"] or 0) >= (z["annual_saving"] or 0) for z in others):
            look.insert(0, "연 절감이 후보 중 가장 큼")
    look += rz.get("주의", []) + [f"{x} (정보)" for x in rz.get("참고", [])]
    hot = d20(rz) is not None and others and d20(rz) > max(d20(z) for z in others)
    tile = lambda k, v, d, cls="": f'<div class="cr-t{cls}"><div class="k">{k}</div><div class="v">{v}</div><div class="d">{d}</div></div>'   # noqa: E731
    g_txt = ", ".join(f"{a} {b}" for a, b in goal_text(goals).items())
    tiles = "".join([
        tile("연 절감", won(rz["annual_saving"]), "현행 대비 · 반기 × 2"),
        tile("총 혜택 ÷ 매출총이익", pc(rz["total_benefit"]), f"지금 {pc(cur['total_benefit'])}"),
        tile("실질 공헌이익률", pc(rz["real_cm"]), f"지금 {pc(cur['real_cm'])} · 판관비 전"),
        tile("대리점 장려금 평균", da.pct(rz["avg_change"], 1), ("목표 맞춤 ✓" if ok(rz) else ("목표 못 맞춤" if ok(rz) is False else f"줄어드는 곳 {rz['cut_n']}곳"))),
        tile("20% 넘게 줄어드는 곳", f"{d20(rz)}곳" if d20(rz) is not None else "—",
             f"/ {rz['impact']['곳']}곳" + (f" · 다른 안 {'·'.join(str(x) for x in sorted({d20(z) for z in others}))}곳" if others else "") if rz.get("impact") else "", " hot" if hot else "")])
    top = (f'<div class="cr-rec"><div><span class="cr-chip ai">AI 추천</span> <b class="cr-nm">{E(rec["이름"])}</b> '
           f'<span class="cr-note">· 기본율 {E(vals[0])} · 성장 가산 {E(vals[1])} · 수익성 상한 {E(vals[2])} · 연체 보류 {E(vals[3])}</span></div>'
           f'<div class="cr-tiles">{tiles}</div>'
           + (f'<div class="cr-look">볼 점: {E(" · ".join(look))}</div>' if look else "")
           + f'<div class="cr-why">{E(rec.get("이유", ""))}</div>'
           f'<div class="cr-act"><a class="st-btn pri" href="/policy">이 후보로 \'정책 선택\'에서 숫자 넣어 보기 →</a></div></div>')
    mx = max((z["annual_saving"] or 0) for z in rows) or 1
    trs = []
    for z in rows:
        is_r = z is rz
        bar = "" if z["current"] else f'<span class="cr-bar" style="width:{(z["annual_saving"] or 0) / mx * 48:.0f}px"></span> '
        trs.append(f'<tr class="{"rec" if is_r else ""}"><td>{E(z["name"])}{" <span class=" + chr(34) + "cr-chip ai" + chr(34) + ">추천</span>" if is_r else ""}</td>'
                   f'<td>{"—" if z["current"] else bar + won(z["annual_saving"])}</td><td>{pc(z["total_benefit"])}</td><td>{pc(z["real_cm"])}</td>'
                   f'<td>{"—" if z["current"] else da.pct(z["avg_change"], 1)}</td>'
                   f'<td class="{"hot" if is_r and hot else ""}">{"—" if z["current"] or d20(z) is None else str(d20(z)) + "곳"}</td>'
                   + (f'<td>{"—" if z["current"] or ok(z) is None else ("맞춤" if ok(z) else "못 맞춤")}</td>' if goals else "") + "</tr>")
    ps = panels(r)
    cmp_ = (f'<div class="cr-sec">후보 비교 — 고르는 데 쓰는 열만</div><div class="tw"><table class="cr-tb"><tr><th>후보</th><th>연 절감</th>'
            f'<th>총 혜택 ÷ 매출총이익</th><th>실질 공헌이익률</th><th>대리점 평균 증감</th><th>20% 넘게 줄어드는 곳</th>{"<th>경영진 목표</th>" if goals else ""}</tr>'
            + "".join(trs) + "</table></div>"
            f'<div class="cr-line"><div class="cr-note">{E("경영진 목표: " + g_txt + " · ") if g_txt else ""}보류는 지급 시점 이동이라 절감이 아님 · 숫자는 모두 계산 엔진, AI가 쓴 숫자 없음</div>'
            f'<a class="st-btn pri" href="/policy#options">선택지 상세 비교 →</a></div>'   # 12/10 사용자: 비교 표 구역 우측 하단
            f'<details class="cr-fx"><summary>후보마다 AI가 고른 조각과 생각 ▸</summary><div class="w">{H.panel_html(ps[1])}</div></details>')
    chips = "".join(f'<span class="cr-chip {"ok" if piece_status(p, cards) == "근거 확실" else ("hy" if piece_status(p, cards).startswith("근거 약함") else "no")}" '
                    f'title="{E(p["진단"])}">{E(p["이름"])}{" · " + E(" / ".join(_range(f, v) for f, v in p["값"].items())) if p["값"] else ""}'
                    f'{"" if piece_status(p, cards) == "근거 확실" else " (" + E(piece_status(p, cards).split(" (")[-1].rstrip(")")) + ")"}</span>' for p in PIECES)
    evidence = (f'<details class="cr-fx cr-ev"><summary>근거 — 채널 진단에서 나온 규칙 조각 {len(PIECES)}개 ▸</summary><div>{chips}</div>'   # 12/10: 필요할 때 펼침
              f'<div class="cr-note">초록 = 근거 확실 · 노랑 = 근거 약함(\'~일 수 있음\'으로 씀) · 마우스를 올리면 진단 결과 · '
              f'<a href="/policy/diag">채널 진단 보기</a></div>'
              f'<details class="cr-fx"><summary>조각 표 (진단 결과 · 규칙 · 근거가 된 진단) · 조각으로 못 만든 진단 ▸</summary><div class="w">{H.panel_html(ps[0])}</div></details></details>')
    style = f"<style>{H.ROOT.replace(':root', '.w').replace('body{', '.w-unused{')}.w{{max-width:none;width:100%;margin:0}}{H.CSS}</style>"
    return dict(style=style, rec=top, compare=cmp_, evidence=evidence, principle=E(r["원칙"]))


def app_panels(cards: dict, diag_ps: list[dict], call=None, goals: Optional[dict] = None) -> list[dict]:
    """앱 '지급 기준안' 탭: 후보 에이전트 판 5개 (기존 안 이야기 없음 — 사용자 12/08)."""
    return panels(run(cards, call, diag_ps, goals))


def write(out_dir: Optional[Path] = None, day: Optional[str] = None, call=None) -> dict:
    from . import diag_panels_html as H
    out_dir = Path(out_dir or Path(__file__).resolve().parents[1] / "docs")
    day = day or dt.date.today().strftime("%Y%m%d")
    r = run(call=call)
    path = out_dir / f"지급기준후보_예상화면_{day}.html"
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(H.page(panels(r), "지급 기준 후보 (AI 에이전트) — 예상 화면"), encoding="utf-8")
    return dict(file=path, result=r)


class _NeedTurn(BaseException):
    """한 차례씩 진행(step)할 때: 저장된 답을 다 쓰면 다음 차례 입력을 들고 멈춤 (에이전트의 예외 처리에 안 걸리게 BaseException)."""
    def __init__(self, prompt: str):
        self.prompt = prompt


def step(state_path: Path, answer_path: Optional[Path] = None, blind: bool = True) -> dict:
    """밖의 AI(블라인드 시험 에이전트 등)가 한 차례씩 답하게 함. 답을 쌓아 처음부터 다시 돌리므로 결과는 항상 같음(재현)."""
    from . import diag_panels
    st = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else dict(answers=[])
    if answer_path:
        st["answers"].append(json.loads(answer_path.read_text(encoding="utf-8")))
    ans, i = st["answers"], [0]

    def call(system, prompt, schema):
        if i[0] < len(ans):
            i[0] += 1
            return ans[i[0] - 1]
        raise _NeedTurn(prompt)
    cards = {c["코드"]: c for c in da.run(discover=False)["카드"]}
    try:
        r = agent(cards, diag_panels.panels(cards), call)
        out = dict(끝=True, source=r["source"], note=r.get("note", ""), 기록=r["기록"], 후보=r["후보"])
    except _NeedTurn as e:
        p = json.loads(e.prompt)
        out = dict(끝=False, 차례=len(ans) + 1, 남은_계산=p["남은_계산"], 남은_차례=p["남은_차례"],
                   직전_결과=p["지금까지"][-1]["결과"] if p["지금까지"] else "첫 차례 — 지시문과 진단 입력을 보고 시작")
    st["last"] = out
    state_path.write_text(json.dumps(st, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return out


if __name__ == "__main__":  # pragma: no cover
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "step":      # python -m w07.criteria_candidates step 상태.json [답.json]
        print(json.dumps(step(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None), ensure_ascii=False, indent=1, default=str))
        sys.exit(0)
    w = write(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    print("화면 →", w["file"], "· 후보 작성:", w["result"]["제안"]["source"], w["result"]["제안"]["note"])
