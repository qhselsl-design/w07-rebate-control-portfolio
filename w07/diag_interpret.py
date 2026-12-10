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

# ---------------------------------------------------------------- 판별 해석 (사용자 12/08)
# 화면 맨 위 '진단 요약': 판마다 분석 결과 한 줄 → AI 해석(무슨 뜻인지) → 대응(기준을 어떻게 고칠지).
# 예: '장려율을 올려도 실적이 늘지 않음' → '장려율에 실적 증가율 연동 필요'. 입력은 판의 결과 줄과 등급뿐.

READ_PROMPT = "r2-20261209"   # 12/09 사용자: 해석은 AI, 대응은 규칙 문장(READ_RULES)
READ_SYSTEM = """당신은 화장품 제조사 대리점 판매장려금 진단의 분석 결과를 경영진에게 풀어 주는 보조자입니다. 쉬운 한국어 합쇼체로 씁니다.
받은 '판' 목록의 판마다 '해석' 한 문장을 씁니다: 그 결과가 장려금 지급 기준에 무슨 뜻인지. (대응은 따로 정해져 있으니 쓰지 않습니다.)
규칙:
1) 결과 문장에 있는 핵심 숫자를 하나 이상 그대로 옮깁니다(예: '대상 2,281만 원 vs 비대상 1,119만 원'). 숫자는 결과 문장에 있는 것만 쓰고, 새로 계산하지 않습니다.
2) 등급을 지킵니다. '확정'은 단정해도 됩니다. '가설'은 반드시 "~일 수 있습니다"로 씁니다.
   '판단 보류'는 결론을 내지 않고, 무엇이 모자라(곳 수, 기간, 우연일 수 있는 차이 등) 아직 말할 수 없는지 씁니다.
3) G-01은 장려율이 동떨어진 대리점 3곳의 정황이며 부정 판단이 아닙니다. 제품 이야기가 아닙니다.
4) 지급 기준(대상·지급률·상한·성장 조건·제품·연체 보류·주기)만 다룹니다. 승인·계좌·관련자 같은 통제 내용과 부정 단정 낱말은 쓰지 않습니다.
5) '확정하기 어렵습니다'처럼 무엇 때문인지 없는 말은 쓰지 않습니다.
답: {"reads": [{"번호": 판 번호, "해석": "..."}]} — 받은 판마다 하나씩."""
READ_SCHEMA = {"type": "object", "properties": {"reads": {"type": "array", "items": {"type": "object", "properties": {
    "번호": {"type": "integer"}, "해석": {"type": "string"}}, "required": ["번호", "해석"]}}},
    "required": ["reads"]}

# AI를 못 부를 때 쓰는 규칙 문장 — 판 결과(등급)에서 바로 나오는 말만
READ_RULES = {
    1: ("규모나 주력 제품 같은 대리점 유형에 따라 장려금을 다르게 줄 근거는 아직 없습니다.",
        "유형별 차등은 미루고 모든 대상에 같은 기준을 씁니다. 곳 수가 늘면 다시 확인합니다."),
    2: ("지금 장려금이 대리점 주문을 시장만큼 키우고 있다는 증거는 없습니다.",
        "장려금 일부를 '시장보다 더 큰 성장'에 붙이는 성장 가산을 검토하고, 대상 감소 여부는 1년 자료로 다시 확인합니다."),
    3: ("매출에 고정된 장려율이 이익의 대부분을 가져가 대리점 채널에 남는 몫이 작습니다.",
        "기본율을 매출이 아니라 매출총이익에 연동하고, 장려금과 할인을 합친 부담에 상한을 둡니다."),
    4: ("장려금만 보면 대리점이 받는 혜택이 실제보다 작게 보입니다.",
        "지급 기준의 상한을 정할 때 장려금과 단가 할인을 합친 '총 혜택'으로 봅니다."),
    5: ("장려금이 주문을 지켜 주는 효과는 확인되지 않았습니다.",
        "대상 범위는 지금대로 두고, 곳 수가 늘면 대상 효과를 다시 확인합니다."),
    6: ("높은 장려율이 성장을 사지 못하고, 이미 있는 실적에 대한 보상이 되고 있을 수 있습니다.",
        "기본율은 모두 같게 두고, 더 주는 몫은 실적 증가율(시장보다 더 큰 성장)에 연동하는 방안을 검토합니다."),
    7: ("G-01 3곳만 다른 기준으로 장려금을 받는 것처럼 보일 수 있습니다 (정황이며 부정 판단 아님).",
        "모든 대상에 같은 산식을 쓰는 방안을 검토하고, 지금의 높은 장려율에는 소명을 받습니다."),
    8: ("원가가 오를수록 장려금 부담이 커지는 구조라 회사가 환율 위험을 혼자 떠안습니다.",
        "기본율을 반기마다 매출총이익률로 다시 계산해 원가 상승을 장려금에도 나눕니다."),
}
_NUM = re.compile(r"[+\-−]?\d+(?:[.,]\d+)?%?")


def read_inputs(ps: list[dict]) -> list[dict]:
    return [dict(번호=p["번호"], 분석=p["제목"], 결과=p["요약"]["글"], 등급=p["요약"]["등급"]) for p in ps if p.get("요약")]


def check_reads(reads: list[dict], inp: list[dict]) -> dict:
    """판 수·숫자(결과 문장에 있는 것만)·금지 낱말·등급(판단 보류면 대응에 '확인', 가설이면 해석에 '수 있')·G-01 판에 제품 이야기 없음."""
    by = {x["번호"]: x for x in inp}
    problems = []
    if sorted(r.get("번호") for r in reads) != sorted(by):
        problems.append("판 수가 맞지 않음")
    for r in reads:
        src = by.get(r.get("번호"))
        if not src:
            continue
        text = f"{r.get('해석', '')} {r.get('대응', '')}"
        # 앞 부호만 다른 숫자(+0.07 ↔ 0.07)는 같은 숫자로 본다 (12/08)
        known = {n.lstrip("+-−") for n in _NUM.findall(src["결과"] + " " + src["분석"])}
        extra = [n for n in _NUM.findall(text) if n.lstrip("+-−") not in known and not re.fullmatch(r"G-0?1|\d", n)]
        if extra:
            problems.append(f"판 {src['번호']}: 결과에 없는 숫자 {', '.join(extra[:3])}")
        hit = [w for w in BANNED if w in text]
        if hit:
            problems.append(f"판 {src['번호']}: 쓰지 않는 낱말 {', '.join(hit)}")
        if src["등급"] not in GRADE_OK and "확인" not in r.get("대응", ""):
            problems.append(f"판 {src['번호']}: {src['등급']}인데 대응이 확인이 아님")
        if src["등급"] == "가설" and "수 있" not in r.get("해석", ""):
            problems.append(f"판 {src['번호']}: 가설인데 단정 (해석은 '~일 수 있습니다')")
        if "G-01" in src["결과"] and "제품" in r.get("해석", ""):
            problems.append(f"판 {src['번호']}: G-01은 대리점 3곳 정황 — 제품 이야기가 아님")
    return dict(ok=not problems, problems=problems)


def read_panels(ps: list[dict]) -> dict:
    """판별 해석. 결과: reads({번호: (해석, 대응)}), source, note, check."""
    inp = read_inputs(ps)
    reads, source, note = None, "", ""
    if config.AI_MODE == "gemini" and inp:
        model = f"Gemini {config.GEMINI_MODEL}"
        key = verify.cache_key("진단 판 해석", dict(판=inp, _prompt=READ_PROMPT), model)
        path = config.AI_CACHE_DIR / f"{key}.json"
        try:
            if path.exists():
                got, source = json.loads(path.read_text(encoding="utf-8")).get("answer"), "Gemini(저장한 답)"
            else:
                ai.clear_pause()  # 앞의 진단 해석(write)이 실패해 쉬는 중이어도 요약 카드 호출은 따로 시도 (12/08)
                got, source = ai._call(READ_SYSTEM, json.dumps({"판": inp}, ensure_ascii=False), READ_SCHEMA), "Gemini"
            reads = [dict(번호=int(r["번호"]), 해석=str(r["해석"]).strip(), 대응=READ_RULES.get(int(r["번호"]), ("", ""))[1])
                     for r in got["reads"]]                                     # 대응은 규칙 문장 (12/09 사용자)
        except Exception as e:  # noqa: BLE001 — 실패하면 규칙 문장으로
            note, reads = f"AI 호출 실패({type(e).__name__}) → 규칙 문장으로 대신", None
        if reads is not None:
            chk = check_reads(reads, inp)
            if not chk["ok"]:
                note, reads = "AI 해석이 검증에 떨어짐(" + "; ".join(chk["problems"][:3]) + ") → 규칙 문장으로 대신", None
            elif source == "Gemini":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"kind": "진단 판 해석", "model": model, "prompt": READ_PROMPT,
                                            "answer": {"reads": [dict(번호=r["번호"], 해석=r["해석"]) for r in reads]}},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
    if reads is None:
        reads = [dict(번호=x["번호"], 해석=READ_RULES[x["번호"]][0], 대응=READ_RULES[x["번호"]][1]) for x in inp if x["번호"] in READ_RULES]
        source = "규칙 문장(AI 없이)"
    else:
        source = f"해석 {source} · 대응 규칙 문장"
    rd = {r["번호"]: (r["해석"], r["대응"]) for r in reads}
    return dict(reads=rd, short=short_reads(rd, ps), source=source, note=note, check=check_reads(reads, inp))


# 카드용 요약 (사용자 12/09: 두 줄로 자르지 말고 요약해서). 원래 해석·대응은 그대로 두고 짧은 판을 따로 만든다.
SHORT_PROMPT = "s2-20261209"
SHORT_MAX = 32   # 카드 한 줄 반 정도 (4열 카드에서 1~2줄)
SHORT_SYSTEM = f"""당신은 경영진용 화면의 카드 문구를 줄이는 편집자입니다. 받은 판마다 '해석'과 '대응' 문장을 각각 {SHORT_MAX}자 이내로 줄입니다.
줄이는 방법 (추출 요약):
- 원래 문장의 낱말을 골라 이어 붙입니다. 원래 문장에 없는 낱말로 바꿔 말하지 않습니다. 주어와 대상을 바꾸지 않습니다.
- 해석: 이유(앞 절)는 빼고 결론(뒷 절)을 남깁니다. 결론을 이해하는 데 꼭 필요한 숫자 하나는 남겨도 됩니다.
- 대응: '무엇을 어떻게'만 남기고 "~하는 것을 추천합니다"는 "~ 추천", "~할 것을 추천합니다"는 "~ 추천"으로 줄입니다.
- 끝은 명사형(~함, ~없음, ~추천, ~확인)으로 맺습니다. 문법이 맞는 완결된 구절이어야 합니다.
- 등급의 말투를 지킵니다: '가설'은 "~수 있음", '판단 보류'는 결론 없이 대응에 '확인'을 넣습니다.
예) 원문 해석 "반품률이 다른 곳보다 높지만 표본이 작아 품질 문제가 있다고 아직 단정할 수 없습니다."
    → "표본이 작아 품질 문제는 아직 단정할 수 없음"
    원문 대응 "반품 사유를 제품별로 나눠 다시 확인하는 것을 추천합니다." → "반품 사유를 제품별로 다시 확인 추천"
답: {{"short": [{{"번호": 판 번호, "해석": "...", "대응": "..."}}]}} — 받은 판마다 하나씩."""
SHORT_SCHEMA = {"type": "object", "properties": {"short": {"type": "array", "items": {"type": "object", "properties": {
    "번호": {"type": "integer"}, "해석": {"type": "string"}, "대응": {"type": "string"}}, "required": ["번호", "해석", "대응"]}}},
    "required": ["short"]}


def _short_ok(sh: dict, full: tuple, grade: str) -> bool:
    """요약 한 판 검증: 길이, 원래 문장에 없는 숫자, 금지 낱말, 판단 보류면 대응에 '확인'."""
    a, b = sh.get("해석", ""), sh.get("대응", "")
    if not a or not b or len(a) > SHORT_MAX + 6 or len(b) > SHORT_MAX + 6:
        return False
    known = {n.lstrip("+-−") for n in _NUM.findall(" ".join(full))}
    if any(n.lstrip("+-−") not in known and not re.fullmatch(r"G-0?1|\d", n) for n in _NUM.findall(f"{a} {b}")):
        return False
    if any(w in f"{a} {b}" for w in BANNED):
        return False
    for short, src in ((a, full[0]), (b, full[1])):     # 원문 낱말로 줄였는지 (글자 두 개 묶음이 원문에 60% 이상)
        bg = [short[i:i + 2] for i in range(len(short) - 1) if " " not in short[i:i + 2]]
        if bg and sum(x in src for x in bg) / len(bg) < 0.6:
            return False
    return grade in GRADE_OK or "확인" in b


def short_reads(reads: dict, ps: list[dict]) -> dict:
    """카드용 요약 {번호: (해석, 대응)}. AI를 못 부르거나 검증에 떨어진 판은 원래 문장 그대로 (화면이 두 줄로 줄여 보임)."""
    grade = {p["번호"]: (p.get("요약") or {}).get("등급", "") for p in ps}
    inp = [dict(번호=n, 등급=grade.get(n, ""), 해석=a, 대응=b) for n, (a, b) in sorted(reads.items())]
    out = dict(reads)
    if config.AI_MODE != "gemini" or not inp:
        return out
    model = f"Gemini {config.GEMINI_MODEL}"
    key = verify.cache_key("진단 판 해석 요약", dict(판=inp, _prompt=SHORT_PROMPT), model)
    path = config.AI_CACHE_DIR / f"{key}.json"
    good: dict = {}
    if path.exists():
        for sh in json.loads(path.read_text(encoding="utf-8")).get("answer", {}).get("short", []):
            good[int(sh["번호"])] = sh
    fresh = False
    for _ in range(2):                                   # 검증에 떨어진 판만 한 번 더 묻는다
        ask = [x for x in inp if x["번호"] not in good]
        if not ask:
            break
        try:
            ai.clear_pause()
            got = ai._call(SHORT_SYSTEM, json.dumps({"판": ask}, ensure_ascii=False), SHORT_SCHEMA)
        except Exception:  # noqa: BLE001 — 실패하면 원래 문장
            break
        for sh in got.get("short", []):
            n = int(sh.get("번호", -1))
            if n in reads and n not in good and _short_ok(sh, reads[n], grade.get(n, "")):
                good[n] = dict(번호=n, 해석=str(sh["해석"]).strip(), 대응=str(sh["대응"]).strip())
                fresh = True
    for n, sh in good.items():
        if n in reads:
            out[n] = (sh["해석"], sh["대응"])
    if fresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "진단 판 해석 요약", "model": model, "prompt": SHORT_PROMPT,
                                    "answer": {"short": [good[n] for n in sorted(good)]}}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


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
