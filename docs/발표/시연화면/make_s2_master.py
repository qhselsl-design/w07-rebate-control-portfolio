"""시연 화면 ③ (S2): 마스터관리담당이 대륙상사37 정산계좌를 정정 → 저장하면 자동 재판정."""
from pathlib import Path

from _base import BLUE, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, Screen

MAG, AMB = "9D174D", "B45309"
sc = Screen()
sc.frame("업무 요약 › 대리점 정보 정정", "대리점 정보 정정", menu="업무 요약", date="07-03 (금)", role="마스터관리담당")

# 정정할 대리점
sc.card(212, 230, "정정할 대리점")
sc.ag(66, 266, 400, 44, "대륙상사37", "D-037", size=24)
sc.pill(250, 274, 76, 30, "관련자", "FCE7F3", MAG, size=13)
sc.txt(66, 318, 600, 28, "대표자 박상현 · 관련자 그룹 G-01 (금강상사11 · 성일상사24)", size=15, color=GRAY, anchor=MID)
sc.rect(66, 360, 948, 56, "FFF6E8", line="F5D7A8", r=0.15)
sc.txt(86, 360, 920, 56, [[("진행 중인 업무 있음  ", {"bold": True, "color": AMB}),
                           ("G-01 결재 조건부 승인 (07-02) · 합본 소명 회신 대기 (07-09까지)", {"color": INK})]], size=15, anchor=MID)

# 정정 내용
sc.card(466, 520, "정정 내용", "원본은 그대로 · 정정은 따로 기록")
sc.head(524, [(80, 160, "항목"), (250, 330, "지금"), (600, 400, "바꿀 값")])
rows = [("정산계좌", "국민 ···556310", "국민 555-00-000037", True),
        ("주소", "성남시 번영로 77", "그대로", False),
        ("대표자", "박상현", "그대로", False)]
for i, (k, now, new, chg) in enumerate(rows):
    y = 564 + i * 76
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.txt(80, y, 160, 76, k, size=16, bold=chg, anchor=MID)
    sc.txt(250, y, 330, 76, now, size=16, color=INK if chg else GRAY, anchor=MID)
    if chg:
        b = sc.rect(600, y + 14, 330, 48, "FFFFFF", line=BLUE, r=0.15)
        sc.txt(616, y + 14, 310, 48, new, size=16, bold=True, color=BLUE, anchor=MID)
    else:
        sc.txt(600, y, 330, 76, new, size=15, color=GRAY, anchor=MID)
sc.rect(66, 798, 948, 1, LINE)
sc.txt(80, 812, 160, 40, "적용일", size=15, bold=True, anchor=MID)
sc.txt(250, 812, 300, 40, "07-03 (금)", size=15, anchor=MID)
sc.txt(80, 860, 160, 40, "정정 사유", size=15, bold=True, anchor=MID)
sc.rect(250, 860, 764, 44, "FFFFFF", line=LINE, r=0.15)
sc.txt(266, 860, 740, 44, "대리점 요청 · 정산계좌 변경 신청서 접수 (07-02)", size=15, anchor=MID)
sc.txt(80, 916, 160, 40, "근거 서류", size=15, bold=True, anchor=MID)
sc.pill(250, 922, 230, 30, "✓ 계좌변경신청서.pdf", "EAF6EE", GREEN, size=13)

# 저장하면
sc.card(1010, 250, "저장하면")
for i, line in enumerate(["이 대리점이 들어간 판정을 자동으로 다시 계산 (진행 중 결재 · 지급한 건 모두)",
                          "관련자 그룹이 바뀌면 결재자와 지급 상태도 다시 정함",
                          "정정 내용 · 입력자 · 시각이 이력에 남음"]):
    sc.circle(70, 1074 + i * 46, 22, "DBEAFE", str(i + 1), color=NAVY, size=12)
    sc.txt(104, 1068 + i * 46, 900, 34, line, size=15, anchor=MID)
sc.pill(784, 1196, 230, 50, "정정 저장 → 재판정", BLUE, "FFFFFF", size=17)
sc.pill(660, 1196, 110, 50, "취소", CARD, GRAY, size=16, line=LINE)

sc.save(Path(__file__).with_name("S2_계좌정정.pptx"))
