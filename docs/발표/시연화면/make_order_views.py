"""화면 예상 그림 (11/28, 구현 전 시안): 주문 자료 활용 — ① 영업지원팀 결재의 '실적 근거' 확인할 점 + 조건 추천,
② 채권관리팀 채권 카드의 청구 기준 DSO. 숫자는 원본 계산값(주문 = W05 자료, 참고 신호).
대리점 주문 601건에는 출하 기록이 0건이라 출하 기준 비교·원본 정의 DSO(출하 기준 매출)는 불가 → 청구액 기준 DSO로 대체([가정]).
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

# ================================================================ ② 채권관리팀: 청구 기준 DSO
sc = Screen()
sc.frame("채권 검토 › 6월 90일 초과 연체", "채권 카드 · G-01 관련자 그룹", menu="채권 협의", role="채권관리팀",
         rename={"채권 협의": "채권 검토"})
sc.card(212, 210, "핵심 지표 (6/30 기준)")
for i, (h, v, sub, col) in enumerate([("미회수 잔액", "48,481,080", "채권 9건", INK), ("90일 초과", "29,202,840", "장기연체율 60%", ORG),
                                       ("회수율", "65%", "청구 대비", INK), ("DSO (청구 기준)", "143일", "기준선 55일의 2.6배", HIGH)]):
    x = 66 + i * 238
    sc.rect(x, 262, 226, 140, "FBFCFE" if i < 3 else "FDECEC", line=LINE if i < 3 else "F3B4B4", r=0.08)
    sc.txt(x + 14, 274, 205, 22, h, size=12, color=GRAY if i < 3 else HIGH, bold=i == 3)
    sc.txt(x + 14, 300, 205, 44, v, size=24, bold=True, color=col, anchor=MID)
    sc.txt(x + 14, 352, 205, 40, sub, size=12, color=GRAY)

sc.card(442, 330, "DSO 비교 (매출채권 회수기간)", "원본 정의 1.8 · 기준선 55일")
bars = [("G-01 관련자 그룹", 143, HIGH), ("전체 대리점", 50, "64748B"), ("원본 기준선", 55, "94A3B8")]
for i, (lb, v, col) in enumerate(bars):
    y = 500 + i * 62
    sc.txt(66, y, 220, 44, lb, size=14, anchor=MID, bold=i == 0)
    sc.rect(290, y + 8, round(620 * v / 150), 28, col, r=0.2)
    sc.txt(290 + round(620 * v / 150) + 12, y, 100, 44, f"{v}일", size=15, bold=True, color=col, anchor=MID)
sc.txt(66, 692, 948, 60, [[("DSO = 미회수 잔액 ÷ 기간 청구액(1~6월) × 181일", {})],
                          [("원본 정의는 '출하 기준 매출'이지만 대리점 주문에는 출하 기록이 없어 청구액으로 대체 [가정]", {"color": GRAY, "size": 12})]],
       size=13)

sc.card(792, 330, "대리점별 구성 · 신규 연체")
sc.rect(66, 846, 948, 40, "EEF1F6")
for x, w, t_, al in [(80, 220, "대리점", 1), (310, 180, "미회수", R), (500, 180, "90일 초과", R), (700, 120, "회수율", R), (840, 160, "DSO", R)]:
    sc.txt(x, 846, w, 40, t_, size=13, bold=True, align=al, anchor=MID)
for i, (nm, code, b_, o_, rr, dso) in enumerate([("금강상사11", "D-011", "16,087,062", "11,163,920", "66%", "172일"),
                                                  ("성일상사24", "D-024", "13,789,603", "10,681,902", "64%", "242일"),
                                                  ("대륙상사37", "D-037", "18,604,415", "7,357,018", "65%", "99일")]):
    y = 886 + i * 52
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.ag(80, y, 220, 52, nm, code, size=14)
    for x, w, v in [(310, 180, b_), (500, 180, o_), (700, 120, rr), (840, 160, dso)]:
        sc.txt(x, y, w, 52, v, size=14, align=R, anchor=MID)
sc.txt(66, 1050, 948, 50, "신규 연체: 6월 새로 90일 초과 0원 · 30일 안에 90일 초과 예정 0원 (이미 대부분 90일 초과)", size=13, color=GRAY, anchor=MID)

sc.card(1142, 300, "AI 브리핑", "카드 숫자만 사용")
for i, t_ in enumerate(["DSO 143일 · 전체 대리점 50일, 기준선 55일보다 크게 김 → 회수 속도 자체가 느림",
                        "90일 초과 29,202,840원 · 장려금 3,888,097원 전액 상계해도 잔액 남음",
                        "AR-D00108 입금이 회수액보다 3,495,032원 많음 → 상계 전 잔액 확인"]):
    sc.txt(88, 1200 + i * 42, 920, 36, "• " + t_, size=14, bold=(i == 0), color=HIGH if i == 0 else INK, anchor=MID)
sc.txt(66, 1340, 948, 60, "DSO는 판정·상계 금액을 바꾸지 않음 · 회수 계획·담보 협의를 권할 근거로만 사용", size=13, color=GRAY, anchor=MID)

sc.pill(38, 1478, 300, 56, "건별 보고서 내려받기 (.md)", CARD, NAVY, size=15, line=NAVY)
sc.pill(800, 1478, 242, 56, "결정으로 →", BLUE, "FFFFFF", size=16)
sc.save(HERE / "주문활용_DSO.pptx")
