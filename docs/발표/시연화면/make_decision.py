"""시연 화면: 분기 2 다음 — 정상 19건 결재 (AI 추천이 미리 채워진 건별 결정 → 영업지원팀 확정).

숫자·대리점·AI 추천은 분기 2 화면(앱 AP-0001 결과)과 같다. python make_decision.py → 결재_정상19건.pptx
"""
from pathlib import Path

from _base import (AI_LVL, BLUE, C, CARD, GRAY, GREEN, INK, KIND, LINE, MID, NAVY, R, RED, TEAL, Screen)

sc = Screen()
sc.frame("결재·작업 › 정상 일괄 결재 › 결재", "정상 19건 결재", step=3)

# ---------------------------------------------------------------- 카드 1: 무엇을 결재하나
sc.card(212, 250, "결재 요약", "결재자 영업지원팀 · 기한 7/8 (수)")
for i, (h, v, sub) in enumerate([("결재 대상", "19건", "16,353,042원"),
                                  ("시스템 규칙 추천", "승인", "단독 · 200만원 이하 · 90일 이내"),
                                  ("AI 최종 추천", "건별 처리", "AI 확인할 점 5건 반영")]):
    x = 66 + i * 324
    sc.rect(x, 270, 308, 160, "FBFCFE", line=LINE, r=0.06)
    sc.txt(x + 20, 288, 270, 24, h, size=14, color=GRAY)
    sc.txt(x + 20, 316, 270, 50, v, size=32, bold=True, color=[INK, "4B5563", TEAL][i])
    sc.txt(x + 20, 378, 270, 40, sub, size=14, color=GRAY)

# ---------------------------------------------------------------- 카드 2: 건별 결정 (AI 추천을 미리 채움)
sc.card(486, 1020, "건별 결정", "AI 추천을 미리 채움 · 확정은 사람")
sc.rect(66, 548, 948, 44, "EEF1F6")
for x, w, t, al in [(80, 210, "대리점", None), (290, 110, "금액", R), (420, 200, "AI 추천", None), (620, 380, "결정 · 조건", None)]:
    sc.txt(x, 548, w, 44, t, size=15, bold=True, align=al or 0, anchor=MID) if al else sc.txt(x, 548, w, 44, t, size=15, bold=True, anchor=MID)
rows = [
    ("삼정상사31(D-031)", "803,242", "시점 위험", "건별 조건", "조건부 승인", "조건: 회수 계획 확인 (채권관리팀 · 7/8까지)", None),
    ("대성상사48(D-048)", "1,181,298", "시점 위험", "건별 조건", "조건부 승인", "조건: 회수 계획 확인 (채권관리팀 · 7/8까지)", None),
    ("한라인상사17(D-017)", "771,254", "시점 위험", "건별 보류", "건별 보류", "사유: 연체 113일 + 5월 반려 → 반려 사유 소명 요청", None),
    ("금강상사41(D-041)", "902,052", "관계 위험", "확인 표시", "승인", "D-034와 대표자 정보 확인함", True),
    ("동양상사22(D-022)", "922,015", "규모 위험", "확인 표시", "승인", "회수율 60% · 채권 현황 확인함", True),
]
DEC = {"조건부 승인": ("FFF4E5", "C2410C"), "건별 보류": ("FDECEC", "B91C1C"), "승인": ("EAF6EE", GREEN)}
for i, (ag, amt, kind, lvl, dec, note, chk) in enumerate(rows):
    y = 592 + i * 150
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.txt(80, y, 210, 150, [(ag.split("(")[0], {}), ("  " + ag.split("(")[1].rstrip(")"), {"size": 12, "color": GRAY})], size=16, anchor=MID)
    sc.txt(290, y, 110, 150, amt, size=16, align=R, anchor=MID)
    kf, kc = KIND[kind]
    sc.pill(420, y + 40, 96, 28, kind, kf, kc, size=13)
    lc = AI_LVL[lvl]
    sc.pill(420, y + 80, 112, 32, "● " + lvl, "FFFFFF", lc, size=13, line=lc)
    df, dc = DEC[dec]
    box = sc.rect(620, y + 34, 220, 44, df, line=dc, r=0.15)
    sc.txt(0, 0, 0, 0, [[(dec, {"bold": True, "color": dc}), ("   ▾", {"color": dc})]], size=16, align=C, anchor=MID, shp=box)
    sc.pill(852, y + 40, 150, 32, "AI 추천과 같음", "F1F5F9", GRAY, size=12, bold=False)
    if chk:
        sc.rect(620, y + 94, 22, 22, BLUE, r=0.2)
        sc.txt(620, y + 94, 22, 22, "✓", size=14, color="FFFFFF", bold=True, align=C, anchor=MID)
        sc.txt(652, y + 90, 360, 30, note, size=14, color=INK, anchor=MID)
    else:
        sc.txt(620, y + 90, 390, 30, note, size=14, color=GRAY, anchor=MID)
sc.rect(66, 1342, 948, 1, LINE)
sc.rect(66, 1358, 948, 76, "F6FBF7", line="CDE9D5", r=0.12)
sc.txt(86, 1358, 300, 76, [[("나머지 14곳", {"bold": True})], [("확인할 점 없음", {"color": GRAY, "size": 13})]], size=16, anchor=MID)
sc.txt(290, 1358, 110, 76, "11,773,181", size=16, align=R, anchor=MID)
box = sc.rect(620, 1374, 220, 44, "EAF6EE", line=GREEN, r=0.15)
sc.txt(0, 0, 0, 0, [[("승인 (묶음)", {"bold": True, "color": GREEN}), ("   ▾", {"color": GREEN})]], size=16, align=C, anchor=MID, shp=box)
sc.txt(420, 1358, 190, 76, "한 번에 승인", size=14, color=GRAY, anchor=MID)
sc.txt(80, 1450, 940, 40, [[("AI 추천과 다르게 고르면 사유를 남겨야 제출됩니다 · AI 처리는 건별 보류까지, 전체 지급 중단 불가 (M7)",
                              {"color": GRAY})]], size=13, anchor=MID)

# ---------------------------------------------------------------- 카드 3: 결정 확인 · 제출
sc.card(1530, 250, "결정 확인")
for i, (h, n, amt, col) in enumerate([("승인", "18건", "15,581,788원 · 조건부 2건 포함", GREEN),
                                       ("건별 보류", "1건", "771,254원 · 소명 요청으로", RED)]):
    x = 66 + i * 300
    sc.txt(x, 1598, 280, 24, h, size=14, color=GRAY)
    sc.txt(x, 1624, 280, 50, n, size=32, bold=True, color=col)
    sc.txt(x, 1678, 290, 24, amt, size=14, color=GRAY)
sc.txt(66, 1716, 560, 50, "보류 1건만 멈추고 나머지 18건은 지급예정으로 진행", size=15, color=INK, anchor=MID)
sc.pill(686, 1612, 120, 52, "반려", CARD, RED, size=17, line="F3B4B4")
sc.pill(820, 1612, 194, 52, "결정 제출 →", BLUE, "FFFFFF", size=17)
sc.txt(686, 1680, 328, 60, "제출하면 결정자·시각·AI 추천과 다른 점이 이력에 남음 (M4)", size=13, color=GRAY)

sc.save(Path(__file__).with_name("결재_정상19건.pptx"))
