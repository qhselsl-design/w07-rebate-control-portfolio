"""상태·종류 값 (J13 S8 안 D: 한국어 문자열 + 파이썬 Enum).

DB에는 한국어 값이 그대로 들어가고, 목록 밖 값은 Enum 변환에서 즉시 오류가 난다.
"""
from __future__ import annotations

from enum import Enum


class KoEnum(str, Enum):
    def __str__(self) -> str:  # 출력·저장 시 한국어 값 그대로
        return self.value


class ClaimStatus(KoEnum):
    """장려금 상태 11개 (P5 ①). '지금 어디'만 나타내고, 누가 무엇을 정했는지는 작업 결정에 쌓는다."""

    접수 = "접수"
    관련자검토중 = "관련자검토중"
    승인대기 = "승인대기"
    소명대기 = "소명대기"
    채권협의대기 = "채권협의대기"
    조건이행대기 = "조건이행대기"
    지급예정 = "지급예정"
    지급완료 = "지급완료"
    지급실패 = "지급실패"
    반려 = "반려"
    사후검토필요 = "사후검토필요"
    # C4 사후검토 결과 (11/22): 돈은 이미 나간 상태에서 결재 절차를 채웠는지, 회수 협의 중인지
    사후승인완료 = "사후승인완료"
    회수협의중 = "회수협의중"
    회수협의완료 = "회수협의완료"


WAITING = {ClaimStatus.승인대기, ClaimStatus.소명대기, ClaimStatus.채권협의대기, ClaimStatus.조건이행대기}

# 허용 상태 변화표 (P5 ④). 표에 없는 변화는 오류로 멈춘다.
ALLOWED: dict[ClaimStatus, set[ClaimStatus]] = {
    ClaimStatus.접수: {ClaimStatus.관련자검토중},
    ClaimStatus.관련자검토중: WAITING | {ClaimStatus.반려},
    **{s: (WAITING - {s}) | {ClaimStatus.지급예정, ClaimStatus.반려} for s in WAITING},
    ClaimStatus.지급예정: WAITING | {ClaimStatus.지급완료, ClaimStatus.지급실패, ClaimStatus.반려},
    ClaimStatus.지급실패: WAITING | {ClaimStatus.지급예정, ClaimStatus.반려},
    ClaimStatus.지급완료: {ClaimStatus.사후검토필요},
    ClaimStatus.사후검토필요: {ClaimStatus.지급완료, ClaimStatus.사후승인완료, ClaimStatus.회수협의중},
    ClaimStatus.사후승인완료: {ClaimStatus.사후검토필요},
    ClaimStatus.회수협의중: {ClaimStatus.회수협의완료, ClaimStatus.사후검토필요},
    ClaimStatus.회수협의완료: {ClaimStatus.사후검토필요},
    ClaimStatus.반려: {ClaimStatus.관련자검토중},  # 재상신일 때만
}


class WorkKind(KoEnum):
    """작업 종류 (S11). ID 약자는 PREFIX에서 자동 부여 (S7)."""

    승인 = "승인"
    소명요청 = "소명요청"
    채권협의 = "채권협의"
    사후검토 = "사후검토"
    조건이행 = "조건이행"
    에스컬레이션 = "에스컬레이션"


PREFIX = {
    WorkKind.승인: "AP",
    WorkKind.소명요청: "IQ",
    WorkKind.채권협의: "CO",
    WorkKind.사후검토: "PR",
    WorkKind.조건이행: "CD",
    WorkKind.에스컬레이션: "ES",
}


class WorkStatus(KoEnum):
    """작업 상태 5개 (P5 ⑤). 열린 작업 = 열림·검토중·기한경과."""

    열림 = "열림"
    검토중 = "검토중"
    완료 = "완료"
    기한경과 = "기한경과"
    취소 = "취소"


OPEN_WORK = {WorkStatus.열림, WorkStatus.검토중, WorkStatus.기한경과}


class EventType(KoEnum):
    """사건 종류 (P4): 입력 6종 + 원본 적재. 기한경과·재계산·발송은 시스템이 계산해 이력에만 남긴다."""

    원본적재 = "원본적재"
    마스터정정 = "마스터정정"
    입금 = "입금"
    소명회신 = "소명회신"
    작업결정 = "작업결정"
    은행회신 = "은행회신"
    날짜진행 = "날짜진행"
    기준채택 = "기준채택"  # 12/07 2 규칙 검증: 마스터관리담당이 부정 정황 규칙 묶음을 채택 (감사 이력에 남고 1 부정 진단이 씀)
    정책확정 = "정책확정"  # 12/07 5 정책 선택: 경영진이 지급 기준(조합식, w07/policy_spec.py)을 확정 → 2 규칙 검증이 읽음
    흔적규칙채택 = "흔적규칙채택"  # 12/07 2 규칙 검증: 확정 정책의 구멍마다 흔적 규칙 후보를 마스터관리담당이 채택 (w07/hole_rules.py)


class Decision(KoEnum):
    # 승인 작업 (P6)
    # 상신: 한도 초과 결재의 영업지원팀 단계. 검토 후 영업임원에게 올림(승인이 아님, C12)
    상신 = "상신"
    승인 = "승인"
    조건부승인 = "조건부 승인"
    # C18·G41: 판단 유보. 모든 건 보류 + 확인할 내용·소명·기한, 회신 뒤 같은 결재자에게 돌아옴 (원본 흐름도 '승인·소명 대기')
    보류 = "보류"
    반려 = "반려"
    # 소명 작업 (P4). 인정 = 변경 사유 확인(보류만 해제, 합산 유지). 관계 단절 주장은 영업임원에게 상신 (G8 C안)
    인정 = "인정"
    불인정 = "불인정"
    요청발송 = "요청 발송"  # 11/30 소명 요청서를 대리점에 보냄 (기록만, 회신 대기)
    추가자료요청 = "추가자료 요청"
    관계해소상신 = "관계 해소 상신"
    # 관계 해소 확인 (영업임원, 에스컬레이션 작업): 결재 권한을 낮추는 판단이라 작성자와 분리 (T22)
    해소확인 = "관계 해소 확인"
    해소불인정 = "관계 해소 불인정"
    # 채권 협의 (S1 시나리오: 상계 후 지급 / 그대로 지급 / 보류는 건별 결과)
    상계후지급 = "상계 후 지급"
    그대로지급 = "그대로 지급"
    # 11/27: 대리점(관련자 그룹은 그룹)마다 전액 상계 / 일부 상계 / 그대로 지급 / 보류를 따로 정함 (payload agency_plan)
    대리점별 = "대리점별 결정"
    # 11/27 G49 ⑤: 채권 검토 보류 뒤 확인 대기 단계에서 채권관리팀이 해제 조건 충족을 기록 → 재검토로
    확인완료 = "확인 완료"
    # 조건 이행
    이행 = "이행"
    미이행 = "미이행"
    # 사후검토·에스컬레이션
    확인 = "확인"
    # C4 권한 미달 지급 사후검토 (영업임원, 관계 확인 회신 뒤). 회수 협의 작업은 결과 기록
    사후승인 = "사후 승인"
    회수협의 = "회수 협의"
    추가확인요청 = "추가 확인 요청"
    회수결과 = "회수 결과 기록"
    # 12/07 규칙 신호 확인 (사후검토 type=규칙신호, 내부통제담당). 결과는 다음 2 규칙 검증의 정답으로 쓰인다
    정황있음 = "소명 필요"
    정상확인 = "문제없음"


DECISIONS_BY_KIND = {  # 순서 = 터미널에 보이는 번호 순서
    WorkKind.승인: (Decision.승인, Decision.조건부승인, Decision.보류, Decision.반려),
    WorkKind.소명요청: (Decision.인정, Decision.추가자료요청, Decision.불인정, Decision.관계해소상신),
    WorkKind.채권협의: (Decision.대리점별, Decision.상계후지급, Decision.그대로지급),
    WorkKind.조건이행: (Decision.이행, Decision.미이행),
    WorkKind.사후검토: (Decision.확인,),
    WorkKind.에스컬레이션: (Decision.확인,),
}
# 관계 해소 확인 작업(에스컬레이션 종류, detail.type = "관계해소")에서만 쓰는 결정
RELEASE_DECISIONS = (Decision.해소확인, Decision.해소불인정)
# C4 권한 미달 사후검토(detail.type = "권한미달"): 영업지원팀 상신 → (관계 확인 회신) → 영업임원 3갈래 (G36)
POST_DECISIONS = (Decision.사후승인, Decision.회수협의, Decision.추가확인요청)
# 한도 초과 결재의 상신 단계(detail.단계 = "상신")에서 영업지원팀이 쓰는 결정 (C12). 보류는 건별 결과로
SUBMIT_DECISIONS = (Decision.상신, Decision.반려)
# 12/07 규칙 신호 확인: 소명 필요 = 규칙이 맞게 잡음, 문제없음 = 잘못 잡음 (rules_spec.outcomes가 읽음)
RULE_DECISIONS = (Decision.정황있음, Decision.정상확인)


class ItemResult(KoEnum):
    """건별 결과 (P6). '통과'는 송금이 아니라 이번 결정을 그대로 따른다는 뜻."""

    통과 = "통과"
    보류 = "보류"
    반려 = "반려"
    제외 = "제외"  # 시스템: 재판정·반려로 이 작업에서 빠짐


class Actor(KoEnum):
    시스템 = "시스템"
    AI = "AI"
    사람 = "사람"
