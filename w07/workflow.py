"""사건 처리기: 사건 → 엔진 판정 → 작업 생성·종료 → 상태 계산 → 이력.

원칙 (판단사항 §13 ⑪ P1~P6)
- 사건은 접수일 → 같은 날은 사건 번호 순으로 처리한다(P2). 이른 접수일이 뒤에 오면 거부한다.
- 업무일('오늘')은 날짜진행 사건으로만 바뀐다. 컴퓨터 시계는 쓰지 않는다.
- 장려금 상태는 사람이 직접 바꾸지 않는다. 열린 작업에서 시스템이 계산한다(P5 ②).
- 지급예정 = 열린 작업 0 + 현재 판정에 대한 승인 1개 이상(P5 ③).
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Optional

from . import ai, arcard, attachments, config, engine, policy, signals
from .enums import (
    RULE_DECISIONS,
    DECISIONS_BY_KIND,
    OPEN_WORK,
    POST_DECISIONS,
    RELEASE_DECISIONS,
    SUBMIT_DECISIONS,
    Actor,
    ClaimStatus,
    Decision,
    EventType,
    ItemResult,
    WorkKind,
    WorkStatus,
)
from .loader import Dataset, load_mock_events, load_original
from .models import Agency, Deposit, Event
from .store import Store, StoreError

PAID = {ClaimStatus.지급완료, ClaimStatus.사후검토필요, ClaimStatus.사후승인완료, ClaimStatus.회수협의중,
        ClaimStatus.회수협의완료}
CLOSED_CLAIM = PAID | {ClaimStatus.반려}
COMPARED = ("group_id", "group_members", "group_sum", "required_approver", "flags")
STATUS_BY_KIND = [  # 표시 우선순위: 소명 > 채권 > 조건 > 승인 (처리 순서가 아님, P5 ②)
    (WorkKind.소명요청, ClaimStatus.소명대기),
    (WorkKind.채권협의, ClaimStatus.채권협의대기),
    (WorkKind.조건이행, ClaimStatus.조건이행대기),
    (WorkKind.승인, ClaimStatus.승인대기),
]
HOLD_CHECK = "보류확인"  # 12/07 B+: 채권 검토(CO) 업무 중 '연체 보류 확인' 유형 (결정 없음, 지급을 막지 않음)


def is_hold_check(work) -> bool:
    return json.loads(work["detail"] or "{}").get("유형") == HOLD_CHECK


AGENCY_FIELDS = {  # 사건 내용 열 → Agency 속성
    "agency_name": "name", "representative_name": "representative", "business_reg_no": "business_reg_no",
    "address": "address", "bank_account_no": "bank_account", "rebate_eligible": "rebate_eligible",
}


class WorkflowError(ValueError):
    pass


def allowed_decisions(work) -> tuple:
    """작업에 가능한 결정. 관계 해소 확인 작업(에스컬레이션, type=관계해소)은 영업임원의 해소 판단만 받는다."""
    kind = WorkKind(work["kind"])
    detail = json.loads(work["detail"])
    if kind == WorkKind.에스컬레이션 and detail.get("type") == "관계해소":
        return RELEASE_DECISIONS
    if kind == WorkKind.소명요청 and post_only(detail):
        # 11/30 B안: 1~5월 사후검토 질문만 있는 소명은 요청서 발송만. 회신 판단은 영업임원이 사후검토 결정에서 한다
        return (Decision.요청발송,) if not detail.get("발송일") and not detail.get("replies") else ()
    if kind == WorkKind.소명요청 and not detail.get("발송일") and not detail.get("replies"):
        return (Decision.요청발송,) + tuple(DECISIONS_BY_KIND[kind])  # 11/30 요청서를 보냈다는 기록 (회신 전)
    if kind == WorkKind.승인 and detail.get("단계") == "상신":
        return SUBMIT_DECISIONS  # C12: 영업지원팀은 검토 후 상신(또는 반려)만, 승인은 영업임원
    if kind == WorkKind.승인 and detail.get("단계") == "보류":
        return ()
    if kind == WorkKind.채권협의 and detail.get("유형") == HOLD_CHECK:
        return (Decision.확인, Decision.추가확인요청)  # 12/07 B+: '보류 확인' / '기록 정정 요청' (예외 지급 없음)
    if kind == WorkKind.채권협의 and detail.get("단계") == "확인 대기":
        return (Decision.확인완료,)  # G49 ⑤: 확인 대기 중에는 해제 조건 충족 기록만 (기한이 되면 자동으로 재검토)  # C18: 보류 중에는 소명 회신을 기다린다 (끝나면 같은 결재자에게 돌아옴)
    if kind == WorkKind.사후검토 and detail.get("type") == "권한미달":
        # C4·G36: 영업지원팀은 상신만('확인 불필요' 선택 없음, 보완책 ①), 회신 대기 중엔 결정 없음, 결정은 영업임원만(②)
        return {"상신": (Decision.상신,), "결정": POST_DECISIONS}.get(detail.get("단계"), ())
    if kind == WorkKind.사후검토 and detail.get("type") == "회수협의":
        return (Decision.회수결과,)
    if kind == WorkKind.사후검토 and detail.get("type") == "규칙신호":
        return RULE_DECISIONS
    if kind == WorkKind.승인 and final_approver(work) != config.TEAM_SALES_EXEC:
        # C18·G41: 보류는 영업임원 결재(관련자 그룹)에만. 영업지원팀 전결 묶음(정상 일괄 등)을 통째로 보류하면
        # 대리점마다 소명이 생겨 사실상 일괄 지급 중단이 된다(M7). 일부만 미루려면 건별 보류를 쓴다 (PR #3 리뷰 11/22)
        return tuple(d for d in DECISIONS_BY_KIND[kind] if d != Decision.보류)
    return DECISIONS_BY_KIND[kind]


def post_only(detail: dict) -> bool:
    """11/30 사후검토(1~5월)용 소명인가: 결정 항목(trigger) 질문이 모두 사후검토 질문 (참고 질문은 그룹 사정 설명용)."""
    trig = [q for q in detail.get("questions") or [] if q.get("trigger")]
    return bool(trig) and all(q.get("사후검토") for q in trig)


def final_approver(work) -> str:
    """결재의 최종 승인권자. 상신 단계에서는 담당(영업지원팀)과 다르다 (C12)."""
    return json.loads(work["detail"]).get("결재자") or work["assignee"]


def add_bdays(d: date, n: int) -> date:
    """영업일 더하기. 당일 미포함, 월~금, config.HOLIDAYS 제외 (T4)."""
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5 and d not in config.HOLIDAYS:
            n -= 1
    return d


def _is_bday(d: date) -> bool:
    return d.weekday() < 5 and d not in config.HOLIDAYS


def sub_bdays(d: date, n: int) -> date:
    """영업일 빼기 (당일 미포함)."""
    while n > 0:
        d -= timedelta(days=1)
        if _is_bday(d):
            n -= 1
    return d


def bdays_between(a: date, b: date) -> int:
    """a 다음 날부터 b까지의 영업일 수 (b가 a 이전이면 0)."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        n += _is_bday(d)
    return n


def pay_run(year: int, month: int) -> tuple[date, date]:
    """지급 회차 (시작일, 마감일). 시작 = 매월 PAY_DAY일(주말·공휴일이면 다음 영업일), 마감 = 시작 PAY_CUTOFF_DAYS영업일 전 (G43)."""
    start = date(year, month, config.PAY_DAY)
    while not _is_bday(start):
        start += timedelta(days=1)
    return start, sub_bdays(start, config.PAY_CUTOFF_DAYS)


def target_run(asked: date, until: Optional[date] = None) -> tuple[date, date]:
    """맞출 지급 회차 (시작일, 마감일).
    until 없음: 요청일 기준 — 마감까지 MIN_REPLY_DAYS영업일 이상 남은 첫 회차 (G43, 11/23 최소 회신 기간).
    until 있음: 그 날짜(기한·연장일)까지 회신하면 들어갈 수 있는 첫 회차."""
    y, m = asked.year, asked.month
    while True:
        start, cutoff = pay_run(y, m)
        ok = cutoff >= until if until else bdays_between(asked, cutoff) >= config.MIN_REPLY_DAYS
        if ok:
            return start, cutoff
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def inquiry_due(asked: date) -> tuple[date, date, date]:
    """소명 기한 = 5영업일과 맞출 회차 마감 중 빠른 날 (G11·G43). (기한, 회차 시작, 회차 마감)."""
    start, cutoff = target_run(asked)
    return min(add_bdays(asked, config.INQUIRY_DAYS), cutoff), start, cutoff


def run_info(due: date) -> dict:
    """소명 detail에 남기는 지급 회차: 이 기한까지 회신하면 들어갈 회차와 그 마감."""
    start, cutoff = target_run(due, until=due)
    return {"지급 회차": start.isoformat(), "회차 마감": cutoff.isoformat()}


def code_version() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=config.APP_DIR, capture_output=True,
                             text=True, timeout=5)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


# ------------------------------------------------------------------ 사건 읽기

def load_event_file(path: Path) -> list[Event]:
    """표준 형식(설계초안 §4.6) 사건 파일. 세션 파일은 내용을 payload 열(JSON) 하나에 담는다."""
    events = []
    for e in load_mock_events(path):
        if "payload" in e.payload:
            e = replace(e, payload=json.loads(e.payload["payload"] or "{}"))
        events.append(e)
    return events


def scenario_events(scenario_dir: Path = config.SCENARIO_DIR, session_file: Optional[Path] = config.SESSION_FILE) -> list[Event]:
    events = []
    for p in sorted(Path(scenario_dir).glob("*.csv")):
        events.extend(load_event_file(p))
    if session_file and Path(session_file).exists():
        events.extend(load_event_file(Path(session_file)))
    return events


def order_events(events: Iterable[Event]) -> list[Event]:
    """사건은 들어온 순서(시나리오 파일 이름순 → 세션 파일 추가순) 그대로 처리한다.

    P2: 처리 순서 = 접수일 → 같은 날은 사건 번호. 정렬하지 않고 **순서가 거꾸로인 사건을 거부**한다.
    정렬하면 나중에 넣은 이른 접수일 사건이 조용히 중간에 끼어 과거 이력이 바뀌기 때문이다(P2 ②).
    """
    events = list(events)
    ids = [e.event_id for e in events]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise WorkflowError(f"사건 ID 중복: {', '.join(sorted(dup))}")
    for e in events:
        if e.event_id[3:11] != e.received_at.strftime("%Y%m%d"):
            raise WorkflowError(f"{e.event_id}: 사건 ID의 날짜와 접수일({e.received_at})이 다릅니다 (P1)")
    for prev, cur in zip(events, events[1:]):
        if (cur.received_at, cur.event_id) <= (prev.received_at, prev.event_id):
            raise WorkflowError(f"{cur.event_id}: 앞 사건 {prev.event_id}보다 앞선 순서입니다. 사건은 항상 뒤에 추가하고, "
                                f"과거 사실은 '오늘 접수 + 과거 발생일'로 넣으세요 (P2 ②)")
    return events


# ------------------------------------------------------------------ 처리기

class Processor:
    def __init__(self, store: Store, ds: Dataset, version: str = "unknown") -> None:
        self.s, self.ds, self.version = store, ds, version
        self.corrections: list[Agency] = []
        self.deposits: list[Deposit] = list(ds.deposits)
        self.cleared: set[str] = set()  # 관계 해소가 확인된 정정 사건 (그룹에서 빠짐)
        self.acknowledged: set[str] = set()  # 변경 사유만 확인된 정정 사건 (보류 해제, 합산 유지)
        self.rule_set: Optional[dict] = None  # 12/07 채택된 부정 정황 규칙 묶음 (없으면 RS-001 고정 규칙)
        self.policy: Optional[dict] = None  # 12/07 경영진이 확정한 지급 기준 조합식 (없으면 현행 재량 = 첫 바퀴)
        self.hole_rules: Optional[dict] = None  # 12/07 확정 정책의 구멍마다 채택한 흔적 규칙 {version, policy, rules: {구멍: 항목}}
        self.result: Optional[engine.EvaluationResult] = None
        self.pending_opinion: Optional[str] = None  # C19 검사 결과를 기록 단계로 넘김
        self.pending_c19: Optional[dict] = None
        self.today: Optional[date] = None
        self.loaded = False
        self.reapprove_reason: dict[str, str] = {}
        self.disallowed: dict[str, dict] = {}  # G40: 소명 불인정 건 → 원래 결재에 붙일 결과·사유
        self.confirmed: dict[str, dict] = {}  # 11/30 소명 인정 건 → {소명, 결정자, 사유, 확인: [질문별 확인 내용]} (재승인에 붙임)

    # ------------------------------------------------------------ 진입점
    def run(self, events: Iterable[Event]) -> None:
        for e in order_events(events):
            self.process(e)

    def process(self, ev: Event) -> None:
        et = EventType(ev.event_type)
        if self.today and ev.received_at < self.today:
            raise WorkflowError(f"{ev.event_id}: 접수일 {ev.received_at}이 오늘({self.today})보다 이릅니다. "
                                f"과거 사실은 '오늘 접수 + 과거 발생일'로 입력하세요 (P2)")
        if not self.loaded and et != EventType.원본적재:
            raise WorkflowError(f"{ev.event_id}: 원본적재 사건이 먼저 있어야 합니다")
        if et == EventType.날짜진행:
            if ev.received_at <= self.today:
                raise WorkflowError(f"{ev.event_id}: 날짜진행은 오늘({self.today})보다 뒤여야 합니다")
        elif et != EventType.원본적재 and ev.received_at != self.today:
            raise WorkflowError(f"{ev.event_id}: 접수일 {ev.received_at}이 오늘({self.today})과 다릅니다. "
                                f"먼저 날짜진행 사건을 넣으세요 (P2 ③)")
        self.today = ev.received_at
        self.s.begin_event(ev.event_id, self.today)
        try:
            self.s.x("INSERT INTO event (event_id, event_type, occurred_at, received_at, effective_from, source,"
                     " original_ref, reason, payload) VALUES (?,?,?,?,?,?,?,?,?)",
                     (ev.event_id, ev.event_type, ev.occurred_at.isoformat(), ev.received_at.isoformat(),
                      ev.effective_from.isoformat(), ev.source, ev.original_ref, ev.reason,
                      json.dumps(ev.payload, ensure_ascii=False, sort_keys=True)))
            self.s.audit(Actor.시스템, "시스템", f"사건 접수: {ev.event_type}", "사건", ev.event_id, None, None, "",
                         ev.reason)
            handler = {
                EventType.원본적재: self._load_original,
                EventType.마스터정정: self._master_change,
                EventType.입금: self._deposit,
                EventType.소명회신: self._reply,
                EventType.작업결정: self._decide,
                EventType.은행회신: self._bank,
                EventType.날짜진행: self._advance,
                EventType.기준채택: self._adopt_rules,
                EventType.정책확정: self._confirm_policy,
                EventType.흔적규칙채택: self._adopt_hole_rule,
            }[et]
            handler(ev)
            self._resume_held()
            self._ensure_routing()
            self._refresh_briefs()
            self._refresh_status()
            self.s.commit()
        except Exception:
            self.s.rollback()
            raise

    # ------------------------------------------------------------ 판정 실행 (S4)
    def _evaluate(self, ev: Event) -> list[dict]:
        ds = replace(self.ds, deposits=tuple(self.deposits))
        res = engine.evaluate(ds, basis=config.BASIS, as_of=self.today, extra_agency_versions=self.corrections,
                              cleared=self.cleared, acknowledged=self.acknowledged)
        run_id = self.s.next_id("RUN", "eval_run", "run_id", 3)
        changed = 0
        for c in res.claims:
            self.s.x("INSERT INTO claim_eval VALUES (?,?,?,?,?,?,?,?,?)",
                     (run_id, c.rebate_id, c.group_id, ", ".join(c.group_members), c.group_sum, c.required_approver,
                      int(c.authority_gap), c.overdue_ar_amount, ", ".join(c.flags)))
            row = self.s.claim(c.rebate_id)
            prev = self.s.claim_eval(c.rebate_id, row["judged_run_id"]) if row["judged_run_id"] else None
            now = self.s.claim_eval(c.rebate_id, run_id)
            same = prev is not None and all(prev[f] == now[f] for f in COMPARED)
            judged = row["judged_run_id"] if same else run_id
            changed += 0 if same else 1
            self.s.x("UPDATE claim SET judged_run_id=?, last_run_id=? WHERE rebate_id=?", (judged, run_id, c.rebate_id))
        self.s.x("INSERT INTO eval_run VALUES (?,?,?,?,?,?,?,?)",
                 (run_id, ev.event_id, self.today.isoformat(), config.BASIS, self.version,
                  ", ".join(sorted(self.cleared)), changed, (self.rule_set or {}).get("version", "RS-001")))
        changes = engine.diff(self.result, res) if self.result else []
        self.s.audit(Actor.시스템, "시스템", "판정 실행", "판정", run_id, None, None, "R1~R9",
                     f"전체 {len(res.claims)}건 판정, 직전과 달라진 건 {len(changes) if self.result else changed}건")
        self.result = res
        return changes

    # ------------------------------------------------------------ 사건별 처리
    def _load_original(self, ev: Event) -> None:
        if self.loaded:
            raise WorkflowError("원본적재는 한 번만 할 수 있습니다")
        self.loaded = True
        for a in self.ds.agencies:
            self._insert_agency(a)
        for r in sorted(self.ds.rebates, key=lambda r: r.rebate_id):
            # 원본 상태 매핑 (검증기록 C-2): 승인+지급일 → 지급완료, 반려 → 반려, 미지급 → 접수
            if r.status == engine.STATUS_APPROVED:
                st = ClaimStatus.지급완료 if r.payment_date else ClaimStatus.지급예정
                why = f"원본 승인({r.approver}), 지급일 {r.payment_date}"
            elif r.status == engine.STATUS_REJECTED:
                st, why = ClaimStatus.반려, "원본 반려"
            else:
                st, why = ClaimStatus.접수, f"원본 미지급 → 접수 (접수일 {self.today}로 간주, T7)"
            self.s.x("INSERT INTO claim VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (r.rebate_id, r.agency_id, r.period_ym, r.sales, r.amount, r.status, r.approver,
                      r.payment_date.isoformat() if r.payment_date else None, str(st), None, None))
            self.s.audit(Actor.시스템, "시스템", "원본 적재", "장려금", r.rebate_id, None, st, "원본 상태 매핑", why)
        self._evaluate(ev)
        intake = [r["rebate_id"] for r in self.s.q("SELECT rebate_id FROM claim WHERE status=? ORDER BY rebate_id",
                                                   (str(ClaimStatus.접수),))]
        for rid in intake:
            self.s.set_claim_status(rid, ClaimStatus.관련자검토중, Actor.시스템, "시스템", "R1~R4",
                                    "관련자 그룹·합산·승인권자 판정")
        self._route_flags(intake, initial=True)
        if not config.AR_OFFSET_FLOW:
            self._open_hold_check(intake)
        self._open_post_reviews()

    def _master_change(self, ev: Event) -> None:
        p = ev.payload
        aid = p.get("agency_id", "")
        base = [a for a in list(self.ds.agencies) + self.corrections if a.agency_id == aid]
        if not base:
            raise WorkflowError(f"{ev.event_id}: 대리점 {aid}이(가) 없습니다")
        cur = sorted(base, key=lambda a: a.valid_from)[-1]  # 적용일이 같으면 나중 정정 (engine.master_as_of와 같게). max는 먼저 것을 골라 앞 정정이 지워졌다
        changes = {}
        for col, attr in AGENCY_FIELDS.items():
            v = p.get(col, "")
            if v == "":
                continue
            v = (v == "True") if attr == "rebate_eligible" else v
            if getattr(cur, attr) != v:
                changes[attr] = v
        if not changes:
            raise WorkflowError(f"{ev.event_id}: 바뀐 값이 없습니다")
        new = replace(cur, **changes, valid_from=ev.effective_from, source=ev.source, event_id=ev.event_id)
        self.corrections.append(new)
        self._insert_agency(new)
        self.s.audit(Actor.사람, config.TEAM_MASTER, "마스터 정정", "대리점", aid, None, None, "R8",
                     f"{', '.join(f'{k}: {getattr(cur, k)} → {v}' for k, v in changes.items())} "
                     f"(발생 {ev.occurred_at}, 적용 {ev.effective_from})")
        self._attach_correction(new)  # 판정 전에: 새로 생길 소명이 다시 연 소명에 합쳐지게
        diffs = self._evaluate(ev)
        self._apply_changes(diffs)
        self._follow_correction(new, {ch["rebate_id"] for ch in diffs})

    def _agency_events(self, aid: str) -> list[str]:
        """소명에서 확인할 그 대리점의 정정 사건 (관계 해소가 확인된 것과 아직 적용 전인 것은 뺀다)."""
        return sorted(a.event_id for a in self.corrections
                      if a.agency_id == aid and a.event_id not in self.cleared and a.valid_from <= self.today)

    def _attach_correction(self, new: Agency) -> None:
        """열린 정보변경 소명에 새 정정을 붙이고 다시 묻는다. 앞 값에 대한 답·서류로는 새 값을 인정할 수 없다(R9)."""
        aid = new.agency_id
        if new.valid_from > self.today:
            return
        own = {a.event_id for a in self.corrections if a.agency_id == aid}
        for w in self.s.open_works():
            if w["kind"] != WorkKind.소명요청:
                continue
            wid, d = w["work_id"], json.loads(w["detail"])
            linked = set(d.get("correction_events", []))
            if not linked & own:
                continue
            qs = d.get("questions", [])
            for q in qs:
                if q["type"] == "정보변경" and q["agency"] == aid:
                    q.update(trigger=True, status="미답", answer="", files=[])  # 앞 회신 원문은 replies에 그대로 남는다
                elif q["type"] == "추가자료":  # 앞 값으로 낸 추가 서류(옛 통장)가 새 값 대조에 섞이지 않게
                    q.update(status="미답", answer="", files=[])
            self.s.update_work_detail(wid, questions=qs, correction_events=sorted(linked | set(self._agency_events(aid))),
                                      reason=d.get("reason", "") + f" / {aid} 추가 정정 {new.event_id}",
                                      **{"다시 요청": True, "회차 새로": True})
            self.s.set_work_status(wid, WorkStatus.열림, Actor.시스템, "시스템", "R9", "새 정정 → 변경 사유 다시 요청")
            due = inquiry_due(self.today)[0]
            self.s.set_due(wid, due, "새 정정 → 새 회신 기한 (G43 지급 회차 기준)")
            self.s.update_work_detail(wid, **run_info(due))
            self.s.audit(Actor.시스템, "시스템", "소명에 새 정정 연결", "작업", wid, None, new.event_id, "R9·G39",
                         f"{aid} 추가 정정 → 변경 사유 다시 요청")
            if d.get("replies"):  # 앞 값으로 만든 '인정' 추천이 남지 않게
                self._ai(wid, "소명요청", self._reply_facts(self.s.detail(wid), wid))

    def _follow_correction(self, new: Agency, changed: set[str]) -> None:
        """보류 중인 건에 정정이 또 들어오면 판정 표시가 그대로라 _apply_changes에 잡히지 않는다.
        앞 결재·조건 확인을 무효로 하고, 새 정정을 확인하는 소명이 없으면 새로 요청한다(R9).
        정보변경 소명이 이미 불인정된 건은 재소명 없이 결재로 돌려 현재 값을 회사가 직접 확인한다(G40)."""
        aid = new.agency_id
        if new.valid_from > self.today:
            return
        ask = []
        for c in self.s.q("SELECT * FROM claim WHERE agency_id=? ORDER BY rebate_id", (aid,)):
            rid, st = c["rebate_id"], ClaimStatus(c["status"])
            if st in CLOSED_CLAIM:  # 귀속월로 거르지 않는다: 지급 계좌는 오늘 마스터 기준
                continue
            if engine.FLAG_HOLD not in self.s.claim_eval(rid)["flags"]:
                continue
            if rid not in changed:
                self.s.x("UPDATE claim SET judged_run_id=last_run_id WHERE rebate_id=?", (rid,))
                self._withdraw_decisions(rid, f"{new.event_id} 보류 중 추가 정정 → 현재 값으로 다시 확인")
            if any(o["kind"] == WorkKind.소명요청 and new.event_id in json.loads(o["detail"]).get("correction_events", [])
                   for o in self.s.open_works_of_claim(rid)):
                continue
            if not self.disallowed.get(rid, {}).get("정보변경"):
                ask.append(rid)
        if ask:
            self._open_inquiry(aid, "정보변경", ask, f"보류 중 추가 정정 {new.event_id} — 변경 사유 소명 요청 (R9)",
                               correction_events=self._agency_events(aid))

    def _deposit(self, ev: Event) -> None:
        p = ev.payload
        when = date.fromisoformat(p["deposit_date"]) if p.get("deposit_date") else ev.occurred_at
        d = Deposit(p["deposit_id"], p["agency_id"], when, int(p["amount_krw"]),
                    p["bank_account_no"], p.get("matched_ar_id", ""), source=ev.source)
        self.deposits.append(d)
        self.s.audit(Actor.시스템, "시스템", "입금 반영", "대리점", d.agency_id, None, None, "R3",
                     f"{d.deposit_id} {d.amount:,}원 계좌 {d.bank_account}")
        for w in self.s.open_works():  # G49 ⑤: '입금 확인 중' 보류는 그 대리점 입금이 들어오면 재검토로
            dt = json.loads(w["detail"])
            if w["kind"] == WorkKind.채권협의 and dt.get("단계") == "확인 대기" and any(
                    h["유형"] == "입금 확인 중" and d.agency_id in h["대리점"] for h in dt.get("보류", {}).values()):
                self._ar_ready(w["work_id"], "시스템", f"입금 {d.deposit_id} {d.amount:,}원 들어옴 ({d.agency_id})")
        self._apply_changes(self._evaluate(ev))

    def _reply(self, ev: Event) -> None:
        """소명 회신. G39: 질문마다 답(answers = {질문 번호: {text, files}})을 받는다.
        예전 형식(text·attachments 한 덩어리)은 결정에 쓰는 질문(trigger)의 답으로 넣는다."""
        p = ev.payload
        w = self.s.work(p.get("work_id", ""))
        if w["kind"] != WorkKind.소명요청 or WorkStatus(w["status"]) not in OPEN_WORK:
            raise WorkflowError(f"{w['work_id']}: 열린 소명요청 작업이 아닙니다")
        late = date.fromisoformat(w["due_date"]) < self.today
        d = self.s.detail(w["work_id"])
        qs = d.get("questions", [])
        if p.get("answers"):
            try:
                answers = json.loads(p["answers"]) if isinstance(p["answers"], str) else p["answers"]
            except json.JSONDecodeError:
                raise WorkflowError(f"{w['work_id']}: 회신 답 형식이 잘못되었습니다") from None
            if not any((v.get("text") or "").strip() or v.get("files") for v in answers.values()):
                raise WorkflowError(f"{w['work_id']}: 회신에 답이나 증빙이 하나도 없습니다")
            unknown = set(answers) - {q["id"] for q in qs}
            if unknown:
                raise WorkflowError(f"{w['work_id']}: 없는 질문 번호 {', '.join(sorted(unknown))}")
        else:
            files = [x for x in p.get("attachments", "").split(";") if x.strip()]
            answers = {q["id"]: {"text": p.get("text", ""), "files": files} for q in qs if q.get("trigger")}
        for q in qs:
            ans = answers.get(q["id"]) or {}
            text = (ans.get("text") or "").strip()
            files = [f.strip() for f in ans.get("files", []) if f.strip()]
            if text or files:
                if text:
                    q["answer"] = (q["answer"] + " / " if q["answer"] else "") + text
                q["files"] = q["files"] + files
                q["status"] = "답함"
        all_text = " / ".join(f"{k}: {v.get('text', '')}" for k, v in answers.items() if v.get("text")) or p.get("text", "")
        attachments = list(dict.fromkeys(f for v in answers.values() for f in v.get("files", []) if f.strip()))  # 합본 파일 한 번만
        replies = d.get("replies", []) + [{"event_id": ev.event_id, "date": self.today.isoformat(), "text": all_text,
                                           "attachments": attachments, "late": late}]
        self.s.update_work_detail(w["work_id"], replies=replies, questions=qs, **{"다시 요청": False},
                                  **({} if d.get("발송일") else {"발송일": self.today.isoformat()}))  # 11/30 회신이 먼저 오면 보낸 것으로
        answered = sum(q["status"] == "답함" for q in qs)
        self.s.audit(Actor.사람, d.get("agency", "대리점"), "소명 회신 접수", "작업", w["work_id"], None, None, "P4·G39",
                     ("기한 후 회신 · " if late else "") + f"질문 {len(qs)}개 중 답함 {answered}개 · 증빙 {len(attachments)}건")
        self.s.set_work_status(w["work_id"], WorkStatus.검토중, Actor.시스템, "시스템", "P4", "회신 접수 → 담당자 검토")
        self.s.set_due(w["work_id"], add_bdays(self.today, config.REVIEW_DAYS), "회신 후 회사 검토 기한 (T4)")
        self._ai(w["work_id"], "소명요청", self._reply_facts(self.s.detail(w["work_id"]), w["work_id"]))
        self._advance_post_reviews(w["work_id"])

    def _bank(self, ev: Event) -> None:
        p = ev.payload
        result = p.get("result", "")
        if result not in ("성공", "실패"):
            raise WorkflowError(f"{ev.event_id}: 은행회신 result는 성공/실패만 됩니다")
        # 11/30 장려금 번호 없는 회신(예전 화면에서 빈 선택으로 들어간 기록)은 아무것도 바꾸지 않는다. 새 입력은 화면에서 막음
        for rid in [x.strip() for x in p.get("rebate_ids", "").split(";") if x.strip()]:
            c = self.s.claim(rid)
            if c["status"] != ClaimStatus.지급예정:
                raise WorkflowError(f"{rid}: 지급예정 상태가 아닙니다({c['status']})")
            if not self._valid_approval(rid):  # 지급 직전 재검사 (S3)
                raise WorkflowError(f"{rid}: 지급 직전 재검사 실패 — 현재 판정에 대한 승인이 없습니다")
            acct = engine.master_as_of(list(self.ds.agencies) + self.corrections, self.today)[c["agency_id"]].bank_account
            pid = self.s.next_id("PM", "payment", "payment_id")
            # 12/07 B+: 상계 대신 30일 초과 연체 보류 (연체액 한도) + 완납 시 지난 보류분 해제 (w07.policy 계산)
            held, released, why = self.hold_of(rid)
            sent = c["amount"] - held + released
            self.s.x("INSERT INTO payment (payment_id, rebate_id, amount, account, result, event_id, biz_date, held, released,"
                     " hold_reason) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (pid, rid, sent, acct, result, ev.event_id, self.today.isoformat(), held, released, why))
            new = ClaimStatus.지급완료 if result == "성공" else ClaimStatus.지급실패
            self.s.set_claim_status(rid, new, Actor.사람, "회계팀", "P5 ③", f"{pid} 은행회신 {result} · 계좌 {acct}"
                                    + (f" · 장려금 {c['amount']:,}원" + (f" − 보류 {held:,}원" if held else "")
                                       + (f" + 보류 해제 {released:,}원" if released else "") + f" = 송금 {sent:,}원 ({why})"
                                       if held or released else ""))
            if (held or released) and result == "성공":
                self.s.audit(Actor.시스템, "시스템", "연체 보류" if held else "보류 해제", "장려금", rid, None,
                             f"보류 {held:,} · 해제 {released:,}", "B+·30일 보류", why)
            if result == "실패":
                self._open_inquiry(c["agency_id"], "계좌확인", [rid], f"지급 실패({pid}) — 정산계좌 확인 요청")

    def _advance(self, ev: Event) -> None:
        """그날 아침 기한 경과를 먼저 점검한다(P2 ③). 기한경과도 열린 작업이며 지급 보류는 유지된다(P5 ⑤)."""
        for w in self.s.open_works():
            if (w["kind"] == WorkKind.채권협의 and json.loads(w["detail"]).get("단계") == "확인 대기" and w["due_date"]
                    and date.fromisoformat(w["due_date"]) <= self.today):
                self._ar_ready(w["work_id"], "시스템", "기한 도래 · 해제 조건 확인 안 됨")  # G49 ⑤: 재검토로 넘김
                continue
            if w["due_date"] and date.fromisoformat(w["due_date"]) < self.today and w["status"] != WorkStatus.기한경과:
                self.s.set_work_status(w["work_id"], WorkStatus.기한경과, Actor.시스템, "시스템", "J6",
                                       f"기한 {w['due_date']} 경과")
                if w["kind"] == WorkKind.에스컬레이션:
                    continue
                to = config.ESCALATE_TO.get(w["assignee"], "내부통제담당")
                lines = [(l["rebate_id"], l["run_id"]) for l in self.s.active_lines(w["work_id"])]
                self.s.create_work(WorkKind.에스컬레이션, f"{w['work_id']} 기한 경과 — {w['title']}", to, lines,
                                   due_date=add_bdays(self.today, config.REVIEW_DAYS), parent_work_id=w["work_id"],
                                   detail={"reason": f"{w['work_id']}({w['assignee']}) 기한 {w['due_date']} 경과",
                                           "options": ["기한 연장", "독촉", "기한 후 회신 수용", "반려 상신"]},
                                   rule="J6")

    def _adopt_rules(self, ev: Event) -> None:
        """12/07 2 규칙 검증: 장려율 기준선을 고정한 규칙 묶음을 사람이 채택한다 (백테스트는 추천, 결정은 마스터관리담당 M1~M4).
        지급 판정(engine.evaluate)은 바꾸지 않는다. 1 부정 진단이 채택한 묶음으로 신호를 센다 (docs/규칙조합_설계.md §6)."""
        from . import rules_spec
        p = ev.payload
        try:
            rs = rules_spec.check_set(json.loads(p["rules"]))
        except (KeyError, ValueError, TypeError) as e:  # SpecError는 ValueError
            raise WorkflowError(f"{ev.event_id}: 규칙 묶음이 올바르지 않습니다 — {e}") from None
        before = (self.rule_set or {}).get("version", rules_spec.RS001["version"])
        n = int(before.split("-")[1]) + 1
        rs["version"] = f"RS-{n:03d}"
        rs["adopted"] = {"by": p.get("by", ""), "on": self.today.isoformat(), "event_id": ev.event_id,
                         "summary": p.get("summary", ""), "basis": p.get("basis", "")}
        prev = self.rule_set or rules_spec.check_set(rules_spec.RS001)
        self.rule_set = rs
        self.s.audit(Actor.사람, p.get("by", ""), "기준 채택", "규칙 묶음", rs["version"], before, rs["version"], "M1",
                     " · ".join(x for x in (ev.reason, p.get("summary", ""), p.get("basis", "")) if x))
        self._apply_rules(prev, rs)

    def _confirm_policy(self, ev: Event) -> None:
        """12/07 5 정책 선택: 경영진이 지급 기준을 확정한다 (AI는 비교·추천, 결정은 경영진 M1).
        기준은 조합식(w07/policy_spec.py)으로 남겨 2 규칙 검증이 읽는다 (docs/동적구조_설계.md §3 ④).
        지금 회차의 지급 판정(engine.evaluate)과 송금 계산은 바꾸지 않는다 — '다음 정산부터 적용 예정'."""
        from . import policy_spec
        p = ev.payload
        try:
            spec = policy_spec.check(json.loads(p["spec"]))
        except (KeyError, ValueError, TypeError) as e:  # SpecError는 ValueError
            raise WorkflowError(f"{ev.event_id}: 정책 조합식이 올바르지 않습니다 — {e}") from None
        before = (self.policy or {}).get("version")
        n = int(before.split("-")[1]) + 1 if before else 1
        self.policy = {"version": f"PC-{n:03d}", "spec": spec, "key": p.get("key", ""), "by": p.get("by", ""),
                       "on": self.today.isoformat(), "event_id": ev.event_id, "follows_ai": p.get("follows_ai", "")}
        self.s.audit(Actor.사람, p.get("by", ""), "정책 확정", "지급 기준", self.policy["version"], before or "현행(재량)",
                     f"{self.policy['version']} {spec['label']}", "M1",
                     " · ".join(x for x in (ev.reason, policy_spec.describe(spec)) if x))

    def _adopt_hole_rule(self, ev: Event) -> None:
        """12/07 2 규칙 검증 (동적 구조 5단계): 확정 정책의 구멍 하나에 흔적 규칙 후보 하나를 채택한다.
        후보·채점은 코드(w07/hole_rules.py), 결정은 마스터관리담당(M1~M4). 같은 구멍에 다시 채택하면 바꾼다.
        정책이 바뀌면(정책 버전이 다르면) 앞 정책에서 채택한 흔적 규칙은 버리고 새로 시작한다.
        지급 판정은 바꾸지 않는다 — 1 부정 진단에 '다음 정산부터 볼 신호'로 보인다."""
        from . import hole_rules
        p = ev.payload
        if "items" in p:      # 12/09 규칙 묶음 채택 (AI 묶음 추천, w07/rule_agent.py)
            return self._adopt_hole_bundle(ev)
        try:
            item = json.loads(p["item"])
            hole_rules.check(item["rule"])
            key, pol = item["hole"], p["policy"]
        except (KeyError, ValueError, TypeError) as e:  # RuleError는 ValueError
            raise WorkflowError(f"{ev.event_id}: 흔적 규칙이 올바르지 않습니다 — {e}") from None
        now = (self.policy or {}).get("version", "현행")
        if pol != now:
            raise WorkflowError(f"{ev.event_id}: 지금 적용 지급 기준({now})이 아닌 기준({pol})의 규칙입니다")
        cur = self.hole_rules if self.hole_rules and self.hole_rules["policy"] == pol else {"policy": pol, "rules": {}}
        before = (self.hole_rules or {}).get("version")
        n = int(before.split("-")[1]) + 1 if before else 1
        prev = cur["rules"].get(key)
        cur = {"policy": pol, "rules": dict(cur["rules"], **{key: dict(item, by=p.get("by", ""), on=self.today.isoformat(),
                                                                        event_id=ev.event_id)}),
               "version": f"HR-{n:03d}"}
        self.hole_rules = cur
        self.s.audit(Actor.사람, p.get("by", ""), "흔적 규칙 채택", "구멍", f"{pol} {key}",
                     (prev or {}).get("say"), item.get("say", ""), "M1",
                     " · ".join(x for x in (ev.reason, cur["version"], p.get("summary", "")) if x))

    def _adopt_hole_bundle(self, ev: Event) -> None:
        """12/09 2 규칙 검증: AI(또는 코드)가 낸 규칙 묶음 하나를 통째로 채택한다 — 구멍마다 규칙 하나, 앞 채택 규칙은 묶음으로 바뀐다.
        묶음에 없는 구멍은 규칙을 두지 않는다. 결정은 마스터관리담당(M1~M4), 지급 판정은 바꾸지 않는다."""
        from . import hole_rules
        p = ev.payload
        try:
            items = json.loads(p["items"])
            for it in items:
                hole_rules.check(it["rule"])
                it["hole"]
            pol = p["policy"]
        except (KeyError, ValueError, TypeError) as e:
            raise WorkflowError(f"{ev.event_id}: 규칙 묶음이 올바르지 않습니다 — {e}") from None
        if not items:
            raise WorkflowError(f"{ev.event_id}: 규칙이 없는 묶음입니다")
        now = (self.policy or {}).get("version", "현행")
        if pol != now:
            raise WorkflowError(f"{ev.event_id}: 지금 적용 지급 기준({now})이 아닌 기준({pol})의 묶음입니다")
        before = (self.hole_rules or {}).get("version")
        prev = self.hole_rules["rules"] if self.hole_rules and self.hole_rules["policy"] == pol else {}
        n = int(before.split("-")[1]) + 1 if before else 1
        extra = dict(by=p.get("by", ""), on=self.today.isoformat(), event_id=ev.event_id, bundle=p.get("bundle", ""))
        self.hole_rules = {"policy": pol, "rules": {it["hole"]: dict(it, **extra) for it in items}, "version": f"HR-{n:03d}"}
        self.s.audit(Actor.사람, p.get("by", ""), "흔적 규칙 묶음 채택", "구멍", f"{pol} {', '.join(it['hole'] for it in items)}",
                     " / ".join(f"{k}: {v.get('say', '')}" for k, v in prev.items()) or None,
                     " / ".join(f"{it['hole']}: {it.get('say', '')}" for it in items), "M1",
                     " · ".join(x for x in (ev.reason, self.hole_rules["version"], p.get("summary", "")) if x))

    def _apply_rules(self, prev: dict, rs: dict) -> None:
        """채택 직후 이번 회차(장려금이 있는 마지막 달)에 새 묶음을 다시 돌려, 새로 의심 후보가 된 대리점마다
        내부통제담당 확인 업무(사후검토·규칙신호)를 만든다. 지급은 막지 않는다(M7) — 확인할 일만 더한다.
        빠진 대리점은 이미 열린 업무를 닫지 않고 이력에만 남긴다(닫을지는 사람이 정함)."""
        from . import rules_spec
        period = self.s.one("SELECT MAX(period_ym) AS p FROM claim")["p"]
        if period not in rules_spec.TEST_MONTHS:
            return
        old, new = rules_spec.run(prev, period), rules_spec.run(rs, period)
        added, gone = sorted(new["flagged"] - old["flagged"]), sorted(old["flagged"] - new["flagged"])
        names = {r["id"]: r for r in rs["rules"]}
        for a in added:
            rows = self.s.q("SELECT rebate_id, judged_run_id FROM claim WHERE agency_id=? AND period_ym=?", (a, period))
            on = [{"규칙": names[k]["name"], "뜻": rules_spec.say(names[k]), "묶기로 켜짐": v[2]}
                  for k, v in new["on"][a].items() if v[1]]
            if not rows:
                self.s.audit(Actor.시스템, "시스템", "규칙 신호(장려금 없음)", "대리점", a, None, rs["version"], "M1",
                             f"{period} 장려금이 없어 업무를 만들지 않음 · " + ", ".join(x["규칙"] for x in on))
                continue
            self.s.create_work(
                WorkKind.사후검토, f"{a} 규칙 신호 확인 ({rs['version']}, {int(period[5:])}월분)", "내부통제담당",
                [(r["rebate_id"], r["judged_run_id"]) for r in rows], due_date=add_bdays(self.today, config.SUBMIT_DAYS),
                detail={"type": "규칙신호", "agency": a, "rule_set": rs["version"], "period": period, "signals": on,
                        "reason": f"{rs['version']} 채택으로 {a}가 의심 후보가 됨 (신호 {new['n'][a]}개: "
                                  f"{', '.join(x['규칙'] for x in on)}). 정황이지 부정 판단이 아닙니다(M6)"},
                rule="M1")
        if gone:
            self.s.audit(Actor.시스템, "시스템", "규칙 신호 빠짐", "규칙 묶음", rs["version"], ", ".join(gone), None, "M1",
                         f"{period} 새 묶음에서 의심 후보가 아님 — 열린 업무는 그대로 (닫을지는 사람이 정함)")

    # ------------------------------------------------------------ 작업결정 (P6)
    def _decide(self, ev: Event) -> None:
        p = ev.payload
        if p.get("work_id", "") in self.s.skipped_ids:
            # 12/07 비워 둔 결재 번호(예: 6월 예외 묶음 AP-0002)에 대한 예전 입력: 결재할 건이 없어 기록만 (시연 입력 호환)
            self.s.audit(Actor.사람, p.get("decided_by", ""), "기록만(빈 결재 번호)", "작업", p["work_id"], None,
                         p.get("decision"), "B+", "90일 예외 묶음 삭제로 비워 둔 번호 — 결재할 건 없음")
            return
        w = self.s.work(p.get("work_id", ""))
        wid, kind = w["work_id"], WorkKind(w["kind"])
        if WorkStatus(w["status"]) not in OPEN_WORK:
            if self.s.detail(wid).get("사후검토 판단"):  # 11/30 B안: 영업임원 결정으로 이미 닫힌 사후검토 소명 (예전 입력 호환)
                self.s.audit(Actor.사람, p.get("decided_by", ""), "기록만(사후검토 결정으로 이미 종료)", "작업", wid, None,
                             p.get("decision"), "C4·G36", (p.get("note") or "")[:150])
                return
            raise WorkflowError(f"{wid}: 이미 닫힌 작업입니다({w['status']})")
        try:
            decision = Decision(p.get("decision", ""))
        except ValueError:
            raise WorkflowError(f"{wid}: 알 수 없는 결정 '{p.get('decision')}'") from None
        if decision == Decision.상신 and (self.s.detail(wid).get("상신") or {}).get("소명 인정"):
            # 11/30 소명 인정으로 상신을 갈음한 재승인에 예전 방식 상신이 들어오면 기록만 (이전 시연 입력과 호환)
            self.s.audit(Actor.사람, p.get("decided_by", ""), "상신 생략(이미 소명 인정으로 갈음)", "작업", wid, None, None,
                         "C12·P4", (p.get("note") or "")[:150])
            return
        allowed = allowed_decisions(w)
        if not allowed:
            raise WorkflowError(f"{wid}: 지금은 결정할 단계가 아닙니다 — 소명·관계 확인 회신을 기다리는 중입니다 (C4·C18)")
        if decision not in allowed:
            ok = " / ".join(d.value for d in allowed)
            raise WorkflowError(f"{wid}: {kind} 작업에는 '{decision}' 결정을 할 수 없습니다 (가능: {ok})")
        if decision == Decision.관계해소상신 and not self.s.detail(wid).get("correction_events"):
            raise WorkflowError(f"{wid}: 관계 해소 상신은 정보변경(R9) 소명에만 쓸 수 있습니다. "
                                f"식별정보가 2개 이상 같으면 원본 규정상 합산입니다 (J3)")
        by = p.get("decided_by", "")
        if by != w["assignee"]:
            raise WorkflowError(f"{wid}: 결정자 '{by}'는 담당 '{w['assignee']}'와 다릅니다 (권한 확인)")
        note = p.get("note", "").strip() or None
        condition = p.get("condition", "").strip() or None
        if decision == Decision.요청발송:
            self.s.update_work_detail(wid, 발송일=self.today.isoformat(), 발송자=by)
            self.s.audit(Actor.사람, by, "소명 요청서 발송", "작업", wid, None, "회신 대기", "P4",
                         f"{wid} 대리점에 소명 요청서 발송 · 회신 기한 {w['due_date']}")
            return
        if decision == Decision.확인완료:
            if not note:
                raise WorkflowError(f"{wid}: 확인 완료에는 무엇을 확인했는지(note)가 필요합니다 (G49 ⑤)")
            self._ar_ready(wid, by, f"확인 완료: {note}")
            return
        if kind == WorkKind.채권협의 and is_hold_check(w):
            self._hold_check(wid, decision, by, note)
            return
        lines = self.s.active_lines(wid)
        results: dict[str, ItemResult] = {}
        ar_plan = None
        if kind == WorkKind.채권협의:  # 11/27 대리점별 결정: 건별 결과(통과/보류)는 대리점별 선택에서 나온다
            ar_plan, results = self._parse_ar_plan(wid, p, [l["rebate_id"] for l in lines], decision)
        if kind in (WorkKind.승인, WorkKind.채권협의):
            if kind == WorkKind.승인:
                results = self._parse_items(wid, p.get("items", ""), [l["rebate_id"] for l in lines], decision)
            vals = set(results.values())
            if kind == WorkKind.채권협의 and ItemResult.반려 in vals:
                raise WorkflowError(f"{wid}: 채권협의는 장려금을 반려할 수 없습니다(통과/보류만). 반려는 승인권자가 합니다")
            if decision == Decision.반려 and vals != {ItemResult.반려}:
                raise WorkflowError(f"{wid}: 반려 결정이면 모든 건이 반려여야 합니다 (P6 검사 ②)")
            if decision == Decision.보류 and vals != {ItemResult.보류}:
                raise WorkflowError(f"{wid}: 보류 결정은 모든 건을 보류합니다. 일부만 보류하려면 승인·조건부 승인에서 '건별 보류'를 쓰세요 (C18)")
            if decision not in (Decision.반려, Decision.보류) and ItemResult.통과 not in vals:
                raise WorkflowError(f"{wid}: {decision} 결정에는 통과 건이 1건 이상 있어야 합니다 (P6 검사 ②)")
            if vals & {ItemResult.보류, ItemResult.반려} and not note:
                raise WorkflowError(f"{wid}: 보류·반려 건이 있으면 사유(note)가 필요합니다 (P6 검사 ③)")
            if kind == WorkKind.승인:
                dis = self.s.detail(wid).get("불인정", {})
                again = [r for r, v in results.items() if v == ItemResult.보류 and dis.get(r, {}).get("정보변경")]
                if again:
                    raise WorkflowError(f"{wid}: {', '.join(again)}은(는) 정보변경 소명이 이미 불인정되어 다시 보류(재소명)할 수 "
                                        f"없습니다. 반려하거나 '{config.DIRECT_CHECK}' 조건부 승인을 고르세요 (G40)")
        if decision in (Decision.반려, Decision.보류, Decision.인정, Decision.불인정, Decision.미이행, Decision.관계해소상신,
                        Decision.회수협의, Decision.추가확인요청, Decision.회수결과, *RELEASE_DECISIONS,
                        *RULE_DECISIONS) and not note:
            raise WorkflowError(f"{wid}: '{decision}' 결정에는 사유(note)가 필요합니다 (P6 검사 ③)")
        if decision == Decision.조건부승인 and not condition:
            raise WorkflowError(f"{wid}: 조건부 승인에는 조건(condition)이 필요합니다 (P6 검사 ④)")
        if kind == WorkKind.사후검토 and self.s.detail(wid).get("type") == "권한미달":
            self._post_decide(w, p, decision, by, note)
            return
        if kind == WorkKind.사후검토 and self.s.detail(wid).get("type") == "규칙신호":
            d = self.s.detail(wid)
            res = "맞게 잡음" if decision == Decision.정황있음 else "잘못 잡음"
            self.s.update_work_detail(wid, 결과=res)
            self.s.record_decision(wid, decision.value, by, None, note, {})
            self.s.audit(Actor.사람, by, "규칙 신호 결과", "대리점", d.get("agency", ""), d.get("rule_set"), res, "M1",
                         f"{wid} {decision.value} · {note} — 다음 2 규칙 검증의 정답으로 쓰임")
            return
        item_cond = self._parse_item_conditions(wid, p.get("item_conditions", ""), results, decision)             if kind == WorkKind.승인 else {}
        if kind == WorkKind.승인:
            self._check_c19(w, p, decision, note, condition)
        if kind == WorkKind.승인:
            self._recheck_before_approval(w, [r for r, v in results.items() if v == ItemResult.통과], decision, condition)

        self.pending_draft = (p.get("draft") or "").strip()  # 11/23 ⑬: 화면이 채워 준 AI 상신 의견 초안
        if kind == WorkKind.승인 and decision != Decision.상신:
            self._audit_ai_final(wid, by, decision, results, item_cond)
        if decision == Decision.상신:
            self._submit(w, by, note, results)
            return
        if decision == Decision.보류:
            self._hold(w, by, note, (p.get("check") or "").strip())
            return

        if kind == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK and decision == Decision.이행:
            rp = self._recovery_plan(wid, (p.get("recovery_plan") or "").strip(), note)  # ⑤ 회수 계획 금액·날짜 (이행 추적용)
            if rp:
                self.s.update_work_detail(wid, 회수계획=rp)
        if kind == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK:
            rc_ = self._parse_recon_checks(wid, p, note)  # 회수 계획 카드의 대사 확인도 같은 방식으로 기록
            if rc_:
                self.s.update_work_detail(wid, 대사확인=rc_)
        if ar_plan is not None:
            self._unit_recovery_plans(wid, p, ar_plan, by)  # 11/30 상계 뒤 남는 90일 초과 채권 회수 계획
            self.s.update_work_detail(wid, 상계결정=ar_plan)
            rc_ = self._parse_recon_checks(wid, p, note)  # X4·X5 확인 결과 (원본은 그대로, 결과만 기록)
            if rc_:
                self.s.update_work_detail(wid, 대사확인=rc_)
                for k, v in sorted(rc_.items()):
                    self.s.audit(Actor.사람, by, "대사 확인 결과", "채권" if k.startswith("AR-") else "입금", k, None,
                                 v["결과"] + (f" → {v['대상 채권']}" if v["대상 채권"] else ""), "X4·X5",
                                 f"{wid} · 추천 {v['추천']}" + (" (다름)" if v["다름"] else ""))
            for key, u in sorted(ar_plan.items()):
                self.s.audit(Actor.사람, by, "채권 협의 대리점별 결정", "대리점", key, None, u["선택"], "R7",
                             f"{wid} 상계 {u['상계액']:,}원 · 지급 {u['지급액']:,}원" + (f" · {note}" if u["사유 필요"] and note else ""))
        self.s.record_decision(wid, decision.value, by, condition, note, results)
        if kind == WorkKind.조건이행 and self.s.detail(wid).get("소명"):  # 11/30 조건을 직접 결정하면 그 조건 소명도 닫는다
            iq = self.s.detail(wid)["소명"]
            iw = self.s.work(iq)
            if WorkStatus(iw["status"]) in OPEN_WORK and self.s.detail(iq).get("조건") == wid:
                self.s.set_work_status(iq, WorkStatus.취소, Actor.사람, by, "R10", f"{wid} 조건 {decision.value} 결정으로 조건 소명 종료")
        if kind == WorkKind.승인 and self.pending_c19:
            self.s.audit(Actor.사람, by, "C19 결재 기록", "작업", wid, None, self.pending_c19["일치"], "C19",
                         self.pending_c19["내용"])

        if kind == WorkKind.승인:
            for rid, v in results.items():
                if v == ItemResult.반려:
                    self._reject_claim(rid, by, f"{wid} 반려: {note}")
            held = defaultdict(list)
            for rid, v in results.items():
                if v == ItemResult.보류:
                    held[self.s.claim(rid)["agency_id"]].append(rid)
            qtype = self._hold_question_types(wid)
            for aid, rids in sorted(held.items()):
                self._open_inquiry(aid, qtype.get(aid, "건별보류"), rids, f"{wid} 건별 보류: {note}", parent=wid)
            by_cond = defaultdict(list)  # G46 건별 조건 (11/23): 승인하되 그 건만 조건 이행 확인 뒤 지급
            for l in lines:
                for c_ in item_cond.get(l["rebate_id"], []):
                    by_cond[c_].append((l["rebate_id"], l["run_id"]))
            for c_, ls in sorted(by_cond.items()):
                team = config.TEAM_AR if c_ == config.AR_PLAN_CHECK else config.TEAM_SALES_SUPPORT
                cd = self.s.create_work(WorkKind.조건이행, f"{wid} 건별 조건 확인: {c_}", team, ls,
                                        due_date=add_bdays(self.today, config.CONDITION_DAYS), parent_work_id=wid,
                                        condition=c_, detail={"reason": f"{wid} 건별 조건 ({', '.join(r for r, _ in ls)})",
                                                              "건별 조건": True}, rule="R10·G46")
                self._condition_inquiry(cd, c_, [r for r, _ in ls], wid)
            if decision == Decision.조건부승인:
                passed = [(l["rebate_id"], l["run_id"]) for l in lines if results.get(l["rebate_id"]) == ItemResult.통과]
                cd = self.s.create_work(WorkKind.조건이행, f"{wid} 조건 이행 확인: {condition}", config.TEAM_SALES_SUPPORT,
                                        passed, due_date=add_bdays(self.today, config.CONDITION_DAYS), parent_work_id=wid,
                                        condition=condition, detail={"reason": f"{wid} 조건부 승인"}, rule="R10")
                self._condition_inquiry(cd, condition, [r for r, _ in passed], wid)
        elif kind == WorkKind.소명요청:
            d = self.s.detail(wid)
            if decision == Decision.불인정:  # G40: 불인정 ≠ 반려. 결과·사유를 붙여 원래 결재로 돌아가고 결재권자가 다시 정한다
                for l in lines:
                    rid = l["rebate_id"]
                    hold = engine.FLAG_HOLD in (self.s.claim_eval(rid)["flags"] or "")
                    self.disallowed[rid] = {"소명": wid, "사유": note, "날짜": self.today.isoformat(),
                                            "정보변경": bool(d.get("correction_events")) and hold}
                self.s.audit(Actor.사람, by, "소명 불인정 → 원래 결재로", "작업", wid, None, "불인정", "G40",
                             f"{', '.join(l['rebate_id'] for l in lines)} · {note}")
            if decision == Decision.인정:
                ok_ = self._confirmed_questions(wid, d)
                for l in lines:
                    self.disallowed.pop(l["rebate_id"], None)
                    self.confirmed[l["rebate_id"]] = {"소명": wid, "결정자": by, "사유": note or "", "확인": ok_}
            if decision == Decision.인정 and d.get("correction_events"):
                # G8 C안: 변경 사유 확인 → 보류만 해제, 변경 전 그룹·합산 유지
                self.acknowledged |= set(d["correction_events"])
                self.s.audit(Actor.사람, by, "R9 보류 해제(합산 유지)", "대리점", d.get("agency", ""), None, None,
                             "R9·G8", f"정정 사건 {', '.join(d['correction_events'])} 변경 사유 확인")
                self._apply_changes(self._evaluate(ev))
            elif decision == Decision.관계해소상신:
                lines_ = [(l["rebate_id"], l["run_id"]) for l in lines]
                self.s.create_work(WorkKind.에스컬레이션, f"{d.get('agency', '')} 관계 해소 확인", config.TEAM_SALES_EXEC,
                                   lines_, due_date=add_bdays(self.today, config.REVIEW_DAYS), parent_work_id=wid,
                                   detail={"type": "관계해소", "agency": d.get("agency", ""),
                                           "correction_events": d["correction_events"],
                                           "reason": f"{wid} 관계 해소 주장: {note}",
                                           "replies": d.get("replies", [])},
                                   rule="G8·T22")
            elif decision == Decision.추가자료요청:
                self._open_inquiry(d.get("agency", ""), "추가자료", [l["rebate_id"] for l in lines],
                                   (note or "").strip() or "증빙 보완", parent=wid,
                                   correction_events=d.get("correction_events"),
                                   carry=[q | {"trigger": False} for q in d.get("questions", [])])
            if decision != Decision.추가자료요청:  # 추가자료 요청은 질문을 이어받으므로 따로 넘기지 않는다
                self._rehome_post_questions(wid)
            self._close_condition_by_inquiry(wid, decision, by, note)
        elif kind == WorkKind.채권협의:
            held = [(l["rebate_id"], l["run_id"]) for l in lines if results.get(l["rebate_id"]) == ItemResult.보류]
            if held:  # G49 ⑤: 보류 → 확인 대기(해제 조건 충족 또는 기한) → 재검토(보류 불가)
                holds = {k: u["보류"] for k, u in (ar_plan or {}).items() if u.get("보류")}
                due = min((date.fromisoformat(h["기한"]) for h in holds.values()), default=add_bdays(self.today, config.AR_DAYS))
                self.s.create_work(WorkKind.채권협의, f"{wid} 보류 건 확인 대기", config.TEAM_AR, held,
                                   due_date=due, parent_work_id=wid,
                                   detail={"offset": self.s.detail(wid)["offset"], "reason": note, "단계": "확인 대기",
                                           "보류": holds}, rule="R7·G49")
            plan_ls = [(l["rebate_id"], l["run_id"]) for l in lines
                       if any(l["rebate_id"] in u["건별 상계"] and u["선택"] == "회수 계획 확인 후 지급"
                              for u in (ar_plan or {}).values())]
            if plan_ls:  # G49 ③: 상계 없이 회수 계획(금액·날짜)을 확인한 뒤 지급 → 채권관리팀 조건 이행 확인
                self.s.create_work(WorkKind.조건이행, f"{wid} 회수 계획 확인 후 지급", config.TEAM_AR, plan_ls,
                                   due_date=add_bdays(self.today, config.CONDITION_DAYS), parent_work_id=wid,
                                   condition=config.AR_PLAN_CHECK,
                                   detail={"reason": f"{wid} 회수 계획 확인 후 지급 ({', '.join(r for r, _ in plan_ls)})",
                                           "건별 조건": True}, rule="G49")
        elif kind == WorkKind.에스컬레이션 and decision in RELEASE_DECISIONS:
            d = self.s.detail(wid)
            events = set(d["correction_events"])
            if decision == Decision.해소확인:
                self.cleared |= events
                self.s.audit(Actor.사람, by, "관계 해소 확인(그룹에서 제외)", "대리점", d["agency"], None, None,
                             "G8·R1", f"정정 사건 {', '.join(sorted(events))} · {note}")
            else:
                self.acknowledged |= events
                self.s.audit(Actor.사람, by, "관계 해소 불인정(합산 유지)", "대리점", d["agency"], None, None,
                             "G8", f"정정 사건 {', '.join(sorted(events))} · {note}")
            self._apply_changes(self._evaluate(ev))
        elif kind == WorkKind.에스컬레이션 and p.get("extend_to"):
            parent = w["parent_work_id"]
            if WorkStatus(self.s.work(parent)["status"]) not in OPEN_WORK:
                # 무작위 시험(11/22)에서 발견: 원래 작업이 먼저 끝났는데 연장하면 닫힌 작업을 다시 열려다 오류가 났다
                self.s.audit(Actor.시스템, "시스템", "기한 연장 생략", "작업", parent, None, None, "J6",
                             f"{wid} 연장 요청 — 원래 작업 {parent}가 이미 닫혀 연장하지 않음")
            else:
                to = date.fromisoformat(p["extend_to"])
                self.s.set_due(parent, to, f"{wid} 결정: 기한 연장")
                self.s.set_work_status(parent, WorkStatus.열림, Actor.사람, by, "J6", "기한 연장으로 재개")
                pd = self.s.detail(parent)
                if self.s.work(parent)["kind"] == WorkKind.소명요청 and pd.get("지급 회차"):
                    info = run_info(to)
                    if info["지급 회차"] != pd["지급 회차"]:  # G43: 놓친 건은 다음 회차로 이월
                        self.s.update_work_detail(parent, **info)
                        self.s.audit(Actor.시스템, "시스템", "지급 회차 이월", "작업", parent, pd["지급 회차"],
                                     info["지급 회차"], "G43",
                                     f"연장 기한 {to}가 회차 마감 {pd['회차 마감']}을 넘김 → {info['지급 회차']} 회차로")

    def _submit(self, w, by: str, note: Optional[str], results: dict[str, ItemResult]) -> None:
        """C12 상신: 영업지원팀이 검토한 뒤 같은 결재 작업을 영업임원에게 넘긴다.

        결재는 끝나지 않는다(결정 칸은 비워 둠). 보류·반려한 건은 이 결재에서 빼고 처리하고,
        나머지는 담당을 영업임원으로 바꿔 새 기한을 건다. 결재 이력은 한 작업에 이어진다.
        """
        wid = w["work_id"]
        to = final_approver(w)
        for rid, v in results.items():
            if v == ItemResult.통과:
                continue
            self.s.audit(Actor.사람, by, "건별 결과", "장려금", rid, None, v, "P6·C12", f"{wid} 상신 단계 {v}: {note}")
            if v == ItemResult.반려:
                self._reject_claim(rid, by, f"{wid} 상신 단계 반려: {note}")
        held = defaultdict(list)
        for rid, v in results.items():
            if v == ItemResult.보류:
                self.s.exclude_line(wid, rid, f"상신 단계 보류: {note}")
                held[self.s.claim(rid)["agency_id"]].append(rid)
        qtype = self._hold_question_types(wid)
        for aid, rids in sorted(held.items()):
            self._open_inquiry(aid, qtype.get(aid, "건별보류"), rids,
                               f"{wid} 상신 단계 건별 보류: {note}", parent=wid)
        passed = sum(1 for v in results.values() if v == ItemResult.통과)
        self.s.audit(Actor.사람, by, "결정: 상신", "작업", wid, None, Decision.상신.value, "C12",
                     f"{passed}건 {to}에게 상신" + (f" · {note}" if note else ""))
        self.s.reassign(wid, to, Actor.사람, by, "C12", "영업지원팀 검토 후 상신")
        d = self.s.detail(wid)
        ai_row = self.s.one("SELECT ai_id FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
        draft = getattr(self, "pending_draft", "")
        mark = None if not draft else ("그대로" if (note or "").strip() == draft else "수정함" if note else "지움")
        self.s.update_work_detail(wid, 단계="승인", 상신자=by, 상신일=self.today.isoformat(), 상신의견=note or "",
                                  상신={"의견": self.pending_opinion, "판단": note or "", "AI 원본": ai_row["ai_id"] if ai_row else None,
                                       "위험 조건": d.get("위험 조건", []), "AI 초안": mark})
        if mark:
            self.s.audit(Actor.사람, by, "상신 의견 AI 초안", "작업", wid, None, mark, "G46", draft[:150])
        self.s.audit(Actor.사람, by, "상신 판단", "작업", wid, None, self.pending_opinion or ("직접 판단" if note else "생략"), "G32",
                     (f"위험 조건({', '.join(d.get('위험 조건', []))}) · 직접 판단: " if d.get("위험 조건") else "")
                     + (note or "")[:150])
        self.s.set_due(wid, add_bdays(self.today, config.EXEC_APPROVAL_DAYS), "상신 → 영업임원 승인 기한")
        if WorkStatus(self.s.work(wid)["status"]) == WorkStatus.기한경과:
            self.s.set_work_status(wid, WorkStatus.열림, Actor.시스템, "시스템", "C12", "상신으로 새 기한")

    def _hold(self, w, by: str, note: Optional[str], check: str) -> None:
        """C18·G41 보류(판단 유보): 원본 결재권자만, 사유·확인할 내용 필수, 대리점별 소명 요청(기한·에스컬레이션),
        결재는 닫지 않고 '보류' 단계로 두었다가 소명이 끝나면 같은 결재자에게 돌아온다(M8). 한 결재 단위만(M7)."""
        wid, d = w["work_id"], json.loads(w["detail"])
        if not check:
            raise WorkflowError(f"{wid}: 보류에는 확인할 내용이 필요합니다 (G41)")
        by_agency = defaultdict(list)
        for l in self.s.active_lines(wid):
            by_agency[self.s.claim(l["rebate_id"])["agency_id"]].append(l["rebate_id"])
        iqs = []
        for aid, rids in sorted(by_agency.items()):
            iq = self._open_inquiry(aid, "결재보류", rids, f"{wid} 결재 보류 — 확인할 내용: {check}", parent=wid)
            if iq not in iqs:
                iqs.append(iq)
        due = max(date.fromisoformat(self.s.work(i)["due_date"]) for i in iqs)
        self.s.update_work_detail(wid, 단계="보류", 보류={
            "결정자": by, "날짜": self.today.isoformat(), "사유": note, "확인할 내용": check, "소명": iqs,
            "이전 단계": d.get("단계"), "원본 대응": "승인·소명 대기 (원본 W07 흐름도)"})
        self.s.audit(Actor.사람, by, "결정: 보류", "작업", wid, None, Decision.보류.value, "C18·G41",
                     f"사유: {note} · 확인할 내용: {check} · 소명 {', '.join(iqs)}")
        if self.pending_c19:
            self.s.audit(Actor.사람, by, "C19 결재 기록", "작업", wid, None, self.pending_c19["일치"], "C19",
                         self.pending_c19["내용"])
        self.s.set_due(wid, add_bdays(due, config.EXEC_APPROVAL_DAYS), "보류: 소명 기한 + 결재 기한")
        if WorkStatus(self.s.work(wid)["status"]) == WorkStatus.기한경과:
            self.s.set_work_status(wid, WorkStatus.열림, Actor.시스템, "시스템", "C18", "보류로 새 기한")

    def _resume_held(self) -> None:
        """보류한 결재: 연결 건에 열린 소명이 없으면 같은 결재자에게 되돌린다(G41 ②). 불인정 결과도 붙인다(G40)."""
        for w in self.s.open_works():
            d = json.loads(w["detail"])
            if w["kind"] != WorkKind.승인 or d.get("단계") != "보류":
                continue
            rids = [l["rebate_id"] for l in self.s.active_lines(w["work_id"])]
            if any(o["kind"] == WorkKind.소명요청 for r in rids for o in self.s.open_works_of_claim(r)):
                continue
            wid = w["work_id"]
            self.s.update_work_detail(wid, 단계=d["보류"].get("이전 단계"))
            self.s.set_due(wid, add_bdays(self.today, config.EXEC_APPROVAL_DAYS), "보류 해제 → 같은 결재자 결재 기한")
            if WorkStatus(w["status"]) == WorkStatus.기한경과:
                self.s.set_work_status(wid, WorkStatus.열림, Actor.시스템, "시스템", "C18", "보류 해제로 새 기한")
            self.s.audit(Actor.시스템, "시스템", "보류 해제 → 결재 복귀", "작업", wid, None, w["assignee"], "C18·G41",
                         f"소명 {', '.join(d['보류'].get('소명', []))} 종료 → {w['assignee']} 결재로")
            self._attach_disallowed(wid, rids)
            if rids:
                evals = [dict(self.s.claim_eval(r)) | {"amount": self.s.claim(r)["amount"]} for r in rids]
                self._ai(wid, "승인", self._approval_facts(w["title"], evals))

    def _audit_ai_final(self, wid: str, by: str, decision: Decision, results: dict, item_cond: dict) -> None:
        """AI 최종 추천(G46)과 사람의 실제 결정이 같은지 이력에 남긴다. 결정을 막지는 않는다(M4: 결정은 사람)."""
        r = self.s.one("SELECT finding_id, final_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
        fn = json.loads(r["final_json"]) if r and r["final_json"] else {}
        if not fn.get("decision"):
            return
        want_hold = {i["rebate_id"] for i in fn.get("items", []) if i["stage"] == 3 and i.get("rebate_id")}
        want_cond = {i["rebate_id"] for i in fn.get("items", []) if i["stage"] == 2 and i.get("rebate_id")}
        got_hold = {rid for rid, v in results.items() if v == ItemResult.보류}
        diff = []
        if fn["decision"].replace(" ", "") != decision.value.replace(" ", ""):
            diff.append(f"결정 {fn['decision']}→{decision.value}")
        if want_hold != got_hold:
            diff.append(f"보류 {sorted(want_hold)}→{sorted(got_hold)}")
        if want_cond != set(item_cond):
            diff.append(f"건별 조건 {sorted(want_cond)}→{sorted(item_cond)}")
        self.s.audit(Actor.사람, by, "AI 최종 추천 비교", "작업", wid, None, "같음" if not diff else "다름", "G46",
                     f"{r['finding_id']} · " + ("; ".join(diff) if diff else f"AI 추천 {fn['decision']} 그대로"))

    HOLD_QTYPE = {"관계 위험": "관계확인", "마스터 변경": "정보변경"}  # 12/10 정산계좌 변경으로 보류한 건에 실적 근거를 묻던 어긋남

    def _hold_question_types(self, wid: str) -> dict[str, str]:
        """이 결재의 최신 AI 확인할 점 종류로 건별 보류 질문을 고른다: 관계 위험 → 관계확인(G46), 마스터 변경 → 정보변경.
        나머지는 건별보류(실적 근거)."""
        r = self.s.one("SELECT findings_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1", (wid,))
        out: dict[str, str] = {}
        for f in (json.loads(r["findings_json"]) if r else []):
            t = self.HOLD_QTYPE.get(f.get("kind"))
            if t and out.get(f["agency"]) != "관계확인":
                out[f["agency"]] = t
        return out

    def _parse_item_conditions(self, wid: str, text: str, results: dict, decision: Decision) -> dict[str, list[str]]:
        """G46 건별 조건 (11/23): 'RB-00198=대표자 동일인 확인;RB-00184=채권관리팀 회수 계획 확인'.
        승인·조건부 승인에서 통과 건에만 붙일 수 있고, 조건은 G34 목록 검사를 받는다."""
        out: dict[str, list[str]] = defaultdict(list)
        for tok in [t_.strip() for t_ in (text or "").split(";") if t_.strip()]:
            rid, _, cond = tok.partition("=")
            rid, cond = rid.strip(), cond.strip()
            if decision not in (Decision.승인, Decision.조건부승인):
                raise WorkflowError(f"{wid}: 건별 조건은 승인·조건부 승인에서만 붙일 수 있습니다 (G46)")
            if results.get(rid) != ItemResult.통과:
                raise WorkflowError(f"{wid}: 건별 조건은 통과 건에만 붙일 수 있습니다 ({rid}) (G46)")
            self._check_conditions(wid, cond)
            if cond not in out[rid]:
                out[rid].append(cond)
        return dict(out)

    def _parse_items(self, wid: str, items: str, rebate_ids: list[str], decision: Decision) -> dict[str, ItemResult]:
        if "|" in items:
            raise WorkflowError("items에 '|'를 쓸 수 없습니다")
        default = {Decision.반려: ItemResult.반려, Decision.보류: ItemResult.보류}.get(decision, ItemResult.통과)
        spec: dict[str, ItemResult] = {}
        star: Optional[ItemResult] = None
        for tok in [t.strip() for t in items.split(";") if t.strip()]:
            if "=" not in tok:
                raise WorkflowError(f"{wid}: items 형식은 '장려금ID=통과|보류|반려' 입니다: {tok}")
            k, v = (x.strip() for x in tok.split("=", 1))
            try:
                res = ItemResult(v)
            except ValueError:
                raise WorkflowError(f"{wid}: 건별 결과는 통과/보류/반려만 됩니다: {v}") from None
            if res == ItemResult.제외:
                raise WorkflowError(f"{wid}: '제외'는 시스템만 씁니다")
            if k == "*":
                star = res
            elif k not in rebate_ids:
                raise WorkflowError(f"{wid}: {k}은(는) 이 작업에 연결된 건이 아닙니다")
            else:
                spec[k] = res
        fill = star or (default if not items.strip() else None)
        out = {}
        for rid in rebate_ids:
            if rid in spec:
                out[rid] = spec[rid]
            elif fill:
                out[rid] = fill
            else:
                raise WorkflowError(f"{wid}: {rid}의 결과가 없습니다 (P6 검사 ①, 나머지는 '*=결과')")
        return out

    AR_CHOICES = ("전액 상계", "일부 상계", "그대로 지급", "회수 계획 확인 후 지급", "보류")
    HOLD_TYPES = ("회수 계획 대기", "입금 확인 중", "금액 다툼", "기타")

    def _recon_checks_done(self) -> dict[str, dict]:
        """결정된 채권 검토들의 대사 확인 결과(나중 결정이 앞 결정을 덮음)."""
        out = {}
        for w in self.s.q("SELECT detail FROM work_item WHERE kind IN (?,?) AND decision IS NOT NULL ORDER BY decided_at, work_id",
                          (str(WorkKind.채권협의), str(WorkKind.조건이행))):
            out.update(json.loads(w["detail"]).get("대사확인", {}))
        return out

    def _latest_cards(self, wid: str) -> tuple[list[dict], dict[str, dict]]:
        row = self.s.one("SELECT facts_json, result_json FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))
        if not row:
            return [], {}
        return json.loads(row["facts_json"]), {r["단위"]: r for r in json.loads(row["result_json"])}

    def recon_prefill(self, wid: str) -> dict[str, dict]:
        """화면(11/30~)이 대사 확인 칸에 넣을 미리 채운 값 {키: {결과, 대상 채권}}."""
        cards, recs = self._latest_cards(wid)
        out = {}
        for c in cards:
            out.update(arcard.prefill_checks(c, recs.get(c["단위"])))
        return out

    def _parse_recon_checks(self, wid: str, p: dict, note: Optional[str]) -> dict[str, dict]:
        """recon_checks = "AR-D00085=입금 기록 누락;DP-00003=연결 오류 AR-D00085;*=추천대로". 없으면 기록 안 함(미확인).
        미리 채운 값과 다르면 사유(note) 필요. 연결 오류의 대상 채권은 같은 대리점·입금일 이전 청구여야 한다."""
        text = (p.get("recon_checks") or "").strip()
        if not text:
            return {}
        pre = self.recon_prefill(wid)
        given = {}
        for part in [x.strip() for x in text.split(";") if x.strip()]:
            k, _, v = part.partition("=")
            given[k.strip()] = v.strip()
        accept_rest = given.pop("*", None) == "추천대로"
        ars = {r.ar_id: r for r in self.ds.receivables}
        deps = {d.deposit_id: d for d in self.deposits}
        out = {}
        for k in sorted(set(given) | (set(pre) if accept_rest else set())):
            if k not in pre:
                raise WorkflowError(f"{wid}: '{k}'는 이번 채권 검토에서 확인할 대사가 아닙니다")
            if k in given:
                v = given[k]
                res, target = ((v, "") if v in arcard.RECON_RESULTS else
                               ("연결 오류", v[len("연결 오류"):].strip()) if v.startswith("연결 오류") else (v, ""))
            else:
                res, target = pre[k]["결과"], pre[k]["대상 채권"]
            if res not in arcard.RECON_RESULTS:
                raise WorkflowError(f"{wid}: {k} 확인 결과 '{res}'를 알 수 없습니다 (가능: {' / '.join(arcard.RECON_RESULTS)})")
            if res == "연결 오류" and k.startswith("DP-"):
                d, a = deps.get(k), ars.get(target)
                if not a or a.agency_id != d.agency_id or a.invoice_date > d.deposit_date:
                    raise WorkflowError(f"{wid}: {k} 연결 오류의 맞는 채권 '{target}'은 같은 대리점의 입금일 이전 청구 채권이어야 합니다")
            differs = (res, target if res == "연결 오류" else "") != (pre[k]["결과"], pre[k]["대상 채권"] if pre[k]["결과"] == "연결 오류" else "")
            out[k] = {"결과": res, "대상 채권": target if res == "연결 오류" else "", "추천": pre[k]["결과"]
                      + (f" {pre[k]['대상 채권']}" if pre[k]["대상 채권"] else ""), "다름": differs, "확인일": self.today.isoformat()}
        if any(v["다름"] for v in out.values()) and not note:
            raise WorkflowError(f"{wid}: 대사 확인 결과가 미리 채운 값과 다르면 사유(note)가 필요합니다")
        return out

    def ai_agreement(self) -> dict:
        """A12: AI 추천 vs 채권관리팀 확정 (상계 결정·대사 확인). 발표용 숫자."""
        plan_same = plan_all = rc_same = rc_all = 0
        diffs = []
        for w in self.s.q("SELECT work_id, detail FROM work_item WHERE kind=? AND decision IS NOT NULL ORDER BY work_id",
                          (str(WorkKind.채권협의),)):
            d = json.loads(w["detail"])
            for k, u in d.get("상계결정", {}).items():
                plan_all += 1
                plan_same += u.get("추천") == u["선택"]
                if u.get("추천") != u["선택"]:
                    diffs.append(f"{w['work_id']} {k}: 추천 {u.get('추천')} → {u['선택']}")
            for k, v in d.get("대사확인", {}).items():  # 채권 검토의 대사 확인 (조건 이행 쪽은 아래)
                rc_all += 1
                rc_same += not v["다름"]
                if v["다름"]:
                    diffs.append(f"{w['work_id']} {k}: 추천 {v['추천']} → {v['결과']}")
        rp_same = rp_all = 0
        for w in self.s.q("SELECT work_id, detail FROM work_item WHERE kind=? AND condition=? AND decision IS NOT NULL ORDER BY work_id",
                          (str(WorkKind.조건이행), config.AR_PLAN_CHECK)):
            dd = json.loads(w["detail"])
            for k, v in dd.get("대사확인", {}).items():
                rc_all += 1
                rc_same += not v["다름"]
            rp = dd.get("회수계획")
            if rp and rp.get("추천"):
                rp_all += 1
                same = rp["추천"] == f"{rp['금액']}@{rp['날짜']}"
                rp_same += same
                if not same:
                    diffs.append(f"{w['work_id']} 회수 계획: 추천 {rp['추천']} → {rp['금액']}@{rp['날짜']}")
        return {"상계 결정": {"같음": plan_same, "전체": plan_all}, "대사 확인": {"같음": rc_same, "전체": rc_all},
                "회수 계획": {"같음": rp_same, "전체": rp_all}, "다른 곳": diffs}

    def _plan_cards(self, wid: str) -> list[dict]:
        """회수 계획 카드: 조건 이행(채권관리팀 회수 계획 확인)의 판단 단위별 채권 카드 + 회수 계획 추천 (상계 없음)."""
        pay, cutoff = target_run(self.today)
        plans = [json.loads(w["detail"])["회수계획"] for w in self.s.q(
            "SELECT detail FROM work_item WHERE kind=? AND condition=? AND decision=?",
            (str(WorkKind.조건이행), config.AR_PLAN_CHECK, str(Decision.이행))) if json.loads(w["detail"]).get("회수계획")]
        checks = self._recon_checks_done()
        units = defaultdict(list)
        amounts = defaultdict(int)
        for l in self.s.active_lines(wid):
            c = self.s.claim(l["rebate_id"])
            key = self.s.claim_eval(l["rebate_id"])["group_id"] or c["agency_id"]
            if c["agency_id"] not in units[key]:
                units[key].append(c["agency_id"])
            amounts[key] += c["amount"]
        out = []
        for key, aids in sorted(units.items()):
            ph = ",".join("?" * len(aids))
            hist = [{"월": r["period_ym"], "장려금": r["amt"], "원본 상태": r["st"]} for r in self.s.q(
                f"SELECT period_ym, SUM(amount) amt, GROUP_CONCAT(DISTINCT orig_status) st FROM claim "
                f"WHERE agency_id IN ({ph}) GROUP BY period_ym ORDER BY period_ym", aids)]
            c = arcard.card(key, sorted(aids), amounts[key], 0, self.ds.receivables, self.deposits, pay, hist,
                            plans=[pl for pl in plans if set(pl["대리점"]) & set(aids)], today=self.today, checks=checks)
            out.append(arcard.plan_card(c, cutoff))
        return out

    def plan_prefill(self, wid: str) -> str:
        """화면(11/30~)이 회수 계획 칸에 넣을 미리 채운 값 '금액@날짜' (단위 합계, 가장 이른 날짜)."""
        _, recs = self._latest_cards(wid)
        if not recs:
            return ""
        # 12/01 회수 계획 초안이 여러 회차(23번)면 날짜는 가장 늦은 회수 기한 (그때까지 전액)
        last = [((r.get("회수 계획 초안") or {}).get("분할") or [{"기한": r["날짜"]}])[-1]["기한"] for r in recs.values()]
        return f"{sum(r['금액'] for r in recs.values())}@{max(last)}"

    def _recovery_plan(self, wid: str, text: str, note: Optional[str] = None) -> Optional[dict]:
        """회수 계획 '금액@YYYY-MM-DD' (예: 3000000@2026-08-31). 없으면 None (화면 작업 때 필수로, 11/27).
        회수 계획 카드의 추천(미리 채운 값)과 다르면 사유(note)가 필요하다."""
        if not text:
            return None
        amt, _, day = text.partition("@")
        try:
            amount, until = int(amt.replace(",", "").strip()), date.fromisoformat(day.strip())
        except ValueError:
            raise WorkflowError(f"{wid}: 회수 계획은 '금액@날짜' 형식입니다 (예: 3000000@2026-08-31)") from None
        if amount <= 0 or until < self.today:
            raise WorkflowError(f"{wid}: 회수 계획 금액은 0보다 크고 날짜는 오늘({self.today}) 이후여야 합니다")
        aids = sorted({self.s.claim(l["rebate_id"])["agency_id"] for l in self.s.active_lines(wid)})
        pre = self.plan_prefill(wid)
        _, recs = self._latest_cards(wid)  # 12/01 전 방식(이번 회차 마감까지 전액) 추천도 같은 것으로 본다 (이미 쌓인 시연 사건 재생)
        old_pre = f"{sum(r['금액'] for r in recs.values())}@{min(r['날짜'] for r in recs.values())}" if recs else ""
        if pre and f"{amount}@{until.isoformat()}" not in (pre, old_pre) and not note:
            raise WorkflowError(f"{wid}: 회수 계획이 추천({pre})과 다르면 사유(note)가 필요합니다")
        return {"대리점": aids, "금액": amount, "날짜": until.isoformat(), "결정일": self.today.isoformat(), "업무": wid,
                "추천": pre}

    def _ar_ready(self, wid: str, by: str, why: str) -> None:
        """확인 대기 → 재검토 (G49 ⑤). 재검토 기한은 다시 채권 검토 기한(5영업일), 재검토에서는 보류할 수 없다."""
        self.s.update_work_detail(wid, 단계="재검토", **{"확인 결과": why})
        self.s.set_due(wid, add_bdays(self.today, config.AR_DAYS), "보류 확인 뒤 재검토 (G49 ⑤)")
        self.s.audit(Actor.사람 if by != "시스템" else Actor.시스템, by, "채권 검토 재검토로", "작업", wid,
                     "확인 대기", "재검토", "G49", why)

    def _parse_ar_plan(self, wid: str, p: dict, rids: list[str], decision: Decision) -> tuple[dict, dict[str, ItemResult]]:
        """채권 협의 대리점별 결정 (11/27). 관련자 그룹은 그룹 단위로 한 번 정한다.

        - '대리점별 결정': agency_plan = "G-01=전액 상계;D-028=일부 상계 500000;D-036=보류;*=전액 상계"
        - '상계 후 지급'(전체 전액 상계) / '그대로 지급'(전체): 예전 방식. items의 보류 건은 보류로.
        상계액은 채권 파일의 90일 초과 연체와 장려금 중 작은 값(상계가능)을 넘을 수 없다.
        코드 기본안(상계가능이 있으면 전액 상계)과 다르게 고르면 사유(note)가 필요하다.
        결과: ({판단단위: {선택, 대리점, 상계액, 지급액, 건별 상계, 사유 필요}}, {장려금: 통과/보류})"""
        offset = self.s.detail(wid)["offset"]
        by_agency = defaultdict(list)
        for rid in rids:
            by_agency[self.s.claim(rid)["agency_id"]].append(rid)
        unit_of = {aid: (self.s.claim_eval(r)["group_id"] or aid) for aid, rs in by_agency.items() for r in rs[:1]}
        units = defaultdict(list)
        for aid, key in unit_of.items():
            units[key].append(aid)
        raw: dict[str, str] = {}
        if decision == Decision.대리점별:
            text = (p.get("agency_plan") or "").strip()
            if not text:
                raise WorkflowError(f"{wid}: 대리점별 결정에는 agency_plan이 필요합니다 (예: G-01=전액 상계;*=전액 상계)")
            for part in [x.strip() for x in text.split(";") if x.strip()]:
                key, _, val = part.partition("=")
                raw[key.strip()] = val.strip()
        else:
            legacy = self._parse_items(wid, p.get("items", ""), rids, decision)
            if ItemResult.반려 in legacy.values():
                raise WorkflowError(f"{wid}: 채권협의는 장려금을 반려할 수 없습니다(통과/보류만). 반려는 승인권자가 합니다")
            base = "전액 상계" if decision == Decision.상계후지급 else "그대로 지급"
            for key, aids in units.items():
                held = any(legacy[r] == ItemResult.보류 for a in aids for r in by_agency[a])
                raw[key] = "보류" if held else base
        default = raw.pop("*", None)
        recs = self._ar_recommendation(wid)
        est_ars = arcard.estimate(self.ds.receivables, self.deposits)[0]
        stage = self.s.detail(wid).get("단계")
        holds_in: dict[str, tuple[str, str]] = {}  # G49 ⑤ 보류 사유: holds = "D-046=입금 확인 중:DP 입금 확인;G-01=금액 다툼:…"
        for part in [x.strip() for x in (p.get("holds") or "").split(";") if x.strip()]:
            k, _, v = part.partition("=")
            typ, _, cond = v.partition(":")
            holds_in[unit_of.get(k.strip(), k.strip())] = (typ.strip(), cond.strip())
        choice: dict[str, str] = {}
        for key, val in raw.items():
            if key in units:
                choice[key] = val
            elif key in unit_of:
                g = unit_of[key]
                if g != key:  # 그룹 구성원을 따로 적은 경우: 구성원끼리 같은 선택이어야 한다
                    if choice.get(g, val) != val:
                        raise WorkflowError(f"{wid}: 관련자 그룹 {g}는 한 번에 정합니다 ({key}만 다르게 고를 수 없음)")
                choice[g] = val
            else:
                raise WorkflowError(f"{wid}: '{key}'는 이 채권 협의의 대리점·그룹이 아닙니다")
        plan, results = {}, {}
        for key, aids in sorted(units.items()):
            val = choice.get(key, default)
            if not val:
                raise WorkflowError(f"{wid}: {key}의 결정이 없습니다 (*=… 로 나머지를 한 번에 정할 수 있습니다)")
            sel, amt_txt = (val, "") if val in self.AR_CHOICES else \
                ("일부 상계", val[len("일부 상계"):].strip()) if val.startswith("일부 상계") else (val, "")
            if sel not in self.AR_CHOICES:
                raise WorkflowError(f"{wid}: {key} 결정 '{val}'을 알 수 없습니다 (가능: {' / '.join(self.AR_CHOICES)})")
            if sel == "보류" and stage == "재검토":
                raise WorkflowError(f"{wid}: 재검토에서는 보류할 수 없습니다. 전액·일부 상계, 그대로 지급, 회수 계획 확인 후 지급 중에서 "
                                    f"고르세요 (금액이 확실하지 않으면 확실한 금액만 일부 상계, G49 ⑤)")
            hold = None
            if sel == "보류":
                typ, cond = holds_in.get(key) or (("기타", (p.get("note") or "").strip()) if decision != Decision.대리점별 else ("", ""))
                if typ not in self.HOLD_TYPES or not cond:
                    raise WorkflowError(f"{wid}: {key} 보류에는 사유 유형({' / '.join(self.HOLD_TYPES)})과 해제 조건이 필요합니다 "
                                        f"(holds 예: {key}=입금 확인 중:미입금 채권 입금 여부 확인, G49 ⑤)")
                hold = {"유형": typ, "해제 조건": cond, "기한": add_bdays(self.today, config.AR_DAYS).isoformat(),
                        "대리점": sorted(aids)}
            can = sum(offset[a]["상계가능"] for a in aids)
            reb = sum(offset[a]["장려금"] for a in aids)
            if sel == "전액 상계":
                amount = can
            elif sel == "일부 상계":
                try:
                    amount = int(amt_txt.replace(",", ""))
                except ValueError:
                    raise WorkflowError(f"{wid}: {key} 일부 상계는 금액이 필요합니다 (예: {key}=일부 상계 500000)") from None
                if not 0 < amount < can:
                    raise WorkflowError(f"{wid}: {key} 일부 상계액 {amount:,}원은 0원보다 크고 상계가능 {can:,}원보다 작아야 합니다"
                                        " (채권 파일 90일 초과 연체·장려금 기준)")
            else:
                amount = 0
            per_claim, left = {}, amount  # 대리점 번호 순서로 각자 상계가능까지 나눠 담는다
            for a in sorted(aids):
                take = min(left, offset[a]["상계가능"])
                left -= take
                for r in sorted(by_agency[a]):
                    amt = self.s.claim(r)["amount"]
                    per_claim[r] = min(take, amt)
                    take -= per_claim[r]
                    results[r] = ItemResult.보류 if sel == "보류" else ItemResult.통과
            # 미리 채운 값(채권 카드 추천, G49 ②). 없으면 코드 기본안
            rec = recs.get(key) or {"추천": "전액 상계" if can > 0 else "그대로 지급", "금액": can}
            differs = sel != rec["추천"] or (sel == "일부 상계" and amount != rec.get("금액"))
            # A11 상계 처리 내역: 대리점마다 그 대리점의 90일 초과 채권에 만기 오래된 순으로 (G49 ④ [가정])
            lines_ = [x for r, v in sorted(per_claim.items()) if v  # ⑥ 7/1 이후 입금을 반영한 추정 잔액 기준
                      for x in arcard.allocate(v, r, [a for a in est_ars if a.agency_id == self.s.claim(r)["agency_id"]])]
            plan[key] = {"선택": sel, "대리점": sorted(aids), "상계가능": can, "상계액": amount,
                         "지급액": 0 if sel == "보류" else reb - amount, "건별 상계": per_claim, "상계 내역": lines_,
                         "추천": rec["추천"], "사유 필요": sel == "보류" or differs}
            if hold:
                plan[key]["보류"] = hold
        # 예전 방식(전체 '그대로 지급')은 지금 화면이 그대로 쓰므로 막지 않는다. 대리점별 결정에서만 사유를 받는다(화면 작업 때 통일)
        if decision == Decision.대리점별 and any(u["사유 필요"] for u in plan.values()) and not (p.get("note") or "").strip():
            odd = [k for k, u in plan.items() if u["사유 필요"]]
            raise WorkflowError(f"{wid}: 추천(미리 채운 값)과 다르게 고르거나 보류한 곳({', '.join(odd)})이 있으면 "
                                f"사유(note)가 필요합니다")
        return plan, results

    # ------------------------------------------------------------ 12/07 B+ 연체 보류 (상계 대신, 평가자 지적 A3)
    def hold_plan(self, period: str) -> dict:
        """귀속월 장려금(앱이 실제로 지급할 청구 금액)에 30일 초과 연체 보류를 적용한 표. 계산은 w07.policy (정책 화면과 같은 규칙).

        판정단위 = 지금 판정의 관련자 그룹(없으면 대리점). 채권 = 6/30 스냅샷 + 7/1 이후 입금을 만기 오래된 채권부터 갚은 것으로
        추정(arcard.estimate, 원본 불변) → 완납한 곳은 연체가 0이 되어 보류가 풀린다."""
        amounts, unit_of = defaultdict(int), {}
        for c in self.s.q("SELECT rebate_id, agency_id, amount FROM claim WHERE period_ym=? AND status!=?",
                          (period, str(ClaimStatus.반려))):
            amounts[c["agency_id"]] += c["amount"]
            e = self.s.claim_eval(c["rebate_id"])
            if e is not None and e["group_id"]:
                for m in e["group_members"].split(", "):
                    unit_of[m] = e["group_id"]
        est, _ = arcard.estimate(self.ds.receivables, self.deposits)
        return policy.hold_for(dict(amounts), unit_of, est, period, config.HOLD_DAYS)

    def hold_balance(self, aid: str) -> int:
        """대리점의 아직 풀리지 않은 보류 잔액 = 송금된 이체의 보류 합 − 해제 합 (보류 원장)."""
        r = self.s.one("SELECT COALESCE(SUM(p.held - p.released), 0) n FROM payment p JOIN claim c ON c.rebate_id=p.rebate_id "
                       "WHERE c.agency_id=? AND p.result='성공'", (aid,))
        return int(r["n"])

    def hold_of(self, rid: str, plan: Optional[dict] = None) -> tuple[int, int, str]:
        """이 장려금을 보낼 때 (보류액, 해제액, 사유). 송금 = 장려금 − 보류 + 해제.
        보류: 판정단위가 30일 초과 연체면 대리점 몫(청구 금액 비례)을 연체액 한도로. 해제: 판정단위에 30일 초과 연체가 없으면(완납)
        지난 보류 잔액 전부를 이번 정산에 더한다. 판단은 입금 기록(사건)으로만 하고 새 사건 종류는 없다."""
        c = self.s.claim(rid)
        aid = c["agency_id"]
        plan = plan or self.hold_plan(c["period_ym"])
        unit = next(u for u in plan["units"] if aid in u["members"])
        ag = plan["agencies"][aid]
        held = int(round(ag["hold"] * c["amount"] / ag["amount"])) if ag["amount"] else 0
        if held:
            return held, 0, f"{unit['unit']} {unit['reason']} · 완납 시 다음 정산 지급"
        released = 0 if unit["held"] else self.hold_balance(aid)
        return 0, released, (f"{unit['unit']} {config.HOLD_DAYS}일 초과 연체 없음(완납 확인, 입금 기록) → 지난 보류 해제"
                             if released else "")

    def _open_hold_check(self, rebate_ids: list[str]) -> None:
        """채권관리팀 '보류 확인' 업무 (귀속월마다 1건, 보류 대상이 있을 때만). 결정은 없고 확인·기록 정정 요청만 하며
        지급을 막지 않는다 (보류는 이체 때 자동 계산). 기록이 틀리면 '기록 정정 요청' → 채권·입금 기록 맞추기(회계팀 확인)."""
        by_period = defaultdict(list)
        for rid in rebate_ids:
            by_period[self.s.claim(rid)["period_ym"]].append(rid)
        for period, rids in sorted(by_period.items()):
            plan = self.hold_plan(period)
            units = [u for u in plan["units"] if u["held"]]
            aids = {m for u in units for m in u["members"]}
            lines = [(r, self.s.claim(r)["judged_run_id"]) for r in sorted(rids) if self.s.claim(r)["agency_id"] in aids]
            if not lines:
                continue
            self.s.create_work(WorkKind.채권협의, f"{period} 연체 보류 확인 ({len(units)}단위)", config.TEAM_AR, lines,
                               due_date=add_bdays(self.today, config.AR_DAYS),
                               detail={"유형": HOLD_CHECK, "귀속월": period, "보류 기준일": config.HOLD_DAYS,
                                       "reason": f"약정일 지나 {config.HOLD_DAYS}일 초과 연체 {len(units)}단위 · 보류 "
                                                 f"{plan['hold_total']:,}원 (이체 때 자동 차감, 완납 시 다음 정산 지급)"},
                               rule="B+·30일 보류")

    def _hold_check(self, wid: str, decision: Decision, by: str, note: Optional[str]) -> None:
        """보류 확인 업무의 두 단추. 확인 = 지금 보류 표를 확인했다는 기록(업무 끝). 기록 정정 요청 = 채권·입금 기록이 틀려
        보류가 맞지 않는 곳을 채권·입금 기록 맞추기(회계팀 확인)로 넘김 — 업무는 열어 두고, 바로잡힌 입금이 들어오면 보류가 다시
        계산된다. 어느 쪽도 지급액을 직접 바꾸지 않는다(예외 지급 없음)."""
        d = self.s.detail(wid)
        plan = self.hold_plan(d["귀속월"])
        held = [{"단위": u["unit"], "보류": u["hold"], "최대 연체일": u["max_overdue_days"]} for u in plan["units"] if u["held"]]
        if decision == Decision.추가확인요청:
            if not note:
                raise WorkflowError(f"{wid}: 기록 정정 요청에는 어느 기록이 틀렸는지(note)가 필요합니다")
            asks = d.get("정정 요청", []) + [{"날짜": self.today.isoformat(), "요청자": by, "내용": note}]
            self.s.update_work_detail(wid, **{"정정 요청": asks, "단계": "기록 정정 요청"})
            self.s.audit(Actor.사람, by, "기록 정정 요청 (채권·입금 기록 맞추기 → 회계팀 확인)", "작업", wid, None,
                         "회계팀 확인", "B+·X5", note[:200])
            return
        self.s.update_work_detail(wid, **{"확인한 보류": held, "확인한 보류 합계": plan["hold_total"]})
        self.s.record_decision(wid, decision.value, by, None, note or "보류 대상 확인", {})
        self.s.audit(Actor.사람, by, "연체 보류 확인", "작업", wid, None, f"{len(held)}단위 {plan['hold_total']:,}원",
                     "B+·30일 보류", note or "보류 대상 확인")

    def _offset_of(self, rid: str) -> int:
        """이 장려금에서 뺄 상계액: 결정된 채권 협의 중 가장 마지막 것의 '건별 상계' (통과 건만)."""
        row = self.s.one("SELECT w.detail FROM work_claim l JOIN work_item w ON w.work_id=l.work_id "
                         "WHERE l.rebate_id=? AND w.kind=? AND w.decision IS NOT NULL AND l.result=? "
                         "ORDER BY w.work_id DESC LIMIT 1", (rid, str(WorkKind.채권협의), str(ItemResult.통과)))
        if not row:
            return 0
        for u in json.loads(row["detail"]).get("상계결정", {}).values():
            if rid in u.get("건별 상계", {}):
                return int(u["건별 상계"][rid])
        return 0

    def _recheck_before_approval(self, w, passed: list[str], decision: Optional[Decision] = None,
                                 condition: Optional[str] = None) -> None:
        """승인 직전 재검사 (S3): 통과시키는 건의 판정이 연결 당시와 같고, 승인권자가 맞고, 소명 중이 아닌지.
        G40: 정보변경 소명이 불인정된 건은 '회사 직접 확인' 조건부 승인일 때만 통과(상신은 영업임원에게 넘기는 것이라 통과)."""
        lines = {l["rebate_id"]: l for l in self.s.active_lines(w["work_id"])}
        dis = json.loads(w["detail"]).get("불인정", {})
        for rid in passed:
            c = self.s.claim(rid)
            if lines[rid]["run_id"] != c["judged_run_id"]:
                raise WorkflowError(f"{rid}: 승인 직전 재검사 실패 — 작업 생성 뒤 판정이 바뀌었습니다")
            need = self.s.claim_eval(rid)["required_approver"]
            if need != final_approver(w):
                raise WorkflowError(f"{rid}: 승인 직전 재검사 실패 — 필요 승인권자 {need}, 이 결재의 승인권자 {final_approver(w)}")
            if any(o["kind"] == WorkKind.소명요청 for o in self.s.open_works_of_claim(rid)):
                raise WorkflowError(f"{rid}: 소명 중인 건은 통과시킬 수 없습니다. 보류로 두세요 (P5 ②)")
            if engine.FLAG_INELIGIBLE in self.s.claim_eval(rid)["flags"] and decision != Decision.상신:
                # G45: 마스터상 장려금 대상이 아닌 대리점 건은 승인으로 지급하지 않는다. 반려하거나, 대상 여부를
                # 바로잡을 때까지 보류. 상신은 영업임원에게 넘기는 것이라 허용(영업임원도 승인은 불가) (PR #5 남은 문제, 11/23)
                raise WorkflowError(f"{rid}: 장려금 대상이 아닌 대리점 건은 승인할 수 없습니다. "
                                    f"반려하거나, 대상 여부를 바로잡을 때까지 보류로 두세요 (G45)")
            if engine.FLAG_HOLD in self.s.claim_eval(rid)["flags"]:
                if dis.get(rid, {}).get("정보변경"):
                    picked = [x.strip() for x in (condition or "").split(";")]  # 글자 포함이 아니라 목록에서 고른 조건만 (G34·G40)
                    if decision == Decision.상신 or (decision == Decision.조건부승인 and config.DIRECT_CHECK in picked):
                        continue
                    raise WorkflowError(f"{rid}: 정보변경 소명이 불인정된 건({dis[rid]['소명']})은 반려하거나 "
                                        f"'{config.DIRECT_CHECK}' 조건부 승인만 할 수 있습니다 (G40)")
                raise WorkflowError(f"{rid}: 정보변경 소명이 확인되지 않은 건(R9)은 통과시킬 수 없습니다. "
                                    f"반려하거나 보류로 두세요 (G8)")

    # ------------------------------------------------------------ 판정 변화 → 후속 작업 (R6)
    def _route_flags(self, rebate_ids: list[str], initial: bool = False,
                     new_flags: Optional[dict[str, set[str]]] = None) -> None:
        """표시에 맞춰 소명·채권 작업을 만든다.

        - 처음 적재: 현재 표시 전체 기준. 단 관계 정황(입금계좌)은 소명 작업 대신 승인 브리핑으로 넘긴다.
        - 재판정: **새로 붙은 표시만** 본다(new_flags). 이미 알던 정황으로 작업을 다시 만들지 않는다.
        """
        hold, deposit, ar = defaultdict(list), defaultdict(list), []
        for rid in rebate_ids:
            e = self.s.claim_eval(rid)
            flags = set(e["flags"].split(", ")) if e["flags"] else set()
            if new_flags is not None:
                flags = new_flags.get(rid, set())
            aid = self.s.claim(rid)["agency_id"]
            if engine.FLAG_HOLD in flags:
                hold[aid].append(rid)
            if engine.FLAG_DEPOSIT in flags and not initial:
                deposit[aid].append(rid)
            if engine.FLAG_AR in flags and not any(o["kind"] == WorkKind.채권협의 for o in self.s.open_works_of_claim(rid)):
                ar.append(rid)
        for aid, rids in sorted(hold.items()):
            self._open_inquiry(aid, "정보변경", rids, "식별정보 변경으로 관련자 그룹 이탈 — 변경 사유 소명 요청 (R9)",
                               correction_events=self._agency_events(aid))
        for aid, rids in sorted(deposit.items()):
            self._open_inquiry(aid, "입금계좌", rids, "다른 대리점 계좌로 입금한 정황 — 사유 소명 요청 (R3)")
        if ar and config.AR_OFFSET_FLOW:  # 12/07 B+: 90일 초과 → 상계 검토(CO)는 끔. 연체는 이체 때 30일 보류로
            self._open_ar(ar)

    def _apply_changes(self, changes: list[dict]) -> None:
        post_review, reroute, added = [], [], {}
        for ch in changes:
            if "flags" in ch["changes"]:
                b, a = ch["changes"]["flags"]
                added[ch["rebate_id"]] = set(a) - set(b)
            rid = ch["rebate_id"]
            st = ClaimStatus(self.s.claim(rid)["status"])
            if st in PAID:
                if engine.ACTION_POST_REVIEW in ch["actions"]:
                    post_review.append((rid, ch))
                continue
            if st == ClaimStatus.반려:
                continue
            why = f"{self.s.claim(rid)['last_run_id']} 재판정: " + ", ".join(
                f"{f} {self._fmt(b)} → {self._fmt(a)}" for f, (b, a) in ch["changes"].items())
            self._withdraw_decisions(rid, why)
            reroute.append(rid)
        if reroute:
            self._route_flags(reroute, new_flags=added)
        if post_review:
            rows = [(rid, self.s.claim(rid)["judged_run_id"]) for rid, _ in post_review]
            self.s.create_work(WorkKind.사후검토, f"지급 완료 건 재판정 변화 사후검토 ({len(rows)}건)",
                               config.TEAM_SALES_EXEC, rows,
                               detail={"type": "재판정", "reason": "지급 완료 건의 판정이 바뀜 (R6)", "changes": {rid: {f: [self._fmt(b), self._fmt(a)] for f, (b, a) in ch["changes"].items()}
                                                   for rid, ch in post_review}}, rule="R6")

    def _withdraw_decisions(self, rid: str, why: str) -> None:
        """판정 근거가 바뀐 건을 진행 중인 결재·조건 확인에서 뺀다.
        보류 중인 결재는 그룹·승인권자가 그대로면 빼지 않고 새 판정으로 바꿔 둔다. 빼면 작업이 취소되어
        보류한 사람에게 돌아가지 못하고 상신부터 다시 하게 된다 (G41 ②)."""
        self.reapprove_reason[rid] = why
        for o in self.s.open_works_of_claim(rid):
            if o["kind"] not in (WorkKind.승인, WorkKind.조건이행):
                continue
            if self._stays_held(o, rid):
                self.s.add_line(o["work_id"], rid, self.s.claim(rid)["judged_run_id"], f"보류 유지(G41): {why}")
            else:
                self.s.exclude_line(o["work_id"], rid, why)

    def _stays_held(self, work, rid: str) -> bool:
        d = json.loads(work["detail"])
        if work["kind"] != WorkKind.승인 or d.get("단계") != "보류":
            return False
        e = self.s.claim_eval(rid)
        _, _, gid, need = d["묶음"].split("|")  # 묶음 = 귀속월|순서|그룹|승인권자 (_ensure_routing)
        return (e["group_id"] or "", e["required_approver"]) == (gid, need)

    @staticmethod
    def _fmt(v) -> str:
        if isinstance(v, tuple):
            return "(" + ", ".join(v) + ")"
        return f"{v:,}" if isinstance(v, int) else str(v)

    # ------------------------------------------------------------ 작업 만들기
    def _question(self, typ: str, agency: str, rebate_ids: list[str], reason: str, members: list[str],
                  deposits: list[str], trigger: bool) -> dict:
        tmpl, evidence = config.INQUIRY_QUESTIONS.get(typ, config.INQUIRY_QUESTIONS["추가자료"])
        text = tmpl.format(members=", ".join(members), agency=agency, deposits=", ".join(deposits) or "-",
                           rebates=", ".join(rebate_ids), reason=reason)
        return {"id": "", "type": typ, "agency": agency, "text": text, "evidence": evidence, "status": "미답",
                "answer": "", "files": [], "trigger": trigger}

    def _group_deposits(self, members: list[str]) -> list[tuple[str, str]]:
        """그룹 구성원과 얽힌 입금계좌 정황 (입금 번호, 입금한 대리점)."""
        if not self.result or not self.result.evidence_by_period:
            return []
        latest = sorted(self.result.evidence_by_period)[-1]
        out = []
        for d in self.result.evidence_by_period.get(latest, []):
            if d.payer_agency in members or set(d.account_owners) & set(members):
                out.append((d.deposit_id, d.payer_agency))
        return out

    def _open_inquiry(self, agency: str, typ: str, rebate_ids: list[str], reason: str,
                      parent: Optional[str] = None, correction_events: Optional[list[str]] = None,
                      carry: Optional[list[dict]] = None, pr: Optional[str] = None, only: bool = False) -> str:
        """소명 요청. G39: 관련자 그룹이면 그룹 합본 1건 — 열려 있는(회신 전) 합본이 있으면 질문만 더하고,
        없으면 그룹 질문(관계 사유·입금 정황·과거 관계) + 이번 사유로 새로 만든다. 질문마다 답함/미답."""
        lines = [(rid, self.s.claim(rid)["judged_run_id"]) for rid in rebate_ids]
        e = self.s.claim_eval(rebate_ids[0]) if rebate_ids else None
        gid = e["group_id"] if e else None
        members = e["group_members"].split(", ") if gid else [agency]
        deps = self._group_deposits(members) if gid else []
        trig = self._question(typ, agency, rebate_ids, reason, members,
                              [x for x, payer in deps if payer == agency] or [x for x, _ in deps], True)
        if pr:
            trig["사후검토"] = pr  # G38: 이 답으로 사후검토(pr)를 결정 단계로 넘긴다. 6월 결정과는 따로
        if gid and carry is None:
            same = next((w for w in self.s.open_works() if w["kind"] == WorkKind.소명요청 and w["status"] == WorkStatus.열림
                         and json.loads(w["detail"]).get("group") == gid), None)
            if same:
                wid, d = same["work_id"], json.loads(same["detail"])
                have = {l["rebate_id"] for l in self.s.active_lines(wid)}
                if not pr:  # 사후검토 건(이미 지급)은 6월 소명의 건 목록에 넣지 않는다(G38, 결정 분리)
                    for rid, run in lines:
                        if rid not in have:
                            self.s.add_line(wid, rid, run, f"그룹 합본 소명에 추가: {agency} {typ}")
                qs = d["questions"]
                if pr:  # 같은 1~5월 관계 질문(과거관계)이 이미 있으면 그 질문에 표시만 한다 — 대리점은 한 번만 답함
                    old = (None if typ == "사후추가확인" else  # 추가 확인은 이미 답한 질문으로 대신하지 않고 새로 묻는다
                           next((q for q in qs if q["type"] in ("과거관계", typ) and not q.get("사후검토")), None))
                    if old:
                        old["사후검토"] = pr
                    else:
                        trig.update(id=f"Q{len(qs) + 1}", trigger=False)
                        qs.append(trig)
                elif typ == "조건소명":  # 11/30 조건 '소명 회신 제출': 이미 묻는 질문의 회신이 곧 조건 → 질문 추가 없음
                    pass
                else:
                    old = next((q for q in qs if q["type"] == typ and q["agency"] == agency), None)
                    if old:
                        old["trigger"] = True
                    else:
                        trig["id"] = f"Q{len(qs) + 1}"
                        qs.append(trig)
                    for q in qs:  # 6월 사유가 들어오면 이 소명의 결정 항목은 6월 것만 (사후검토 질문은 참고 항목으로)
                        if q.get("사후검토") and q is not trig:
                            q["trigger"] = False
                ce = sorted(set(d.get("correction_events", [])) | set(correction_events or []))
                extra = {"correction_events": ce} if ce else {}
                self.s.update_work_detail(wid, questions=qs, types=sorted(set(d.get("types", [])) | {typ}),
                                          reason=d.get("reason", "") + f" / {reason}", **extra)
                self.s.audit(Actor.시스템, "시스템", "합본 소명에 질문 추가", "작업", wid, None, typ, "G39",
                             f"{agency} {typ}: {reason}")
                return wid
        if carry is not None:
            questions = [dict(q) for q in carry] + [trig]
        elif typ == "사후추가확인" or only:
            questions = [trig]  # 영업임원 추가 확인·다시 요청: 이미 물은 그룹 질문은 다시 묻지 않는다
        else:
            questions = []
            if gid:
                questions.append(self._question("관계", agency, rebate_ids, reason, members, [], False))
                if deps and typ != "입금계좌":
                    for payer in sorted({payer for _, payer in deps}):
                        questions.append(self._question("입금계좌", payer, rebate_ids, reason, members,
                                                        [x for x, p_ in deps if p_ == payer], False))
                if self._gaps_by_group().get(gid) and not pr:  # 사후검토 요청이면 결정 항목이 같은 내용을 묻는다
                    questions.append(self._question("과거관계", agency, rebate_ids, reason, members, [], False))
            pat_ = self._deposit_patterns()[0]
            for payer in sorted({p_ for _, p_ in (deps or [])} | ({agency} if typ == "입금계좌" else set())):
                if (pat_.get(payer) or {}).get("그룹") == "밖":  # 11/30 C21: 그룹 밖 계좌면 관계도 묻는다
                    questions.append(self._question("입금계좌관계", payer, rebate_ids, reason, pat_[payer]["계좌 주인"], [], False))
            if typ == "조건소명" and questions:  # 11/30 그룹 질문의 회신이 곧 조건 → 그 질문들을 결정 항목으로
                for q in questions:
                    q["trigger"] = True
            else:
                questions.append(trig)
        for i, q in enumerate(questions, 1):
            q["id"] = f"Q{i}"
        prev = json.loads(self.s.work(parent)["detail"]) if parent and carry is not None else {}
        detail = {"reason": reason, "type": typ, "agency": agency, "types": [typ], "questions": questions,
                  "members": members}
        if gid or prev.get("group"):
            detail["group"] = gid or prev["group"]
        if correction_events:
            detail["correction_events"] = correction_events
        title = f"{detail['group']} 그룹 합본 소명 요청 — {agency} {typ}" if detail.get("group") else f"{agency} {typ} 소명 요청"
        if pr:
            title = f"{detail.get('group') or agency} 1~5월 관계 확인 요청 ({pr} 사후검토)"
        if pr:  # 사후검토 관계 확인은 이미 지급된 1~5월 건이라 지급 회차와 무관 (G43)
            due = add_bdays(self.today, config.INQUIRY_DAYS)
        else:
            due = inquiry_due(self.today)[0]
            detail.update(run_info(due))
        return self.s.create_work(WorkKind.소명요청, title, config.TEAM_SALES_SUPPORT, lines,
                                  due_date=due, parent_work_id=parent,
                                  detail=detail, rule="R9·G39" if typ == "정보변경" else "R5·G39")

    def _open_ar(self, rebate_ids: list[str]) -> str:
        """채권관리팀 일괄 협의 1건 (J9) + 대리점별 상계 계산 (J5 대안 1)."""
        over = defaultdict(int)
        for ar_ in self.ds.receivables:
            if ar_.aging_days > config.OVERDUE_DAYS:
                over[ar_.agency_id] += ar_.outstanding
        by_agency = defaultdict(int)
        for rid in rebate_ids:
            c = self.s.claim(rid)
            by_agency[c["agency_id"]] += c["amount"]
        offset = {}
        for aid in sorted(by_agency):
            reb, od = by_agency[aid], over.get(aid, 0)
            offset[aid] = {"장려금": reb, "90일초과연체": od, "상계가능": min(reb, od), "상계후지급": max(0, reb - od)}
        lines = [(rid, self.s.claim(rid)["judged_run_id"]) for rid in sorted(rebate_ids)]
        period = sorted({self.s.claim(r)["period_ym"] for r in rebate_ids})
        return self.s.create_work(WorkKind.채권협의, f"{'·'.join(period)} 90일 초과 연체 대리점 채권 일괄 협의",
                                  config.TEAM_AR, lines, due_date=add_bdays(self.today, config.AR_DAYS),
                                  detail={"offset": offset, "reason": "R7 그룹에 90일 초과 미수채권"}, rule="R7")

    def _ensure_routing(self) -> None:
        """승인이 필요한데 승인 작업이 없는 건을 모아 승인 작업을 만든다 (작업 미생성 방지).

        묶는 단위: 영업임원 건은 관련자 그룹 × 귀속월, 영업지원팀 건은 정상(표시 없음) / 예외로 나눈다.
        소명 중인 건은 소명이 끝난 뒤 올린다(P5 ②).
        """
        buckets = defaultdict(list)
        legacy = set()  # 12/07 예전 규칙(90일 초과도 예외 묶음)이라면 만들었을 묶음 — 결재 번호를 예전과 같게 두려고만 씀
        for c in self.s.q("SELECT * FROM claim ORDER BY rebate_id"):
            st = ClaimStatus(c["status"])
            if st in CLOSED_CLAIM or st == ClaimStatus.접수:
                continue
            kinds = {WorkKind(o["kind"]) for o in self.s.open_works_of_claim(c["rebate_id"])}
            if kinds & {WorkKind.승인, WorkKind.소명요청, WorkKind.조건이행, WorkKind.에스컬레이션}:
                continue
            if self._valid_approval(c["rebate_id"]):  # 상태로 거르지 않는다: 지급예정·지급실패도 승인이 무효가 되면 재결재
                continue
            e = self.s.claim_eval(c["rebate_id"])
            need = e["required_approver"]
            # 12/07 B+: '90일 초과 연체'(R7 표시)만 있는 건은 예외 결재로 보내지 않는다. 연체는 지급 단계의 30일 보류로 처리하고
            # 결재 목록에는 '보류 예정' 표시만 붙는다. 연체 표시는 AI 브리핑의 신호(다른 신호와 겹칠 때 근거)로 남긴다.
            flags = set(e["flags"].split(", ")) - {""}
            sup = need == config.TEAM_SALES_SUPPORT
            normal = not (flags - {engine.FLAG_AR})
            key = (c["period_ym"], 0 if sup and normal else 1 if sup else 2, e["group_id"] or "", need)
            buckets[key].append(c)
            legacy.add((c["period_ym"], 0 if sup and not flags else 1 if sup else 2, e["group_id"] or "", need))

        def open_of(key):
            b_ = "|".join(map(str, key))
            return next((w for w in self.s.open_works() if w["kind"] == WorkKind.승인 and w["decision"] is None
                         and json.loads(w["detail"]).get("묶음") == b_), None)

        # 번호 유지(12/07 사용자 결정): 예전 규칙이면 새로 만들었을 묶음이 이제 비었고, 같은 귀속월에 그 자리를 대신하는 새 묶음도
        # 없으면 그 번호를 건너뛴다(예: 6월 예외 묶음 AP-0002 빈 번호, G-01은 AP-0003 그대로). 번호는 화면에서 쓰지 않는다.
        made_new = {k for k in buckets if open_of(k) is None}
        made_old = {k for k in legacy if open_of(k) is None}
        extra = defaultdict(int)
        for k in made_new - made_old:
            extra[k[0]] += 1
        for key in sorted(set(buckets) | made_old):
            if key not in buckets:
                if extra[key[0]]:
                    extra[key[0]] -= 1
                else:
                    self.s.skip_id("AP")
                continue
            period, order, gid, need = key
            claims = buckets[key]
            bucket = f"{period}|{order}|{gid}|{need}"
            open_same = open_of(key)
            if open_same:
                # 보완(G8 C안): 아직 결정 전인 같은 묶음 결재가 있으면 새 작업 대신 그 결재에 다시 넣는다.
                # 영업임원 결재가 한 번 더 생기지 않고, 지급 회차를 놓칠 위험을 줄인다.
                wid = open_same["work_id"]
                for c in claims:
                    self.s.add_line(wid, c["rebate_id"], c["judged_run_id"],
                                    self.reapprove_reason.get(c["rebate_id"], "같은 묶음 결재에 추가"))
                self._attach_disallowed(wid, [c["rebate_id"] for c in claims])
                active = self.s.active_lines(wid)
                self.s.update_work_detail(wid, 건수=len(active),
                                          합계=sum(self.s.claim(l["rebate_id"])["amount"] for l in active))
                evals = [dict(self.s.claim_eval(l["rebate_id"])) | {"amount": self.s.claim(l["rebate_id"])["amount"]}
                         for l in active]
                self._ai(wid, "승인", self._approval_facts(open_same["title"], evals))
                continue
            again = any(self.s.one("SELECT 1 FROM work_claim l JOIN work_item w ON w.work_id=l.work_id "
                                   "WHERE l.rebate_id=? AND w.kind=?", (c["rebate_id"], str(WorkKind.승인)))
                        for c in claims)
            word = "재승인" if again else "승인"
            title = {0: f"{period} 정상 일괄 {word}", 1: f"{period} 영업지원팀 예외 {word}",
                     2: f"{gid} {period} 영업임원 {word}"}[order]
            total = sum(c["amount"] for c in claims)
            detail = {"건수": len(claims), "합계": total, "묶음": bucket, "결재자": need}
            reasons = {c["rebate_id"]: self.reapprove_reason[c["rebate_id"]] for c in claims
                       if c["rebate_id"] in self.reapprove_reason}
            if reasons:
                detail["재승인 사유"] = reasons
            conf = [self.confirmed.get(c["rebate_id"]) for c in claims]
            if need == config.TEAM_SALES_EXEC and all(conf):
                # 11/30 소명 인정으로 돌아온 재승인: 같은 영업지원팀이 소명으로 이미 검토 → 상신 대신 그 인정을 상신 의견으로
                iqs_ = sorted({x["소명"] for x in conf})
                detail.update({"단계": "승인", "상신자": config.TEAM_SALES_SUPPORT, "상신일": self.today.isoformat(),
                               "상신": {"의견": "소명 인정", "판단": f"영업지원팀 검토: {', '.join(iqs_)} 소명 인정"
                                        + (f" · {conf[0]['사유']}" if conf[0]["사유"] else ""), "소명 인정": iqs_},
                               "소명 확인": conf[0]["확인"]})
                assignee, due = need, add_bdays(self.today, config.APPROVAL_DAYS)
            elif need == config.TEAM_SALES_EXEC:
                # C12: 원본 "영업지원팀 승인 프로세스 경유" → 영업지원팀이 먼저 검토·상신, 승인은 영업임원
                detail["단계"] = "상신"
                assignee, due = config.TEAM_SALES_SUPPORT, add_bdays(self.today, config.SUBMIT_DAYS)
            else:
                assignee, due = need, add_bdays(self.today, config.APPROVAL_DAYS)
            wid = self.s.create_work(WorkKind.승인, f"{title} ({len(claims)}건)", assignee,
                                     [(c["rebate_id"], c["judged_run_id"]) for c in claims],
                                     due_date=due, detail=detail, rule="R4·C12" if need == config.TEAM_SALES_EXEC else "R4")
            self._attach_disallowed(wid, [c["rebate_id"] for c in claims])
            if detail.get("소명 확인") is not None:
                self.s.audit(Actor.시스템, "시스템", "상신 갈음(소명 인정)", "작업", wid, None, need, "C12·P4",
                             detail["상신"]["판단"][:150])
            evals = [dict(self.s.claim_eval(c["rebate_id"])) | {"amount": c["amount"]} for c in claims]
            self._ai(wid, "승인", self._approval_facts(title, evals))

    # ------------------------------------------------------------ C4 권한 미달 지급 사후검토 (AI위임방안 §4.12, G36~G38)
    def _open_post_reviews(self) -> None:
        """이미 지급된 건 중 현재 판정상 권한 미달(그룹 합산 초과인데 영업지원팀 전결)인 건을 원인 × 그룹으로 묶는다(G37).
        담당은 영업지원팀(상신), 결정은 관계 확인 회신 뒤 영업임원(G36). 영업지원팀은 1~5월 전결 부서라 이해충돌 표시를 붙인다."""
        have = {l["rebate_id"] for w in self.s.q("SELECT * FROM work_item WHERE kind=?", (str(WorkKind.사후검토),))
                if json.loads(w["detail"]).get("type") == "권한미달" for l in self.s.active_lines(w["work_id"])}
        buckets = defaultdict(list)
        for r in self.s.q("SELECT c.rebate_id, c.judged_run_id, c.agency_id, c.amount, e.group_id, e.group_members "
                          "FROM claim c JOIN claim_eval e ON e.rebate_id=c.rebate_id AND e.run_id=c.last_run_id "
                          "WHERE e.authority_gap=1 AND c.status=? ORDER BY c.rebate_id", (str(ClaimStatus.지급완료),)):
            if r["rebate_id"] not in have:
                buckets[("관련자 합산 누락" if r["group_id"] else "기타", r["group_id"] or r["agency_id"])].append(r)
        for (cause, key), rows in sorted(buckets.items()):
            gid = rows[0]["group_id"]
            members = rows[0]["group_members"].split(", ") if gid else [rows[0]["agency_id"]]
            n, total = len(rows), sum(r["amount"] for r in rows)
            periods = sorted({self.s.claim(r["rebate_id"])["period_ym"] for r in rows})
            span = f"{int(periods[0][5:])}~{int(periods[-1][5:])}월"
            checks = [f"{key} {span} {n}건 {total:,}원이 영업지원팀 전결로 지급됨 (현재 마스터 기준 영업임원 승인 대상)",
                      "승인 당시 마스터 이력이 없어 그때도 관련자였는지는 확인할 수 없음 (D1)",
                      "승인 요청에 그룹 합산액이 있었는지 원본에 기록 없음 (D3)"]
            detail = {"type": "권한미달", "원인": cause, "group": gid, "members": members, "건수": n, "합계": total,
                      "기간": span, "단계": "상신",
                      "reason": f"{cause}: {key} {span} {n}건 {total:,}원 영업지원팀 전결 (현재 기준 영업임원 승인 대상)",
                      "위험 조건": [config.POST_CONFLICT],
                      "이해충돌": "영업지원팀은 이 건들을 1~5월에 직접 전결한 부서입니다. 결정은 영업임원만 합니다.",
                      "사실 확인": [{"id": f"F{i}", "text": t} for i, t in enumerate(checks, 1)]}
            wid = self.s.create_work(WorkKind.사후검토, f"{key} {span} 권한 미달 지급 사후검토 ({n}건)",
                                     config.TEAM_SALES_SUPPORT, [(r["rebate_id"], r["judged_run_id"]) for r in rows],
                                     due_date=add_bdays(self.today, config.SUBMIT_DAYS), detail=detail, rule="C4·G37")
            self._ai(wid, "사후검토", self._post_review_facts(wid))

    def _post_decide(self, w, p: dict, decision: Decision, by: str, note: Optional[str]) -> None:
        """사후검토 결정 (G36): 영업지원팀 상신(직접 판단 필수 + 관계 확인 필수) → 회신 → 영업임원 3갈래."""
        wid, d = w["work_id"], json.loads(w["detail"])
        ai_row = self.s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
        if decision == Decision.상신:
            if len((note or "").strip()) < config.RISK_NOTE_MIN:
                raise WorkflowError(f"{wid}: {config.POST_CONFLICT} — 당시 경위를 {config.RISK_NOTE_MIN}자 이상 적어야 합니다 (G36)")
            # 11/30 상신 = 판단이 아니라 당시 사실 진술 (승인 요청서의 그룹 합산액·관계 인지). 예전 입력은 '기록 없음'
            stmt = {"합산액 기재": (p.get("stmt_sum") or "").strip() or "기록 없음",
                    "관계 인지": (p.get("stmt_known") or "").strip() or "기록 없음"}
            if stmt["합산액 기재"] not in config.POST_STMT_SUM + ("기록 없음",) \
                    or stmt["관계 인지"] not in config.POST_STMT_KNOWN + ("기록 없음",):
                raise WorkflowError(f"{wid}: 진술 값이 틀립니다 (합산액 기재: {'/'.join(config.POST_STMT_SUM)}, "
                                    f"관계 인지: {'/'.join(config.POST_STMT_KNOWN)})")
            self.s.update_work_detail(wid, 단계="회신 대기", 상신자=by, 상신일=self.today.isoformat(), 상신의견=note,
                                      상신진술=stmt,
                                      상신={"의견": None, "판단": note, "진술": stmt, "AI 원본": ai_row["ai_id"] if ai_row else None,
                                           "위험 조건": d.get("위험 조건", []), "이해충돌": True})
            self.s.audit(Actor.사람, by, "결정: 상신", "작업", wid, None, Decision.상신.value, "C4·G36",
                         f"{config.POST_CONFLICT} · 당시 진술: 합산액 기재 {stmt['합산액 기재']} · 관계 인지 {stmt['관계 인지']}"
                         f" · 경위: {note[:110]}")
            self.s.reassign(wid, config.TEAM_SALES_EXEC, Actor.사람, by, "C4·G36", "영업지원팀 상신 → 관계 확인 회신 뒤 영업임원 결정")
            known = self._known_past_relation(wid, d)
            if known:  # 11/30 같은 그룹의 인정된 소명에 1~5월 관계 답이 이미 있으면 다시 묻지 않는다
                self.s.update_work_detail(wid, **{"관계 확인 근거": known, "단계": "결정"})
                self.s.set_due(wid, add_bdays(self.today, config.EXEC_APPROVAL_DAYS), "기존 소명 회신으로 관계 확인 → 영업임원 결정 기한")
                self.s.audit(Actor.시스템, "시스템", "관계 확인 갈음(인정된 소명 회신)", "작업", wid, None,
                             ", ".join(f"{k['work_id']} {k['id']}" for k in known), "G38",
                             "같은 그룹 소명에서 이미 인정된 1~5월 관계 회신을 연결 · 다시 묻지 않음")
                self._ai(wid, "사후검토", self._post_review_facts(wid))
                return
            self._request_relation(wid, "사후관계확인")
            return
        need = [f["id"] for f in d.get("사실 확인", [])]
        got = {x.strip() for x in (p.get("checked") or "").split(";") if x.strip()}
        if got - set(need):
            raise WorkflowError(f"{wid}: 없는 사실 확인 항목 {', '.join(sorted(got - set(need)))}")
        missing = [x for x in need if x not in got]
        if missing:
            raise WorkflowError(f"{wid}: 결정 전에 핵심 사실 확인이 필요합니다(미확인 {', '.join(missing)}) (C4)")
        rec = json.loads(ai_row["raw_json"])["recommendation"] if ai_row else None
        same = rec is None or rec.replace(" ", "") == decision.value.replace(" ", "")
        if not same and not note:
            raise WorkflowError(f"{wid}: AI 권고({rec})와 다른 결정({decision})에는 사유가 필요합니다 (C4)")
        self.s.audit(Actor.사람, by, "사후검토 결정 기록", "작업", wid, None, "AI 권고와 같음" if same else "AI 권고와 다름", "C4",
                     f"사실 확인 {len(need)}개 · AI 권고 {rec or '-'} → 결정 {decision}" + (f" · 보고서 원본 {ai_row['ai_id']}" if ai_row else ""))
        if decision == Decision.추가확인요청:  # M8: 보류로 끝나지 않고 다시 묻고 기한을 건다
            self.s.audit(Actor.사람, by, f"결정: {decision}", "작업", wid, None, decision.value, "C4·M8", note or "")
            self.s.update_work_detail(wid, 단계="회신 대기",
                                      추가확인=d.get("추가확인", []) + [{"date": self.today.isoformat(), "note": note}])
            self._request_relation(wid, "사후추가확인")
            return
        self.s.record_decision(wid, decision.value, by, None, note, {})
        self._close_post_inquiries(wid, d, decision, by)
        if decision == Decision.회수협의:
            lines = [(l["rebate_id"], l["run_id"]) for l in self.s.active_lines(wid)]
            self.s.create_work(WorkKind.사후검토, f"{d.get('group') or ''} {d.get('기간', '')} 지급분 회수 협의 ({len(lines)}건)".strip(),
                               config.TEAM_SALES_SUPPORT, lines, due_date=add_bdays(self.today, config.AR_DAYS),
                               parent_work_id=wid, rule="C4",
                               detail={"type": "회수협의", "group": d.get("group"), "합계": d.get("합계"),
                                       "reason": f"{wid} 영업임원 결정: 회수 협의 — {note}",
                                       "안내": "회수 방법(다음 장려금 차감, 반환 요청 등)과 금액은 원본에 없어 사람이 정합니다(교육용 가정). "
                                               "결과를 사유에 적습니다."})

    def _known_past_relation(self, wid: str, d: dict) -> list[dict]:
        """11/30 같은 그룹 구성원의 인정된 소명에서 이미 답한 1~5월 관계 질문 (과거관계·사후관계확인·사후추가확인)."""
        members = set(d.get("members", []))
        out = []
        for iw in self.s.q("SELECT * FROM work_item WHERE kind=? AND decision=? ORDER BY work_id",
                           (str(WorkKind.소명요청), Decision.인정.value)):
            for q in json.loads(iw["detail"]).get("questions", []):
                if q["type"] in ("과거관계", "사후관계확인", "사후추가확인") and q["status"] == "답함" and q.get("agency") in members:
                    out.append({"work_id": iw["work_id"], "id": q["id"], "type": q["type"], "text": q["text"],
                                "status": "답함", "answer": q.get("answer", ""), "files": list(q.get("files", []))})
        return out

    def _close_post_inquiries(self, wid: str, d: dict, decision: Decision, by: str) -> None:
        """11/30 B안: 영업임원의 사후검토 결정이 1~5월 관계 회신 판단을 겸한다. 사후검토 질문만 있는 소명은 함께 닫고,
        6월 질문이 섞인 합본 소명은 사후검토 질문에 판단만 적고 6월 부분은 영업지원팀이 그대로 결정한다."""
        if decision not in (Decision.사후승인, Decision.회수협의):
            return
        for iq in d.get("관계 확인", []):
            iw = self.s.work(iq)
            if WorkStatus(iw["status"]) not in OPEN_WORK:
                continue
            idd = json.loads(iw["detail"])
            for q in idd.get("questions", []):
                if q.get("사후검토") == wid:
                    q["판단"] = f"영업임원 {decision.value} ({wid})"
            self.s.update_work_detail(iq, questions=idd["questions"], **{"사후검토 판단": f"{wid} {decision.value}"})
            if post_only(idd):
                self.s.record_decision(iq, Decision.인정.value, by, None, f"{wid} 사후검토 결정({decision.value})으로 회신 판단", {})
            else:
                self.s.audit(Actor.사람, by, "사후검토 질문 판단(합본 소명)", "작업", iq, None, decision.value, "C4·G36",
                             f"{wid} 결정으로 1~5월 질문 판단 · 6월 질문은 영업지원팀이 결정")

    def _rehome_post_questions(self, iq: str) -> None:
        """소명이 닫혔는데 사후검토 질문이 미답이면(6월 결정으로 먼저 닫힘) 그 사후검토만 관계 확인을 다시 요청한다.
        그대로 두면 사후검토가 '회신 대기'에서 영구히 멈춘다 (PR #3 리뷰 11/22)."""
        qs = self.s.detail(iq).get("questions", [])
        for pr in sorted({q["사후검토"] for q in qs if q.get("사후검토") and q["status"] != "답함"}):
            w = self.s.work(pr)
            if WorkStatus(w["status"]) not in OPEN_WORK or json.loads(w["detail"]).get("단계") != "회신 대기":
                continue
            self.s.audit(Actor.시스템, "시스템", "사후검토 질문 미답으로 소명 종료", "작업", pr, None, iq, "G38",
                         f"{iq}가 닫혔지만 1~5월 관계 질문이 미답 → 관계 확인 다시 요청")
            more = any(q["type"] == "사후추가확인" and q["status"] != "답함" for q in qs if q.get("사후검토") == pr)
            self._request_relation(pr, "사후추가확인" if more else "사후관계확인", only=True)

    def _request_relation(self, pr: str, typ: str, only: bool = False) -> None:
        """관계 확인 요청 (G38): 열려 있는 그룹 소명이 있으면 같은 회신으로 묻고, 없으면 새로 보낸다.
        only: 새로 보낼 때 사후검토 질문만 (그룹 질문은 이미 물었음)."""
        d = self.s.detail(pr)
        rids = [l["rebate_id"] for l in self.s.active_lines(pr)]
        agency = (d.get("members") or [self.s.claim(rids[0])["agency_id"]])[0]
        iq = self._open_inquiry(agency, typ, rids, f"{pr} 사후검토 관계 확인", parent=pr, pr=pr, only=only)
        links = list(dict.fromkeys(d.get("관계 확인", []) + [iq]))
        self.s.update_work_detail(pr, **{"관계 확인": links})
        self.s.set_due(pr, add_bdays(self.today, config.INQUIRY_DAYS + config.EXEC_APPROVAL_DAYS),
                       "관계 확인 회신 + 영업임원 결정 기한")
        if WorkStatus(self.s.work(pr)["status"]) == WorkStatus.기한경과:
            self.s.set_work_status(pr, WorkStatus.열림, Actor.시스템, "시스템", "C4", "관계 확인 요청으로 새 기한")
        self.s.audit(Actor.시스템, "시스템", "사후검토 관계 확인 요청", "작업", pr, None, iq, "G38",
                     f"{iq}에 1~5월 관계 질문 ({typ}) — 6월 소명과 같은 회신, 결정은 따로")
        # 이미 답한 같은 질문에 표시만 한 경우(예: 회신 뒤 기한 연장으로 다시 열린 소명) 회신을 기다리지 않고 바로 넘긴다 (무작위 시험 11/22)
        self._advance_post_reviews(iq)

    def _advance_post_reviews(self, iq: str) -> None:
        """회신에 사후검토 질문의 답이 모두 오면 그 사후검토를 영업임원 결정 단계로 넘기고 AI 보고서를 다시 만든다."""
        qs = self.s.detail(iq).get("questions", [])
        open_qs = [q for o in self.s.open_works() if o["kind"] == WorkKind.소명요청
                   for q in json.loads(o["detail"]).get("questions", [])]
        for pr in sorted({q["사후검토"] for q in qs if q.get("사후검토")}):
            w = self.s.work(pr)
            if WorkStatus(w["status"]) not in OPEN_WORK or json.loads(w["detail"]).get("단계") != "회신 대기":
                continue
            # 이 소명뿐 아니라 열린 다른 소명의 질문도: 앞 소명에 다시 회신해도 추가 확인을 건너뛰지 못하게
            if not all(q["status"] == "답함" for q in qs + open_qs if q.get("사후검토") == pr):
                continue
            self.s.update_work_detail(pr, 단계="결정")
            self.s.set_due(pr, add_bdays(self.today, config.EXEC_APPROVAL_DAYS), "관계 확인 회신 → 영업임원 결정 기한")
            if WorkStatus(w["status"]) == WorkStatus.기한경과:
                self.s.set_work_status(pr, WorkStatus.열림, Actor.시스템, "시스템", "C4", "회신으로 새 기한")
            self.s.audit(Actor.시스템, "시스템", "관계 확인 회신 → 영업임원 결정", "작업", pr, None, "결정", "G38", f"{iq} 회신")
            self._ai(pr, "사후검토", self._post_review_facts(pr))

    def _refresh_post_reviews(self) -> None:
        """11/30 결정 전 사후검토: 다른 업무 처리로 정보(소명 인정·정보 변경·부서 신호)가 바뀌었으면 AI 보고서를 다시 만든다.
        이전 보고서는 지우지 않는다(원본 보존)."""
        for w in self.s.open_works():
            if w["kind"] != WorkKind.사후검토 or w["decision"] is not None or json.loads(w["detail"]).get("type") != "권한미달":
                continue
            r = self.s.one("SELECT facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (w["work_id"],))
            now = json.loads(json.dumps(self._post_review_facts(w["work_id"]), ensure_ascii=False, sort_keys=True, default=str))
            if r is None or json.loads(r["facts_json"]) != now:
                self._ai(w["work_id"], "사후검토", now)

    def _post_review_facts(self, wid: str) -> dict:
        """AI 사후검토 보고서에 줄 사실 (§4.12 '코드가 준비하는 사실'). 숫자는 모두 시스템 값."""
        d = self.s.detail(wid)
        claims = []
        for l in self.s.active_lines(wid):
            c = self.s.claim(l["rebate_id"])
            claims.append({"rebate_id": c["rebate_id"], "agency_id": c["agency_id"], "period": c["period_ym"],
                           "amount": c["amount"], "approver": c["orig_approver"] or "-", "payment_date": c["payment_date"]})
        monthly = defaultdict(int)
        for c in claims:
            monthly[c["period"]] += c["amount"]
        last = max(monthly) if monthly else None
        approvers = defaultdict(int)
        for r in self.s.q("SELECT orig_approver FROM claim WHERE orig_status=? AND period_ym<=?", (engine.STATUS_APPROVED, last)):
            approvers[r["orig_approver"] or "-"] += 1
        approvers.setdefault(config.TEAM_SALES_EXEC, 0)
        relation = {}
        for w in self.s.q("SELECT * FROM work_item WHERE kind=? ORDER BY work_id", (str(WorkKind.소명요청),)):
            for q in json.loads(w["detail"]).get("questions", []):
                if q.get("사후검토") == wid:
                    relation[(q["type"], q["text"])] = {
                        "work_id": w["work_id"], "id": q["id"], "text": q["text"], "status": q["status"],
                        "answer": q["answer"], "files": [attachments.display(f) for f in q["files"]],
                        "uploaded": sum(attachments.is_ref(f) for f in q["files"])}
        for k in d.get("관계 확인 근거", []):  # 11/30 다시 묻지 않고 연결한 인정된 소명의 1~5월 관계 회신
            relation.setdefault((k["type"], k["text"]), {
                "work_id": k["work_id"], "id": k["id"], "text": k["text"], "status": "답함", "answer": k["answer"],
                "files": [attachments.display(f) for f in k["files"]], "uploaded": sum(attachments.is_ref(f) for f in k["files"]),
                "연결": "인정된 소명 회신"})
        relation = list(relation.values())
        answered = bool(relation) and all(q["status"] == "답함" for q in relation)
        # 11/30 다른 업무에서 새로 확인된 정보(인정된 소명의 질문·회신)와 부서 신호도 재료로 — 바뀌면 보고서를 다시 만든다
        members = set(d.get("members", []))
        known = []
        for iw in self.s.q("SELECT * FROM work_item WHERE kind=? AND decision=? ORDER BY work_id",
                           (str(WorkKind.소명요청), Decision.인정.value)):
            for q in json.loads(iw["detail"]).get("questions", []):
                if q.get("사후검토") == wid or q["status"] != "답함" or q.get("agency") not in members:
                    continue
                item = {"work_id": iw["work_id"], "type": q["type"], "text": q["text"],
                        "answer": (q.get("answer") or "")[:160], "decided": iw["decided_at"]}
                if not any(k["work_id"] == item["work_id"] and k["type"] == item["type"] and k["answer"] == item["answer"]
                           for k in known):  # 같은 회신이 여러 질문에 붙은 것은 한 번만
                    known.append(item)
        dept = self._dept_lines()
        signals_ = sorted({x for m in members for x in dept.get(m, [])})
        limits = ["승인 당시 마스터 이력 없음(D1): 1~5월 건은 현재 마스터 기준으로 다시 본 결과",
                  "승인 요청에 그룹 합산액이 있었는지 모름(D3)",
                  "사후 처리 절차·회수 방법이 원본에 없음(교육용 가정)"]
        if any(q["uploaded"] for q in relation):
            limits.append("관계 확인 증빙 파일의 내용 대조는 소명 작업의 AI 검토에서 함(이 보고서는 회신 글과 증빙 유무만 봄)")
        return {"post_review": True, "group_id": d.get("group"), "members": d.get("members", []), "cause": d.get("원인"),
                "count": len(claims), "total": sum(c["amount"] for c in claims), "claims": claims,
                "monthly": [{"period": p_, "sum": v, "ratio": round(v / engine.THRESHOLD_KRW, 1)} for p_, v in sorted(monthly.items())],
                "threshold": engine.THRESHOLD_KRW, "approvers_to_date": dict(approvers),
                "submitter": config.TEAM_SALES_SUPPORT, "conflict": config.POST_CONFLICT,
                "submit_note": (d.get("상신") or {}).get("판단", ""), "relation": relation,
                "statement": d.get("상신진술"),
                "extra_requests": d.get("추가확인", []), "past_gap_count": len(claims), "limits": limits,
                "다른 업무에서 확인된 정보": known, "부서 신호": signals_,
                "floor": None if answered else "추가 확인 요청"}

    def _paid_status(self, rid: str, works) -> ClaimStatus:
        """지급된 건의 상태: 사후검토 진행·결과를 보여 준다 (C4)."""
        open_pr = [w for w in works if w["kind"] == WorkKind.사후검토]
        if any(json.loads(w["detail"]).get("type") == "회수협의" for w in open_pr):
            return ClaimStatus.회수협의중
        if open_pr:
            return ClaimStatus.사후검토필요
        # 재판정 '확인' 같은 다른 사후검토가 나중에 닫혀도 결과를 덮지 않게, 권한 미달 결정·회수 협의만 본다 (PR #3 리뷰 11/22)
        done = self.s.q("SELECT w.* FROM work_item w JOIN work_claim l ON l.work_id=w.work_id WHERE l.rebate_id=? "
                        "AND w.kind=? AND w.status=? ORDER BY w.work_id", (rid, str(WorkKind.사후검토), str(WorkStatus.완료)))
        types = [(json.loads(w["detail"]).get("type"), w["decision"]) for w in done]
        if any(t == "회수협의" for t, _ in types):
            return ClaimStatus.회수협의완료
        if any(t == "권한미달" and dec == Decision.사후승인.value for t, dec in types):
            return ClaimStatus.사후승인완료
        return ClaimStatus.지급완료

    def _attach_disallowed(self, wid: str, rids: list[str]) -> None:
        """G40: 소명 불인정 결과·사유를 돌아간 결재에 붙인다(결재권자가 보고 다시 정함)."""
        info = {r: self.disallowed[r] for r in rids if r in self.disallowed}
        if not info:
            return
        self.s.update_work_detail(wid, 불인정=self.s.detail(wid).get("불인정", {}) | info)
        self.s.audit(Actor.시스템, "시스템", "소명 불인정 건 결재 복귀", "작업", wid, None, ", ".join(sorted(info)), "G40",
                     " / ".join(f"{r} {v['소명']} 불인정: {v['사유']}" for r, v in sorted(info.items()))[:200])

    def _gaps_by_group(self) -> dict[str, tuple[int, int]]:
        out = {}
        for r in self.s.q("SELECT e.group_id, COUNT(*) n, SUM(c.amount) amt FROM claim_eval e JOIN claim c "
                          "ON c.rebate_id=e.rebate_id AND c.last_run_id=e.run_id WHERE e.authority_gap=1 "
                          "AND e.group_id IS NOT NULL GROUP BY e.group_id"):
            out[r["group_id"]] = (r["n"], r["amt"])
        return out

    # ------------------------------------------------------------ C19 그룹 결재 검사 (AI위임방안 §4.11, G32·G34)
    def _check_c19(self, w, p: dict, decision: Decision, note: Optional[str], condition: Optional[str]) -> None:
        """상신 의견(G32), 영업임원 사실 확인, 규칙 추천과 다른 결정의 사유, 조건 목록(G34). 화면이 아니라 처리기에서 막는다."""
        wid, d = w["work_id"], json.loads(w["detail"])
        self.pending_opinion, self.pending_c19 = None, None
        ai_row = self.s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (wid,))
        if "opinion" not in p and "checked" not in p and "form" not in p:  # form: 화면이 늘 보내는 표시(빈 칸은 저장 때 빠지므로)
            # 규칙 도입(11/21 C19) 전에 기록된 사건: 사건은 고칠 수 없으므로 그때 규칙대로 다시 적용하고 표시만 남긴다.
            # 새 사건(화면·터미널)은 두 칸을 항상 보내므로 아래 검사를 받는다.
            self.pending_opinion = "기록 없음(C19 도입 전)"
            self.s.audit(Actor.시스템, "시스템", "C19 도입 전 기록", "작업", wid, None, None, "C19",
                         f"{decision} 사건에 상신 의견·사실 확인 칸이 없어 당시 규칙으로 적용")
            return
        if decision == Decision.상신:
            # 11/22: 동의/수정/반대 의견은 받지 않는다.
            # 11/23 (사용자 결정): 위험 조건 건의 직접 판단 30자 필수(G32)를 없앴다. 의견은 선택이고, 위험 조건은
            # 상신 기록(audit)과 영업임원 화면에 그대로 남는다. 사후검토 상신의 직접 판단(G36 이해충돌 보완책)은 유지.
            self.pending_opinion = None
            return
        if decision == Decision.조건부승인:
            self._check_conditions(wid, condition or "")
        if d.get("단계") != "승인":  # 영업임원 단계(상신 뒤)만 아래 검사
            return
        need = [f["id"] for f in d.get("사실 확인", [])]
        got = {x.strip() for x in (p.get("checked") or "").split(";") if x.strip()}
        unknown = got - set(need)
        if unknown:
            raise WorkflowError(f"{wid}: 없는 사실 확인 항목 {', '.join(sorted(unknown))}")
        missing = [x for x in need if x not in got]
        if missing:
            raise WorkflowError(f"{wid}: 결정 전에 핵심 사실 확인이 필요합니다(미확인 {', '.join(missing)}) (C19)")
        rec = json.loads(ai_row["raw_json"])["recommendation"] if ai_row else None
        same = rec is None or rec.replace(" ", "") == decision.value.replace(" ", "")
        if not same and not note:
            raise WorkflowError(f"{wid}: 규칙 추천({rec})와 다른 결정({decision})에는 사유가 필요합니다 (C19)")
        self.pending_c19 = {"일치": "규칙 추천과 같음" if same else "규칙 추천과 다름",
                            "내용": f"사실 확인 {len(need)}개 · 규칙 추천 {rec or '-'} → 결정 {decision}"
                                    + (f" · 브리핑 원본 {ai_row['ai_id']}" if ai_row else "")}

    def _check_conditions(self, wid: str, condition: str) -> None:
        """G34: 조건은 목록에서 고르고, 기타는 충족 기준을 함께 적는다. 시스템이 이미 막는 조건은 받지 않는다."""
        items = [x.strip() for x in condition.split(";") if x.strip()]
        for it in items:
            for word, why in config.CONDITION_BLOCKED.items():
                if word in it:
                    raise WorkflowError(f"{wid}: 조건 '{it}' — {why} (G34)")
            if it in config.CONDITION_OPTIONS:
                continue
            if it.startswith("기타:") and "충족 기준:" in it and it.split("충족 기준:", 1)[1].strip():
                continue
            raise WorkflowError(f"{wid}: 조건 '{it}'은 목록({' / '.join(config.CONDITION_OPTIONS)})에서 고르거나 "
                                f"'기타: 내용 / 충족 기준: 기준' 형식으로 적어야 합니다 (G34)")

    def _refresh_briefs(self) -> None:
        """§4.11 최신 확인: 결정 전 결재의 대상 건이 브리핑을 만들 때와 달라졌으면(정정·보류로 빠짐 등) 다시 만든다.
        이전 브리핑은 지우지 않고 남는다(원본 보존)."""
        for w in self.s.open_works():
            if w["kind"] != WorkKind.승인 or w["decision"] is not None:
                continue
            r = self.s.one("SELECT facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (w["work_id"],))
            active = self.s.active_lines(w["work_id"])
            now = sorted(l["rebate_id"] for l in active)
            claims_before = json.loads(r["facts_json"]).get("claims", []) if r else []
            before = sorted(c["rebate_id"] for c in claims_before) if r else None
            if active and now == before:
                # 대상 건은 그대로여도 이력표(마스터 변경 등)가 바뀌었으면 확인할 점만 다시 찾는다(B 사례가 나중에 들어올 때)
                pt = self.s.one("SELECT facts_json FROM ai_finding WHERE work_id=? ORDER BY finding_id DESC LIMIT 1",
                                (w["work_id"],))
                hist = json.loads(json.dumps(self._points_hist(w["work_id"], claims_before), ensure_ascii=False,
                                             sort_keys=True, default=str))
                if pt is None or json.loads(pt["facts_json"]) != hist:
                    self._points(w["work_id"], {"claims": claims_before})
                continue
            if not active:
                continue
            evals = [dict(self.s.claim_eval(rid)) | {"amount": self.s.claim(rid)["amount"]} for rid in now]
            self._ai(w["work_id"], "승인", self._approval_facts(w["title"], evals))
        self._refresh_post_reviews()
        self._refresh_signals()
        self._refresh_arcards()

    # ------------------------------------------------------------ 채권 카드 (11/27, G48·G49)
    def _ar_units(self, wid: str) -> dict[str, list[str]]:
        """채권 검토 업무의 판단 단위: 관련자 그룹은 그룹, 나머지는 대리점. {단위: [대리점]}"""
        units = defaultdict(set)
        for l in self.s.active_lines(wid):
            aid = self.s.claim(l["rebate_id"])["agency_id"]
            units[self.s.claim_eval(l["rebate_id"])["group_id"] or aid].add(aid)
        return {k: sorted(v) for k, v in sorted(units.items())}

    def _ar_cards(self, wid: str) -> list[dict]:
        offset = self.s.detail(wid)["offset"]
        pay, _ = target_run(self.today)
        levels = {}
        for row in self.s.q("SELECT s.result_json FROM ai_signal s JOIN (SELECT work_id, MAX(signal_id) m FROM ai_signal "
                            "GROUP BY work_id) x ON s.signal_id = x.m"):
            for u in json.loads(row["result_json"]):
                levels[u["unit"]] = u["level"]
        plans = []  # ⑤ 결정된 '채권관리팀 회수 계획 확인' 조건 이행의 회수 계획 (금액·날짜)
        for w in self.s.q("SELECT work_id, detail FROM work_item WHERE kind=? AND condition=? AND decision=?",
                          (str(WorkKind.조건이행), config.AR_PLAN_CHECK, str(Decision.이행))):
            rp = json.loads(w["detail"]).get("회수계획")
            if rp:
                plans.append(rp)
        d = self.s.detail(wid)
        checks = self._recon_checks_done()
        cards = []
        for key, aids in self._ar_units(wid).items():
            ph = ",".join("?" * len(aids))
            hist = [{"월": r["period_ym"], "장려금": r["amt"], "원본 상태": r["st"]} for r in self.s.q(
                f"SELECT period_ym, SUM(amount) amt, GROUP_CONCAT(DISTINCT orig_status) st FROM claim "
                f"WHERE agency_id IN ({ph}) GROUP BY period_ym ORDER BY period_ym", aids)]
            hold = None
            if d.get("단계") in ("확인 대기", "재검토") and key in d.get("보류", {}):  # ⑧ 보류 정리
                hold = dict(d["보류"][key], 보류일=self.s.work(wid)["created_at"], **{"확인 결과": d.get("확인 결과")})
            cards.append(arcard.card(key, aids, sum(offset[a]["장려금"] for a in aids if a in offset),
                                     sum(offset[a]["상계가능"] for a in aids if a in offset), self.ds.receivables,
                                     self.deposits, pay, hist, levels.get(key),
                                     plans=[pl for pl in plans if set(pl["대리점"]) & set(aids)], hold=hold, today=self.today,
                                     checks=checks))
        return cards

    def _refresh_arcards(self) -> None:
        """결정 전 채권 검토마다 카드를 다시 계산하고, 바뀌었을 때만 AI 추천을 다시 받아 저장한다(원본 보존)."""
        for w in self.s.open_works():
            if w["decision"] is not None:
                continue
            plan_mode = w["kind"] == WorkKind.조건이행 and w["condition"] == config.AR_PLAN_CHECK  # 회수 계획 카드 (11/27)
            if (w["kind"] != WorkKind.채권협의 and not plan_mode) or is_hold_check(w):
                continue
            raw = self._plan_cards(w["work_id"]) if plan_mode else self._ar_cards(w["work_id"])
            dl = self._plan_deadlines()  # 11/30 회수 계획 초안 기한 (회차 마감 6개, [가정] G54)
            for c in raw:
                c["회수 기한"] = dl
                if True:  # AI가 빼기·나누기를 하지 않게 숫자로 준다 (채권 검토 = 전액 상계 기준, 12/01 회수 계획 확인 = 추천 금액)
                    rem_ = c["회수 계획 추천"]["금액"] if plan_mode else arcard.remaining(c, c["상계가능"])
                    months_ = len({r["청구일"][:7] for r in c.get("채권", [])}) or 1  # 11/30 회당 금액을 가늠할 규모 (코드 계산)
                    avg_ = sum(r.get("회수액", 0) for r in c.get("채권", [])) // months_
                    per_ = max(1, avg_ // 3)  # [가정] G54: 평소 대금에 더해 갚는 몫 = 월 평균 회수액의 1/3
                    c["회수 계획 기준"] = {("회수 계획 금액" if plan_mode else "전액 상계 시 남는 90일 초과"): rem_,
                                         "월 평균 회수액": avg_, "회당 부담 기준액": per_,
                                         "기준액으로 나눈 회차 수": -(-rem_ // per_) if rem_ > 0 else 0}
            dept = self._dept_lines()  # 11/29 결재와 같은 방식: 다른 부서의 눈에 띄는 사실도 AI 재료로
            for c in raw:
                got = sorted({x for aid in c.get("대리점", []) for x in dept.get(aid, [])})
                if got:
                    c["부서 신호"] = got
            cards = json.loads(json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str))
            last = self.s.one("SELECT facts_json FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (w["work_id"],))
            if last and json.loads(last["facts_json"]) == cards:
                continue
            res = arcard.plan_judge(cards) if plan_mode else arcard.judge(cards)
            cid = self.s.next_id("AC", "ai_arcard", "card_id")
            self.s.x("INSERT INTO ai_arcard VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (cid, w["work_id"], self.s.event_id, self.today.isoformat(), res["status"], res["model"],
                      json.dumps(res["recs"], ensure_ascii=False), json.dumps(res["dropped"], ensure_ascii=False),
                      json.dumps(cards, ensure_ascii=False, sort_keys=True), res["key"]))
            by_ai = res["status"] in ("AI", "저장한 답")
            odd = [r for r in res["recs"] if r["추천"] != "전액 상계"]
            self.s.audit(Actor.AI if by_ai else Actor.시스템, res["model"] if by_ai else "시스템", "채권 카드 추천", "작업",
                         w["work_id"], None, f"{len(res['recs'])}단위", "G49",
                         (" / ".join(f"{r['단위']} {r['추천']}" for r in odd) or "모두 기본안(전액 상계)")[:200])

    def _confirmed_questions(self, iq: str, d: dict) -> list[dict]:
        """11/30 소명 인정 때 확인된 질문 = 답한 질문 전부 (AI 대조와 달라도 사람이 인정했으면 확인, M4). AI 대조는 함께 남긴다."""
        r = self.s.one("SELECT raw_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (iq,))
        cls = {i["id"]: i.get("class") for i in (json.loads(r["raw_json"]).get("items", []) if r else [])}
        out = []
        for q in d.get("questions", []):
            if q["status"] != "답함":
                continue
            out.append({"질문": q["id"], "유형": q["type"], "내용": q["text"], "AI 대조": cls.get(q["id"]) or "-",
                        "증빙": [attachments.parse(f)[0]["name"] if attachments.is_ref(f) else f for f in q["files"]][:4]})
        return out

    def _condition_inquiry(self, cd: str, condition: str, rids: list[str], approval: str) -> None:
        """11/30 조건 '소명 회신 제출'이면 소명 요청을 만들어(그룹은 합본) 조건 이행 작업과 연결한다.
        영업지원팀은 소명 탭에서 요청서 발송 → 회신 접수·검토 → 인정/불인정, 그 결정이 조건 이행/미이행이 된다."""
        if "소명 회신 제출" not in (condition or "") or not rids:
            return
        before = {w["work_id"] for w in self.s.open_works() if w["kind"] == WorkKind.소명요청}
        agency = self.s.claim(rids[0])["agency_id"]
        iq = self._open_inquiry(agency, "조건소명", rids, f"{approval} 조건부 승인", parent=cd)
        self.s.update_work_detail(cd, 소명=iq)
        if iq not in before:  # 새로 만든 조건 소명은 지급 상태를 '조건이행대기'로 둔다 (이미 열린 합본에 더한 질문이면 그대로)
            self.s.update_work_detail(iq, 조건=cd)
        self.s.audit(Actor.시스템, "시스템", "조건 소명 요청 생성", "작업", cd, None, iq, "R10·P4",
                     f"{approval} 조건 '소명 회신 제출' → {iq} (소명 탭에서 요청·회신·결정)")

    def _close_condition_by_inquiry(self, iq: str, decision: Decision, by: str, note: Optional[str]) -> None:
        """11/30 소명 결정 → 연결된 조건 이행 작업: 인정 = 이행, 불인정 = 미이행, 추가자료 요청 = 새 소명으로 연결만 옮김."""
        for cd in self.s.q("SELECT * FROM work_item WHERE kind=? AND status IN ('열림','검토중','기한경과')",
                           (str(WorkKind.조건이행),)):
            if self.s.detail(cd["work_id"]).get("소명") != iq:
                continue
            if decision == Decision.추가자료요청:
                nxt = self.s.one("SELECT work_id FROM work_item WHERE kind=? AND parent_work_id=? ORDER BY work_id DESC LIMIT 1",
                                 (str(WorkKind.소명요청), iq))
                if nxt:
                    self.s.update_work_detail(cd["work_id"], 소명=nxt["work_id"])
                    if self.s.detail(iq).get("조건"):  # 조건 전용 소명이었을 때만 (R9 등이 섞인 합본은 소명대기 그대로)
                        self.s.update_work_detail(nxt["work_id"], 조건=cd["work_id"])
                continue
            res = {Decision.인정: Decision.이행, Decision.불인정: Decision.미이행}.get(decision)
            if not res:
                continue
            self.s.record_decision(cd["work_id"], res.value, by, None, f"{iq} 소명 {decision.value} → 조건 {res.value}"
                                   + (f" · {note}" if note else ""), {})

    def _deposit_patterns(self) -> tuple[dict[str, dict], int | None]:
        """11/30 C21: 입금한 대리점별 다른 계좌 입금 패턴 + 입금 기록 비율(회수 대비 %, 숫자가 하한이라는 표시용)."""
        if not self.result:
            return {}, None
        latest = sorted(self.result.groups_by_period)[-1] if self.result.groups_by_period else None
        group_of = {m: g.group_id for g in (self.result.groups_by_period.get(latest, []) if latest else []) for m in g.members}
        evs = [e for p in sorted(self.result.evidence_by_period) for e in self.result.evidence_by_period[p]]
        pat = engine.deposit_pattern(evs, self.deposits, group_of, self.today, config.DEPOSIT_REPEAT_WINDOW_DAYS,
                                     config.DEPOSIT_REPEAT_MONTHS)
        collected = sum(r.amount - r.outstanding for r in self.ds.receivables)
        cov = round(100 * sum(d.amount for d in self.deposits if d.source == "원본") / collected) if collected else None
        return pat, cov

    def _plan_deadlines(self) -> dict:
        """[가정] G54 회수 계획 기한 (11/30 수정): 이번 회차부터 지급 회차 마감 6개. 첫 회수는 1회차 안,
        3회차 넘으면 장기 계획(사유), 6회차가 상한. 회차마다 1번 이상 회수 (빈 회차 없음)."""
        pay, _ = target_run(self.today)
        y, m, cuts = pay.year, pay.month, []
        for _ in range(config.PLAN_MAX_RUNS):
            cuts.append(pay_run(y, m)[1].isoformat())
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return {"오늘": self.today.isoformat(), "1차": cuts[0], "표준": cuts[config.PLAN_STD_RUNS - 1],
                "최종": cuts[-1], "회차": cuts}

    def _unit_recovery_plans(self, wid: str, p: dict, plan: dict, by: str) -> None:
        """11/30 상계 뒤 남는 90일 초과 채권의 회수 계획을 단위마다 저장한다 (recovery_plans = {단위: [{기한, 금액}]}).
        화면이 보낸 일정은 코드가 다시 검사한다(합계, 첫 회수 1회차 안, 회차마다 1번 이상, 6회차 상한, 3회차 넘으면 장기 사유). 보내지 않은 단위는 AI 초안(또는 코드 기본안)."""
        cards, recs = self._latest_cards(wid)
        by_c = {c["단위"]: c for c in cards}
        try:
            sent = json.loads(p.get("recovery_plans") or "{}")
        except json.JSONDecodeError:
            raise WorkflowError(f"{wid}: recovery_plans 형식이 틀립니다 (JSON {{단위: [{{기한, 금액}}]}})")
        dl = self._plan_deadlines()
        for key, u in plan.items():
            c = by_c.get(key)
            if not c or u["선택"] == "보류":
                continue
            rem = arcard.remaining(c, u["상계액"])
            if rem <= 0:
                continue
            draft = (recs.get(key) or {}).get("회수 계획 초안") or {}
            why = ""
            if key in sent:
                got = sent[key]
                if isinstance(got, dict):  # 장기 계획이면 {분할, 사유}
                    got, why = got.get("분할"), str(got.get("사유") or "").strip()
                ok, issues = arcard.plan_issues(got, rem, dl["회차"], dl["오늘"])
                if not ok:
                    raise WorkflowError(f"{wid}: {key} 회수 계획 — {'; '.join(issues)} ([가정] G54)")
                src = "채권관리팀 수정" if ok != draft.get("분할") else f"{draft.get('출처', 'AI')} 초안 그대로"
            else:
                ok = arcard.rescale(draft.get("분할") or [], rem, dl["회차"])
                src = f"{draft.get('출처', '코드 기본안')} 초안 그대로"
            long_ = arcard.is_long(ok, dl["회차"])
            if long_ and not why:
                raise WorkflowError(f"{wid}: {key} 회수 계획이 {dl['표준']}(3회차)을 넘는 장기 계획입니다 — 사유가 필요합니다 ([가정] G54)")
            u["회수 계획"] = {"남은 90일 초과": rem, "분할": ok, "출처": src, "메모": draft.get("메모", "")}
            if long_:
                u["회수 계획"].update(장기=True, 사유=why)
            self.s.audit(Actor.사람, by, "회수 계획 확정" + (" (장기)" if long_ else ""), "대리점", key, None,
                         " / ".join(f"{x['기한']} {x['금액']:,}원" for x in ok), "G54",
                         (f"{wid} · {src}" + (f" · 장기 사유: {why}" if long_ else ""))[:150])

    def _dept_lines(self) -> dict[str, list[str]]:
        """대리점 → 다른 부서 칸의 눈에 띄는 사실 (결재별 최신 부서 신호에서, 코드가 모은 사실만).
        채권관리팀 칸은 채권 카드 자신에서 나온 줄이라 빼고(순환 방지), 업무 흐름도 뺀다."""
        out: dict[str, set] = defaultdict(set)
        for r in self.s.q("SELECT a.facts_json FROM ai_signal a WHERE a.signal_id IN "
                          "(SELECT MAX(signal_id) FROM ai_signal GROUP BY work_id)"):
            for u in json.loads(r["facts_json"]).get("단위", []):
                for d, ls in u["cards"].items():
                    if d in (signals.DEPT_AR, signals.DEPT_FLOW):
                        continue
                    for l in ls:
                        if not l["notable"]:
                            continue
                        m = re.match(r"^(D-\d{3})", l["text"])
                        for aid in ([m.group(1)] if m else u["members"]):
                            out[aid].add(f"{d}: {l['text']}")
        return {k: sorted(v) for k, v in out.items()}

    def _ar_recommendation(self, wid: str) -> dict[str, dict]:
        """채권 검토 결정 칸을 미리 채우는 값 (최신 채권 카드 추천). 없으면 빈 dict."""
        row = self.s.one("SELECT result_json FROM ai_arcard WHERE work_id=? ORDER BY card_id DESC LIMIT 1", (wid,))
        return {r["단위"]: r for r in json.loads(row["result_json"])} if row else {}

    def ar_prefill(self, wid: str) -> str:
        """화면(11/30~)이 결정 칸에 넣을 agency_plan 문자열."""
        parts = []
        for k, r in self._ar_recommendation(wid).items():
            parts.append(f"{k}={r['추천']}" + (f" {r['금액']}" if r["추천"] == "일부 상계" else ""))
        return ";".join(parts)

    def _card_ref(self, claims: list[dict]) -> dict[str, dict]:
        """11/29 부서 신호 종합이 참고할 채권 카드 사실 (대리점별). 카드 계산은 코드(arcard.card)라 AI를 부르지 않는다.
        채권 검토 결과는 결정된 채권 검토(상계·보류·회수 계획)와 보류 확인 대기에서 읽는다."""
        pay, _ = target_run(self.today)
        plans = []
        for w in self.s.q("SELECT detail FROM work_item WHERE kind=? AND condition=? AND decision=?",
                          (str(WorkKind.조건이행), config.AR_PLAN_CHECK, str(Decision.이행))):
            rp = json.loads(w["detail"]).get("회수계획")
            if rp:
                plans.append(rp)
        checks = self._recon_checks_done()
        out = {}
        for c in claims:
            aid = c.get("agency_id")
            if not aid or aid in out or not any(r.agency_id == aid for r in self.ds.receivables):
                continue
            card = arcard.card(aid, [aid], int(c.get("amount") or 0), 0, self.ds.receivables, self.deposits, pay, [],
                               plans=[p for p in plans if aid in p["대리점"]], today=self.today, checks=checks)
            ref = {k: card.get(k) for k in ("연체율%", "장기연체율%", "신규 연체")}
            ref["예외"] = [e for e in card["예외"] if e["종류"] != "연체 < 장려금"]  # 상계 가능액 없이 계산해 맞지 않는 줄은 뺀다
            rid = c.get("rebate_id")
            row = self.s.one("SELECT l.result, w.work_id, w.decision, w.detail, w.status FROM work_claim l JOIN work_item w "
                             "ON w.work_id=l.work_id WHERE l.rebate_id=? AND w.kind=? ORDER BY w.work_id DESC LIMIT 1",
                             (rid, str(WorkKind.채권협의))) if rid else None
            if row and row["decision"] is not None:
                off = self._offset_of(rid)
                res = str(row["result"] or row["decision"])
                ref["검토 결과"] = {"결과": (f"상계 {off:,}원" if off else res) + f" ({row['work_id']})",
                                  "설명": ""}
            elif row and json.loads(row["detail"] or "{}").get("단계") in ("확인 대기", "재검토"):
                d = json.loads(row["detail"])
                h = next(iter(d.get("보류", {}).values()), {})
                ref["검토 결과"] = {"결과": f"보류 · {d['단계']} ({row['work_id']})",
                                  "설명": f"{h.get('유형', '')} · 해제 조건 {h.get('해제 조건', '')}".strip(" ·")}
            out[aid] = ref
        return out

    def _signal_facts(self, work_id: str, facts: dict) -> dict:
        """부서 칸 사실 (코드가 모음, AI 없음). 부서 신호 종합과 AI 확인할 점·최종 추천이 같은 칸을 읽는다(11/29)."""
        claims = facts.get("claims", [])
        counts = defaultdict(int)
        for d in self.deposits:
            counts[d.agency_id] += 1
        hist = json.loads(json.dumps(self._history_facts(claims), ensure_ascii=False, sort_keys=True, default=str))
        open_works = lambda rids: sorted({x["work_id"]: x for rid in rids for x in self.s.open_works_of_claim(rid)}.values(),
                                         key=lambda x: x["work_id"])
        return signals.collect(claims, facts.get("groups", []), facts.get("deposits", []), hist, open_works,
                               dict(counts), self.today.isoformat(), work_id,
                               recon=arcard.recon_by_agency(self.ds.receivables, self.deposits),
                               card_ref=self._card_ref(claims), rule_facts=self._rule_facts(claims))

    def _rule_facts(self, claims: list[dict]) -> dict:
        """12/07 채택한 규칙 묶음의 신호 → 결재 화면 부서 신호(내부통제 칸)의 사실 줄. 채택 사건이 없으면 빈 값(예전과 같음).
        {대리점: [(문장, 눈에 띔)]} — 눈에 띔 = 묶음 기준 의심 후보."""
        if not self.rule_set or not claims:
            return {}
        from . import rules_spec
        period = max(c["period"] for c in claims)
        if period not in rules_spec.TEST_MONTHS:
            return {}
        res = rules_spec.run(self.rule_set, period)
        names = {r["id"]: r["name"] for r in self.rule_set["rules"]}
        out = {}
        for aid in sorted(res["on"]):  # 판단 단위(그룹이면 구성원 전체)에 맞는 줄은 signals._ic가 고른다
            on = [names[k] + ("(묶기)" if v[2] else "") for k, v in (res["on"].get(aid) or {}).items() if v[1]]
            if on:
                hit = aid in res["flagged"]
                out[aid] = [(f"{aid} 규칙 묶음 {self.rule_set['version']} 신호 {len(on)}개: {', '.join(on)}"
                             + (" → 의심 후보 (정황, 부정 판단 아님)" if hit else ""), hit)]
        return out

    def _refresh_signals(self) -> None:
        """11/27 AI 부서 신호 종합: 결정 전 결재마다 부서 칸을 다시 모으고, 칸이 바뀌었을 때만 다시 판단해 저장한다.
        할 일은 저장만 하고, 어느 부서 업무에 보일지는 읽을 때 계산한다(signals.deliveries) — 채권 협의가 나중에 생겨도 붙는다."""
        for w in self.s.open_works():
            if w["kind"] != WorkKind.승인 or w["decision"] is not None:
                continue
            r = self.s.one("SELECT facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (w["work_id"],))
            if not r:
                continue
            facts = json.loads(r["facts_json"])
            if not facts.get("claims"):
                continue
            sf = self._signal_facts(w["work_id"], facts)
            last = self.s.one("SELECT facts_json FROM ai_signal WHERE work_id=? ORDER BY signal_id DESC LIMIT 1", (w["work_id"],))
            if last and json.loads(last["facts_json"]) == sf:
                continue
            res = signals.judge(sf)
            sid = self.s.next_id("SG", "ai_signal", "signal_id")
            self.s.x("INSERT INTO ai_signal VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (sid, w["work_id"], self.s.event_id, self.today.isoformat(), res["status"], res["model"],
                      json.dumps(res["units"], ensure_ascii=False), json.dumps(res["dropped"], ensure_ascii=False),
                      json.dumps(sf, ensure_ascii=False, sort_keys=True), res["key"]))
            hi = [u for u in res["units"] if u["level"] != "낮음"]
            by_ai = res["status"] in ("AI", "저장한 답")
            self.s.audit(Actor.AI if by_ai else Actor.시스템, res["model"] if by_ai else "시스템", "부서 신호 종합",
                         "작업", w["work_id"], None, f"주의 이상 {len(hi)}단위", "J12",
                         " / ".join(f"{u['unit']} {u['level']}" for u in hi)[:200], ai_id=None)

    def _approval_facts(self, title: str, evals: list[dict]) -> dict:
        """AI에게 줄 사실 (§4.11). 숫자는 모두 시스템 값이고, 검증(verify.py)은 이 값으로 대조한다."""
        flags = sorted({f for e in evals for f in e["flags"].split(", ") if f})
        gaps = self._gaps_by_group()
        claims, groups = [], {}
        for e in sorted(evals, key=lambda e: e["rebate_id"]):
            c = self.s.claim(e["rebate_id"])
            claims.append({"rebate_id": e["rebate_id"], "agency_id": c["agency_id"], "period": c["period_ym"],
                           "amount": e["amount"], "group_id": e["group_id"], "flags": [f for f in e["flags"].split(", ") if f]})
            if e["group_id"] and e["group_id"] not in groups:
                n, amt = gaps.get(e["group_id"], (0, 0))
                groups[e["group_id"]] = {"group_id": e["group_id"], "members": e["group_members"].split(", "),
                                         "group_sum": e["group_sum"], "required_approver": e["required_approver"],
                                         "gap_count": n, "gap_amount": amt}
        ar = sum(e["overdue_ar"] for e in evals if e["group_id"] is None) + sum(
            {e["group_id"]: e["overdue_ar"] for e in evals if e["group_id"]}.values())
        deposits = []
        if engine.FLAG_DEPOSIT in flags and self.result:
            agencies = {c["agency_id"] for c in claims if engine.FLAG_DEPOSIT in c["flags"]}
            agencies |= {m for g in groups.values() for m in g["members"]}
            for p in sorted({c["period"] for c in claims}):
                for d in self.result.evidence_by_period.get(p, []):
                    if (d.payer_agency in agencies or set(d.account_owners) & agencies) and                             d.deposit_id not in {x["deposit_id"] for x in deposits}:
                        deposits.append({"deposit_id": d.deposit_id, "payer": d.payer_agency,
                                         "amount": d.amount, "account_owners": list(d.account_owners)})
            pat, cov = self._deposit_patterns()  # 11/30 C21: 건수·달·비중·계좌 주인·그룹 안/밖·반복 (사실)
            for x in deposits:
                if x["payer"] in pat:
                    x["요약"] = engine.pattern_line(x["payer"], pat[x["payer"]], cov)
        signals = ["입금계좌 정황"] if deposits else []
        limits = []
        past = sum(g["gap_count"] for g in groups.values())
        if past:
            limits.append("승인 당시 마스터 이력 없음(D1): 1~5월 건은 현재 마스터 기준으로 다시 본 결과")
        if deposits:
            limits.append(f"입금 기록은 일부만 있음(입금 파일 {len(self.deposits)}건)")
        exec_groups = [g for g in groups.values() if g["required_approver"] == config.TEAM_SALES_EXEC]
        period = sorted({c["period"] for c in claims})[-1] if claims else None
        for g in exec_groups:
            pg = next((x for x in self.result.groups_by_period.get(period, []) if x.group_id == g["group_id"]), None)                 if self.result else None
            g["links"] = [f"{lk.a}↔{lk.b}: {'+'.join(lk.matched)}" for lk in (pg.links if pg else [])]
            direct = {frozenset((lk.a, lk.b)) for lk in (pg.links if pg else [])}
            g["indirect"] = [f"{a}↔{b}" for i, a in enumerate(g["members"]) for b in g["members"][i + 1:]
                             if frozenset((a, b)) not in direct]
            hist = defaultdict(lambda: [0, set()])
            ph = ",".join("?" * len(g["members"]))
            for r in self.s.q(f"SELECT period_ym, amount, orig_approver FROM claim WHERE agency_id IN ({ph}) "
                              f"AND period_ym < ? AND orig_status=?", (*g["members"], period, engine.STATUS_APPROVED)):
                hist[r["period_ym"]][0] += r["amount"]
                hist[r["period_ym"]][1].add(r["orig_approver"] or "-")
            g["history"] = [{"period": k, "sum": v[0], "approvers": sorted(v[1])} for k, v in sorted(hist.items())]
        ar_agencies = {m for g in groups.values() for m in g["members"]} | {c["agency_id"] for c in claims}
        recs = [r for r in self.ds.receivables if r.agency_id in ar_agencies and r.outstanding > 0]
        over = [r for r in recs if r.aging_days > config.OVERDUE_DAYS]
        ar_detail = {"open_count": len(recs), "open_amount": sum(r.outstanding for r in recs),
                     "over_count": len(over), "over_amount": sum(r.outstanding for r in over)} if engine.FLAG_AR in flags else None
        (inq_due, inq_run, _), cond_due = inquiry_due(self.today), add_bdays(self.today, config.CONDITION_DAYS)
        options = [
            {"choice": "승인", "result": "통과 건은 남은 작업" + ("(채권 협의)" if ar_detail else "") + "이 끝나면 지급예정"},
            {"choice": "조건부 승인", "result": f"조건 이행 확인 작업(기한 {cond_due}) 뒤 지급. 이번 지급 회차를 놓칠 수 있음"},
            {"choice": "건별 보류", "result": f"보류 건은 소명 요청(기한 {inq_due}, {inq_run} 지급 회차 기준), "
                                          f"회신·검토 전 지급 안 됨. 회차를 놓치면 다음 회차로"},
            {"choice": "반려", "result": "지급하지 않음. 사유 필수, 대리점 통지"},
        ] if exec_groups else []
        checks = []
        for g in exec_groups:
            checks.append(f"{g['group_id']} 그룹 월 합산 {g['group_sum']:,}원 > 200만원 → 영업임원 결재 대상")
            if g["gap_count"]:
                checks.append(f"1~5월 같은 그룹 {g['gap_count']}건 {g['gap_amount']:,}원이 영업지원팀 전결(현재 마스터 기준), 처리는 사후검토")
        conf_ = [self.confirmed[e["rebate_id"]] for e in evals if e["rebate_id"] in self.confirmed]
        confirmed_items = conf_[0]["확인"] if conf_ else []
        resolved = {RISK_OF[q["유형"]] for q in confirmed_items if q["유형"] in RISK_OF}
        if deposits and "입금계좌 정황" in resolved:
            checks.append(f"입금계좌 정황 {', '.join(x['deposit_id'] for x in deposits)}는 {conf_[0]['소명']} 소명으로 확인됨 (대납 사유·증빙)")
        elif deposits:
            checks.append(f"입금계좌 정황 {', '.join(x['deposit_id'] for x in deposits)}는 정황이며 부정 판단이 아님")
        dis = {e["rebate_id"]: self.disallowed[e["rebate_id"]] for e in evals if e["rebate_id"] in self.disallowed}
        if dis and exec_groups:
            checks.append(f"소명 불인정 {', '.join(sorted(dis))} — 정보변경 건은 반려 또는 '{config.DIRECT_CHECK}' 조건부 승인만 가능 (G40)")
        if ar_detail:
            checks.append(f"장기 연체(90일 초과) {ar_detail['over_amount']:,}원 → 참고 신호 (연체는 이체 때 30일 초과분 자동 보류)"
                          if not config.AR_OFFSET_FLOW else f"90일 초과 연체 {ar_detail['over_amount']:,}원 → 채권 협의가 끝나야 지급")
        risk = []
        if past:
            risk.append("과거 권한 미달 이력")
        if signals:
            risk.extend(x for x in signals if x not in resolved)  # 11/30 소명으로 확인된 위험은 남은 위험에서 뺌
        if dis:
            risk.append("소명 불인정 건")
        return {"title": title, "count": len(evals), "total": sum(e["amount"] for e in evals),
                "ar": ar_detail, "options": options, "fact_checks": [{"id": f"F{i}", "text": t} for i, t in enumerate(checks, 1)],
                "risk": risk, "condition_options": list(config.CONDITION_OPTIONS),
                "threshold": engine.THRESHOLD_KRW, "flags": flags, "claims": claims, "groups": list(groups.values()),
                "overdue_ar": ar, "deposits": deposits, "deposit_file_rows": len(self.deposits),
                "reference_signals": signals, "evidence_rows": len(deposits) if deposits else None,
                "disallowed": [{"rebate_id": r, "inquiry": v["소명"], "correction": v["정보변경"]} for r, v in sorted(dis.items())],
                "past_gap_count": past, "limits": limits,
                "floor": ai.floor_approval(set(flags) - ({engine.FLAG_DEPOSIT} if "입금계좌 정황" in resolved else set())),
                "소명 확인": [{"질문": q["질문"], "유형": q["유형"], "내용": q["내용"]} for q in confirmed_items],
                "소명 해결 위험": sorted(resolved)}

    def _reply_round(self, wid: Optional[str]) -> int:
        """몇 번째 회신인지: 1 = 처음 소명 요청, 2 이상 = '추가자료 요청'으로 이어진 소명(G44, 11/22).
        새 정정으로 다시 물은 소명부터는 새 값에 대한 첫 요청이라 1부터 다시 센다."""
        n, w = 1, self.s.work(wid) if wid else None
        while w and w["parent_work_id"] and not json.loads(w["detail"]).get("회차 새로"):
            w = self.s.work(w["parent_work_id"])
            if w and w["kind"] == WorkKind.소명요청:
                n += 1
        return n

    def _reply_facts(self, d: dict, wid: Optional[str] = None) -> dict:
        """회신 판단에 줄 사실: 질문별 상태·답·증빙 (상태는 코드가 정한 값, AI는 바꿀 수 없음).
        실제로 올린 파일(attachments 참조)은 files에 따로 적고, 보관 뒤 내용이 바뀐 파일은 증빙으로 치지 않는다.
        파일 내용과 맞춰 볼 정정 내용(전·후 값, 발생일·적용일, 상호·대표자)도 함께 준다."""
        qs, files = [], []
        for q0 in d.get("questions", []):
            q = {k: q0[k] for k in ("id", "type", "agency", "text", "status", "answer", "files", "evidence", "trigger")}
            usable, tampered = [], []
            for f in q["files"]:
                if not attachments.is_ref(f):
                    usable.append(f)
                    continue
                item = attachments.parse(f)[0]
                files.append({"질문": q["id"], "name": item["name"], "sha256": item["sha256"], "상태": item["status"],
                              "내용 전달": item["status"] == attachments.OK})
                (tampered if item["status"] == attachments.TAMPERED else usable).append(item["name"])
            q["files"] = usable
            if tampered:
                q["tampered"] = tampered
            qs.append(q)
        last = (d.get("replies") or [{}])[-1]
        trig = [q for q in qs if q["trigger"]] or qs
        floor = "인정" if trig and all(q["status"] == "답함" and q["files"] for q in trig) else "추가자료 요청"
        limits = [f"보관 뒤 내용이 바뀐 첨부: {', '.join(n for q in qs for n in q.get('tampered', []))} (증빙에서 제외)"]             if any(q.get("tampered") for q in qs) else []
        out = {"text": last.get("text", ""), "attachments": [attachments.display(a) for a in last.get("attachments", [])],
               "questions": qs, "correction": bool(d.get("correction_events")), "limits": limits, "floor": floor,
               "round": self._reply_round(wid)}
        if files:
            out["files"] = files
        detail = self._correction_detail(d.get("correction_events") or [])
        if detail:
            out["correction_detail"] = detail
        return out

    def _correction_detail(self, event_ids: list[str]) -> list[dict]:
        """정정 사건들의 바뀐 값 (첨부 파일 대조용): 대리점·항목마다 '첫 정정 전 값 → 마지막 정정 값' 한 줄.
        사건마다 한 줄씩 주면 중간 값(옛 계좌) 서류도 '일치'로 통과한다."""
        names = {"name": "상호", "representative": "대표자", "address": "주소", "bank_account": "정산계좌"}
        allv = list(self.ds.agencies) + self.corrections
        linked = defaultdict(list)
        for a in self.corrections:
            if a.event_id in event_ids:
                linked[a.agency_id].append(a)
        out = []
        for aid, versions in linked.items():
            versions.sort(key=lambda a: a.valid_from)  # 같은 적용일이면 접수 순서 유지
            first, last = versions[0], versions[-1]
            before = max((x for x in allv if x.agency_id == aid and x.valid_from < first.valid_from),
                         key=lambda x: x.valid_from, default=None)
            if before is None:
                continue
            for k, nm in names.items():
                if getattr(before, k) == getattr(last, k):
                    continue
                at = [b for a, b in zip([before] + versions, versions) if getattr(a, k) != getattr(b, k)][-1]
                row = self.s.one("SELECT occurred_at FROM event WHERE event_id=?", (at.event_id,))
                out.append({"대리점": aid, "상호": last.name, "대표자": last.representative, "항목": nm,
                            "전": getattr(before, k), "후": getattr(last, k), "적용일": at.valid_from.isoformat(),
                            "발생일": row["occurred_at"] if row else None})
        return out

    def _ai(self, work_id: str, kind: str, facts: dict) -> None:
        """AI 1차 검토 → 검증 단계 → 저장. 결과는 추천일 뿐이고 결정은 사람이 한다(M4)."""
        res = ai.run(kind, facts)
        review, v = res["answer"], res["verify"]
        ai_id = self.s.next_id("AI", "ai_review", "ai_id")
        self.s.x("INSERT INTO ai_review VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (ai_id, work_id, config.AI_MODE, res["model"], self.s.event_id, self.today.isoformat(),
                  review["recommendation"], json.dumps(review, ensure_ascii=False, sort_keys=True),
                  res["source"], v["verdict"], v["fact_accuracy"], v["rec_confidence"],
                  json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str),
                  json.dumps(v, ensure_ascii=False, sort_keys=True), res["key"]))
        if kind == "승인":
            if facts.get("fact_checks") is not None and facts.get("options"):
                self.s.update_work_detail(work_id, **{"위험 조건": list(facts["risk"]), "사실 확인": facts["fact_checks"]})
            self.s.audit(Actor.시스템, "시스템", "규칙 추천", "작업", work_id, None, review["recommendation"], "J12",
                         review["summary"][:150], ai_id=ai_id)
            self._points(work_id, facts, review)
            return
        self.s.audit(Actor.AI, res["model"], "AI 1차 검토", "작업", work_id, None, review["recommendation"], "J12",
                     f"검증 {v['verdict']} · 사실 정확도 {v['fact_accuracy']} · 권고 확신 {v['rec_confidence']} · "
                     + review["summary"][:150], ai_id=ai_id)

    def _points(self, work_id: str, facts: dict, review: Optional[dict] = None) -> None:
        """승인 건: AI가 찾은 확인할 점 + AI 최종 추천(11/23). 규칙 결과를 읽고 추천하며, 코드가 바닥선·처리 상한으로 맞춘다.
        결정은 사람이 한다(M4)."""
        hist = self._points_hist(work_id, facts.get("claims", []), review, facts)
        res = ai.find_points(hist)
        fid = self.s.next_id("AF", "ai_finding", "finding_id")
        self.s.x("INSERT INTO ai_finding VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (fid, work_id, self.s.event_id, self.today.isoformat(), res["status"], res["model"],
                  json.dumps(res["findings"], ensure_ascii=False), json.dumps(res["dropped"], ensure_ascii=False),
                  res["scope"], json.dumps(hist, ensure_ascii=False, sort_keys=True, default=str), res["key"],
                  json.dumps(res.get("final") or {}, ensure_ascii=False)))
        if res["status"] in ("AI", "저장한 답"):
            self.s.audit(Actor.AI, res["model"], "AI 확인할 점", "작업", work_id, None, f"{len(res['findings'])}개", "J12",
                         " / ".join(f"{f['agency']} {f['point']}" for f in res["findings"])[:200]
                         + (f" · 검사에서 뺀 항목 {len(res['dropped'])}개" if res["dropped"] else ""))

    def _points_hist(self, work_id: str, claims: list[dict], review: Optional[dict] = None,
                     facts: Optional[dict] = None) -> dict:
        """AI 확인할 점·최종 추천에 줄 이력표 + 규칙 결과. review가 없으면(새로고침) 그 작업의 최신 규칙 추천을 쓴다."""
        hist = self._history_facts(claims)
        if review is None:
            r = self.s.one("SELECT raw_json, facts_json FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (work_id,))
            if r:
                review, facts = json.loads(r["raw_json"]), json.loads(r["facts_json"])
        if facts and facts.get("claims"):  # 11/29: 다른 부서 칸의 눈에 띄는 사실도 함께 보고 확인할 점·최종 추천을 낸다
            sf = self._signal_facts(work_id, facts)
            dept = [{"단위": u["unit"], "대리점": u["members"],
                     "사실": [f"{d}: {l['text']}" for d, ls in u["cards"].items() for l in ls if l["notable"]]}
                    for u in sf.get("단위", [])]
            dept = [x for x in dept if x["사실"]]
            if dept:
                hist["부서 신호"] = dept
        if facts and facts.get("소명 확인"):  # 11/30 소명으로 확인된 사항 → 확인할 점으로 다시 쓰지 않음
            hist["소명으로 확인된 사항"] = facts["소명 확인"]
        if review:
            facts = facts or {}
            hist["규칙 결과"] = {"추천": review.get("recommendation"), "요약": (review.get("summary") or "")[:400],
                             "판정 표시": facts.get("flags", []), "위험 조건": facts.get("risk", [])}
        return hist

    def _history_facts(self, claims: list[dict]) -> dict:
        """AI에게 줄 이력표. 숫자는 모두 시스템 값(원본 장려금·마스터 이력)이고, 검사는 이 표로 대조한다."""
        agencies = sorted({c["agency_id"] for c in claims})
        period = max((c["period"] for c in claims), default=None)
        if not agencies or not period:
            return {"이번 결재": None, "대리점 이력": []}
        ph = ",".join("?" * len(agencies))
        rows = self.s.q(f"SELECT rebate_id, agency_id, period_ym, sales, amount, orig_status, orig_approver, payment_date "
                        f"FROM claim WHERE agency_id IN ({ph}) AND period_ym <= ? ORDER BY agency_id, period_ym",
                        (*agencies, period))
        rates = [round(r["amount"] / r["sales"] * 100, 1) for r in self.s.q(
            "SELECT amount, sales FROM claim WHERE period_ym <= ? AND sales > 0", (period,))]
        rates.sort()
        median = rates[len(rates) // 2] if rates else None
        versions = list(self.ds.agencies) + self.corrections
        occurred = {r["event_id"]: r["occurred_at"] for r in self.s.q("SELECT event_id, occurred_at FROM event")}
        names = {"name": "상호", "representative": "대표자", "business_reg_no": "사업자번호", "address": "주소",
                 "bank_account": "정산계좌", "rebate_eligible": "장려금 대상 여부"}
        now = {c["rebate_id"] for c in claims}
        dep_pat = self._deposit_patterns()[0]
        table = []
        for aid in agencies:
            vs = sorted((v for v in versions if v.agency_id == aid and v.valid_from <= self.today), key=lambda v: v.valid_from)
            changes = []
            for a, b in zip(vs, vs[1:]):
                diff = [nm for k, nm in names.items() if getattr(a, k) != getattr(b, k)]
                if diff:
                    changes.append({"적용일": b.valid_from.isoformat(), "발생일": occurred.get(b.event_id),
                                    "바뀐 항목": diff})
            hist = [{"장려금 번호": r["rebate_id"], "월": r["period_ym"], "장려금": r["amount"], "매출": r["sales"],
                     "장려율%": round(r["amount"] / r["sales"] * 100, 1) if r["sales"] else None,
                     "200만원까지": engine.THRESHOLD_KRW - r["amount"], "원본 상태": r["orig_status"],
                     "원본 결재자": r["orig_approver"] or "없음", "지급일": r["payment_date"] or "없음",
                     "이번 결재 대상": r["rebate_id"] in now} for r in rows if r["agency_id"] == aid]
            row_ = {"대리점": aid, "등록일": vs[0].valid_from.isoformat() if vs else None, "회차": hist, "마스터 변경": changes}
            dp_ = dep_pat.get(aid)
            if dp_:  # 11/30 C21: 다른 대리점 계좌 입금 패턴 (처리 상한: 그룹 밖 + 반복이면 건별 보류까지)
                row_["입금 정황"] = {k: dp_[k] for k in ("건수", "달", "금액", "비중%", "계좌 주인", "그룹", "반복")}
            table.append(row_)
        near = self._near_candidates(agencies, period, {c["agency_id"]: c["amount"] for c in claims}, table)
        return {"이번 결재": f"{period} 장려금", "전체 장려율 중앙값%": median,
                "영업임원 결재 기준": f"그룹 월 합산 {engine.THRESHOLD_KRW:,}원 초과", "대리점 이력": table, **near}

    def _near_candidates(self, agencies: list[str], period: str, amounts: dict, table: list[dict]) -> dict:
        """G46 규칙 근처 위험 후보 (11/23). 규칙엔 안 걸리지만 가까운 것을 코드가 숫자로 고른다.
        후보는 AI 판단 재료일 뿐이고 규칙 결과·결재선을 바꾸지 않는다. AI는 후보 밖의 위험도 찾을 수 있다.
        - 시점: 판정일엔 90일 이하인데 맞출 지급 회차 날짜에는 90일을 넘는 채권
        - 규모: 90일 이하인데 미회수 채권이 장려금의 NEAR_AR_MULTIPLE배 이상이거나 회수율 NEAR_COLLECT_PCT% 미만
        - 관계: 식별정보가 1개만 같아(그룹 아님) 합치면 월 200만원을 넘는 쌍 + 동명이인 판단 재료"""
        pay, _ = target_run(self.today)
        gap = (pay - engine.AS_OF).days  # 채권 연체일은 원본 스냅샷(7/1) 기준
        rows = {r["대리점"]: r for r in table}
        cands = []
        for aid in agencies:
            ars = [x for x in self.ds.receivables if x.agency_id == aid]
            open_ = [x for x in ars if x.outstanding > 0]
            if not open_:
                continue
            mx = max(x.aging_days for x in open_)
            tot = sum(x.outstanding for x in open_)
            issued = sum(x.amount for x in ars)
            amt = amounts.get(aid) or 0
            info = {"미회수 합계": tot, "최대 연체일": mx, "맞출 지급일": pay.isoformat(), "지급일 기준 최대 연체일": mx + gap,
                    "이번 장려금 대비 배수": round(tot / amt, 1) if amt else None,
                    "회수율%": round((issued - sum(x.outstanding for x in ars)) / issued * 100) if issued else None,
                    "90일 초과 규칙": "해당" if mx > config.OVERDUE_DAYS else "해당 없음"}
            at_pay = mx + gap
            info["지급일 기준 판정"] = ("90일 초과" if at_pay > config.OVERDUE_DAYS else
                                   "90일 근접" if at_pay > config.OVERDUE_DAYS - config.NEAR_TIMING_MARGIN else "해당 없음")
            rows[aid]["채권"] = info
            if mx > config.OVERDUE_DAYS:
                continue  # 이미 규칙(R7)이 잡은 곳
            if info["지급일 기준 판정"] != "해당 없음":
                cands.append({"유형": "시점 위험", "대리점": aid, "수준": "초과" if at_pay > config.OVERDUE_DAYS else "근접",
                              "근거": f"최대 연체 {mx}일 → 지급일 {pay.isoformat()}에는 {at_pay}일"})
            big = info["이번 장려금 대비 배수"] is not None and info["이번 장려금 대비 배수"] >= config.NEAR_AR_MULTIPLE
            low = info["회수율%"] is not None and info["회수율%"] < config.NEAR_COLLECT_PCT
            if big or low:  # 규모는 다른 신호와 겹치거나 아주 클 때만 후보 (아래에서 거름)
                cands.append({"유형": "규모 위험", "대리점": aid,
                              "근거": f"미회수 {tot:,}원(장려금의 {info['이번 장려금 대비 배수']}배), 회수율 {info['회수율%']}%"})
        # 관계: 판정 결과의 '1개만 일치' 쌍 중 이번 결재 대리점이 낀 것
        near_pairs = (self.result.near_misses_by_period.get(period, []) if self.result else [])
        master = engine.master_as_of(list(self.ds.agencies) + self.corrections, self.today)
        names = {"대표자": "representative", "주소": "address", "정산계좌": "bank_account"}
        own_acc = {a.bank_account: a.agency_id for a in master.values()}
        reg = {a.agency_id: a.valid_from for a in self.ds.agencies}  # 원본 등록일 (정정 버전의 적용일이 아님)
        grouped = {frozenset(g.members) for g in (self.result.groups_by_period.get(period, []) if self.result else [])}
        for nm in near_pairs:
            if nm.a not in rows and nm.b not in rows:
                continue
            if any({nm.a, nm.b} <= g for g in grouped):
                continue  # 이미 같은 관련자 그룹(전이 연결)이면 규칙이 잡고 있음
            a, b = master.get(nm.a), master.get(nm.b)
            if not a or not b:
                continue
            months = defaultdict(int)
            for r in self.s.q("SELECT agency_id, period_ym, amount FROM claim WHERE agency_id IN (?,?) AND orig_status != '반려' "
                              "AND period_ym <= ?", (nm.a, nm.b, period)):
                months[r["period_ym"]] += r["amount"]
            over = {m: v for m, v in sorted(months.items()) if v > engine.THRESHOLD_KRW}
            if config.NEAR_SUM_OVER and not over:
                continue
            cross = [d.deposit_id for d in self.deposits
                     if (d.agency_id, own_acc.get(d.bank_account)) in ((nm.a, nm.b), (nm.b, nm.a))]
            pair = {"상대 대리점": None, "같은 항목": list(nm.matched),
                    "다른 항목": [k for k, f in names.items() if getattr(a, f) != getattr(b, f)],
                    "주소 시·도 같음": a.address.split()[0] == b.address.split()[0],
                    "사업자번호 같음": a.business_reg_no == b.business_reg_no,
                    "등록일 차이(일)": abs((reg[nm.a] - reg[nm.b]).days),
                    "상대 계좌로 입금": cross, "합산 200만원 초과 월": over}
            for me, other in ((nm.a, nm.b), (nm.b, nm.a)):
                if me in rows:
                    rows[me].setdefault("관계 후보", []).append(dict(pair, **{"상대 대리점": other}))
            for me in (x for x in (nm.a, nm.b) if x in rows):  # 12/07: 두 곳이 한 결재에 있으면 둘 다 (정상 묶음이 커져 함께 들어옴)
                cands.append({"유형": "관계 위험", "대리점": me,
                              "근거": f"{nm.b if me == nm.a else nm.a}와 {'·'.join(nm.matched)}만 같음(그룹 아님), "
                                      f"합산 200만원 초과 {len(over)}개월"})
        # 근처 신호 거르기 (11/23): 시점 '근접'과 규모는 혼자면 후보로 올리지 않는다(수치는 AI에 그대로 간다)
        # - 근접: 관계 후보·지난 회차 반려·마스터 변경 또는 강한 규모(NEAR_AR_LARGE배 이상, 회수율 기준 미만)와 겹칠 때만
        # - 규모: 시점(초과·근접 후보)·관계·반려·마스터 변경과 겹치거나 NEAR_AR_LARGE배 이상일 때만
        def strong(a):
            ar = rows[a].get("채권") or {}
            return ((ar.get("이번 장려금 대비 배수") or 0) >= config.NEAR_AR_LARGE
                    or (ar.get("회수율%") is not None and ar["회수율%"] < config.NEAR_COLLECT_PCT))
        base = {c["대리점"] for c in cands if c["유형"] == "관계 위험"} | {
            a for a, r in rows.items() if r.get("마스터 변경") or any(x.get("원본 상태") == "반려" for x in r.get("회차", []))}
        cands = [c for c in cands if c.get("수준") != "근접" or c["대리점"] in base or strong(c["대리점"])]
        other = base | {c["대리점"] for c in cands if c["유형"] == "시점 위험"}
        cands = [c for c in cands if c["유형"] != "규모 위험" or c["대리점"] in other
                 or (rows[c["대리점"]]["채권"]["이번 장려금 대비 배수"] or 0) >= config.NEAR_AR_LARGE]
        return {"규칙 근처 후보": cands, "후보 기준": (
            f"시점: 지급일({pay.isoformat()}) 기준 {config.OVERDUE_DAYS}일 초과, 또는 {config.NEAR_TIMING_MARGIN}일 안으로 근접(다른 신호와 겹칠 때만) / "
            f"규모: 장려금의 {config.NEAR_AR_MULTIPLE:g}배 이상 또는 회수율 {config.NEAR_COLLECT_PCT}% 미만이면서 다른 신호와 겹침, "
            f"또는 {config.NEAR_AR_LARGE:g}배 이상 / 관계: 식별정보 1개만 같고 월 합산 200만원 초과 — 모두 [가정] G46")}

    def _reject_claim(self, rid: str, by: str, reason: str) -> None:
        for o in self.s.open_works_of_claim(rid):
            self.s.exclude_line(o["work_id"], rid, "반려로 제외")
        self.s.set_claim_status(rid, ClaimStatus.반려, Actor.사람, by, "P5 ④", reason)

    # ------------------------------------------------------------ 상태 계산 (P5)
    def _valid_approval(self, rid: str) -> bool:
        c = self.s.claim(rid)
        need = self.s.claim_eval(rid)["required_approver"]
        rows = self.s.q("SELECT w.* FROM work_claim l JOIN work_item w ON w.work_id=l.work_id WHERE l.rebate_id=? "
                        "AND w.kind=? AND w.status=? AND l.result=? AND l.run_id=? AND w.assignee=? AND w.decision IN (?,?)",
                        (rid, str(WorkKind.승인), str(WorkStatus.완료), str(ItemResult.통과), c["judged_run_id"], need,
                         Decision.승인.value, Decision.조건부승인.value))
        for w in rows:
            cds = self.s.q("SELECT w.* FROM work_item w JOIN work_claim l ON l.work_id=w.work_id "
                           "WHERE w.parent_work_id=? AND w.kind=? AND l.rebate_id=? AND w.status != ?",
                           (w["work_id"], str(WorkKind.조건이행), rid, str(WorkStatus.취소)))
            done = all(cd["status"] == WorkStatus.완료 and cd["decision"] == Decision.이행.value for cd in cds)
            if w["decision"] == Decision.승인.value and done:  # 건별 조건(G46)이 붙었으면 이행돼야 유효
                return True
            if cds and done:
                return True
        return False

    def _refresh_status(self) -> None:
        for c in self.s.q("SELECT * FROM claim ORDER BY rebate_id"):
            rid, st = c["rebate_id"], ClaimStatus(c["status"])
            if st in (ClaimStatus.반려, ClaimStatus.접수):
                continue
            works = self.s.open_works_of_claim(rid)
            kinds = set()
            for w in works:
                k = WorkKind(w["kind"])
                if k == WorkKind.채권협의 and is_hold_check(w):
                    continue  # 12/07 B+: 보류 확인은 지급을 막지 않는다 (보류는 이체 때 자동)
                if k == WorkKind.소명요청 and self.s.detail(w["work_id"]).get("조건"):
                    k = WorkKind.조건이행  # 11/30 조건 '소명 회신 제출'의 소명 → 조건이행대기
                if k == WorkKind.에스컬레이션 and w["parent_work_id"]:
                    parent = self.s.work(w["parent_work_id"])
                    if parent["kind"] == WorkKind.채권협의 and is_hold_check(parent):
                        continue  # 보류 확인 기한경과도 지급을 막지 않는다
                    k = WorkKind(parent["kind"])
                kinds.add(k)
            names = ", ".join(w["work_id"] for w in works)
            if st in PAID:
                new = self._paid_status(rid, works)
            else:
                new = next((s for k, s in STATUS_BY_KIND if k in kinds), None)
                if new is None:
                    if self._valid_approval(rid):
                        new = ClaimStatus.지급예정
                    elif st == ClaimStatus.지급실패:
                        continue
                    else:
                        raise StoreError(f"{rid}: 열린 작업도 유효한 승인도 없습니다 (작업 미생성 버그)")
            reason = f"열린 작업: {names}" if names else "열린 작업 0 + 현재 판정에 대한 승인"
            self.s.set_claim_status(rid, new, Actor.시스템, "시스템", "P5", reason)

    # ------------------------------------------------------------ 기타
    def _insert_agency(self, a: Agency) -> None:
        self.s.x("INSERT INTO agency_version VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (a.agency_id, a.valid_from.isoformat(), a.name, a.representative, a.business_reg_no, a.address,
                  a.bank_account, int(a.rebate_eligible), a.source, a.event_id))


RISK_OF = {'입금계좌': '입금계좌 정황'}  # 11/30 소명 질문 유형 → 확인되면 남은 위험에서 빼는 위험 조건


# ------------------------------------------------------------------ 다시 만들기 (S1)

def rebuild(db_path: Path | str = ":memory:", events: Optional[list[Event]] = None,
            ds: Optional[Dataset] = None) -> Store:
    """원본 + 사건 목록으로 DB를 처음부터 다시 만든다. 같은 입력이면 같은 결과."""
    store = Store(db_path)
    proc = Processor(store, ds or load_original(), code_version())
    proc.run(scenario_events() if events is None else events)
    store.processor = proc  # 조회용
    return store
