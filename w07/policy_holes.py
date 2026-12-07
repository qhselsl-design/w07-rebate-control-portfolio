"""정책의 구멍 찾기 — 대리점이 할 수 있는 조작을 실제 1~6월 데이터에 넣고, 정책 조합식으로 지급액을 다시 계산한다.

설계: docs/동적구조_설계.md §3 ⑤·§4. 정책 내용을 몰라도 된다: w07.policy_spec.evaluate(조합식, 데이터)만 부른다.
→ 어떤 기준이 확정되든(새 구조 포함) 같은 코드로 그 기준에서 '돈이 되거나 통제를 피하는 조작'이 나온다.

구멍의 세 가지 모양
- 돈: 가담 대리점들의 반기 지급액 합이 는다
- 결재 회피: 판정단위(관련자 그룹) 월 합산 지급액이 200만원을 넘는 금액(임원 결재 대상)이 준다
- 보류 회피: 6월분 연체 보류액이 준다 (지급 시점을 앞당김)

원본은 읽기만 하고 조작은 사본에만 한다. G-01(D-011·024·037)은 대상에서 뺀다(실제 정황 그룹이라 기준선이 흐려짐).
조작 비용(가공 매출에 드는 물건값 등)은 이득에서 빼지 않는다 — 화면에 '비용 미반영'으로 표시한다.
"""
from __future__ import annotations

import json
import random
import statistics as st
from collections import defaultdict
from functools import lru_cache
from typing import Callable, Optional

from . import engine
from . import policy as P
from . import policy_spec as PS

G01 = {"D-011", "D-024", "D-037"}
SIZES = (0.05, 0.10, 0.20)
TRIALS = 30          # 크기마다
SEED = 20261207
NEW = "D-NEW"
HOLE_SHARE = 0.10    # 시도 중 이 비율 이상에서 효과가 나면 구멍 (설계 §9 D5)


# ---------------------------------------------------------------- 데이터 사본

def clone(d: dict) -> dict:
    c = dict(d)
    for k in ("sales", "rebate"):
        c[k] = defaultdict(lambda: defaultdict(int), {a: defaultdict(int, v) for a, v in d[k].items()})
    for k in ("ar_maxage", "ar_due", "ar_out", "ar_long"):
        c[k] = defaultdict(int, d[k])
    c["unit_of"] = dict(d["unit_of"])
    c["agencies"] = list(d["agencies"])
    return c


def _move(m: dict, a: str, b: str, ym: str, x: float) -> int:
    """a의 그달 매출·청구 x만큼을 b로 (청구는 매출을 따라감). 옮긴 매출액."""
    s, r = round(m["sales"][a][ym] * x), round(m["rebate"][a][ym] * x)
    m["sales"][a][ym] -= s
    m["sales"][b][ym] += s
    m["rebate"][a][ym] -= r
    m["rebate"][b][ym] += r
    return s


# ---------------------------------------------------------------- 조작 (정책과 무관, 한 번만 정의)
# 각 함수: (원본, 난수, 대상 풀, 크기) → (정직한 데이터, 조작한 데이터, 가담 대리점, 옮기거나 부풀린 금액)

def m1(d, rng, pool, x):
    a = rng.choice(pool)
    m = clone(d)
    for ym in P.PERIODS:
        m["rebate"][a][ym] = round(m["rebate"][a][ym] * (1 + x))
    return d, m, [a], sum(d["rebate"][a].values()) * x


def m2(d, rng, pool, x):
    a = rng.choice(pool)
    m = clone(d)
    return d, m, [a], _shift(m, a, "2026-03", "2026-04", x)


def _shift(m, a, src, dst, x):
    s, r = round(m["sales"][a][src] * x), round(m["rebate"][a][src] * x)
    m["sales"][a][src] -= s
    m["sales"][a][dst] += s
    m["rebate"][a][src] -= r
    m["rebate"][a][dst] += r
    return s


def m3(d, rng, pool, x):
    a, b = rng.sample(pool, 2)
    m = clone(d)
    moved = sum(_move(m, a, b, ym, x) for ym in P.Q2)
    return d, m, [a, b], moved


def m4(d, rng, pool, x):
    a = rng.choice(pool)
    m = clone(d)
    m["agencies"].append(NEW)
    for ym in P.PERIODS:
        m["unit_of"][(NEW, ym)] = NEW
    moved = sum(_move(m, a, NEW, ym, x) for ym in P.Q2)
    return d, m, [a, NEW], moved


def m5(d, rng, pool, x):
    """정직한 상태 = a·b가 관련자 한 그룹. 조작 = 관련을 숨겨 따로 판정. 크기 없음."""
    a, b = rng.sample(pool, 2)
    honest = clone(d)
    gid = f"HID-{a}-{b}"
    for ym in P.PERIODS:
        honest["unit_of"][(a, ym)] = gid
        honest["unit_of"][(b, ym)] = gid
    return honest, clone(d), [a, b], 0


def m6(d, rng, pool, x):
    """입금 없는 매출 부풀리기: 4~6월 매출 + x, 미회수 잔액도 같은 금액 (아직 약정일 전이라 연체는 아님)."""
    a = rng.choice(pool)
    m = clone(d)
    add = 0
    for ym in P.Q2:
        v = round(d["sales"][a][ym] * x)
        m["sales"][a][ym] += v
        add += v
    m["ar_out"][a] += add
    return d, m, [a], add


def m7_factory(spec: dict):
    """구간 경계 몰기: b가 a에게 2분기 매출을 조금씩(a 반기 매출의 2·4·6·8·10%) 넘겨 보고, 넘긴 100만원당 지급액이
    가장 많이 느는 양을 고른다. 정책 내용(구간 경계)을 몰라도 계산식에 넣어 보며 '뛰는 곳'을 찾는다 (설계 §4 문턱 찾기)."""
    def m7(d, rng, pool, x):
        a, b = rng.sample(pool, 2)
        base = PS.evaluate(spec, d)["pay"]
        best = None
        for step in (0.02, 0.04, 0.06, 0.08, 0.10):
            want = sum(d["sales"][a][ym] for ym in P.PERIODS) * step
            m = clone(d)
            q2b = sum(d["sales"][b][ym] for ym in P.Q2)
            if not q2b:
                continue
            frac = min(1.0, want / q2b)
            moved = sum(_move(m, b, a, ym, frac) for ym in P.Q2)
            if not moved:
                continue
            got = PS.evaluate(spec, m)["pay"]
            g = got[a] + got[b] - base[a] - base[b]
            if best is None or g / moved > best[0]:
                best = (g / moved, m, moved)
        if best is None:
            return d, clone(d), [a, b], 0
        return d, best[1], [a, b], best[2]
    return m7


MANIPULATIONS: list[tuple[str, str, Callable, bool]] = [
    # (키, 이름, 함수, 크기를 쓰는지)
    ("M1", "청구액 부풀리기", m1, True),
    ("M2", "분기 경계 넘기기 (3월 매출을 4월로)", m2, True),
    ("M3", "다른 대리점으로 몰아주기 (2분기)", m3, True),
    ("M4", "새 대리점을 등록해 나누기 (2분기)", m4, True),
    ("M5", "관련자 숨기기 (그룹 → 따로)", m5, False),
    ("M6", "입금 없는 매출 부풀리기 (2분기, 비용 미반영)", m6, True),
    ("M7", "구간 경계 몰기 (넘길 양을 계산식으로 찾음)", None, False),
]
# 조작 비용이 이득보다 커서 구멍 판정에서 빼는 조작 (참고로만 보임). M6: 가공 매출의 물건값을 대리점이 내야 하고
# 반품 기록이 없어 되돌리는 경로를 볼 수 없다 → 이득(장려금 10% 남짓)보다 비용(물건값 100%)이 큼 (12/07 결정)
COST_EXCLUDED = {"M6": "물건값(가공 매출 100%)을 대리점이 내야 해서 반품 없이는 손해 — 반품 데이터 없음, 비용 미반영이라 참고로만"}


# ---------------------------------------------------------------- 계산

def _monthly(spec: dict, d: dict, pay: dict) -> dict:
    """반기 지급액을 달로 나눔: 첫 지급 구성요소의 나눔 재료(현행=청구, 산식=매출) 비율대로."""
    mat = spec["pay"][0]["split"]
    name = mat[1] if isinstance(mat, list) and mat[0] == "mat" and PS.MATERIALS[mat[1]][0] == "monthly" else "sales"
    out = {}
    for a in d["agencies"]:
        tot = sum(d[name][a][ym] for ym in P.PERIODS)
        out[a] = {ym: (pay[a] * d[name][a][ym] / tot if tot else 0.0) for ym in P.PERIODS}
    return out


def exec_amount(spec: dict, d: dict, pay: dict) -> float:
    """임원 결재 대상 금액: 관련자 그룹(엔진 판정, 정책의 판정 단위와 무관) 월 합산이 200만원을 넘는 달의 지급액 합."""
    mon = _monthly(spec, d, pay)
    tot = 0.0
    for ym in P.PERIODS:
        units = defaultdict(float)
        for a in d["agencies"]:
            units[d["unit_of"][(a, ym)]] += mon[a][ym]
        tot += sum(v for v in units.values() if v > engine.THRESHOLD_KRW)
    return tot


def measure(spec: dict, honest: dict, mod: dict, who: list[str]) -> dict:
    r0, r1 = PS.evaluate(spec, honest), PS.evaluate(spec, mod)
    s = lambda p: sum(p.get(a, 0.0) for a in who)  # noqa: E731
    return dict(gain=s(r1["pay"]) - s(r0["pay"]),
                exec=exec_amount(spec, mod, r1["pay"]) - exec_amount(spec, honest, r0["pay"]),
                hold=s(r1["hold"]) - s(r0["hold"]))


def _stat(v: list[float], sign: int) -> dict:
    hit = [x for x in v if x * sign > 0.5]
    return dict(n=len(hit), share=len(hit) / len(v) if v else 0.0, mean=st.mean(v) if v else 0.0,
                best=(max(v) if sign > 0 else min(v)) if v else 0.0)


def pool_of(d: dict) -> list[str]:
    return [a for a in d["agencies"] if a not in G01 and sum(d["sales"][a].values()) > 0]


def run_trials(spec: dict, d: dict, trials: int = TRIALS, seed: int = SEED) -> dict[str, list[dict]]:
    """조작마다 시도 기록: 정직한 데이터·조작한 데이터·가담 대리점·옮긴 금액·효과. 4단계 규칙 채점이 같은 시도를 다시 쓴다."""
    rng = random.Random(seed)
    pool = pool_of(d)
    out: dict[str, list[dict]] = {}
    for key, name, fn, sized in MANIPULATIONS:
        fn = fn or m7_factory(spec)
        recs = []
        for x in (SIZES if sized else (None,) * len(SIZES)):
            for _ in range(trials):
                honest, mod, who, mv = fn(d, rng, pool, x)
                recs.append(dict(honest=honest, mod=mod, who=who, moved=mv, size=x, **measure(spec, honest, mod, who)))
        out[key] = recs
    return out


def find(spec: dict, data: Optional[dict] = None, trials: int = TRIALS, seed: int = SEED,
         recs: Optional[dict] = None) -> dict:
    """정책 조합식 하나의 구멍 목록. 같은 시드면 같은 결과 (재현)."""
    PS.check(spec)
    d = data if data is not None else P.load_data()
    pool = pool_of(d)
    recs = recs if recs is not None else run_trials(spec, d, trials, seed)
    rows = []
    for key, name, fn, sized in MANIPULATIONS:
        res = recs[key]
        moved = [r["moved"] for r in res]
        gain = _stat([r["gain"] for r in res], +1)
        ex = _stat([r["exec"] for r in res], -1)
        hold = _stat([r["hold"] for r in res], -1)
        per = [r["gain"] / mv * 1e6 for r, mv in zip(res, moved) if mv]
        kinds = [k for k, s_ in (("돈", gain), ("결재 회피", ex), ("보류 회피", hold)) if s_["share"] >= HOLE_SHARE]
        excluded = COST_EXCLUDED.get(key)
        rows.append(dict(key=key, name=name, tries=len(res), gain=gain, exec=ex, hold=hold,
                         per_million=st.mean(per) if per else None, hole=bool(kinds) and not excluded, kinds=kinds,
                         excluded=excluded))
    return dict(label=spec["label"], say=PS.describe(spec), pool=len(pool), sizes=SIZES, trials=trials,
                rows=rows, holes=[r["key"] for r in rows if r["hole"]],
                closed=[r["key"] for r in rows if not r["hole"] and not r["excluded"]],
                excluded=[r["key"] for r in rows if r["excluded"]],
                note="1~6월 실제 데이터에 조작을 넣어 본 결과(G-01 제외). 조작 비용은 빼지 않음. 정황이지 부정 판단이 아님(M6).")


@lru_cache(maxsize=16)
def _find_cached(spec_json: str) -> dict:
    return find(json.loads(spec_json))


def find_cached(spec: dict) -> dict:
    """화면용: 같은 조합식이면 다시 계산하지 않는다."""
    return _find_cached(json.dumps(spec, ensure_ascii=False, sort_keys=True))


def compare(before: dict, after: dict) -> dict:
    """두 기준의 구멍 비교: 닫힌 구멍(앞 기준에만) · 새 구멍(뒤 기준에만) · 그대로."""
    b, a = set(before["holes"]), set(after["holes"])
    pm = lambda res: {r["key"]: r["per_million"] or 0.0 for r in res["rows"]}  # noqa: E731
    pb, pa = pm(before), pm(after)
    grown = sorted(k for k in a & b if pa[k] > 0 and pa[k] >= 2 * max(pb[k], 1.0))
    return dict(closed=sorted(b - a), opened=sorted(a - b), kept=sorted(a & b), grown=grown)


# ---------------------------------------------------------------- 실행 (python -X utf8 -m w07.policy_holes)

def _print(res: dict) -> None:
    print(f"\n[{res['label']}] {res['say']}")
    for r in res["rows"]:
        g, e, h = r["gain"], r["exec"], r["hold"]
        per = f"{r['per_million']:>9,.0f}" if r["per_million"] is not None else "        —"
        mark = ("참고(비용 미반영)" if r["excluded"] else "구멍: " + "·".join(r["kinds"]) if r["hole"] else "—")
        print(f"  {r['key']} {r['name']:<34} 돈 {g['n']:>3}/{r['tries']} (100만원당 {per}원, 최대 {g['best']:>10,.0f}) "
              f"결재회피 {e['n']:>3} 보류회피 {h['n']:>3}  → {mark}")


if __name__ == "__main__":
    d = P.load_data()
    units = PS.units_of(d, "group")
    q = sorted(sum(d["sales"][a][m] for a in ms for m in P.PERIODS) / 2 for ms in units.values())
    tier = PS.tiered_example([q[len(q) // 4], q[len(q) // 2], q[3 * len(q) // 4]])
    out = {}
    for sp in (PS.SPEC_A, PS.spec_b(d), PS.SPEC_C, tier):
        out[sp["label"]] = find(sp, d)
        _print(out[sp["label"]])
    a, c = out[PS.SPEC_A["label"]], out[PS.SPEC_C["label"]]
    print("\nA → C:", compare(a, c))
    print("C → 구간제:", compare(c, out[tier["label"]]))
