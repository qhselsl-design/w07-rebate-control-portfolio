"""AI 결과 검증 단계 (AI위임방안 §4.8, §4.11 검증, 결정목록 C19).

흐름(§4.5 B 방식): 코드가 사실 계산 → AI 호출 → **검증(이 모듈)** → 신뢰도 → 사람 확정.

- L1 코드 검사: 형식, 숫자 대조, 인용 대조, 규칙 바닥선, 사람 확정 표시(M4), 금지 표현(M6),
  고정 문구(정황 ≠ 부정, 과거 건 현재 기준), 자료 한계 필수 칸, 반대 해석 필수 여부(G33)
- 신뢰도 두 가지(코드가 계산, AI 자기 확신은 참고만):
  · 사실 정확도: 숫자·인용 대조 결과
  · 권고 확신: 규칙과의 관계, 자료 충분성, 반복 비교(L3) 결과
- L2 검증 AI와 L3 반복 비교는 실제 AI 연결(11/22) 뒤 `run_checked`의 `checker`·`repeats`로 붙인다.

원칙: 검사에 걸린 AI 답은 규칙 문장으로 대체한다. 어떤 경우에도 결정은 사람이 한다(M4).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Callable, Optional

PROMPT_VERSION = "v9-20261124"  # v9: 사후검토 요약체  # v6: 증빙 불일치 회차 기준(G44), v7: 사후검토(C4), v8: 미확인 사실 단정 검사  # 지시문·검사 규칙을 바꾸면 올린다 (같은 입력 저장 답 재사용 키)

# 권고 엄격도 순위: 숫자가 클수록 엄격하다. 규칙 결과(바닥선)보다 느슨한 권고는 받지 않는다.
RANK = {
    "승인": {"승인": 0, "조건부승인": 1, "보류": 2, "반려": 3},
    "소명요청": {"인정": 0, "추가자료 요청": 1, "불인정": 1, "관계해소상신": 1},
    "사후검토": {"사후 승인": 0, "추가 확인 요청": 1, "회수 협의": 1},
}
REQUIRED = ("recommendation", "summary", "rules", "evidence", "missing_info", "confidence", "needs_human")

# M6·D7: 정황을 부정으로 단정하는 표현
FORBIDDEN = re.compile(r"부정(?!확|적|기)|횡령|과다\s?지급|사기|착복|편취|불법|비리")
NEGATION = re.compile(r"아님|아닙니다|아니다|아니며|아니고|않|없습니다|단정하지|판단하지")
NOT_FRAUD = re.compile(r"부정\s?판단(이|을)?\s?(아님|아닙니다|하지 않)|부정을 뜻하지 않|부정으로 단정하지 않")
CITE = re.compile(r"\b(?:RB|DP|AR|D|G)-\d+\b")
WON = re.compile(r"(\d[\d,]*)\s*원")
MAN = re.compile(r"(\d[\d,]*)\s*만")
COUNT = re.compile(r"(\d[\d,]*)\s*건")
PAST = re.compile(r"1~5월|권한\s?미달|과거")
# 원본에 기록이 없어 알 수 없는 것(D1 승인 당시 관계, D3 승인자가 합산을 알았는지·승인 요청에 합산액이 있었는지,
# D6 반려 사유, D7 금액 적정성)을 사실처럼 쓰는 문장. 같은 문장에 '확인할 수 없음'·가능성 표현이 있으면 통과
UNKNOWN_CLAIM = re.compile(
    r"(승인\s?당시(에도|에는|부터)?\s?(이미\s?)?관련자(였|이었|임|이다))"
    r"|((그룹\s?)?합산(액)?(을|이|은)?\s?(볼 수 없었|보지 못했|몰랐|모르고|알고도|알면서|확인하지 않))"
    r"|(합산\s?(칸|항목|란)이\s?없(어|었|어서))"
    r"|((대리점\s?)?(하나씩|단위로)\s?(보고|판단해|판단하여)\s?전결했)"
    r"|(반려\s?사유(는|가)\s?[^.]{0,20}(였|이었|입니다|이다))"
    r"|((장려금|금액)(이|은)?\s?(적정했|적정합니다|과다했|과다합니다|부풀려))")
HEDGE = re.compile(r"확인할 수 없|확인 불가|알 수 없|모릅니다|모름|기록이 없|가능성|수 있습니다|수 있음|였다면|었다면|라면|판정이 아닙|아닙니다|않습니다")

LEVELS = ["낮음", "중간", "높음"]


# ---------------------------------------------------------------- 사실에서 허용 값 모으기

def _walk(obj, ints: set[int], texts: list[str]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, int):
        ints.add(obj)
    elif isinstance(obj, str):
        texts.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _walk(v, ints, texts)
    elif isinstance(obj, (list, tuple, set)):
        ints.add(len(obj))
        for v in obj:
            _walk(v, ints, texts)


def allowed(facts: dict) -> tuple[set[int], set[str]]:
    ints: set[int] = set()
    texts: list[str] = []
    _walk(facts, ints, texts)
    for t in texts:  # 사실 속 글(예: 대리점 회신 문장)에 있는 숫자는 인용해도 된다
        ints.update(_num(m) for rx in (WON, COUNT) for m in rx.findall(t))
        ints.update(_num(m) * 10_000 for m in MAN.findall(t))
    ids = {m for t in texts for m in CITE.findall(t)}
    return ints, ids


def _answer_text(answer: dict) -> str:
    parts = [str(answer.get("summary", ""))]
    for k in ("evidence", "missing_info", "counter", "limits", "conditions"):
        v = answer.get(k) or []
        parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
    for v in (answer.get("report") or {}).values():  # C4 사후검토 보고서도 같은 검사
        parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
    for v in (answer.get("brief") or {}).values():  # C19 결재 브리핑도 같은 검사를 받는다
        parts.extend(str(x) for x in (v if isinstance(v, list) else [v]))
    return "\n".join(parts)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.。!?])\s+|\n|;", text) if s.strip()]


def _num(s: str) -> int:
    return int(s.replace(",", ""))


# ---------------------------------------------------------------- L1 코드 검사

def _check(name: str, ok: bool, severity: str, detail: str) -> dict:
    """severity: 버림(AI 결과를 쓰지 않음) / 수정(다시 쓰게 함) / 참고(신뢰도에만 반영)."""
    return {"name": name, "ok": ok, "severity": severity, "detail": detail}


def counter_required(facts: dict, answer: dict) -> list[str]:
    """G33 반대 해석이 필요한 이유. 비어 있으면 필요 없음."""
    why = []
    signals = facts.get("reference_signals") or []
    if signals and answer.get("recommendation") not in ("승인", "인정"):
        why.append("참고 신호를 권고 근거로 씀")
    rows = facts.get("evidence_rows")
    if rows is not None and 0 < rows <= 2:
        why.append(f"근거 행 {rows}건뿐")
    if facts.get("limits"):
        why.append("자료 한계 있음")
    return why


def l1(kind: str, facts: dict, answer: dict) -> list[dict]:
    out: list[dict] = []
    missing = [k for k in REQUIRED if k not in answer]
    ranks = RANK.get(kind, {})
    rec = answer.get("recommendation")
    out.append(_check("형식", not missing and rec in ranks, "버림",
                      "필수 칸 누락: " + ", ".join(missing) if missing else
                      (f"추천 값 '{rec}'이(가) 허용 목록 밖" if rec not in ranks else "필수 칸·추천 값 정상")))
    if missing or rec not in ranks:
        return out

    out.append(_check("사람 확정 표시(M4)", answer.get("needs_human") is True, "버림",
                      "needs_human=True" if answer.get("needs_human") is True else "AI가 확정하려 함"))

    floor = facts.get("floor")
    if floor in ranks:
        ok = ranks[rec] >= ranks[floor]
        out.append(_check("규칙 바닥선", ok, "버림",
                          f"규칙 결과 '{floor}' 이상" if ok else f"규칙 결과 '{floor}'보다 느슨한 '{rec}'"))

    text = _answer_text(answer)
    ints, ids = allowed(facts)

    bad_nums, checked = [], 0
    for m in WON.finditer(text):
        checked += 1
        if _num(m.group(1)) not in ints:
            bad_nums.append(m.group(0))
    for m in MAN.finditer(text):
        checked += 1
        n = _num(m.group(1))
        if not any(a >= 10_000 and (a // 10_000 == n or round(a / 10_000) == n) for a in ints):
            bad_nums.append(m.group(0))
    for m in COUNT.finditer(text):
        checked += 1
        if _num(m.group(1)) not in ints:
            bad_nums.append(m.group(0))
    out.append(_check("숫자 대조", not bad_nums, "버림",
                      ("시스템 값에 없는 숫자: " + ", ".join(bad_nums)) if bad_nums else f"{checked}개 일치"))

    cites = set(CITE.findall(text))
    bad_ids = sorted(cites - ids)
    out.append(_check("인용 대조", not bad_ids, "버림",
                      ("없는 번호 인용: " + ", ".join(bad_ids)) if bad_ids else f"{len(cites)}개 일치"))

    bad_words = [s.strip()[:60] for s in _sentences(text) if FORBIDDEN.search(s) and not NEGATION.search(s)]
    out.append(_check("금지 표현(M6)", not bad_words, "수정",
                      ("단정 표현: " + " / ".join(bad_words)) if bad_words else "단정 표현 없음"))

    if facts.get("reference_signals"):
        ok = bool(NOT_FRAUD.search(text))
        out.append(_check("고정 문구: 정황 ≠ 부정", ok, "수정",
                          "참고 신호를 정황으로 표시" if ok else "참고 신호가 있는데 '부정 판단 아님' 문구 없음"))

    if facts.get("past_gap_count") and PAST.search(text):
        ok = "현재" in text and "기준" in text
        out.append(_check("고정 문구: 과거 건 현재 기준", ok, "수정",
                          "현재 마스터 기준임을 밝힘" if ok else "과거 건을 말하면서 '현재 기준' 표시 없음(D1)"))

    unknown = [s.strip()[:60] for s in _sentences(text) if UNKNOWN_CLAIM.search(s) and not HEDGE.search(s)]
    out.append(_check("미확인 사실 단정(D1·D3·D6·D7)", not unknown, "수정",
                      ("원본에 없는 사실을 단정: " + " / ".join(unknown)) if unknown else "원본에 없는 사실을 단정하지 않음"))

    if facts.get("post_review"):  # §4.12 고정 문구(필수): 현재 기준 권한 미달 + 승인 당시 관계 확인 불가
        ok = "승인 당시" in str(answer.get("summary", "")) and bool(re.search(r"확인할 수 없|확인 불가", str(answer.get("summary", ""))))
        out.append(_check("고정 문구: 승인 당시 관계 확인 불가", ok, "수정",
                          "요약에 고정 문구 있음" if ok else "요약에 '승인 당시 관련자였는지 확인할 수 없음'이 없음(D1)"))

    if facts.get("limits"):
        ok = bool(answer.get("limits"))
        out.append(_check("자료 한계 칸", ok, "수정", "자료 한계 적음" if ok else "자료 한계 칸이 비어 있음"))

    if facts.get("questions") and answer.get("items") is not None:
        st = {q["id"]: q["status"] for q in facts["questions"]}
        wrong = [i["id"] for i in answer["items"] if st.get(i["id"]) != i.get("status")]
        miss = sorted(set(st) - {i["id"] for i in answer["items"]})
        out.append(_check("항목 대조(G39)", not wrong and not miss, "버림",
                          ("상태가 사실과 다름: " + ", ".join(wrong) if wrong else "") + (" 빠진 항목: " + ", ".join(miss) if miss else "")
                          if wrong or miss else f"질문 {len(st)}개 상태 일치"))
    acct = account_check(facts, answer)
    if acct:
        out.append(acct)
    if facts.get("condition_options") is not None and answer.get("conditions"):
        bad_c = [c for c in answer["conditions"] if c not in facts["condition_options"]]
        out.append(_check("조건 목록(G34)", not bad_c, "수정",
                          ("목록 밖 조건: " + ", ".join(bad_c)) if bad_c else f"제안 조건 {len(answer['conditions'])}개 목록 안"))
    if facts.get("options"):
        b = answer.get("brief") or {}
        lack = [k for k in ("요약", "왜 왔는지", "규칙상 사실", "권고") if not b.get(k)]
        out.append(_check("결재 브리핑 칸", not lack, "수정",
                          ("빈 칸: " + ", ".join(lack)) if lack else "요약·왜 왔는지·규칙상 사실·권고 있음"))
    why = counter_required(facts, answer)
    if why:
        ok = bool(answer.get("counter"))
        out.append(_check("반대 해석(G33)", ok, "수정",
                          ("필요(" + ", ".join(why) + ") · 적음") if ok else "필요(" + ", ".join(why) + ")한데 없음"))
    return out


def _digits(text: str) -> str:
    return re.sub(r"\D", "", str(text))


def mismatch_rec(round_no: int) -> str:
    """증빙 값이 정정 값과 다를 때 추천 (G44): 첫 회신은 다시 받을 기회(추가자료 요청), 두 번째부터 불인정."""
    return "추가자료 요청" if round_no <= 1 else "불인정"


def account_check(facts: dict, answer: dict) -> Optional[dict]:
    """소명 회신: AI가 첨부에서 읽은 계좌번호(extracted)를 정정 값과 코드로 대조한다.
    AI는 파일을 읽고, 코드는 읽은 값을 시스템 값과 맞춰 본다(은행명·띄어쓰기·'-'는 무시하고 숫자만 비교).
    AI가 읽은 값이 정정 값과 다른데 '인정'을 추천하면 다시 쓰게 한다. 진위(위조 여부)는 확인하지 못한다."""
    if "extracted" not in answer:
        return None
    want = {d["후"]: _digits(d["후"]) for d in facts.get("correction_detail", []) if d.get("항목") == "정산계좌"}
    if not want:
        return None
    got = [x for x in answer.get("extracted") or [] if x.get("항목") == "계좌번호" and _digits(x.get("값", ""))]
    target = ", ".join(want)
    if not got:
        return _check("계좌번호 대조(코드)", False, "참고", f"AI가 첨부에서 계좌번호를 읽어 내지 않음 (정정 값 {target})")
    rows, bad = [], []
    for x in got:
        same = _digits(x["값"]) in want.values()
        rows.append(f"{x.get('file', '첨부')} {x['값']} {'=' if same else '≠'} 정정 값 {target}")
        if not same:
            bad.append(x)
    if bad:  # G44 (11/22): 첫 회신에서 다르면 추가자료 요청, 추가자료 요청 뒤 회신도 다르면 불인정
        rec, rnd = answer.get("recommendation"), int(facts.get("round") or 1)
        want_rec = mismatch_rec(rnd)
        if rec != want_rec and rec != "관계해소상신":
            return _check("계좌번호 대조(코드)", False, "수정",
                          f"첨부 계좌가 정정 값과 다름({rnd}번째 회신) → '{want_rec}'이어야 하는데 '{rec}' 추천: " + "; ".join(rows))
    return _check("계좌번호 대조(코드)", True, "참고", "; ".join(rows) + (" → 불일치" if bad else " → 일치"))


# ---------------------------------------------------------------- 신뢰도

def _down(level: str) -> str:
    return LEVELS[max(0, LEVELS.index(level) - 1)]


# L2 검증 AI 체크리스트 (§4.8). 3·4번 지적은 신뢰도 '낮음', 나머지는 '중간'까지
L2_ITEMS = {1: "근거가 결론을 뒷받침", 2: "반대 근거·다른 해석", 3: "원본 규칙과 어긋남 없음",
            4: "확인 안 된 것을 사실처럼 쓰지 않음", 5: "확신이 근거에 맞음", 6: "보류 권고 시 지연 영향"}
L2_SEVERE = {3, 4}


def l2_checks(facts: dict, l2: Optional[dict]) -> list[dict]:
    """L2 검증 AI의 지적을 검사 항목으로 바꾼다. 검증 AI가 없는 번호를 인용하면 그 지적은 쓰지 않는다(L1로 다시 대조)."""
    if not l2:
        return []
    _, ids = allowed(facts)
    out = []
    for it in l2.get("items", []):
        no = it.get("no")
        if no not in L2_ITEMS or it.get("ok", True):
            continue
        reason = str(it.get("reason", ""))[:200]
        bad = sorted(set(CITE.findall(reason)) - ids)
        if bad:
            continue
        out.append(_check(f"L2 {no}. {L2_ITEMS[no]}", False, "수정", reason or "지적"))
    return out


def verify(kind: str, facts: dict, answer: dict, repeats: Optional[list[str]] = None,
           l2: Optional[dict] = None) -> dict:
    """L1 검사(+ L2 지적) + 신뢰도 두 가지. repeats: L3 반복 비교로 얻은 다른 회차 추천(없으면 L3 미실시).
    l2: L2 검증 AI 결과 {items: [{no, ok, reason}]} (없으면 L2 미실시)."""
    checks = l1(kind, facts, answer)
    if not any(not c["ok"] and c["severity"] == "버림" for c in checks):
        checks += l2_checks(facts, l2)
    fails = [c for c in checks if not c["ok"]]
    verdict = "버림" if any(c["severity"] == "버림" for c in fails) else ("수정 필요" if fails else "통과")
    reasons: list[str] = []

    by = {c["name"]: c for c in checks}
    nums, cites = by.get("숫자 대조"), by.get("인용 대조")
    if nums is None or cites is None:
        fact = "낮음"
        reasons.append("형식 오류로 사실 대조 불가")
    elif not (nums["ok"] and cites["ok"]):
        fact = "낮음"
        reasons.append("사실 대조 실패: " + "; ".join(c["detail"] for c in (nums, cites) if not c["ok"]))
    elif nums["detail"].startswith("0개") and cites["detail"].startswith("0개"):
        fact = "중간"
        reasons.append("대조할 숫자·번호가 없음")
    else:
        fact = "높음"
        reasons.append(f"숫자 {nums['detail']}, 인용 {cites['detail']}")

    ac = by.get("계좌번호 대조(코드)")
    if ac and ac["severity"] != "참고" and not ac["ok"]:
        fact = "낮음"
        reasons.append("계좌번호 대조와 추천이 맞지 않음")
    elif ac and ac["ok"] and fact == "중간":
        fact = "높음"
        reasons.append(f"계좌번호 코드 대조: {ac['detail']}")

    if verdict == "버림":
        rec = "없음"
        reasons.append("AI 결과 버림 → 규칙 결과로 대체: " + "; ".join(c["detail"] for c in fails if c["severity"] == "버림"))
    else:
        rec = "높음"
        ranks = RANK[kind]
        floor = facts.get("floor")
        if floor in ranks and ranks[answer["recommendation"]] > ranks[floor]:
            rec = "중간"
            reasons.append(f"규칙 결과({floor})보다 엄격한 권고 → 근거 확인 필요")
        l2_fails = [c for c in fails if c["name"].startswith("L2 ")]
        if any(int(c["name"].split()[1].rstrip(".")) in L2_SEVERE for c in l2_fails):
            rec = "낮음"
            reasons.append("L2 검증 AI가 규칙 위반·미확인 단정을 지적")
        elif l2_fails:
            rec = min(rec, "중간", key=LEVELS.index)
            reasons.append("L2 검증 AI가 누락·과신을 지적")
        if verdict == "수정 필요":
            rec = _down(rec)
            reasons.append("검사 지적: " + "; ".join(c["detail"] for c in fails))
        if l2 is None:
            reasons.append("L2 검증 AI 미실시")
        elif not l2_fails:
            reasons.append("L2 검증 AI 통과")
        if facts.get("limits") or (facts.get("evidence_rows") is not None and 0 < facts["evidence_rows"] <= 2):
            rec = _down(rec)
            reasons.append("자료 부족 → 한 단계 낮춤: " + ", ".join(facts.get("limits") or ["근거 행 적음"]))
        if repeats is None:
            reasons.append("반복 비교(L3) 미실시")
        elif any(r != answer["recommendation"] for r in repeats):
            rec = "낮음"
            reasons.append("반복 비교 결론이 다름(의견 갈림): " + ", ".join([answer["recommendation"]] + repeats))
        else:
            reasons.append(f"반복 비교 {len(repeats) + 1}회 결론 같음")
        reasons.append(f"AI 자체 확신 '{answer.get('confidence', '-')}'은 참고만")

    return {"verdict": verdict, "fact_accuracy": fact, "rec_confidence": rec, "reasons": reasons,
            "checks": checks, "counter_required": counter_required(facts, answer) if verdict != "버림" else [],
            "prompt_version": PROMPT_VERSION}


# ---------------------------------------------------------------- 호출 + 검증 + 저장 답

def cache_key(kind: str, facts: dict, model: str) -> str:
    raw = json.dumps({"kind": kind, "facts": facts, "model": model, "prompt": PROMPT_VERSION},
                     ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def run_checked(kind: str, facts: dict, produce: Callable[[Optional[list[str]]], dict],
                fallback: Callable[[], dict], model: str, cache_dir: Optional[Path] = None,
                repeats: int = 0, deterministic: bool = False,
                checker: Optional[Callable[[dict], dict]] = None,
                produce_repeat: Optional[Callable[[], dict]] = None) -> dict:
    """AI 호출 → 검증(L1 → L2) → (수정 1회) → 실패 시 규칙 문장. 결과: answer, verify, source, model, key.

    produce(feedback): AI 답을 만든다. feedback은 다시 쓰게 할 때 검사 지적 목록.
    fallback(): AI가 없거나 검사에 걸렸을 때 쓰는 규칙 문장(가짜 AI).
    deterministic: 가짜 AI처럼 같은 입력에 같은 답이면 수정 요청·반복 비교·저장을 하지 않는다.
    checker(answer): L2 검증 AI. L1을 통과한 답만 보낸다. 실패하면 L2 없이 진행한다.
    produce_repeat(): L3 반복 비교용 호출(없으면 produce(None)). 같은 답만 나오지 않게 온도를 올려 부른다.
    저장한 답에는 L2 결과와 반복 결과도 함께 남겨, 다시 만들 때 AI를 다시 부르지 않는다.
    """
    key = cache_key(kind, facts, model)
    path = cache_dir / f"{key}.json" if cache_dir else None
    source = "AI"
    answer: Optional[dict] = None
    saved: dict = {}
    if path and path.exists():
        try:  # 11/30 두 프로세스가 같은 파일을 동시에 써서 깨진 저장 답은 없는 것으로 보고 다시 부른다
            saved = json.loads(path.read_text(encoding="utf-8"))
            answer, source = saved["answer"], "저장한 답"
        except (ValueError, KeyError):
            saved = {}
    if answer is None:
        try:
            answer = produce(None)
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 결재는 규칙 문장으로 계속
            ans = fallback()
            v = verify(kind, facts, ans)
            v["reasons"].insert(0, f"AI 호출 실패({type(e).__name__}) → 규칙 문장 사용, AI 브리핑 없음")
            return {"answer": ans, "verify": v, "source": "규칙 문장(AI 실패)", "model": "규칙", "key": key}

    live = not deterministic and source == "AI"
    reps: Optional[list[str]] = saved.get("repeats")
    if repeats and live:
        reps = []
        for _ in range(repeats):
            try:
                reps.append((produce_repeat or (lambda: produce(None)))().get("recommendation", "?"))
            except Exception:  # noqa: BLE001
                reps.append("호출 실패")
        reps = [r for r in reps if r != "호출 실패"] or None  # 호출 실패는 의견 갈림으로 치지 않는다

    def _l2(ans: dict) -> Optional[dict]:
        if not (checker and live):
            return None
        try:
            return checker(ans)
        except Exception:  # noqa: BLE001 — L2가 실패해도 L1 결과로 진행
            return None

    l2 = saved.get("l2")
    v = verify(kind, facts, answer, reps, l2)
    if live and v["verdict"] != "버림":
        l2 = _l2(answer)
        v = verify(kind, facts, answer, reps, l2)

    if v["verdict"] == "수정 필요" and live:
        try:
            second = produce([c["detail"] for c in v["checks"] if not c["ok"]])
            v2 = verify(kind, facts, second, reps)
            l2b = _l2(second) if v2["verdict"] != "버림" else None
            v2 = verify(kind, facts, second, reps, l2b)
            if v2["verdict"] != "버림":
                answer, v, l2 = second, v2, l2b
                v["reasons"].insert(0, "검사 지적 후 1회 다시 씀")
        except Exception:  # noqa: BLE001
            pass
    if l2 is not None:
        v["l2"] = l2
    # 검사에 걸린 답도 저장한다: 화면을 누를 때마다 다시 만들어지므로(S1) 같은 입력으로 AI를 계속 부르지 않게
    if path and live:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")  # 11/30 다 쓴 뒤 한 번에 바꿔 끼움 (동시에 써도 깨지지 않게)
        tmp.write_text(json.dumps({"kind": kind, "model": model, "prompt": PROMPT_VERSION, "answer": answer,
                                   "l2": l2, "repeats": reps}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    if v["verdict"] == "수정 필요":
        v["verdict"] = "사람 확인"
        v["reasons"].insert(0, "검사 지적이 남아 사람 확인으로 넘김")

    if v["verdict"] == "버림":
        bad = v
        answer = fallback()
        v = verify(kind, facts, answer)
        v["reasons"].insert(0, "AI 답이 검사에 걸려 버림 → 규칙 문장 사용: " +
                            "; ".join(c["detail"] for c in bad["checks"] if not c["ok"]))
        v["discarded"] = bad
        return {"answer": answer, "verify": v, "source": "규칙 문장(검사 실패)", "model": "규칙", "key": key}

    return {"answer": answer, "verify": v, "source": source, "model": model, "key": key}


# ---------------------------------------------------------------- 승인 건: AI가 찾은 확인할 점 검사 (11/22)

PCT = re.compile(r"(\d+(?:\.\d+)?)\s*%")
# 이력표가 말하지 않는 상태·관계 (11/22: 'D-017 5월 반려가 남아 있어 6월과 연계' 같은 덧붙임)
UNSUPPORTED = re.compile(r"남아\s?있|미해결|해소되지\s?않|처리되지\s?않|연계|연관|관련성|의도|고의|숨기|회피|우회")
NO_BASIS = re.compile(r"원본에\s?없|알\s?수\s?없|근거(가)?\s?없")  # '연계 여부는 원본에 없음'처럼 모른다고 밝힌 문장은 허용
WON_PT = re.compile(r"(\d[\d,]*)\s*원(?!본)")  # '2026-05 원본 상태'의 05를 금액으로 읽지 않게
DATE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")


SAME_PERSON = ("동명이인 예상", "동일인 가능성", "판단 보류")  # ai.SAME_PERSON과 같게 (순환 import 피함)


def check_points(hist: dict, items: list) -> tuple[list[dict], list[dict]]:
    """AI가 찾은 확인할 점을 항목마다 검사한다. 걸린 항목만 빼고(이유를 남김) 나머지는 그대로 쓴다.
    검사: 형식(필수 칸), 근거 종류가 그 대리점 이력과 맞음, 대리점 번호가 이력표에 있음, 금액·건수·장려율·날짜가 이력표 값, 단정 표현 없음,
    이력표에 없는 상태·관계(남아 있다, 연계, 의도 등)를 덧붙이지 않음. 해석이 맞는지 전부를 코드가 가릴 수는 없다."""
    ints, ids = allowed(hist)
    raw = json.dumps(hist, ensure_ascii=False, default=str)
    floats = {float(x) for x in re.findall(r"\d+\.\d+", raw)} | {float(n) for n in ints if n < 1000}
    dates = set(DATE.findall(raw))
    agencies = {a["대리점"] for a in hist.get("대리점 이력", [])}
    keep, dropped = [], []
    for it in items:
        fields_ok = isinstance(it, dict) and all(isinstance(it.get(k), str) and it[k].strip()
                                                 for k in ("agency", "kind", "point", "evidence", "check"))
        if not fields_ok:
            dropped.append({"item": it, "why": "형식 오류(필수 칸)"})
            continue
        text = " ".join(it[k] for k in ("agency", "point", "evidence", "check")) + " " + str(it.get("same_person_why") or "")
        bad = []
        if it["agency"].strip() not in agencies:
            bad.append(f"이력표에 없는 대리점 {it['agency']}")
        else:  # 근거 종류가 그 대리점 이력과 맞는지 (예: 마스터 변경이라는데 변경 기록이 없음)
            row = next(a for a in hist["대리점 이력"] if a["대리점"] == it["agency"].strip())
            if it["kind"] == "마스터 변경" and not row.get("마스터 변경"):
                bad.append("근거 종류 '마스터 변경'인데 이력표에 변경 기록이 없음")
            if it["kind"] == "지난 회차 처리 결과" and not any(r.get("원본 상태") not in ("승인", "미지급") for r in row.get("회차", [])):
                bad.append("근거 종류 '지난 회차 처리 결과'인데 승인·미지급 외 기록이 없음")
            # G46 (11/23): 규칙 근처 위험은 그 대리점에 재료가 있어야 한다
            ar = row.get("채권") or {}
            if it["kind"] in ("시점 위험", "규모 위험") and not ar:
                bad.append(f"근거 종류 '{it['kind']}'인데 이력표에 그 대리점 채권 기록이 없음")
            elif it["kind"] in ("시점 위험", "규모 위험") and ar.get("90일 초과 규칙") == "해당":
                bad.append("이미 90일 초과 규칙(채권 협의)이 잡은 대리점이라 규칙 근처 위험이 아님")
            elif it["kind"] == "시점 위험" and ar.get("지급일 기준 판정") not in ("90일 초과", "90일 근접"):
                bad.append(f"시점 위험인데 지급일 기준 연체일이 {ar.get('지급일 기준 최대 연체일')}일로 초과·근접이 아님")
            elif it["kind"] == "규모 위험" and not _is_large(ar):
                bad.append("규모 위험인데 장려금 대비 배수·회수율이 기준에 해당하지 않음")
            if it["kind"] == "관계 위험":
                pairs = row.get("관계 후보") or []
                if not pairs:
                    bad.append("근거 종류 '관계 위험'인데 이력표에 관계 후보가 없음")
                if it.get("same_person") not in SAME_PERSON:
                    bad.append("관계 위험인데 동일인 판단(동명이인 예상/동일인 가능성/판단 보류)이 없음")
                elif not str(it.get("same_person_why") or "").strip():
                    bad.append("동일인 판단의 이유가 없음")
            elif it.get("same_person") or it.get("same_person_why"):
                it = {k: v for k, v in it.items() if k not in ("same_person", "same_person_why")}  # 다른 종류에 붙은 판단은 떼고 쓴다
        bad += [f"없는 번호 {x}" for x in sorted(set(CITE.findall(text)) - ids - agencies)]
        for m in WON_PT.finditer(text):
            if _num(m.group(1)) not in ints:
                bad.append(f"이력표에 없는 금액 {m.group(0)}")
        for m in MAN.finditer(text):
            n = _num(m.group(1))
            if not any(a >= 10_000 and (a // 10_000 == n or round(a / 10_000) == n) for a in ints):
                bad.append(f"이력표에 없는 금액 {m.group(0)}")
        for m in COUNT.finditer(text):
            if _num(m.group(1)) not in ints:
                bad.append(f"이력표에 없는 건수 {m.group(0)}")
        for m in PCT.finditer(text):
            if float(m.group(1)) not in floats:
                bad.append(f"이력표에 없는 비율 {m.group(0)}")
        bad += [f"이력표에 없는 날짜 {d}" for d in DATE.findall(text) if d not in dates and d[:7] not in dates]
        bad += [f"단정 표현: {s.strip()[:40]}" for s in _sentences(text) if FORBIDDEN.search(s) and not NEGATION.search(s)]
        bad += [f"이력표에 없는 해석 '{m.group(0)}': {s.strip()[:40]}" for s in _sentences(text)
                for m in [UNSUPPORTED.search(s)] if m and not NO_BASIS.search(s)]
        if bad:
            dropped.append({"item": it, "why": "; ".join(bad)})
        else:
            lim, why = handling_limit(hist, it)
            keep.append(dict(it, limit=lim, limit_why=why))
    return keep, dropped


# ---------------------------------------------------------------- 처리 상한 (11/23, G46)
# 규칙 근처 위험이 규칙 위반(예: 90일 초과 → 채권 협의 후 지급)보다 무거워지지 않게, 코드가 위험마다 처리 상한을 붙인다.
# 단, 서로 다른 종류의 신호가 겹치면 규칙 건보다 무거운 처리(건별 보류)도 열어 둔다. AI 판단·사람 결정과 별개로 코드가 계산.
LIMITS = {1: "확인 표시까지", 2: "조건부 승인까지", 3: "건별 보류까지"}
AR_MULTIPLE, AR_LARGE, AR_COLLECT = 10.0, 15.0, 65  # config.NEAR_AR_MULTIPLE·NEAR_AR_LARGE·NEAR_COLLECT_PCT와 같게 (순환 import 피함)


def ar_flags(ar: dict | None) -> dict[str, bool]:
    """12/02 채권 신호 기준 하나 (부서 신호 칸·규칙 근처 후보·겹침 세기가 같이 쓴다).
    규칙 = 오늘 90일 초과(R7이 이미 잡음) / 지급일 초과·근접 = 맞출 지급일 기준 / 규모 큼 = 15배 이상 또는 회수율 65% 미만 /
    규모 = 10배 이상(기준 근처, 단독으로는 약한 신호)."""
    ar = ar or {}
    mult, col = ar.get("이번 장려금 대비 배수") or 0, ar.get("회수율%")
    return {"규칙": ar.get("90일 초과 규칙") == "해당",
            "지급일 초과": ar.get("지급일 기준 판정") == "90일 초과",
            "근접": ar.get("지급일 기준 판정") == "90일 근접",
            "규모 큼": mult >= AR_LARGE or (col is not None and col < AR_COLLECT),
            "규모": mult >= AR_MULTIPLE}


def ar_notable(ar: dict | None) -> bool:
    """눈에 띄는 채권 신호: 90일 초과(오늘·지급일) 또는 규모 큼."""
    f = ar_flags(ar)
    return bool(ar) and (f["규칙"] or f["지급일 초과"] or f["규모 큼"])


def ar_weak(ar: dict | None) -> bool:
    """기준 아래지만 근처인 채권 신호: 지급일 90일 근접 또는 10배 이상. 혼자서는 넘기고, 다른 부서 신호와 겹치면 본다."""
    f = ar_flags(ar)
    return bool(ar) and not ar_notable(ar) and (f["근접"] or f["규모"])


def _is_large(ar: dict) -> bool:
    return ((ar.get("이번 장려금 대비 배수") or 0) >= AR_MULTIPLE
            or (ar.get("회수율%") is not None and ar["회수율%"] < AR_COLLECT))


def signals_of(row: dict) -> list[str]:
    """대리점 한 곳에 겹친 신호 종류 (채권·관계·상대 계좌 입금·지난 회차 반려·마스터 변경)."""
    ar = row.get("채권") or {}
    out = []
    f = ar_flags(ar)  # 12/02 채권 기준은 ar_flags 하나로
    if ar and not f["규칙"] and (f["지급일 초과"] or f["근접"] or f["규모 큼"]):
        out.append("채권")  # 겹침으로 세는 채권 신호는 시점(초과·근접)이거나 아주 큰 규모만 (10~15배 단독 수치는 세지 않음)
    pairs = row.get("관계 후보") or []
    if pairs:
        out.append("관계")
    if any(p.get("상대 계좌로 입금") for p in pairs):
        out.append("상대 계좌 입금")
    if any(x.get("원본 상태") == "반려" for x in row.get("회차", [])):
        out.append("지난 회차 반려")
    if row.get("마스터 변경"):
        out.append("마스터 변경")
    return out


def handling_limit(hist: dict, item: dict) -> tuple[int, str]:
    """(상한 단계, 이유). 1 확인 표시 / 2 조건부 승인 / 3 건별 보류."""
    row = next((a for a in hist.get("대리점 이력", []) if a["대리점"] == str(item.get("agency", "")).strip()), {})
    sig = signals_of(row)
    dp = row.get("입금 정황") or {}
    if dp.get("그룹") == "밖" and dp.get("반복"):  # 11/30 C21: 관계없는 대리점 계좌로 여러 달 입금
        return 3, f"그룹 밖 계좌 입금이 {len(dp.get('달', []))}개 달 반복 → 건별 보류까지 가능 (정황 ≠ 부정, M6)"
    if len(sig) >= 2:
        return 3, f"서로 다른 신호 {len(sig)}개 겹침({', '.join(sig)}) → 건별 보류까지 가능"
    if sig == ["채권"]:
        if (row.get("채권") or {}).get("지급일 기준 판정") == "90일 초과":
            return 2, "채권 신호 단독, 지급일엔 90일 초과 → 90일 초과 규칙 건(채권 협의 후 지급)과 같은 무게까지"
        return 1, "90일 이하 채권 신호 단독 → 90일 초과 규칙 건보다 가볍게, 확인 표시까지"
    if sig == ["관계"]:
        if item.get("same_person") == "동일인 가능성":
            return 2, "관계 신호 단독, AI 판단 '동일인 가능성' → 대표자 확인 조건까지"
        return 1, "관계 신호 단독, 근거가 엇갈리거나 동명이인 예상 → 확인 표시까지 (정황 ≠ 부정, M6)"
    return 1, "신호 1개 → 확인 표시까지"


# ---------------------------------------------------------------- AI 최종 추천 검사 (11/23, G46)
ORDER = ["승인", "조건부승인", "보류", "반려"]
DEFAULT_COND = {"관계 위험": "대표자 동일인 확인"}  # 그 밖(채권 등)은 채권관리팀 회수 계획 확인
AR_PLAN = "채권관리팀 회수 계획 확인"


def check_final(hist: dict, final: dict, findings: list[dict]) -> dict:
    """AI 최종 추천을 코드 규칙으로 맞춘다. 맞춘 내용은 adjust에 남긴다.
    - 결재 전체 결정: 규칙 추천보다 가볍게 못 함(바닥선). 반려는 AI가 추천하지 않음(사람만).
      보류는 모든 건이 3단계일 때만, 아니면 바닥선과 조건부승인 중 무거운 쪽으로 낮춤(일괄 중단 금지, M7).
    - 건별 단계: 확인할 점(코드 검사를 통과한 것)이 있는 대리점만, 처리 상한(limit)을 넘으면 낮춤.
    - 2단계 조건: 목록에 없으면 위험 종류에 맞는 기본 조건."""
    if not isinstance(final, dict) or not final.get("decision"):
        return {}
    adjust = []
    rule = (hist.get("규칙 결과") or {}).get("추천") or "승인"
    rule = rule.replace(" ", "")
    dec = str(final.get("decision", "")).replace(" ", "")
    if dec not in ORDER:
        dec = rule
    by_agency = {f["agency"]: f for f in findings}
    items = []
    for it in final.get("items") or []:
        if not isinstance(it, dict):
            continue
        ag = str(it.get("agency", "")).strip()
        f = by_agency.get(ag)
        if not f:
            adjust.append(f"{ag}: 확인할 점에 없는 대리점이라 뺌")
            continue
        st = it.get("stage") if it.get("stage") in (1, 2, 3) else 1
        lim = f.get("limit") or 1
        if st > lim:
            adjust.append(f"{ag}: {st}단계 → 처리 상한 {lim}단계로 낮춤")
            st = lim
        cond = it.get("condition") or ""
        if st == 2 and cond not in CONDITION_LIST:
            cond = DEFAULT_COND.get(f.get("kind"), AR_PLAN)
        rid = next((r["장려금 번호"] for row in hist.get("대리점 이력", []) if row["대리점"] == ag
                    for r in row.get("회차", []) if r.get("이번 결재 대상")), None)
        items.append({"agency": ag, "rebate_id": rid, "stage": st, "condition": cond if st == 2 else "",
                      "kind": f.get("kind"), "limit_why": f.get("limit_why", "")})
    for f in findings:  # AI가 단계를 안 낸 확인할 점은 1단계(확인 표시)
        if f["agency"] not in {i["agency"] for i in items}:
            items.append({"agency": f["agency"], "rebate_id": next((r["장려금 번호"] for row in hist.get("대리점 이력", [])
                                                                if row["대리점"] == f["agency"] for r in row.get("회차", [])
                                                                if r.get("이번 결재 대상")), None),
                          "stage": 1, "condition": "", "kind": f.get("kind"), "limit_why": f.get("limit_why", "")})
    # 11/29 건별 바닥선: 지급일에 90일을 넘는 채권(시점 위험 '초과' 후보)은 AI가 5곳 안에 넣지 않아도 회수 계획 확인 조건.
    # 같은 위험은 항상 같은 처리를 받게 한다(규칙은 오늘 기준이라 못 잡고, 지급일엔 R7과 같은 무게).
    for c in hist.get("규칙 근처 후보", []):
        if c.get("유형") != "시점 위험" or c.get("수준") != "초과":
            continue
        ag = c["대리점"]
        why = f"코드 바닥선: {c.get('근거', '')} → 지급 전 회수 계획 확인"
        it = next((i for i in items if i["agency"] == ag), None)
        if it is None:
            items.append({"agency": ag, "rebate_id": next((r["장려금 번호"] for row in hist.get("대리점 이력", [])
                                                         if row["대리점"] == ag for r in row.get("회차", [])
                                                         if r.get("이번 결재 대상")), None),
                          "stage": 2, "condition": AR_PLAN, "kind": "시점 위험", "limit_why": why, "floor": True})
            adjust.append(f"{ag}: 지급일 기준 90일 초과인데 AI가 고르지 않음 → 바닥선으로 건별 조건(회수 계획 확인) 추가")
        elif it["stage"] < 2:
            adjust.append(f"{ag}: 지급일 기준 90일 초과 → 바닥선으로 1단계 → 2단계(회수 계획 확인)")
            it.update(stage=2, condition=AR_PLAN, limit_why=why)
    rule = rule if rule in ORDER else "승인"
    n_lines = sum(1 for row in hist.get("대리점 이력", []) for r in row.get("회차", []) if r.get("이번 결재 대상"))
    all_hold = bool(items) and all(i["stage"] == 3 for i in items) and len(items) >= n_lines
    if ORDER.index(dec) < ORDER.index(rule):
        adjust.append(f"규칙 추천({rule})보다 가벼워 바닥선으로 올림")
        dec = rule
    elif dec == "반려":
        adjust.append("결재 전체 반려는 AI가 추천하지 않음(사람만) → 규칙 추천으로, 건별 처리로 다룸")
        dec = rule
    elif dec == "보류" and not all_hold:
        adjust.append("결재 전체 보류는 모든 건이 보류 대상일 때만(일괄 중단 금지, M7) → 규칙 추천으로, 건별 처리로 다룸")
        dec = rule
    elif dec == "조건부승인" and rule == "승인":
        adjust.append("몇 곳 때문에 결재 전체를 조건부로 하지 않음 → 승인 + 건별 조건")
        dec = "승인"
    why = str(final.get("why") or "").strip()
    rows = hist.get("대리점 이력", [])
    if why and rows:  # 이유 문장도 숫자·번호·단정 표현 검사 (상신 의견 초안으로도 쓰이므로)
        _, bad = check_points(hist, [{"agency": rows[0]["대리점"], "kind": "기타", "point": why, "evidence": "-", "check": "-"}])
        if bad:
            adjust.append(f"이유 문장이 검사에 걸려 뺌: {bad[0]['why'][:80]}")
            why = ""
    return {"decision": dec, "rule": rule, "why": why, "items": items, "adjust": adjust}


CONDITION_LIST = ("소명 회신 제출", "실적 근거 자료 제출(주문·출하 내역)", "대표자 동일인 확인", AR_PLAN,
                  "회사 직접 확인(은행 예금주 조회 또는 대표자 확인)")  # config.CONDITION_OPTIONS와 같게
