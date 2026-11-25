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
sc.card(320, 300, "상태")
sc.pill(846, 334, 168, 36, "업무 요약으로 →", BLUE, "FFFFFF", size=15)
cols = [(GREEN, "지급예정", "16건", "13,597,248원", "8/4 이체 회차로 (회계팀)"),
        (ORANGE, "조건 확인 대기", "3건", "2,755,794원", "조건 이행 확인 뒤 지급예정")]
for i, (col, h, n, amt, cap) in enumerate(cols):
    x = 66 + i * 486
    sc.rect(x, 378, 462, 210, "FBFCFE", line=LINE, r=0.06)
    sc.rect(x, 378, 462, 6, col)
    sc.txt(x + 20, 400, 270, 24, h, size=15, color=col, bold=True)
    sc.txt(x + 20, 430, 270, 56, n, size=40, bold=True, color=col)
    sc.txt(x + 20, 494, 270, 24, amt, size=15, color=INK)
    sc.txt(x + 20, 530, 280, 40, cap, size=14, color=GRAY)

# ---------------------------------------------------------------- 카드 2: 다른 부서로 넘어간 업무
sc.card(644, 430, "새로 생긴 업무", "자동으로 담당 부서에 배정 · 기한이 지나면 상위자에게")
tasks = [("채권 협의", "F3EEFC", "6D4BB0", "조건 확인 · 회수 계획",
          [("삼정상사31", "D-031"), ("대성상사48", "D-048"), ("한라인상사17", "D-017")], "채권관리팀", "7/8 (수)",
          "한라인상사17은 5월 반려 사유도 확인 · 이행되면 → 지급예정"),
         ("결재", "EEF2FF", BLUE, "정상 일괄 결재 (이번 건)",
          [("19건", "")], "영업지원팀", "완료", "결정 19건 승인 (조건부 3건) 기록")]
sc.rect(66, 702, 948, 40, "EEF1F6")
for x, w, t in [(80, 120, "메뉴"), (210, 330, "업무 · 대상"), (560, 230, "담당"), (800, 100, "기한")]:
    sc.txt(x, 702, w, 40, t, size=14, bold=True, anchor=MID)
for i, (menu, mf, mc, what, ags, who, due, nxt) in enumerate(tasks):
    y = 742 + i * 150
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.pill(80, y + 22, 104, 32, menu, mf, mc, size=14)
    sc.txt(210, y + 18, 340, 30, what, size=16, bold=True, anchor=MID)
    runs = []
    for j, (nm, code) in enumerate(ags):
        runs += [((" · " if j else "") + nm, {}), (("  " + code) if code else "", {"size": 12, "color": GRAY})]
    sc.txt(210, y + 50, 340, 50, runs, size=14)
    sc.txt(210, y + 106, 560, 26, nxt, size=13, color=GRAY, anchor=MID)
    sc.txt(560, y + 18, 230, 60, who, size=14, anchor=MID)
    done = due == "완료"
    sc.pill(800, y + 26, 92, 30, due, "EAF6EE" if done else "FFFFFF", GREEN if done else INK, size=13,
            bold=done, line=None if done else LINE)
    if not done:
        sc.txt(904, y + 18, 100, 50, "알림 보냄", size=13, color=TEAL, anchor=MID)
sc.txt(80, 1034, 940, 30, "멈춘 건 없음 · 조건부 3건은 기한 안에 이행되지 않으면 상위자에게", size=13, color=GRAY, anchor=MID)

# ---------------------------------------------------------------- 이력 (접힘)
sc.rect(38, 1098, 1004, 76, CARD, line=LINE, r=0.15, name="이력 (접힘)")
sc.txt(66, 1098, 200, 76, "이력", size=19, bold=True, color=NAVY, anchor=MID)
sc.txt(150, 1098, 600, 76, "4건 · 규칙 판정 → AI 확인 → 영업지원팀 결정 → 상태 변경", size=14, color=GRAY, anchor=MID)
sc.txt(930, 1098, 84, 76, "펼치기 ▸", size=14, color=BLUE, align=R, anchor=MID)

# ---------------------------------------------------------------- 아래 띠
sc.rect(38, 1198, 1004, 76, CARD, line=LINE, r=0.15)
sc.txt(66, 1198, 940, 76, [[("다음 ", {"bold": True, "color": NAVY}), ("8/4 이체 회차 · 회계팀이 이체 결과를 넣으면 지급완료", {"color": INK})]],
       size=15, anchor=MID)

sc.save(Path(__file__).with_name("결재_제출완료.pptx"))
