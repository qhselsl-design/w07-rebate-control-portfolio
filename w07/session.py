"""시연 세션: 사건 입력 → 미리 재생해 검사 → 통과하면 세션 파일에 한 줄 추가 (P3).

터미널 명령(w07cli.py)과 화면(app.py)이 같은 함수를 쓴다. 검사·기록 규칙이 두 곳에서 달라지지 않게 하기 위해서다.
"""
from __future__ import annotations

import csv
import json
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from . import config
from .enums import EventType
from .loader import load_original
from .models import Event
from .store import Store, StoreError
from .workflow import WorkflowError, rebuild, scenario_events

SESSION_COLUMNS = ("event_id", "event_type", "occurred_at", "received_at", "effective_from",
                   "source", "original_ref", "reason", "payload")


class SubmitError(ValueError):
    """입력이 거부됨 (세션 파일에 기록하지 않음)."""


_DS = None


def dataset():
    global _DS
    if _DS is None:
        _DS = load_original()
    return _DS


def current_events() -> list[Event]:
    return scenario_events()


def build(events: Optional[list[Event]] = None) -> Store:
    return rebuild(":memory:", events=current_events() if events is None else events, ds=dataset())


def clean(value, name: str) -> str:
    value = "" if value is None else str(value).strip()
    if "|" in value or "\n" in value or "\r" in value:
        raise SubmitError(f"{name}에 '|'나 줄바꿈을 쓸 수 없습니다 (P3)")
    return value


def new_event_id(events: list[Event], received: date) -> str:
    prefix = f"EV-{received:%Y%m%d}-"
    n = sum(e.event_id.startswith(prefix) for e in events)
    return f"{prefix}{n + 1:03d}"


def submit(event_type: EventType, payload: dict, original_ref: str, reason: str,
           occurred: Optional[date] = None, effective: Optional[date] = None,
           received: Optional[date] = None) -> tuple[Store, Event]:
    """새 사건을 붙여 다시 만들어 보고, 성공하면 세션 파일에 한 줄 추가한다. 실패하면 SubmitError."""
    events = current_events()
    today = build(events).processor.today
    received = received or today
    ev = Event(
        event_id=new_event_id(events, received), event_type=event_type.value,
        occurred_at=occurred or received, received_at=received, effective_from=effective or received,
        source="모의", original_ref=clean(original_ref, "original_ref"), reason=clean(reason, "reason"),
        payload={k: clean(v, k) for k, v in payload.items() if v not in (None, "")},
    )
    if ev.occurred_at > ev.received_at:
        raise SubmitError(f"발생일({ev.occurred_at})이 접수일({ev.received_at})보다 늦습니다")
    try:
        after = build(events + [ev])
    except (WorkflowError, StoreError, ValueError) as e:
        raise SubmitError(str(e)) from None

    config.SESSION_DIR.mkdir(parents=True, exist_ok=True)
    new_file = not config.SESSION_FILE.exists()
    row = {"event_id": ev.event_id, "event_type": ev.event_type, "occurred_at": ev.occurred_at.isoformat(),
           "received_at": ev.received_at.isoformat(), "effective_from": ev.effective_from.isoformat(),
           "source": ev.source, "original_ref": ev.original_ref, "reason": ev.reason,
           "payload": json.dumps(ev.payload, ensure_ascii=False, sort_keys=True)}
    with open(config.SESSION_FILE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=SESSION_COLUMNS, delimiter="|", lineterminator="\n")
        if new_file:
            w.writeheader()
        w.writerow(row)
    save_db(after)
    return after, ev


def save_db(store: Store) -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.DB_PATH.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    dst = sqlite3.connect(tmp)
    store.db.backup(dst)
    dst.close()
    tmp.replace(config.DB_PATH)


def reset() -> Optional[Path]:
    """세션 사건을 _archive로 옮기고(지우지 않음) 처음 상태로. 옮긴 파일 경로를 돌려준다."""
    moved = None
    if config.SESSION_FILE.exists():
        arch = config.SESSION_DIR / "_archive"
        arch.mkdir(parents=True, exist_ok=True)
        moved = arch / f"session_events_{datetime.now():%Y%m%d-%H%M%S}.csv"  # 파일 이름에만 실제 시각
        shutil.move(str(config.SESSION_FILE), moved)
    save_db(build())
    return moved


@dataclass
class Effects:
    """사건 하나가 바꾼 것 요약 (화면·터미널 공용)."""

    event_id: str
    other: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)
    works: list[str] = field(default_factory=list)
    claims: list[str] = field(default_factory=list)
    lines: int = 0


def _ids(ids: list[str]) -> str:
    return ", ".join(ids[:6]) + (f" 외 {len(ids) - 6}건" if len(ids) > 6 else "")


def effects(store: Store, event_id: str) -> Effects:
    rows = store.q("SELECT * FROM audit_log WHERE event_id=? ORDER BY log_id", (event_id,))
    out = Effects(event_id, lines=len(rows))
    claim_rows = [r for r in rows if r["action"] == "상태 변경"]
    work_rows = [r for r in rows if r["target_type"] == "작업"]
    item_rows = [r for r in rows if r["action"] == "건별 결과"]
    for r in rows:
        if r in claim_rows or r in work_rows or r in item_rows or r["action"].startswith("사건 접수"):
            continue
        out.other.append(f"[{r['actor_type']}·{r['actor']}] {r['action']} {r['target_id']}"
                         + (f" · {r['reason']}" if r["reason"] else ""))
    by_result: dict[str, list[str]] = {}
    for r in item_rows:
        by_result.setdefault(r["after"], []).append(r["target_id"])
    for res, ids in by_result.items():
        out.items.append(f"[사람·{item_rows[0]['actor']}] 건별 결과 {res} {len(ids)}건 ({_ids(ids)})")
    for r in work_rows:
        w = store.work(r["target_id"])
        change = f"{r['before'] or ''} → {r['after']}" if r["after"] else ""
        out.works.append(f"[{r['actor_type']}·{r['actor']}] {r['action']} {w['work_id']} · {w['title']} {change}"
                         + (f"  ({r['reason'][:80]})" if r["reason"] and r["action"] != "작업 생성" else ""))
    agg: dict[tuple, list[str]] = {}
    for r in claim_rows:
        agg.setdefault((r["before"], r["after"]), []).append(r["target_id"])
    for (b, a), ids in agg.items():
        out.claims.append(f"{b} → {a}: {len(ids)}건 ({_ids(ids)})")
    return out
