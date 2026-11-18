"""W07 지급통제 터미널 시연 명령 (11/19 초안 영상용).

원칙
- DB는 원본 CSV + 사건 목록(data/scenario/*.csv + data/session/session_events.csv)에서 매번 다시 만든다(S1).
- 입력 명령은 새 사건을 붙여 먼저 다시 만들어 보고, 통과할 때만 세션 파일에 한 줄 추가한다(P3).
- 장려금 상태를 직접 바꾸는 명령은 없다. 결정·정정·회신·은행회신·날짜진행 사건만 넣는다(P5 ⑤).

사용 예 (PYTHONUTF8=1 권장)
    python w07cli.py reset                      # 세션 사건을 보관 폴더로 옮기고 처음 상태로
    python w07cli.py status                     # 업무일, 장려금 상태별 건수
    python w07cli.py queue                      # 예외 큐(열린 작업, 기한순 → 금액순)
    python w07cli.py show AP-0003               # 작업 상세: 연결 건, 판정 근거, AI 1차 검토
    python w07cli.py decide AP-0003             # 결정 입력 (빠진 값은 물어봄)
    python w07cli.py decide AP-0001 --decision 승인 --by 영업지원팀 --yes
    python w07cli.py correct D-037 --account "국민 555-00-000037" --occurred 2026-06-15 --effective 2026-06-20
    python w07cli.py reply IQ-0001 --text "동일 대표 별도 법인, 주소는 공동 창고"
    python w07cli.py bank RB-00018 --result 성공
    python w07cli.py advance 2026-07-09
    python w07cli.py claim RB-00180             # 장려금 한 건의 상태·판정·작업·이력
    python w07cli.py history -n 30              # 이력(행위자 종류: 시스템/AI/사람)
    python w07cli.py rebuild                    # data/w07.db 파일로 저장(DB 도구로 열어 보기용)
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sqlite3
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path

from w07 import config
from w07.enums import DECISIONS_BY_KIND, OPEN_WORK, ClaimStatus, EventType, WorkKind, WorkStatus
from w07.loader import load_original
from w07.models import Event
from w07.store import StoreError
from w07.workflow import WorkflowError, allowed_decisions, rebuild, scenario_events

SESSION_COLUMNS = ("event_id", "event_type", "occurred_at", "received_at", "effective_from",
                   "source", "original_ref", "reason", "payload")


# ------------------------------------------------------------------ 출력 도우미

def width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def pad(s, w: int, right: bool = False) -> str:
    s = "" if s is None else str(s)
    while width(s) > w and len(s) > 1:
        s = s[:-2] + "…"
    gap = " " * max(0, w - width(s))
    return gap + s if right else s + gap


def table(headers: list[str], rows: list[list], widths: list[int], right: set[int] = frozenset()) -> None:
    print("  ".join(pad(h, w, i in right) for i, (h, w) in enumerate(zip(headers, widths))))
    print("  ".join("-" * w for w in widths))
    for r in rows:
        print("  ".join(pad(v, w, i in right) for i, (v, w) in enumerate(zip(r, widths))))


def won(n) -> str:
    return f"{int(n or 0):,}"


def title(s: str) -> None:
    print(f"\n■ {s}")


# ------------------------------------------------------------------ 사건·DB

_DS = None


def dataset():
    global _DS
    if _DS is None:
        _DS = load_original()
    return _DS


def current_events() -> list[Event]:
    return scenario_events()


def build(events=None):
    return rebuild(":memory:", events=current_events() if events is None else events, ds=dataset())


def clean(value: str, name: str) -> str:
    value = "" if value is None else str(value).strip()
    if "|" in value or "\n" in value or "\r" in value:
        raise SystemExit(f"오류: {name}에 '|'나 줄바꿈을 쓸 수 없습니다 (P3)")
    return value


def new_event_id(events: list[Event], received: date) -> str:
    prefix = f"EV-{received:%Y%m%d}-"
    n = sum(e.event_id.startswith(prefix) for e in events)
    return f"{prefix}{n + 1:03d}"


def submit(event_type: EventType, payload: dict, original_ref: str, reason: str,
           occurred: date | None = None, effective: date | None = None, received: date | None = None) -> None:
    """새 사건을 붙여 다시 만들어 보고, 성공하면 세션 파일에 한 줄 추가한다."""
    events = current_events()
    store = build(events)
    today = store.processor.today
    received = received or today
    ev = Event(
        event_id=new_event_id(events, received), event_type=event_type.value,
        occurred_at=occurred or received, received_at=received, effective_from=effective or received,
        source="모의", original_ref=clean(original_ref, "original_ref"), reason=clean(reason, "reason"),
        payload={k: clean(v, k) for k, v in payload.items() if v not in (None, "")},
    )
    if ev.occurred_at > ev.received_at:
        raise SystemExit(f"오류: 발생일({ev.occurred_at})이 접수일({ev.received_at})보다 늦습니다")
    try:
        after = build(events + [ev])
    except (WorkflowError, StoreError, ValueError) as e:
        raise SystemExit(f"거부: {e}\n(세션 파일에 기록하지 않았습니다)") from None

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
    print(f"기록: {ev.event_id} {ev.event_type} (접수 {ev.received_at}) → {config.SESSION_FILE.relative_to(config.APP_DIR)}")
    show_event_effects(after, ev.event_id)


def save_db(store) -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.DB_PATH.with_suffix(".tmp")
    if tmp.exists():
        tmp.unlink()
    dst = sqlite3.connect(tmp)
    store.db.backup(dst)
    dst.close()
    tmp.replace(config.DB_PATH)


def show_event_effects(store, event_id: str) -> None:
    rows = store.q("SELECT * FROM audit_log WHERE event_id=? ORDER BY log_id", (event_id,))
    claim_changes = [r for r in rows if r["action"] == "상태 변경"]
    work_rows = [r for r in rows if r["target_type"] == "작업"]
    items = [r for r in rows if r["action"] == "건별 결과"]
    other = [r for r in rows if r not in claim_changes and r not in work_rows and r not in items]
    if other or items:
        title("처리 내용")
        for r in other:
            print(f"  [{r['actor_type']}·{r['actor']}] {r['action']} {r['target_id']} {('· ' + r['reason']) if r['reason'] else ''}")
        by_result = {}
        for r in items:
            by_result.setdefault(r["after"], []).append(r["target_id"])
        for res, ids in by_result.items():
            shown = ", ".join(ids[:6]) + (f" 외 {len(ids) - 6}건" if len(ids) > 6 else "")
            print(f"  [사람·{items[0]['actor']}] 건별 결과 {res} {len(ids)}건 ({shown})")
    if work_rows:
        title("작업 변화")
        for r in work_rows:
            w = store.work(r["target_id"])
            change = f"{r['before'] or ''} → {r['after']}" if r["after"] else ""
            print(f"  [{r['actor_type']}·{r['actor']}] {r['action']} {w['work_id']} · {w['title']} {change}"
                  + (f"  ({r['reason'][:80]})" if r["reason"] and r["action"] != "작업 생성" else ""))
    if claim_changes:
        title(f"장려금 상태 변화 {len(claim_changes)}건")
        agg = {}
        for r in claim_changes:
            agg.setdefault((r["before"], r["after"]), []).append(r["target_id"])
        for (b, a), ids in agg.items():
            shown = ", ".join(ids[:6]) + (f" 외 {len(ids) - 6}건" if len(ids) > 6 else "")
            print(f"  {b} → {a}: {len(ids)}건 ({shown})")
    print(f"\n이력 {len(rows)}줄 추가 (사건 {event_id})")


# ------------------------------------------------------------------ 조회 명령

def cmd_status(a) -> None:
    s = build()
    p = s.processor
    title(f"업무일 {p.today} · 사건 {s.one('SELECT COUNT(*) n FROM event')['n']}건 · 판정 실행 "
          f"{s.one('SELECT COUNT(*) n FROM eval_run')['n']}회")
    rows = s.q("SELECT period_ym, status, COUNT(*) n, SUM(amount) amt FROM claim WHERE period_ym >= ? "
               "GROUP BY period_ym, status ORDER BY period_ym, status", (a.period or "0000",))
    order = {st.value: i for i, st in enumerate(ClaimStatus)}
    rows = sorted(rows, key=lambda r: (r["period_ym"], order[r["status"]]))
    table(["귀속월", "상태", "건수", "금액"], [[r["period_ym"], r["status"], r["n"], won(r["amt"])] for r in rows],
          [7, 12, 5, 14], {2, 3})
    opened = s.open_works()
    by = {}
    for w in opened:
        by[w["kind"]] = by.get(w["kind"], 0) + 1
    print(f"\n열린 작업 {len(opened)}건: " + ", ".join(f"{k} {v}" for k, v in by.items()))
    actors = s.q("SELECT actor_type, COUNT(*) n FROM audit_log GROUP BY actor_type")
    print("이력: " + ", ".join(f"{r['actor_type']} {r['n']}줄" for r in actors))
    decisions = s.one("SELECT COUNT(*) n FROM event WHERE event_type=?", (EventType.작업결정.value,))["n"]
    print(f"사람 결정 {decisions}번")


def work_amount(s, work_id: str) -> tuple[int, int]:
    r = s.one("SELECT COUNT(*) n, COALESCE(SUM(c.amount),0) amt FROM work_claim l JOIN claim c ON c.rebate_id=l.rebate_id "
              "WHERE l.work_id=? AND (l.result IS NULL OR l.result != '제외')", (work_id,))
    return r["n"], r["amt"]


def ai_of(s, work_id: str):
    return s.one("SELECT * FROM ai_review WHERE work_id=? ORDER BY ai_id DESC LIMIT 1", (work_id,))


def cmd_queue(a) -> None:
    s = build()
    works = s.q("SELECT * FROM work_item ORDER BY work_id") if a.all else s.open_works()
    rows = []
    for w in works:
        n, amt = work_amount(s, w["work_id"])
        r = ai_of(s, w["work_id"])
        rows.append((w["due_date"] or "9999", -amt, w, n, amt, r["recommendation"] if r else ""))
    rows.sort(key=lambda t: (t[0], t[1], t[2]["work_id"]))  # T6: 기한 빠른 순 → 금액 큰 순
    title(f"{'전체 작업' if a.all else '예외 큐 (열린 작업)'} · 업무일 {s.processor.today} · {len(rows)}건")
    table(["작업", "제목", "담당", "건수", "금액", "기한", "상태", "AI 추천"],
          [[w["work_id"], w["title"], w["assignee"], n, won(amt), w["due_date"] or "-", w["status"], rec]
           for _, _, w, n, amt, rec in rows],
          [7, 44, 10, 4, 12, 10, 8, 10], {3, 4})
    if not a.all:
        print("\n상세: python w07cli.py show <작업ID>   결정: python w07cli.py decide <작업ID>")


def cmd_show(a) -> None:
    s = build()
    w = s.work(a.work_id)
    d = json.loads(w["detail"])
    title(f"{w['work_id']} · {w['title']}")
    print(f"  종류 {w['kind']} · 담당 {w['assignee']} · 상태 {w['status']} · 기한 {w['due_date'] or '-'} · "
          f"생성 {w['created_at']} ({w['created_event']})")
    if w["parent_work_id"]:
        print(f"  상위 작업 {w['parent_work_id']}")
    if w["decision"]:
        print(f"  결정 {w['decision']} · {w['decided_by']} · {w['decided_at']} ({w['decision_event']})"
              + (f" · 조건: {w['condition']}" if w["condition"] else "") + (f" · 사유: {w['note']}" if w["note"] else ""))
    elif w["condition"]:
        print(f"  조건: {w['condition']}")
    lines = s.q("SELECT l.*, c.agency_id, c.amount, c.status, c.judged_run_id FROM work_claim l "
                "JOIN claim c ON c.rebate_id=l.rebate_id WHERE l.work_id=? ORDER BY l.rebate_id", (w["work_id"],))
    title(f"연결 건 {len(lines)}건 (합계 {won(sum(l['amount'] for l in lines if l['result'] != '제외'))}원)")
    rows = []
    for l in lines:
        e = s.claim_eval(l["rebate_id"], l["run_id"])
        stale = " (판정 바뀜)" if l["run_id"] != l["judged_run_id"] and l["result"] != "제외" else ""
        rows.append([l["rebate_id"], l["agency_id"], won(l["amount"]), e["group_id"] or "-", won(e["group_sum"]),
                     e["required_approver"], e["flags"] or "-", l["status"], (l["result"] or "") + stale])
    table(["장려금", "대리점", "금액", "그룹", "그룹 합산", "필요 승인권자", "판정 표시", "현재 상태", "건별 결과"], rows,
          [8, 6, 10, 5, 10, 13, 60, 12, 14], {2, 4})
    groups = sorted({s.claim_eval(l["rebate_id"], l["run_id"])["group_id"] for l in lines} - {None})
    proc = s.processor
    for gid in groups:
        period = lines[0]["rebate_id"] and s.claim(lines[0]["rebate_id"])["period_ym"]
        g = next((g for g in proc.result.groups_by_period.get(period, []) if g.group_id == gid), None)
        if g:
            title(f"{gid} 연결 근거 ({period} 말일 기준 마스터, R1·R2)")
            for l in g.links:
                if "R9" in " ".join(l.matched):
                    print(f"  {l.a} ↔ {l.b}: 식별정보 변경으로 일치는 줄었지만 소명 전까지 연결 유지 (R9)")
                else:
                    print(f"  {l.a} ↔ {l.b}: {' + '.join(l.matched)} 일치")
    if any(k for k in d if k not in ("건수", "합계")):
        title("상세")
        for k, v in d.items():
            if k in ("건수", "합계"):
                continue
            if k == "offset":
                print("  대리점별 상계 계산 (R7):")
                table(["대리점", "장려금", "90일초과연체", "상계가능", "상계후지급"],
                      [[aid, won(x["장려금"]), won(x["90일초과연체"]), won(x["상계가능"]), won(x["상계후지급"])]
                       for aid, x in v.items()], [6, 12, 14, 12, 12], {1, 2, 3, 4})
            elif isinstance(v, dict):
                print(f"  {k}:")
                for kk, vv in v.items():
                    print(f"    {kk}: {vv}")
            elif isinstance(v, list):
                print(f"  {k}:")
                for x in v:
                    print(f"    - {x}")
            else:
                print(f"  {k}: {v}")
    r = ai_of(s, w["work_id"])
    if r:
        j = json.loads(r["raw_json"])
        title(f"AI 1차 검토 ({r['mode']} · {r['model']}) — 추천만, 결정은 사람")
        print(f"  추천: {j['recommendation']} (확신 {j['confidence']})")
        print(f"  요약: {j['summary']}")
        print(f"  근거 규칙: {', '.join(j['rules'])}")
        for e in j["evidence"]:
            print(f"    - {e}")
        if j["missing_info"]:
            print(f"  부족한 정보: {', '.join(j['missing_info'])}")
    kids = s.q("SELECT work_id, kind, title, status FROM work_item WHERE parent_work_id=? ORDER BY work_id", (w["work_id"],))
    if kids:
        title("이어진 작업")
        for k in kids:
            print(f"  {k['work_id']} {k['kind']} · {k['title']} · {k['status']}")
    if WorkStatus(w["status"]) in OPEN_WORK:
        ok = " / ".join(x.value for x in allowed_decisions(w))
        print(f"\n결정: python w07cli.py decide {w['work_id']}   (가능한 결정: {ok})")


def cmd_claim(a) -> None:
    s = build()
    c = s.claim(a.rebate_id)
    e = s.claim_eval(a.rebate_id)
    title(f"{c['rebate_id']} · {c['agency_id']} · {c['period_ym']} · {won(c['amount'])}원 · 상태 {c['status']}")
    print(f"  원본: {c['orig_status']} / 승인자 {c['orig_approver'] or '-'} / 지급일 {c['payment_date'] or '-'}")
    print(f"  현재 판정 {c['judged_run_id']} (최근 실행 {c['last_run_id']}): 그룹 {e['group_id'] or '없음'} "
          f"({e['group_members']}) 합산 {won(e['group_sum'])}원 → {e['required_approver']}"
          f"{' · 권한 미달 승인' if e['authority_gap'] else ''}"
          f"{' · 90일초과 ' + won(e['overdue_ar']) + '원' if e['overdue_ar'] else ''}")
    print(f"  판정 표시: {e['flags'] or '없음'}")
    hist = s.q("SELECT e.run_id, e.group_members, e.group_sum, e.required_approver, e.flags FROM claim_eval e "
               "WHERE e.rebate_id=? ORDER BY e.run_id", (a.rebate_id,))
    if len(hist) > 1:
        title("판정 실행별 변화 (S4)")
        prev = None
        for h in hist:
            key = (h["group_members"], h["group_sum"], h["required_approver"], h["flags"])
            mark = "" if prev is None or key == prev else "  ← 바뀜"
            print(f"  {h['run_id']}: ({h['group_members']}) {won(h['group_sum'])} {h['required_approver']} [{h['flags']}]{mark}")
            prev = key
    works = s.q("SELECT w.work_id, w.kind, w.title, w.status, l.result, l.run_id FROM work_claim l JOIN work_item w "
                "ON w.work_id=l.work_id WHERE l.rebate_id=? ORDER BY w.work_id", (a.rebate_id,))
    if works:
        title("연결 작업")
        for w in works:
            print(f"  {w['work_id']} {w['kind']} · {w['title']} · {w['status']} · 건별 결과 {w['result'] or '-'} · 판정 {w['run_id']}")
    title("이력")
    print_audit(s.q("SELECT * FROM audit_log WHERE target_id=? OR (target_type='작업' AND target_id IN "
                    "(SELECT work_id FROM work_claim WHERE rebate_id=?)) ORDER BY log_id", (a.rebate_id, a.rebate_id)))


def print_audit(rows) -> None:
    table(["#", "업무일", "사건", "행위자", "행동", "대상", "전 → 후", "근거", "사유"],
          [[r["log_id"], r["biz_date"], r["event_id"], f"{r['actor_type']}·{r['actor']}", r["action"], r["target_id"],
            f"{r['before'] or ''} → {r['after'] or ''}" if (r["before"] or r["after"]) else "", r["rule"], r["reason"]]
           for r in rows],
          [4, 10, 15, 16, 12, 9, 22, 6, 50], {0})


def cmd_history(a) -> None:
    s = build()
    where, args = [], []
    if a.target:
        where.append("target_id=?")
        args.append(a.target)
    if a.event:
        where.append("event_id=?")
        args.append(a.event)
    if a.actor:
        where.append("actor_type=?")
        args.append(a.actor)
    if not a.load:
        where.append("action != '원본 적재'")
    sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "")
    rows = s.q(f"SELECT * FROM ({sql} ORDER BY log_id DESC LIMIT ?) ORDER BY log_id", (*args, a.n))
    title(f"이력 (최근 {len(rows)}줄, 추가만 가능·수정 불가)")
    print_audit(rows)


def cmd_rebuild(a) -> None:
    s = build()
    save_db(s)
    print(f"다시 만들기 완료: {config.DB_PATH.relative_to(config.APP_DIR)} (사건 {s.one('SELECT COUNT(*) n FROM event')['n']}건, "
          f"업무일 {s.processor.today})")


def cmd_reset(a) -> None:
    if config.SESSION_FILE.exists():
        arch = config.SESSION_DIR / "_archive"
        arch.mkdir(parents=True, exist_ok=True)
        dst = arch / f"session_events_{datetime.now():%Y%m%d-%H%M%S}.csv"  # 파일 이름에만 실제 시각 사용
        shutil.move(str(config.SESSION_FILE), dst)
        print(f"세션 사건 보관: {dst.relative_to(config.APP_DIR)} (지우지 않음, P3)")
    s = build()
    save_db(s)
    print(f"초기화 완료: 원본 적재 + 준비 시나리오 사건만 반영, 업무일 {s.processor.today}")
    show_event_effects(s, "EV-20260701-001") if a.verbose else None


# ------------------------------------------------------------------ 입력 명령

def ask(prompt: str, default: str = "") -> str:
    if not sys.stdin.isatty():
        raise SystemExit(f"오류: '{prompt}' 값이 필요합니다 (옵션으로 넘기세요)")
    try:
        v = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    except EOFError:
        raise SystemExit(f"\n오류: '{prompt}' 값이 필요합니다 (옵션으로 넘기세요)") from None
    return v or default


def cmd_decide(a) -> None:
    s = build()
    w = s.work(a.work_id)
    kind = WorkKind(w["kind"])
    if WorkStatus(w["status"]) not in OPEN_WORK:
        raise SystemExit(f"오류: {w['work_id']}은(는) 이미 닫힌 작업입니다({w['status']})")
    choices = [d.value for d in allowed_decisions(w)]
    n, amt = work_amount(s, w["work_id"])
    print(f"{w['work_id']} · {w['title']} · 담당 {w['assignee']} · {n}건 {won(amt)}원")
    r = ai_of(s, w["work_id"])
    if r:
        print(f"AI 1차 검토(가짜): {r['recommendation']} — {json.loads(r['raw_json'])['summary']}")
    decision = a.decision
    if not decision:
        for i, c in enumerate(choices, 1):
            print(f"  {i}. {c}")
        v = ask("결정 번호 또는 이름")
        decision = choices[int(v) - 1] if v.isdigit() and 0 < int(v) <= len(choices) else v
    by = a.by or ask("결정자 역할", w["assignee"])
    items = a.items
    if kind in (WorkKind.승인, WorkKind.채권협의) and items is None:
        if sys.stdin.isatty() and not a.yes:
            items = ask("건별 결과 (예: RB-00120=보류;*=통과, 비우면 전부 같은 결과)")
        else:
            items = ""
    if kind in (WorkKind.승인, WorkKind.채권협의) and not items and not a.yes:
        res = "반려" if decision == "반려" else "통과"
        if ask(f"{n}건 {won(amt)}원 모두 '{res}'로 기록합니다. 계속할까요? (y/n)", "n").lower() != "y":
            raise SystemExit("취소했습니다")
    # --yes면 묻지 않는다. 빠진 값은 처리기의 P6 검사가 이유와 함께 거부한다(시연의 거부 장면).
    condition = a.condition
    if decision == "조건부 승인" and not condition and not a.yes:
        condition = ask("조건 (예: 채권관리팀 협의 완료 후 지급)")
    note = a.note
    needs_note = decision in ("반려", "인정", "불인정", "미이행", "관계 해소 상신", "관계 해소 확인", "관계 해소 불인정") or any(x in (items or "") for x in ("보류", "반려"))
    if note is None and not a.yes:
        note = ask("사유" + (" (필수)" if needs_note else " (선택)"))
    payload = {"work_id": w["work_id"], "decision": decision, "decided_by": by, "items": items or "",
               "condition": condition or "", "note": note or "", "extend_to": a.extend_to or ""}
    submit(EventType.작업결정, payload, f"work_item#{w['work_id']}", a.reason or f"{w['work_id']} {decision} ({by})")


def cmd_correct(a) -> None:
    payload = {"agency_id": a.agency_id, "representative_name": a.rep, "address": a.address,
               "bank_account_no": a.account, "agency_name": a.name,
               "rebate_eligible": None if a.eligible is None else str(a.eligible == "예")}
    if not any(v for k, v in payload.items() if k != "agency_id"):
        raise SystemExit("오류: 바꿀 값을 하나 이상 넘기세요 (--rep / --address / --account / --name / --eligible)")
    occurred = date.fromisoformat(a.occurred) if a.occurred else None
    effective = date.fromisoformat(a.effective) if a.effective else None
    submit(EventType.마스터정정, payload, f"m_agency_cv.csv#{a.agency_id}",
           a.reason or f"{a.agency_id} 마스터 정정 (시연 입력)", occurred=occurred, effective=effective)


def cmd_reply(a) -> None:
    submit(EventType.소명회신, {"work_id": a.work_id, "text": a.text, "attachments": a.attach or ""},
           f"work_item#{a.work_id}", a.reason or f"{a.work_id} 소명 회신 (모의)",
           occurred=date.fromisoformat(a.occurred) if a.occurred else None)


def cmd_bank(a) -> None:
    submit(EventType.은행회신, {"rebate_ids": a.rebate_ids, "result": a.result},
           f"sales_rebate_payment_cv.csv#{a.rebate_ids}", a.reason or f"은행 회신 {a.result} (모의)")


def cmd_advance(a) -> None:
    to = date.fromisoformat(a.to)
    submit(EventType.날짜진행, {"to": a.to}, "-", a.reason or f"업무일을 {a.to}로 진행", received=to)


def cmd_deposit(a) -> None:
    submit(EventType.입금, {"deposit_id": a.deposit_id, "agency_id": a.agency_id, "deposit_date": a.date or "",
                            "amount_krw": a.amount, "bank_account_no": a.account, "matched_ar_id": a.ar or ""},
           f"fin_collection_history_cv.csv#{a.deposit_id}", a.reason or f"{a.agency_id} 입금 (모의)")


# ------------------------------------------------------------------ 진입점

def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(prog="w07cli", description="W07 관련 거래처·판매장려금 지급통제 (터미널 시연)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("reset", help="세션 사건을 보관하고 처음 상태로").add_argument("--verbose", action="store_true")
    sub.add_parser("rebuild", help="DB 파일로 다시 만들기 (data/w07.db)")
    p = sub.add_parser("status", help="업무일·상태별 건수")
    p.add_argument("--period", default="2026-06", help="이 귀속월 이후만 (기본 2026-06, 전체는 0000)")
    p = sub.add_parser("queue", help="예외 큐 (열린 작업)")
    p.add_argument("--all", action="store_true", help="닫힌 작업까지")
    sub.add_parser("show", help="작업 상세").add_argument("work_id")
    sub.add_parser("claim", help="장려금 한 건 상세").add_argument("rebate_id")
    p = sub.add_parser("history", help="이력")
    p.add_argument("-n", type=int, default=30)
    p.add_argument("--target")
    p.add_argument("--event")
    p.add_argument("--actor", choices=["시스템", "AI", "사람"])
    p.add_argument("--load", action="store_true", help="원본 적재 줄까지 보기")

    p = sub.add_parser("decide", help="작업 결정 (승인·조건부 승인·반려·인정·…)")
    p.add_argument("work_id")
    p.add_argument("--decision")
    p.add_argument("--by", help="결정자 역할 (기본: 작업 담당)")
    p.add_argument("--items", help="건별 결과 예: RB-00120=보류;*=통과")
    p.add_argument("--condition")
    p.add_argument("--note")
    p.add_argument("--extend-to", help="에스컬레이션: 원래 작업 기한 연장일")
    p.add_argument("--reason")
    p.add_argument("--yes", action="store_true", help="확인 질문 생략")

    p = sub.add_parser("correct", help="마스터 정정 (대표자·주소·계좌 등)")
    p.add_argument("agency_id")
    p.add_argument("--rep")
    p.add_argument("--address")
    p.add_argument("--account")
    p.add_argument("--name")
    p.add_argument("--eligible", choices=["예", "아니오"])
    p.add_argument("--occurred", help="발생일 (기본: 오늘 업무일)")
    p.add_argument("--effective", help="적용일 (기본: 오늘 업무일)")
    p.add_argument("--reason")

    p = sub.add_parser("reply", help="소명 회신 접수 (대리점 → 회사)")
    p.add_argument("work_id")
    p.add_argument("--text", required=True)
    p.add_argument("--attach", help="증빙 목록 ';' 구분")
    p.add_argument("--occurred")
    p.add_argument("--reason")

    p = sub.add_parser("bank", help="은행 회신 (지급예정 → 지급완료/지급실패)")
    p.add_argument("rebate_ids", help="장려금 ID, 여러 건은 ';' 구분")
    p.add_argument("--result", required=True, choices=["성공", "실패"])
    p.add_argument("--reason")

    p = sub.add_parser("advance", help="업무일 진행 (기한 경과 점검)")
    p.add_argument("to", help="새 업무일 YYYY-MM-DD")
    p.add_argument("--reason")

    p = sub.add_parser("deposit", help="입금 발생 (모의)")
    p.add_argument("deposit_id")
    p.add_argument("agency_id")
    p.add_argument("--amount", required=True)
    p.add_argument("--account", required=True)
    p.add_argument("--date")
    p.add_argument("--ar")
    p.add_argument("--reason")

    a = ap.parse_args(argv)
    handlers = {"reset": cmd_reset, "rebuild": cmd_rebuild, "status": cmd_status, "queue": cmd_queue,
                "show": cmd_show, "claim": cmd_claim, "history": cmd_history, "decide": cmd_decide,
                "correct": cmd_correct, "reply": cmd_reply, "bank": cmd_bank, "advance": cmd_advance,
                "deposit": cmd_deposit}
    try:
        handlers[a.cmd](a)
    except (StoreError, WorkflowError) as e:
        raise SystemExit(f"오류: {e}") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
