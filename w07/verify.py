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
import re
from pathlib import Path
from typing import Callable, Optional

PROMPT_VERSION = "v1-20261121"  # 지시문·검사 규칙을 바꾸면 올린다 (같은 입력 저장 답 재사용 키)

# 권고 엄격도 순위: 숫자가 클수록 엄격하다. 규칙 결과(바닥선)보다 느슨한 권고는 받지 않는다.
RANK = {
    "승인": {"승인": 0, "조건부승인": 1, "보류": 2, "반려": 3},
    "소명요청": {"인정": 0, "추가자료 요청": 1, "불인정": 1, "관계해소상신": 1},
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


# ---------------------------------------------------------------- 신뢰도

def _down(level: str) -> str:
    return LEVELS[max(0, LEVELS.index(level) - 1)]


def verify(kind: str, facts: dict, answer: dict, repeats: Optional[list[str]] = None) -> dict:
    """L1 검사 + 신뢰도 두 가지. repeats: L3 반복 비교로 얻은 다른 회차 추천(없으면 L3 미실시)."""
    checks = l1(kind, facts, answer)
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
        if verdict == "수정 필요":
            rec = _down(rec)
            reasons.append("검사 지적: " + "; ".join(c["detail"] for c in fails))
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
                repeats: int = 0, deterministic: bool = False) -> dict:
    """AI 호출 → 검증 → (수정 1회) → 실패 시 규칙 문장. 결과: answer, verify, source, model, key.

    produce(feedback): AI 답을 만든다. feedback은 다시 쓰게 할 때 검사 지적 목록.
    fallback(): AI가 없거나 검사에 걸렸을 때 쓰는 규칙 문장(가짜 AI).
    deterministic: 가짜 AI처럼 같은 입력에 같은 답이면 수정 요청·반복 비교·저장을 하지 않는다.
    """
    key = cache_key(kind, facts, model)
    path = cache_dir / f"{key}.json" if cache_dir else None
    source = "AI"
    answer: Optional[dict] = None
    if path and path.exists():
        answer, source = json.loads(path.read_text(encoding="utf-8"))["answer"], "저장한 답"
    if answer is None:
        try:
            answer = produce(None)
        except Exception as e:  # noqa: BLE001 — 어떤 실패든 결재는 규칙 문장으로 계속
            ans = fallback()
            v = verify(kind, facts, ans)
            v["reasons"].insert(0, f"AI 호출 실패({type(e).__name__}) → 규칙 문장 사용, AI 브리핑 없음")
            return {"answer": ans, "verify": v, "source": "규칙 문장(AI 실패)", "model": "규칙", "key": key}

    reps: Optional[list[str]] = None
    if repeats and not deterministic and source == "AI":
        reps = []
        for _ in range(repeats):
            try:
                reps.append(produce(None).get("recommendation", "?"))
            except Exception:  # noqa: BLE001
                reps.append("호출 실패")
    v = verify(kind, facts, answer, reps)

    if v["verdict"] == "수정 필요" and not deterministic and source == "AI":
        try:
            second = produce([c["detail"] for c in v["checks"] if not c["ok"]])
            v2 = verify(kind, facts, second, reps)
            if v2["verdict"] != "버림":
                answer, v = second, v2
                v["reasons"].insert(0, "검사 지적 후 1회 다시 씀")
        except Exception:  # noqa: BLE001
            pass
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

    if path and source == "AI" and not deterministic:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": kind, "model": model, "prompt": PROMPT_VERSION, "answer": answer},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    return {"answer": answer, "verify": v, "source": source, "model": model, "key": key}
