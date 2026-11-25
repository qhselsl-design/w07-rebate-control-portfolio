"""시연 화면 ④ (S2): 계좌 정정 → 자동 재판정. 일치 정보가 줄어도 그룹 유지 + 보류 (R9), AI 부서 신호 종합."""
from pathlib import Path

from _base import BLUE, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

MAG, AMB, ORG = "9D174D", "B45309", "C2410C"
sc = Screen()
sc.frame("결재 › G-01 관련자 그룹 › 재판정", "정보 변경 · 자동 재판정", date="07-03 (금)")
sc.banner(212, "대륙상사37 정산계좌 정정 → G-01 다시 판정", "07-03 14:02 · 시스템 · 마스터관리담당 정정 직후 자동 실행", tone="warn")

# 무엇이 바뀌었나
sc.card(320, 360, "무엇이 바뀌었나", "관련자 = 정보 2개 이상 일치")
sc.head(378, [(80, 300, "두 대리점"), (390, 300, "정정 전"), (700, 300, "정정 후")])
pairs = [("금강상사11 – 대륙상사37", "대표자 + 계좌 (2개)", "대표자 (1개)", True),
         ("금강상사11 – 성일상사24", "대표자 + 주소 (2개)", "그대로", False),
         ("성일상사24 – 대륙상사37", "전이 연결", "연결 끊김", True)]
for i, (pr, before, after, chg) in enumerate(pairs):
    y = 418 + i * 64
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.txt(80, y, 300, 64, pr, size=15, anchor=MID)
    sc.txt(390, y, 300, 64, before, size=15, color=GRAY, anchor=MID)
    sc.txt(700, y, 300, 64, after, size=15, bold=chg, color=RED if chg else GRAY, anchor=MID)
sc.txt(80, 618, 930, 40, "정정만 보면 대륙상사37은 그룹에서 빠짐 → 합산이 줄어 결재자가 영업지원팀으로 내려갈 수 있음",
       size=14, color=GRAY, anchor=MID)

# 판정 결과
sc.card(704, 330, "판정 결과", "근거 규칙 R9")
sc.rect(66, 762, 948, 104, "FDF2F8", line="F4C2DC", r=0.1)
sc.txt(90, 762, 400, 104, [[("그룹 유지 · 대륙상사37 보류", {"bold": True, "size": 24, "color": MAG})]], anchor=MID)
sc.txt(500, 762, 500, 104, "결재 중에 바뀐 정보로 그룹을 바로 풀지 않음. 바뀌기 전 관계를 유지하고, 정정 사유가 확인될 때까지 보류",
       size=14, color=INK, anchor=MID)
for i, (k, v, col) in enumerate([("그룹 합산", "3,888,097원 그대로", INK), ("결재자", "영업임원 그대로", INK),
                                 ("대륙상사37", "조건부 승인 → 보류", RED)]):
    x = 66 + i * 324
    sc.txt(x, 886, 300, 26, k, size=14, color=GRAY)
    sc.txt(x, 914, 300, 34, v, size=18, bold=True, color=col)
sc.txt(66, 966, 940, 40, "정보를 바꿔 그룹에서 빠지는 방식으로 권한 상향을 피하는 길을 막음 (통제 우회 방지)", size=14, color=GRAY, anchor=MID)

# AI 부서 신호 종합
sc.card(1058, 470, "AI 부서 신호 종합", "부서마다 따로 보면 각각 규칙 통과")
sigs = [("마스터", "계좌 정정 07-03 · 결재 진행 중", "6D4BB0"),
        ("채권", "그룹 90일 초과 연체 29,202,840원", ORG),
        ("영업", "영업임원 조건부 승인 07-02", BLUE),
        ("회계", "다른 대리점 계좌에서 입금 2건", TEAL)]
for i, (dept, what, col) in enumerate(sigs):
    x = 66 + (i % 2) * 478
    y = 1116 + (i // 2) * 92
    sc.rect(x, y, 466, 80, "FBFCFE", line=LINE, r=0.1)
    sc.pill(x + 16, y + 24, 84, 32, "● " + dept, "FFFFFF", col, size=13, line=col)
    sc.txt(x + 114, y, 340, 80, what, size=15, anchor=MID)
sc.rect(66, 1310, 948, 140, "ECFDF8", line="9ED9CB", r=0.08)
sc.txt(90, 1322, 600, 30, [[("AI  ", {"bold": True, "color": TEAL}), ("한 그룹에 부서 신호 4개가 겹침", {"bold": True})]], size=17, anchor=MID)
sc.txt(90, 1358, 620, 80, "하나씩은 정상이어도 함께 보면 위험. 합본 소명에 '계좌 정정 사유' 질문을 추가하고, 확인될 때까지 대륙상사37 지급 보류를 권합니다.",
       size=14, color=INK)
sc.pill(740, 1350, 252, 50, "소명에 질문 추가 →", BLUE, "FFFFFF", size=16)
sc.txt(80, 1470, 940, 40, "정황은 부정 판단이 아님 · 소명으로 확인 (M6) · 질문 추가는 영업지원팀이 확정", size=13, color=GRAY, anchor=MID)

sc.save(Path(__file__).with_name("S2_재판정.pptx"))
