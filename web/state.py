"""화면이 쓰는 현재 상태 (사건 목록 → 다시 만든 Store).

화면은 판단하지 않는다. 사건을 session.submit으로 넘기고, 다시 만든 Store를 읽기만 한다 (app.py와 같은 원칙).
Store는 사건이 바뀔 때만 다시 만들고, 그 사이에는 메모리에 둔다.
서버는 연결 받기만 여러 스레드로 나누고 요청 처리는 한 번에 하나씩(web/server.py 잠금)이라 sqlite 연결을 동시에 쓰지 않는다.
"""
from __future__ import annotations

import threading
from datetime import date

from w07 import session, ui

_lock = threading.RLock()
_cache: dict = {"key": None, "store": None, "names": {}, "agencies": {}}


def _key() -> tuple:
    evs = session.current_events()
    return len(evs), (evs[-1].event_id if evs else "")


def _index(s) -> None:
    """대리점 이름·현재 정보 (정정 반영, 업무일 기준). ui.NAMES도 채워 ui.readable이 번호를 이름으로 바꾸게 한다."""
    today = s.processor.today
    names, agencies = {}, {}
    for a in sorted(list(session.dataset().agencies) + list(s.processor.corrections), key=lambda a: a.valid_from):
        if a.valid_from <= today:
            names[a.agency_id] = a.name
            agencies[a.agency_id] = a
    ui.NAMES.clear()
    ui.NAMES.update(names)
    ui.GROUPS.clear()
    for g in s.q("SELECT group_id, group_members FROM claim_eval WHERE group_id IS NOT NULL ORDER BY run_id"):
        mem = [m.strip() for m in (g["group_members"] or "").split(",") if m.strip()]
        if mem:
            ui.GROUPS[g["group_id"]] = names.get(mem[0], mem[0]) + (f" 외 {len(mem) - 1}곳" if len(mem) > 1 else "")
    ui.REBATES.clear()
    for r in s.q("SELECT rebate_id, agency_id, period_ym, amount FROM claim"):
        ui.REBATES[r["rebate_id"]] = f'{names.get(r["agency_id"], r["agency_id"])} {int(r["period_ym"][5:])}월분({ui.man(r["amount"])})'
    ui.DEPOSITS.clear()
    for d in session.dataset().deposits:
        ui.DEPOSITS[d.deposit_id] = f"{d.deposit_date.month}/{d.deposit_date.day} {ui.man(d.amount)}"
    ui.WORKS.clear()
    for w in s.q("SELECT * FROM work_item"):
        ui.WORKS[w["work_id"]] = ui.ref_label(w, names)
    from w07 import rollforward
    rollforward.set_live(s)  # 증감표에 7월 이후 시연 중 생긴 일(지급·상계·입금)을 넣는다 (app.py와 같게)
    _cache["names"], _cache["agencies"] = names, agencies


def store():
    with _lock:
        k = _key()
        if _cache["key"] != k:
            s = session.build()
            _cache.update(key=k, store=s)
            _index(s)
        return _cache["store"]


def names() -> dict:
    store()
    return _cache["names"]


def agencies() -> dict:
    store()
    return _cache["agencies"]


def today() -> date:
    return store().processor.today


def submit(event_type, payload: dict, ref: str, reason: str, role: str, **kw):
    """사건 접수. 거부되면 session.SubmitError (아무것도 기록하지 않음)."""
    with _lock:
        s, ev = session.submit(event_type, payload, ref, reason, role=role, **kw)
        _cache.update(key=_key(), store=s)
        _index(s)
        return s, ev


def reset():
    with _lock:
        moved = session.reset()
        _cache["key"] = None
        store()
        return moved
