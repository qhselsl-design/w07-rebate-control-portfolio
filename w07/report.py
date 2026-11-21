"""예외사항 보고서 (C19, AI위임방안 §4.11 'AI가 내는 것'). 결재 화면에서 내려받는다.

시스템 규칙 브리핑(원본, 수정 불가), AI가 찾은 확인할 점(참고), 사람의 의견·결정을 나눠 적는다. 숫자는 시스템 값.
"""
from __future__ import annotations

import json


def exception_report(s, wid: str) -> str:
    w = s.work(wid)
    d = json.loads(w["detail"])
    r = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
    j = json.loads(r["raw_json"]) if r else {}
    v = json.loads(r["verify_json"]) if r else {}
    facts = json.loads(r["facts_json"]) if r else {}
    b = j.get("brief", {})
    out = [f"# 예외사항 보고서 — {wid} {w['title']}", "",
           f"- 작성 기준: 업무일 {s.processor.today} · 담당 {w['assignee']} · 상태 {w['status']}",
           "- 교육용 가정 데이터입니다(M9·M10). 추천은 시스템 규칙, AI는 확인할 점만 찾고 결정은 사람이 합니다(M4). 정황은 부정 판단이 아닙니다(M6).", ""]

    out += ["## 1. 시스템 규칙 브리핑 (원본, 수정 불가)", ""]
    if r:
        out += [f"- 출처: {r['source']} · 추천 {r['recommendation']} · 기록 {r['ai_id']}", ""]
    for k in ("요약", "왜 왔는지", "연결 경로", "규칙상 사실", "참고 신호", "권고"):
        val = b.get(k)
        if not val:
            continue
        out.append(f"**{k}**")
        out += [f"- {x}" for x in val] if isinstance(val, list) else [val]
        out.append("")
    if not b and j:
        out += [j.get("summary", ""), ""]

    if facts.get("options"):
        out += ["## 2. 선택지별 결과 (시스템 계산)", "", "| 선택 | 결과 |", "|---|---|"]
        out += [f"| {o['choice']} | {o['result']} |" for o in facts["options"]]
        out.append("")
    if j.get("conditions"):
        out += ["**규칙이 제안한 조건(목록에서):** " + ", ".join(j["conditions"]), ""]
    pt = s.one("SELECT * FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
    if pt:
        out += ["## AI가 찾은 확인할 점 (참고, 결정을 막지 않음)", "", f"- AI가 본 범위: {pt['scope']} · {pt['model']} · 기록 {pt['finding_id']}"]
        items = json.loads(pt["findings_json"])
        if pt["status"] in ("미연결", "실패"):
            out.append(f"- AI {pt['status']}: 확인할 점을 찾지 않음")
        elif not items:
            out.append("- 확인할 점 없음 (문제가 없다는 확인은 아님)")
        out += [f"- 검토 {f.get('rank', i)}순위 **{f['agency']}** {f['point']} — 근거: {f['evidence']} · 확인: {f['check']}"
                + (f" · 이 순서인 이유: {f['order_reason']}" if f.get("order_reason") else "") for i, f in enumerate(items, 1)]
        dropped = json.loads(pt["dropped_json"])
        if dropped:
            out.append(f"- 숫자·번호 대조에서 뺀 항목 {len(dropped)}개: " + "; ".join(x["why"] for x in dropped))
        out.append("")
    if j.get("counter"):
        out += ["## 3. 반대 해석 (G33)", ""] + [f"- {x}" for x in j["counter"]] + [""]
    if j.get("limits"):
        out += ["## 4. 자료 한계", ""] + [f"- {x}" for x in j["limits"]] + [""]

    out += ["## 5. 사람의 검토와 결정", ""]
    if d.get("위험 조건"):
        out.append(f"- 위험 조건(G32): {', '.join(d['위험 조건'])} → 영업지원팀 직접 판단 필수")
    sub = d.get("상신")
    if sub:
        out += [f"- 영업지원팀 상신 {d.get('상신일', '')}: 브리핑에 **{sub['의견']}**",
                f"  - 직접 판단·의견: {sub['판단'] or '(없음)'}"]
    else:
        out.append("- 영업지원팀 상신: 아직 없음")
    if d.get("사실 확인"):
        log = s.one("SELECT * FROM audit_log WHERE target_id=? AND action='C19 결재 기록' ORDER BY log_id DESC LIMIT 1", (wid,))
        out.append("- 영업임원 사실 확인" + (" (모두 확인)" if log else " (결정 전)") + ":")
        out += [f"  - [{'x' if log else ' '}] {f['text']}" for f in d["사실 확인"]]
        if log:
            out.append(f"- 규칙 추천과 비교: {log['after']} ({log['reason']})")
    if w["decision"]:
        out.append(f"- 결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}"
                   + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))
    else:
        out.append("- 결정: 아직 없음")
    out.append("")

    if v and not (r and r["source"] == "시스템 규칙"):
        out += ["## 6. 검증 결과 (코드 검사)", ""]
        out += [f"- {'통과' if c['ok'] else '지적'} · {c['name']} — {c['detail']}" for c in v.get("checks", [])]
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------- 소명 요청서 (G39·C16, 대리점 발송용)

LETTER_FORBIDDEN = ("관련자", "합산", "그룹", "200만", "영업임원", "부정", "의심", "횡령", "R9", "R3", "G-0", "전결", "한도")


def letter_hits(text: str) -> list[str]:
    """요청서에 들어가면 안 되는 말(묶은 이유·규칙·단정 표현). 비어 있어야 발송 가능."""
    return [w for w in LETTER_FORBIDDEN if w in text]


def inquiry_letter(s, wid: str) -> str:
    """대표자에게 보내는 확인 요청서. 자기 대리점 정보·질문·증빙 목록·기한만 쓴다(C16).
    묶은 이유·규칙·내부 판단은 쓰지 않고, '확인 요청'으로만 표현한다(M6)."""
    from . import engine
    w = s.work(wid)
    d = json.loads(w["detail"])
    proc = s.processor
    master = engine.master_as_of(list(proc.ds.agencies) + proc.corrections, proc.today)
    ids = d.get("members") or [d.get("agency", "")]
    agencies = [master[a] for a in ids if a in master]
    rep = agencies[0].representative if agencies else ""
    out = [f"# 판매장려금 지급 관련 확인 요청 ({wid})", "",
           f"{rep} 대표님께,", "",
           "판매장려금 지급 절차에 따라 아래 사항의 확인을 요청드립니다. 회신 내용과 자료는 지급 처리 확인에만 씁니다.", "",
           "## 대상 대리점", ""]
    out += [f"- {a.agency_id} {a.name}" for a in agencies]
    out += ["", "## 확인 요청 사항", ""]
    for q in d.get("questions", []):
        out.append(f"**{q['id']}. {q['text']}**")
        out.append(f"- 제출 가능한 자료: {', '.join(q['evidence'])}")
        out.append("")
    out += [f"## 회신 기한: {w['due_date']}", "",
            "질문마다 답변과 자료를 보내 주십시오. 기한 안에 회신이 없으면 해당 지급이 다음 지급 회차로 넘어갈 수 있습니다.", "",
            "— 영업지원팀 (교육용 모의 문서)"]
    return "\n".join(out)
