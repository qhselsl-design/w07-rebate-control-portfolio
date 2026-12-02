"""업무 요약 화면 (11/29, 시연 영상 02 장면): 생성 알림 → 업무흐름(결재·작업별 담당 부서) → 장려금 상태 막대.

화면은 판단하지 않는다. 작업·장려금 상태는 처리기가 만든 저장값을 읽어 보여 줄 뿐이다.
"""
from __future__ import annotations

import json
from html import escape as _e

ROUTE_KINDS = ("승인", "채권협의", "사후검토")
ST_COLOR = {"승인대기": "#2563EB", "채권협의대기": "#1E3A8A", "소명대기": "#d97706", "조건이행대기": "#f59e0b",
            "지급예정": "#16a34a", "지급완료": "#15803d", "지급실패": "#b42318", "반려": "#64748b", "미지급": "#94a3b8"}


def _tag(w, d: dict) -> tuple[str, str]:
    t = w["title"]
    if w["kind"] == "채권협의":
        return "90일 초과 연체", "blu"
    if w["kind"] == "사후검토":
        return "관련자 · 지난 지급", "red"
    if "부서 신호 겹침" in t:  # 12/02 규칙은 통과, 부서 신호가 모인 건
        return "부서 신호 겹침", "pur"
    if "규칙 통과" in t or "정상" in t:
        return "표시 없음", "gry"
    if "G-" in t or d.get("단계") in ("상신", "승인"):
        return "관련자", "red"
    return "예외", "blu"


def _what(w, d: dict) -> tuple[str, str]:
    """왼쪽 카드 제목 · 오른쪽 할 일 말."""
    t = w["title"]
    if w["kind"] == "채권협의":
        return "채권 일괄 검토", "채권 검토"
    if w["kind"] == "사후검토":
        return "사후검토 · 1~5월 지급", "사후검토"
    if "부서 신호 겹침" in t:
        return "부서 신호 겹침 결재", "건별 확인 후 승인"
    if "규칙 통과" in t or "정상" in t:
        return "규칙 통과 일괄 결재", "묶음 승인"
    if d.get("단계") in ("상신", "승인") or "영업임원" in t:
        return "전결 한도 초과 결재", "상신 → 영업임원 결재" if d.get("단계") == "상신" else "영업임원 결재"
    return "예외 결재", "예외 승인"


def render(st, s, role: str, today, work_amount, ai_count, open_work, open_ids: set) -> None:
    works = [w for w in s.q("SELECT * FROM work_item ORDER BY work_id") if w["kind"] in ROUTE_KINDS]
    n_all = s.one("SELECT COUNT(*) n FROM claim WHERE period_ym='2026-06'")["n"]
    if works:
        st.markdown(f'<div class="h-banner"><span class="ok">✓</span><b>{n_all}건 → 결재·작업 <em>{len(works)}건</em> 생성</b>'
                    f'<span class="w-small" style="margin-left:auto">{(min(w["created_at"] for w in works) or "")[5:10]} · 시스템</span></div>', unsafe_allow_html=True)
    else:
        st.info("아직 결재가 만들어지지 않았습니다. 업무 요약 → 적재·판정에서 규칙 판정 뒤 결재를 만드세요.")
        return

    st.markdown('<div class="h-sec">업무흐름</div>', unsafe_allow_html=True)
    for w in works:
        d = json.loads(w["detail"] or "{}")
        n_, amt_ = work_amount(s, w["work_id"])
        tag, col = _tag(w, d)
        left, act = _what(w, d)
        k = ai_count(w["work_id"])
        is_open = w["work_id"] in open_ids
        mine = is_open and w["assignee"] == role
        sub = f'{n_}건 · {"합산 " if tag == "관련자" else ""}{amt_:,}원'
        right_state = (f'<div class="h-act">{_e(act)}</div><div class="w-small">기한 {w["due_date"][5:] if w["due_date"] else "-"}</div>'
                       if is_open else f'<div class="h-act">{_e(w["decision"] or w["status"])}</div><div class="w-small">처리됨</div>')
        cc = st.columns([3.2, 0.3, 5, 0.9], vertical_alignment="center")
        cc[0].markdown(f'<div class="h-left {"" if is_open else "dim"}"><span class="w-chip w-{col}">{_e(tag)}</span>'
                       f'<div class="h-ttl">{_e(left)}' + (f' <span class="w-chip w-grn">AI 확인할 점 {k}</span>' if k else "")
                       + f'</div><div class="w-small">{_e(sub)}</div></div>', unsafe_allow_html=True)
        cc[1].markdown('<div class="h-arrow">→</div>', unsafe_allow_html=True)
        cc[2].markdown(f'<div class="h-right {"mine" if mine else "" if is_open else "dim"}"><div>'
                       + ('<span class="h-mine">내 할 일</span>' if mine else "")
                       + f'<div class="h-team">{_e(w["assignee"])}</div></div><div style="text-align:right">{right_state}</div></div>',
                       unsafe_allow_html=True)
        if cc[3].button("열기", key=f"home-{w['work_id']}", type="primary" if mine else "secondary"):
            open_work(w["work_id"])

    # 새로 들어온 내 업무 (결재 뒤 생긴 소명·조건 확인·기한 경과 등)
    kids = [w for w in s.q("SELECT * FROM work_item ORDER BY due_date, work_id")
            if w["kind"] not in ROUTE_KINDS and w["work_id"] in open_ids and w["assignee"] == role
            and not (w["kind"] == "조건이행" and json.loads(w["detail"] or "{}").get("소명"))]  # 11/30 조건 소명은 소명 요청으로 보임
    if kids:
        st.markdown(f'<div class="h-sec">새로 들어온 내 업무 <span class="w-small" style="font-weight:400">{len(kids)}건 · 결재 뒤 자동으로 생김</span></div>',
                    unsafe_allow_html=True)
        for w in kids:
            red = w["kind"] == "에스컬레이션"
            cc = st.columns([1.3, 6, 1.4, 0.9], vertical_alignment="center")
            cc[0].markdown(f'<span class="w-chip w-{"red" if red else "blu"}">{_e({"에스컬레이션": "기한 경과", "소명요청": "소명", "조건이행": "조건 확인"}.get(w["kind"], w["kind"]))}</span>',
                           unsafe_allow_html=True)
            cc[1].markdown(f'<b>{_e(w["title"])}</b>', unsafe_allow_html=True)
            cc[2].markdown(f'<span class="w-small">기한</span> {_e((w["due_date"] or "-")[5:])}', unsafe_allow_html=True)
            if cc[3].button("열기", key=f"home-kid-{w['work_id']}", type="primary"):
                open_work(w["work_id"])

    # 장려금 상태 (판정 전 → 지금)
    rows = s.q("SELECT status, COUNT(*) n FROM claim WHERE period_ym='2026-06' GROUP BY status ORDER BY n DESC")
    tot = sum(r["n"] for r in rows) or 1
    bar = "".join(f'<div style="width:{r["n"] / tot * 100:.1f}%;background:{ST_COLOR.get(r["status"].replace(" ", ""), "#64748b")}">'
                  f'{_e(r["status"])} {r["n"]}</div>' for r in rows)
    st.markdown('<div class="h-sec">장려금 상태</div>'
                f'<div class="h-row"><span class="w-small">판정 전</span><div class="h-bar"><div style="width:100%;background:#94a3b8">미지급 {tot}</div></div></div>'
                f'<div class="h-row"><span class="w-small">지금</span><div class="h-bar">{bar}</div></div>', unsafe_allow_html=True)
