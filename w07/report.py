"""대리점 발송용 소명 요청서. (예외사항 보고서는 11/22 삭제: 읽는 사람에게 도움이 안 됨)
"""
from __future__ import annotations

import json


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
