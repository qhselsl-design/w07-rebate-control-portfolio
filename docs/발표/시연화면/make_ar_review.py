"""화면 예상 그림: 채권 검토(구 채권 협의) — 대리점별 채권 카드 + AI 추천 미리 채움 (11/27, w07/arcard.py 결과).

숫자는 앱 실행 결과(채권 카드·상계 처리 내역). AI 브리핑 문장은 Gemini 연결 시 예시(카드에 있는 숫자만 사용).
python make_ar_review.py 후 preview.py 방식으로 PNG.
"""
import csv
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, INK, LINE, MID, NAVY, R, TEAL, Screen

HERE = Path(__file__).resolve().parent
MASTER = HERE.parents[2] / "data" / "original" / "01_corevia" / "master" / "m_agency_cv.csv"
NAME = {r["agency_id"]: r["agency_name"] for r in csv.DictReader(open(MASTER, encoding="utf-8"), delimiter="|")}
HIGH, ORG, AMB = "B91C1C", "C2410C", "B45309"

sc = Screen()
sc.frame("채권 검토 › 6월 90일 초과 연체", "채권 검토 · 19단위", menu="채권 협의", role="채권관리팀",
         rename={"채권 협의": "채권 검토"})

# 요약
sc.card(212, 180, "검토 요약", "채권 기준일 6/30 · 맞출 지급일 8/4 · 기한 7/8")
for i, (h, v, sub, col) in enumerate([("검토 대상", "19단위", "21곳 · G-01은 그룹 한 번", INK),
                                       ("90일 초과 연체", "150,501,639원", "장려금 20,806,770원", ORG),
                                       ("다시 볼 곳 (예외)", "7단위", "나머지 12단위 추천 = 전액 상계", AMB)]):
    x = 66 + i * 324
    sc.rect(x, 262, 308, 112, "FBFCFE", line=LINE, r=0.08)
    sc.txt(x + 18, 272, 280, 22, h, size=13, color=GRAY)
    sc.txt(x + 18, 296, 285, 42, v, size=24, bold=True, color=col, anchor=MID)
    sc.txt(x + 18, 342, 285, 24, sub, size=12, color=GRAY)

# G-01 카드 (펼침)
y0 = 412
sc.rect(38, y0, 1004, 932, CARD, line="F3D3B0", r=0.02)
sc.txt(66, y0 + 18, 520, 32, "G-01 관련자 그룹", size=20, bold=True, color=NAVY)
sc.txt(66, y0 + 52, 700, 24, [("금강상사11", {}), (" D-011 · ", {"size": 11, "color": GRAY}), ("성일상사24", {}),
                              (" D-024 · ", {"size": 11, "color": GRAY}), ("대륙상사37", {}), (" D-037", {"size": 11, "color": GRAY})],
       size=14)
sc.pill(812, y0 + 22, 204, 32, "● 부서 신호 종합 높음", "FDECEC", HIGH, size=12, line="F3B4B4")
for i, (h, v, sub) in enumerate([("미회수 잔액", "48,481,080", "채권 9건"), ("90일 초과", "29,202,840", "장기연체율 60%"),
                                 ("연체율", "100%", "만기 지난 잔액 비중"), ("회수율", "65%", "청구 대비 회수")]):
    x = 66 + i * 238
    sc.rect(x, y0 + 90, 226, 92, "FBFCFE", line=LINE, r=0.1)
    sc.txt(x + 14, y0 + 98, 200, 20, h, size=12, color=GRAY)
    sc.txt(x + 14, y0 + 118, 205, 34, v, size=21, bold=True, color=ORG if i == 1 else INK, anchor=MID)
    sc.txt(x + 14, y0 + 154, 205, 20, sub, size=11, color=GRAY)

# 연령분석 막대
ya = y0 + 200
sc.txt(66, ya, 400, 24, "연령분석 (미회수 잔액, 6/30 기준)", size=14, bold=True)
segs = [("1~30", 7_446_627, "93C5FD"), ("31~60", 11_831_613, "FCD34D"), ("90 초과", 29_202_840, "F87171")]
x, W = 66, 948
for lb, v, col in segs:
    w = round(W * v / 48_481_080)
    sc.rect(x, ya + 32, w, 30, col)
    sc.txt(x, ya + 66, w, 22, f"{lb} {v:,}", size=11, color=GRAY, align=C)
    x += w
sc.txt(66, ya + 92, 948, 20, "만기 전 0 · 61~90 0", size=11, color=GRAY)

# AI 브리핑 + 추천
yb = y0 + 324
sc.rect(66, yb, 948, 176, "ECFDF8", line="9ED9CB", r=0.06)
sc.txt(88, yb + 12, 300, 26, "AI 브리핑", size=15, bold=True, color=TEAL)
sc.txt(600, yb + 14, 396, 24, "참고용 · 확정은 채권관리팀", size=12, color=GRAY, align=R)
for i, t in enumerate(["미회수 48,481,080원 중 90일 초과 29,202,840원 · 장기연체율 60%",
                       "장려금 3,888,097원 전액 상계해도 90일 초과 잔액 남음 · 잔액 회수 계획 필요",
                       "AR-D00108 회수액보다 입금 3,495,032원 많음 → 상계 전 잔액 확인"]):
    sc.txt(88, yb + 44 + i * 40, 900, 34, ("• " + t), size=14, bold=(i == 2), color=AMB if i == 2 else INK, anchor=MID)

# 근거 (접힘)
yc = yb + 192
for i, (t, r_) in enumerate([("채권 9건 · 만기·연체일·지급일 기준 연체일 (최대 211일)", "펼치기 ▸"),
                             ("입금 기록 4건 · 입금 파일 기준, 일부 기록", "펼치기 ▸"),
                             ("대사 차이 9건 · 입금 기록 없음 5 · 입금 더 많음 1 (AR-D00108)", "펼치기 ▸"),
                             ("장려금 이력 1~5월 모두 지급 · 6월 3,888,097원", "펼치기 ▸")]):
    y = yc + i * 50
    sc.rect(66, y, 948, 44, "F8FAFC", line=LINE, r=0.2)
    sc.txt(84, y, 820, 44, t, size=13, anchor=MID)
    sc.txt(900, y, 100, 44, r_, size=12, color=GRAY, align=R, anchor=MID)

# 결정 (AI 추천 미리 채움)
yd = yc + 214
sc.txt(66, yd, 400, 26, "결정", size=15, bold=True, color=NAVY)
b = sc.rect(66, yd + 34, 230, 46, "FFF4E5", line=ORG, r=0.15)
sc.txt(0, 0, 0, 0, [[("전액 상계", {"bold": True, "color": ORG}), ("  ▾", {"color": ORG})]], size=16, align=C, anchor=MID, shp=b)
sc.pill(308, yd + 42, 140, 30, "AI 추천과 같음", "F1F5F9", GRAY, size=11, bold=False)
sc.txt(470, yd + 34, 544, 46, [("상계 3,888,097원 → 송금 ", {}), ("0원", {"bold": True})], size=15, anchor=MID)
sc.txt(66, yd + 88, 948, 24, "선택지: 전액 상계 / 일부 상계(금액) / 그대로 지급 / 보류(1번만) · 추천과 다르면 사유", size=12, color=GRAY)
sc.rect(66, yd + 120, 466, 64, "FBFCFE", line=LINE, r=0.15)
sc.txt(84, yd + 120, 440, 64, [[("상계 처리 내역 3건", {"bold": True})],
                               [("RB-00054→AR-D00092 · RB-00120→AR-D00109 · RB-00180→AR-D00125", {"size": 11, "color": GRAY})]],
       size=14, anchor=MID)
sc.rect(548, yd + 120, 466, 64, "FFF7ED", line="F5D7A8", r=0.15)
sc.txt(566, yd + 120, 440, 64, [[("대리점 상계 통지 필요 · 초안 3통", {"bold": True, "color": AMB})],
                                [("대리점별 · 민법 제492·493조 · 발송 전 담당자 확인", {"size": 11, "color": GRAY})]],
       size=14, anchor=MID)

# 다른 단위
y1 = 1366
sc.card(y1, 430, "다른 단위 (예외 있는 곳 먼저)", "추천은 결정 칸에 미리 채움")
others = [("D-001", "최근 입금 20,861,742원 · AR-D00073 입금이 3,754,928원 많음", "전액 상계"),
          ("D-018", "장기연체율 23% (90일 초과 2,628,016원)", "전액 상계"),
          ("D-026", "AR-D00112 입금이 회수액보다 8,973,407원 많음", "전액 상계"),
          ("D-042", "장기연체율 29% (90일 초과 704,336원)", "전액 상계")]
for i, (aid, why, rec) in enumerate(others):
    y = y1 + 62 + i * 52
    sc.txt(66, y, 230, 52, [(NAME[aid], {}), ("  " + aid, {"size": 11, "color": GRAY})], size=14, anchor=MID)
    sc.txt(300, y, 520, 52, "예외: " + why, size=12, color=AMB, anchor=MID)
    sc.pill(848, y + 11, 166, 30, rec + " ▾", "FFF4E5", ORG, size=12)
sc.rect(66, y1 + 284, 948, 58, "F6F7F9", line=LINE, r=0.2)
sc.txt(84, y1 + 284, 700, 58, "예외 2단위 더 (D-038·D-044) · 예외 없는 12단위 — 추천 전액 상계, 한 번에 확정", size=13, anchor=MID)
sc.txt(860, y1 + 284, 140, 58, "펼치기 ▸", size=12, color=GRAY, align=R, anchor=MID)

sc.txt(38, 1820, 740, 70, "AI 추천은 미리 채운 값 · 숫자는 코드가 대조 · 확정은 채권관리팀 (M4) · 입금 파일은 일부 기록",
       size=12, color=GRAY, anchor=MID)
sc.pill(800, 1826, 242, 58, "검토 완료 제출 →", BLUE, "FFFFFF", size=16)
sc.save(HERE / "채권검토_카드.pptx")
