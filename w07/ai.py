"""AI 1차 검토 자리 (J12). 11/19 단계는 '가짜 AI'(L0: 규칙 결과를 문장으로 정리)다.

형식은 실제 API와 같다(판단사항 §13 ④): recommendation, summary, rules, evidence, missing_info,
confidence, needs_human. 12/1~12/3에 같은 함수 이름으로 Claude API 호출로 바꾼다.
AI는 추천만 하고 결정은 사람이 한다(needs_human 항상 True). 판정 숫자는 시스템 값을 그대로 쓴다.
"""
from __future__ import annotations

from . import engine

MODEL_FAKE = "가짜(규칙 기반 문장)"


def _won(n: int) -> str:
    return f"{n:,}원"


def review_approval(title: str, evals: list, gaps_by_group: dict[str, tuple[int, int]]) -> dict:
    """승인 작업 1차 검토. evals: 연결 건의 현재 판정(claim_eval 행)."""
    total = sum(e["amount"] for e in evals)
    flags = {f for e in evals for f in e["flags"].split(", ") if f}
    groups = sorted({e["group_id"] for e in evals if e["group_id"]})
    rules, evidence, missing = ["R1", "R2", "R4"], [], []
    evidence.append(f"{len(evals)}건 합계 {_won(total)}")

    if not flags:
        rec, conf = "승인", "높음"
        summary = (f"판정 표시가 없는 {len(evals)}건입니다. 모두 단독 대리점으로 월 {_won(engine.THRESHOLD_KRW)} 이하, "
                   f"90일 초과 연체·정보 변경·입금계좌 정황이 없습니다. 묶음 승인을 추천합니다.")
    else:
        # 채권 협의는 승인과 동시에 별도 작업(CO)으로 진행되고, 끝나기 전에는 지급예정이 되지 않는다(P5 ②③).
        # 그래서 채권만 걸린 건은 '승인', 관계 정황·정보 변경이 있으면 '조건부승인'(건별 보류 포함)을 제안한다.
        rec = "조건부승인" if flags & {engine.FLAG_DEPOSIT, engine.FLAG_HOLD} else "승인"
        conf = "중간"
        parts = []
        for gid in groups:
            g = [e for e in evals if e["group_id"] == gid]
            parts.append(f"{gid}({g[0]['group_members']}) 그룹 월 합산 {_won(g[0]['group_sum'])} → {g[0]['required_approver']} 승인 대상")
            if gid in gaps_by_group:
                n, amt = gaps_by_group[gid]
                parts.append(f"같은 그룹 1~5월 권한 미달 승인 {n}건 {_won(amt)}")
                rules.append("R6")
        if engine.FLAG_AR in flags:
            ar = sum(e["overdue_ar"] for e in evals if e["group_id"] is None) + sum(
                {e["group_id"]: e["overdue_ar"] for e in evals if e["group_id"]}.values())
            parts.append(f"90일 초과 연체 채권 {_won(ar)} → 채권관리팀 협의(CO 작업)가 끝나야 지급예정")
            rules.append("R7")
        if engine.FLAG_DEPOSIT in flags:
            parts.append("다른 대리점 계좌로 입금한 정황 → 해당 건 소명 요청(건별 보류) 검토")
            rules.append("R3")
            missing.append("입금 계좌 사용 사유 증빙")
        if engine.FLAG_HOLD in flags:
            parts.append("식별정보 변경 후 소명 전 → 해당 건은 보류 유지")
            rules.append("R9")
            missing.append("정보 변경 사유 증빙")
        summary = "; ".join(parts) + "."
        evidence.extend(parts)
    return {"recommendation": rec, "summary": summary, "rules": rules, "evidence": evidence,
            "missing_info": missing, "confidence": conf, "needs_human": True}


def review_reply(text: str, attachments: list[str]) -> dict:
    """소명 회신 분류 제안: 정당 사유 / 불충분 / 추가자료 필요."""
    if not text.strip():
        return {"recommendation": "추가자료 요청", "summary": "회신 내용이 비어 있습니다.", "rules": ["P4"],
                "evidence": [], "missing_info": ["회신 내용"], "confidence": "높음", "needs_human": True}
    if not attachments:
        return {"recommendation": "추가자료 요청",
                "summary": "사유 진술은 있으나 증빙이 첨부되지 않았습니다. 진술만으로는 관계 해소를 확인할 수 없습니다.",
                "rules": ["P4", "R5"], "evidence": [f"회신: \"{text[:60]}\""], "missing_info": ["사유를 뒷받침하는 증빙"],
                "confidence": "중간", "needs_human": True}
    return {"recommendation": "인정", "summary": f"사유 진술과 증빙 {len(attachments)}건이 있습니다. 담당자 확인 후 인정을 추천합니다.",
            "rules": ["P4"], "evidence": [f"회신: \"{text[:60]}\"", f"증빙: {', '.join(attachments)}"],
            "missing_info": [], "confidence": "중간", "needs_human": True}
