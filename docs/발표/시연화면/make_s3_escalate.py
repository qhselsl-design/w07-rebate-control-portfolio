"""시연 화면 ⑥ (S3): 추가자료 기한 경과 → 영업지원팀에서 영업임원에게 자동으로 올라옴 → 4가지 중 결정."""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

ORG = "C2410C"
sc = Screen()
sc.frame("소명 › 기한 경과", "기한 경과 · 상위자 판단", menu="소명", date="07-17 (금)", role="영업임원")
sc.banner(212, "추가자료 기한 07-16 경과 → 영업임원에게 올라옴", "07-17 09:00 · 시스템 · 영업지원팀 담당 업무가 기한 안에 끝나지 않음",
          "검토 기한 07-21", tone="bad")

sc.card(320, 330, "멈춘 업무")
sc.ag(66, 372, 420, 40, "대륙상사37", "D-037", size=20)
sc.txt(66, 414, 600, 30, "추가자료 요청 · 은행 발급 계좌 확인서 (Q4 계좌 정정 사유)", size=15, color=INK, anchor=MID)
for i, (k, v, col) in enumerate([("요청", "07-09", INK), ("기한", "07-16", RED), ("회신", "없음", RED), ("지급", "보류 1,325,536원", ORG)]):
    x = 66 + i * 240
    sc.txt(x, 466, 220, 26, k, size=14, color=GRAY)
    sc.txt(x, 494, 230, 36, v, size=20, bold=True, color=col)
sc.txt(66, 556, 940, 60, "함께 기다리는 건: 금강상사11 조건부 승인(합본 소명 완료 대기) · 성일상사24 재결정 대기", size=14, color=GRAY, anchor=MID)

sc.card(674, 560, "결정 · 4가지 중 하나", "AI 추천을 미리 채움 · 확정은 영업임원")
opts = [("기한 연장", "07-23까지 · 독촉 함께", True), ("독촉", "기한은 그대로 다시 요청", False),
        ("기한 후 회신 수용", "늦게 온 회신도 받기 · 늦음 기록", False), ("반려 상신", "더 기다리지 않고 지급 안 함으로", False)]
for i, (h, d, sel) in enumerate(opts):
    x = 66 + (i % 2) * 478
    y = 732 + (i // 2) * 128
    sc.rect(x, y, 466, 112, "EEF4FF" if sel else "FBFCFE", line=BLUE if sel else LINE, r=0.1)
    sc.circle(x + 20, y + 22, 24, BLUE if sel else "E5E7EB", "✓" if sel else "", size=13)
    sc.txt(x + 56, y + 16, 380, 36, h, size=18, bold=True, color=NAVY if sel else INK, anchor=MID)
    sc.txt(x + 56, y + 56, 390, 40, d, size=14, color=GRAY)
    if sel:
        sc.pill(x + 330, y + 18, 120, 28, "AI 추천", "ECFDF8", TEAL, size=12)
sc.rect(66, 1000, 948, 100, "ECFDF8", line="9ED9CB", r=0.1)
sc.txt(90, 1000, 900, 100, [[("AI  ", {"bold": True, "color": TEAL}), ("첫 지연이고 Q1~Q3은 기한 안에 회신 → 연장 + 독촉 추천", {"bold": True})],
                            [("7/31 지급 마감 전이라 8월 회차에 들어갈 수 있음", {"color": GRAY})]], size=15, anchor=MID)
sc.txt(80, 1120, 930, 40, "AI는 연장·독촉·수용·반려 중 고르기만 추천 · 결정은 영업임원 (M4)", size=13, color=GRAY, anchor=MID)
sc.pill(820, 1160, 194, 52, "결정 제출 →", BLUE, "FFFFFF", size=17)

sc.card(1258, 200, "이 결정 뒤")
for i, line in enumerate(["대륙상사37 지급 보류는 그대로 · 나머지 그룹 건도 소명 완료 전까지 지급 안 함",
                          "07-23까지 회신 없으면 다시 상위자(내부통제담당)에게",
                          "7/31 마감을 넘기면 9월 회차로 넘어감"]):
    sc.circle(70, 1316 + i * 42, 22, "DBEAFE", str(i + 1), color=NAVY, size=12)
    sc.txt(104, 1310 + i * 42, 900, 34, line, size=15, anchor=MID)

sc.save(Path(__file__).with_name("S3_기한경과.pptx"))
