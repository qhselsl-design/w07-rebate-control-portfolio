"""규칙 명세 해석기 (12/07, 핵심 확장 ③ — docs/규칙조합_설계.md).

규칙 하나 = 칸(지표·기간·계산·비교·문턱·묶기)을 채운 dict. 이 모듈은 칸을 해석해 계산만 한다.
칸에 없는 값은 check()가 거부한다. AI가 낸 명세도, 사람이 쓴 명세도 같은 검사를 거친다.

- 앞날을 보지 않는다: 검증 달 T의 계산은 T 말까지의 데이터, 마스터는 T 말 기준(master_at)만 쓴다.
- 분포 문턱은 학습 기간(T 앞 달 전부)으로만 정한다.
- RS-001(지금 고정 신호 4개)은 tools/rule_backtest_h2.signals()와 대리점·달마다 같은 결과를 내야 한다(same_as_legacy).
"""
from __future__ import annotations

import csv
import hashlib
import json
import statistics as st
import sys
from collections import defaultdict
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "tools"))

import rule_backtest_h2 as bt  # noqa: E402

from . import engine  # noqa: E402

MONTHS = bt.MONTHS
TEST_MONTHS = MONTHS[3:]          # 4~12월 (학습은 최소 1~3월)
REAL_LAST = "2026-06"
H2_FIRST = "2026-07"
ANSWER = bt.H2 / "answer_key.json"  # 12/06 개봉한 정답표 사본 (해시를 answer_key.sha256과 맞춰 본 뒤에만 씀)

# ---------------------------------------------------------------- 칸 목록 (AI 입력에도 그대로 보낸다)

METRICS = {
    "rebate_rate": {"ko": "장려율(%)", "kind": "monthly", "from": MONTHS[0]},
    "rebate_amount": {"ko": "월 장려금(원)", "kind": "monthly", "from": MONTHS[0]},
    "sales": {"ko": "월 매출 실적(원)", "kind": "monthly", "from": MONTHS[0]},
    "rejected": {"ko": "원본 반려(0/1)", "kind": "monthly", "from": MONTHS[0]},
    "deposit_amount": {"ko": "월 입금액(원)", "kind": "monthly", "from": MONTHS[0]},
    "ar_outstanding": {"ko": "달 말 채권 잔액(원)", "kind": "monthly", "from": H2_FIRST},
    "ar_overdue_days": {"ko": "달 말 가장 오래된 연체일수", "kind": "monthly", "from": H2_FIRST},
    "deposit_foreign": {"ko": "등록 계좌가 아닌 계좌로 들어온 입금(건)", "kind": "event", "from": MONTHS[0]},
    "master_change": {"ko": "마스터 변경(건)", "kind": "event", "from": H2_FIRST},
    "id_match": {"ko": "다른 대리점과 같은 식별정보 칸 수", "kind": "snapshot", "from": MONTHS[0]},
}
FIELDS = {"representative": "대표자", "address": "주소", "bank_account": "정산계좌"}
WINDOWS = {"this_month": "이번 달", "last_n": "최근 n개월", "cumulative": "1월부터 누적"}
OPS = {"level": "기간 평균", "count": "조건을 만족한 달·건 수", "change": "기간 평균 − 그 대리점 이전 평균",
       "ratio": "with 지표의 기간 증가배수 ÷ 이 지표의 기간 증가배수", "after": "사건 뒤 days일 안의 평균 − 사건 전 평균"}
LINKS = {"self": "그 대리점만", "id_match": "식별정보가 같은 상대에도", "payer": "대납 관계 상대에도"}
DISTS = {"mean+2sd": "평균+2σ", "p95": "상위 5%"}
CMPS = (">", ">=")

FIELD_H2 = {"representative_name": "representative", "address": "address", "bank_account_no": "bank_account"}


class SpecError(ValueError):
    pass


# ---------------------------------------------------------------- 데이터

def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="|"))


@lru_cache(maxsize=1)
def data() -> dict:
    master_at, rebates, deposits = bt.load()
    m = defaultdict(dict)  # metric → {(agency, ym): value}
    for a, p, s, amt, status in rebates:
        m["rebate_amount"][(a, p)] = amt
        m["sales"][(a, p)] = s
        m["rejected"][(a, p)] = 1 if status == engine.STATUS_REJECTED else 0
        if s:
            m["rebate_rate"][(a, p)] = amt / s * 100
    for d in deposits:
        k = (d.agency_id, d.deposit_date.strftime("%Y-%m"))
        m["deposit_amount"][k] = m["deposit_amount"].get(k, 0) + d.amount
    for r in _read(bt.H2 / "fin_ar_aging_monthly_h2.csv"):
        k = (r["agency_id"], r["snapshot_date"][:7])
        m["ar_outstanding"][k] = m["ar_outstanding"].get(k, 0) + int(r["outstanding_krw"])
        if int(r["outstanding_krw"]) > 0:
            m["ar_overdue_days"][k] = max(m["ar_overdue_days"].get(k, 0), int(r["aging_days"]))
    changes = [(r["agency_id"], FIELD_H2[r["field"]], date.fromisoformat(r["changed_date"]))
               for r in _read(bt.H2 / "m_agency_change_h2.csv")]
    return {"master_at": master_at, "deposits": deposits, "m": dict(m), "changes": changes}


def _seen(test: str) -> list[str]:
    return MONTHS[:MONTHS.index(test) + 1]


@lru_cache(maxsize=None)
def _snapshot(test: str) -> dict:
    """검증 달 말 기준 마스터·식별정보 일치·대납 정황 (여러 규칙이 같이 쓴다)."""
    d = data()
    end = engine.period_end(test)
    master = d["master_at"](end)
    pairs = defaultdict(dict)  # a → {b: (일치 칸들)}
    ids = list(master)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            same = tuple(f for f in FIELDS if getattr(master[a], f) == getattr(master[b], f))
            if same:
                pairs[a][b] = same
                pairs[b][a] = same
    ev = engine.deposit_evidence(master, d["deposits"], end)
    return {"master": master, "pairs": dict(pairs), "evidence": ev, "end": end}


# ---------------------------------------------------------------- 검사

def check(rule: dict) -> dict:
    """명세가 칸 목록 안에 있는지. 통과하면 기본값을 채운 사본을 돌려준다."""
    r = dict(rule)
    need = ["id", "metric", "window", "op", "threshold"]
    miss = [k for k in need if k not in r]
    if miss:
        raise SpecError(f"칸이 빠짐: {', '.join(miss)}")
    if r["metric"] not in METRICS:
        raise SpecError(f"없는 지표: {r['metric']}")
    kind = METRICS[r["metric"]]["kind"]
    if r["window"] not in WINDOWS:
        raise SpecError(f"없는 기간: {r['window']}")
    if r["window"] == "last_n" and not (isinstance(r.get("n"), int) and 2 <= r["n"] <= 6):
        raise SpecError("last_n은 n(2~6)이 필요")
    if r["op"] not in OPS:
        raise SpecError(f"없는 계산: {r['op']}")
    if r.get("field") is not None and r["field"] not in FIELDS:
        raise SpecError(f"없는 식별정보 칸: {r['field']}")
    if r["op"] == "level" and kind == "event":
        raise SpecError("사건 지표는 level이 아니라 count로 셉니다")
    if r["op"] == "count" and kind == "snapshot":
        raise SpecError("id_match는 level로 봅니다")
    if r["op"] == "count" and kind == "monthly" and not r.get("when"):
        raise SpecError("월 지표의 count는 when(조건)이 필요")
    if r.get("when"):
        w = r["when"]
        ok = set(w) <= {"between", "gt", "payer_is_agency"}
        if not ok:
            raise SpecError(f"when에 없는 조건: {', '.join(set(w) - {'between', 'gt', 'payer_is_agency'})}")
        if "between" in w and not (isinstance(w["between"], list) and len(w["between"]) == 2):
            raise SpecError("between은 [하한, 상한]")
        if "payer_is_agency" in w and r["metric"] != "deposit_foreign":
            raise SpecError("payer_is_agency는 deposit_foreign에만")
    if r["op"] in ("change", "ratio", "after") and kind != "monthly":
        raise SpecError(f"{r['op']}는 월 지표에만")
    if r["op"] == "ratio" and (r.get("with") not in METRICS or METRICS[r["with"]]["kind"] != "monthly"):
        raise SpecError("ratio는 with(월 지표)가 필요")
    if r["op"] == "after":
        e = r.get("event") or {}
        if e.get("metric") != "master_change" or not isinstance(r.get("days"), int) or not 1 <= r["days"] <= 120:
            raise SpecError("after는 event: {metric: master_change, field?}와 days(1~120)가 필요")
        if e.get("field") is not None and e["field"] not in FIELDS:
            raise SpecError(f"없는 식별정보 칸: {e['field']}")
    r.setdefault("vs", "self_before" if r["op"] in ("change", "after") else "population")
    if r["vs"] not in ("population", "self_before", "fixed"):
        raise SpecError(f"없는 비교 기준: {r['vs']}")
    t = r["threshold"]
    if not isinstance(t, dict) or not (("fixed" in t) ^ ("dist" in t)):
        raise SpecError("threshold는 {fixed: 숫자} 또는 {dist: mean+2sd|p95} 중 하나")
    if "fixed" in t and not isinstance(t["fixed"], (int, float)):
        raise SpecError("threshold.fixed는 숫자")
    if "dist" in t and t["dist"] not in DISTS:
        raise SpecError(f"없는 분포 문턱: {t['dist']}")
    r.setdefault("cmp", ">" if "dist" in t else ">=")
    if r["cmp"] not in CMPS:
        raise SpecError(f"cmp는 {' 또는 '.join(CMPS)}")
    r.setdefault("link", "self")
    if r["link"] not in LINKS:
        raise SpecError(f"없는 묶기: {r['link']}")
    r.setdefault("name", r["id"])
    r["alone"] = bool(r.get("alone", False))  # 이 규칙 하나만 켜져도 의심 후보 (신호 1종만 남기는 수법용, 잘못 잡음이 늘 수 있음)
    return r


def check_set(rs: dict) -> dict:
    out = dict(rs)
    out["rules"] = [check(r) for r in rs["rules"]]
    ids = [r["id"] for r in out["rules"]]
    if len(set(ids)) != len(ids):
        raise SpecError("규칙 id가 겹침")
    c = dict(rs.get("combine") or {})
    c.setdefault("min_signals", 2)
    c.setdefault("sticky", False)
    out["combine"] = c
    return out


def available(rule: dict, test: str) -> bool:
    """이 검증 달에 이 규칙을 계산할 자료가 있는지 (채권·마스터 변경은 7월부터)."""
    froms = [METRICS[rule["metric"]]["from"]]
    if rule.get("with"):
        froms.append(METRICS[rule["with"]]["from"])
    if rule["op"] == "after":
        froms.append(METRICS["master_change"]["from"])
    return all(f <= test for f in froms)


# ---------------------------------------------------------------- 계산

def _window(rule: dict, test: str) -> list[str]:
    seen = _seen(test)
    if rule["window"] == "this_month":
        return [test]
    if rule["window"] == "last_n":
        return seen[-rule["n"]:]
    return seen


def _when(v: float, w: dict) -> bool:
    if "between" in w:
        lo, hi = w["between"]
        if not lo <= v < hi:
            return False
    if "gt" in w and not v > w["gt"]:
        return False
    return True


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return st.mean(xs) if xs else None


def value(rule: dict, agency: str, test: str) -> Optional[float]:
    """대리점 하나의 규칙 값 (자료가 없으면 None → 신호 꺼짐)."""
    d = data()
    met, op = rule["metric"], rule["op"]
    win = _window(rule, test)
    m = d["m"].get(met, {})
    if met == "id_match":
        same = _snapshot(test)["pairs"].get(agency, {})
        f = rule.get("field")
        return max((len(v) if f is None else int(f in v) for v in same.values()), default=0)
    if met == "deposit_foreign":
        lo, hi = date.fromisoformat(win[0] + "-01"), engine.period_end(win[-1])
        snap = _snapshot(test)
        if (rule.get("when") or {}).get("payer_is_agency"):
            return sum(1 for e in snap["evidence"] if e.payer_agency == agency and lo <= e.deposit_date <= hi)
        reg = snap["master"].get(agency)
        return sum(1 for x in d["deposits"] if x.agency_id == agency and lo <= x.deposit_date <= hi
                   and reg is not None and x.bank_account != reg.bank_account)
    if met == "master_change":
        lo, hi = date.fromisoformat(win[0] + "-01"), engine.period_end(win[-1])
        f = rule.get("field")
        return sum(1 for a, fld, dt in d["changes"] if a == agency and lo <= dt <= hi and (f is None or fld == f))
    vals = [m.get((agency, p)) for p in win]
    if op == "level":
        return _mean(vals)
    if op == "count":
        return sum(1 for v in vals if v is not None and _when(v, rule["when"]))
    if op == "change":
        before = [m.get((agency, p)) for p in _seen(test)[:-len(win)]]
        a, b = _mean(vals), _mean(before)
        return None if a is None or b is None else a - b
    if op == "ratio":
        w = d["m"].get(rule["with"], {})
        xs = [v for v in vals if v is not None]
        ys = [w.get((agency, p)) for p in win if w.get((agency, p)) is not None]
        if len(xs) < 2 or len(ys) < 2 or not xs[0] or not ys[0] or xs[-1] / xs[0] <= 0:
            return None
        return (ys[-1] / ys[0]) / (xs[-1] / xs[0])
    if op == "after":
        f = (rule.get("event") or {}).get("field")
        end = engine.period_end(test)
        evs = [dt for a, fld, dt in d["changes"] if a == agency and dt <= end and (f is None or fld == f)]
        if not evs:
            return None
        dt = max(evs)
        lim = dt + timedelta(days=rule["days"])
        aft = [m.get((agency, p)) for p in _seen(test)
               if date.fromisoformat(p + "-01") <= lim and engine.period_end(p) >= dt]
        bef = [m.get((agency, p)) for p in _seen(test) if engine.period_end(p) < dt]
        a, b = _mean(aft), _mean(bef)
        return None if a is None or b is None else a - b
    raise SpecError(op)


def _trim(items: list[tuple[str, float]], dist: str, trim: bool) -> float:
    """학습 기간 값으로 문턱. trim이면 문턱을 넘는 대리점을 빼고 다시 긋기를 멈출 때까지 (tools/rule_backtest.trimmed_line과 같음)."""
    excluded: set[str] = set()
    while True:
        xs = [v for a, v in items if a not in excluded]
        if dist == "mean+2sd":
            line = st.mean(xs) + 2 * st.pstdev(xs)
        else:
            s = sorted(xs)
            i = (len(s) - 1) * 0.95
            lo, hi = int(i), min(int(i) + 1, len(s) - 1)
            line = s[lo] + (s[hi] - s[lo]) * (i - lo)
        if not trim:
            return line
        by = defaultdict(list)
        for a, v in items:
            by[a].append(v)
        new = {a for a, vs in by.items() if st.mean(vs) > line}
        if new <= excluded:
            return line
        excluded |= new


def threshold(rule: dict, test: str) -> Optional[float]:
    t = rule["threshold"]
    if "fixed" in t:
        return float(t["fixed"])
    train = MONTHS[:MONTHS.index(test)]
    m = data()["m"].get(rule["metric"], {})
    if rule["op"] == "level" and METRICS[rule["metric"]]["kind"] == "monthly" and rule["window"] == "cumulative":
        items = [(a, v) for (a, p), v in m.items() if p in train]  # 지금 장려율 이탈(F4)과 같은 정의: 달별 값 전부
    else:
        prev = train[-1]  # 다른 계산은 학습 마지막 달 기준 값을 대리점마다 구해 분포로
        if not available(rule, prev):
            return None
        items = [(a, v) for a in _snapshot(prev)["master"] if (v := value(rule, a, prev)) is not None]
    if len(items) < 3:
        return None
    return _trim(items, t["dist"], bool(t.get("trim")))


@lru_cache(maxsize=None)
def _run_cached(rs_json: str, test: str) -> dict:
    rs = json.loads(rs_json)
    snap = _snapshot(test)
    agencies = sorted(snap["master"])
    on: dict[str, dict] = {a: {} for a in agencies}   # a → {rule_id: (값, 켜짐, 묶기로 켜짐)}
    lines, skip = {}, []
    for r in rs["rules"]:
        if not available(r, test):
            skip.append(r["id"])
            continue
        line = threshold(r, test)
        lines[r["id"]] = line
        hit = set()
        for a in agencies:
            v = value(r, a, test)
            ok = v is not None and line is not None and (v > line if r["cmp"] == ">" else v >= line)
            on[a][r["id"]] = (v, ok, False)
            if ok:
                hit.add(a)
        extra = set()
        if r["link"] == "id_match":
            extra = {b for a in hit for b in snap["pairs"].get(a, {})}
        elif r["link"] == "payer":
            for e in snap["evidence"]:
                if e.payer_agency in hit or set(e.account_owners) & hit:
                    extra |= {e.payer_agency, *e.account_owners}
        for b in extra - hit:
            if b in on:
                v = on[b].get(r["id"], (None, False, False))[0]
                on[b][r["id"]] = (v, True, True)
    n = {a: sum(1 for x in on[a].values() if x[1]) for a in agencies}
    alone = {r["id"] for r in rs["rules"] if r.get("alone")}
    flagged = {a for a, k in n.items() if k >= rs["combine"]["min_signals"]
               or any(on[a].get(rid, (0, False))[1] for rid in alone)}
    return {"test": test, "train": MONTHS[:MONTHS.index(test)], "lines": lines, "skip": skip,
            "on": on, "n": n, "flagged": flagged}


def run(rs: dict, test: str) -> dict:
    """규칙 묶음을 검증 달 하나에 적용. sticky면 앞 달에 올라간 대리점을 유지한다."""
    rs = check_set(rs)
    key = json.dumps(rs, ensure_ascii=False, sort_keys=True)
    out = dict(_run_cached(key, test))
    if rs["combine"]["sticky"]:
        held = set()
        for p in TEST_MONTHS[:TEST_MONTHS.index(test)]:
            held |= _run_cached(key, p)["flagged"]
        out["held"] = held - out["flagged"]
        out["flagged"] = out["flagged"] | held
    else:
        out["held"] = set()
    return out


# ---------------------------------------------------------------- 지금 고정 규칙 = RS-001

RS001 = {
    "version": "RS-001", "note": "1~6월 실제 데이터로 정해 고정한 신호 4개 (커밋 363b4c9)",
    "rules": [
        {"id": "R1", "name": "장려율 이탈", "metric": "rebate_rate", "window": "cumulative", "op": "level",
         "vs": "population", "threshold": {"dist": "mean+2sd", "trim": True}},
        {"id": "R2", "name": "한도 근접", "metric": "rebate_amount", "window": "cumulative", "op": "count",
         "when": {"between": [bt.BAND[0], bt.BAND[1]]}, "vs": "fixed", "threshold": {"fixed": 2}},
        {"id": "R3", "name": "식별정보 일치", "metric": "id_match", "window": "this_month", "op": "level",
         "vs": "fixed", "threshold": {"fixed": 1}},
        {"id": "R4", "name": "대납", "metric": "deposit_foreign", "window": "cumulative", "op": "count",
         "when": {"payer_is_agency": True}, "vs": "fixed", "threshold": {"fixed": 1}},
    ],
    "combine": {"min_signals": 2, "sticky": False},
}


def same_as_legacy() -> list[str]:
    """RS-001 결과가 tools/rule_backtest_h2.signals()와 다른 곳 (비어 있어야 함)."""
    master_at, rebates, deposits = bt.load()
    diff = []
    key = {"R1": "r1", "R2": "r2", "R3": "idm", "R4": "dep"}
    for t in TEST_MONTHS:
        old = bt.signals(master_at, rebates, deposits, t)
        new = run(RS001, t)
        for rid, k in key.items():
            a = {x for x, v in new["on"].items() if v.get(rid, (0, False))[1]}
            if a != set(old[k]):
                diff.append(f"{t} {rid}: 새 {sorted(a - set(old[k]))} / 옛 {sorted(set(old[k]) - a)}")
        if new["flagged"] != old["two"]:
            diff.append(f"{t} 2개 이상: 새 {sorted(new['flagged'])} / 옛 {sorted(old['two'])}")
    return diff


# ---------------------------------------------------------------- 사람 말로

def _num(x) -> str:
    if isinstance(x, (int, float)) and abs(x) >= 10000:
        return f"{x / 10000:,.0f}만"
    return f"{x:g}" if isinstance(x, (int, float)) else str(x)


def _ga(word: str) -> str:
    """주격 조사 이/가 (괄호 안은 빼고 마지막 한글로)."""
    import re
    w = re.sub(r"\([^)]*\)", "", word).strip()
    ch = next((c for c in reversed(w) if "가" <= c <= "힣"), "")
    return word + ("이" if ch and (ord(ch) - 0xAC00) % 28 else "가" if ch else "이")


def say(rule: dict) -> str:
    """명세 → 한 줄. 예: '최근 3개월 장려율(%) 평균이 그 대리점 이전 평균보다 1 넘게 오름'"""
    r = check(rule)
    met = METRICS[r["metric"]]["ko"]
    if r.get("field"):
        met += f"({FIELDS[r['field']]})"
    win = f"최근 {r['n']}개월" if r["window"] == "last_n" else WINDOWS[r["window"]]
    t = r["threshold"]
    th = _num(t["fixed"]) if "fixed" in t else DISTS[t["dist"]] + (" (튀는 대리점 빼고 다시)" if t.get("trim") else "") + " 선"
    cmp = "넘음" if r["cmp"] == ">" else "이상"
    op = r["op"]
    if op == "level":
        s = _ga(f"{win} {met}" + (" 평균" if METRICS[r["metric"]]["kind"] == "monthly" and r["window"] != "this_month" else "")) + f" {th} {cmp}"
    elif op == "count":
        w = r.get("when") or {}
        cond = ""
        if "between" in w:
            cond = f" {_num(w['between'][0])}~{_num(w['between'][1])} 사이인 달"
        elif "gt" in w:
            cond = f" {_num(w['gt'])} 넘는 달"
        if w.get("payer_is_agency"):
            cond = " 중 다른 대리점 등록 계좌로 들어온 것"
        s = _ga(f"{win} {met}{cond}") + f" {th}{'회' if 'fixed' in t else ''} {cmp}"
    elif op == "change":
        s = f"{win} {met} 평균이 그 대리점 이전 평균보다 {th} {cmp}으로 오름"
    elif op == "ratio":
        s = f"{win} {METRICS[r['with']]['ko']} 증가배수가 {met} 증가배수의 {th}배 {cmp}"
    else:
        f = (r.get("event") or {}).get("field")
        s = f"{'·'.join([FIELDS[f]]) if f else '식별정보'} 변경 뒤 {r['days']}일 안의 {met} 평균이 변경 전보다 {th} {cmp}으로 늘어남"
    if r["link"] != "self":
        s += f" → {LINKS[r['link']]} 같은 신호"
    if r["alone"]:
        s += " (이 신호 하나만으로 의심 후보)"
    return s


# ---------------------------------------------------------------- 채점 (정답표)

@lru_cache(maxsize=1)
def answer() -> Optional[dict]:
    """개봉한 7~12월 정답표. 해시가 봉인 때 값과 다르면 쓰지 않는다."""
    if not ANSWER.exists():
        return None
    want = (bt.H2 / "answer_key.sha256").read_text(encoding="utf-8").split()[0]
    if hashlib.sha256(ANSWER.read_bytes()).hexdigest() != want:
        return None
    return json.loads(ANSWER.read_text(encoding="utf-8"))


def truth(test: str, ops: Optional[dict] = None) -> dict:
    """검증 달까지 시작한 부정 그룹과 함정. 4~6월(실제)은 알려진 G-01 + 운영 확인 결과(ops).

    ops = {"hit": {대리점: 업무}, "clear": {대리점: 업무}} — 규칙 신호 확인 업무에서 사람이 정한 결과
    (소명 필요 = 맞게 잡음, 문제없음 = 잘못 잡음). 실제 데이터에는 정답표가 없어 이것이 정답이 된다."""
    g01 = {"group": "G-01", "type_ko": "1~6월부터 알려진 사례", "members": ["D-011", "D-024", "D-037"], "start": MONTHS[0]}
    if test <= REAL_LAST:
        ops = ops or {}
        hits = [{"group": f"확인 {a}", "type_ko": f"운영 확인({w}: 소명 필요)", "members": [a], "start": MONTHS[0]}
                for a, w in sorted((ops.get("hit") or {}).items())]
        n = len(hits) + len(ops.get("clear") or {})
        return {"groups": [g01] + hits, "traps": [], "clear": sorted(ops.get("clear") or {}), "real": True,
                "source": "실제 · 알려진 G-01" + (f" + 운영 확인 결과 {n}건" if n else "만")}
    a = answer()
    if a is None:
        return {"groups": [g01], "traps": [], "source": "정답표 없음"}
    gs = [g01] + [{"group": g["group"], "type_ko": g["type_ko"], "members": g["members"],
                   "start": f"2026-{g['start_month']:02d}"} for g in a["groups"]]
    return {"groups": [g for g in gs if g["start"] <= test],
            # 함정의 상대편(동명이인의 원래 대리점 등)이 걸려도 함정에 걸린 것으로 센다 (채점 문서 T-01 = D-018)
            "traps": [{"trap": t["trap"], "type_ko": t["type_ko"],
                       "members": t["members"] + [t[k] for k in ("twin_of", "near_to") if t.get(k)]} for t in a["traps"]],
            "source": "가정 · 정답 연 뒤 (작동 확인)"}


def score_month(rs: dict, test: str, ops: Optional[dict] = None) -> dict:
    """검증 달 하나: 놓친 그룹·잘못 잡은 대리점·걸린 함정. 실제 달은 확인 안 된 의심 후보를 '미확인'으로 따로 둔다."""
    res = run(rs, test)
    tr = truth(test, ops)
    members = {m for g in tr["groups"] for m in g["members"]}
    caught = [g["group"] for g in tr["groups"] if set(g["members"]) & res["flagged"]]
    missed = [g for g in tr["groups"] if not set(g["members"]) & res["flagged"]]
    wrong = sorted(res["flagged"] - members - {m for g in (answer() or {}).get("groups", []) for m in g["members"]})
    traps = [t for t in tr["traps"] if set(t["members"]) & res["flagged"]]
    unknown = []
    if tr.get("real"):  # 정답표가 없는 실제 달: 사람이 '문제없음'으로 확인한 것만 잘못 잡음
        unknown = [a for a in wrong if a not in tr["clear"]]
        wrong = [a for a in wrong if a in tr["clear"]]
    return {"res": res, "truth": tr, "caught": caught, "missed": missed, "wrong": wrong, "traps_hit": traps,
            "unknown": unknown}


def score(rs: dict) -> dict:
    """7~12월 전체 요약 (채점 문서 표와 같은 기준): 그룹 잡음·함정 통과·잘못 잡음·처음 잡은 달."""
    tests = [t for t in TEST_MONTHS if t >= H2_FIRST]
    first: dict[str, str] = {}
    wrong, trap_hit = set(), set()
    for t in tests:
        s = score_month(rs, t)
        for g in s["caught"]:
            first.setdefault(g, t)
        wrong |= set(s["wrong"])
        trap_hit |= {x["trap"] for x in s["traps_hit"]}
    a = answer() or {"groups": [], "traps": []}
    groups = ["G-01"] + [g["group"] for g in a["groups"]]
    starts = {g["group"]: f"2026-{g['start_month']:02d}" for g in a["groups"]}
    lag = {g: MONTHS.index(m) - MONTHS.index(max(starts.get(g, H2_FIRST), H2_FIRST)) for g, m in first.items()}
    return {"groups": groups, "caught": [g for g in groups if g in first], "first": first, "lag": lag,
            "traps": len(a["traps"]), "traps_pass": len(a["traps"]) - len(trap_hit), "trap_hit": sorted(trap_hit),
            "wrong": sorted(wrong)}
