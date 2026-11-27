"""시연 화면 예시: AI 부서 신호 종합 판단 (분기 2 AI 확인 단계 안, 결재 전). 11/27 코드(w07/signals.py) 결과 기준.

부서별 칸(사실만) → AI가 겹침을 읽고 종합 위험 → 할 일은 각 부서 업무의 'AI 확인할 점'으로 자동 전달(버튼 없음).
칸·건수·전달 대상은 앱 실행 결과(규칙 문장 모드) 값, AI 종합 문장은 Gemini 연결 시 예시.
python preview.py make_signal.py:부서신호종합
"""
from pathlib import Path

from _base import R, BLUE, CARD, GRAY, INK, LINE, MID, NAVY, TEAL, Screen

sc = Screen()
sc.frame("결재 › AI 확인 › 부서 신호 종합", "부서 신호 종합 판단", step=2)

HIGH, MIDC, LOW = "B91C1C", "C2410C", "4B5563"

# ---------------------------------------------------------------- 카드 1: 판단 단위 요약
sc.card(212, 190, "판단 단위 38개", "관련자 그룹은 묶어서 한 번 · 결재 3건")
for i, (lb, n, cap, col) in enumerate([("높음", "1", "G-01 관련자 그룹", HIGH),
                                       ("주의", "19", "겹침 3 · 채권 하나 16", MIDC),
                                       ("낮음", "18", "부서 신호 없음", LOW)]):
    x = 66 + i * 324
    sc.rect(x, 266, 308, 116, "FBFCFE", line=LINE, r=0.08)
    sc.rect(x, 266, 6, 116, col)
    sc.txt(x + 24, 280, 120, 24, lb, size=15, bold=True, color=col)
    sc.txt(x + 24, 306, 120, 56, n, size=36, bold=True, color=col)
    sc.txt(x + 128, 266, 166, 116, cap, size=13, color=GRAY, anchor=MID)

# ---------------------------------------------------------------- 카드 2: G-01 부서별 칸 + AI 종합 + 자동 전달
y0 = 420
sc.rect(38, y0, 1004, 1036, CARD, line=LINE, r=0.02)
sc.txt(66, y0 + 22, 600, 32, "G-01 관련자 그룹", size=21, bold=True, color=NAVY)
sc.txt(66, y0 + 58, 700, 26, [("금강상사11", {}), (" D-011 · ", {"size": 12, "color": GRAY}), ("대륙상사37", {}),
                              (" D-037 · ", {"size": 12, "color": GRAY}), ("성일상사24", {}), (" D-024", {"size": 12, "color": GRAY})],
       size=15)
sc.pill(870, y0 + 26, 146, 44, "● 종합 높음", "FDECEC", HIGH, size=16, line="F3B4B4")

DEPT = {"영업지원팀": ("EEF4FF", BLUE), "마스터관리": ("F3EEFC", "6D4BB0"), "채권관리팀": ("FFF1E6", "C2410C"),
        "회계팀": ("E8F6F6", TEAL), "내부통제": ("F1F5F9", "475569"), "업무 흐름": ("FEF6DC", "A16207")}
rows = [
    ("①", "영업지원팀", "그룹 월 합산 3,888,097원 → 영업임원 결재", "장려율 16.1~17.3% (전체 중앙값 12.4%)", "RB 6월 3건"),
    ("②", "마스터관리", "D-011↔D-037 대표자+정산계좌 같음", "D-011↔D-024 대표자+주소 같음", "마스터 7/1"),
    ("③", "채권관리팀", "미회수 48,481,080원 · 3곳 모두 90일 초과", "지급일 기준 최대 210일 (D-037)", "AR 9건"),
    ("④", "회계팀", "D-024 입금 2건 17,588,073원이 D-011·D-037 계좌에서", "입금 기록 사실 · 정황이며 부정 판단 아님", "DP-00013·14"),
    ("⑤", "내부통제", "1~5월 영업지원팀 전결 15건 22,238,349원", "현재 마스터 기준 권한 미달 · 사후검토", "사후검토"),
    ("⑥", "업무 흐름", "채권 협의 CO-0001 열림 · 기한 7/8", "부서별로 따로 처리, 함께 본 곳 없음", "열린 업무 1건"),
]
sc.rect(66, y0 + 100, 948, 1, LINE)
for i, (no, dept, main, sub, src) in enumerate(rows):
    y = y0 + 100 + i * 84
    if i:
        sc.rect(66, y, 948, 1, LINE)
    sc.txt(72, y, 36, 84, no, size=17, bold=True, color=GRAY, anchor=MID)
    f, c = DEPT[dept]
    sc.pill(110, y + 26, 120, 32, dept, f, c, size=13)
    sc.txt(250, y + 12, 620, 30, main, size=16, color=INK, anchor=MID)
    sc.txt(250, y + 44, 620, 26, sub, size=13, color=GRAY, anchor=MID)
    sc.txt(860, y, 150, 84, src, size=12, color=GRAY, align=R, anchor=MID)  # 2 = 오른쪽 정렬

# AI 종합 판단
ya = y0 + 614
sc.rect(66, ya, 948, 178, "ECFDF8", line="9ED9CB", r=0.06)
sc.txt(90, ya + 16, 400, 30, "AI 종합 판단", size=18, bold=True, color=TEAL)
sc.txt(700, ya + 18, 296, 26, "근거 ①②③④⑤ · 참고용", size=13, color=GRAY, align=R)
sc.txt(90, ya + 56, 900, 34, "관계(대표자·계좌·주소) + 그룹 안 다른 계좌 입금 + 3곳 모두 90일 초과가 한 그룹에 겹침",
       size=15, bold=True, anchor=MID)
sc.txt(90, ya + 96, 900, 34, "부서마다 하나씩은 처리 중이나 함께 본 곳 없음 → 결재 전 소명·상계 확인 필요", size=15, anchor=MID)
sc.txt(90, ya + 136, 900, 30, "정황이며 부정 판단이 아닙니다 · 결정은 영업임원", size=13, color=GRAY, anchor=MID)

# 각 부서 업무로 자동 전달 (버튼 없음)
yb = ya + 198
sc.txt(66, yb, 700, 30, "각 부서 업무의 'AI 확인할 점'에 자동으로 들어감", size=16, bold=True, color=NAVY)
sc.txt(700, yb + 2, 314, 26, "누를 것 없음", size=13, color=GRAY, align=R)
sends = [("영업지원팀", "G-01 결재 AP-0003 · 소명 질문", "다른 대리점 계좌 입금 사유 확인 (DP-00013·14)"),
         ("영업지원팀", "G-01 결재 AP-0003 · 소명 질문", "관계·정보 변경 사유 확인"),
         ("채권관리팀", "채권 협의 CO-0001", "그룹 단위 회수 계획·상계안 확인")]
for i, (dept, where, task) in enumerate(sends):
    y = yb + 40 + i * 52
    sc.rect(66, y, 948, 46, "FBFCFE", line=LINE, r=0.2)
    f, c = DEPT[dept]
    sc.pill(78, y + 8, 120, 30, dept, f, c, size=13)
    sc.txt(212, y, 300, 46, where, size=13, color=GRAY, anchor=MID)
    sc.txt(500, y, 500, 46, [("→  ", {"color": BLUE, "bold": True}), (task, {})], size=15, anchor=MID)

# ---------------------------------------------------------------- 카드 3: 다른 판단 단위
sc.card(1476, 344, "다른 판단 단위", "주의 19 · 낮음 18")
others = [("한라인상사17", "D-017", "영업: 5월 반려 · 채권: 지급일 기준 연체 113일", "주의"),
          ("한라인상사34", "D-034", "마스터: D-041과 대표자만 같음 · 채권: 90일 초과", "주의"),
          ("신원상사46", "D-046", "영업: 지난 회차 반려 · 채권: 90일 초과", "주의")]
for i, (nm, code, why, lv) in enumerate(others):
    y = 1532 + i * 50
    sc.ag(66, y, 260, 50, nm, code, size=15)
    sc.txt(326, y, 560, 50, why, size=13, color=GRAY, anchor=MID)
    sc.pill(912, y + 10, 100, 30, "● " + lv, "FFF4E5", MIDC, size=13)
sc.rect(66, 1686, 948, 1, LINE)
sc.txt(66, 1692, 948, 40, "채권 신호 하나 16곳 · 주의 (채권 협의 CO-0001에서 처리 중, 할 일 추가 없음)", size=13, color=GRAY, anchor=MID)
sc.txt(66, 1734, 948, 40, "낮음 18곳 · 부서 신호 없음 (펼쳐 보기 ▸)", size=13, color=GRAY, anchor=MID)

# 아래 안내 + 이동
sc.txt(38, 1838, 740, 60, "AI 종합은 참고 · 규칙 판정보다 낮출 수 없음 · 인용 줄·숫자는 코드가 대조 · 결재 결정은 내지 않음 (M4·M6·M7)",
       size=13, color=GRAY, anchor=MID)
sc.pill(820, 1840, 222, 56, "결재로 →", NAVY, "FFFFFF", size=17)

sc.save(Path(__file__).with_name("부서신호종합.pptx"))
