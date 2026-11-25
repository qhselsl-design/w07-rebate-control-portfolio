"""시연 화면 ②: 영업임원 결정 제출 뒤 — 상태 · 합본 소명 요청 생성 · 이력(접힘)."""
from pathlib import Path

from _base import BLUE, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

ORG = "C2410C"
sc = Screen()
sc.frame("결재 › G-01 관련자 그룹 결재 › 제출 완료", "관련자 그룹 결재 완료", step=4, date="07-02 (목)", role="영업임원")
sc.banner(212, "결정을 제출했습니다", "07-02 10:05 · 영업임원 · AI 추천과 다름 1건 (사유 기록)", "결정 바꾸기는 이력에 남음")

sc.card(320, 300, "상태")
sc.pill(846, 334, 168, 36, "업무 요약으로 →", BLUE, "FFFFFF", size=15)
sc.tile(66, 378, 462, 210, ORG, "조건부 승인", "2건", "2,699,051원", "금강상사11 · 대륙상사37 · 소명 회신 제출 뒤 지급예정")
sc.tile(552, 378, 462, 210, RED, "건별 보류", "1건", "1,189,046원", "성일상사24 · 소명 회신 확인 뒤 다시 결정")

sc.card(644, 430, "새로 생긴 업무", "자동으로 담당 부서에 배정 · 기한이 지나면 상위자에게")
sc.head(702, [(80, 120, "메뉴"), (210, 330, "업무 · 대상"), (560, 230, "담당"), (800, 100, "기한")])
y = 742
sc.pill(80, y + 22, 104, 32, "소명", "FFF1E6", ORG, size=14)
sc.txt(210, y + 18, 340, 30, "합본 소명 요청 · 3곳 한 번에", size=16, bold=True, anchor=MID)
sc.txt(210, y + 50, 340, 50, "질문: 대표자 관계 · 계좌 공유 · 입금 2건 출처", size=14)
sc.txt(210, y + 106, 560, 26, "AI가 질문을 정리 · 영업지원팀 확인 후 발송", size=13, color=GRAY, anchor=MID)
sc.txt(560, y + 18, 230, 60, "대리점 회신 → 영업지원팀 확인", size=14, anchor=MID)
sc.pill(800, y + 26, 92, 30, "07-09 (목)", "FFFFFF", INK, size=13, bold=False, line=LINE)
sc.txt(904, y + 18, 100, 50, "알림 보냄", size=13, color=TEAL, anchor=MID)
y = 892
sc.rect(66, y, 948, 1, LINE)
sc.pill(80, y + 22, 104, 32, "결재", "EEF2FF", BLUE, size=14)
sc.txt(210, y + 18, 340, 30, "G-01 관련자 그룹 결재 (이번 건)", size=16, bold=True, anchor=MID)
sc.txt(210, y + 50, 340, 30, "3곳 · 3,888,097원", size=14, anchor=MID)
sc.txt(210, y + 84, 560, 26, "조건부 승인 2건 · 건별 보류 1건 기록", size=13, color=GRAY, anchor=MID)
sc.txt(560, y + 18, 230, 60, "영업임원", size=14, anchor=MID)
sc.pill(800, y + 26, 92, 30, "완료", "EAF6EE", GREEN, size=13)
sc.txt(80, 1034, 940, 30, "90일 초과 연체 29,202,840원은 채권관리팀 협의가 끝나야 지급 (07-01에 생성)", size=13, color=GRAY, anchor=MID)

sc.rect(38, 1098, 1004, 76, CARD, line=LINE, r=0.15)
sc.txt(66, 1098, 200, 76, "이력", size=19, bold=True, color=NAVY, anchor=MID)
sc.txt(150, 1098, 640, 76, "6건 · 관련자 판정 → AI 상신 초안 → 상신 → 영업임원 결정 → 소명 요청", size=14, color=GRAY, anchor=MID)
sc.txt(930, 1098, 84, 76, "펼치기 ▸", size=14, color=BLUE, align=R, anchor=MID)

sc.rect(38, 1198, 1004, 76, CARD, line=LINE, r=0.15)
sc.txt(66, 1198, 940, 76, [[("다음 ", {"bold": True, "color": NAVY}),
                            ("대리점 회신 07-09까지 · 기한이 지나면 영업지원팀 → 영업임원에게 자동으로", {"color": INK})]], size=15, anchor=MID)

sc.save(Path(__file__).with_name("G01_결정완료.pptx"))
