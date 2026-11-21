"""화면 문구·표시 도우미 (화면개선시안_20261121 반영, 11/21).

판단은 하지 않는다. 작업 상태를 사람이 읽는 문장(할 일, 질문, 결정 결과)과 색으로 바꿀 뿐이다.
색은 4가지 의미로만 쓴다: 빨강 위험 · 노랑 확인 필요·임박 · 초록 정상·추천 · 파랑 일반 기한.
"""
from __future__ import annotations

import html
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
</style>
"""

GREEN = {"승인", "인정", "이행", "상계후지급", "그대로지급", "확인", "관계해소확인", "상신"}
YELLOW = {"조건부승인", "추가자료요청", "관계해소상신"}
RED = {"반려", "불인정", "미이행", "보류", "관계해소불인정"}


def esc(t) -> str:
    return html.escape(str(t))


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


def due_chip(due: str | None, today: date, is_open: bool = True) -> str:
    if not due or not is_open:
        return chip("닫힘" if not is_open else "기한 없음", "gry")
    d = (date.fromisoformat(due) - today).days
    if d < 0:
        return chip(f"기한 D+{-d} 경과", "red")
    label = "기한 D-day" if d == 0 else f"기한 D-{d}"
    return chip(label, "yel" if d <= 2 else "blu")


def detail(w) -> dict:
    return json.loads(w["detail"])


def headline(w) -> str:
    """할 일 카드 제목: 무엇이 왔나."""
    d = detail(w)
    kind = WorkKind(w["kind"])
    if kind == WorkKind.소명요청 and d.get("replies"):
        if d.get("group"):
            return f"{d['group']} 그룹 합본 소명 회신 왔음 ({d.get('agency', '')} {d.get('type', '')} 외)"
        return f"{d.get('agency', '')} {d.get('type', '')} 소명 회신 왔음"
    return w["title"]


def todo(w) -> str:
    """할 일 카드 둘째 줄: 무엇을 해야 하나."""
    d = detail(w)
    kind = WorkKind(w["kind"])
    if kind == WorkKind.승인:
        if d.get("단계") == "상신":
            return "검토 후 영업임원에게 상신"
        return "묶음 승인" if "정상 일괄" in w["title"] else "승인 결정"
    if kind == WorkKind.소명요청:
        return "인정할지 결정" if d.get("replies") else "회신 기다림 · 기한 관리"
    if kind == WorkKind.채권협의:
        return "상계 후 지급할지 결정"
    if kind == WorkKind.조건이행:
        return "조건 이행 확인"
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
        if d.get("단계") == "상신":
            return (f"{n}건 {man(amt)}을 영업임원에게 상신할까요?",
                    "그룹 월 합산이 200만원을 넘어 영업지원팀은 승인할 수 없습니다. 상신하면 같은 결재가 영업임원에게 넘어가고, "
                    "보류로 고른 건은 소명 요청이 생깁니다. (원본: 영업지원팀 승인 프로세스 경유, 초과 시 영업임원 승인)")
        return (f"{n}건 {man(amt)}을 승인할까요?",
                "승인하면 남은 작업(채권 협의·소명)이 없는 건부터 지급예정이 됩니다. 보류로 고른 건은 소명 요청이 생기고, "
                "조건부 승인이면 조건 이행 확인 작업이 생깁니다.")
    if kind == WorkKind.소명요청:
        who, typ = d.get("agency", ""), d.get("type", "")
        if d.get("group"):
            who, typ = f"{d['group']} 그룹({', '.join(d.get('members', []))})", "합본 소명"
        if not d.get("replies"):
            return (f"{who}에 보낸 {typ} 소명 요청 — 회신을 기다리는 중입니다",
                    "회신은 ③ 사건 입력 → 소명 회신 접수에서 받습니다. 기한까지 회신이 없으면 기한경과로 상위자에게 올라가고, "
                    "그동안 지급은 막혀 있습니다.")
        if d.get("correction_events"):
            return (f"{who}의 {typ} 회신을 인정할까요?",
                    "인정하면 보류가 풀리고 다시 결재로 갑니다. 관련자 합산은 그대로 유지됩니다(R9). "
                    "관계가 끊겼다는 주장이면 '관계 해소 상신'으로 영업임원 확인을 받습니다.")
        return (f"{who}의 {typ} 회신을 인정할까요?",
                "추가자료 요청은 새 기한으로 소명을 다시 요청합니다. 인정·불인정에는 사유가 필요합니다.")
    if kind == WorkKind.채권협의:
        return ("90일 초과 연체 대리점의 장려금을 상계 후 지급할까요?",
                "상계 후 지급이면 대리점별 계산대로 연체 채권과 상계합니다. 보류로 고른 건은 재협의 작업이 생깁니다. "
                "협의가 끝나야 지급예정이 됩니다.")
    if kind == WorkKind.조건이행:
        return (f"조건 '{w['condition'] or ''}'이(가) 이행됐나요?",
                "이행이면 조건이 풀립니다. 미이행에는 사유가 필요합니다.")
    if kind == WorkKind.사후검토:
        return ("이미 지급한 건의 판정이 바뀌었습니다. 확인했나요?", "확인하면 작업이 닫힙니다. 회수 등 후속 조치는 사유에 적습니다.")
    if d.get("type") == "관계해소":
        return (f"{d.get('agency', '')}의 관계 해소를 인정할까요?",
                "관계 해소 확인이면 그룹에서 빠지고 다시 판정합니다. 불인정이면 합산이 유지됩니다.")
    return (w["title"], "확인하고 필요하면 원래 작업의 기한을 연장합니다. 그동안 지급은 계속 막혀 있습니다.")


FLAG_WORDS = {"관련자그룹": "관련자", "영업임원승인필요": "임원 결재", "권한미달승인": "과거 권한 미달",
              "채권협의필요": "채권 협의", "입금계좌공유정황": "입금 정황", "정보변경소명필요": "정보변경 소명",
              "장려금대상아님": "대상 아님"}


def flags(text: str) -> str:
    """판정 표시 코드를 짧은 말로 (원래 코드는 '연결 건 전체'에 그대로 둔다)."""
    parts = [f for f in (text or "").split(", ") if f]
    return " · ".join(FLAG_WORDS.get(f, f) for f in parts) or "정상"


def stat(label: str, num: str, sub: str = "", tone: str = "") -> str:
    return (f'<div class="w-stat"><div class="l">{esc(label)}</div><div class="n {tone}">{esc(num)}</div>'
            f'<div class="s">{esc(sub) or "&nbsp;"}</div></div>')


STATUS_COLOR = {"승인대기": "blu", "소명대기": "yel", "채권협의대기": "yel", "조건이행대기": "yel", "관련자검토중": "yel",
                "지급예정": "grn", "지급완료": "grn", "지급실패": "red", "반려": "red", "접수": "gry"}

STATUS_WHY = {"승인대기": "결재를 기다리는 중입니다", "소명대기": "대리점 소명을 기다리는 중이라 지급이 막혀 있습니다",
              "채권협의대기": "90일 초과 연체 채권 협의가 끝나야 지급예정이 됩니다",
              "조건이행대기": "조건부 승인의 조건이 이행되어야 지급됩니다", "지급예정": "승인이 끝나 은행 이체를 기다립니다",
              "지급완료": "지급이 끝났습니다", "지급실패": "은행 이체가 실패해 다시 처리해야 합니다", "반려": "반려되어 지급하지 않습니다"}


def status_chip(status: str) -> str:
    return chip(status, STATUS_COLOR.get(status, "gry"))


def head(q: str, sub: str = "") -> str:
    """화면 맨 위 질문 한 문장 + 설명 (시안 원칙 2)."""
    return f'<div class="w-q">{esc(q)}</div>' + (f'<div class="w-sub">{esc(sub)}</div>' if sub else "")
