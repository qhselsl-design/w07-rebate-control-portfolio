"""설정 값 한곳 (판단사항 J13 S12). 값은 언제든 바꿀 수 있고, 바꾼 뒤 `rebuild`로 다시 만든다.

[가정] 표시는 원본에 근거가 없어 우리 팀이 정한 임시값이다 (docs/결정목록.md T1~T11).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from . import engine

APP_DIR = Path(__file__).resolve().parents[1]
SCENARIO_DIR = APP_DIR / "data" / "scenario"  # 준비한 시나리오 사건 (읽기만, git 관리) — P3
SESSION_DIR = APP_DIR / "data" / "session"  # 시연 중 입력 사건 (git 제외) — P3
SESSION_FILE = SESSION_DIR / "session_events.csv"
DB_PATH = APP_DIR / "data" / "w07.db"  # 언제든 다시 만드는 결과물 (git 제외)

# 판정 기준 (원본 규정)
THRESHOLD_KRW = engine.THRESHOLD_KRW  # 그룹 월 합산 200만원 이하 영업지원팀 전결
OVERDUE_DAYS = engine.OVERDUE_DAYS  # R7 [가정] 90일 초과 연체
BASIS = engine.BASIS_PERIOD_END  # T1 판정 기준 시점: 귀속월 말일 (R8)

# 날짜·기한
BASE_DATE = date(2026, 7, 1)  # T7 [가정] 원본 기록의 접수일 = 기준일
INQUIRY_DAYS = 5  # T4 [가정] 소명 기한 = 접수일 + 5영업일 (당일 미포함)
REVIEW_DAYS = 2  # T4 [가정] 회신 후 회사 검토 기한 2영업일
CONDITION_DAYS = 10  # T8 [가정] 조건 이행 기한 = 승인일 + 10영업일
APPROVAL_DAYS = 5  # [가정] 승인 작업 기한 (원본 지급일 다음 달 4~9일 → 접수 후 5영업일)
# C12: 한도 초과 결재 = 영업지원팀 검토·상신 → 영업임원 승인 (원본 "영업지원팀 승인 프로세스 경유" + "초과 시 영업임원 승인")
SUBMIT_DAYS = 2  # [가정] 영업지원팀 상신 기한 (5영업일을 상신 2 + 승인 3으로 나눔)
EXEC_APPROVAL_DAYS = 3  # [가정] 상신 뒤 영업임원 승인 기한
AR_DAYS = 5  # [가정] 채권 협의 기한
HOLIDAYS: frozenset[date] = frozenset()  # A05: 영업일 = 월~금, 공휴일 없음. 필요하면 여기에 추가

# 일괄 승인
BATCH_CAP_KRW = None  # T9 일괄 승인 상한: 꺼짐 (승인 화면에 합계·건수만 표시)

# 담당 (원본: 판매장려금 지급은 영업지원팀 승인 프로세스, 200만원 초과 영업임원)
TEAM_SALES_SUPPORT = engine.APPROVER_LOW
TEAM_SALES_EXEC = engine.APPROVER_HIGH
TEAM_AR = "채권관리팀"  # R7 확장 [가정]
# 기한 경과 시 올라가는 담당 [가정]: 원본에 규정 없음. 영업 쪽은 영업임원, 그 밖은 내부통제 담당으로 둔다
ESCALATE_TO = {TEAM_SALES_SUPPORT: TEAM_SALES_EXEC, TEAM_SALES_EXEC: "내부통제담당", TEAM_AR: "내부통제담당"}

# AI (J12, G42): 11/21은 가짜(규칙 기반 문장) + 검증 단계(verify.py). 11/22 Gemini 연결
AI_MODE = "가짜"
AI_CACHE_DIR = APP_DIR / "data" / "ai_cache"  # 같은 입력은 저장한 답을 쓴다 (git 제외, 시연용 답은 따로 보관)
