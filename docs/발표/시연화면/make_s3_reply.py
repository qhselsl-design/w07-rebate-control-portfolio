"""시연 화면 ⑤ (S3): 합본 소명 회신 확인 — AI가 질문별로 증빙 대조, 1개 불일치 → 추가자료 요청 추천 → 사람 확정."""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

ORG = "C2410C"
sc = Screen()
sc.frame("소명 › G-01 합본 소명", "합본 소명 회신 확인", menu="소명", date="07-09 (목)")

sc.card(212, 250, "회신 요약", "3곳 · 질문 4개 (07-03 질문 1개 추가)")
sc.tile(66, 270, 308, 160, INK, "회신", "07-09", cap="기한 안에 회신 · 증빙 3건", top=False, num_size=30)
sc.tile(390, 270, 308, 160, GREEN, "AI 대조 · 일치", "3개", cap="대표자 관계 · 계좌 공유 · 입금 출처", top=False, num_size=30)
sc.tile(714, 270, 300, 160, RED, "AI 대조 · 불일치", "1개", cap="계좌 정정 사유", top=False, num_size=30)

sc.card(486, 700, "질문별 대조", "AI가 회신 증빙을 질문에 배정하고 원본과 대조")
sc.head(544, [(80, 300, "질문"), (390, 180, "증빙"), (580, 260, "AI 대조"), (850, 150, "AI 추천")])
qs = [("Q1 대표자 박상현과 세 곳의 관계", "증빙A 법인 등기", "대표자 일치 · 3곳 모두", True),
      ("Q2 금강상사11·대륙상사37 계좌 공유 이유", "증빙A 정산 위임", "위임 기간 · 계좌 일치", True),
      ("Q3 다른 대리점 계좌 입금 2건 출처", "증빙C 입금 확인", "입금일 · 금액 일치", True),
      ("Q4 대륙상사37 계좌 정정 사유", "증빙B 통장 사본", "통장 번호가 정정 값과 다름", False)]
for i, (q, ev, res, ok) in enumerate(qs):
    y = 584 + i * 118
    if i:
        sc.rect(66, y, 948, 1, LINE)
    if not ok:
        sc.rect(66, y + 1, 948, 117, "FFF7F7")
    sc.txt(80, y, 300, 118, q, size=15, bold=not ok, anchor=MID)
    sc.txt(390, y, 180, 118, ev, size=14, color=GRAY, anchor=MID)
    sc.txt(580, y + 22, 260, 34, [("● ", {"color": GREEN if ok else RED}), ("일치" if ok else "불일치", {"bold": True, "color": GREEN if ok else RED})],
           size=15, anchor=MID)
    sc.txt(580, y + 58, 260, 40, res, size=13, color=GRAY)
    sc.pill(850, y + 42, 150, 34, "인정" if ok else "추가자료 요청", "EAF6EE" if ok else "FFFFFF", GREEN if ok else ORG,
            size=13, line=None if ok else ORG)
sc.txt(80, 1060, 930, 50, "Q4 · 통장 사본 번호 국민 555-00-034017 ≠ 정정 값 국민 555-00-000037 → 같은 통장인지 확인할 자료가 더 필요",
       size=13, color=RED, anchor=MID)
sc.txt(80, 1112, 930, 50, "불일치는 부정 판단이 아님 · 다시 확인할 대상 (M6)", size=13, color=GRAY, anchor=MID)

sc.card(1210, 400, "결정", "AI 추천을 미리 채움 · 확정은 영업지원팀")
sc.rect(66, 1268, 948, 84, "ECFDF8", line="9ED9CB", r=0.12)
sc.txt(90, 1268, 920, 84, [[("AI  ", {"bold": True, "color": TEAL}), ("Q1~Q3 인정, Q4만 추가자료 요청 ", {"bold": True}),
                            ("(은행 발급 계좌 확인서 · 기한 5영업일)", {"color": GRAY})]], size=16, anchor=MID)
for i, (k, v, col) in enumerate([("Q1~Q3", "인정", GREEN), ("Q4", "추가자료 요청 · 07-16까지", ORG)]):
    y = 1372 + i * 64
    sc.txt(80, y, 120, 50, k, size=16, bold=True, anchor=MID)
    b = sc.rect(210, y + 3, 330, 44, "FFFFFF", line=col, r=0.15)
    sc.txt(0, 0, 0, 0, [[(v, {"bold": True, "color": col}), ("   ▾", {"color": col})]], size=15, align=C, anchor=MID, shp=b)
    sc.pill(556, y + 9, 150, 32, "AI 추천과 같음", "F1F5F9", GRAY, size=12, bold=False)
sc.txt(80, 1506, 600, 60, "성일상사24 보류 사유(입금 출처) 해소 → 재결정 대기 · 대륙상사37은 보류 유지",
       size=14, color=INK, anchor=MID)
sc.pill(820, 1500, 194, 52, "결정 제출 →", BLUE, "FFFFFF", size=17)

sc.save(Path(__file__).with_name("S3_소명회신.pptx"))
