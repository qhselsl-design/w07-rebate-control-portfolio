"""상태 저장 (SQLite). 판단사항 J13 확정 구조.

- S1 사건 재생형: DB는 원본 CSV + 사건 목록에서 언제든 다시 만드는 결과물이다. 직접 고치지 않는다.
- S2 작업 테이블 통일(work_item) + 종류별 필수 칸 검사(REQUIRED) — 11/18 필수 보완대책
- S3 작업-장려금 다대다(work_claim) + 연결 줄의 판정 번호·건별 결과
- S4 판정 누적(eval_run, claim_eval) + 코드 버전 칸
- S5 AI 결과 별도 테이블(ai_review)
- S6 모든 상태 변화를 audit_log에 한 줄씩. 추가만 허용(트리거로 수정·삭제 차단)
- 상태 변경 함수는 set_claim_status / set_work_status 두 개뿐이고, 상태와 이력을 같은 트랜잭션에 쓴다.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

from .enums import (
    ALLOWED,
    OPEN_WORK,
    PREFIX,
    Actor,
    ClaimStatus,
    ItemResult,
    WorkKind,
    WorkStatus,
)

SCHEMA = """
CREATE TABLE agency_version (
    agency_id TEXT NOT NULL, valid_from TEXT NOT NULL, name TEXT, representative TEXT, business_reg_no TEXT,
    address TEXT, bank_account TEXT, rebate_eligible INTEGER, source TEXT NOT NULL, event_id TEXT
);
CREATE TABLE event (
    seq INTEGER PRIMARY KEY, event_id TEXT NOT NULL UNIQUE, event_type TEXT NOT NULL,
    occurred_at TEXT NOT NULL, received_at TEXT NOT NULL, effective_from TEXT NOT NULL,
    source TEXT NOT NULL, original_ref TEXT NOT NULL, reason TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE claim (
    rebate_id TEXT PRIMARY KEY, agency_id TEXT NOT NULL, period_ym TEXT NOT NULL, sales INTEGER, amount INTEGER NOT NULL,
    orig_status TEXT NOT NULL, orig_approver TEXT, payment_date TEXT,
    status TEXT NOT NULL, judged_run_id TEXT, last_run_id TEXT
);
CREATE TABLE eval_run (
    run_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, biz_date TEXT NOT NULL, basis TEXT NOT NULL,
    code_version TEXT NOT NULL, cleared TEXT NOT NULL, changed INTEGER NOT NULL,
    rule_set TEXT NOT NULL DEFAULT 'RS-001'  -- 12/07 그때 쓰던 부정 정황 규칙 묶음 버전 (2 규칙 검증에서 채택)
);
CREATE TABLE claim_eval (
    run_id TEXT NOT NULL, rebate_id TEXT NOT NULL, group_id TEXT, group_members TEXT NOT NULL, group_sum INTEGER NOT NULL,
    required_approver TEXT NOT NULL, authority_gap INTEGER NOT NULL, overdue_ar INTEGER NOT NULL, flags TEXT NOT NULL,
    PRIMARY KEY (run_id, rebate_id)
);
CREATE TABLE work_item (
    work_id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, assignee TEXT NOT NULL, status TEXT NOT NULL,
    created_event TEXT NOT NULL, created_at TEXT NOT NULL, due_date TEXT,
    parent_work_id TEXT, blocked_by TEXT,
    decision TEXT, decided_by TEXT, decided_at TEXT, decision_event TEXT, condition TEXT, note TEXT,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE work_claim (
    work_id TEXT NOT NULL, rebate_id TEXT NOT NULL, run_id TEXT NOT NULL, result TEXT, result_note TEXT,
    PRIMARY KEY (work_id, rebate_id)
);
CREATE TABLE ai_review (
    ai_id TEXT PRIMARY KEY, work_id TEXT NOT NULL, mode TEXT NOT NULL, model TEXT NOT NULL,
    event_id TEXT NOT NULL, biz_date TEXT NOT NULL, recommendation TEXT NOT NULL, raw_json TEXT NOT NULL,
    source TEXT NOT NULL, verdict TEXT NOT NULL, fact_conf TEXT NOT NULL, rec_conf TEXT NOT NULL,
    facts_json TEXT NOT NULL, verify_json TEXT NOT NULL, input_key TEXT NOT NULL
);
CREATE TABLE ai_finding (
    finding_id TEXT PRIMARY KEY, work_id TEXT NOT NULL, event_id TEXT NOT NULL, biz_date TEXT NOT NULL,
    status TEXT NOT NULL, model TEXT NOT NULL, findings_json TEXT NOT NULL, dropped_json TEXT NOT NULL,
    scope TEXT NOT NULL, facts_json TEXT NOT NULL, input_key TEXT NOT NULL,
    final_json TEXT NOT NULL DEFAULT '{}'  -- 11/23 G46 AI 최종 추천 (코드가 바닥선·처리 상한으로 맞춘 것)
);
CREATE TABLE ai_signal (  -- 11/27 AI 부서 신호 종합 (판단 단위별 결과, 할 일은 각 부서 업무로 자동 전달)
    signal_id TEXT PRIMARY KEY, work_id TEXT NOT NULL, event_id TEXT NOT NULL, biz_date TEXT NOT NULL,
    status TEXT NOT NULL, model TEXT NOT NULL, result_json TEXT NOT NULL, dropped_json TEXT NOT NULL,
    facts_json TEXT NOT NULL, input_key TEXT NOT NULL
);
CREATE TABLE ai_arcard (  -- 11/27 채권 카드 + AI 추천·브리핑 (채권 검토 결정 칸을 미리 채우는 값, 확정은 채권관리팀)
    card_id TEXT PRIMARY KEY, work_id TEXT NOT NULL, event_id TEXT NOT NULL, biz_date TEXT NOT NULL,
    status TEXT NOT NULL, model TEXT NOT NULL, result_json TEXT NOT NULL, dropped_json TEXT NOT NULL,
    facts_json TEXT NOT NULL, input_key TEXT NOT NULL
);
CREATE TABLE payment (
    payment_id TEXT PRIMARY KEY, rebate_id TEXT NOT NULL, amount INTEGER NOT NULL, account TEXT,
    result TEXT NOT NULL, event_id TEXT NOT NULL, biz_date TEXT NOT NULL,
    held INTEGER NOT NULL DEFAULT 0, released INTEGER NOT NULL DEFAULT 0, hold_reason TEXT NOT NULL DEFAULT ''
    -- 12/07 B+: amount(송금) = 장려금 − held(이번 보류) + released(완납으로 풀린 지난 보류)
);
CREATE TABLE audit_log (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT, biz_date TEXT NOT NULL, event_id TEXT NOT NULL,
    actor_type TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    target_type TEXT NOT NULL, target_id TEXT NOT NULL, before TEXT, after TEXT,
    rule TEXT, reason TEXT, ai_id TEXT
);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, '이력은 수정할 수 없습니다'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, '이력은 삭제할 수 없습니다'); END;
CREATE TRIGGER ai_no_update BEFORE UPDATE ON ai_review BEGIN SELECT RAISE(ABORT, 'AI 원본 검토는 수정할 수 없습니다(G32)'); END;
CREATE TRIGGER ai_no_delete BEFORE DELETE ON ai_review BEGIN SELECT RAISE(ABORT, 'AI 원본 검토는 삭제할 수 없습니다(G32)'); END;
CREATE TRIGGER finding_no_update BEFORE UPDATE ON ai_finding BEGIN SELECT RAISE(ABORT, 'AI가 찾은 확인할 점 원본은 수정할 수 없습니다'); END;
CREATE TRIGGER finding_no_delete BEFORE DELETE ON ai_finding BEGIN SELECT RAISE(ABORT, 'AI가 찾은 확인할 점 원본은 삭제할 수 없습니다'); END;
CREATE TRIGGER signal_no_update BEFORE UPDATE ON ai_signal BEGIN SELECT RAISE(ABORT, 'AI 부서 신호 종합 원본은 수정할 수 없습니다'); END;
CREATE TRIGGER signal_no_delete BEFORE DELETE ON ai_signal BEGIN SELECT RAISE(ABORT, 'AI 부서 신호 종합 원본은 삭제할 수 없습니다'); END;
CREATE TRIGGER arcard_no_update BEFORE UPDATE ON ai_arcard BEGIN SELECT RAISE(ABORT, '채권 카드 원본은 수정할 수 없습니다'); END;
CREATE TRIGGER arcard_no_delete BEFORE DELETE ON ai_arcard BEGIN SELECT RAISE(ABORT, '채권 카드 원본은 삭제할 수 없습니다'); END;
CREATE TRIGGER event_no_update BEFORE UPDATE ON event BEGIN SELECT RAISE(ABORT, '사건은 수정할 수 없습니다(취소 사건으로 정정)'); END;
CREATE TRIGGER event_no_delete BEFORE DELETE ON event BEGIN SELECT RAISE(ABORT, '사건은 삭제할 수 없습니다(취소 사건으로 정정)'); END;
"""

# 종류별 필수 칸 (판단사항 §13 ⑩ S2 표). 만들 때 빠지면 저장을 거부한다.
REQUIRED_ON_CREATE = {
    WorkKind.승인: ("assignee", "due_date", "claims"),
    WorkKind.소명요청: ("assignee", "due_date", "detail.reason"),
    WorkKind.채권협의: ("assignee", "due_date", "claims"),  # 상계 검토면 detail.offset, 보류 확인이면 detail.유형 (workflow가 넣음)
    WorkKind.사후검토: ("assignee", "claims", "detail.reason"),
    WorkKind.조건이행: ("assignee", "due_date", "parent_work_id", "condition", "claims"),
    WorkKind.에스컬레이션: ("assignee", "due_date", "parent_work_id", "detail.reason"),
}


class StoreError(ValueError):
    pass


def _d(v: Optional[date]) -> Optional[str]:
    return v.isoformat() if v else None


class Store:
    def __init__(self, path: Path | str = ":memory:") -> None:
        self.path = path
        # 12/10 화면 서버가 연결 받기를 여러 스레드로 나눔 (요청 처리는 web/server.py 잠금으로 한 번에 하나)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.biz_date: Optional[date] = None
        self.event_id: Optional[str] = None
        self.skipped: dict[str, int] = {}
        self.skipped_ids: set[str] = set()

    # ------------------------------------------------------------ 공통
    def q(self, sql: str, args: Iterable = ()) -> list[sqlite3.Row]:
        return self.db.execute(sql, tuple(args)).fetchall()

    def one(self, sql: str, args: Iterable = ()) -> Optional[sqlite3.Row]:
        return self.db.execute(sql, tuple(args)).fetchone()

    def x(self, sql: str, args: Iterable = ()) -> None:
        self.db.execute(sql, tuple(args))

    def begin_event(self, event_id: str, biz_date: date) -> None:
        """사건 하나 = 트랜잭션 하나. 기록 시각은 실제 시계가 아니라 업무일(사건 접수일)이다 (S1)."""
        self.event_id, self.biz_date = event_id, biz_date

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    def close(self) -> None:
        self.db.close()

    def __del__(self) -> None:
        try:
            self.db.close()
        except Exception:
            pass

    def audit(self, actor_type: Actor, actor: str, action: str, target_type: str, target_id: str,
              before=None, after=None, rule: str = "", reason: str = "", ai_id: Optional[str] = None) -> None:
        self.x("INSERT INTO audit_log (biz_date, event_id, actor_type, actor, action, target_type, target_id, before, after,"
               " rule, reason, ai_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (_d(self.biz_date), self.event_id, str(actor_type), actor, action, target_type, target_id,
                None if before is None else str(before), None if after is None else str(after), rule, reason, ai_id))

    def next_id(self, prefix: str, table: str, column: str, width: int = 4) -> str:
        n = self.one(f"SELECT COUNT(*) AS n FROM {table} WHERE {column} LIKE ?", (prefix + "-%",))["n"]
        return f"{prefix}-{n + self.skipped.get(prefix, 0) + 1:0{width}d}"

    def skip_id(self, prefix: str) -> None:
        """번호 하나를 비워 둔다 (12/07: 예외 결재 묶음이 없어져도 뒤 결재 번호를 예전과 같게). 사건 재생마다 같은 자리에서 다시 비운다."""
        n = self.one("SELECT COUNT(*) AS n FROM work_item WHERE work_id LIKE ?", (prefix + "-%",))["n"]
        self.skipped_ids.add(f"{prefix}-{n + self.skipped.get(prefix, 0) + 1:04d}")
        self.skipped[prefix] = self.skipped.get(prefix, 0) + 1

    # ------------------------------------------------------------ 장려금 상태 (상태 변경 함수 1개)
    def set_claim_status(self, rebate_id: str, new: ClaimStatus, actor_type: Actor, actor: str,
                         rule: str = "", reason: str = "") -> bool:
        new = ClaimStatus(new)
        row = self.one("SELECT status FROM claim WHERE rebate_id=?", (rebate_id,))
        old = ClaimStatus(row["status"])
        if old == new:
            return False
        if new not in ALLOWED[old]:
            raise StoreError(f"{rebate_id}: 허용되지 않은 상태 변화 {old} → {new} (P5 허용표)")
        self.x("UPDATE claim SET status=? WHERE rebate_id=?", (str(new), rebate_id))
        self.audit(actor_type, actor, "상태 변경", "장려금", rebate_id, old, new, rule, reason)
        return True

    # ------------------------------------------------------------ 작업 (저장 함수 1개 + 종류별 검사)
    def create_work(self, kind: WorkKind, title: str, assignee: str, claims: list[tuple[str, str]],
                    due_date: Optional[date] = None, parent_work_id: Optional[str] = None,
                    blocked_by: Optional[str] = None, condition: Optional[str] = None,
                    detail: Optional[dict] = None, rule: str = "", reason: str = "") -> str:
        kind = WorkKind(kind)
        detail = detail or {}
        fields = {"assignee": assignee, "due_date": due_date, "claims": claims, "parent_work_id": parent_work_id,
                  "condition": condition}
        missing = []
        for f in REQUIRED_ON_CREATE[kind]:
            if f.startswith("detail."):
                if not detail.get(f[7:]):
                    missing.append(f)
            elif not fields[f]:
                missing.append(f)
        if missing:
            raise StoreError(f"{kind} 작업 생성 거부: 필수 칸 없음 {', '.join(missing)} (J13 S2 규칙표)")
        work_id = self.next_id(PREFIX[kind], "work_item", "work_id")
        self.x("INSERT INTO work_item (work_id, kind, title, assignee, status, created_event, created_at, due_date,"
               " parent_work_id, blocked_by, condition, detail) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
               (work_id, str(kind), title, assignee, str(WorkStatus.열림), self.event_id, _d(self.biz_date),
                _d(due_date), parent_work_id, blocked_by, condition, json.dumps(detail, ensure_ascii=False, sort_keys=True)))
        for rebate_id, run_id in claims:
            self.x("INSERT INTO work_claim (work_id, rebate_id, run_id) VALUES (?,?,?)", (work_id, rebate_id, run_id))
        self.audit(Actor.시스템, "시스템", "작업 생성", "작업", work_id, None, WorkStatus.열림, rule,
                   reason or f"{title} · 담당 {assignee} · {len(claims)}건")
        return work_id

    def set_work_status(self, work_id: str, new: WorkStatus, actor_type: Actor, actor: str,
                        rule: str = "", reason: str = "") -> None:
        new = WorkStatus(new)
        old = WorkStatus(self.work(work_id)["status"])
        if old == new:
            return
        if old not in OPEN_WORK:
            raise StoreError(f"{work_id}: 이미 닫힌 작업({old})의 상태는 바꿀 수 없습니다")
        self.x("UPDATE work_item SET status=? WHERE work_id=?", (str(new), work_id))
        self.audit(actor_type, actor, "작업 상태 변경", "작업", work_id, old, new, rule, reason)

    def reassign(self, work_id: str, to: str, actor_type: Actor, actor: str, rule: str = "", reason: str = "") -> None:
        """작업 담당 변경 (C12 상신: 영업지원팀 → 영업임원). 담당과 이력을 함께 남긴다."""
        w = self.work(work_id)
        if WorkStatus(w["status"]) not in OPEN_WORK:
            raise StoreError(f"{work_id}: 닫힌 작업의 담당은 바꿀 수 없습니다")
        self.x("UPDATE work_item SET assignee=? WHERE work_id=?", (to, work_id))
        self.audit(actor_type, actor, "담당 변경", "작업", work_id, w["assignee"], to, rule, reason)

    def update_work_detail(self, work_id: str, **changes) -> None:
        d = self.detail(work_id)
        d.update(changes)
        self.x("UPDATE work_item SET detail=? WHERE work_id=?", (json.dumps(d, ensure_ascii=False, sort_keys=True), work_id))

    def set_due(self, work_id: str, due: date, reason: str) -> None:
        old = self.work(work_id)["due_date"]
        self.x("UPDATE work_item SET due_date=? WHERE work_id=?", (_d(due), work_id))
        self.audit(Actor.시스템, "시스템", "기한 변경", "작업", work_id, old, _d(due), "", reason)

    def record_decision(self, work_id: str, decision: str, decided_by: str, condition: Optional[str],
                        note: Optional[str], results: dict[str, ItemResult]) -> None:
        self.x("UPDATE work_item SET decision=?, decided_by=?, decided_at=?, decision_event=?, condition=COALESCE(?, condition),"
               " note=? WHERE work_id=?",
               (decision, decided_by, _d(self.biz_date), self.event_id, condition, note, work_id))
        for rebate_id, res in results.items():
            self.x("UPDATE work_claim SET result=?, result_note=? WHERE work_id=? AND rebate_id=?",
                   (str(res), note if res in (ItemResult.보류, ItemResult.반려) else None, work_id, rebate_id))
            self.audit(Actor.사람, decided_by, "건별 결과", "장려금", rebate_id, None, res, "P6",
                       f"{work_id} {decision}" + (f" · {note}" if note and res != ItemResult.통과 else ""))
        self.audit(Actor.사람, decided_by, f"결정: {decision}", "작업", work_id, None, decision, "P6",
                   " · ".join(x for x in (condition and f"조건: {condition}", note) if x))
        self.set_work_status(work_id, WorkStatus.완료, Actor.사람, decided_by, "P6", decision)

    def add_line(self, work_id: str, rebate_id: str, run_id: str, reason: str) -> None:
        """결정 전 작업에 건을 더한다(제외됐던 건이면 다시 넣음)."""
        if self.one("SELECT 1 FROM work_claim WHERE work_id=? AND rebate_id=?", (work_id, rebate_id)):
            self.x("UPDATE work_claim SET run_id=?, result=NULL, result_note=NULL WHERE work_id=? AND rebate_id=?",
                   (run_id, work_id, rebate_id))
        else:
            self.x("INSERT INTO work_claim (work_id, rebate_id, run_id) VALUES (?,?,?)", (work_id, rebate_id, run_id))
        self.audit(Actor.시스템, "시스템", "작업에 추가", "장려금", rebate_id, None, work_id, "", reason)

    def exclude_line(self, work_id: str, rebate_id: str, reason: str) -> None:
        self.x("UPDATE work_claim SET result=?, result_note=? WHERE work_id=? AND rebate_id=?",
               (str(ItemResult.제외), reason, work_id, rebate_id))
        self.audit(Actor.시스템, "시스템", "작업에서 제외", "장려금", rebate_id, work_id, ItemResult.제외, "", reason)
        if not self.active_lines(work_id):
            self.set_work_status(work_id, WorkStatus.취소, Actor.시스템, "시스템", "", "남은 건 없음 → 취소")

    # ------------------------------------------------------------ 조회
    def work(self, work_id: str) -> sqlite3.Row:
        row = self.one("SELECT * FROM work_item WHERE work_id=?", (work_id,))
        if row is None:
            raise StoreError(f"작업 {work_id}이(가) 없습니다")
        return row

    def detail(self, work_id: str) -> dict:
        return json.loads(self.work(work_id)["detail"])

    def active_lines(self, work_id: str) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM work_claim WHERE work_id=? AND (result IS NULL OR result != ?) ORDER BY rebate_id",
                      (work_id, str(ItemResult.제외)))

    def open_works_of_claim(self, rebate_id: str) -> list[sqlite3.Row]:
        marks = ",".join("?" * len(OPEN_WORK))
        return self.q(f"SELECT w.* FROM work_item w JOIN work_claim l ON l.work_id=w.work_id "
                      f"WHERE l.rebate_id=? AND (l.result IS NULL OR l.result != ?) AND w.status IN ({marks}) "
                      f"ORDER BY w.work_id", (rebate_id, str(ItemResult.제외), *map(str, OPEN_WORK)))

    def open_works(self) -> list[sqlite3.Row]:
        marks = ",".join("?" * len(OPEN_WORK))
        return self.q(f"SELECT * FROM work_item WHERE status IN ({marks}) ORDER BY work_id", tuple(map(str, OPEN_WORK)))

    def claim(self, rebate_id: str) -> sqlite3.Row:
        row = self.one("SELECT * FROM claim WHERE rebate_id=?", (rebate_id,))
        if row is None:
            raise StoreError(f"장려금 {rebate_id}이(가) 없습니다")
        return row

    def claim_eval(self, rebate_id: str, run_id: Optional[str] = None) -> sqlite3.Row:
        run_id = run_id or self.claim(rebate_id)["last_run_id"]
        return self.one("SELECT * FROM claim_eval WHERE run_id=? AND rebate_id=?", (run_id, rebate_id))

    def dump(self) -> dict[str, list[tuple]]:
        """두 번 만들기 동일 검사용: 모든 테이블 내용을 정렬된 튜플로."""
        out = {}
        for (name,) in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            out[name] = sorted(tuple(r) for r in self.db.execute(f"SELECT * FROM {name}"))
        return out
