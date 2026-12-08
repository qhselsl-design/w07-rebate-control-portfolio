"""진단 에이전트 — AI 해석 층.

엔진이 만든 카드(질문 T0~T8 + 발견 T9)를 경영진이 읽을 글로 묶는다. 계산·판정은 엔진이 하고, AI는 '읽어 주기'만 한다.

지키는 규칙:
- 입력은 카드뿐. 숫자는 카드에 있는 값만 (policy_memo.check_numbers로 대조).
- 줄마다 근거 카드 코드를 [T0-1]처럼 붙인다. 없는 코드를 대면 탈락.
- 등급을 바꾸지 못한다: 요약·기준 항목 줄은 확정·가설 카드만 인용, 판단 보류 카드는 '더 볼 것'에만.
- 통제 항목(승인자·계좌·관련자·인계 누락)과 부정 단정 낱말을 쓰지 않는다 (M6 정황 ≠ 부정).
- 검증에 떨어지거나 AI를 못 부르면 규칙 문장(템플릿)으로 대신한다. AI는 추천, 결정은 권한 있는 사람(M1~M4).
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from . import ai, config, verify
from . import diag_agent as da
from .policy_memo import check_numbers, one_unit

PROMPT_VERSION = "d1-20261208"
KEYS = ("headline", "by_item", "watch", "new_findings", "next")
SECTIONS = ("한눈에", "기준 항목별 읽기", "더 볼 것 (판단 보류)", "질문 밖 발견", "기준 설계로 넘길 것")
CITE = re.compile(r"\[(T\d-\d+)\]")
BANNED = ("승인자", "계좌", "관련자", "인계 누락", "부정행위", "횡령", "착복", "조작했")
GRADE_OK = ("확정", "가설")

SYSTEM = """당신은 화장품 제조사 대리점 판매장려금의 '진단 결과'를 경영진에게 읽어 주는 보조자입니다. 쉬운 한국어 합쇼체로 씁니다.
규칙:
1) 받은 '카드' JSON만 씁니다. 숫자는 카드의 '현상'·'값'·'등급수'에 있는 것만 그대로 옮깁니다. 새로 계산한 숫자는 쓰지 않습니다.
2) 줄마다 근거 카드 코드를 대괄호로 붙입니다. 예: [T0-1]. 받은 카드에 없는 코드는 쓰지 않습니다. 등급수만 말하는 줄은 [요약]을 붙입니다.
3) 등급을 바꾸지 않습니다. headline·by_item에는 등급이 '확정'·'가설'인 카드만 인용합니다. '가설'은 "~일 수 있습니다"로 씁니다. '판단 보류' 카드는 watch에만 씁니다.
4) 구성: headline(경영진 한눈 요약 3줄) → by_item(기준 항목마다 한 줄, 근거 없으면 '근거 없음') → watch(판단 보류 중 중요한 것 2~4줄과 이유) → new_findings(질문 밖 자동 발견 T9 해석 1~2줄) → next(기준 설계 에이전트로 넘길 것 2~3줄).
5) 추천은 추천이고 결정은 권한 있는 사람이 합니다. 정황은 부정 판단이 아닙니다. 승인 점검·관련자·계좌 같은 통제 내용은 쓰지 않습니다."""

SCHEMA = {"type": "object", "properties": {k: {"type": "array", "items": {"type": "string"}} for k in KEYS},
          "required": list(KEYS)}


# ---------------------------------------------------------------- 입력 (카드만)

_AMT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(억원|만원)")


def _amounts(text: str) -> list[float]:
    """카드 글 속 금액('2억 3,286만 원')을 원 단위 값으로 — 숫자 대조가 금액을 알아보게."""
    return [float(n.replace(",", "")) * (1e8 if u == "억원" else 1e4) for n, u in _AMT.findall(one_unit(text))]


def facts(out: dict) -> dict:
    keep = ("코드", "주제", "질문", "우선", "등급", "근거강도", "현상", "방향", "기준항목", "확실성")
    return dict(등급수=out["등급수"], 기준항목=da.config()["items"],
                _금액=sorted({a for c in out["카드"] if c["등급"] != "참고" for a in _amounts(c["현상"])}),
                카드=[{k: c[k] for k in keep} | ({"값": c["값"]} if c["코드"].startswith("T9") else {})
                    for c in out["카드"] if c["등급"] != "참고"],
                발견=out.get("발견"),
                현업질문=[dict(질문=v["질문"], 답=v["답"], 가정=v["가정"]) for k, v in out["현업질문"].items() if not k.startswith("_")])


# ---------------------------------------------------------------- 규칙 문장 (AI 없이도 같은 틀)

_RANK = {("확정", "강함"): 0, ("확정", "보통"): 1, ("가설", "강함"): 2, ("확정", "약함"): 3, ("가설", "보통"): 4, ("가설", "약함"): 5}


def _short(text: str, n: int = 90) -> str:
    s = text.split(". ")[0]
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"


def template(f: dict) -> dict:
    cards = {c["코드"]: c for c in f["카드"]}
    g = f["등급수"]
    sure = sorted((c for c in cards.values() if c["등급"] in GRADE_OK), key=lambda c: _RANK.get((c["등급"], c["근거강도"]), 9))
    head = [f"카드 확정 {g.get('확정', 0)}개 · 가설 {g.get('가설', 0)}개 · 판단 보류 {g.get('판단 보류', 0)}개입니다. "
            f"기준 설계에 바로 쓸 근거는 확정 카드이고, 가설은 확인이 더 필요합니다. [요약]"]
    for th in da.config()["interpret"]["headline_themes"]:      # 주제마다 한 장: 우선 '상' → 등급·강도 순
        xs = sorted((c for c in sure if c["코드"].startswith(th)), key=lambda c: (c.get("우선") != "상", _RANK.get((c["등급"], c["근거강도"]), 9)))
        if xs and len(head) < 4:
            c = xs[0]
            head.append(f"{c['주제']} — {_short(c['현상'])} ({c['등급']}·근거 {c['근거강도']}"
                        + (", 확인 필요" if c["등급"] == "가설" else "") + f"). [{c['코드']}]")
    by_item = []
    for it in f["기준항목"]:
        xs = sorted((c for c in sure if it in c["기준항목"]), key=lambda c: _RANK.get((c["등급"], c["근거강도"]), 9))
        if xs:
            by_item.append(f"{it}: {xs[0]['방향']} ({xs[0]['등급']}·{xs[0]['근거강도']}"
                           + (f", 함께 본 카드 {len(xs) - 1}개" if len(xs) > 1 else "") + ") "
                           + " ".join(f"[{c['코드']}]" for c in xs[:3]))
        else:
            near = [c for c in cards.values() if it in c["기준항목"] and c["코드"].startswith("T9")]
            by_item.append(f"{it}: 근거 없음 — 확정·가설 카드가 없어 기준 설계 전에 자료 보완이 필요합니다."
                           + (" 질문 밖 후보는 있으나 여러 조합 보정 뒤 남지 않았습니다." if near else ""))
    hold = sorted((c for c in cards.values() if c["등급"] == "판단 보류" and not c["코드"].startswith("T9")),
                  key=lambda c: {"상": 0, "중": 1}.get(c.get("우선"), 2))
    watch = [f"{c['질문']} → 판단 보류 ({c['확실성']}). [{c['코드']}]" for c in hold[:4]]
    found = [c for c in cards.values() if c["코드"].startswith("T9")]
    fd = f.get("발견") or {}
    new = [f"질문 밖 {fd.get('훑은조합', 0)}개 조합을 훑어 후보 {fd.get('후보', 0)}개를 찾았고, 여러 조합 보정 뒤 남은 것은 {fd.get('보정후남음', 0)}개입니다."
           + (f" [{found[0]['코드']}]" if found else "")]
    for c in found[:2]:
        new.append(f"{_short(c['현상'], 120)} — {c['등급']}. [{c['코드']}]")
    nxt = [f"현업 답 '{q['답']}' — 가정: {_short(q['가정'], 80)}" for q in f["현업질문"]]
    return dict(headline=head, by_item=by_item, watch=watch, new_findings=new, next=nxt)


# ---------------------------------------------------------------- 검증

def check(memo: dict, f: dict) -> dict:
    """숫자 대조 + 인용 코드 + 등급 지키기 + 금지 낱말."""
    cards = {c["코드"]: c for c in f["카드"]}
    problems = []
    nums = check_numbers({"diagnosis": [x for k in KEYS for x in memo.get(k, [])]}, f)
    if not nums["ok"]:
        problems.append(f"카드에 없는 숫자: {', '.join(nums['unknown'][:5])}")
    for k in KEYS:
        for line in memo.get(k, []):
            codes = CITE.findall(line)
            bad = [c for c in codes if c not in cards]
            if bad:
                problems.append(f"없는 카드 코드: {', '.join(bad)}")
            if k in ("headline", "by_item"):
                hold = [c for c in codes if c in cards and cards[c]["등급"] not in GRADE_OK]
                if hold:
                    problems.append(f"판단 보류 카드를 결론에 인용: {', '.join(hold)}")
                if not codes and not (k == "by_item" and "근거 없음" in line) and "[요약]" not in line:
                    problems.append(f"근거 코드 없는 줄: {line[:30]}")
            hit = [w for w in BANNED if w in line]
            if hit:
                problems.append(f"쓰지 않는 낱말: {', '.join(hit)}")
    return dict(ok=not problems, problems=problems, numbers=nums)


def _clean(got: Any) -> Optional[dict]:
    if not isinstance(got, dict):
        return None
    out = {k: [str(x).strip() for x in (got.get(k) or []) if str(x).strip()] for k in KEYS}
    return out if out["headline"] and out["by_item"] else None


# ---------------------------------------------------------------- 실행

def write(out: Optional[dict] = None) -> dict:
    """AI 해석. 결과: memo(5부분), sections, check, source, model, note, inputs."""
    out = out or da.run()
    f = facts(out)
    memo, source, model, note = None, "", "", ""
    if config.AI_MODE == "gemini":
        model = f"Gemini {config.GEMINI_MODEL}"
        key = verify.cache_key("진단 해석", dict(f, _prompt=PROMPT_VERSION), model)
        path = config.AI_CACHE_DIR / f"{key}.json"
        if path.exists():
            memo, source = _clean(json.loads(path.read_text(encoding="utf-8")).get("answer")), "Gemini(저장한 답)"
        else:
            try:
                memo, source = _clean(ai._call(SYSTEM, json.dumps({"카드": f}, ensure_ascii=False, default=str), SCHEMA)), "Gemini"
            except Exception as e:  # noqa: BLE001 — 실패하면 규칙 문장으로
                note = f"AI 호출 실패({type(e).__name__}) → 규칙 문장으로 대신"
        if memo is not None:
            chk = check(memo, f)
            if not chk["ok"]:
                note, memo = "AI 해석이 검증에 떨어짐(" + "; ".join(chk["problems"][:3]) + ") → 규칙 문장으로 대신", None
            elif source == "Gemini":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"kind": "진단 해석", "model": model, "prompt": PROMPT_VERSION, "answer": memo},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
        elif not note:
            note = "AI 답 형식 오류 → 규칙 문장으로 대신"
    if memo is None:
        memo, source, model = template(f), "규칙 문장(AI 없이)", ai.MODEL_FAKE
    return dict(memo=memo, sections=list(zip(SECTIONS, (memo[k] for k in KEYS))), check=check(memo, f),
                source=source, model=model, note=note, inputs=f,
                원칙="AI는 카드를 읽어 줄 뿐 판정·등급을 바꾸지 않음. 결정은 권한 있는 사람(M1~M4). 정황 ≠ 부정(M6).")
