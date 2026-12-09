"""설정 값 한곳 (판단사항 J13 S12). 값은 언제든 바꿀 수 있고, 바꾼 뒤 `rebuild`로 다시 만든다.

[가정] 표시는 원본에 근거가 없어 우리 팀이 정한 임시값이다 (docs/결정목록.md T1~T11).
"""
from __future__ import annotations

import os
import tomllib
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
# G43 지급 회차 연동 (11/23 사용자 확정, 숫자는 임시): 소명 기한 = 5영업일과 '다음 회차 마감' 중 빠른 날
PAY_DAY = 4  # [가정] 매월 지급 회차 시작일, 주말·공휴일이면 다음 영업일 (원본 지급일 2/4·3/9·4/6·5/5·6/4)
PAY_CUTOFF_DAYS = 2  # [가정] 회차 마감 = 회차 시작 2영업일 전 (승인·지급 준비 여유)
MIN_REPLY_DAYS = 2  # [가정] 마감까지 2영업일도 안 남은 회차는 이미 놓친 것으로 보고 다음 회차 기준
REVIEW_DAYS = 2  # T4 [가정] 회신 후 회사 검토 기한 2영업일
CONDITION_DAYS = 10  # T8 [가정] 조건 이행 기한 = 승인일 + 10영업일
APPROVAL_DAYS = 5  # [가정] 승인 작업 기한 (원본 지급일 다음 달 4~9일 → 접수 후 5영업일)
# C12: 한도 초과 결재 = 영업지원팀 검토·상신 → 영업임원 승인 (원본 "영업지원팀 승인 프로세스 경유" + "초과 시 영업임원 승인")
SUBMIT_DAYS = 2  # [가정] 영업지원팀 상신 기한 (5영업일을 상신 2 + 승인 3으로 나눔)
EXEC_APPROVAL_DAYS = 3  # [가정] 상신 뒤 영업임원 승인 기한
AR_DAYS = 5  # [가정] 채권 협의 기한
# 12/07 B+ (평가자 지적 A3: 상계 걷어냄): 30일 초과 연체 → 그 달 지급액을 연체액 한도로 자동 보류, 완납되면 다음 정산에 지급.
# 계산은 w07.policy._hold (정책 화면과 같은 규칙). 채권관리팀은 결정 없이 '보류 확인'만 한다.
HOLD_DAYS = 30
# 상계 흐름(90일 초과 → 채권 검토 CO에서 상계 결정)은 B+에서 끔. 상계 코드·테스트는 2단계(A)에서 지운다.
# 옛 상계 테스트만 True로 켜서 돌린다 (송금 계산은 켜져 있어도 보류 기준).
AR_OFFSET_FLOW = False
HOLIDAYS: frozenset[date] = frozenset()  # A05: 영업일 = 월~금, 공휴일 없음. 필요하면 여기에 추가

# 일괄 승인
BATCH_CAP_KRW = None  # T9 일괄 승인 상한: 꺼짐 (승인 화면에 합계·건수만 표시)

# 담당 (원본: 판매장려금 지급은 영업지원팀 승인 프로세스, 200만원 초과 영업임원)
TEAM_SALES_SUPPORT = engine.APPROVER_LOW
TEAM_SALES_EXEC = engine.APPROVER_HIGH
TEAM_AR = "채권관리팀"  # R7 확장 [가정]
TEAM_MASTER = "마스터관리담당"  # C14 [가정]: 대리점 마스터 정정 입력. 장려금 승인 부서(영업지원팀·영업임원)와 분리
# 기한 경과 시 올라가는 담당 [가정]: 원본에 규정 없음. 영업 쪽은 영업임원, 그 밖은 내부통제 담당으로 둔다
ESCALATE_TO = {TEAM_SALES_SUPPORT: TEAM_SALES_EXEC, TEAM_SALES_EXEC: "내부통제담당", TEAM_AR: "내부통제담당"}

# AI (J12, C20): '가짜'(규칙 기반 문장) 또는 'gemini'(11/22 연결). 결과는 모두 검증 단계(verify.py)를 거친다.
# 값은 환경변수 → .env → .streamlit/secrets.toml → 기본값 순서로 읽는다. 키는 코드·저장소에 쓰지 않는다.
ENV_FILE = APP_DIR / ".env"
# 작업 공간(.claude/worktrees/이름)에서 돌릴 때는 .env가 원래 폴더에만 있으므로 그쪽도 읽는다 (12/09)
_MAIN_ENV = APP_DIR.parents[2] / ".env" if APP_DIR.parent.name == "worktrees" else None
SECRETS_FILE = APP_DIR / ".streamlit" / "secrets.toml"


def _setting(name: str, default: str = "") -> str:
    if os.environ.get(name):
        return os.environ[name]
    for env in (ENV_FILE, _MAIN_ENV):
        if env is None:
            continue
        try:
            for line in env.read_text(encoding="utf-8-sig").splitlines():
                k, sep, v = line.partition("=")
                if sep and k.strip() == name and not k.strip().startswith("#"):
                    return v.strip().strip('"').strip("'") or default
        except OSError:
            pass
    try:
        with SECRETS_FILE.open("rb") as f:
            return str(tomllib.load(f).get(name) or default)
    except (OSError, tomllib.TOMLDecodeError):
        return default


AI_MODE = _setting("W07_AI_MODE", "gemini")  # 'gemini' 또는 '가짜'. 12/09 사용자: 앱 기본은 진짜(gemini). 테스트는 tests/__init__.py가 '가짜'로 고정
# C14 입력 권한 (11/23): 사건 종류별로 입력할 수 있는 역할. 표에 없는 사건(작업 결정·날짜 진행 등)은 제한 없음.
# 개발 중이라 검사는 꺼 둔다 → 켜려면 환경변수·.env에 W07_ENFORCE_INPUT_ROLES=1
INPUT_ROLES = {"마스터정정": {TEAM_MASTER}, "소명회신": {TEAM_SALES_SUPPORT}, "은행회신": {"회계팀"}, "기준채택": {TEAM_MASTER}, "정책확정": {"경영진"}, "흔적규칙채택": {TEAM_MASTER}}
ENFORCE_INPUT_ROLES = _setting("W07_ENFORCE_INPUT_ROLES", "0") == "1"
GEMINI_API_KEY = _setting("GEMINI_API_KEY")
GEMINI_MODEL = _setting("GEMINI_MODEL", "gemini-3.5-flash-lite")  # 1차 (C20). 품질이 부족하면 3.8 Flash
AI_REPEATS = int(_setting("W07_AI_REPEATS", "2"))  # L3 반복 비교 횟수 (영업임원 결재 같은 중요한 건만, §4.11)
AI_L2 = _setting("W07_AI_L2", "true").strip().lower() in ("true", "1", "yes")  # L2 검증 AI 켜기
AI_CACHE_DIR = APP_DIR / "data" / "ai_cache"  # 같은 입력은 저장한 답을 쓴다 (git 제외, 시연용 답은 따로 보관)
# 소명 증빙 첨부 파일 보관함 (git 제외). 내용 해시 이름으로 한 번만 쓰고 읽기 전용. 테스트는 환경변수로 임시 폴더를 쓴다
ATTACH_DIR = Path(os.environ.get("W07_ATTACH_DIR") or APP_DIR / "data" / "attachments")

# C19 G-01 그룹 결재 (AI위임방안 §4.11)
# G34 조건부 승인 조건 목록. '기타'는 "기타: 내용 / 충족 기준: 기준" 형식으로 충족 기준을 함께 적는다
# G40: 정보변경 소명이 불인정된 건은 대리점 서류가 아닌 회사의 직접 확인을 조건으로만 승인할 수 있다 (C11-3)
DIRECT_CHECK = "회사 직접 확인(은행 예금주 조회 또는 대표자 확인)"
# [가정] G54 (11/30 수정): 회수 계획 기간 — 실무 경향(기본 짧게, 길면 사유·상위 확인) + R7 90일 기준
# 11/30 사후검토 상신 = 1~5월 전결 부서의 당시 사실 진술 (판단이 아니라 D1·D3 빈칸을 채우는 진술, 증빙 아님)
POST_STMT_SUM = ("있었음", "없었음", "모름")  # 승인 요청서에 그룹 합산액이 적혀 있었는지
POST_STMT_KNOWN = ("알았음", "몰랐음", "모름")  # 당시 세 곳이 관련자인 줄 알았는지
PLAN_STD_RUNS = 3  # 3회차(약 3개월) 이내 = 채권관리팀 바로 확정, 넘으면 "장기 계획" (사유 필수)
PLAN_MAX_RUNS = 6  # 6회차(약 6개월) 마감이 상한 — 넘으면 회수 계획으로 인정하지 않음
AR_PLAN_CHECK = "채권관리팀 회수 계획 확인"  # 11/23 G46: 90일 이하 채권 위험 건의 건별 조건 (담당 = 채권관리팀)
CONDITION_OPTIONS = ("소명 회신 제출", "실적 근거 자료 제출(주문·출하 내역)", "대표자 동일인 확인", DIRECT_CHECK)     + ((AR_PLAN_CHECK,) if AR_OFFSET_FLOW else ())  # 12/09: 30일 초과 연체는 이체 때 자동 보류(B+) → 회수 계획 확인 조건 없앰
# 시스템이 이미 막는 조건 → 조건으로 받지 않는다(중복 조건은 확인 작업만 늘림, C13)
CONDITION_BLOCKED = {"협의 완료": "채권 협의 완료는 이미 지급 조건에 포함되어 있습니다(채권 협의 작업이 끝나야 지급예정, P5)"}
RISK_NOTE_MIN = 30  # G32 [가정] 위험 조건 건의 영업지원팀 직접 판단 최소 글자 수 (11/23: 승인 상신에선 폐지, 사후검토 G36만)

# G46 [가정] 규칙 근처 위험 후보 (11/23). 코드는 후보만 고르고 판단은 AI(Gemini)가 한다. 규칙 결과를 바꾸지 않는다.
NEAR_TIMING_MARGIN = 10  # 시점 위험 '근접': 지급일 기준 연체일이 90일 이하지만 이 일수 안으로 가까움 (11/23, 예: 86일)
NEAR_AR_MULTIPLE = 10.0  # 규모 위험: 미회수 채권이 이번 장려금의 몇 배 이상 (다른 신호와 겹칠 때만 후보)
NEAR_AR_LARGE = 15.0     # 규모 위험: 이 배수 이상이면 단독으로도 후보 (11/23)
NEAR_COLLECT_PCT = 65    # 규모 위험: 회수율(%)이 이 값 미만
NEAR_SUM_OVER = True     # 관계 위험: 1개 항목만 같은 쌍의 월 합산이 200만원을 넘을 때만 후보
OPINIONS = ("동의", "수정", "반대")  # G32 영업지원팀의 브리핑 의견 — 11/22 이후 받지 않음(이전 상신 기록 표시용)

# G39 그룹 합본 소명: 유형별 질문과 인정 가능한 증빙 (C11-2). 질문 문장은 대리점 요청서에 그대로 나가므로
# 묶은 이유·규칙·내부 판단 메모를 넣지 않는다(C16). 내부 사유는 작업 상세 reason에만 남긴다
INQUIRY_QUESTIONS = {
    "관계": ("{members}의 대표자·주소·정산계좌 등 정보를 함께 쓰는 사유",
             ["사업자등록증", "사업장 임대차계약서 또는 사용 확인서", "법인·지분 관계 확인 자료"]),
    "입금계좌": ("{agency}의 입금({deposits})이 다른 대리점 정산계좌에서 이루어진 사유", ["대납 합의서 또는 확인서", "입금 계좌 거래 내역"]),
    # 11/30 조건부 승인 조건 '소명 회신 제출' → 소명 요청으로 (소명 탭에서 요청·회신·완료)
    "조건소명": ("{agency}와 관련된 거래 관계·입금 정황 등 지급 확인 자료 제출", ["거래 관계 확인서", "입금 계좌 거래 내역"]),
    # 11/30 C21: 그룹 밖 계좌 입금이면 두 대리점의 관계도 묻는다 (숨은 관계 가능성, 정황 ≠ 부정 M6)
    "입금계좌관계": ("{agency}와 입금에 쓴 계좌의 주인({members})의 관계", ["관계 확인서(지분·대표·거래 관계)", "대납 약정서"]),
    "정보변경": ("{agency}의 대리점 정보(정산계좌 등) 변경 사유", ["변경 후 통장 사본", "변경 사유 확인서"]),
    "과거관계": ("2026년 1~5월에도 위와 같은 관계였는지 여부", ["당시 사업자등록증·계약서"]),
    "건별보류": ("{rebates} 장려금의 실적 근거 확인 요청", ["실적 근거 자료(주문·출하 내역)"]),
    # 11/23 G46: AI가 관계 위험(식별정보 1개만 같은 쌍)을 짚은 건을 보류할 때. 상대 대리점·내부 판단은 묻지 않는다(C16)
    "관계확인": ("{agency}의 대표자 정보 확인 요청 ({rebates} 장려금 지급 확인)", ["사업자등록증", "대표자 확인 자료(신분 확인)"]),
    "계좌확인": ("{agency} 정산계좌 확인 (지급 실패)", ["정산계좌 통장 사본"]),
    "추가자료": ("앞선 회신에 대한 추가 자료 요청", ["요청한 추가 자료"]),
    # C18 결재 보류: 무엇을 확인하는지(내부 판단)는 작업 상세에만 두고, 대리점에는 중립 문장으로 묻는다
    "결재보류": ("{rebates} 장려금 지급 확인을 위한 자료 요청", ["요청한 확인 자료"]),
    # C4 사후검토(G38): 1~5월 관계 확인. 6월 소명과 같은 회신으로 묻고, 결정은 사후검토에서 따로 한다
    "사후관계확인": ("2026년 1~5월 장려금 지급 당시 {members}가 대표자·사업장·정산계좌를 함께 쓰는 관계였는지와 그 기간",
                 ["당시 사업자등록증·계약서", "당시 정산계좌 통장 사본"]),
    "사후추가확인": ("2026년 1~5월 관계에 대한 추가 확인 요청", ["요청한 추가 자료"]),
}
POST_CONFLICT = "1~5월 전결 부서 상신(이해충돌)"  # G36 보완책 ④: 영업지원팀이 자기 전결 건을 상신한다는 표시


# 11/30 C21 [가정] G3 보완: 다른 대리점 계좌 입금의 '반복' = 최근 6개월 안 서로 다른 2개 달 이상 (원본 근거 없음, 설정값)
DEPOSIT_REPEAT_WINDOW_DAYS = 183
DEPOSIT_REPEAT_MONTHS = 2
