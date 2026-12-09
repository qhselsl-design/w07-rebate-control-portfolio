"""대리점 정보 정정 · 자동 재판정 화면 (11/29, 시연 영상 09·10).

화면은 판단하지 않는다. 정정은 사건(마스터정정)으로 넘기고, 재판정 결과(그룹 유지·보류)는 처리기가 저장한 값을 읽는다.
두 대리점 사이 '일치 항목'은 보여 주기용으로 정정 전·후 값을 나란히 셀 뿐, 그룹 판정은 엔진(R9)이 한다.
"""
from __future__ import annotations

import re
from html import escape as _e

KEYS = {"representative": "대표자", "address": "주소", "bank_account": "계좌", "business_reg_no": "사업자번호"}


def _members(s, aid: str) -> tuple[str | None, list[str]]:
    r = s.one("SELECT e.group_id, e.group_members FROM claim c JOIN claim_eval e ON e.run_id=c.last_run_id AND e.rebate_id=c.rebate_id "
              "WHERE c.agency_id=? ORDER BY c.period_ym DESC LIMIT 1", (aid,))
    if not r:
        return None, [aid]
    return r["group_id"], sorted(set(re.findall(r"D-\d+", r["group_members"] or "")) | {aid})


def _open_works(s, aid: str) -> list:
    return s.q("SELECT DISTINCT w.work_id, w.title, w.status, w.decision, w.due_date FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
               "JOIN work_item w ON w.work_id=l.work_id WHERE c.agency_id=? AND w.status NOT IN ('완료','닫힘') ORDER BY w.work_id", (aid,))


def target_card(st, s, aid: str, cur, names: dict) -> None:
    gid, mem = _members(s, aid)
    others = [m for m in mem if m != aid]
    works = _open_works(s, aid)
    st.markdown(
        '<div class="w-card"><div class="w-card-hd"><b>정정할 대리점</b></div>'
        f'<div style="font-size:1.4rem">{_e(cur.name)} <span class="w-small">{aid.replace("-", "‑")}</span> '
        + (f'<span class="w-chip w-red">관련자</span>' if gid else "") + '</div>'
        f'<div class="w-small">대표자 {_e(cur.representative)}' + (f' · 관련자 그룹 {gid} ({_e(" · ".join(names.get(m, m) for m in others))})' if gid else "")
        + '</div>'
        + (f'<details class="w-ai" style="border-left:4px solid #d97706;margin-top:8px"><summary><b style="color:#b45309">진행 중인 업무 {len(works)}건</b> '
           '<span class="w-small">정정하면 함께 다시 판정 · 펼쳐 보기</span></summary><ul class="w-small" style="margin:6px 0 0 18px">'
           + "".join(f'<li>{_e(w["title"])} ({_e(w["status"])}{", 기한 " + w["due_date"][5:] if w["due_date"] else ""})</li>' for w in works)
           + '</ul></details>' if works else "") + '</div>', unsafe_allow_html=True)  # 12/10 긴 한 줄 → 건수만 보이고 목록은 접음


def fields_table(cur, field: str, labels: dict) -> str:
    rows = "".join(
        f'<tr><td>{"<b>" if k == field else ""}{_e(lab)}{"</b>" if k == field else ""}</td><td>{_e(str(getattr(cur, k)))}</td>'
        f'<td>{"<b style=color:#2563EB>← 아래에 새 값</b>" if k == field else "<span class=w-small>그대로</span>"}</td></tr>'
        for k, lab in labels.items())
    return ('<div class="w-card"><div class="w-card-hd"><b>정정 내용</b></div>'
            f'<table class="g-tbl"><tr><th>항목</th><th>지금</th><th>바꿀 값</th></tr>{rows}</table></div>')


AFTER = ('<div class="w-small" style="margin:6px 0"><b>저장하면</b> ① 이 대리점이 들어간 판정을 자동으로 다시 계산(진행 중 결재·지급한 건 모두) '
         '② 관련자 그룹이 바뀌면 결재자와 지급 상태도 다시 정함 ③ 정정 내용·입력자·시각이 이력에 남음</div>')


def _match(a, b) -> list[str]:
    return [lab for k, lab in KEYS.items() if getattr(a, k) and getattr(a, k) == getattr(b, k)]


def rejudge_panel(st, s, aid: str, before: dict, after: dict, names: dict, fix) -> None:
    """정정 직후 재판정 (영상 10): 두 대리점 사이 일치 항목 전·후 → 판정 결과(그룹·결재자·이 대리점 상태)."""
    gid, mem = _members(s, aid)
    if len(mem) < 2:
        return
    pairs = [(a, b) for i, a in enumerate(mem) for b in mem[i + 1:]]
    rows = ""
    for a, b in pairs:
        m0, m1 = _match(before[a], before[b]), _match(after[a], after[b])
        txt0 = (" + ".join(m0) + f" ({len(m0)}개)") if m0 else "직접 일치 없음"
        changed = m0 != m1
        txt1 = ((" + ".join(m1) + f" ({len(m1)}개)") if m1 else "일치 끊김") if changed else "그대로"
        rows += (f'<tr><td>{_e(names.get(a, a))} – {_e(names.get(b, b))}</td><td class="w-small">{_e(txt0)}</td>'
                 f'<td>{"<b style=color:#b42318>" if changed else ""}{_e(txt1)}{"</b>" if changed else ""}</td></tr>')
    c = s.one("SELECT c.status, e.group_sum, e.required_approver FROM claim c JOIN claim_eval e ON e.run_id=c.last_run_id AND e.rebate_id=c.rebate_id "
              "WHERE c.agency_id=? ORDER BY c.period_ym DESC LIMIT 1", (aid,))
    st.markdown(
        f'<div class="h-banner" style="background:#FFF7ED;border-color:#FED7AA;color:#9A3412"><span class="ok" style="background:#d97706">!</span>'
        f'<div><b>{_e(names.get(aid, aid))} {_e(fix)} 정정 → {gid or "그룹"} 다시 판정</b><div class="w-small">시스템 · 정정 직후 자동 실행</div></div></div>'
        '<div class="w-card"><div class="w-card-hd"><b>무엇이 바뀌었나</b> <span class="w-small">관련자 = 정보 2개 이상 일치</span></div>'
        f'<table class="g-tbl"><tr><th>두 대리점</th><th>정정 전</th><th>정정 후</th></tr>{rows}</table></div>'
        + (f'<div class="w-card"><div class="w-card-hd"><b>판정 결과</b> <span class="w-small">근거 규칙 R9</span></div>'
           f'<div class="w-tiles"><div class="w-tile"><div class="w-small">그룹 합산</div><div class="w-tnum">{c["group_sum"]:,}원</div></div>'
           f'<div class="w-tile"><div class="w-small">결재자</div><div class="w-tnum">{_e(c["required_approver"])}</div></div>'
           f'<div class="w-tile"><div class="w-small">{_e(names.get(aid, aid))}</div><div class="w-tnum w-red" style="background:none">{_e(c["status"])}</div></div></div>'
           '<div class="w-small" style="margin-top:6px">결재 중에 바뀐 정보로 그룹을 바로 풀지 않음 — 바뀌기 전 관계를 유지하고, 정정 사유가 확인될 때까지 보류 (통제 우회 방지)</div></div>'
           if c else ""), unsafe_allow_html=True)
