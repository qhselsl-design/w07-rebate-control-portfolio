"""화면 예상 그림: 정상 건 회수 계획 확인 (조건 이행 CD-0001, 대성상사48 D-048) — 회수 계획 카드 (11/27, tests/test_plan_card.py).

결재자가 AI 확인할 점(시점 위험)을 보고 건별 조건 '채권관리팀 회수 계획 확인'을 고른 뒤 채권관리팀 화면. 숫자는 코드 실행 결과.
"""
from pathlib import Path

from _base import BLUE, C, CARD, GRAY, GREEN, INK, LINE, MID, NAVY, R, RED, TEAL, Screen

HERE = Path(__file__).resolve().parent
ORG, AMB = "C2410C", "B45309"

sc = Screen()
sc.frame("채권 검토 › 회수 계획 확인 › CD-0001", "회수 계획 확인 · 대성상사48", menu="채권 협의", role="채권관리팀",
         rename={"채권 협의": "채권 검토"})

sc.card(212, 150, "왜 왔나", "결재 AP-0001 · 건별 조건 · 기한 7/15")
sc.txt(66, 262, 948, 80, [[("정상 건이지만 지급일에는 90일을 넘는 채권이 있음 (AI 확인할 점: 시점 위험)", {"bold": True})],
                         [("상계 대상이 아님 → 회수 계획을 확인한 뒤 장려금 1,181,298원 지급", {"color": GRAY})]], size=15)

sc.card(382, 380, "채권 카드 (6/30 기준)", "상계 없음 · 회수 판단용")
for i, (h, v, sub, col) in enumerate([("미회수 잔액", "12,704,247", "채권 1건", INK), ("회수율", "81%", "청구 대비 회수", INK),
                                       ("6/30 연체", "73일", "61~90 구간", INK), ("지급일(8/4) 기준", "108일", "90일 초과 예정", ORG)]):
    x = 66 + i * 238
    sc.rect(x, 438, 226, 100, "FBFCFE", line=LINE, r=0.1)
    sc.txt(x + 14, 448, 200, 20, h, size=12, color=GRAY)
    sc.txt(x + 14, 470, 205, 38, v, size=22, bold=True, color=col, anchor=MID)
    sc.txt(x + 14, 510, 205, 20, sub, size=11, color=GRAY)
sc.txt(66, 556, 948, 26, "AR-D00144 · 잔액 12,704,247원 · 연체 73일 → 지급일 108일", size=14, anchor=MID)
sc.rect(66, 592, 948, 150, "ECFDF8", line="9ED9CB", r=0.06)
sc.txt(88, 602, 300, 26, "AI 브리핑", size=14, bold=True, color=TEAL)
for i, t_ in enumerate(["미회수 12,704,247원 · 지급일(2026-08-04) 기준 90일 넘는 채권 1건 12,704,247원",
                        "회수율 81% · 장기연체율 0% (지금은 정상 범위)",
                        "추천: 12,704,247원을 2026-07-31까지 회수 계획 확인"]):
    sc.txt(88, 632 + i * 34, 900, 30, "• " + t_, size=13, bold=(i == 2), color=AMB if i == 2 else INK, anchor=MID)

sc.card(782, 200, "대사 확인", "입금 파일 일부 기록")
sc.rect(66, 836, 948, 60, "FBFCFE", line=LINE, r=0.2)
sc.txt(84, 836, 520, 60, [[("AR-D00144 · 입금 기록 없음", {"bold": True})], [("회수액 55,024,017원에 연결된 입금 없음", {"size": 12, "color": GRAY})]],
       size=14, anchor=MID)
b = sc.rect(720, 846, 280, 40, "FFF7ED", line="F5D7A8", r=0.2)
sc.txt(0, 0, 0, 0, [[("입금 기록 누락", {"bold": True, "color": AMB}), ("  ▾", {"color": AMB})]], size=14, align=C, anchor=MID, shp=b)
sc.txt(66, 908, 948, 40, "AI 원인 후보로 미리 채움 · 다르게 고르면 사유", size=12, color=GRAY, anchor=MID)

sc.card(1002, 420, "결정", "회수 계획 = 추천으로 미리 채움")
sc.txt(66, 1058, 200, 30, "회수 계획", size=14, color=GRAY, anchor=MID)
for x, w, v in [(66, 300, "12,704,247원"), (380, 220, "2026-07-31까지")]:
    bb = sc.rect(x, 1092, w, 52, "EEF4FF", line=BLUE, r=0.15)
    sc.txt(0, 0, 0, 0, v, size=17, bold=True, color=BLUE, align=C, anchor=MID, shp=bb)
sc.pill(620, 1102, 140, 32, "AI 추천과 같음", "F1F5F9", GRAY, size=11, bold=False)
sc.txt(66, 1156, 948, 26, "근거: 지급일 기준 90일 넘는 AR-D00144 잔액 · 날짜 = 8/4 지급 회차 마감", size=12, color=GRAY, anchor=MID)
sc.rect(66, 1196, 948, 74, "EAF6EE", line=GREEN, r=0.15)
sc.txt(90, 1196, 700, 74, [[("이행", {"bold": True, "color": GREEN})], [("회수 계획 확인 → 장려금 1,181,298원 지급예정, 다음 검토 때 약속 이행 추적", {"size": 12, "color": GRAY})]],
       size=16, anchor=MID)
sc.rect(66, 1284, 948, 74, "FBFCFE", line=LINE, r=0.15)
sc.txt(90, 1284, 700, 74, [[("미이행", {"bold": True, "color": RED})], [("회수 계획을 받지 못함 → 지급하지 않고 결재자에게 새 승인 작업 (R10)", {"size": 12, "color": GRAY})]],
       size=16, anchor=MID)
sc.txt(66, 1370, 948, 40, "상계는 고를 수 없음 (정상 범위 채권 · 대리점 동의 없이 공제하지 않음)", size=12, color=GRAY, anchor=MID)

sc.txt(38, 1452, 740, 60, "다음 달 이 대리점이 90일을 넘어 채권 검토로 오면, 카드에 '회수 계획 이행 / 미이행'이 자동으로 표시됨",
       size=12, color=GRAY, anchor=MID)
sc.pill(800, 1452, 242, 58, "확인 제출 →", BLUE, "FFFFFF", size=16)
sc.save(HERE / "채권검토_회수계획.pptx")
