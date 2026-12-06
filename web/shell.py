"""화면 공통 틀의 값 (12/06 Flask 전환: 기준 화면 1202_streamlit의 app.py 위쪽 띠·사이드바·알림을 그대로 옮김).

판단하지 않는다. 메뉴 이름·장면·알림 글은 app.py와 같은 값을 쓴다.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import asdict

from markupsafe import Markup

from w07 import config, ui
from w07.enums import WorkKind

ROLES = ["영업지원팀", "영업임원", "채권관리팀", "회계팀", "마스터관리담당", "내부통제담당", "경영진"]  # 경영진: 장려금 정책 확정(초안)만
# 12/06 최상위 메뉴 = 발표 장 순서 (순환: 진단 → 규칙 → AI → 통제 → 정책). 4번 안에 기존 메뉴(TOP)를 그대로 둔다
STAGES = [("1 부정 진단", "/diag"), ("2 규칙 검증", "/rules"), ("3 AI 신호 결합", "/ai"), ("4 지급 통제", "/"),
          ("5 정책 선택", "/policy")]
CONTROL = "4 지급 통제"
TOP = ["업무 요약", "결재", "소명", "정보변경", "채권 검토", "사후검토", "지급", "이력"]
# 위쪽 메뉴 → (하위 화면 이름, 주소). 하위 화면이 하나면 띠를 그리지 않는다 (app.py SUBS / TOP_PAGE)
SUBS = {"업무 요약": [("오늘 업무", "/"), ("적재·판정", "/intake")],
        "소명": [("소명 요청", "/inquiries"), ("소명 회신", "/inquiries/reply"), ("소명 완료", "/inquiries/done")],
        "이력": [("이력", "/history"), ("장려금 조회", "/history/claims"), ("거래처 증감표", "/history/rollforward"),
                 ("원천 데이터", "/history/raw")]}
TOP_URL = {"업무 요약": "/", "결재": "/t/결재", "소명": "/inquiries", "정보변경": "/fix", "채권 검토": "/t/채권 검토",
           "사후검토": "/t/사후검토", "지급": "/pay", "이력": "/history",
           "장려금 정책": "/policy"}
WEEK = "월화수목금토일"

# 1차 발표 시연 장면 (app.py SCENES 그대로). 바로가기: (메뉴 번호, 역할, 작업) — 메뉴 번호는 app.py PAGES 순서(1부터)
SCENES = [
    ("—", "", None),
    ("표지", "W07 판매장려금 지급통제 — 정상은 빠르게, 예외는 정확하게. 규칙은 코드가 판정하고, AI는 확인할 점과 추천을 내고, "
            "결정은 권한 있는 사람이 합니다", (1, "영업지원팀", None)),
    ("①-1 G-01 상신", "대표자·주소·계좌를 공유한 3개 대리점을 한 그룹(G-01)으로 묶으면 6월 합산 3,888,097원 > 200만원 → 영업임원 결재. "
                     "영업지원팀은 규칙 추천과 AI가 찾은 확인할 점을 보고 상신만 합니다", (2, "영업지원팀", "AP-0003")),
    ("①-2 G-01 결정", "영업임원은 사실 확인을 체크한 뒤 승인·조건부 승인·보류·반려 중에서 결정합니다. 결정 근거는 모두 이력으로 남습니다",
     (2, "영업임원", "AP-0003")),
    ("②-1 정보 정정", "G-01의 D-037이 정산계좌를 바꿈 → 일치 항목이 줄어도 변경 전 그룹을 유지하고(R9) 그룹 합본 소명 요청 1건",
     (10, config.TEAM_MASTER, None)),
    ("②-2 증빙 대조", "회신 증빙의 계좌를 코드가 정정 값과 대조 → 처음 다르면 '추가자료 요청', 다시 다르면 '불인정' 추천 (G44)",
     (2, "영업지원팀", "IQ-0001")),
    ("②-3 결재 복귀", "불인정은 반려가 아닙니다 → 원래 결재로 돌아가 '회사 직접 확인' 조건부 승인 또는 반려만 가능 (G40)",
     (2, "영업임원", "AP-0003")),
    ("③-1 사후검토", "이미 지급된 1~5월 G-01 15건 22,238,349원 → AI 사후검토 보고서(승인 당시 관계는 '확인할 수 없음'). "
                    "1~5월 전결 부서가 올리므로 이해충돌 표시", (2, "영업지원팀", "PR-0001")),
    ("③-2 관계 확인 회신", "상신과 함께 대표자에게 1~5월 관계 확인 요청이 나갔습니다 → 회신 자료를 올리면 AI가 어느 질문의 답인지 "
                         "나누고, 담당자가 확인한 뒤 접수합니다", (3, "영업지원팀", "PR-0001")),
    ("③-3 사후 결정", "관계 확인 회신 뒤 영업임원이 사후 승인 · 회수 협의 · 추가 확인 요청 중에서 결정", (2, "영업임원", "PR-0001")),
    ("마무리", "정상 19건은 한 번에, 예외는 정확하게 — 모든 판정·추천·결정은 이력으로 남습니다", (5, "영업지원팀", None)),
    ("(질문) 정상 일괄", "표시가 하나도 없는 정상 19건(16,353,042원)은 영업지원팀이 한 번에 승인 → 지급예정", (2, "영업지원팀", "AP-0001")),
    ("(질문) 확인할 점", "규칙에는 안 걸리지만 AI가 지난 회차·마스터 변경에서 찾은 확인할 점 (D-018)", (2, "영업지원팀", "AP-0002")),
    ("(질문) 결재 보류", "영업임원 보류 → 대리점별 확인 요청 → 회신이 끝나면 같은 결재자에게 복귀 (G41)", (2, "영업임원", "AP-0003")),
    ("(질문) 지급 회차", "소명 기한 = 5영업일과 다음 지급 회차 마감 중 빠른 날 → 월말 요청은 기한이 당겨짐 (G43)", (2, "영업지원팀", "IQ-0001")),
]
SCENE_TEXT = {n: t for n, t, _ in SCENES}
SCENE_NAV = {n: v for n, _, v in SCENES}
# app.py PAGES 번호(1부터) → 주소
PAGE_URL = {1: "/", 3: "/inquiries/reply", 4: "/history/claims", 5: "/history", 6: "/history/raw", 7: "/pay", 8: "/intake",
            9: "/history/rollforward", 10: "/fix", 11: "/inquiries/done"}


def top_of_work(w) -> str:
    """작업이 어느 위쪽 메뉴에 속하나 (app.py top_of_work)."""
    k = WorkKind(w["kind"])
    if k == WorkKind.채권협의 or (k == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK):
        return "채권 검토"
    return {WorkKind.소명요청: "소명", WorkKind.사후검토: "사후검토"}.get(k, "결재")


def cd_with_iq(w) -> bool:
    """조건 '소명 회신 제출'로 생긴 조건 확인(CD)은 소명(IQ) 하나로 보이게 대기 목록에서 뺀다."""
    return w["kind"] == WorkKind.조건이행 and bool(json.loads(w["detail"] or "{}").get("소명"))


def work_url(wid: str) -> str:
    return f"/work/{wid}"


def scene_url(nav) -> str:
    """장면 바로가기 주소 (app.py scene_target)."""
    page, _, wid = nav
    if page == 2 and wid:
        return work_url(wid)
    if page == 3 and wid:
        return f"/inquiries/reply?work={wid}"
    return PAGE_URL.get(page, "/")


# ------------------------------------------------------------------ 글 (app.py _nm: 번호 → 상호, 화면 말, ~ 그대로)
def nm(text) -> str:
    if text is None:
        return ""
    out = ui.plain(ui.named(str(text), ui.NAMES))
    return out.replace("~", "&#126;")


_B = re.compile(r"\*\*(.+?)\*\*")


def md(text) -> Markup:
    """st.markdown이 쓰는 만큼의 마크다운: **굵게**, 줄 끝 두 칸 + 줄바꿈 = 줄바꿈, 빈 줄 = 문단. HTML은 그대로 둔다."""
    t = nm(text)
    t = _B.sub(r"<b>\1</b>", t)
    paras = [p.replace("  \n", "<br>").replace("\n", " ") for p in t.split("\n\n")]
    return Markup("".join(f"<p>{p}</p>" for p in paras if p.strip()))


def mdi(text) -> Markup:
    """한 줄 마크다운 (접는 칸 이름 등): **굵게**만."""
    return Markup(_B.sub(r"<b>\1</b>", nm(text)))


def colw(*weights, gap: int = 16) -> list[str]:
    """st.columns 폭과 같게: 칸마다 (비중/합 x 100% - 사이 간격 몫)."""
    tot, n = sum(weights), len(weights)
    return [f"flex:0 0 calc({w / tot * 100:.4f}% - {gap * (n - 1) / n:.2f}px);width:calc({w / tot * 100:.4f}% - {gap * (n - 1) / n:.2f}px)"
            for w in weights]


def esc(text) -> str:
    return html.escape(str(text or ""))


# ------------------------------------------------------------------ 처리 결과 알림 (app.py do_submit · show_flash)
def flash_ok(fx, label: str, head_word: str = "처리됨") -> dict:
    return {"kind": "ok", "label": label, "head": head_word, "fx": asdict(fx) if not isinstance(fx, dict) else fx}


def flash_err(msg: str, label: str) -> dict:
    return {"kind": "err", "label": label, "body": msg}


def _menu(wid: str) -> str:
    return {"IQ": "소명", "CO": "채권 검토", "PR": "사후검토", "CD": "결재"}.get((wid or "")[:2], "결재")


def flash_view(f: dict | None) -> dict | None:
    """알림 상자에 그릴 글 (app.py show_flash와 같은 문장)."""
    if not f:
        return None
    if f["kind"] == "err":
        return {"kind": "err", "text": f"**거부됨 ({f['label']})** — {f['body']}\n\n세션에 기록하지 않았습니다. 상태는 바뀌지 않았습니다."}
    fx = f["fx"]
    made = [x.split("] 작업 생성 ", 1)[1] for x in fx.get("works", []) if "] 작업 생성 " in x]
    recs = [f"AI 1차 추천: **{a['rec']}** → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 확인" for a in fx.get("ai", [])
            if a["source"] != "시스템 규칙"]
    moved = [x.split(" (", 1)[0] for x in fx.get("claims", [])]
    text = "  \n".join([f"**{f['head']}: {f['label']}**"] + [f"장려금 {x}" for x in moved]
                       + [f"새 작업: {ui.readable(x).rsplit(' → ', 1)[0]}" for x in made] + recs)
    infos, warns = [], []
    for a in fx.get("ai", []):
        if a["source"] == "시스템 규칙":
            infos.append(f"**시스템 규칙 추천 ({a['work_id']}): {a['rec']}**\n\n{a['summary']}\n\n"
                         f"결정은 담당자가 합니다 → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 여세요.")
        else:
            infos.append(f"**AI 1차 추천 ({a['work_id']}): {a['rec']}** · 검증 {a['verdict']} · 사실 정확도 {a['fact']} · "
                         f"권고 확신 {a['conf']} · {a['source']}\n\n{a['summary']}\n\n"
                         f"결정은 담당자가 합니다 → 위쪽 **{_menu(a['work_id'])}** 메뉴에서 여세요.")
    for pt in fx.get("points", []):
        if pt["status"] in ("AI", "저장한 답") and pt["findings"]:
            warns.append(f"**AI가 찾은 확인할 점 ({pt['work_id']}): {len(pt['findings'])}개** — "
                         + " / ".join(f"{x['agency']} {x['point']}" for x in pt["findings"]))
    return {"kind": "ok", "text": text, "lines": fx.get("lines", 0), "infos": infos, "warns": warns,
            "cols": [("처리 내용", (fx.get("other", []) + fx.get("items", [])) or ["—"]),
                     ("작업 변화", fx.get("works") or ["—"]), ("장려금 상태 변화", fx.get("claims") or ["—"])]}
