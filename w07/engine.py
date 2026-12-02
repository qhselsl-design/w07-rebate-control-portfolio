"""규칙 엔진: 관련자 연결 → 그룹(전이) → 그룹 합산·승인권자 판정 → 변경 전후 비교.

AI를 쓰지 않는 결정론적 코드다. 같은 입력이면 항상 같은 결과가 나와야 재현·감사가 가능하다.

규칙 근거 (설계 초안 v2.0 §4.3)
- R1 동일 관련자: 대표자·주소·정산계좌 중 2개 이상 일치 (data_dictionary §4)
- R2 일치 관계는 전이적으로 연결해 한 그룹 (data_dictionary §4)
- R3 실입금 계좌도 대조 → 그룹 형성에는 쓰지 않고 보조 정황으로 표시
       입금 당시의 정황은 뒤에 마스터를 고쳐도 남는다 (정정으로 정황을 지우는 우회 방지)
- R4 그룹 월 합산 2,000,000원 이하 영업지원팀 전결, 초과 영업임원 (approval_authority_policy)
- R5 관계 정황은 소명 대상이지 부정 확정이 아님 → 엔진은 표시만 하고 지급을 막지 않음
- R6 변경 시 지급 전 건은 재판정, 지급 후 건은 사후검토 (diff)
- R7 [교육용 가정] 지금 결정하는 미지급 건의 그룹에 90일 초과 미수채권이 있으면 채권관리팀 협의 필요
- R8 판정은 적용일 기준 마스터로 한다 (기본: 귀속월 말일)
- R9 [교육용 가정] 관련자 그룹 구성원의 식별정보가 바뀌어 그룹에서 빠지게 되면,
       소명이 확인되기 전까지는 변경 전 그룹에 남겨 두고 보류 표시 (통제 우회 방지)
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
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
STATUS_PENDING = "미지급"

FLAG_RELATED = "관련자그룹"
FLAG_EXEC = "영업임원승인필요"
FLAG_GAP = "권한미달승인"
FLAG_AR = "채권협의필요"
FLAG_DEPOSIT = "입금계좌공유정황"
FLAG_HOLD = "정보변경소명필요"  # R9
FLAG_INELIGIBLE = "장려금대상아님"

ID_FIELDS = (
    ("representative", "대표자"),
    ("address", "주소"),
    ("bank_account", "정산계좌"),
)
R9_LINK_LABEL = "변경 전 연결 유지(R9)"

BASIS_PERIOD_END = "period_end"  # 청구 귀속월 말일 기준 마스터로 판정 (R8, 추천)
BASIS_CURRENT = "current"  # 기준일(as_of) 현재 마스터로 모든 기간을 판정 (비교용)

SUM_BY_PERIOD = "period"  # 귀속월별 합산 (기본)
SUM_BY_PAYMENT = "payment"  # 지급월별 합산 (미지급 건은 귀속월 다음 달 지급으로 가정)


# ---------------------------------------------------------------- 날짜·마스터 버전

def period_end(period_ym: str) -> date:
    y, m = (int(x) for x in period_ym.split("-"))
    return date(y, m, calendar.monthrange(y, m)[1])


def next_month(period_ym: str) -> str:
    y, m = (int(x) for x in period_ym.split("-"))
    y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return f"{y:04d}-{m:02d}"


def master_as_of(agencies: Iterable[Agency], on: date) -> dict[str, Agency]:
    """각 대리점에 대해 `on` 시점에 유효한 최신 버전을 고른다 (R8)."""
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
    """Union-Find로 연결을 전이적으로 묶는다. 구성원 2곳 이상만 그룹으로 반환.

    여기서 붙이는 G-nn은 임시 번호다. 기간을 넘어 같은 그룹을 같은 ID로 부르려면 GroupRegistry를 쓴다.
    """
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

    multi = sorted(tuple(sorted(m)) for m in members.values() if len(m) > 1)
    groups = []
    for i, ms in enumerate(multi, start=1):
        ms_set = set(ms)
        g_links = tuple(l for l in links if l.a in ms_set and l.b in ms_set)
        groups.append(PartyGroup(f"G-{i:02d}", ms, g_links))
    return groups


class GroupRegistry:
    """그룹에 고정 ID를 붙인다.

    새로 계산한 그룹이 이전에 등록된 그룹과 구성원이 겹치면 그 ID를 그대로 쓰고(가장 많이 겹치는 그룹),
    겹치는 그룹이 없을 때만 새 번호를 준다. 그래서 구성원이 일부 바뀌어도 승인 요청·소명 작업이
    같은 그룹을 계속 가리킨다.
    """

    def __init__(self) -> None:
        self.known: dict[str, frozenset[str]] = {}
        self._seq = 0

    def assign(self, groups: list[PartyGroup]) -> list[PartyGroup]:
        used: set[str] = set()
        out = []
        for g in groups:
            members = set(g.members)
            best, best_overlap = None, 0
            for gid in sorted(self.known):
                if gid in used:
                    continue
                overlap = len(members & self.known[gid])
                if overlap > best_overlap:
                    best, best_overlap = gid, overlap
            if best is None:
                self._seq += 1
                best = f"G-{self._seq:02d}"
            self.known[best] = frozenset(members)
            used.add(best)
            out.append(replace(g, group_id=best))
        return out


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


def recorded_evidence(original: list[Agency], all_versions: list[Agency], deposits: Iterable[Deposit]) -> list[DepositEvidence]:
    """입금 당시의 정황. 입금일에 유효한 마스터를 두 가지로 본다.

    - 정정 포함: 정정된 계좌로 들어온 입금도 그 뒤의 정정으로 지워지지 않게
    - 원본만: 적용일을 입금일 전으로 소급한 정정으로도 원본에서 보인 정황이 지워지지 않게
    """
    out = []
    for d in deposits:
        for versions in (original, all_versions):
            out.extend(deposit_evidence(master_as_of(versions, d.deposit_date), [d], until=d.deposit_date))
    return out


def merge_evidence(items: Iterable[DepositEvidence]) -> list[DepositEvidence]:
    """같은 입금은 한 줄로 합치고 계좌 주인은 모두 남긴다."""
    found: dict[str, DepositEvidence] = {}
    for e in items:
        owners = set(e.account_owners)
        if e.deposit_id in found:
            owners |= set(found[e.deposit_id].account_owners)
        found[e.deposit_id] = replace(e, account_owners=tuple(sorted(owners)))
    return [found[k] for k in sorted(found)]


def deposit_pattern(evidence: Iterable[DepositEvidence], deposits: Iterable[Deposit], group_of: dict[str, str],
                    today: date, window_days: int = 183, min_months: int = 2) -> dict[str, dict]:
    """11/30 C21: 입금한 대리점별 '다른 대리점 계좌 입금' 패턴 (사실만, 판정 표시는 바꾸지 않음).
    그룹: 입금한 곳과 계좌 주인이 모두 같은 관련자 그룹이면 '안'(자금 이동·합산 근거 강화), 아니면 '밖'(숨은 관계 가능성).
    반복: 최근 window_days 안 서로 다른 min_months개 달 이상 ([가정] G3). 비중: 그 대리점 입금(파일 기록) 금액 중 몫."""
    by = defaultdict(dict)
    for e in evidence:
        by[e.payer_agency][e.deposit_id] = e
    mine = defaultdict(int)
    for d in deposits:
        mine[d.agency_id] += d.amount
    out = {}
    for payer, evs in sorted(by.items()):
        evs = sorted(evs.values(), key=lambda e: (e.deposit_date, e.deposit_id))
        owners = sorted({o for e in evs for o in e.account_owners})
        g = group_of.get(payer)
        inside = bool(g) and all(group_of.get(o) == g for o in owners)
        recent = sorted({e.deposit_date.strftime("%Y-%m") for e in evs if (today - e.deposit_date).days <= window_days})
        amt = sum(e.amount for e in evs)
        out[payer] = {"건수": len(evs), "달": sorted({e.deposit_date.strftime("%Y-%m") for e in evs}), "금액": amt,
                      "비중%": round(100 * amt / mine[payer]) if mine[payer] else None, "계좌 주인": owners,
                      "그룹": "안" if inside else "밖", "반복": len(recent) >= min_months, "입금": [e.deposit_id for e in evs]}
    return out


def pattern_line(payer: str, p: dict, coverage_pct: int | None) -> str:
    """사실 한 줄. 입금 파일 한계는 이 줄에만 짧게 붙인다 (숫자가 하한이라는 뜻)."""
    kind = "그룹 안 자금 이동 · 합산 근거 강화" if p["그룹"] == "안" else "그룹 밖 계좌 · 숨은 관계 가능성"
    months = "·".join(str(int(m[5:])) for m in p["달"])
    return (f"{payer} 다른 대리점 계좌 입금 {p['건수']}건 {p['금액']:,}원 ({'·'.join(p['입금'])}) · {months}월"
            + (f" · {len(p['달'])}개 달 반복" if p["반복"] else "")
            + (f" · 입금 중 비중 {p['비중%']}%" if p["비중%"] is not None else "")
            + f" · 계좌 주인 {'·'.join(p['계좌 주인'])} · {kind}"
            + (f" (입금 기록은 회수의 {coverage_pct}%만 있음)" if coverage_pct is not None else ""))


# ---------------------------------------------------------------- R9 정보 변경 우회 방지

def held_after_change(
    all_versions: list[Agency],
    master: dict[str, Agency],
    groups_now: list[PartyGroup],
    cleared: set[str],
    acknowledged: set[str] = frozenset(),
) -> tuple[list[Link], set[str]]:
    """식별정보가 바뀌어 그룹에서 빠지게 된 대리점을 찾아, 변경 전 그룹에 묶어 두는 연결을 만든다.

    - 대상: 그 대리점의 정정 버전(첫 버전 이후 버전) 중 지금 시점까지 적용된 것 전부
    - 정정마다 직전(적용일 하루 전) 마스터로 그룹을 계산해 그때의 구성원을 모두 모은다.
      모은 구성원이 지금 그룹에 모두 있지 않으면 보류한다.
      (11/17 수정: 바로 앞 버전과만 비교하면 두 번째 정정으로 보류가 풀리는 우회가 있었다. 시행착오 T19)
    - cleared: **관계 해소가 확인된** 대리점 ID(모든 정정) 또는 정정 사건 ID(그 정정만) → 그룹에서 빠진다.
      사건 단위로 해제하면 소명 뒤에 들어온 새 정정은 다시 보류된다.
    - acknowledged: **변경 사유만 확인된** 정정 사건 ID(또는 대리점 ID) → 보류는 풀지만 변경 전 그룹·합산은 유지한다.
      (G8 C안, 2026-11-18: 소명은 관계를 확인하는 절차이지 합산을 피하는 절차가 아니다)
    """
    versions_of: dict[str, list[Agency]] = defaultdict(list)
    for v in all_versions:
        versions_of[v.agency_id].append(v)

    group_now_of = {m: set(g.members) for g in groups_now for m in g.members}
    sticky: list[Link] = []
    held: set[str] = set()
    for aid, cur in sorted(master.items()):
        if aid in cleared:
            continue
        ordered = sorted((v for v in versions_of[aid] if v.valid_from <= cur.valid_from), key=lambda v: v.valid_from)
        prior_all: set[str] = set()  # 그룹 유지 대상 (해소 확인 안 된 모든 정정)
        prior_unack: set[str] = set()  # 보류 대상 (사유 확인도 안 된 정정)
        for v in ordered[1:]:
            if v.event_id and v.event_id in cleared:
                continue
            prev_master = master_as_of(all_versions, v.valid_from - timedelta(days=1))
            prev_links, _ = build_links(prev_master)
            prev_group = next((set(g.members) for g in build_groups(prev_master, prev_links) if aid in g.members), set())
            prior_all |= prev_group - {aid}
            if aid not in acknowledged and not (v.event_id and v.event_id in acknowledged):
                prior_unack |= prev_group - {aid}
        now = group_now_of.get(aid, {aid})
        if not prior_all or prior_all <= now:
            continue
        if not prior_unack <= now:
            held.add(aid)
        for other in sorted(prior_all):
            if other in master:
                sticky.append(Link(min(aid, other), max(aid, other), (R9_LINK_LABEL,)))
    return sticky, held


# ---------------------------------------------------------------- R4·R7 판정

def required_approver(group_sum: int) -> str:
    return APPROVER_HIGH if group_sum > THRESHOLD_KRW else APPROVER_LOW


def sum_month(rebate, sum_by: str) -> str:
    """합산 기준 월. 지급월 기준이면 실제 지급일의 월, 미지급 건은 귀속월 다음 달 지급으로 가정."""
    if sum_by == SUM_BY_PERIOD:
        return rebate.period_ym
    if rebate.payment_date:
        return rebate.payment_date.strftime("%Y-%m")
    return next_month(rebate.period_ym)


def evaluate(
    ds: Dataset,
    basis: str = BASIS_PERIOD_END,
    as_of: date = AS_OF,
    extra_agency_versions: Iterable[Agency] = (),
    periods: Optional[Iterable[str]] = None,
    cleared: Iterable[str] = (),
    sum_by: str = SUM_BY_PERIOD,
    acknowledged: Iterable[str] = (),
    overdue_shift: int = 0,
) -> EvaluationResult:
    """장려금 전 건을 판정한다.

    - 반려 건은 지급되지 않으므로 그룹 합산에서 제외한다.
    - 채권 연체(R7)는 원본 스냅샷(2026-07-01) 기준이라, 지금 결정하는 미지급 건에만 적용한다.
    - overdue_shift: 12/02 R7을 지급일 기준으로 볼 때 스냅샷 연체일에 더할 일수(스냅샷 → 맞출 지급일). 0이면 스냅샷 기준.
    - cleared: 관계 해소가 확인된 대리점·정정 사건 ID (R9 그룹 유지와 보류 모두 해제)
    - acknowledged: 변경 사유만 확인된 정정 사건·대리점 ID (보류만 해제, 그룹·합산 유지)
    """
    if basis not in (BASIS_PERIOD_END, BASIS_CURRENT):
        raise ValueError(f"알 수 없는 basis: {basis}")
    if sum_by not in (SUM_BY_PERIOD, SUM_BY_PAYMENT):
        raise ValueError(f"알 수 없는 sum_by: {sum_by}")

    cleared = set(cleared)
    acknowledged = set(acknowledged)
    all_versions = list(ds.agencies) + list(extra_agency_versions)
    target_periods = sorted(set(periods) if periods else {r.period_ym for r in ds.rebates})
    registry = GroupRegistry()

    overdue_by_agency: dict[str, int] = defaultdict(int)
    for ar in ds.receivables:
        if ar.outstanding > 0 and ar.aging_days + overdue_shift > OVERDUE_DAYS:
            overdue_by_agency[ar.agency_id] += ar.outstanding

    amount_by_agency_month: dict[tuple[str, str], int] = defaultdict(int)
    for r in ds.rebates:
        if r.status != STATUS_REJECTED:
            amount_by_agency_month[(r.agency_id, sum_month(r, sum_by))] += r.amount

    claims: list[ClaimEval] = []
    groups_by_period: dict[str, list[PartyGroup]] = {}
    near_by_period: dict[str, list[NearMiss]] = {}
    evidence_by_period: dict[str, list[DepositEvidence]] = {}
    recorded = recorded_evidence(list(ds.agencies), all_versions, ds.deposits)

    for p in target_periods:
        on = period_end(p) if basis == BASIS_PERIOD_END else as_of
        master = master_as_of(all_versions, on)
        links, near = build_links(master)
        sticky, held = held_after_change(all_versions, master, build_groups(master, links), cleared, acknowledged)
        groups = registry.assign(build_groups(master, links + sticky))
        evidence = merge_evidence(deposit_evidence(master, ds.deposits, until=on)
                                  + [e for e in recorded if e.deposit_date <= on])
        groups_by_period[p], near_by_period[p], evidence_by_period[p] = groups, near, evidence

        group_of = {m: g for g in groups for m in g.members}
        evidence_agencies = {e.payer_agency for e in evidence} | {o for e in evidence for o in e.account_owners}

        for r in sorted((r for r in ds.rebates if r.period_ym == p), key=lambda r: r.rebate_id):
            g = group_of.get(r.agency_id)
            members = g.members if g else (r.agency_id,)
            key_month = sum_month(r, sum_by)
            g_sum = sum(amount_by_agency_month[(m, key_month)] for m in members)
            need = required_approver(g_sum)
            gap = r.status == STATUS_APPROVED and need == APPROVER_HIGH and r.approver != APPROVER_HIGH
            overdue = sum(overdue_by_agency[m] for m in members) if r.status == STATUS_PENDING else 0
            agency = master.get(r.agency_id)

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
            if r.agency_id in held:
                flags.append(FLAG_HOLD)
            if agency is None or not agency.rebate_eligible:
                flags.append(FLAG_INELIGIBLE)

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


# ---------------------------------------------------------------- 변경 전후 비교 → 후속 작업 (R6)

COMPARED_FIELDS = ("group_id", "group_members", "group_sum", "required_approver", "flags")

ACTION_REAPPROVE = "재승인 필요"  # 지급 전: 승인권자·그룹이 바뀜 → 승인 단계로 되돌림
ACTION_POST_REVIEW = "사후검토 필요"  # 지급 후: 되돌리지 않고 검토 작업 생성
ACTION_INQUIRY_CHANGE = "소명 요청(정보변경)"  # R9 보류 발생
ACTION_INQUIRY_DEPOSIT = "소명 요청(입금계좌)"  # 새 입금계좌 정황
ACTION_AR = "채권 협의 요청"  # R7 새로 해당
ACTION_INELIGIBLE = "지급 불가 검토"  # 장려금 대상 아님
ACTION_INFO = "참고"  # 후속 작업 없음


def _actions(before: ClaimEval, after: ClaimEval, fields: dict) -> list[str]:
    if before.status == STATUS_REJECTED:
        return [ACTION_INFO]
    if before.status == STATUS_APPROVED:
        structural = {"group_members", "group_sum", "required_approver"} & set(fields)
        return [ACTION_POST_REVIEW] if structural else [ACTION_INFO]

    new_flags = set(after.flags) - set(before.flags)
    acts = []
    if FLAG_HOLD in new_flags:
        acts.append(ACTION_INQUIRY_CHANGE)
    if FLAG_DEPOSIT in new_flags:
        acts.append(ACTION_INQUIRY_DEPOSIT)
    if "required_approver" in fields or "group_members" in fields:
        acts.append(ACTION_REAPPROVE)
    if FLAG_AR in new_flags:
        acts.append(ACTION_AR)
    if FLAG_INELIGIBLE in new_flags:
        acts.append(ACTION_INELIGIBLE)
    return acts or [ACTION_INFO]


def diff(before: EvaluationResult, after: EvaluationResult) -> list[dict]:
    """같은 장려금 건의 판정이 달라진 항목과, 그에 따라 만들어야 할 후속 작업을 돌려준다."""
    changes = []
    after_by_id = {c.rebate_id: c for c in after.claims}
    for b in before.claims:
        a = after_by_id.get(b.rebate_id)
        if a is None:
            continue
        fields = {f: (getattr(b, f), getattr(a, f)) for f in COMPARED_FIELDS if getattr(b, f) != getattr(a, f)}
        if not fields:
            continue
        changes.append({"rebate_id": b.rebate_id, "agency_id": b.agency_id, "period_ym": b.period_ym,
                        "status": b.status, "changes": fields, "actions": _actions(b, a, fields)})
    return changes
