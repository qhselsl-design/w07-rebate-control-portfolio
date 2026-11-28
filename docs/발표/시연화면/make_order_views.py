"""화면 예상 그림 (11/28, 구현 전 시안): 주문 자료 활용 — ① 영업지원팀 결재의 '실적 근거' 확인할 점 + 조건 추천,
(② 청구 기준 DSO는 11/28 제외). 숫자는 원본 계산값. 주문 열·주문 0 표시는 11/28 주문 0 신호 제외 전 시안이라
실제 구현 시에는 장려율·한도 근접만 근거로 쓴다(G53).
"""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

HERE = Path(__file__).resolve().parent
ORG, AMB, HIGH = "C2410C", "B45309", "B91C1C"

# ================================================================ ① 영업지원팀: 실적 근거
sc = Screen()
sc.frame("결재 › G-01 관련자 그룹 결재", "관련자 그룹 6월 결재 · 3곳", step=3)
sc.card(212, 120, "결재 요약", "상신 기한 7/3 · 결재자 영업임원")
sc.txt(66, 262, 948, 50, [[("그룹 합산 3,888,097원 (한도의 194%) · AI 최종 추천 조건부 승인", {"bold": True})]], size=16, anchor=MID)

y0 = 352
sc.rect(38, y0, 1004, 730, CARD, line=LINE, r=0.02)
sc.txt(66, y0 + 20, 600, 32, "AI가 찾은 확인할 점 · 실적 근거", size=20, bold=True, color=NAVY)
sc.pill(812, y0 + 22, 204, 32, "참고 신호 · 판정 안 바꿈", "F1F5F9", GRAY, size=12, bold=False)
sc.txt(66, y0 + 62, 948, 26, "대륙상사37 D-037 · 월별 실적과 주문 (주문은 W05 자료, 출하 기록 없음)", size=14, color=GRAY, anchor=MID)
X = 66
sc.rect(X, y0 + 96, 948, 40, "EEF1F6")
for x, w, t_, al in [(80, 80, "월", 1), (170, 200, "판매실적", R), (380, 200, "주문 (참고)", R), (590, 170, "장려금", R), (780, 230, "표시", 1)]:
    sc.txt(x, y0 + 96, w, 40, t_, size=13, bold=True, align=al, anchor=MID)
rows = [("1월", "9,455,426", "0", "1,649,438", ["주문 0", "한도 근접"]), ("2월", "10,088,747", "0", "1,746,647", ["주문 0", "한도 근접"]),
        ("3월", "7,776,010", "0", "1,323,810", ["주문 0"]), ("4월", "9,232,184", "12,321,893", "1,438,377", []),
        ("5월", "8,907,293", "3,123,875", "1,534,865", ["한도 근접"]), ("6월", "8,228,970", "16,467,866", "1,325,536", [])]
for i, (m, perf, order, reb, tags) in enumerate(rows):
    y = y0 + 136 + i * 50
    if i:
        sc.rect(X, y, 948, 1, LINE)
    sc.txt(80, y, 80, 50, m, size=14, anchor=MID)
    sc.txt(170, y, 200, 50, perf, size=14, align=R, anchor=MID)
    sc.txt(380, y, 200, 50, order, size=14, align=R, anchor=MID, color=AMB if order == "0" else INK, bold=order == "0")
    sc.txt(590, y, 170, 50, reb, size=14, align=R, anchor=MID)
    for j, tg in enumerate(tags):
        f_, c_ = ("FFF7ED", AMB) if tg == "주문 0" else ("FDECEC", HIGH)
        sc.pill(780 + j * 112, y + 11, 104, 28, tg, f_, c_, size=11)
yy = y0 + 446
sc.txt(66, yy, 948, 56, [[("같은 그룹: ", {"color": GRAY}), ("금강상사11 D-011", {}), (" 주문 0 3·5·6월 · 한도 근접 1·4·5월   ", {"color": GRAY}),
                          ("성일상사24 D-024", {}), (" 주문 0 1·4·5월", {"color": GRAY})]], size=13, anchor=MID)
sc.rect(66, yy + 66, 948, 170, "ECFDF8", line="9ED9CB", r=0.06)
sc.txt(88, yy + 78, 300, 26, "AI 판단", size=14, bold=True, color=TEAL)
for i, t_ in enumerate(["장려율 15.6~17.4%(전체 중앙값 12.4%) + 한도 바로 아래 달 + 주문 0인 달이 같은 그룹에 겹침",
                        "실적의 근거(주문서·거래명세서)를 확인할 필요 · 금액이 적정한지는 판단하지 않음(D7)",
                        "주문 자료는 일부 표본일 수 있음 → 주문 0 자체를 문제로 단정하지 않음 (정황, M6)"]):
    sc.txt(88, yy + 110 + i * 38, 900, 32, "• " + t_, size=13, bold=(i == 1), color=AMB if i == 1 else INK, anchor=MID)

# 결정
yd = 1100
sc.card(yd, 470, "결정 (영업임원)", "AI 추천을 미리 채움 · 확정은 사람")
b = sc.rect(66, yd + 66, 260, 48, "FFF4E5", line=ORG, r=0.15)
sc.txt(0, 0, 0, 0, [[("조건부 승인", {"bold": True, "color": ORG}), ("  ▾", {"color": ORG})]], size=16, align=C, anchor=MID, shp=b)
sc.txt(66, yd + 130, 400, 26, "조건 (목록에서 고름, G34)", size=14, color=GRAY, anchor=MID)
for i, (t_, on, ai_) in enumerate([("소명 회신 제출", True, False), ("실적 근거 자료 제출(주문·출하 내역)", True, True),
                                   ("대표자 동일인 확인", False, False)]):
    y = yd + 166 + i * 50
    sc.rect(66, y, 948, 42, "FBFCFE" if not ai_ else "EEF4FF", line=LINE if not ai_ else BLUE, r=0.2)
    sc.rect(84, y + 10, 22, 22, BLUE if on else "FFFFFF", line=None if on else "9CA3AF", r=0.2)
    if on:
        sc.txt(84, y + 10, 22, 22, "✓", size=13, color="FFFFFF", bold=True, align=C, anchor=MID)
    sc.txt(120, y, 600, 42, t_, size=14, anchor=MID, bold=ai_)
    if ai_:
        sc.pill(850, y + 7, 150, 28, "AI 추천 (새로)", "ECFDF8", TEAL, size=11)
sc.txt(66, yd + 326, 948, 60, [[("대리점 요청 자료: ", {"bold": True}), ("주문 0인 달(1~3월)의 주문서·거래명세서 · 6월 결재 합본 소명에 질문 1개 추가 · 회신 기한 7/8", {})],
                               [("금액 재계산 없음 · 자료가 없으면 결재자가 조건 미이행으로 다시 판단", {"color": GRAY, "size": 12})]], size=13)
sc.pill(800, yd + 400, 214, 52, "결정 제출 →", BLUE, "FFFFFF", size=16)
sc.save(HERE / "주문활용_실적근거.pptx")

# ② 청구 기준 DSO 시안은 11/28 제외(매출채권 파일에 완납 건 없음 → 과대, 원본 정의는 출하 기준인데 대리점 출하 0건,
#    상대 지표로도 G-01 외 새로 찾는 곳 없음). 가정목록 G53 참고.
