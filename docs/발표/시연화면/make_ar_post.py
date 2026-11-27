"""화면 예상 그림: 7/1 이후 입금 반영 + 대사 원인 후보 + 보류 안내문 (11/27, 2단계 ⑤~⑩, tests/test_ar_more.py).

모의 입금 DP-M0001(D-018, 7/1, 2,000,000원, data/mock/s4_ar_demo.csv) → 90일 초과 추정 잔액 628,016원 → 추천 일부 상계.
"""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, TEAL, Screen

HERE = Path(__file__).resolve().parent
ORG, AMB = "C2410C", "B45309"

sc = Screen()
sc.frame("채권 검토 › 6월 90일 초과 연체 › 한라인상사18", "채권 카드 · 한라인상사18", menu="채권 협의", role="채권관리팀",
         rename={"채권 협의": "채권 검토"})

# 원본 vs 추정
sc.card(212, 300, "6/30 기준 → 7/1 이후 입금 반영 (추정)", "확정은 채권관리팀 · 원본은 그대로")
for i, (h, a, b) in enumerate([("미회수 잔액", "11,454,898", "9,454,898"), ("90일 초과", "2,628,016", "628,016"),
                                ("상계가능", "1,537,170", "628,016까지")]):
    x = 66 + i * 324
    sc.rect(x, 266, 308, 226, "FBFCFE", line=LINE, r=0.06)
    sc.txt(x + 18, 278, 280, 22, h, size=13, color=GRAY)
    sc.txt(x + 18, 306, 280, 30, "6/30 " + a, size=15, color=GRAY, anchor=MID)
    sc.txt(x + 18, 340, 280, 22, "↓", size=15, color=GRAY)
    sc.txt(x + 18, 366, 285, 44, b, size=24, bold=True, color=ORG if i else INK, anchor=MID)
    sc.txt(x + 18, 416, 285, 60, "추정" if i < 2 else "실제 빚보다 많이 상계하지 않음", size=12, color=GRAY)

sc.card(532, 196, "7/1 이후 입금", "입금 파일 밖 · 회계팀 입력")
sc.rect(66, 590, 948, 112, "EAF6EE", line="BFE3CA", r=0.08)
sc.circle(86, 614, 36, GREEN, "₩", size=14)
sc.txt(140, 600, 860, 34, [("DP-M0001 · 2,000,000원 · 7/1", {"bold": True})], size=16, anchor=MID)
sc.txt(140, 636, 860, 56, "연결 채권 없음 → 만기 가장 오래된 AR-D00101에 반영(추정) · 90일 초과 2,628,016 → 628,016원",
       size=13, color=GRAY, anchor=MID)

# AI 브리핑 + 추천
sc.card(748, 380, "AI 브리핑 · 추천", "미리 채운 값 · 확정은 채권관리팀")
sc.rect(66, 804, 948, 150, "ECFDF8", line="9ED9CB", r=0.06)
for i, t in enumerate(["7/1 이후 입금 2,000,000원 → 90일 초과 추정 잔액 628,016원",
                       "장기연체율 23% · 대부분 정상 회수 중",
                       "상계가능 1,537,170원보다 추정 잔액이 작아 628,016원만 상계 추천"]):
    sc.txt(88, 816 + i * 42, 900, 36, "• " + t, size=14, bold=(i == 2), color=AMB if i == 2 else INK, anchor=MID)
b = sc.rect(66, 976, 260, 48, "EEF4FF", line=BLUE, r=0.15)
sc.txt(0, 0, 0, 0, [[("일부 상계 628,016", {"bold": True, "color": BLUE}), ("  ▾", {"color": BLUE})]], size=15, align=C, anchor=MID, shp=b)
sc.pill(340, 984, 140, 32, "AI 추천과 같음", "F1F5F9", GRAY, size=11, bold=False)
sc.txt(500, 976, 514, 48, [("장려금 1,537,170 − 상계 628,016 → 송금 ", {}), ("909,154원", {"bold": True})], size=15, anchor=MID)
sc.txt(66, 1036, 948, 70, "근거 예외: E1 장기연체율 23% · E2 7/1 이후 입금 1건 2,000,000원 → 90일 초과 추정 잔액 628,016원(상계가능보다 작음)",
       size=12, color=GRAY)

# 대사 원인 후보 (A1·A2)
sc.card(1148, 330, "대사 원인 후보 (예: 동양상사7 D-007)", "가능성 · 확정은 채권관리팀")
sc.rect(66, 1204, 948, 42, "EEF1F6")
for x, w, t in [(80, 170, "채권"), (250, 300, "차이"), (560, 200, "원인 후보"), (760, 250, "근거")]:
    sc.txt(x, 1204, w, 42, t, size=13, bold=True, anchor=MID)
rows = [("AR-D00084", "DP-00003 입금 1/26 < 청구 4/16", "연결 오류", "후보 AR-D00085"),
        ("AR-D00085", "입금 기록 없음 26,963,670", "입금 기록 누락", "DP-00003의 실제 채권일 가능성"),
        ("AR-D00084", "입금이 더 적음 6,499,125", "부분 입금 기록", "회수액 > 입금 합")]
for i, (a, b_, c_, d_) in enumerate(rows):
    y = 1246 + i * 62
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.txt(80, y, 170, 62, a, size=13, anchor=MID)
    sc.txt(250, y, 300, 62, b_, size=13, color=GRAY, anchor=MID)
    sc.pill(560, y + 16, 170, 30, c_, "FFF7ED", AMB, size=12)
    sc.txt(760, y, 250, 62, d_, size=12, color=GRAY, anchor=MID)
sc.txt(66, 1438, 948, 30, "AI가 원인 후보를 고르고, 코드가 채권 번호·숫자를 카드와 대조 (없는 채권은 뺌)", size=12, color=GRAY, anchor=MID)

# 보류 안내문 초안
sc.card(1498, 300, "보류 시 대리점 안내문 초안 (예: 신원상사46)", "대외 문서 금지어 검사 통과 · 발송은 사람")
sc.rect(66, 1554, 948, 220, "FFFFFF", line=LINE, r=0.04)
sc.txt(88, 1566, 900, 210, [[("판매장려금 지급 일정 안내 (초안)", {"bold": True, "size": 15})],
                            [("2026-06 판매장려금 948,711원은 외상 매출 대금 확인을 위해 지급 일정을 잠시 미루고 있습니다.", {})],
                            [("요청 자료: 최근 입금 내역(입금일·금액·입금 계좌) · 회신 기한: 2026-07-08", {})],
                            [("기한까지 회신이 없더라도 확인 가능한 범위에서 지급 여부를 정해 안내드립니다.", {"color": GRAY})]],
       size=13)

sc.txt(38, 1820, 740, 70, "7/1 이후 입금은 추정으로만 반영 · 회수 계획은 금액·날짜로 받아 다음 검토 때 이행 여부 표시",
       size=12, color=GRAY, anchor=MID)
sc.pill(800, 1826, 242, 58, "카드 닫기", NAVY, "FFFFFF", size=16)
sc.save(HERE / "채권검토_입금반영.pptx")
