"""동적 구조 6단계 — 봉인한 가상 데이터로 흔적 규칙 시험.

설계: docs/동적구조_설계.md §6·§9 6단계.
- 데이터: data/scenario/dynamic_sealed/ (별도 에이전트가 업무 설명만 받고 생성, 규칙·지표는 보지 않음, 정답 봉인)
- 순서: ① C 이익 연동 기준에서 1~6월 실제 데이터로 고른 흔적 규칙을 rules_fixed.json에 고정(있으면 그대로 씀)
        ② 가상 데이터에 규칙을 돌림(분포 문턱은 그 데이터 자체로) ③ 해시를 맞춰 본 뒤에만 정답을 열어 채점
- 정답은 한 번만 연다: 결과를 result.json에 남기고, 다시 돌리면 남긴 결과를 보여 준다 (--again으로만 다시 채점).
실행: OPENBLAS_NUM_THREADS=1 python -X utf8 tools/dynamic_sealed_test.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))

from w07 import hole_rules as HR  # noqa: E402
from w07 import policy as P  # noqa: E402
from w07 import policy_spec as PS  # noqa: E402

DIR = APP / "data" / "scenario" / "dynamic_sealed"
KIND = {"A": "M2", "B": "M3", "C": "M4", "D": "M5", "E": "M7"}  # 생성 쪽 업무 이름 → 구멍 키
KIND_KO = {"A": "분기 경계 넘기기", "B": "몰아주기", "C": "새 대리점 등록해 나누기", "D": "관련자 숨기기", "E": "성장 몰기"}


def fix_rules() -> dict:
    """정답을 열기 전에 규칙을 고정: C 기준, 구멍마다 1순위(잘못 잡음 2곳 이하)와 잘못 잡음 0곳 중 1순위."""
    path = DIR / "rules_fixed.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    s = HR.ensure(PS.SPEC_C, wait=True)
    rules = []
    for k, cands in s["cands"].items():
        if not cands:
            continue
        top = cands[0]
        zero = next((c for c in cands if not c["wrong"]), None)
        rules.append(dict(hole=k, pick="1순위", rule=top["rule"], say=top["say"]))
        if zero is not None and zero is not top:
            rules.append(dict(hole=k, pick="잘못 0곳", rule=zero["rule"], say=zero["say"]))
    out = dict(policy=s["label"], spec_key=s["key"], fixed_at=datetime.now().isoformat(timespec="seconds"),
               answer_sha256=(DIR / "answer_key.sha256").read_text(encoding="utf-8").split()[0], rules=rules,
               note="1~6월 실제 데이터로 고른 규칙. 분포 문턱은 시험 데이터 자체로 다시 긋고, 고정 문턱은 그대로.")
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def load() -> dict:
    sales = defaultdict(lambda: defaultdict(int))
    rebate = defaultdict(lambda: defaultdict(int))
    with open(DIR / "monthly.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sales[r["agency_id"]][r["period_ym"]] += int(float(r["sales_krw"] or 0))
            rebate[r["agency_id"]][r["period_ym"]] += int(float(r["rebate_krw"] or 0))
    with open(DIR / "agencies.csv", encoding="utf-8") as f:
        group = {r["agency_id"]: r["group_id"] or r["agency_id"] for r in csv.DictReader(f)}
    ar = {k: defaultdict(int) for k in ("ar_due", "ar_out", "ar_long", "ar_maxage")}
    with open(DIR / "ar.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            for k in ar:
                ar[k][r["agency_id"]] = int(float(r[k] or 0))
    agencies = sorted(set(group) | set(sales))
    unit_of = {(a, ym): group.get(a, a) for a in agencies for ym in P.PERIODS}
    return dict(agencies=agencies, sales=sales, rebate=rebate, unit_of=unit_of, **ar)


def run(fixed: dict, d: dict) -> dict[int, set]:
    f = HR.Features(d, None)
    out = {}
    for i, item in enumerate(fixed["rules"]):
        rule = HR.check(item["rule"])
        out[i] = HR.flagged(rule, f, HR.thresholds(rule, f))
    return out


def answer() -> dict:
    raw = (DIR / "answer_key.json").read_bytes()
    want = (DIR / "answer_key.sha256").read_text(encoding="utf-8").split()[0]
    if hashlib.sha256(raw).hexdigest() != want:
        raise SystemExit("정답표 해시가 봉인 값과 다릅니다 — 채점하지 않음")
    return json.loads(raw)


def score(fixed: dict, d: dict, hits: dict[int, set], ans: dict) -> dict:
    cases, traps = ans["cases"], ans["traps"]
    bad = {m for c in cases for m in c["members"]}
    trap_ids = {m for t in traps for m in t["members"]}
    normal = [a for a in d["agencies"] if a not in bad and a not in trap_ids]
    rows = []
    for i, item in enumerate(fixed["rules"]):
        h = hits[i]
        mine = [c for c in cases if KIND.get(c["kind"]) == item["hole"]]
        rows.append(dict(hole=item["hole"], pick=item["pick"], say=item["say"],
                         caught=sum(1 for c in mine if set(c["members"]) & h), cases=len(mine),
                         other=sum(1 for c in cases if KIND.get(c["kind"]) != item["hole"] and set(c["members"]) & h),
                         traps=sum(1 for t in traps if set(t["members"]) & h),
                         wrong=len(h & set(normal)), flagged=len(h)))
    for pick in ("1순위", "잘못 0곳"):
        idx = [i for i, it in enumerate(fixed["rules"]) if it["pick"] == pick
               or (pick == "잘못 0곳" and it["pick"] == "1순위"
                   and not any(j["hole"] == it["hole"] and j["pick"] == "잘못 0곳" for j in fixed["rules"]))]
        h = set().union(*(hits[i] for i in idx)) if idx else set()
        by_kind = {k: (sum(1 for c in cases if c["kind"] == k and set(c["members"]) & h),
                       sum(1 for c in cases if c["kind"] == k)) for k in KIND}
        rows.append(dict(hole="묶음", pick=pick, say=f"{pick} 규칙 {len(idx)}개 중 하나라도", by_kind=by_kind,
                         caught=sum(1 for c in cases if set(c["members"]) & h), cases=len(cases),
                         traps=sum(1 for t in traps if set(t["members"]) & h), wrong=len(h & set(normal)),
                         flagged=len(h)))
    return dict(normal=len(normal), traps=len(traps), cases=len(cases), rows=rows,
                scored_at=datetime.now().isoformat(timespec="seconds"))


def show(res: dict, fixed: dict) -> None:
    print(f"기준 {fixed['policy']} · 규칙 고정 {fixed['fixed_at']} · 채점 {res['scored_at']}")
    print(f"가상 대리점: 정상 {res['normal']}곳 · 함정(정상이지만 이상해 보임) {res['traps']}건 · 심은 조작 {res['cases']}건")
    for r in res["rows"]:
        if r["hole"] == "묶음":
            kinds = " · ".join(f"{KIND_KO[k]} {a}/{b}" for k, (a, b) in r["by_kind"].items())
            print(f"\n[{r['say']}] 조작 {r['caught']}/{r['cases']} 잡음 ({kinds})")
            print(f"   함정 걸림 {r['traps']}/{res['traps']} · 정상 잘못 잡음 {r['wrong']}/{res['normal']}곳 ({r['wrong'] / res['normal']:.1%})")
        else:
            print(f"  {r['hole']} {r['pick']:<5} 해당 조작 {r['caught']}/{r['cases']} · 다른 조작 {r['other']}건 · 함정 {r['traps']} · "
                  f"정상 잘못 {r['wrong']}곳 — {r['say']}")


if __name__ == "__main__":
    fixed = fix_rules()
    out = DIR / "result.json"
    if out.exists() and "--again" not in sys.argv:
        show(json.loads(out.read_text(encoding="utf-8")), fixed)
        sys.exit()
    d = load()
    hits = run(fixed, d)
    res = score(fixed, d, hits, answer())
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    show(res, fixed)
