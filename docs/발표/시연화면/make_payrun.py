"""시연 화면 ⑦: 8월 4일 회차 이체 완료 (회계팀). 정상 19건 지급완료, G-01 3곳은 소명 중이라 이번 회차 제외."""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

ORG, MAG = "C2410C", "9D174D"
sc = Screen()
sc.frame("업무 요약 › 8월 4일 지급 회차", "8월 4일 회차 이체 결과", menu="업무 요약", date="08-04 (화)", role="회계팀")
sc.banner(212, "8월 4일 회차 이체 완료 · 19건 16,353,042원", "08-04 14:20 · 은행 회신 · 회계팀 입력", "2026-06 귀속", tone="info")

sc.card(320, 250, "지급 회차 요약")
for i, (lb, n, amt, col) in enumerate([("결재 승인", "19건", "16,353,042원", INK), ("지급완료", "19건", "16,353,042원", BLUE),
                                       ("지급실패", "0건", "—", "9CA3AF"), ("회차 제외", "3곳", "3,888,097원 · G-01", MAG)]):
    sc.tile(66 + i * 240, 378, 228, 160, col, lb, n, cap=amt, top=False, num_size=32)

sc.card(594, 270, "진행 단계")
sc.pill(846, 608, 168, 36, "업무 요약으로 →", BLUE, "FFFFFF", size=15)
steps = [("결재 승인", "07-01", "영업지원팀"), ("조건 이행", "07-08 · 3건", "채권관리팀"), ("지급예정", "07-08", "시스템"),
         ("이체 실행", "08-04", "회계팀"), ("지급완료", "08-04", "은행 회신")]
sc.rect(130, 683, 820, 3, "93C5FD")
for i, (h, d, who) in enumerate(steps):
    cx = 130 + i * 205
    sc.circle(cx - 22, 662, 44, NAVY if i == 4 else BLUE, "✓", size=18)
    sc.txt(cx - 90, 716, 180, 28, h, size=16, bold=True, color=NAVY, align=C, anchor=MID)
    sc.txt(cx - 90, 744, 180, 22, d, size=13, color=GRAY, align=C, anchor=MID)
    sc.pill(cx - 52, 772, 104, 26, who, "EEF2FF", NAVY, size=12)

sc.card(888, 640, "이체 목록", "19건")
sc.head(946, [(80, 220, "대리점"), (300, 110, "금액"), (440, 220, "결재 조건"), (680, 180, "정산계좌"), (880, 120, "상태")])
rows = [("삼정상사31", "D-031", "803,242", "조건 이행 07-08", ORG), ("대성상사48", "D-048", "1,181,298", "조건 이행 07-08", ORG),
        ("한라인상사17", "D-017", "771,254", "조건 이행 07-08", ORG), ("금강상사41", "D-041", "902,052", "확인 표시 완료", INK),
        ("동양상사22", "D-022", "922,015", "확인 표시 완료", INK), ("태평상사43", "D-043", "1,263,558", "묶음 승인", GRAY),
        ("미래상사13", "D-013", "1,162,812", "묶음 승인", GRAY), ("태평상사33", "D-033", "1,062,341", "묶음 승인", GRAY)]
for i, (nm, code, amt, cond, col) in enumerate(rows):
    y = 986 + i * 58
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.ag(80, y, 220, 58, nm, code, size=15)
    sc.txt(300, y, 110, 58, amt, size=15, align=R, anchor=MID)
    if col == GRAY:
        sc.txt(440, y, 220, 58, cond, size=14, color=GRAY, anchor=MID)
    else:
        sc.pill(440, y + 14, 150, 30, cond, "FFF4E5" if col == ORG else "F1F5F9", col, size=12, line=None)
    sc.txt(680, y, 180, 58, [("✓ ", {"color": GREEN}), ("등록 계좌", {})], size=14, anchor=MID)
    sc.pill(880, y + 15, 100, 28, "지급완료", "EAF6EE", GREEN, size=12)
sc.txt(80, 1450, 300, 40, "… 외 11건", size=14, color=GRAY, anchor=MID)

sc.card(1552, 220, "이번 회차 제외")
sc.rect(66, 1610, 948, 132, "FBFCFE", line=LINE, r=0.08)
sc.pill(86, 1632, 90, 30, "관련자", "FCE7F3", MAG, size=13)
sc.txt(190, 1624, 800, 44, [("G-01 관련자 그룹 3곳 · 3,888,097원", {"bold": True})], size=17, anchor=MID)
sc.txt(86, 1676, 920, 56, "대륙상사37 추가자료 미회신 · 7/31 마감까지 합본 소명이 끝나지 않음 → 9월 회차로 이월 (지급 보류 유지)",
       size=14, color=GRAY)

sc.save(Path(__file__).with_name("지급회차_0804.pptx"))
