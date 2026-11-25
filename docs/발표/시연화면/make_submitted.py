"""시연 화면: 정상 19건 결재 → 결정 제출 뒤 (상태 변화 · 다른 부서로 넘어간 업무 · 이력).

앱 흐름: 승인 → 지급예정 / 조건부 승인 → 채권관리팀 조건 확인 작업 → 이행 후 지급예정 / 건별 보류 → 소명 요청(기한 지나면 상위자).
python make_submitted.py → 결재_제출완료.pptx
"""
from pathlib import Path

from _base import (BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen)

ORANGE = "C2410C"
sc = Screen()
sc.frame("결재 › 정상 일괄 결재 › 제출 완료", "정상 19건 결재 완료", step=4)

# ---------------------------------------------------------------- 제출 알림 띠
sc.rect(38, 212, 1004, 84, "EAF6EE", line="BFE3CA", r=0.15)
sc.circle(64, 234, 40, GREEN, "✓", size=18)
sc.txt(122, 212, 640, 84, [[("결정을 제출했습니다", {"bold": True, "size": 19, "color": "166534"})],
                           [("07-01 10:12 · 영업지원팀 · AI 추천과 같음 19건 / 19건", {"color": GRAY})]], size=14, anchor=MID)
sc.txt(760, 212, 260, 84, "결정 바꾸기는 이력에 남음", size=13, color=GRAY, align=R, anchor=MID)

# ---------------------------------------------------------------- 카드 1: 19건이 어디로 갔나
sc.card(320, 300, "19건의 상태", "미지급 19건 → 세 갈래")
cols = [(GREEN, "지급예정", "16건", "13,597,248원", "8/4 이체 회차로 (회계팀)"),
        (ORANGE, "조건 확인 대기", "2건", "1,984,540원", "회수 계획 확인 뒤 지급예정"),
        (RED, "건별 보류", "1건", "771,254원", "소명 회신·확인 뒤 다시 결정")]
for i, (col, h, n, amt, cap) in enumerate(cols):
    x = 66 + i * 324
    sc.rect(x, 378, 308, 210, "FBFCFE", line=LINE, r=0.06)
    sc.rect(x, 378, 308, 6, col)
    sc.txt(x + 20, 400, 270, 24, h, size=15, color=col, bold=True)
    sc.txt(x + 20, 430, 270, 56, n, size=40, bold=True, color=col)
    sc.txt(x + 20, 494, 270, 24, amt, size=15, color=INK)
    sc.txt(x + 20, 530, 280, 40, cap, size=14, color=GRAY)

# ---------------------------------------------------------------- 카드 2: 다른 부서로 넘어간 업무
sc.card(644, 520, "새로 생긴 업무", "자동으로 담당 부서에 배정 · 기한이 지나면 상위자에게")
tasks = [("채권 협의", "F3EEFC", "6D4BB0", "조건 확인 · 회수 계획",
          [("삼정상사31", "D-031"), ("대성상사48", "D-048")], "채권관리팀", "7/8 (수)", "이행 확인되면 → 지급예정"),
         ("소명", "FFF1E6", ORANGE, "반려 사유 소명 요청",
          [("한라인상사17", "D-017")], "대리점 회신 → 영업지원팀 확인", "7/8 (수)", "질문: 5월 반려 사유 · 연체 113일 회수 계획"),
         ("결재", "EEF2FF", BLUE, "정상 일괄 결재 (이번 건)",
          [("19건", "")], "영업지원팀", "완료", "결정 18건 승인 · 1건 보류 기록")]
sc.rect(66, 702, 948, 40, "EEF1F6")
for x, w, t in [(80, 120, "메뉴"), (210, 330, "업무 · 대상"), (560, 230, "담당"), (800, 100, "기한")]:
    sc.txt(x, 702, w, 40, t, size=14, bold=True, anchor=MID)
for i, (menu, mf, mc, what, ags, who, due, nxt) in enumerate(tasks):
    y = 742 + i * 120
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.pill(80, y + 22, 104, 32, menu, mf, mc, size=14)
    sc.txt(210, y + 18, 340, 30, what, size=16, bold=True, anchor=MID)
    runs = []
    for j, (nm, code) in enumerate(ags):
        runs += [((" · " if j else "") + nm, {}), (("  " + code) if code else "", {"size": 12, "color": GRAY})]
    sc.txt(210, y + 52, 340, 26, runs, size=14, anchor=MID)
    sc.txt(210, y + 80, 560, 26, nxt, size=13, color=GRAY, anchor=MID)
    sc.txt(560, y + 18, 230, 60, who, size=14, anchor=MID)
    done = due == "완료"
    sc.pill(800, y + 26, 92, 30, due, "EAF6EE" if done else "FFFFFF", GREEN if done else INK, size=13,
            bold=done, line=None if done else LINE)
    if not done:
        sc.txt(904, y + 18, 100, 50, "알림 보냄", size=13, color=TEAL, anchor=MID)
sc.txt(80, 1112, 940, 30, "보류는 한라인상사17 한 건만 · 나머지 18건은 멈추지 않음 (M7)", size=13, color=GRAY, anchor=MID)

# ---------------------------------------------------------------- 카드 3: 이력
sc.card(1188, 430, "이력에 남은 것", "누가 · 언제 · 무엇을")
logs = [("07-01 09:02", "시스템", "4B5563", "규칙 판정 40건 → 정상 19건 일괄 결재 생성"),
        ("07-01 09:05", "AI", TEAL, "확인할 점 5건 · 추천 미리 채움 · 숫자 코드 재확인 ✓"),
        ("07-01 10:12", "영업지원팀", BLUE, "결정 제출: 승인 16 · 조건부 2 · 건별 보류 1 · 확인 체크 2건"),
        ("07-01 10:12", "시스템", "4B5563", "상태 변경 · 채권 협의 1건 · 소명 요청 1건 생성")]
for i, (tm, who, col, what) in enumerate(logs):
    y = 1250 + i * 86
    sc.rect(96, y + 14, 14, 14, col, shape=__import__("pptx.enum.shapes", fromlist=["MSO_SHAPE"]).MSO_SHAPE.OVAL)
    if i < len(logs) - 1:
        sc.rect(102, y + 30, 2, 70, LINE)
    sc.txt(128, y + 4, 140, 30, tm, size=14, color=GRAY, anchor=MID)
    sc.pill(270, y + 4, 110, 30, who, "FFFFFF", col, size=13, line=col)
    sc.txt(396, y + 4, 620, 30, what, size=15, anchor=MID)
sc.txt(128, 1582, 880, 24, "AI는 추천만 · 결정은 권한 있는 사람 (M4) · 모든 판정·추천·결정 기록", size=13, color=GRAY)

# ---------------------------------------------------------------- 아래 띠
sc.rect(38, 1642, 1004, 88, CARD, line=LINE, r=0.12)
sc.txt(66, 1642, 640, 88, [[("다음 ", {"bold": True, "color": NAVY}), ("8/4 이체 회차 · 회계팀이 이체 결과를 넣으면 지급완료", {"color": INK})]],
       size=15, anchor=MID)
sc.pill(826, 1662, 190, 48, "업무 요약으로 →", BLUE, "FFFFFF", size=16)

sc.save(Path(__file__).with_name("결재_제출완료.pptx"))
