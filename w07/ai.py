"""AI 1차 검토 (J12, AI위임방안 §4.5 B 방식, §4.11).

흐름: 코드가 사실(facts)을 만든다 → AI가 답을 쓴다 → verify.py가 검사·신뢰도 → 사람이 확정.
11/21 단계의 AI는 '가짜 AI'(규칙 결과를 문장으로 정리)다. 11/22 Gemini를 붙이면 `run()`의 produce만 바뀐다.
AI가 실패하거나 검사에 걸리면 이 가짜 AI 문장(규칙 문장)으로 대신하고, 결재는 그대로 진행한다.

답 형식: recommendation, summary, rules, evidence, missing_info, confidence, needs_human
         + counter(반대 해석, G33 필요할 때), limits(자료 한계)
AI는 추천만 하고 결정은 사람이 한다(needs_human 항상 True, M4). 숫자는 사실(facts)에 있는 값만 쓴다.
"""
from __future__ import annotations

import re

from . import config, engine, verify

MODEL_FAKE = "가짜(규칙 기반 문장)"
NOT_FRAUD = "정황이며 부정 판단이 아닙니다"


def _won(n: int) -> str:
    return f"{n:,}원"


# ---------------------------------------------------------------- 규칙 결과(바닥선)

def floor_approval(flags: set[str]) -> str:
    """규칙만으로 정한 권고. AI 권고는 이보다 느슨할 수 없다(규칙 바닥선).
    채권 협의는 승인과 동시에 별도 작업(CO)으로 진행되고 끝나기 전에는 지급예정이 되지 않는다(P5 ②③).
    그래서 채권만 걸린 건은 '승인', 관계 정황·정보 변경이 있으면 '조건부승인'(건별 보류 포함)."""
    return "조건부승인" if flags & {engine.FLAG_DEPOSIT, engine.FLAG_HOLD} else "승인"


def floor_reply(text: str, attachments: list[str]) -> str:
    return "인정" if text.strip() and attachments else "추가자료 요청"


# ---------------------------------------------------------------- 가짜 AI (규칙 문장)

def fake_approval(facts: dict) -> dict:
    flags = set(facts["flags"])
    rules, evidence, missing = ["R1", "R2", "R4"], [], []
    evidence.append(f"{facts['count']}건 합계 {_won(facts['total'])}")
    rec = facts["floor"]
    if not flags:
        conf = "높음"
        summary = (f"판정 표시가 없는 {facts['count']}건입니다. 모두 단독 대리점으로 월 {_won(facts['threshold'])} 이하, "
                   f"90일 초과 연체·정보 변경·입금계좌 정황이 없습니다. 묶음 승인을 추천합니다.")
    else:
        conf = "중간"
        parts = []
        for g in facts["groups"]:
            parts.append(f"{g['group_id']}({', '.join(g['members'])}) 그룹 월 합산 {_won(g['group_sum'])} "
                         f"→ {g['required_approver']} 승인 대상")
            if g.get("gap_count"):
                parts.append(f"같은 그룹 1~5월 권한 미달 승인 {g['gap_count']}건 {_won(g['gap_amount'])}"
                             f"(현재 마스터 기준 재판정, 처리는 사후검토 작업에서)")
                rules.append("R6")
        if engine.FLAG_AR in flags:
            parts.append(f"90일 초과 연체 채권 {_won(facts['overdue_ar'])} → 채권관리팀 협의(CO 작업)가 끝나야 지급예정")
            rules.append("R7")
        if engine.FLAG_DEPOSIT in flags:
            ids = ", ".join(d["deposit_id"] for d in facts["deposits"])
            parts.append(f"다른 대리점 계좌로 입금한 정황({ids}) → 해당 건 소명 요청(건별 보류) 검토, {NOT_FRAUD}")
            rules.append("R3")
            missing.append("입금 계좌 사용 사유 증빙")
        if engine.FLAG_HOLD in flags:
            parts.append("식별정보 변경 후 소명 전 → 해당 건은 보류 유지")
            rules.append("R9")
            missing.append("정보 변경 사유 증빙")
        summary = "; ".join(parts) + "."
        evidence.extend(parts)
    ans = {"recommendation": rec, "summary": summary, "rules": rules, "evidence": evidence,
           "missing_info": missing, "confidence": conf, "needs_human": True, "limits": list(facts["limits"])}
    if facts.get("options"):
        ans["brief"] = brief_approval(facts, rec)
        ans["conditions"] = ["소명 회신 제출"] if rec == "조건부승인" and facts["deposits"] else []
    if verify.counter_required(facts, ans):
        counter = []
        if facts["deposits"]:
            counter.append(f"다른 계좌 입금은 대납 등 정상 사유일 수 있고, 근거 입금 기록이 {len(facts['deposits'])}건뿐이라 정황 근거가 약합니다.")
        if facts["groups"]:
            counter.append("관련자 연결은 마스터의 대표자·주소·계좌 일치로 본 것이며, 실제 거래 관계는 소명으로 확인해야 합니다.")
        ans["counter"] = counter or ["규칙 결과 외 다른 해석 근거가 자료에 없습니다."]
    return ans


def brief_approval(facts: dict, rec: str) -> dict:
    """C19 결재 브리핑 (영업임원 결재 건). 숫자는 facts 값만 쓴다. 선택지별 결과는 코드가 만든 facts['options']를 그대로 보여 준다."""
    eg = [g for g in facts["groups"] if g["required_approver"] == "영업임원"]
    rule_facts, paths = [], []
    for g in eg:
        rule_facts.append(f"{g['group_id']} 그룹 월 합산 {_won(g['group_sum'])}: 200만원 초과 → 영업임원 승인(R4)")
        if g.get("history"):
            sums = [h["sum"] for h in g["history"]]
            appr = sorted({a for h in g["history"] for a in h["approvers"]})
            rule_facts.append(f"1~5월 그룹 월 합산 {round(min(sums) / 10_000)}만~{round(max(sums) / 10_000)}만원, "
                              f"모두 {'·'.join(appr)} 결재 → 현재 마스터 기준 권한 미달 {g['gap_count']}건 {_won(g['gap_amount'])} "
                              f"(참고 맥락, 처리는 사후검토 작업에서)")
        paths.extend(g.get("links", []))
        paths.extend(f"{x}: 직접 일치는 없지만 다른 구성원을 거쳐 한 그룹(전이 연결, R2)" for x in g.get("indirect", []))
    if facts.get("ar"):
        a = facts["ar"]
        rule_facts.append(f"미수 {a['open_count']}건 {_won(a['open_amount'])} 중 90일 초과 {a['over_count']}건 "
                          f"{_won(a['over_amount'])} → 채권 협의(CO) 동시 진행, 끝나야 지급")
    signals = []
    if facts["deposits"]:
        ids = ", ".join(d["deposit_id"] for d in facts["deposits"])
        signals.append(f"다른 대리점 계좌에서 입금({ids}) — {NOT_FRAUD}")
    g0 = eg[0] if eg else None
    summary = (f"{g0['group_id']} 그룹 {facts['count']}건 합계 {_won(facts['total'])}은 그룹 월 합산이 200만원을 넘어 영업임원 결재 대상입니다. "
               if g0 else "") + ("규칙상 결재권은 영업임원이며, 입금계좌 정황은 소명으로 확인할 것을 권합니다."
                                 if facts["deposits"] else "규칙상 결재권은 영업임원입니다.")
    reason = {"조건부승인": "규칙 결과 이상의 기본 권고(G31). 참고 신호는 소명 회신을 조건으로 확인하고, 보류는 지급 회차를 놓칠 수 있어 권하지 않습니다.",
              "승인": "규칙상 걸리는 신호가 없어 승인을 권합니다."}.get(rec, "규칙 결과를 따릅니다.")
    return {"요약": summary,
            "왜 왔는지": "관련자 그룹 합산이 원본 전결 한도(월 200만원)를 넘었습니다. 원본: 영업지원팀 승인 프로세스 경유, 초과 시 영업임원 승인.",
            "연결 경로": paths, "규칙상 사실": rule_facts, "참고 신호": signals,
            "권고": f"{rec} — {reason}"}


RELEASE_WORDS = re.compile(r"관계(가)?\s?없|무관|양도|해소|대표자?\s?(가\s?)?변경")


def classify(q: dict) -> str:
    """회신 항목 분류 3갈래 (C11-7): 변경 사유 확인 / 관계 해소 주장 / 불충분."""
    if q["status"] != "답함":
        return "불충분"
    if RELEASE_WORDS.search(q.get("answer", "")):
        return "관계 해소 주장"
    return "변경 사유 확인" if q.get("files") else "불충분"


def fake_reply(facts: dict) -> dict:
    qs = facts.get("questions") or []
    if not qs:
        return _fake_reply_simple(facts)
    items = [{"id": q["id"], "question": q["text"][:60], "status": q["status"],
              "evidence": f"{len(q['files'])}개" if q["files"] else "없음", "class": classify(q), "trigger": q["trigger"]}
             for q in qs]
    trig = [i for i in items if i["trigger"]] or items
    if facts.get("correction") and any(i["class"] == "관계 해소 주장" for i in trig):
        rec = "관계해소상신"
    elif all(i["class"] == "변경 사유 확인" for i in trig):
        rec = "인정"
    else:
        rec = "추가자료 요청"
    answered = sum(i["status"] == "답함" for i in items)
    missing = [f"{i['id']} {'답변' if i['status'] != '답함' else '증빙'}" for i in trig if i["class"] == "불충분"]
    note = [f"{i['id']} {i['class']}" for i in trig]
    summary = (f"질문 {len(items)}개 중 답함 {answered}개, 미답 {len(items) - answered}개입니다. "
               f"이번 결정에 쓰는 항목: {', '.join(note)}. "
               + {"인정": "결정 항목의 사유와 증빙이 있어 인정을 추천합니다(합산은 유지).",
                  "관계해소상신": "관계가 끊겼다는 주장이라 영업임원 확인(관계 해소 상신)을 추천합니다.",
                  "추가자료 요청": "답변 또는 증빙이 부족해 추가자료 요청을 추천합니다."}[rec])
    rest = [i for i in items if not i["trigger"] and i["status"] != "답함"]
    if rest:
        summary += f" 참고 항목 미답 {len(rest)}개({', '.join(i['id'] for i in rest)})는 6월 결재·사후검토에서 따로 봅니다."
    return {"recommendation": rec, "summary": summary, "rules": ["P4", "G39", "R9" if facts.get("correction") else "R5"],
            "evidence": [f"{i['id']} {i['status']} · 증빙 {i['evidence']} · {i['class']}" for i in items],
            "missing_info": missing, "confidence": "중간", "needs_human": True, "limits": list(facts["limits"]),
            "items": items}


def _fake_reply_simple(facts: dict) -> dict:
    text, attachments = facts["text"], facts["attachments"]
    base = {"needs_human": True, "limits": list(facts["limits"])}
    if not text.strip():
        return base | {"recommendation": "추가자료 요청", "summary": "회신 내용이 비어 있습니다.", "rules": ["P4"],
                       "evidence": [], "missing_info": ["회신 내용"], "confidence": "높음"}
    if not attachments:
        return base | {"recommendation": "추가자료 요청",
                       "summary": "사유 진술은 있으나 증빙이 첨부되지 않았습니다. 진술만으로는 관계 해소를 확인할 수 없습니다.",
                       "rules": ["P4", "R5"], "evidence": [f"회신: \"{text[:60]}\""],
                       "missing_info": ["사유를 뒷받침하는 증빙"], "confidence": "중간"}
    return base | {"recommendation": "인정",
                   "summary": f"사유 진술과 증빙 {len(attachments)}건이 있습니다. 담당자 확인 후 인정을 추천합니다.",
                   "rules": ["P4"], "evidence": [f"회신: \"{text[:60]}\"", f"증빙: {', '.join(attachments)}"],
                   "missing_info": [], "confidence": "중간"}


FAKE = {"승인": fake_approval, "소명요청": fake_reply}


# ---------------------------------------------------------------- 실행 (호출 → 검증 → 대체)

def run(kind: str, facts: dict) -> dict:
    """작업 종류별 AI 1차 검토를 검증 단계까지 돌린다. 결과: answer, verify, source, model, key."""
    fake = FAKE[kind]
    # 11/22 Gemini 연결 시: config.AI_MODE == "실제"면 produce를 Gemini 호출로, deterministic=False, repeats 설정
    res = verify.run_checked(kind, facts, produce=lambda feedback: fake(facts), fallback=lambda: fake(facts),
                             model=MODEL_FAKE, cache_dir=config.AI_CACHE_DIR, deterministic=True)
    if res["source"] == "AI":
        res["source"] = "가짜 AI(규칙 문장)"
    return res
