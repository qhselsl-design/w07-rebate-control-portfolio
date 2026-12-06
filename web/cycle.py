"""순환 구조 화면 1·2·3의 값 (12/06): 1 부정 진단 · 2 규칙 검증 · 3 AI 신호 결합.

계산은 새로 짜지 않는다. 백테스트 정의(tools/rule_backtest_h2.signals)를 그대로 불러 표에 넣을 값만 고른다.
- 1·3번은 6월 말 기준(실제 1~6월). 2번은 검증 달마다(4~6월 실제, 7~12월 가정).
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
G01_WORK = ("AP-0003", "영업임원")  # G-01 6월 영업임원 승인 건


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
def departments() -> list[dict]:
    """3번: 6월 말 기준 부서별 신호를 대리점 하나에 모은다. 부서 2곳 이상만."""
    master_at, rebates, deposits = _data()
    x = bt.signals(master_at, rebates, deposits, REAL_LAST)
    master = master_at(bt.engine.period_end(REAL_LAST))
    from w07.loader import load_original
    overdue = {r.agency_id for r in load_original().receivables if r.outstanding > 0 and r.aging_days > 90}
    out = []
    for a in master:
        d = {"채권": a in overdue, "마스터": a in x["idm"], "영업": a in x["r1"] or a in x["r2"], "회계": a in x["dep"]}
        if sum(d.values()) >= 2:
            out.append({"id": a, "name": master[a].name, "dept": d, "n": sum(d.values())})
    out.sort(key=lambda r: (-r["n"], r["id"]))
    return out
