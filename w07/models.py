"""W07 판매장려금 지급통제 — 데이터 모델.

모든 객체는 불변(frozen)이다. 원본 기록과 우리 팀이 추가한 모의 입력은
`source` 필드로 구분한다(A05: 원본·가정·합성 구분).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

SOURCE_ORIGINAL = "원본"
SOURCE_MOCK = "모의"


@dataclass(frozen=True)
class Agency:
    """대리점 마스터의 한 버전. 정정이 들어오면 덮어쓰지 않고 새 버전을 추가한다."""

    agency_id: str
    name: str
    representative: str
    business_reg_no: str
    address: str
    bank_account: str
    rebate_eligible: bool
    valid_from: date  # 적용일: 이 버전이 판정에 반영되기 시작한 날 (원본은 registered_date)
    source: str = SOURCE_ORIGINAL
    event_id: Optional[str] = None  # 이 버전을 만든 사건 (원본은 None)


@dataclass(frozen=True)
class Event:
    """모든 입력(원본 적재·정정·회신·결정)을 사건으로 기록한다.

    날짜 3가지를 구분한다 (A05 §2, 설계 v2.0 §4.5)
    - occurred_at: 발생일 — 사실이 실제로 생긴 날 (감사 추적용)
    - received_at: 접수일 — 회사가 알게 된 날 (처리 순서·기한 계산용)
    - effective_from: 적용일 — 판정에 반영하기 시작하는 날 (R8)
    """

    event_id: str
    event_type: str
    occurred_at: date
    received_at: date
    effective_from: date
    source: str
    original_ref: str  # 연결된 원본 파일과 행 (예: m_agency_cv.csv#D-037)
    reason: str  # 생성 이유
    payload: dict = field(default_factory=dict, compare=False, hash=False)


@dataclass(frozen=True)
class Deposit:
    """대리점이 회사에 실제로 입금한 내역(회수). 지급계좌가 아니다."""

    deposit_id: str
    agency_id: str
    deposit_date: date
    amount: int
    bank_account: str
    matched_ar_id: str
    source: str = SOURCE_ORIGINAL


@dataclass(frozen=True)
class Receivable:
    """대리점 매출채권. aging_days는 원본 스냅샷(2026-07-01) 기준."""

    ar_id: str
    agency_id: str
    invoice_date: date
    due_date: date
    amount: int
    outstanding: int
    aging_days: int


@dataclass(frozen=True)
class Rebate:
    """월별 판매장려금 한 건."""

    rebate_id: str
    agency_id: str
    period_ym: str  # "2026-06"
    sales: int
    amount: int
    status: str  # 승인 / 미지급 / 반려
    approver: Optional[str]  # 원본 승인자, 없으면 None
    payment_date: Optional[date]


@dataclass(frozen=True)
class Link:
    """두 대리점 사이의 관련자 연결(식별정보 2개 이상 일치)."""

    a: str
    b: str
    matched: tuple[str, ...]  # 일치한 항목 이름(대표자/주소/정산계좌)


@dataclass(frozen=True)
class NearMiss:
    """식별정보가 1개만 일치해 연결로 보지 않은 쌍(동명이인 등). 설명용으로 남긴다."""

    a: str
    b: str
    matched: tuple[str, ...]


@dataclass(frozen=True)
class DepositEvidence:
    """입금 계좌가 입금한 대리점의 마스터 계좌와 다르고, 다른 대리점의 계좌와 같은 정황.

    결정 사항(초안): 그룹을 만드는 근거로 쓰지 않고 '보조 정황'으로만 표시해 소명 대상에 포함한다.
    """

    deposit_id: str
    payer_agency: str
    deposit_date: date
    amount: int
    account: str
    account_owners: tuple[str, ...]


@dataclass(frozen=True)
class PartyGroup:
    """관련자 그룹(연결의 전이 폐포). 구성원이 2곳 이상인 경우만 만든다."""

    group_id: str
    members: tuple[str, ...]
    links: tuple[Link, ...]


@dataclass(frozen=True)
class ClaimEval:
    """장려금 한 건에 대한 엔진 판정 결과."""

    rebate_id: str
    agency_id: str
    period_ym: str
    amount: int
    status: str
    original_approver: Optional[str]
    group_id: Optional[str]
    group_members: tuple[str, ...]
    group_sum: int
    required_approver: str
    authority_gap: bool  # 이미 승인됐지만 원본 승인자가 필요 승인권자보다 낮음
    overdue_ar_amount: int  # 그룹 전체의 90일 초과 미수 잔액
    flags: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class EvaluationResult:
    basis: str  # period_end / current
    as_of: date
    claims: tuple[ClaimEval, ...]
    groups_by_period: dict
    near_misses_by_period: dict
    evidence_by_period: dict

    def claim(self, rebate_id: str) -> ClaimEval:
        for c in self.claims:
            if c.rebate_id == rebate_id:
                return c
        raise KeyError(rebate_id)
