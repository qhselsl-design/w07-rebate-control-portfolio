"""화면 예상 그림: 부서 신호 종합의 할 일이 각 부서 업무 화면에 자동으로 들어간 모습 (11/27, w07/signals.deliveries 기준).

1) G-01 결재 AP-0003 (영업지원팀 상신 단계) — 'AI가 찾은 확인할 점' 안에 부서 신호 종합 묶음
2) 채권 협의 CO-0001 (채권관리팀) — 다른 결재에서 온 확인할 점 + 대리점별 상계
숫자는 앱 실행 결과(채권 협의 offset, 원본 데이터). python preview.py make_signal_views.py:결재_신호반영 (두 장 모두 만듦)
"""
import csv
import sys
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

HERE = Path(__file__).resolve().parent
MASTER = HERE.parents[2] / "data" / "original" / "01_corevia" / "master" / "m_agency_cv.csv"
NAME = {r["agency_id"]: r["agency_name"] for r in csv.DictReader(open(MASTER, encoding="utf-8"), delimiter="|")}
HIGH, MIDC, ORG = "B91C1C", "C2410C", "C2410C"
DEPT = {"영업지원팀": ("EEF4FF", BLUE), "마스터관리": ("F3EEFC", "6D4BB0"), "채권관리팀": ("FFF1E6", "C2410C"),
        "회계팀": ("E8F6F6", TEAL)}


def level_pill(sc, x, y, lv, w=118):
    f, c, l = {"높음": ("FDECEC", HIGH, "F3B4B4"), "주의": ("FFF4E5", MIDC, "F5D7A8")}[lv]
    sc.pill(x, y, w, 34, "● 종합 " + lv, f, c, size=14, line=l)


# ================================================================ 1) 결재 AP-0003
sc = Screen()
sc.frame("결재 › G-01 관련자 그룹 결재", "관련자 그룹 6월 결재 · 3곳", step=3)
sc.card(212, 200, "결재 요약", "상신 기한 7/3 (금) · 결재자 영업임원")
for i, (h, v, sub, col) in enumerate([("그룹 합산 / 전결 한도 200만원", "3,888,097원", "합치면 한도의 194%", INK),
                                       ("결재자", "영업지원팀 → 영업임원", "합산 200만원 초과 → 권한 상향", INK),
                                       ("AI 최종 추천", "조건부 승인", "조건: 소명 회신 제출", TEAL)]):
    x = 66 + i * 324
    sc.rect(x, 266, 308, 126, "ECFDF8" if i == 2 else "FBFCFE", line="9ED9CB" if i == 2 else LINE, r=0.08)
    sc.txt(x + 18, 278, 280, 22, h, size=13, color=TEAL if i == 2 else GRAY)
    sc.txt(x + 18, 304, 285, 44, v, size=26 if i != 1 else 19, bold=True, color=col, anchor=MID)
    sc.txt(x + 18, 354, 280, 26, sub, size=13, color=GRAY)
for i, t in enumerate(["관계 근거 · D-011↔D-024 대표자+주소 · D-011↔D-037 대표자+정산계좌",
                       "그룹 월 합산 1~6월 · 1~5월 15건 22,238,349원 영업지원팀 전결 → 사후검토"]):
    y = 432 + i * 66
    sc.rect(38, y, 1004, 56, CARD, line=LINE, r=0.2)
    sc.txt(66, y, 860, 56, t, size=15, color=INK, anchor=MID)
    sc.txt(930, y, 90, 56, "펼치기 ▸", size=13, color=GRAY, align=R, anchor=MID)

# AI가 찾은 확인할 점 (부서 신호 종합 묶음)
y0 = 578
sc.rect(38, y0, 1004, 742, CARD, line=LINE, r=0.02)
sc.txt(66, y0 + 22, 600, 32, "AI가 찾은 확인할 점", size=20, bold=True, color=NAVY)
sc.txt(560, y0 + 26, 300, 26, "참고용 · 결정은 영업임원", size=13, color=GRAY, align=R)
level_pill(sc, 880, y0 + 20, "높음", w=136)
sc.rect(66, y0 + 74, 948, 130, "ECFDF8", line="9ED9CB", r=0.08)
sc.txt(88, y0 + 86, 600, 26, "부서 신호 종합", size=14, bold=True, color=TEAL)
sc.txt(88, y0 + 114, 910, 32, "관계(대표자·계좌·주소) + 그룹 안 다른 계좌 입금 + 3곳 모두 90일 초과가 한 그룹에 겹침",
       size=15, bold=True, anchor=MID)
sc.txt(88, y0 + 152, 910, 32, "부서마다 하나씩은 처리 중이나 함께 본 곳 없음 → 결재 전 소명·상계 확인 필요 · 정황이며 부정 판단 아님",
       size=13, color=GRAY, anchor=MID)

sc.txt(66, y0 + 226, 700, 28, "영업지원팀이 확인할 일  (자동으로 들어옴)", size=16, bold=True, color=NAVY)
mine = [("다른 대리점 계좌 입금 사유 확인", "④ 회계팀 · DP-00013·14 D-024 입금 17,588,073원이 D-011·D-037 계좌에서",
         "합본 소명 질문에 포함"),
        ("관계·정보 변경 사유 확인", "② 마스터관리 · 대표자·주소·정산계좌 공유", "합본 소명 질문에 포함")]
for i, (task, why, st) in enumerate(mine):
    y = y0 + 266 + i * 104
    sc.rect(66, y, 948, 92, "FBFCFE", line=LINE, r=0.12)
    sc.rect(86, y + 20, 24, 24, "FFFFFF", line="9CA3AF", r=0.2)
    sc.txt(124, y + 12, 560, 34, task, size=16, bold=True, anchor=MID)
    sc.txt(124, y + 48, 640, 30, why, size=13, color=GRAY, anchor=MID)
    sc.pill(790, y + 16, 206, 30, st, "EEF4FF", BLUE, size=12)
    sc.txt(790, y + 52, 206, 26, "확인 전 · 회신 기한 7/8", size=12, color=GRAY, align=R, anchor=MID)

sc.txt(66, y0 + 488, 700, 28, "다른 부서로 간 일", size=16, bold=True, color=NAVY)
sc.rect(66, y0 + 526, 948, 72, "FBFCFE", line=LINE, r=0.15)
f, c = DEPT["채권관리팀"]
sc.pill(82, y0 + 546, 120, 32, "채권관리팀", f, c, size=13)
sc.txt(218, y0 + 526, 520, 72, [[("그룹 단위 회수 계획·상계안 확인", {"bold": True})],
                                [("채권 협의 CO-0001 · 90일 초과 29,202,840원", {"color": GRAY, "size": 13})]], size=15, anchor=MID)
sc.pill(828, y0 + 546, 168, 32, "진행 중 · 기한 7/8", "FFF4E5", ORG, size=12)
sc.txt(66, y0 + 614, 948, 30, "AI 확인할 점 (지난 회차·마스터 변경)  —  해당 없음", size=14, color=GRAY, anchor=MID)
sc.txt(66, y0 + 660, 948, 60, "근거 칸 6개 보기 ▸ · 판단 기록 SG-0003 · 상신하면 영업임원 화면에는 할 일 대신 '확인 결과'가 보임",
       size=13, color=GRAY, anchor=MID)

# 상신 의견
y1 = 1340
sc.card(y1, 330, "상신 의견", "AI 초안 · 확인 후 상신")
sc.rect(66, y1 + 72, 948, 128, "F6FBFA", line="CDE9E2", r=0.06)
sc.txt(88, y1 + 84, 904, 108,
       "관련자 그룹(금강상사11·성일상사24·대륙상사37)은 대표자·주소·정산계좌를 공유하며, 6월 합산 3,888,097원이 전결 한도 "
       "200만원을 넘어 영업임원 결재를 요청드립니다. 다른 대리점 계좌 입금 2건과 관계 사유는 합본 소명으로 확인하는 "
       "조건부 승인을 권합니다. 90일 초과 연체 29,202,840원은 채권관리팀이 그룹 단위 상계안을 확인한 뒤 지급합니다.",
       size=15, color=INK)
sc.pill(620, y1 + 220, 176, 56, "초안 고치기", CARD, INK, size=16, line="D1D5DB")
sc.pill(812, y1 + 220, 202, 56, "영업임원에게 상신 →", BLUE, "FFFFFF", size=16)
sc.txt(66, y1 + 284, 940, 30, "부서 신호 종합은 결재 결정을 내지 않음 · 결정은 영업임원 (M4)", size=13, color=GRAY, anchor=MID)
sc.save(HERE / "결재_신호반영.pptx")

# ================================================================ 2) 채권 협의 CO-0001
sc = Screen()
sc.frame("채권 협의 › 6월 90일 초과 연체", "채권 일괄 협의 · 21곳", menu="채권 협의", role="채권관리팀")
sc.card(212, 200, "협의 요약", "기한 7/8 (수) · 상계는 채권 파일 잔액 기준")
for i, (h, v, sub, col) in enumerate([("협의 대상", "21곳", "6월 장려금 21건", INK),
                                       ("90일 초과 연체", "150,501,639원", "채권 기준일 6/30", ORG),
                                       ("6월 장려금 (상계 가능)", "20,806,770원", "전액 상계 가능", INK)]):
    x = 66 + i * 324
    sc.rect(x, 266, 308, 126, "FBFCFE", line=LINE, r=0.08)
    sc.txt(x + 18, 278, 280, 22, h, size=13, color=GRAY)
    sc.txt(x + 18, 304, 285, 44, v, size=26, bold=True, color=col, anchor=MID)
    sc.txt(x + 18, 354, 280, 26, sub, size=13, color=GRAY)

# AI가 찾은 확인할 점 — 다른 결재의 부서 신호 종합에서 옴
y0 = 432
sc.rect(38, y0, 1004, 470, CARD, line=LINE, r=0.03)
sc.txt(66, y0 + 22, 700, 32, "AI가 찾은 확인할 점", size=20, bold=True, color=NAVY)
sc.txt(560, y0 + 26, 454, 26, "부서 신호 종합에서 자동으로 들어옴 · 3건", size=13, color=GRAY, align=R)
items = [("G-01 관련자 그룹", "D-011 · D-024 · D-037", "높음", "그룹 단위 회수 계획·상계안 확인",
          "관계 + 그룹 안 다른 계좌 입금 + 3곳 모두 90일 초과 겹침", "G-01 결재 AP-0003 · 영업임원 결재 예정"),
         (NAME["D-034"], "D-034", "주의", "회수 계획·상계안 확인", "D-041과 대표자만 같음(그룹 아님) + 90일 초과", "결재 AP-0002"),
         (NAME["D-046"], "D-046", "주의", "회수 계획·상계안 확인", "지난 회차 반려 + 90일 초과", "결재 AP-0002")]
for i, (nm, code, lv, task, why, src) in enumerate(items):
    y = y0 + 74 + i * 128
    sc.rect(66, y, 948, 116, "FFFBF5" if lv == "높음" else "FBFCFE", line="F3D3B0" if lv == "높음" else LINE, r=0.1)
    sc.txt(88, y + 12, 560, 30, [(nm, {"bold": True}), ("  " + code, {"size": 12, "color": GRAY})], size=16, anchor=MID)
    level_pill(sc, 876, y + 12, lv)
    sc.txt(88, y + 46, 760, 30, [("→  ", {"color": BLUE, "bold": True}), (task, {"bold": True})], size=15, anchor=MID)
    sc.txt(88, y + 78, 900, 28, f"{why} · 출처 {src}", size=13, color=GRAY, anchor=MID)

# 대리점별 상계 (11/27 코드: 대리점·그룹마다 전액 상계 / 일부 상계 / 그대로 지급 / 보류, 상계액은 송금에서 빠짐)
y1 = 922
sc.card(y1, 800, "대리점별 결정", "관련자 그룹은 한 번에 · 기본안 = 전액 상계")
sc.rect(66, y1 + 66, 948, 42, "EEF1F6")
for x, w, t_, al in [(80, 250, "대리점", 1), (330, 150, "90일 초과", R), (490, 130, "6월 장려금", R), (650, 200, "결정", 1),
                     (860, 140, "송금", R)]:
    sc.txt(x, y1 + 66, w, 42, t_, size=14, bold=True, align=al, anchor=MID)
rows = [("G-01 관련자 그룹", "D-011·D-024·D-037", 29_202_840, 3_888_097, "높음", "전액 상계", 0),
        (NAME["D-034"], "D-034", 9_038_360, 1_353_657, "주의", "전액 상계", 0),
        (NAME["D-046"], "D-046", 7_686_719, 948_711, "주의", "전액 상계", 0),
        (NAME["D-028"], "D-028", 18_222_022, 1_042_743, "", "일부 상계", 542_743),
        (NAME["D-036"], "D-036", 14_129_633, 981_715, "", "전액 상계", 0)]
DEC = {"전액 상계": ("FFF4E5", ORG), "일부 상계": ("EEF4FF", BLUE)}
for i, (nm, code, over, reb, lv, dec, sent) in enumerate(rows):
    y = y1 + 108 + i * 84
    if i:
        sc.rect(66, y, 948, 1, LINE)
    if lv:
        sc.rect(66, y + 18, 5, 48, HIGH if lv == "높음" else MIDC)
    sc.txt(84, y + 14, 240, 30, nm, size=15, bold=bool(code.count("·")), anchor=MID)
    sc.txt(84, y + 44, 240, 26, code, size=12, color=GRAY, anchor=MID)
    sc.txt(330, y, 150, 84, f"{over:,}", size=15, align=R, anchor=MID)
    sc.txt(490, y, 130, 84, f"{reb:,}", size=15, align=R, anchor=MID)
    f_, c_ = DEC[dec]
    b = sc.rect(650, y + 20, 190, 42, f_, line=c_, r=0.15)
    sc.txt(0, 0, 0, 0, [[(dec, {"bold": True, "color": c_}), ("  ▾", {"color": c_})]], size=15, align=C, anchor=MID, shp=b)
    sc.txt(860, y, 140, 84, f"{sent:,}", size=15, bold=True, align=R, anchor=MID)
    if dec == "일부 상계":
        sc.txt(650, y + 62, 360, 22, "상계 500,000원 · 기본안과 달라 사유 필요", size=11, color=BLUE)
rest_over = 150_501_639 - sum(r[2] for r in rows)
rest_reb = 20_806_770 - sum(r[3] for r in rows)
y = y1 + 108 + len(rows) * 84
sc.rect(66, y, 948, 1, LINE)
sc.rect(66, y + 12, 948, 70, "F6F7F9", line=LINE, r=0.15)
sc.txt(84, y + 12, 240, 70, [[("나머지 14곳", {"bold": True})], [("확인할 점 없음", {"size": 13, "color": GRAY})]], size=15, anchor=MID)
sc.txt(330, y + 12, 150, 70, f"{rest_over:,}", size=15, align=R, anchor=MID)
sc.txt(490, y + 12, 130, 70, f"{rest_reb:,}", size=15, align=R, anchor=MID)
b = sc.rect(650, y + 26, 190, 42, "FFF4E5", line=ORG, r=0.15)
sc.txt(0, 0, 0, 0, [[("전액 상계 (묶음)", {"bold": True, "color": ORG})]], size=14, align=C, anchor=MID, shp=b)
sc.txt(860, y + 12, 140, 70, "0", size=15, bold=True, align=R, anchor=MID)
sc.txt(66, y + 96, 948, 40, "선택지: 전액 상계 / 일부 상계(금액) / 그대로 지급 / 보류 · 상계액은 90일 초과 연체·장려금 중 작은 값까지 · 송금액에서 빠짐",
       size=13, color=GRAY, anchor=MID)

sc.txt(38, 1752, 740, 60, "AI 확인할 점은 참고 · 상계 여부·금액은 채권관리팀이 결정 · 결과는 이력에 남음 (M4)", size=13, color=GRAY, anchor=MID)
sc.pill(800, 1748, 242, 60, "협의 결과 제출 →", BLUE, "FFFFFF", size=17)
sc.save(HERE / "채권협의_신호반영.pptx")
