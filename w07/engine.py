"""규칙 엔진: 관련자 연결 → 그룹(전이) → 그룹 합산·승인권자 판정 → 변경 전후 비교.

AI를 쓰지 않는 결정론적 코드다. 같은 입력이면 항상 같은 결과가 나와야 재현·감사가 가능하다.

규칙 근거
- R1 동일 관련자: 대표자·주소·정산계좌 중 2개 이상 일치 (data_dictionary §4)
- R2 일치 관계는 전이적으로 연결해 한 그룹 (data_dictionary §4)
- R3 실입금 계좌도 대조 (data_dictionary §4) → 초안 결정: 보조 정황으로만 표시
- R4 그룹 월 합산 2,000,000원 이하 영업지원팀 전결, 초과 영업임원 (approval_authority_policy)
- R7 [교육용 가정] 그룹에 90일 초과 미수채권이 있으면 지급 전 채권관리팀 협의 필요
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from itertools import combinations
from typing import Iterable, Optional

from .loader import Dataset
from .models import (
    Agency,
    ClaimEval,
    Deposit,
    DepositEvidence,
    EvaluationResult,
    Link,
    NearMiss,
    PartyGroup,
)

THRESHOLD_KRW = 2_000_000
OVERDUE_DAYS = 90
APPROVER_LOW = "영업지원팀"
APPROVER_HIGH = "영업임원"
AS_OF = date(2026, 7, 1)

STATUS_REJECTED = "반려"
STATUS_APPROVED = "승인"

FLAG_RELATED = "관련자그룹"
FLAG_EXEC = "영업임원승인필요"
FLAG_GAP = "권한미달승인"
FLAG_AR = "채권협의필요"
FLAG_DEPOSIT = "입금계좌공유정황"

ID_FIELDS = (
    ("representative", "대표자"),
    ("address", "주소"),
    ("bank_account", "정산계좌"),
)

BASIS_PERIOD_END = "period_end"  # 청구 귀속월 말일 기준 마스터로 판정 (초안 추천)
BASIS_CURRENT = "current"  # 기준일(as_of) 현재 마스터로 모든 기간을 판정


# ---------------------------------------------------------------- 마스터 버전

def period_end(period_ym: str) -> date:
    y, m = (int(x) for x in period_ym.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def master_as_of(agencies: Iterable[Agency], on: date) -> dict[str, Agency]:
    """각 대리점에 대해 `on` 시점에 유효한 최신 버전을 고른다."""
    chosen: dict[str, Agency] = {}
    for a in agencies:
        if a.valid_from > on:
            continue
        cur = chosen.get(a.agency_id)
        if cur is None or a.valid_from >= cur.valid_from:
            chosen[a.agency_id] = a
    return chosen


# ---------------------------------------------------------------- R1 연결

def _matched_fields(x: Agency, y: Agency) -> tuple[str, ...]:
    return tuple(label for attr, label in ID_FIELDS if getattr(x, attr) == getattr(y, attr))


def build_links(master: dict[str, Agency]) -> tuple[list[Link], list[NearMiss]]:
    links: list[Link] = []
    near: list[NearMiss] = []
    for a_id, b_id in combinations(sorted(master), 2):
        matched = _matched_fields(master[a_id], master[b_id])
        if len(matched) >= 2:
            links.append(Link(a_id, b_id, matched))
        elif len(matched) == 1:
            near.append(NearMiss(a_id, b_id, matched))
    return links, near


# ---------------------------------------------------------------- R2 그룹

def build_groups(agency_ids: Iterable[str], links: Iterable[Link]) -> list[PartyGroup]:
    """Union-Find로 연결을 전이적으로 묶는다. 구성원 2곳 이상만 그룹으로 반환."""
    links = list(links)
    parent = {a: a for a in agency_ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for l in links:
        ra, rb = find(l.a), find(l.b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    members: dict[str, list[str]] = defaultdict(list)
    for a in parent:
        members[find(a)].append(a)

    multi = sorted((tuple(sorted(m)) for m in members.values() if len(m) > 1))
    groups = []
    for i, ms in enumerate(multi, start=1):
        ms_set = set(ms)
        g_links = tuple(l for l in links if l.a in ms_set and l.b in ms_set)
        groups.append(PartyGroup(f"G-{i:02d}", ms, g_links))
    return groups


# ---------------------------------------------------------------- R3 입금 계좌 정황

def deposit_evidence(master: dict[str, Agency], deposits: Iterable[Deposit], until: date) -> list[DepositEvidence]:
    owners_by_account: dict[str, list[str]] = defaultdict(list)
    for a in master.values():
        owners_by_account[a.bank_account].append(a.agency_id)

    out = []
    for d in sorted(deposits, key=lambda d: d.deposit_id):
        if d.deposit_date > until:
            continue
        payer = master.get(d.agency_id)
        if payer is None or d.bank_account == payer.bank_account:
            continue
        owners = tuple(sorted(o for o in owners_by_account.get(d.bank_account, []) if o != d.agency_id))
        if owners:
            out.append(DepositEvidence(d.deposit_id, d.agency_id, d.deposit_date, d.amount, d.bank_account, owners))
    return out


# ---------------------------------------------------------------- R4·R7 판정

def required_approver(group_sum: int) -> str:
    return APPROVER_HIGH if group_sum > THRESHOLD_KRW else APPROVER_LOW


def evaluate(
    ds: Dataset,
    basis: str = BASIS_PERIOD_END,
    as_of: date = AS_OF,
    extra_agency_versions: Iterable[Agency] = (),
    periods: Optional[Iterable[str]] = None,
) -> EvaluationResult:
    """장려금 전 건을 판정한다.

    - 반려 건은 지급되지 않으므로 그룹 합산에서 제외한다.
    - 채권 연체는 원본 스냅샷(2026-07-01)의 aging_days를 그대로 쓴다.
    """
    if basis not in (BASIS_PERIOD_END, BASIS_CURRENT):
        raise ValueError(f"알 수 없는 basis: {basis}")

    all_versions = list(ds.agencies) + list(extra_agency_versions)
    target_periods = sorted(set(periods) if periods else {r.period_ym for r in ds.rebates})

    overdue_by_agency: dict[str, int] = defaultdict(int)
    for ar in ds.receivables:
        if ar.aging_days > OVERDUE_DAYS:
            overdue_by_agency[ar.agency_id] += ar.outstanding

    claims: list[ClaimEval] = []
    groups_by_period: dict[str, list[PartyGroup]] = {}
    near_by_period: dict[str, list[NearMiss]] = {}
    evidence_by_period: dict[str, list[DepositEvidence]] = {}

    for p in target_periods:
        on = period_end(p) if basis == BASIS_PERIOD_END else as_of
        master = master_as_of(all_versions, on)
        links, near = build_links(master)
        groups = build_groups(master.keys(), links)
        evidence = deposit_evidence(master, ds.deposits, until=on)
        groups_by_period[p], near_by_period[p], evidence_by_period[p] = groups, near, evidence

        group_of = {m: g for g in groups for m in g.members}
        evidence_agencies = {e.payer_agency for e in evidence} | {o for e in evidence for o in e.account_owners}

        period_rebates = [r for r in ds.rebates if r.period_ym == p]
        paid_amount_by_agency: dict[str, int] = defaultdict(int)
        for r in period_rebates:
            if r.status != STATUS_REJECTED:
                paid_amount_by_agency[r.agency_id] += r.amount

        for r in sorted(period_rebates, key=lambda r: r.rebate_id):
            g = group_of.get(r.agency_id)
            members = g.members if g else (r.agency_id,)
            g_sum = sum(paid_amount_by_agency[m] for m in members)
            need = required_approver(g_sum)
            gap = r.status == STATUS_APPROVED and need == APPROVER_HIGH and r.approver != APPROVER_HIGH
            overdue = sum(overdue_by_agency[m] for m in members)

            flags = []
            if g:
                flags.append(FLAG_RELATED)
            if need == APPROVER_HIGH:
                flags.append(FLAG_EXEC)
            if gap:
                flags.append(FLAG_GAP)
            if overdue > 0:
                flags.append(FLAG_AR)
            if r.agency_id in evidence_agencies:
                flags.append(FLAG_DEPOSIT)

            claims.append(
                ClaimEval(
                    rebate_id=r.rebate_id,
                    agency_id=r.agency_id,
                    period_ym=p,
                    amount=r.amount,
                    status=r.status,
                    original_approver=r.approver,
                    group_id=g.group_id if g else None,
                    group_members=members,
                    group_sum=g_sum,
                    required_approver=need,
                    authority_gap=gap,
                    overdue_ar_amount=overdue,
                    flags=tuple(flags),
                )
            )

    return EvaluationResult(basis, as_of, tuple(claims), groups_by_period, near_by_period, evidence_by_period)


# ---------------------------------------------------------------- 변경 전후 비교

COMPARED_FIELDS = ("group_members", "group_sum", "required_approver", "flags")

ACTION_REAPPROVE = "재승인 필요"  # 아직 지급 전 → 승인 단계로 되돌림
ACTION_POST_REVIEW = "사후검토 필요"  # 이미 승인·지급 → 되돌리지 않고 검토 작업 생성
ACTION_INFO = "참고"  # 반려 건 등


def diff(before: EvaluationResult, after: EvaluationResult) -> list[dict]:
    """같은 장려금 건의 판정이 달라진 항목과, 그에 따른 후속 조치를 돌려준다."""
    changes = []
    after_by_id = {c.rebate_id: c for c in after.claims}
    for b in before.claims:
        a = after_by_id.get(b.rebate_id)
        if a is None:
            continue
        fields = {f: (getattr(b, f), getattr(a, f)) for f in COMPARED_FIELDS if getattr(b, f) != getattr(a, f)}
        if not fields:
            continue
        if b.status == STATUS_APPROVED:
            action = ACTION_POST_REVIEW
        elif b.status == STATUS_REJECTED:
            action = ACTION_INFO
        else:
            action = ACTION_REAPPROVE if "required_approver" in fields or "group_members" in fields else ACTION_INFO
        changes.append({"rebate_id": b.rebate_id, "agency_id": b.agency_id, "period_ym": b.period_ym,
                        "status": b.status, "changes": fields, "action": action})
    return changes
