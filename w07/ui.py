"""화면 문구·표시 도우미 (화면개선시안_20261121 반영, 11/21).

판단은 하지 않는다. 작업 상태를 사람이 읽는 문장(할 일, 질문, 결정 결과)과 색으로 바꿀 뿐이다.
색은 4가지 의미로만 쓴다: 빨강 위험 · 노랑 확인 필요·임박 · 초록 정상·추천 · 파랑 일반 기한.
"""
from __future__ import annotations

import html
import re
import json
from datetime import date

from .enums import WorkKind

CSS = """
<style>
:root { --w-red:#b42318; --w-red-bg:#fdecea; --w-yel:#8a5a00; --w-yel-bg:#fdf3dc; --w-grn:#2e6b1f; --w-grn-bg:#e6f2de;
        --w-blu:#1f4f8f; --w-blu-bg:#e6eefa; --w-gry:#555; --w-gry-bg:#efeee9; --w-ink:#1f1f1d; --w-line:#e4e2dc; }
.w-chip { display:inline-block; padding:1px 9px; border-radius:6px; font-size:0.86rem; margin-right:4px;
          white-space:nowrap; line-height:1.6; }
.w-red { color:var(--w-red); background:var(--w-red-bg); } .w-yel { color:var(--w-yel); background:var(--w-yel-bg); }
.w-grn { color:var(--w-grn); background:var(--w-grn-bg); } .w-blu { color:var(--w-blu); background:var(--w-blu-bg); }
.w-gry { color:var(--w-gry); background:var(--w-gry-bg); }
.w-title { font-size:1.15rem; font-weight:700; margin:2px 0 6px 0; }
.h-banner { display:flex; align-items:center; gap:12px; background:#EFF6FF; border:1px solid #BFDBFE; border-radius:12px; padding:12px 18px; margin:4px 0 14px; font-size:1.15rem; color:#1E3A8A; }
.h-banner .ok { background:#2563EB; color:#fff; border-radius:999px; width:30px; height:30px; display:inline-flex; align-items:center; justify-content:center; }
.h-banner em { color:#2563EB; font-style:normal; }
.h-sec { font-size:1.3rem; font-weight:700; color:#1E3A8A; margin:14px 0 8px; }
.h-left { border:1px solid #e2e8f0; border-left:4px solid #2563EB; border-radius:8px; padding:8px 12px; background:#F8FAFC; }
.h-ttl { font-weight:700; margin:4px 0 2px; }
.h-right { display:flex; justify-content:space-between; align-items:center; border:2px solid #e2e8f0; border-radius:10px; padding:10px 16px; min-height:74px; }
.h-right.mine { border-color:#2563EB; background:#EFF6FF; }
.h-left.dim, .h-right.dim { opacity:.45; }
.h-mine { background:#2563EB; color:#fff; border-radius:999px; padding:1px 9px; font-size:.75rem; }
.h-team { font-size:1.25rem; font-weight:700; color:#1E3A8A; margin-top:2px; }
.h-act { font-size:1.15rem; font-weight:700; color:#2563EB; }
.h-arrow { text-align:center; color:#94a3b8; font-size:1.3rem; }
.h-row { display:flex; align-items:center; gap:12px; margin:6px 0; } .h-row > span { width:52px; }
.h-bar { flex:1; display:flex; height:42px; border-radius:8px; overflow:hidden; }
.h-bar > div { color:#fff; font-weight:700; display:flex; align-items:center; padding-left:12px; white-space:nowrap; overflow:hidden; font-size:.9rem; }
.g-tbl { width:100%; border-collapse:collapse; font-size:.9rem; } .g-tbl th { background:#F1F5F9; text-align:left; padding:6px 8px; }
.g-tbl td { padding:6px 8px; border-bottom:1px solid #e2e8f0; } .g-tbl mark { background:#FCE7F3; color:#9D174D; font-weight:700; border-radius:4px; padding:0 4px; }
.g-chart { position:relative; display:flex; align-items:flex-end; gap:14px; height:200px; padding:0 8px; }
.g-col { flex:1; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; }
.g-bar { width:70%; background:#F9A8D4; border-radius:4px 4px 0 0; } .g-bar.now { background:#9D174D; }
.g-val { font-size:.8rem; color:#334155; } .g-limit { position:absolute; left:0; right:0; border-top:2px dashed #334155; }
.g-limit span { position:absolute; left:0; top:-18px; font-size:.75rem; font-weight:700; }
.p-steps { display:flex; justify-content:space-between; position:relative; padding:8px 10px; }
.p-steps:before { content:""; position:absolute; top:26px; left:60px; right:60px; border-top:3px solid #BFDBFE; }
.p-step { text-align:center; position:relative; flex:1; color:#94a3b8; } .p-step.on { color:#1E3A8A; }
.p-dot { width:36px; height:36px; border-radius:999px; background:#e2e8f0; color:#64748b; display:flex; align-items:center; justify-content:center; margin:0 auto 6px; font-weight:700; }
.p-step.on .p-dot { background:#2563EB; color:#fff; }
.w-head { display:flex; justify-content:space-between; align-items:center; margin:6px 0 10px; flex-wrap:wrap; gap:8px; }
.w-steps { display:flex; align-items:center; gap:8px; font-size:0.9rem; color:#94a3b8; }
.w-steps .on { color:#2563EB; } .w-steps .cur { color:#fff; background:#2563EB; border-radius:999px; padding:2px 10px; }
.w-steps .ln { width:28px; border-top:2px solid #cbd5e1; }
.st-key-topbar { background:#1E3A8A; border-radius:10px; padding:8px 14px; margin-bottom:6px; }
.st-key-topbar button[role="radio"] { background:transparent !important; color:#C7D2FE !important; border:none !important; font-size:1rem; }
.st-key-topbar button[role="radio"][aria-checked="true"] { background:#2563EB !important; color:#fff !important; border-radius:8px !important; }
.st-key-topbar button[role="radio"] p { color:inherit !important; }
.w-card { border:1px solid var(--w-line); border-radius:12px; padding:12px 14px; margin:6px 0; background:#fff; }
.w-card-hd { font-size:1.05rem; margin-bottom:8px; }
.w-tiles { display:grid; grid-template-columns:repeat(4, 1fr); gap:8px; }
.w-tile { border:1px solid var(--w-line); border-radius:8px; padding:6px 10px; background:#fbfcfe; }
.w-tnum { font-size:1.25rem; font-weight:700; }
.w-bar { display:flex; height:16px; border-radius:6px; overflow:hidden; margin:4px 0; background:#eef1f6; }
.w-exc { color:var(--w-yel); }
.w-sig { border-top:1px solid var(--w-line); padding:6px 0; }
.st-key-topbar .w-topdate { color:#DBEAFE; font-size:0.95rem; text-align:right; }
.st-key-topbar [data-testid="stSelectbox"] div[data-baseweb="select"] > div { background:#93C5FD22; color:#fff; border-color:#93C5FD55; }
.w-sub { font-size:0.95rem; opacity:0.85; }
.w-stat { border:1px solid var(--w-line); border-radius:10px; padding:12px 16px; background:#fff; color:var(--w-ink); }
.w-stat .l { font-size:0.9rem; color:#666; } .w-stat .n { font-size:1.8rem; font-weight:700; line-height:1.3; }
.w-stat .s { font-size:0.85rem; color:#777; } .w-stat .n.ok { color:var(--w-grn); } .w-stat .n.bad { color:var(--w-red); }
.w-q { font-size:1.3rem; font-weight:700; margin:0 0 4px 0; }
.w-ai { background:#f4f3ef; color:var(--w-ink); border-radius:8px; padding:12px 16px; margin:10px 0; }
.w-ai ul { margin:6px 0 0 0; padding-left:18px; } .w-ai li { margin:2px 0; }
.w-small { font-size:0.8rem; color:#888; }
.w-old { text-decoration:line-through; color:#999; }
.w-flow { font-size:0.9rem; margin:4px 0 8px 0; }
.w-pt { background:#f4f3ef; color:var(--w-ink); border-left:4px solid #8a8a85; border-radius:8px; padding:12px 16px; margin:10px 0; }
.w-pt ol { margin:6px 0 0 0; padding-left:20px; } .w-pt li { margin:8px 0; } .w-pt .e { font-size:0.86rem; color:#555; }
.w-pt .hd { display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; }
.w-pt .hd .n { font-size:1.05rem; font-weight:700; }
.w-pt .sum { display:inline-flex; align-items:center; gap:4px; font-size:0.8rem; color:#444441; background:#e8e6df; border-radius:6px; padding:1px 8px; }
.w-pt .sum svg, .w-pt .ic svg { width:14px; height:14px; stroke:#5f5e5a; fill:none; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.w-pt .row { display:flex; gap:12px; padding:10px 0; border-top:1px solid #e4e2dc; }
.w-pt .row:first-of-type { border-top:none; }
.w-pt .row { padding:7px 0; } .w-pt details > summary { cursor:pointer; list-style:none; } .w-pt details > summary::-webkit-details-marker { display:none; }
.w-pt .more { font-size:0.78rem; color:#8a8a85; margin-left:6px; } .w-pt details[open] .more { display:none; }
.w-ai details.rb > summary { cursor:pointer; }
.w-pt .ic { flex:0 0 30px; height:30px; border-radius:6px; background:#e8e6df; display:flex; align-items:center; justify-content:center; }
.w-pt .ic svg { width:17px; height:17px; }
.w-pt .k { font-size:0.78rem; color:#6b6a65; letter-spacing:0.02em; }
.w-pt .k b { color:var(--w-ink); font-size:0.9rem; margin-left:4px; }
.w-pt .p { font-size:0.98rem; margin:2px 0; } .w-pt .p b { font-weight:700; }

/* 11/29 시연 영상 틀: 전체 폭 남색 띠 · 회색 바탕 · 흰 카드 · 경로 + 큰 제목 · 파란 구역 제목 */
[data-testid="stAppViewContainer"], [data-testid="stMain"] { background:#F3F5F9; }
[data-testid="stHeader"] { background:transparent; height:64px; pointer-events:none; }
[data-testid="stHeader"] button { pointer-events:auto; }
[data-testid="stToolbarActions"], [data-testid="stMainMenu"], [data-testid="stAppDeployButton"] { display:none; }
[data-testid="stToolbar"], [data-testid="stToolbar"] * { background:transparent; pointer-events:none; }
[data-testid="stToolbar"] [data-testid="stExpandSidebarButton"], [data-testid="stToolbar"] [data-testid="stExpandSidebarButton"] * { pointer-events:auto; }
[data-testid="stExpandSidebarButton"], [data-testid="stHeader"] [data-testid="stBaseButton-headerNoPadding"] {
  background:#3B82F6 !important; color:#fff !important; border-radius:8px !important; width:32px; height:32px; margin:16px 0 0 8px; }
[data-testid="stMainBlockContainer"] { max-width:1180px; padding-top:88px; padding-bottom:64px; }
.st-key-topbar { position:fixed; top:0; left:0; right:0; z-index:999989; margin:0; border-radius:0; height:64px;
  justify-content:center; padding:0 max(20px, calc((100vw - 1180px) / 2 + 16px)) 0 max(64px, calc((100vw - 1180px) / 2 + 48px)); }
.st-key-topbar button[role="radio"] { font-size:1.02rem; padding:6px 16px !important; }
/* 11/30 사이드바를 열면 위쪽 띠를 사이드바 오른쪽부터 (메뉴 '업무 요약'이 가려지지 않게) */
body:has(section[data-testid="stSidebar"][data-collapsed="false"]) .st-key-topbar { left:300px; width:calc(100vw - 300px) !important;
  max-width:calc(100vw - 300px); box-sizing:border-box; padding-left:24px; padding-right:20px; }  /* 폭도 줄여야 오른쪽 부서 선택이 밖으로 안 나감 */
/* 12/01 좁은 창(800px 안팎, 사이드바 열림 포함): 날짜는 숨기고 메뉴 글자 간격을 줄여 부서 선택이 잘리지 않게 */
.st-key-topbar .w-topdate { white-space:nowrap; }
.st-key-topbar [data-testid="stSelectbox"] { min-width:118px; }
@media (max-width: 1100px) {
  .st-key-topbar [data-testid="stColumn"]:has(.w-topdate) { display:none; }
  .st-key-topbar button[role="radio"] { padding:4px 8px !important; font-size:0.92rem; }
}
@media (max-width: 1400px) {
  body:has(section[data-testid="stSidebar"][data-collapsed="false"]) .st-key-topbar [data-testid="stColumn"]:has(.w-topdate) { display:none; }
  body:has(section[data-testid="stSidebar"][data-collapsed="false"]) .st-key-topbar button[role="radio"] { padding:4px 7px !important; font-size:0.9rem; }
}
/* 12/01 결정 화면 틀: 왼쪽 = 읽을 것(탭), 오른쪽 = 할 것(스크롤해도 따라오는 고정 결정 칸, key 'decide-…') */
[data-testid="stColumn"]:has(> div > [class*="st-key-decide-"]), [data-testid="stColumn"]:has([class*="st-key-decide-"]) {
  align-self:flex-start; }  /* 12/02 결정 칸 자체 스크롤·고정 없앰: 내용이 다 보이고 페이지와 함께 내려감 */
[class*="st-key-decide-"] { background:#fff; padding-bottom:12px !important; }  /* 12/02 결정 칸 맨 밑 여백 */
.w-dhd { display:flex; align-items:center; gap:8px; font-weight:700; font-size:1.05rem; margin-bottom:4px; }
.w-brief { border:1px solid #E5E7EB; border-radius:10px; padding:12px 14px; margin-bottom:10px; background:#fff; }
.w-brief .rec { background:#FFFBEB; border:1px solid #FDE68A; border-radius:8px; padding:8px 12px; margin:6px 0 10px; }
.w-brief .pt { display:flex; gap:8px; align-items:flex-start; padding:6px 0; border-top:1px solid #F1F1EF; }
.w-brief .pt:first-of-type { border-top:none; }
.w-brief .pt .tx { flex:1; }
.w-brief .pt .rl { color:#6B7280; font-size:0.8rem; white-space:nowrap; }
.w-brief details { margin-top:6px; } .w-brief details summary { cursor:pointer; font-size:0.9rem; }
.w-chips .w-chip { margin-right:4px; }
[class*="st-key-sub-"] button[role="radio"] { background:transparent !important; border:none !important; border-radius:0 !important;
  color:#64748B !important; border-bottom:2px solid transparent !important; padding:4px 14px !important; }
[class*="st-key-sub-"] button[role="radio"][aria-checked="true"] { color:#1E3A8A !important; border-bottom-color:#2563EB !important; font-weight:700; }
[class*="st-key-sub-"] button[role="radio"] p { color:inherit !important; }
[class*="st-key-sub-"] { border-bottom:1px solid #E2E8F0; margin-bottom:4px; }
[class*="st-key-wcard-"] { background:#fff; border-color:#E2E8F0 !important; border-radius:14px !important; padding:20px 24px !important;
  box-shadow:0 1px 2px rgba(15,23,42,.04); }
[data-testid="stExpander"] details { background:#fff; border-color:#E2E8F0; border-radius:12px; }
.w-card { border-color:#E2E8F0; border-radius:14px; padding:18px 24px; margin:10px 0 14px; box-shadow:0 1px 2px rgba(15,23,42,.04); }
.w-card-hd { display:flex; justify-content:space-between; align-items:baseline; }
.w-card-hd b { color:#1E3A8A; font-size:1.15rem; }
.w-tile, .w-stat { border-color:#E2E8F0; background:#FAFBFD; border-radius:10px; padding:12px 18px; }
.w-tnum { font-size:1.8rem; font-weight:800; line-height:1.35; }
/* 12/02 글자 잘림·줄바꿈: 요약 칸은 좁으면 다음 줄로 접고, 큰 숫자는 칸 폭에 맞춰 줄이고, 한글은 단어 중간에서 끊지 않는다 */
.w-tiles { grid-template-columns:repeat(auto-fit, minmax(min(150px, 100%), 1fr)) !important; }
.w-tile, .w-stat { min-width:0; container-type:inline-size; }
.w-tnum { font-size:clamp(1.05rem, 15cqi, 1.8rem); word-break:keep-all; overflow-wrap:break-word; }
.w-tile .w-small, .w-stat .s { overflow-wrap:break-word; }
[data-testid="stMarkdownContainer"], .v-tbl td, .g-tbl td, .w-chip { word-break:keep-all; overflow-wrap:break-word; }
[data-testid="stColumn"] { min-width:0; }
[class*="st-key-decide-"] .w-tiles { grid-template-columns:repeat(auto-fit, minmax(128px, 1fr)) !important; gap:6px; }
[class*="st-key-decide-"] .w-tile { padding:8px 10px; }
[class*="st-key-decide-"] .w-tnum { font-size:clamp(1rem, 15cqi, 1.45rem); }
[class*="st-key-decide-"] button p { white-space:normal; word-break:keep-all; }
[class*="st-key-itopen-"] button, [class*="st-key-aropen-"] button, [class*="st-key-itbundle-"] button, [class*="st-key-arrest-"] button {
  min-width:64px; padding-left:6px; padding-right:6px; }
[class*="st-key-itopen-"] button p, [class*="st-key-aropen-"] button p, [class*="st-key-itbundle-"] button p, [class*="st-key-arrest-"] button p {
  white-space:nowrap; }
.w-head .w-title { font-size:1.9rem !important; font-weight:800; color:#0F172A; letter-spacing:-0.5px; }
.v-crumb { font-size:0.85rem; color:#64748B; margin:6px 0 2px; }
.v-head { display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin:0 0 14px; }
.v-title { font-size:1.9rem; font-weight:800; color:#0F172A; letter-spacing:-0.5px; line-height:1.3; }
.v-right { font-size:0.85rem; color:#64748B; }
.v-sec { display:flex; justify-content:space-between; align-items:baseline; gap:10px; margin:0 0 10px; }
.v-sec b { color:#1E3A8A; font-size:1.15rem; } .v-sec span { color:#64748B; font-size:0.82rem; }
.v-tbl { width:100%; border-collapse:collapse; font-size:0.92rem; }
.v-tbl th { background:#EEF2F7; color:#0F172A; text-align:left; padding:10px 12px; font-weight:700; }
.v-tbl td { padding:12px; border-bottom:1px solid #E2E8F0; vertical-align:middle; }
.v-tbl tr.hot td { background:#FEF6F6; }
</style>
"""

GREEN = {"승인", "인정", "이행", "상계후지급", "그대로지급", "확인", "관계해소확인", "상신"}
YELLOW = {"조건부승인", "추가자료요청", "관계해소상신"}
RED = {"반려", "불인정", "미이행", "보류", "관계해소불인정"}


NAMES: dict = {}  # 11/24: 화면에 쓰는 대리점 상호 (app.py가 채움). 비어 있으면 번호 그대로
# 11/24: 다른 번호도 화면에서만 이름으로 (app.py가 채움). 저장값·AI 원문·내려받는 문서·표는 번호 그대로
GROUPS: dict = {}    # G-01 → "금강상사11 외 2곳"
REBATES: dict = {}   # RB-00221 → "대륙상사37 5월분(133만원)"
DEPOSITS: dict = {}  # DP-00013 → "5/12 130만원"
WORKS: dict = {}     # IQ-0001 → "금강상사11 정보변경 소명"


# 12/01 화면 말 (저장값·enum·제목 원문은 그대로, 보여 줄 때만): 채권 협의 → 채권 검토, 질문 유형 이름 → 사람 말
SCREEN_WORDS = [("채권협의대기", "채권검토대기"), ("채권 일괄 협의", "채권 일괄 검토"), ("채권 협의", "채권 검토"),
                ("채권협의", "채권 검토"), ("조건소명", "조건 확인"), ("코드 바닥선: ", "지급일 기준 90일 초과 예상 — ")]


def plain(text: str) -> str:
    for a, b in SCREEN_WORDS:
        text = text.replace(a, b)
    return text


def esc(t) -> str:
    """화면 표시용 이스케이프. 글 속 대리점 번호(D-011 등)는 상호로 바꿔 보여 준다(저장값·AI 원문은 번호 그대로)."""
    return html.escape(named(str(t), NAMES))


def chip(text, color: str = "gry") -> str:
    return f'<span class="w-chip w-{color}">{esc(text)}</span>'


def key(decision: str) -> str:
    """'조건부 승인'과 '조건부승인'처럼 띄어쓰기만 다른 값을 같게 본다."""
    return (decision or "").replace(" ", "")


def rec_color(rec: str) -> str:
    k = key(rec)
    return "grn" if k in GREEN else "yel" if k in YELLOW else "red" if k in RED else "gry"


def conf_color(level: str) -> str:
    return {"높음": "grn", "중간": "yel", "낮음": "red"}.get(level, "gry")


def won(n) -> str:
    return f"{int(n or 0):,}원"


def man(n) -> str:
    """금액은 만원 단위로 읽기 쉽게. 1만원 미만은 원."""
    n = int(n or 0)
    return f"{round(n / 10_000):,}만원" if n >= 10_000 else won(n)


def _md(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.month}/{d.day}"


def run_line(d: dict, today: date) -> str:
    """소명의 지급 회차 안내 (G43). 회차 정보가 없으면(사후검토 관계 확인 등) 빈 문자열."""
    if not d.get("지급 회차"):
        return ""
    start, cutoff = date.fromisoformat(d["지급 회차"]), d["회차 마감"]
    if today > date.fromisoformat(cutoff):
        return (f"{start.month}월 지급 회차 마감({_md(cutoff)})이 지났습니다 — 회신·검토가 끝나면 다음 회차에 지급됩니다 (G43)")
    return (f"기한까지 회신·검토가 끝나면 **{start.month}월 지급 회차** ({_md(d['지급 회차'])})에 지급 · "
            f"회차 마감 {_md(cutoff)}, 넘기면 다음 회차 (G43)")


def due_chip(due: str | None, today: date, is_open: bool = True) -> str:
    if not due or not is_open:
        return chip("닫힘" if not is_open else "기한 없음", "gry")
    d = (date.fromisoformat(due) - today).days
    if d < 0:
        return chip(f"기한 D+{-d} 경과", "red")
    label = "기한 D-day" if d == 0 else f"기한 D-{d}"
    return chip(label, "yel" if d <= 2 else "blu")


# 검증 항목을 담당자 말로 (화면 표시만 바꾼다. 검사 이름은 테스트·이력에서 그대로 쓴다)
CHECK_PLAIN = {
    "형식": "답 형식이 맞음",
    "사람 확정 표시(M4)": "최종 결정은 사람이 하도록 표시됨",
    "규칙 바닥선": "회사 규칙보다 느슨하게 추천하지 않음",
    "숫자 대조": "AI가 쓴 금액·숫자가 실제 데이터와 같음",
    "인용 대조": "AI가 든 건 번호가 실제로 있음",
    "금지 표현(M6)": "'부정'처럼 단정하는 말이 없음",
    "고정 문구: 정황 ≠ 부정": "정황일 뿐 부정이 아니라고 밝힘",
    "고정 문구: 과거 건 현재 기준": "과거 건을 현재 기준으로 봤다고 밝힘",
    "자료 한계 칸": "자료로 알 수 없는 점을 적음",
    "항목 대조(G39)": "질문별 답함·미답 분류가 실제와 맞음",
    "조건 목록(G34)": "승인 조건이 허용된 목록 안에 있음",
    "결재 브리핑 칸": "결재 브리핑 칸을 다 채움",
    "반대 해석(G33)": "반대로 볼 여지도 적음",
    "계좌번호 대조(코드)": "첨부 계좌번호를 정정 값과 대조함",
}


def check_line(c: dict) -> str:
    """✅ 쉬운 말 한 줄. 통과하지 못한 항목만 이유를 붙인다."""
    name = c["name"]
    plain = CHECK_PLAIN.get(name) or ("검증 AI 지적: " + name.split(". ", 1)[-1] if name.startswith("L2 ") else name)
    return f"✅ {plain}" if c["ok"] else f"❌ {plain} — {c['detail']}"


def detail(w) -> dict:
    return json.loads(w["detail"])


def replied(d: dict) -> bool:
    """검토할 회신이 있는가. 새 정정으로 다시 물은 뒤에는 새 회신이 올 때까지 없는 것으로 본다."""
    return bool(d.get("replies")) and not d.get("다시 요청")


_WID = re.compile(r"\b(?:AP|IQ|CO|PR|CD|ES)-\d{4}\b")
_GID = re.compile(r"\bG-0*(\d+)\b")
_YM = re.compile(r"\b20\d\d-(\d\d)\b")
_KIND_WORD = {"AP": "결재", "IQ": "소명", "CO": "채권 검토", "PR": "사후검토", "CD": "조건 확인", "ES": "에스컬레이션"}


def glabel(g: str | None, short: bool = False) -> str:
    """관련자 그룹 이름 (11/24): 번호 대신 첫 구성원 상호 + 몇 곳. 예) 금강상사11 외 2곳 그룹 / 짧게 금강상사11 외2."""
    if not g:
        return ""
    lab = GROUPS.get(g)
    if not lab:
        return f"그룹 {int(g.split('-')[1])}" if g.startswith("G-") and g.split("-")[1].isdigit() else f"{g} 그룹"
    return lab.replace(" 외 ", " 외").replace("곳", "") if short else f"{lab} 그룹"


def readable(text: str) -> str:
    """화면용 이름 (11/23): 저장된 제목·번호는 그대로 두고 보여 줄 때만 바꾼다.
    G-01 → 금강상사11 외 2곳 그룹, 2026-06 → 6월, 제목 앞의 작업 번호 → 무엇의 작업인지."""
    t = re.sub(r"(G-\d+) 그룹", r"\1", text or "")
    t = _GID.sub(lambda m: f"{glabel(m.group(0))} ·", t)
    t = _YM.sub(lambda m: f"{int(m.group(1))}월", t)
    t = re.sub(r"^((?:AP|IQ|CO|PR|CD|ES)-\d{4})\s*", lambda m: _KIND_WORD[m.group(1)[:2]] + " ", t)
    t = _WID.sub(lambda m: _KIND_WORD[m.group(0)[:2]], t)
    t = named(t, NAMES)
    t = re.sub(r"(\d+월)~(\d+월)", lambda m: f"{m.group(1)[:-1]}~{m.group(2)}", t)
    t = re.sub(r"(\S+) \1", r"\1", plain(t)).replace("· ·", "·").replace("· (", "(")
    return re.sub(r"\s{2,}", " ", t).strip()


def name(w) -> str:
    """작업 이름 (목록·선택 상자용). 11/24: 작업 번호는 화면에서 뺐다(이력·표에는 남음).
    12/02 영업임원에게 가는 결재는 '전결 한도 초과 상신/결재'(이유는 월 200만원 초과 M2, 관련자 그룹은 합산 방법 M3)."""
    t = readable(w["title"])
    if w["kind"] == WorkKind.승인:
        t = re.sub(r"영업임원 (재)?승인 \((\d+건)\)",
                   lambda m: ("전결 한도 초과 " + ("재" if m.group(1) else "")
                              + ("상신" if detail(w).get("단계") == "상신" else "결재") + f" ({m.group(2)})"), t)
    return t


def limit_chip(group_sum: int | None, amount: int, limit: int = 2_000_000) -> str:
    """12/02 영업임원에게 간 이유 칩: '관련자 합산 389만원 > 200만원' 또는 '단독 ○○○만원 > 200만원'."""
    if group_sum:
        return f"관련자 합산 {man(group_sum)} > {man(limit)}"
    return f"단독 {man(amount)} > {man(limit)}"


def ref_label(w, names: dict | None = None) -> str:
    """글 속 작업 번호(IQ-0001 등)를 바꿔 넣을 짧은 이름 (11/24)."""
    d = detail(w)
    if WorkKind(w["kind"]) == WorkKind.소명요청:
        who_ = glabel(d.get("group"), short=True) or (names or {}).get(d.get("agency"), d.get("agency", ""))
        typ = "관계 확인" if d.get("type") == "관계확인" else plain(d.get("type", ""))
        return f"{who_} {typ} 소명".replace("  ", " ").strip()
    return short_title(w, names)


def short_title(w, names: dict | None = None) -> str:
    """사이드바 할 일 버튼용 짧은 이름 (11/24). 잘리지 않게 핵심만: 무엇 · 누구 · 몇 건. 전체 이름은 버튼 도움말에."""
    d = detail(w)
    kind = WorkKind(w["kind"])
    grp = lambda g: glabel(g, short=True)
    who = grp(d.get("group")) or (names or {}).get(d.get("agency"), d.get("agency", ""))
    n = re.search(r"\((\d+)건\)", w["title"] or "")
    cnt = f" {n.group(1)}건" if n else ""
    month = re.search(r"20\d\d-(\d\d)", w["title"] or "")
    mon = f"{int(month.group(1))}월 " if month else ""
    if kind == WorkKind.승인:
        what = ("정상 일괄 승인" if "정상 일괄" in w["title"] else "예외 승인" if "예외" in w["title"]
                else "한도 초과 상신" if d.get("단계") == "상신" else "한도 초과 결재")
        if "재승인" in w["title"]:
            what = what.replace("승인", "재승인")
        g = re.search(r"G-\d+", w["title"] or "")
        return f"{grp(g.group(0)) + ' ' if g else ''}{mon}{what}{cnt}".strip()
    if kind == WorkKind.소명요청:
        state = "회신 검토" if replied(d) else "회신 대기"
        return f"{who} 소명 {state}".strip()
    if kind == WorkKind.사후검토 and d.get("type") == "규칙신호":
        return f"{who} 규칙 신호 확인".strip()
    if kind == WorkKind.사후검토:
        return f"{grp(d.get('group')) or '지급분'} 사후검토{cnt}".strip()
    if kind == WorkKind.조건이행:
        c = (w["condition"] or "").replace("채권관리팀 ", "")
        return f"조건 확인: {c if len(c) <= 14 else c[:13].rstrip() + '…'}"
    if kind == WorkKind.채권협의:
        return f"{mon}{'연체 보류 확인' if d.get('유형') == '보류확인' else '채권 검토'}{cnt}".strip()
    return f"기한 경과 처리: {who}".strip() if d.get("type") != "관계해소" else f"{who} 관계 해소 확인".strip()


def headline(w) -> str:
    """할 일 카드 제목: 무엇이 왔나."""
    return readable(_headline(w))


def _headline(w) -> str:
    d = detail(w)
    kind = WorkKind(w["kind"])
    if kind == WorkKind.소명요청 and replied(d):
        if d.get("group"):
            return f"{d['group']} 그룹 합본 소명 회신 왔음 ({d.get('agency', '')} {d.get('type', '')} 외)"
        return f"{d.get('agency', '')} {d.get('type', '')} 소명 회신 왔음"
    if kind == WorkKind.사후검토 and d.get("type") == "권한미달" and d.get("단계") == "결정":
        return f"{d.get('group') or ''} 1~5월 관계 확인 회신 왔음 — 사후검토 결정".strip()
    return w["title"]


def todo(w) -> str:
    """할 일 카드 둘째 줄: 무엇을 해야 하나."""
    d = detail(w)
    kind = WorkKind(w["kind"])
    if kind == WorkKind.승인:
        if d.get("단계") == "상신":
            return "검토 후 영업임원에게 상신"
        if d.get("단계") == "보류":
            return "보류 중 · 소명 회신 기다림 (끝나면 다시 결재)"
        return "묶음 승인" if "정상 일괄" in w["title"] else "승인 결정"
    if kind == WorkKind.소명요청:
        return "인정할지 결정" if replied(d) else "회신 기다림 · 기한 관리"
    if kind == WorkKind.채권협의:
        return "이번 달 보류 대상 확인" if d.get("유형") == "보류확인" else "채권 검토 (상계 흐름 꺼짐)"
    if kind == WorkKind.조건이행:
        return "조건 이행 확인"
    if kind == WorkKind.사후검토 and d.get("type") == "권한미달":
        return {"상신": "검토 후 영업임원에게 상신 (관계 확인 요청이 함께 나감)", "회신 대기": "관계 확인 회신 기다림",
                "결정": "사후 승인 / 회수 협의 / 추가 확인 결정"}.get(d.get("단계"), "사후검토")
    if kind == WorkKind.사후검토 and d.get("type") == "회수협의":
        return "회수 협의 결과 기록"
    if kind == WorkKind.사후검토 and d.get("type") == "규칙신호":
        return f"새 규칙 묶음({d.get('rule_set', '')})으로 걸린 정황 확인"
    if kind == WorkKind.사후검토:
        return "지급 완료 건 재판정 변화 확인"
    if d.get("type") == "관계해소":
        return "관계 해소 인정할지 결정"
    return "기한 지난 작업 처리"


def question(w, n: int, amt: int) -> tuple[str, str]:
    """결재 화면 맨 위: 질문 한 문장 + 결정하면 어떻게 되는지 (workflow.py 처리와 맞춤)."""
    d = detail(w)
    kind = WorkKind(w["kind"])
    if kind == WorkKind.승인:
        if d.get("단계") == "보류":
            h = d.get("보류", {})
            return (f"{n}건 {man(amt)} 결재를 보류했습니다 — 소명 회신을 기다리는 중입니다 ({', '.join(h.get('소명', []))})",
                    f"확인할 내용: {h.get('확인할 내용', '')}. 소명이 끝나면 같은 결재자({w['assignee']})에게 다시 돌아옵니다. "
                    "그동안 지급은 막혀 있고, 기한이 지나면 상위자에게 올라갑니다. 원본 흐름도의 '승인·소명 대기' 단계입니다.")
        if d.get("단계") == "상신":
            return (f"{n}건 {man(amt)}을 영업임원에게 상신할까요?",
                    "그룹 월 합산이 200만원을 넘어 영업지원팀은 승인할 수 없습니다. 상신하면 같은 결재가 영업임원에게 넘어갑니다. "
                    "상신하면서 '건별로 다르게 처리'에서 보류로 고른 건은 소명 요청이 생깁니다. 반려하면 지급하지 않으며 사유가 필요합니다.")
        return (f"{n}건 {man(amt)}을 승인할까요?",
                "승인하면 남은 작업(채권 협의·소명)이 없는 건부터 지급예정이 됩니다. '건별로 다르게 처리'에서 보류로 고른 건은 소명 요청이 생기고, "
                "조건부 승인이면 조건 이행 확인 작업이 생깁니다. 보류는 모든 건의 판단을 미루고 확인할 내용을 소명으로 물은 뒤 다시 결재합니다.")
    if kind == WorkKind.소명요청:
        who, typ = d.get("agency", ""), d.get("type", "")
        if d.get("group"):
            g = d["group"]
            who, typ = f"관련자 그룹({', '.join(d.get('members', []))})", "합본"  # 화면에서 번호 → 상호 (app.py named)
        typ = plain(typ)
        if not replied(d):
            return (f"{who}에 보낸 {typ} 소명 요청 — 회신을 기다리는 중입니다",
                    "회신은 ③ 사건 입력 → 소명 회신 접수에서 받습니다. 기한까지 회신이 없으면 기한경과로 상위자에게 올라가고, "
                    "그동안 지급은 막혀 있습니다.")
        if d.get("correction_events"):
            return (f"{who}의 {typ} 회신을 인정할까요?",
                    "인정하면 보류가 풀리고 다시 결재로 갑니다. 관련자 합산은 그대로 유지됩니다(R9). "
                    "관계가 끊겼다는 주장이면 '관계 해소 상신'으로 영업임원 확인을 받습니다.")
        return (f"{who}의 {typ} 회신을 인정할까요?",
                "추가자료 요청은 새 기한으로 소명을 다시 요청합니다. 인정·불인정에는 사유가 필요합니다.")
    if kind == WorkKind.채권협의 and d.get("유형") == "보류확인":  # 12/07 B+ (상계 대신 30일 보류)
        return ("이번 달 연체 보류 대상을 확인했나요?",
                "약정일 지나 30일 넘게 연체한 곳은 그 달 장려금을 연체액 한도로 자동 보류하고, 완납되면 다음 정산에 지급합니다. "
                "채권관리팀은 결정하지 않고 확인만 합니다. 기록이 틀리면 '기록 정정 요청'. 지급을 막지 않습니다.")
    if kind == WorkKind.채권협의:
        return ("채권 검토 (상계 흐름 · 2단계에서 삭제)",
                "12/07 평가자 지적으로 상계는 걷어냈습니다. 연체는 이체 때 30일 보류로 처리합니다.")
    if kind == WorkKind.조건이행:
        return (f"조건 '{w['condition'] or ''}'이(가) 이행됐나요?",
                "이행이면 조건이 풀립니다. 미이행에는 사유가 필요합니다.")
    if kind == WorkKind.사후검토 and d.get("type") == "권한미달":
        stage = d.get("단계")
        if stage == "상신":
            return (f"이미 지급한 1~5월 권한 미달 {n}건 {man(amt)}을 검토해 영업임원에게 상신할까요?",
                    "상신하면 대표자에게 1~5월 관계 확인 요청이 함께 나가고(6월 소명이 열려 있으면 같은 회신으로 묻습니다), "
                    "회신이 오면 영업임원이 사후 승인·회수 협의·추가 확인 중에서 정합니다. 영업지원팀은 이 건들을 1~5월에 직접 전결한 "
                    "부서라 판단 대신 당시 사실(승인 요청서에 그룹 합산액이 있었는지·관계를 알았는지)과 "
                    "당시 경위(30자 이상)를 적습니다. 결정은 영업임원만 합니다.")
        if stage == "회신 대기":
            return (f"1~5월 관계 확인 회신을 기다리는 중입니다 ({', '.join(d.get('관계 확인', []))})",
                    "회신은 ③ 사건 입력 → 소명 회신 접수에서 받습니다. 답이 오면 영업임원 결정 단계로 넘어갑니다. "
                    "돈은 이미 나간 상태 그대로이고, 기한이 지나면 상위자에게 올라갑니다.")
        return (f"이미 지급한 1~5월 {n}건 {man(amt)}을 사후 승인할까요?",
                "사후 승인은 빠진 결재(영업임원 승인)를 채우는 것이고 장려금이 적정했는지 판정이 아닙니다. "
                "회수 협의를 고르면 회수 협의 작업이 생기고 방법·금액은 사람이 정합니다. 추가 확인 요청은 대리점에 다시 묻고 기한이 걸립니다.")
    if kind == WorkKind.사후검토 and d.get("type") == "회수협의":
        return (f"{d.get('group') or ''} 지급분 {n}건 {man(amt)}의 회수 협의 결과를 기록할까요?".strip(),
                "회수 방법(다음 장려금 차감, 반환 요청 등)과 금액을 사유에 적습니다. 원본에 회수 절차가 없어 교육용 가정입니다.")
    if kind == WorkKind.사후검토 and d.get("type") == "규칙신호":
        sig = ", ".join(x["규칙"] for x in d.get("signals", []))
        return (f"{d.get('agency', '')}가 {d.get('rule_set', '')} 규칙으로 의심 후보가 됐습니다 ({sig}). 확인했나요?",
                "정황이지 부정 판단이 아닙니다. 소명이 필요하면 사유에 적고, 문제가 없으면 그 이유를 적습니다 — 다음 규칙 검증의 정답으로 쓰입니다.")
    if kind == WorkKind.사후검토:
        return ("이미 지급한 건의 판정이 바뀌었습니다. 확인했나요?", "확인하면 작업이 닫힙니다. 회수 등 후속 조치는 사유에 적습니다.")
    if d.get("type") == "관계해소":
        return (f"{d.get('agency', '')}의 관계 해소를 인정할까요?",
                "관계 해소 확인이면 그룹에서 빠지고 다시 판정합니다. 불인정이면 합산이 유지됩니다.")
    return (w["title"], "확인하고 필요하면 원래 작업의 기한을 연장합니다. 그동안 지급은 계속 막혀 있습니다.")


FLAG_WORDS = {"관련자그룹": "관련자", "영업임원승인필요": "임원 결재", "권한미달승인": "과거 권한 미달",
              "채권협의필요": "채권 검토", "입금계좌공유정황": "입금 정황", "정보변경소명필요": "정보변경 소명",
              "장려금대상아님": "대상 아님"}


def flags(text: str) -> str:
    """판정 표시 코드를 짧은 말로 (원래 코드는 '연결 건 전체'에 그대로 둔다)."""
    parts = [f for f in (text or "").split(", ") if f]
    return " · ".join(FLAG_WORDS.get(f, f) for f in parts) or "정상"


def stat(label: str, num: str, sub: str = "", tone: str = "") -> str:
    return (f'<div class="w-stat"><div class="l">{esc(label)}</div><div class="n {tone}">{esc(num)}</div>'
            f'<div class="s">{esc(sub) or "&nbsp;"}</div></div>')


STATUS_COLOR = {"승인대기": "blu", "소명대기": "yel", "채권협의대기": "yel", "조건이행대기": "yel", "관련자검토중": "yel",
                "지급예정": "grn", "지급완료": "grn", "지급실패": "red", "반려": "red", "접수": "gry",
                "사후검토필요": "yel", "사후승인완료": "grn", "회수협의중": "yel", "회수협의완료": "gry"}

STATUS_WHY = {"승인대기": "결재를 기다리는 중입니다", "소명대기": "대리점 소명을 기다리는 중이라 지급이 막혀 있습니다",
              "채권협의대기": "채권 검토가 끝나야 지급예정이 됩니다 (상계 흐름, 12/07부터 생기지 않음)",
              "조건이행대기": "조건부 승인의 조건이 이행되어야 지급됩니다", "지급예정": "승인이 끝나 은행 이체를 기다립니다",
              "지급완료": "지급이 끝났습니다", "지급실패": "은행 이체가 실패해 다시 처리해야 합니다", "반려": "반려되어 지급하지 않습니다",
              "사후검토필요": "이미 지급됐지만 현재 기준으로 결재 권한이 맞지 않아 사후검토 중입니다",
              "사후승인완료": "영업임원이 사후 승인해 빠진 결재를 채웠습니다(적정성 판정은 아님)",
              "회수협의중": "영업임원 결정으로 이미 지급한 금액의 회수를 협의하는 중입니다",
              "회수협의완료": "회수 협의 결과가 기록됐습니다"}


def status_chip(status: str) -> str:
    return chip(plain(status), STATUS_COLOR.get(status, "gry"))


def page_head(crumb: str, title: str, right: str = "") -> str:
    """11/29 시연 영상 틀: 경로(작게) + 큰 제목 + 오른쪽 보조 (HTML 그대로)."""
    return ((f'<div class="v-crumb">{esc(crumb)}</div>' if crumb else "") + f'<div class="v-head"><div class="v-title">{esc(title)}</div>'
            f'<div class="v-right">{right}</div></div>')


def sec(title: str, note: str = "") -> str:
    """흰 카드 안 구역 제목 (파란 굵은 글씨 + 오른쪽 작은 설명)."""
    return f'<div class="v-sec"><b>{esc(title)}</b><span>{esc(note)}</span></div>'


def tiles(items: list, cols: int = 0) -> str:
    """요약 칸 [(이름, 큰 값, 설명, 색 'ok'/'bad'/'')]. 영상 04 '결재 요약' 칸 모양."""
    n = cols or len(items)
    out = "".join(f'<div class="w-tile"><div class="w-small">{esc(x[0])}</div>'
                  f'<div class="w-tnum" style="color:{ {"ok": "#16A34A", "bad": "#DC2626", "warn": "#C2410C", "blu": "#0F766E"}.get(x[3] if len(x) > 3 else "", "#0F172A")}">{esc(str(x[1]))}</div>'
                  f'<div class="w-small">{esc(str(x[2]))}</div></div>' for x in items)
    return f'<div class="w-tiles" style="grid-template-columns:repeat({n}, 1fr)">{out}</div>'


def card(title: str, note: str, body: str) -> str:
    """HTML만으로 된 흰 카드 (구역 제목 + 내용)."""
    return f'<div class="w-card">{sec(title, note)}{body}</div>'


def head(q: str, sub: str = "") -> str:
    """화면 맨 위 질문 한 문장 + 설명 (시안 원칙 2)."""
    return f'<div class="w-q">{esc(q)}</div>' + (f'<div class="w-sub">{esc(sub)}</div>' if sub else "")


# 11/29 AI 확인할 점 두 갈래 (화면 표시만. AI가 고르는 세부 종류·검사는 그대로)
# 채권 위험(파랑): 돈을 받을 수 있나 → 채권관리팀 / 지급 적정성 위험(자주): 지급해도 되는 상대·금액인가 → 영업지원팀·영업임원
RISK_GROUP = {"시점 위험": "채권 위험", "규모 위험": "채권 위험"}
RISK_STYLE = {"채권 위험": "color:#1D4ED8;background:#EEF4FF;border:1px solid #BFD3FB",
              "지급 적정성 위험": "color:#9D174D;background:#FDF2F8;border:1px solid #F4C2DC"}
RISK_SHORT = {"시점 위험": "지급일 연체", "규모 위험": "미회수 큼", "관계 위험": "관계 의심", "마스터 변경": "마스터 변경",
              "지난 회차 처리 결과": "지난 회차", "금액·매출 흐름": "금액 흐름", "기타": "기타"}


def risk_group(kind: str | None) -> str:
    return RISK_GROUP.get(kind or "", "지급 적정성 위험")


def risk_chip(kind: str | None, detail: bool = True) -> str:
    """큰 분류 색 칩 + 세부 종류(작게). 예: [채권 위험] 지급일 연체."""
    g = risk_group(kind)
    sub = f' <span class="w-small">{esc(RISK_SHORT.get(kind or "", kind or ""))}</span>' if detail and kind else ""
    return (f'<span class="w-chip" style="{RISK_STYLE[g]};font-weight:600">{g}</span>{sub}')


def _core(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text or "")


def same_fact(a: str, b: str) -> bool:
    """12/01 두 문장이 같은 사실인가 (AI 확인할 점이 부서 신호 문장을 그대로 옮긴 경우 한쪽만 보이려고).
    기호·띄어쓰기를 빼고 한쪽이 다른 쪽을 품거나 거의 같으면 같다고 본다."""
    import difflib
    x, y = _core(a), _core(b)
    if not x or not y:
        return False
    if (len(x) >= 12 and x in y) or (len(y) >= 12 and y in x):
        return True
    return difflib.SequenceMatcher(None, x, y).ratio() >= 0.8


def risk_chips(kinds: list, detail: bool = False) -> str:
    """12/01 위험이 둘 이상이면 큰 분류(채권 위험 · 지급 적정성 위험)마다 칩 하나씩."""
    seen, out = set(), []
    for k in kinds:
        g = risk_group(k)
        if g not in seen:
            seen.add(g)
            out.append(risk_chip(k, detail))
    return " ".join(out)


KIND_ICON = {  # 단색 선 아이콘 (근거 종류 표시용, 등급이 아님)
    "마스터 변경": '<svg viewBox="0 0 24 24"><path d="M4 7h13l-3-3M20 17H7l3 3"/></svg>',
    "지난 회차 처리 결과": '<svg viewBox="0 0 24 24"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9.5 10.5l5 5M14.5 10.5l-5 5"/></svg>',
    "금액·매출 흐름": '<svg viewBox="0 0 24 24"><path d="M4 19h16M6 15l4-4 3 3 5-6"/></svg>',
    "기타": '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/></svg>',
}
_EMPH = re.compile(r"(\d{4}-\d{2}(?:-\d{2})?|\d{4}년\s?\d{1,2}월(?:\s?\d{1,2}일)?|\d{1,2}월\s?\d{1,2}일|\d[\d,]*\s?원(?!본)|\d[\d,]*\s?만원)")


def emph(text: str) -> str:
    """사실 문장에서 날짜·금액만 굵게 (눈으로 빨리 찾게)."""
    return _EMPH.sub(lambda m: f"<b>{m.group(0)}</b>", esc(text))


LIMIT_WORDS = {1: "확인 표시까지", 2: "조건부 승인까지", 3: "건별 보류까지"}  # verify.LIMITS와 같게 (G46 처리 상한)


_DUP_PAREN = re.compile(r"([0-9A-Za-z가-힣]+)\s?\(\1\)")
_AGENCY = re.compile(r"(?<![A-Za-z0-9])D-\d{3}(?![0-9])")  # 대리점 번호 (앞뒤가 글자·숫자가 아닐 때)


_GRP_IN = re.compile(r"관련자 그룹 (G-\d+)(?![0-9])")
_GRP = re.compile(r"(?<![A-Za-z0-9])(G-\d+)(?![0-9])( 그룹)?")
_RB = re.compile(r"(?:장려금 번호 )?(?<![A-Za-z0-9=])(RB-\d{5})(?![0-9])")
_DP = re.compile(r"(?<![A-Za-z0-9=])DP-\d{5}(?![0-9])")
_WREF = re.compile(r"(?<![A-Za-z0-9=#_])((?:AP|IQ|CO|PR|CD|ES)-\d{4})(?![0-9])( (?:사후검토|소명|결재|승인|채권 협의|채권 검토))?")  # 링크 주소(work=AP-0002)는 그대로


def _wref(m) -> str:
    lab = WORKS.get(m.group(1))
    if not lab:
        return m.group(0)
    tail = m.group(2) or ""
    return lab if tail and tail.strip() in lab else lab + tail  # "PR-0001 사후검토" → 이름에 이미 '사후검토'가 있으면 한 번만


def named(text: str, names: dict | None) -> str:
    """화면 글 속 번호를 이름으로 바꿔 보여 준다 (11/24). AI 원문·저장값은 그대로(번호), 화면에서만.
    대리점 D-011 → 상호, 그룹 G-01 → 금강상사11 외 2곳 그룹, 장려금 RB- → 상호 월분(금액),
    입금 DP- → 날짜 금액, 작업 AP-·IQ- 등 → 짧은 작업 이름. 목록에 없는 번호는 그대로 둔다."""
    if not text:
        return ""
    if GROUPS:
        text = _GRP_IN.sub(lambda m: f"관련자 그룹({GROUPS[m.group(1)]})" if m.group(1) in GROUPS else m.group(0), text)
        text = _GRP.sub(lambda m: glabel(m.group(1)) if m.group(1) in GROUPS else m.group(0), text)
    if REBATES:
        text = _RB.sub(lambda m: REBATES.get(m.group(1), m.group(0)), text)
    if DEPOSITS:
        text = _DP.sub(lambda m: DEPOSITS.get(m.group(0), m.group(0)), text)
    if WORKS:
        text = _WREF.sub(_wref, text)
    if not names:
        return text
    text = _AGENCY.sub(lambda m: names.get(m.group(0), m.group(0)), text)
    return _DUP_PAREN.sub(r"\1", text)  # 12/01 '금강상사11(D-011)' → '금강상사11(금강상사11)'이 되면 이름 한 번만


def who(aid: str, names: dict | None) -> str:
    """대리점 번호 + 상호 (11/23: 확인할 점에서 어떤 거래처인지 보이게). 상호는 화면에만, AI에는 보내지 않음(G35)."""
    nm = (names or {}).get(aid)
    if not nm:
        return f'<b>{html.escape(aid)}</b>'
    return (f'<b>{html.escape(nm)}</b> <span style="font-size:0.75em;color:#9a9a95">'
            f'{html.escape(aid.replace("-", "‑"))}</span>')  # 번호는 작고 흐리게 (‑: 상호로 다시 바뀌지 않게)


def points_html(row, names: dict | None = None, final: dict | None = None, links: dict | None = None) -> str:
    """승인 건: AI가 찾은 확인할 점 상자. 참고 정보이며 결정을 막지 않는다. 없을 때도 AI가 본 범위를 밝힌다."""
    head = '<div class="w-pt"><b>AI가 찾은 확인할 점</b> <span class="w-small">참고용 · 결정은 담당자</span>'
    if row is None:
        return head + '<div class="w-small">아직 만들지 않았습니다.</div></div>'
    scope = f'<div class="w-small">AI가 본 범위: {esc(row["scope"])}</div>'
    cands = json.loads(row["facts_json"]).get("규칙 근처 후보", []) if row["facts_json"] else []
    cand_html = ("" if not cands else
                 '<div class="w-small" style="margin-top:4px"><b>규칙 근처 후보 (시스템 계산, AI 판단 전)</b></div><ul>'
                 + "".join(f'<li>{esc(c["유형"])} {who(c["대리점"], names)} — {esc(c["근거"])}</li>' for c in cands) + "</ul>")
    if row["status"] == "미연결":
        return head + '<div>AI 미연결 — Gemini 연결이 없어 확인할 점을 판단하지 않았습니다.</div>' + cand_html + scope + "</div>"
    if row["status"] == "실패":
        return (head + '<div>AI 호출 실패 — 이번에는 확인할 점을 판단하지 못했습니다. 결재는 그대로 진행할 수 있습니다.</div>'
                + cand_html + scope + "</div>")
    items = json.loads(row["findings_json"])
    dropped = json.loads(row["dropped_json"])
    # 11/23: 처리 상한 대신 AI 추천 처리(확인 표시 회색 / 건별 조건 노랑 / 건별 보류 빨강)를 항목마다 보여 준다
    rec = {i["agency"]: i for i in (final or {}).get("items", [])}
    if items:
        counts: dict[str, int] = {}
        for f in items:
            counts[risk_group(f.get("kind"))] = counts.get(risk_group(f.get("kind")), 0) + 1
        head = ('<div class="w-pt"><div class="hd"><b>AI가 찾은 확인할 점</b>'
                f'<span class="n">{len(items)}건</span>'
                + "".join(f'<span class="w-chip" style="{RISK_STYLE[k]}">{esc(k)} {n}</span>' for k, n in sorted(counts.items()))
                + '<span class="w-small">참고용 · 결정은 담당자</span></div>')
        # 11/24: 항목마다 한 줄(종류·대리점·AI 추천·핵심 한 문장)만 보이고, 근거·동일인 판단·확인 필요는 눌러서 펼친다.
        # 관련 결재 링크(🔗)는 처리가 엇갈리지 않게 접지 않는다.
        body = "".join(
            f'<div class="row"><div class="ic">{KIND_ICON.get(f.get("kind"), KIND_ICON["기타"])}</div><div style="flex:1">'
            f'<details><summary>'
            f'<div class="k">{risk_chip(f.get("kind", "기타"))}{who(f["agency"], names)} '
            + (chip("AI 추천: " + STAGE_WORDS[rec[f["agency"]]["stage"]] + (" — " + rec[f["agency"]]["condition"] if rec[f["agency"]].get("condition") else ""), STAGE_COLOR[rec[f["agency"]]["stage"]])
               if f["agency"] in rec else "")
            + f'</div><div class="p">{emph(named(f["point"], names))}<span class="more">근거 ▸</span></div></summary>'
            f'<div class="e">근거: {emph(named(f["evidence"], names))}</div>'
            + (f'<div class="e"><b>{esc(f["same_person"])}</b> — {emph(named(f.get("same_person_why", ""), names))}</div>'
               if f.get("same_person") else "")
            + f'<div class="e">확인 필요: {esc(re.sub(r"\s*필요\s*$", "", named(f.get("check", ""), names)))}</div>'
            + '</details>'
            + "".join(f'<div class="e">🔗 {x}</div>' for x in (links or {}).get(f["agency"], []))
            + '</div></div>' for f in items)
    else:  # 찾은 점이 없어도 머리 모양은 같게
        head = ('<div class="w-pt"><div class="hd"><b>AI가 찾은 확인할 점</b><span class="n">0건</span>'
                '<span class="w-small">참고용 · 결정은 담당자</span></div>')
        body = "<div>아래 범위에서 AI가 따로 짚을 점을 찾지 못했습니다(문제가 없다는 확인은 아닙니다).</div>"
    fin = ""
    if (final or {}).get("decision"):
        fin = (f'<div style="margin:0 0 10px;padding:6px 10px;background:#fff;border-left:4px solid #2f6fdf;border-radius:6px">'
               f'<b>AI 최종 추천: {esc(final["decision"])}</b> '
               f'<span class="w-small">규칙 추천 {esc(final.get("rule", ""))}이 바닥선 · 결정은 담당자</span>'
               + (f'<div class="w-small" style="margin-top:2px">{esc(named(final.get("why", ""), names))}</div>' if final.get("why") else "")
               + "</div>")
    adj = (final or {}).get("adjust") or []
    # 11/24: 본 범위·쓰지 않은 후보·모델·기록은 한 줄 접기로 (펼치면 AI가 고르지 않은 후보가 어느 대리점인지 보임 = 안전망)
    used = {f.get("agency") for f in items}
    left = [c for c in cands if c["대리점"] not in used]
    inner = (f'<div class="w-small">· 본 범위: {esc(row["scope"])}</div>'
             + (('<div class="w-small">· AI가 쓰지 않은 후보 (필요하면 담당자가 직접 보류·조건을 걸 수 있음)</div><ul class="w-small">'
                 + "".join(f'<li>{esc(c["유형"])} {who(c["대리점"], names)} — {esc(c["근거"])}</li>' for c in left) + "</ul>")
                if left else "")
             + (f'<div class="w-small">· 숫자·번호 대조에서 뺀 AI 항목 {len(dropped)}개</div>' if dropped else "")
             + ("".join(f'<div class="w-small">· 코드가 맞춘 것: {esc(a)}</div>' for a in adj))
             + f'<div class="w-small">· {esc(row["model"])} · 기록 {esc(row["finding_id"])}</div>')
    fold = (f'<details style="margin-top:6px"><summary class="w-small">AI가 본 범위'
            + (f' · 쓰지 않은 후보 {len(left)}건' if left else "") + f'</summary>{inner}</details>')
    return head.replace('<div class="w-pt">', '<div class="w-pt">' + fin, 1) + body + fold + "</div>"  # 최종 추천이 맨 위


RISK_RULE = {"시점 위험": "R7", "규모 위험": "R7", "관계 위험": "R1·R3", "마스터 변경": "R6·R9",
             "지난 회차 처리 결과": "R5", "금액·매출 흐름": "R4"}  # 12/01 AI 브리핑 줄 오른쪽 근거 규칙 (종류별)


def brief_html(rec: str, cond: str = "", points: list | None = None, folds: list | None = None,
               note: str = "추천만 · 결정은 사람", title: str = "AI 브리핑") -> str:
    """12/01 공통 'AI 브리핑' 카드: ① AI 추천 한 줄 + 조건(노란 칸) ② 확인할 점(줄마다 위험 칩 + 사실 + 규칙)
    ③ 접힌 줄(부서 신호·확인된 사실 등). points: [(종류, 사실 html, 오른쪽 글)], folds: [(제목, 안쪽 html)].
    이름은 모든 화면에서 'AI 브리핑'으로 통일(예전 'AI 확인할 점'·'AI 최종 추천'·'AI 채권 카드' 표제)."""
    out = (f'<div class="w-brief"><div class="w-dhd">{esc(title)} <span class="w-small" style="font-weight:400">{esc(note)}</span></div>'
           f'<div class="rec"><b>AI 추천 · {esc(rec or "-")}</b>' + (f'<div class="w-small">{cond}</div>' if cond else "") + '</div>')
    if points is not None:
        out += f'<div class="w-small" style="font-weight:600;margin-bottom:2px">확인할 점 {len(points)}건</div>'
        out += "".join(f'<div class="pt"><span>{risk_chip(k, False)}</span><div class="tx">{t}</div>'
                       f'<span class="rl">{esc(r)}</span></div>' for k, t, r in points) or \
            '<div class="w-small">AI가 따로 짚은 점 없음 (문제가 없다는 확인은 아님)</div>'
    out += "".join(f'<details><summary>{esc(h)} ▸</summary><div style="margin-top:4px">{b}</div></details>' for h, b in (folds or []))
    return out + "</div>"


def fact_kind(text: str) -> tuple[str, str]:
    """12/01 결재 사실 한 줄 → (위험 종류, 근거 규칙). 채권(연체·회수)은 채권 위험, 나머지는 지급 적정성 위험."""
    for keys, kind, rule in ((("연체", "채권", "회수"), "시점 위험", "R7"), (("1~5월", "전결", "사후검토"), "관계 위험", "C4"),
                             (("입금",), "관계 위험", "R3"), (("변경", "정정"), "마스터 변경", "R6·R9"),
                             (("합산", "200만원"), "관계 위험", "R4")):
        if any(k in text for k in keys):
            return kind, rule
    return "기타", ""


def finding_points(items: list, names: dict | None = None, facts: list | None = None) -> list:
    """결재 사실(facts: 사실 확인 문장) + AI 확인할 점(ai_finding) → brief_html의 points. 같은 사실은 한 번만."""
    out, seen = [], []
    for x in facts or []:
        k, r = fact_kind(x)
        seen.append(named(x, names))
        out.append((k, emph(named(x, names)), r))
    for f in items or []:
        t = named(f.get("point", ""), names)
        if any(same_fact(t, x) for x in seen):
            continue
        seen.append(t)
        out.append((f.get("kind"), f'{who(f["agency"], names)} {emph(t)}'
                    + (f'<div class="w-small">확인 필요: {esc(named(f.get("check", ""), names))}</div>' if f.get("check") else ""),
                    RISK_RULE.get(f.get("kind") or "", RISK_SHORT.get(f.get("kind") or "", ""))))
    return out


REC_WHY = {  # 추천 한 줄 이유 (규칙 결과별 고정 문장)
    "조건부승인": "정황은 소명 회신을 조건으로 확인합니다. 보류는 지급 회차를 놓칠 수 있어 권하지 않습니다.",
    "승인": "지급을 막는 규칙이 없습니다.",
}


def rule_situation(facts: dict) -> list[str]:
    """규칙 추천 상자의 '어떤 상황인가' (담당자용 짧은 말). 숫자는 결재 사실(facts)의 시스템 값."""
    flags = set(facts.get("flags") or [])
    out = []
    for g in facts.get("groups") or []:
        if g.get("required_approver") == "영업임원":
            out.append(f"관련자 그룹 {g['group_id']} 합산 {man(g['group_sum'])} (200만원 초과)")
    if facts.get("deposits"):
        out.append(f"다른 대리점 계좌로 입금한 정황 {len(facts['deposits'])}건")
    if "채권협의필요" in flags:
        ar = facts.get("ar") or {}
        out.append(f"장기 연체(90일 초과) 채권 {man(ar['over_amount'])}" if ar.get("over_amount") else "장기 연체(90일 초과) 채권 있음")
    dis = facts.get("disallowed") or []
    if dis:
        out.append(f"소명 불인정 {len(dis)}건 ({', '.join(x['rebate_id'] for x in dis)}) — 정보변경 건은 반려 또는 회사 직접 확인 조건부 승인만")
    elif "정보변경소명필요" in flags:
        out.append("대리점 정보 변경 후 소명 전")
    if any(g.get("gap_count") for g in facts.get("groups") or []):
        out.append("1~5월 같은 그룹 권한 미달 지급 (현재 마스터 기준, 승인 당시 관계는 확인 불가)")
    return out or ["규칙에 걸린 표시 없음"]


def rule_short(line: str) -> str:
    """규칙 상황 한 줄을 요약 줄용 짧은 말로 (11/24)."""
    m = re.match(r"관련자 그룹 \S+ 합산 (\S+)", line)
    if m:
        return f"관련자 합산 {m.group(1)}"
    for head, short in (("다른 대리점 계좌로 입금한 정황", "입금 정황"), ("장기 연체(90일 초과) 채권", "장기 연체"),
                        ("1~5월 같은 그룹 권한 미달", "1~5월 권한 미달 지급"), ("대리점 정보 변경 후 소명 전", "정보 변경 소명 전")):
        if line.startswith(head):
            return short + line[len(head):] if head.startswith(("다른", "장기")) else short
    m = re.match(r"소명 불인정 (\d+건)", line)
    return f"소명 불인정 {m.group(1)}" if m else line


def evidence_for(line: str) -> str:
    """규칙 상황 한 줄에 맞는 필요 증빙 (11/24). 소명 질문 유형(config.INQUIRY_QUESTIONS)의 증빙 목록과 같다."""
    from . import config
    typ = ("입금계좌" if line.startswith("다른 대리점 계좌로 입금") else
           "관계" if line.startswith("관련자 그룹") else
           "과거관계" if line.startswith("1~5월 같은 그룹") else
           "정보변경" if line.startswith("대리점 정보 변경") else None)
    return ", ".join(config.INQUIRY_QUESTIONS[typ][1]) if typ else ""


def rule_why(facts: dict, rec: str) -> str:
    if rec == "승인" and "채권협의필요" in set(facts.get("flags") or []):
        return "지급을 막는 규칙은 없고, 채권 협의가 끝나면 지급됩니다."
    return REC_WHY.get(rec, "규칙 결과를 따릅니다.")


# 직접 판단 사유(G32 위험 조건) → 규칙 추천 상자의 어느 줄인지
_RISK_KEY = {"과거 권한 미달 이력": "권한 미달", "입금계좌 정황": "입금한 정황", "소명 불인정 건": "소명 불인정"}


def risk_lines(facts: dict, risk: list[str]) -> list[str]:
    """규칙 추천 상자의 상황 줄 중 직접 판단 사유에 해당하는 줄 (그대로 인용하기 위해)."""
    lines = rule_situation(facts)
    out = []
    for r in risk:
        key = _RISK_KEY.get(r)
        out.append(next((x for x in lines if key and key in x), r))
    return out


# ---------------------------------------------------------------- AI 최종 추천 상자 (11/23, G46)
STAGE_WORDS = {1: "확인 표시", 2: "건별 조건", 3: "건별 보류"}
STAGE_COLOR = {1: "gry", 2: "yel", 3: "red"}


def final_html(fn: dict, model: str = "", names: dict | None = None) -> str:
    """AI가 규칙 결과·위험을 읽고 낸 최종 추천. 코드가 바닥선·처리 상한으로 맞춘 뒤의 값이며, 결정은 사람이 한다.
    11/24: 대리점별 처리는 아래 'AI가 찾은 확인할 점'에만 보이고, 여기서는 결정·이유·건별 처리 요약만."""
    counts: dict[int, int] = {}
    for i in fn.get("items", []):
        counts[i["stage"]] = counts.get(i["stage"], 0) + 1
    summary = (" ".join(chip(f"{STAGE_WORDS[k]} {n}곳", STAGE_COLOR[k]) for k, n in sorted(counts.items(), reverse=True))
               + '<span class="w-small"> → 아래 확인할 점에서 대리점별로 보기</span>') if counts else         '<span class="w-small">건별로 다르게 처리할 건 없음</span>'
    adj = (f'<details style="margin-top:4px"><summary class="w-small">코드가 맞춘 것 {len(fn["adjust"])}건</summary>'
           + "".join(f'<div class="w-small">· {esc(a)}</div>' for a in fn["adjust"]) + "</details>") if fn.get("adjust") else ""
    return (f'<div class="w-ai" style="border-left:4px solid #2f6fdf"><b>AI 최종 추천: {esc(fn["decision"])}</b> '
            f'<span class="w-small">규칙 추천 {esc(fn.get("rule", ""))}이 바닥선 · {esc(model)} · 결정은 담당자</span>'
            + (f'<div style="margin-top:4px">{esc(named(fn.get("why", ""), names))}</div>' if fn.get("why") else "")
            + f'<div style="margin-top:4px">건별 처리: {summary}</div>' + adj + "</div>")
