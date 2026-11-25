"""시연 화면 ①: 영업임원 G-01 결재 — AI 최종 추천(조건부 승인)과 다르게 성일상사24만 건별 보류 + 사유."""
from pathlib import Path

from _base import C, BLUE, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

MAG, ORG = "9D174D", "C2410C"
sc = Screen()
sc.frame("결재 › G-01 관련자 그룹 결재", "관련자 그룹 6월 결재 · 3곳", step=3, date="07-02 (목)", role="영업임원")

# 결재 요약
sc.card(212, 250, "결재 요약", "상신 영업지원팀 07-01 · 기한 07-03")
sc.tile(66, 270, 308, 160, MAG, "그룹 합산 / 전결 한도 200만원", "3,888,097원", cap="한도의 194% → 영업임원 결재", top=False, num_size=28)
sc.tile(390, 270, 308, 160, NAVY, "결재자", "영업임원", cap="영업지원팀 전결 → 권한 상향 (M2·M3)", top=False, num_size=28)
sc.rect(714, 270, 300, 160, "ECFDF8", line="9ED9CB", r=0.06)
sc.txt(734, 290, 270, 24, "AI 최종 추천", size=14, color=TEAL)
sc.txt(734, 318, 270, 46, "조건부 승인", size=30, bold=True, color=TEAL)
sc.txt(734, 374, 270, 40, "조건: 합본 소명 회신 제출", size=14, color=GRAY)

# 상신 의견
sc.card(486, 190, "상신 의견", "영업지원팀 · AI 초안 확인 후 상신")
sc.rect(66, 544, 948, 110, "F7F9FC", line=LINE, r=0.08)
sc.txt(88, 556, 904, 90, "대표자·주소·정산계좌를 공유하는 관련자 그룹으로 6월 합산이 전결 한도를 넘었습니다. "
       "다른 대리점 계좌 입금 2건은 정황이므로 합본 소명 회신 제출을 조건으로 조건부 승인을 권합니다.", size=15, color=INK, anchor=MID)

# 건별 결정
sc.card(700, 640, "건별 결정", "AI 추천을 미리 채움 · 확정은 영업임원")
sc.head(758, [(80, 210, "대리점"), (300, 100, "금액"), (420, 180, "AI 추천"), (620, 380, "결정")])
rows = [("금강상사11", "D-011", "1,373,515", "조건부 승인", True, "조건: 합본 소명 회신 제출"),
        ("대륙상사37", "D-037", "1,325,536", "조건부 승인", True, "조건: 합본 소명 회신 제출"),
        ("성일상사24", "D-024", "1,189,046", "건별 보류", False, "")]
for i, (nm, code, amt, dec, same, note) in enumerate(rows):
    y = 798 + i * 150
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.ag(80, y, 210, 110, nm, code)
    sc.txt(290, y, 110, 110, amt, size=16, align=R, anchor=MID)
    sc.pill(420, y + 38, 130, 32, "● 조건부 승인", "FFFFFF", ORG, size=13, line=ORG)
    dc, df = (ORG, "FFF4E5") if same else (RED, "FDECEC")
    b = sc.rect(620, y + 32, 220, 44, df, line=dc, r=0.15)
    sc.txt(0, 0, 0, 0, [[(dec, {"bold": True, "color": dc}), ("   ▾", {"color": dc})]], size=16, align=C, anchor=MID, shp=b)
    sc.pill(852, y + 38, 150, 32, "AI 추천과 같음" if same else "AI 추천과 다름", "F1F5F9" if same else "FDECEC",
            GRAY if same else RED, size=12, bold=not same)
    if same:
        sc.txt(620, y + 88, 390, 28, note, size=14, color=GRAY, anchor=MID)
sc.rect(620, 1186, 394, 62, "FFFFFF", line=RED, r=0.12)
sc.txt(636, 1186, 370, 62, [[("사유 (필수)  ", {"bold": True, "color": RED}),
                             ("입금 2건 출처를 소명으로 확인할 때까지 이 건만 보류", {"color": INK})]], size=14, anchor=MID)
sc.txt(80, 1276, 940, 40, "AI 추천과 다르게 고른 건은 사유가 있어야 제출 · AI 처리는 건별 보류까지, 전체 지급 중단 불가 (M7)",
       size=13, color=GRAY, anchor=MID)

# 결정 확인
sc.card(1364, 250, "결정 확인")
sc.txt(66, 1432, 280, 24, "조건부 승인", size=14, color=GRAY)
sc.txt(66, 1458, 280, 50, "2건", size=32, bold=True, color=ORG)
sc.txt(66, 1512, 280, 24, "2,699,051원 · 소명 회신 뒤 지급", size=14, color=GRAY)
sc.txt(366, 1432, 280, 24, "건별 보류", size=14, color=GRAY)
sc.txt(366, 1458, 280, 50, "1건", size=32, bold=True, color=RED)
sc.txt(366, 1512, 290, 24, "1,189,046원 · 성일상사24만", size=14, color=GRAY)
sc.txt(66, 1550, 600, 40, "보류 1건만 멈추고 나머지 2건은 조건 이행 뒤 지급", size=15, color=INK, anchor=MID)
sc.pill(686, 1446, 120, 52, "반려", CARD, RED, size=17, line="F3B4B4")
sc.pill(820, 1446, 194, 52, "결정 제출 →", BLUE, "FFFFFF", size=17)
sc.txt(686, 1512, 328, 60, "AI와 다른 결정 1건 · 사유와 함께 이력에 남음 (M4)", size=13, color=GRAY)

sc.save(Path(__file__).with_name("G01_영업임원결정.pptx"))
