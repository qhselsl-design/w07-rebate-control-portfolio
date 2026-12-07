"""순환 구조 화면 1·2의 값 (12/06): 1 부정 진단 · 2 규칙 검증. (3 AI 신호 결합은 12/07 삭제)

계산은 새로 짜지 않는다. 백테스트 정의(tools/rule_backtest_h2.signals)를 그대로 불러 표에 넣을 값만 고른다.
- 1번은 6월 말 기준(실제 1~6월). 2번은 검증 달마다(4~6월 실제, 7~12월 가정).
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tools"))

import rule_backtest_h2 as bt  # noqa: E402

TEST_MONTHS = bt.MONTHS[3:]  # 4월 ~ 12월 (학습은 최소 1~3월)
REAL_LAST = "2026-06"


@lru_cache(maxsize=1)
def _data():
    return bt.load()


@lru_cache(maxsize=None)
def month(test: str) -> dict:
    """검증 달 하나: 기준선과 신호가 하나라도 있는 대리점 줄 (신호 많은 순)."""
    master_at, rebates, deposits = _data()
    x = bt.signals(master_at, rebates, deposits, test)
    master = master_at(bt.engine.period_end(test))
    rows = []
    for a, n in x["sig"].items():
        if not n:
            continue
        rows.append({"id": a, "name": master[a].name, "n": n,
                     "idm": a in x["idm"], "r1": a in x["r1"], "rate": x["avg"].get(a),
                     "r2": a in x["r2"], "band": x["band"].get(a, 0), "dep": a in x["dep"]})
    rows.sort(key=lambda r: (-r["n"], r["id"]))
    return {"total": len(master), "test": test, "train": f"{int(x['train'][0][5:])}~{int(x['train'][-1][5:])}월", "line": x["line"], "rows": rows,
            "two": len(x["two"]), "gasang": test > REAL_LAST}


@lru_cache(maxsize=1)
def overdue() -> set:
    """1번 연체 칸: 90일 넘은 미회수 채권이 있는 대리점 (원본 7/1 스냅샷). 신호 수에는 세지 않는다(1장: 기준의 빈틈)."""
    from w07.loader import load_original
    return {r.agency_id for r in load_original().receivables if r.outstanding > 0 and r.aging_days > 90}


# ------------------------------------------------------------------ 12/07 규칙 묶음 (docs/규칙조합_설계.md)
def adopted() -> dict:
    """지금 채택된 규칙 묶음 (채택 사건이 없으면 RS-001 고정 규칙)."""
    from w07 import rules_spec as R

    from . import state
    return state.store().processor.rule_set or R.check_set(R.RS001)


def _cell(rule: dict, v) -> str:
    if v is None:
        return ""
    if rule["metric"] == "rebate_rate" and rule["op"] in ("level", "change"):
        return f"{v:.1f}%" + ("p" if rule["op"] == "change" else "")
    if rule["op"] == "count":
        return f"{v}회"
    if rule["op"] == "ratio":
        return f"{v:.1f}배"
    return ""


def month_rs(test: str, rs: dict) -> dict:
    """검증 달 하나를 규칙 묶음으로: 신호가 하나라도 있는 대리점 줄 (신호 많은 순). 칸은 묶음의 규칙마다."""
    from w07 import rules_spec as R
    rs = R.check_set(rs)
    res = R.run(rs, test)
    master = R._snapshot(test)["master"]
    rules = [{"id": r["id"], "name": r["name"], "say": R.say(r), "skip": r["id"] in res["skip"],
              "line": res["lines"].get(r["id"])} for r in rs["rules"]]
    byid = {r["id"]: r for r in rs["rules"]}
    rows = []
    for a, n in res["n"].items():
        if not n and a not in res["flagged"]:
            continue
        cells = {}
        for rid, (v, ok, linked) in res["on"][a].items():
            cells[rid] = {"on": ok, "txt": _cell(byid[rid], v) if ok else "", "linked": linked}
        rows.append({"id": a, "name": master[a].name, "n": n, "cells": cells, "hit": a in res["flagged"],
                     "held": a in res["held"]})
    rows.sort(key=lambda r: (not r["hit"], -r["n"], r["id"]))
    return {"total": len(master), "test": test, "train": f"{int(res['train'][0][5:])}~{int(res['train'][-1][5:])}월",
            "rules": rules, "rows": rows, "gasang": test > REAL_LAST, "min": rs["combine"]["min_signals"]}


# ------------------------------------------------------------------ 12/07 확정 지급 기준 (docs/동적구조_설계.md §3)
def confirmed_policy() -> dict:
    """5 정책 선택에서 가장 최근에 확정한 지급 기준. 없으면 현행(재량) = 첫 바퀴."""
    from w07 import policy_spec as PS

    from . import state
    pc = state.store().processor.policy
    if not pc:
        return {"confirmed": False, "label": "현행(재량)", "say": PS.describe(PS.SPEC_A),
                "note": "5 정책 선택에서 확정한 기준이 없어 현행 기준으로 봅니다"}
    return {"confirmed": True, "version": pc["version"], "label": pc["spec"]["label"], "say": PS.describe(pc["spec"]),
            "by": pc["by"], "on": pc["on"], "event_id": pc["event_id"], "spec": pc["spec"]}


def hole_view() -> dict:
    """2 규칙 검증 (동적 구조 5단계): 확정 정책의 구멍 · 현행 대비 빠지는 신호와 새 구멍 · 구멍마다 흔적 규칙 후보와 채점 · 채택.
    계산은 확정 직후 뒤에서 시작하고(약 30초) 저장한다. 아직이면 ready=False."""
    from w07 import hole_rules as HR
    from w07 import policy_spec as PS

    from . import state
    pc = confirmed_policy()
    spec = pc.get("spec") or PS.SPEC_A
    pol = pc.get("version", "현행")
    cur = HR.ensure(spec)
    base = cur if not pc["confirmed"] else HR.ensure(PS.SPEC_A)
    hr = state.store().processor.hole_rules
    adopted = hr["rules"] if hr and hr["policy"] == pol else {}
    out = {"ready": cur is not None and base is not None, "policy": pol, "pc": pc, "adopted": adopted,
           "version": (hr or {}).get("version") if adopted else None}
    if out["ready"]:
        out["cur"] = cur
        out["cmp"] = HR.compare(base, cur) if pc["confirmed"] else None
    return out


def hole_item(key: str, i: int) -> dict | None:
    """채택 단추가 보낸 (구멍, 후보 순번)을 저장된 계산 결과에서 찾아 채택 항목으로."""
    v = hole_view()
    if not v["ready"]:
        return None
    cands = v["cur"]["cands"].get(key) or []
    if not 0 <= i < len(cands):
        return None
    c = cands[i]
    name = next(r["name"] for r in v["cur"]["rows"] if r["key"] == key)
    return {"hole": key, "hole_name": name, "rule": c["rule"], "lines": c["lines"], "bounds": v["cur"]["bounds"],
            "say": c["say"], "score": {k: c[k] for k in ("caught", "n", "share", "left", "wrong", "g01", "hits")},
            "spec_key": v["cur"]["key"]}


def hole_hits() -> dict:
    """1 부정 진단용: 채택한 흔적 규칙을 1~6월 실제 데이터(6월 말)에 돌린 결과. 대리점 → 켜진 구멍 이름."""
    from w07 import hole_rules as HR
    v = hole_view()
    if not v["adopted"]:
        return {"rows": {}, "rules": [], "version": None, "policy": v["policy"], "label": v["pc"]["label"]}
    items = list(v["adopted"].values())
    return {"rows": HR.run_adopted(items), "rules": items, "version": v["version"], "policy": v["policy"],
            "label": v["pc"]["label"]}
