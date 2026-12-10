"""AI 정책 메모 (경영진 화면 /policy, 12/06).

입력은 정책 계산 결과 세 가지뿐이다: diagnosis() · compare_options() · 현재 What-If(what_if()).
메모 구성: 진단 3줄 → 추천안과 이유 → 틀릴 수 있는 조건 → 결정 요청.

- 가짜 모드(config.AI_MODE != 'gemini'): 정해진 예시 메모(docs/앱명세_장려금정책_팀원전달.md 6절)를
  계산 결과 숫자로 채워 돌려준다. 숫자를 지어내지 않는다.
- gemini 모드: w07.ai._call(기존 호출부)로 같은 형식의 답을 받는다. 실패하면 가짜 메모로 대신한다.
- 어느 쪽이든 메모 속 숫자를 계산 결과와 자동 대조(check_numbers)해 결과에 없는 숫자를 돌려준다 → 화면 경고.
- AI는 추천만, 정책 확정은 경영진(M1). G-01은 '소명 필요'로만 쓴다(M6).
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable, Optional

from . import ai, config, verify
from . import policy as _policy

MEMO_PROMPT_VERSION = "m1-20261206"
SECTIONS = ("진단", "추천안과 이유", "틀릴 수 있는 조건", "결정 요청")

SYSTEM = """당신은 화장품 제조사의 대리점 판매장려금 정책을 경영진에게 정리해 주는 보조자입니다. 경영진이 바로 읽을 쉬운 한국어 합쇼체로 씁니다.
규칙:
1) 숫자는 받은 '계산 결과' JSON에 있는 값만 씁니다. 새로 더하거나 빼거나 나눠서 만든 숫자는 쓰지 않습니다. 비율은 % 소수 한두 자리, 금액은 만원(쉼표) 또는 억 단위로 반올림합니다.
2) 구성: diagnosis(진단 정확히 3줄) → recommendation(추천안 한 줄과 이유 2~3줄) → risks(추천이 틀릴 수 있는 조건 2~3줄) → decisions(경영진이 정할 일 2~3줄).
3) 추천은 추천일 뿐이고 결정은 경영진이 합니다. 'G-01'은 부정이라고 단정하지 말고 '정황, 소명 필요'로 씁니다.
4) 실적 반응률은 데이터로 알 수 없는 가정값임을 밝힙니다. 연체 보류는 절감이 아니라 지급 시점 이동입니다."""

SCHEMA = {"type": "object", "properties": {
    "diagnosis": {"type": "array", "items": {"type": "string"}},
    "recommendation": {"type": "array", "items": {"type": "string"}},
    "risks": {"type": "array", "items": {"type": "string"}},
    "decisions": {"type": "array", "items": {"type": "string"}},
}, "required": ["diagnosis", "recommendation", "risks", "decisions"]}
KEYS = ("diagnosis", "recommendation", "risks", "decisions")


# ---------------------------------------------------------------- 입력 (계산 결과만)

def facts(diag: dict, cmp: dict, wi: dict) -> dict:
    """AI에 넘길 숫자 묶음. diagnosis · compare_options · what_if 결과에서만 골라 담는다 (그래프용 목록·대리점별 금액은 뺌)."""
    b, g, rel, g1, od = diag["burden"], diag["growth"], diag["relation"], diag["g01"], diag["overdue"]
    cards = []
    for c in cmp["cards"]:
        cards.append({k: c.get(k) for k in (
            "label", "key", "base_rate", "avg_rate", "rebate_to_gp", "half_rebate", "annual_rebate", "annual_saving",
            "half_profit_left", "g01_half", "g01_rate", "agency_avg_change", "agencies_decreased",
            "breakeven_sales_change", "split_gain", "june_before", "june_hold", "june_hold_count", "june_after",
            "growth_bonus", "note")} | {"outlook_rebate_to_gp": c["outlook"]["rebate_to_gp"],
                                        "outlook_rebate_rate": c["outlook"]["rebate_rate"],
                                        "outlook_company_margin": c["outlook"]["company_margin"]})
    case = rel.get("more_sold_less_paid") or {}
    return {
        "진단": {
            "장려금÷매출총이익_지금": b["rebate_to_gp_now"], "장려금÷매출총이익_전망": b["rebate_to_gp_outlook"],
            "전망_반기": b["outlook_half"], "매출총이익률_지금": b["gpm_now"], "매출총이익률_전망": b["gpm_outlook"],
            "현행_장려율": b["current_rate"], "반기_장려금": b["rebate"], "반기_매출총이익": b["gross_profit"],
            "제품군_시장_성장": g["market"], "회사_같은제품_성장": g["company_same_products"],
            "대리점채널_성장": g["channel"], "대리점채널_성장_G01제외": g["channel_ex_g01"], "G01_성장": g["g01"],
            "장려율_다음달실적_상관": rel["corr_rate_next_growth"], "월장려율폭_중앙값": rel["monthly_spread_median"],
            "더팔고덜받은사례_장려금변화": case.get("rebate_change"),
            "G01_최저장려율": g1["min_rate"], "G01_최고장려율": g1["max_rate"], "다른곳_최고장려율": g1["others_max"],
            "G01_반기장려율": g1["rate"], "G01_반기장려금": g1["rebate"], "G01_평균대비_더받은금액": g1["excess_vs_avg"],
            "G01_최대연체일": g1["max_overdue_days"],
            "90일초과연체_총액": od["total"], "90일초과_상위5곳비중": od["top5_share"], "90일초과_상위10곳비중": od["top10_share"],
            "카드": [c["headline"] for c in diag["cards"]],
        },
        "선택지": {"추천": cmp["recommended"], "기간": cmp["period"], "카드": cards},
        "현재_WhatIf": {k: wi.get(k) for k in (
            "label", "base_rate", "avg_rate", "rebate_to_gp", "company_share", "annual_rebate", "annual_profit",
            "annual_saving", "g01_pay", "june_before", "hold", "hold_count", "june_after", "bonus", "assumption")}
        | {"policy": {k: wi["evidence"]["policy"][k] for k in ("share", "ch_gpm", "bonus_rate", "cap_share", "hold_days", "response")}},
    }


# ---------------------------------------------------------------- 숫자 모양

def pct(x: float, nd: int = 1, sign: bool = False) -> str:
    s = f"{x * 100:+.{nd}f}" if sign else f"{x * 100:.{nd}f}"
    return s.replace("-", "−") + "%"


def man(won: float) -> str:
    """원 → 'n,nnn만원' (1억 이상은 'n.nn억', 0은 '0원', 0이 아닌데 반올림하면 0만원인 금액은 '1만원 미만' — 12/09 '0원'·'0만원' 섞임)."""
    if won == 0:
        return "0원"
    if round(won / 1e4) == 0:
        return "1만원 미만"
    if abs(round(won / 1e4)) >= 10_000:  # 반올림해서 1억이 되는 금액(99,999,979원)도 억으로
        return f"{won / 1e8:.2f}".rstrip("0").rstrip(".") + "억원"
    return f"{round(won / 1e4):,}만원"


# ---------------------------------------------------------------- 가짜 메모 (정해진 예시 + 계산 결과 숫자)

def _card(f: dict, key: str) -> dict:
    return next(c for c in f["선택지"]["카드"] if c["key"] == key)


_C_KNOBS = {k: getattr(_policy.Policy(), k) for k in ("share", "ch_gpm", "bonus_rate", "cap_share", "hold_days", "response")}


def fake_memo(f: dict) -> dict:
    d, w = f["진단"], f["현재_WhatIf"]
    rec = f["선택지"]["추천"]
    c, a = _card(f, rec), _card(f, "A")
    half = d["전망_반기"].replace("H2", "년 하반기").replace("H1", "년 상반기")
    diag = [
        f"대리점 장려금이 매출총이익의 {pct(d['장려금÷매출총이익_지금'])}를 가져가고, 원가 추세가 이어지면 {half} {pct(d['장려금÷매출총이익_전망'])}가 됩니다.",
        f"장려금이 성장을 사지 못합니다: 대리점 채널은 연 {pct(d['대리점채널_성장'], sign=True)}인데 제품군 시장은 연 {pct(d['제품군_시장_성장'], sign=True)}이고, "
        f"장려율과 다음 달 실적의 상관은 {d['장려율_다음달실적_상관']:.3f}로 관계가 없습니다.".replace("-0.", "−0."),
        f"G-01은 가장 낮은 달({pct(d['G01_최저장려율'], 2)})에도 다른 대리점의 가장 높은 달({pct(d['다른곳_최고장려율'], 2)})보다 더 받습니다. "
        "정황이며 부정 확정이 아니라 소명이 필요합니다.",
    ]
    recl = [
        f"{c['label'].split()[0]}안({c['label'].split(' ', 1)[1]})을 추천합니다.",
        f"평균 장려율은 {pct(c['avg_rate'], 2)}가 되고 연 약 {man(c['annual_saving'])}을 아끼며, "
        f"실적이 {pct(abs(c['breakeven_sales_change']))} 넘게 줄지 않는 한 현행보다 이익입니다.",
        f"이익 연동이라 원가가 더 올라도 장려금÷매출총이익이 {pct(c['outlook_rebate_to_gp'])}로 유지됩니다(현행은 {pct(a['outlook_rebate_to_gp'])}).",
    ]
    pol = w["policy"]
    if any(abs(pol[k] - v) > 1e-9 for k, v in _C_KNOBS.items()):  # 조절한 값이 추천안(C 기본값)과 다를 때만
        recl.append(f"참고로 지금 What-If 값({w['label']})이면 평균 장려율 {pct(w['avg_rate'], 2)}, 연 절감 {man(w['annual_saving'])}, "
                    f"6월분 보류 {w['hold_count']}곳({man(w['hold'])})입니다.")
    risks = [
        f"대가: 대리점 {c['agencies_decreased']}곳 모두 장려금이 줄어듭니다(평균 {pct(c['agency_avg_change'], sign=True)}). "
        "반발이 크면 첫 반기는 B안으로 G-01만 바로잡는 단계 적용도 가능합니다.",
        "기본율에 쓰는 대리점 채널 이익률은 추정값이라, 대리점 단가가 더 낮으면 기본율이 과하게 잡힙니다.",
        f"6월분은 연체 보류 대상이 {c['june_hold_count']}곳({man(c['june_hold'])})이라 시행 전 회수 독려 기간이 필요합니다. "
        "보류는 절감이 아니라 지급 시점 이동입니다.",
    ]
    if pol["response"]:
        risks.append(f"지금 What-If는 실적 반응률을 장려율 1%p당 {pct(pol['response'])}로 가정했습니다(데이터로 알 수 없는 가정값). "
                     f"이때 연 절감은 {man(w['annual_saving'])}입니다.")
    dec = ["결정 사항: ① 장려금 수준 ② 연체 보류 기준 ③ G-01 처리(지급 보류 → 소명 요청).",
           "결정은 경영진이 합니다. 확정하면 다음 정산부터 적용하고 대리점에 미리 알립니다."]
    return dict(zip(KEYS, (diag, recl, risks, dec)))


# ---------------------------------------------------------------- 숫자 대조

_NUM = re.compile(r"(?<![A-Za-z\d\-‑])([+\-−]?\d[\d,]*(?:\.\d+)?)\s*(%p|%|억원|억|만원|만|원|곳|일|건|개월|배)?")
_SKIP_AFTER = ("년", "월", "H1", "H2", "분기", "반기", "차", "번째", "안")


def _numbers(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        yield float(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _numbers(v)
    elif isinstance(obj, str):  # 카드 제목('64.8% → 73.6%') 같은 글 속 숫자도 결과로 본다
        for m in _NUM.finditer(obj):
            v = float(m.group(1).replace(",", "").replace("−", "-"))
            yield v / 100 if m.group(2) in ("%", "%p") else v


_N = r"\d[\d,]*(?:\.\d+)?"
_MIX_EOK = re.compile(rf"({_N})\s*억\s*({_N})\s*만(?:\s*({_N}))?\s*원?")   # 4억 3,260만 원 / 4억 3,260만 1,825원
_MIX_MAN = re.compile(rf"({_N})\s*만\s*(\d[\d,]*)\s*원")                    # 6,406만 1,825원
_DEC_MAN = re.compile(r"(\d[\d,]*\.\d+)\s*만\s*원")                          # 1,807.89만원
_BIG_WON = re.compile(r"(?<![\d,.만억])(\d{1,3}(?:,\d{3})+|\d{5,})\s*원")             # 99,999,979원 (1만원 이상만)


def _f(x: str) -> float:
    return float(x.replace(",", "")) if x else 0.0


def one_unit(text: str) -> str:
    """금액을 한 단위로 고쳐 쓴다 (12/07): '4억 3,260만 원' → '4.33억원', '6,406만 1,825원' → '6,406만원', '1,807.89만원' → '1,808만원', '99,999,979원' → '1억원'(1만원 이상).
    화면 표기를 통일하고, 숫자 대조가 섞어 쓴 금액을 반쪽씩 읽어 오탐하는 것을 막는다."""
    text = _MIX_EOK.sub(lambda m: man(_f(m.group(1)) * 1e8 + _f(m.group(2)) * 1e4 + _f(m.group(3))), text)
    text = _MIX_MAN.sub(lambda m: man(_f(m.group(1)) * 1e4 + _f(m.group(2))), text)
    text = _DEC_MAN.sub(lambda m: man(_f(m.group(1)) * 1e4), text)
    return _BIG_WON.sub(lambda m: man(_f(m.group(1))) if _f(m.group(1)) >= 1e4 else m.group(0), text)


def check_numbers(memo: dict, f: dict) -> dict:
    """메모의 숫자를 계산 결과(f)와 대조한다. 결과: checked(대조한 수), unknown(결과에 없는 숫자 글).
    표시 자릿수만큼의 반올림 차이는 같은 숫자로 본다. 연·월·분기 같은 날짜 숫자와 ①②③ 번호는 대조하지 않는다."""
    vals = [abs(v) for v in _numbers(f)]
    checked, unknown = 0, []
    for line in (one_unit(x) for k in KEYS for x in memo.get(k, [])):  # 섞어 쓴 금액은 한 숫자로 읽음
        for m in _NUM.finditer(line):
            raw, unit = m.group(1), m.group(2) or ""
            tail = line[m.end(1):m.end(1) + 3].lstrip()
            if not unit and tail.startswith(_SKIP_AFTER):
                continue
            if unit == "%p" and line[m.end():].startswith("당"):  # '장려율 1%p당'은 단위 설명
                continue
            if re.fullmatch(r"20\d\d", raw.replace(",", "")) and not unit:
                continue
            num = raw.replace(",", "").replace("−", "-").lstrip("+")
            v = abs(float(num))
            dec = len(num.split(".")[1]) if "." in num else 0
            step = 10 ** -dec
            if unit in ("%", "%p"):
                cand, tol = v / 100, step / 100 / 2
            elif unit in ("억", "억원"):
                cand, tol = v * 1e8, step * 1e8 / 2
            elif unit in ("만", "만원"):
                cand, tol = v * 1e4, step * 1e4 / 2
            else:
                cand, tol = v, step / 2
            checked += 1
            ok = any(abs(x - cand) <= tol + 1e-9 for x in vals)
            if not ok and not unit:  # 단위 없는 숫자는 % 값으로도 본다 (예: '15.58')
                ok = any(abs(x * 100 - v) <= step / 2 + 1e-9 for x in vals)
            if not ok:
                unknown.append(m.group(0).strip())
    return dict(checked=checked, unknown=unknown, ok=not unknown)


# ---------------------------------------------------------------- 실행

def _clean(got: Any) -> Optional[dict]:
    if not isinstance(got, dict):
        return None
    out = {k: [str(x).strip() for x in (got.get(k) or []) if str(x).strip()] for k in KEYS}
    return out if out["diagnosis"] and out["recommendation"] else None


def write(diag: dict, cmp: dict, wi: dict) -> dict:
    """AI 정책 메모. 결과: memo(4부분), sections(제목, 줄들), check(숫자 대조), source, model, inputs(넘긴 숫자 묶음)."""
    f = facts(diag, cmp, wi)
    memo, source, model, note = None, "", "", ""
    if config.AI_MODE == "gemini":
        model = f"Gemini {config.GEMINI_MODEL}"
        key = verify.cache_key("정책 메모", dict(f, _prompt=MEMO_PROMPT_VERSION), model)
        path = config.AI_CACHE_DIR / f"{key}.json"
        if path.exists():
            memo, source = _clean(json.loads(path.read_text(encoding="utf-8")).get("answer")), "Gemini(저장한 답)"
        else:
            try:
                got = ai._call(SYSTEM, json.dumps({"계산 결과": f}, ensure_ascii=False, default=str), SCHEMA)
                memo, source = _clean(got), "Gemini"
                if memo:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({"kind": "정책 메모", "model": model, "prompt": MEMO_PROMPT_VERSION,
                                                "answer": memo}, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as e:  # noqa: BLE001 — 실패하면 예시 메모로 대신
                note = f"AI 호출 실패({type(e).__name__}) → 예시 메모로 대신"
        if memo is None and not note:
            note = "AI 답 형식 오류 → 예시 메모로 대신"
    if memo is None:
        memo, source, model = fake_memo(f), "가짜 AI(예시 메모)", ai.MODEL_FAKE
    return dict(memo=memo, sections=list(zip(SECTIONS, (memo[k] for k in KEYS))), check=check_numbers(memo, f),
                source=source, model=model, note=note, inputs=f)
