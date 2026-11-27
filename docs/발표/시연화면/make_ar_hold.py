"""화면 예상 그림: 채권 검토 보류 → 확인 대기 → 재검토 (11/27, G49 ⑤·③, tests/test_ar_hold.py 시나리오).

D-046 보류(입금 확인 중) → 7/1 모의 입금 DP-90001 → 자동으로 재검토. 재검토에서는 보류가 없다.
"""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, TEAL, Screen

HERE = Path(__file__).resolve().parent
ORG, AMB = "C2410C", "B45309"

sc = Screen()
sc.frame("채권 검토 › CO-0001 보류 건", "보류 건 재검토 · 신원상사46", menu="채권 협의", role="채권관리팀",
         rename={"채권 협의": "채권 검토"})

# 진행 단계
sc.card(212, 150, "진행", "CO-0002 · 재검토 기한 7/8 (수)")
steps = [("보류", "7/1", True), ("확인 대기", "7/1", True), ("재검토", "지금", True), ("지급", "8/4 회차", False)]
for i, (lb, d, on) in enumerate(steps):
    x = 90 + i * 240
    col = BLUE if on else "D1D5DB"
    sc.circle(x, 278, 34, col, "✓" if on and i < 2 else str(i + 1), color="FFFFFF" if on else GRAY, size=14)
    sc.txt(x + 44, 272, 160, 26, lb, size=15, bold=(i == 2), color=BLUE if on else GRAY)
    sc.txt(x + 44, 298, 160, 22, d, size=12, color=GRAY)
    if i < 3:
        sc.rect(x + 150, 294, 70, 2, "D1D5DB")

# 보류 기록 + 그동안 들어온 것
sc.card(382, 430, "보류 기록과 확인 결과")
rows = [("보류 사유 유형", "입금 확인 중"), ("해제 조건", "미입금 채권 입금 여부 확인"), ("기한", "7/8 (수) · 기한이 되면 자동 재검토"),
        ("보류 결정", "7/1 채권관리팀 · 사유: D-046 입금 확인")]
for i, (k, v) in enumerate(rows):
    y = 440 + i * 44
    sc.txt(66, y, 200, 40, k, size=14, color=GRAY, anchor=MID)
    sc.txt(270, y, 740, 40, v, size=15, anchor=MID)
sc.rect(66, 626, 948, 1, LINE)
sc.txt(66, 640, 600, 28, "그동안 들어온 것", size=15, bold=True, color=NAVY)
sc.rect(66, 676, 948, 112, "EAF6EE", line="BFE3CA", r=0.08)
sc.circle(86, 700, 36, GREEN, "✓", size=16)
sc.txt(140, 688, 860, 34, [("입금 DP-90001 · 3,000,000원 · 7/1", {"bold": True})], size=16, anchor=MID)
sc.txt(140, 724, 860, 50, "해제 조건 충족 → 시스템이 자동으로 재검토를 열었습니다 · 회수 확인과 잔액 반영은 채권관리팀이 판단",
       size=13, color=GRAY, anchor=MID)

# 채권 카드 요약
sc.card(832, 300, "채권 카드 (6/30 기준)", "7/1 이후 입금의 잔액 반영은 다음 단계")
for i, (h, v, sub, col) in enumerate([("장려금", "948,711", "6월", INK), ("90일 초과", "7,686,719", "장기연체율 57%", ORG),
                                       ("상계가능", "948,711", "장려금 전액", INK)]):
    x = 66 + i * 324
    sc.rect(x, 890, 308, 112, "FBFCFE", line=LINE, r=0.08)
    sc.txt(x + 18, 900, 280, 22, h, size=13, color=GRAY)
    sc.txt(x + 18, 924, 285, 42, v, size=24, bold=True, color=col, anchor=MID)
    sc.txt(x + 18, 970, 285, 22, sub, size=12, color=GRAY)
sc.txt(66, 1018, 948, 90, "• 지난 회차 반려 이력 · 부서 신호 종합 주의 (영업 + 채권 겹침)\n• 새 입금 3,000,000원은 연결 채권이 없어 어느 채권 회수인지 확인 필요",
       size=14, color=INK)

# 결정 (보류 없음)
sc.card(1152, 520, "재검토 결정", "보류는 1번만 · 여기서는 반드시 결정")
opts = [("전액 상계", "948,711원 상계 → 송금 0원", True), ("일부 상계", "확실한 금액만 (금액 입력)", False),
        ("그대로 지급", "상계 없이 948,711원 송금", False), ("회수 계획 확인 후 지급", "회수 계획을 받은 뒤 지급", False)]
for i, (lb, sub, on) in enumerate(opts):
    y = 1212 + i * 86
    sc.rect(66, y, 948, 74, "FFF4E5" if on else "FBFCFE", line=ORG if on else LINE, r=0.15)
    sc.circle(86, y + 20, 34, ORG if on else "FFFFFF", "●" if on else "", color="FFFFFF", size=12)
    if not on:
        sc.rect(86, y + 20, 34, 34, None, line="9CA3AF", r=0.5)
    sc.txt(140, y + 8, 500, 30, lb, size=16, bold=True, color=ORG if on else INK, anchor=MID)
    sc.txt(140, y + 38, 600, 26, sub, size=13, color=GRAY, anchor=MID)
    if on:
        sc.pill(850, y + 22, 150, 30, "AI 추천", "ECFDF8", TEAL, size=12)
sc.rect(66, 1560, 948, 48, "F6F7F9", line=LINE, r=0.25)
sc.txt(86, 1560, 900, 48, "보류  —  재검토에서는 고를 수 없음 (금액이 확실하지 않으면 확실한 금액만 일부 상계)", size=13, color=GRAY, anchor=MID)
sc.txt(66, 1620, 948, 40, "추천과 다르게 고르면 사유 필요 · 결과는 원래 결재(AP-0002)에 알림으로 표시", size=13, color=GRAY, anchor=MID)

sc.txt(38, 1712, 740, 70, "보류 → 확인 대기 → 재검토: 회신·입금이 들어오거나 기한이 되면 자동으로 다시 열림 (흐름이 끊기지 않음, M8)",
       size=12, color=GRAY, anchor=MID)
sc.pill(800, 1716, 242, 58, "재검토 결정 제출 →", BLUE, "FFFFFF", size=16)
sc.save(HERE / "채권검토_재검토.pptx")
