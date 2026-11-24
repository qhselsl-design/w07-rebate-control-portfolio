"""대리점 발송용 소명 요청서. (예외사항 보고서는 11/22 삭제: 읽는 사람에게 도움이 안 됨)
"""
from __future__ import annotations

import json
from datetime import date

from . import config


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
    out += [f"## 회신 기한: {w['due_date']}", ""]
    if d.get("지급 회차"):  # G43: 기한까지 회신하면 들어갈 지급 회차
        run = date.fromisoformat(d["지급 회차"])
        out += [f"기한 안에 회신해 주시면 {run.year}년 {run.month}월 지급 회차({run.month}월 {run.day}일)에 맞춰 처리하겠습니다.", ""]
    out += ["질문마다 답변과 자료를 보내 주십시오. 기한 안에 회신이 없으면 해당 지급이 다음 지급 회차로 넘어갈 수 있습니다.", "",
            "— 영업지원팀 (교육용 모의 문서)"]
    return "\n".join(out)


# ---------------------------------------------------------------- 사후검토 보고서 (C4, AI위임방안 §4.12 A, 내부용)

def post_review_report(s, wid: str) -> str:
    """AI 사후검토 보고서(원본, 수정 불가) + 영업지원팀 상신 의견(이해충돌 표시) + 관계 확인 + 영업임원 결정."""
    w = s.work(wid)
    d = json.loads(w["detail"])
    r = s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
    j = json.loads(r["raw_json"]) if r else {}
    v = json.loads(r["verify_json"]) if r else {}
    rep = j.get("report", {})
    out = [f"# 사후검토 보고서 — {wid} {w['title']}", "",
           f"- 작성 기준: 업무일 {s.processor.today} · 담당 {w['assignee']} · 단계 {d.get('단계', '-')} · 상태 {w['status']}",
           "- 교육용 가정 데이터입니다(M9·M10). AI는 추천만 하고 결정은 영업임원이 합니다(M4). 정황은 부정 판단이 아닙니다(M6).", "",
           "## 1. AI 사후검토 보고서 (원본, 수정 불가)", ""]
    if r:
        out += [f"- 출처: {r['source']} · 검증 {r['verdict']} · 사실 정확도 {r['fact_conf']} · 권고 확신 {r['rec_conf']} · 기록 {r['ai_id']}", ""]
    for k in ("요약", "고정 문구", "건별·월별", "경위", "원인 분석", "재발 방지", "관계 확인", "권고"):
        val = rep.get(k)
        if val:
            out.append(f"**{k}**")
            out += [f"- {x}" for x in val] if isinstance(val, list) else [val]
            out.append("")
    out += ["**필요 증빙 (관계 확인 요청)**"] + [f"- {x}" for x in config.INQUIRY_QUESTIONS["사후관계확인"][1]] + [""]
    if j.get("counter"):
        out += ["**반대 해석**"] + [f"- {x}" for x in j["counter"]] + [""]
    if j.get("limits"):
        out += ["**자료 한계**"] + [f"- {x}" for x in j["limits"]] + [""]
    out += ["## 2. 사람의 검토와 결정", ""]
    sub = d.get("상신")
    if sub:
        out += [f"- 영업지원팀 상신 {d.get('상신일', '')} — **{d.get('위험 조건', [''])[0]}**",
                f"  - {d.get('이해충돌', '')}", f"  - 직접 판단: {sub.get('판단') or '(없음)'}"]
    else:
        out.append("- 영업지원팀 상신: 아직 없음")
    out.append(f"- 관계 확인 요청: {', '.join(d.get('관계 확인', [])) or '아직 없음'}")
    for x in d.get("추가확인", []):
        out.append(f"- 영업임원 추가 확인 요청 {x['date']}: {x['note']}")
    log = s.one("SELECT * FROM audit_log WHERE target_id=? AND action='사후검토 결정 기록' ORDER BY log_id DESC LIMIT 1", (wid,))
    if d.get("사실 확인"):
        out.append("- 영업임원 사실 확인" + (" (확인함)" if log else " (결정 전)") + ":")
        out += [f"  - [{'x' if log else ' '}] {f['text']}" for f in d["사실 확인"]]
    if log:
        out.append(f"- AI 권고와 비교: {log['after']} ({log['reason']})")
    if w["decision"]:
        out.append(f"- 결정: **{w['decision']}** · {w['decided_by']} · {w['decided_at']}" + (f" · 사유: {w['note']}" if w["note"] else ""))
    out.append("")
    if v:
        out += ["## 3. 검증 결과 (코드 검사)", ""]
        out += [f"- {'통과' if c['ok'] else '지적'} · {c['name']} — {c['detail']}" for c in v.get("checks", [])]
    return "\n".join(out)
