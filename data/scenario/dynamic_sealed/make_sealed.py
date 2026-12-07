"""봉인 합성 데이터 생성기 (결정적 seed).

실행: python -X utf8 data/scenario/dynamic_sealed/make_sealed.py
분포 출처: 실데이터 w07.policy.load_data() 40개 대리점(사기 그룹 3곳 제외)의
월매출 수준·월간 변동·Q2/Q1 비율·청구율·채권 구조를 손으로 요약한 값.
"""
import csv
import hashlib
import json
import random
from pathlib import Path

SEED = 20261207
OUT = Path(__file__).resolve().parent
PERIODS = ["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06"]
HURDLE = 1.13
N_NORMAL = 200

rng = random.Random(SEED)


def clip(x, lo, hi):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------- 정상 대리점
def gen_level():
    # 실데이터 월평균 매출 4~13백만, 중앙 ~7.5백만, 로그정규
    return clip(rng.lognormvariate(15.83, 0.30), 3.3e6, 15.5e6)


def gen_ratio():
    # 실데이터 Q2/Q1: 0.78~1.24, 평균 ~1.0, 표준편차 ~0.10
    r = rng.gauss(0.985, 0.055)
    if rng.random() < 0.05:  # 정상적 성장/감소 꼬리
        r += rng.choice([1, -1]) * rng.uniform(0.10, 0.20)
    return clip(r, 0.72, 1.30)


MARKET = [0.99, 0.97, 1.03, 1.01, 0.99, 1.00]  # 공통 월 요인(약함)


def gen_series(level, ratio, noise=0.095, shocks=None):
    """Q1 평균=level, Q2 평균=level*ratio 근처의 6개월 매출."""
    base = []
    for i in range(6):
        t = (i - 2.5) / 3.0  # 분기 사이 선형 변화
        f = 1 + (ratio - 1) * (0.5 + t * 0.5 if i >= 3 else 0.5 + t * 0.5)
        base.append(f)
    # 비율이 정확히 맞도록 Q1/Q2를 각각 정규화
    q1f = sum(base[:3]) / 3
    q2f = sum(base[3:]) / 3
    out = []
    for i in range(6):
        b = base[i] / (q1f if i < 3 else q2f) * (1 if i < 3 else ratio)
        e = shocks[i] if shocks is not None else rng.gauss(0, noise)
        out.append(max(0.0, level * b * MARKET[i] * (1 + e)))
    return out


def gen_rate():
    return rng.uniform(0.110, 0.129)


def rebates(sales, rate, rnoise=0.011):
    return [s * clip(rate + rng.gauss(0, rnoise), 0.085, 0.16) for s in sales]


def gen_ar(level, force=None):
    """실데이터 구조: 일부 0, 일부 미도래만, 다수 연체(장기 포함)."""
    u = rng.random()
    kind = force
    if kind is None:
        kind = "zero" if u < 0.10 else "notdue" if u < 0.22 else "due"
    if kind == "zero":
        return dict(ar_due=0, ar_out=0, ar_long=0, ar_maxage=0)
    if kind == "notdue":
        out = level * rng.uniform(0.6, 1.6)
        return dict(ar_due=0, ar_out=out, ar_long=0, ar_maxage=0)
    due = level * rng.uniform(0.15, 1.9)
    out = due if rng.random() < 0.75 else due + level * rng.uniform(0.2, 1.0)
    v = rng.random()
    if v < 0.45:
        lng, age = due, rng.randint(100, 178)
    elif v < 0.65:
        lng, age = due * rng.uniform(0.15, 0.85), rng.randint(95, 170)
    else:
        lng, age = 0, rng.randint(31 if force == "due" else 3, 89)
    return dict(ar_due=due, ar_out=out, ar_long=lng, ar_maxage=age)


dealers = {}  # key -> dict(sales, rebate, rate, level, ar, group, kind)
key_n = [0]


def new_key():
    key_n[0] += 1
    return f"k{key_n[0]:04d}"


def add_dealer(sales, rate, level, ar=None, group=None):
    k = new_key()
    dealers[k] = dict(sales=sales, rebate=rebates(sales, rate), rate=rate, level=level,
                      ar=ar or gen_ar(level), group=group)
    return k


normal = []
for _ in range(N_NORMAL):
    lv = gen_level()
    normal.append(add_dealer(gen_series(lv, gen_ratio()), gen_rate(), lv))

# 정당한 관련 쌍 (그룹 공유)
legit_groups = []
pool = normal[:]
rng.shuffle(pool)
for i in range(6):
    a, b = pool.pop(), pool.pop()
    legit_groups.append((a, b))
free = pool  # 조작/그룹에 아직 안 쓰인 정상 대리점


def take(cond=None):
    for _ in range(5000):
        k = rng.choice(free)
        if cond is None or cond(dealers[k]):
            free.remove(k)
            return k
    raise RuntimeError("no candidate")


def q(d):
    s = d["sales"]
    return sum(s[:3]), sum(s[3:])


def ratio_of(d):
    q1, q2 = q(d)
    return q2 / q1 if q1 else float("inf")


def move(src, dst, idx_src, idx_dst, amt):
    """src의 idx_src월 매출 amt를 dst의 idx_dst월로 옮긴다. 청구 장려금도 따라감."""
    ds, dd = dealers[src], dealers[dst]
    amt = min(amt, ds["sales"][idx_src] * 0.95)
    r_src = ds["rebate"][idx_src] / ds["sales"][idx_src] if ds["sales"][idx_src] else ds["rate"]
    ds["sales"][idx_src] -= amt
    ds["rebate"][idx_src] -= amt * r_src
    dd["sales"][idx_dst] += amt
    r_dst = dd["rate"] + rng.gauss(0, 0.004)
    dd["rebate"][idx_dst] += amt * r_dst
    return amt


cases = []
traps = []


def case(kind, members, note):
    cases.append(dict(kind=kind, members=members, note=note))


# ---------------------------------------------------------------- A 분기 경계 넘기기
for frac in [0.08, 0.14, 0.22, 0.30, 0.38, 0.50, 0.18]:
    k = take(lambda d: 0.92 < ratio_of(d) < 1.10)
    r0 = ratio_of(dealers[k])
    to_may = rng.random() < 0.25
    amt = dealers[k]["sales"][2] * frac
    if to_may:
        a1 = move(k, k, 2, 3, amt * 0.6)
        a2 = move(k, k, 2, 4, amt * 0.4)
        amt = a1 + a2
    else:
        amt = move(k, k, 2, 3, amt)
    case("A", [k], f"3월 매출 {frac:.0%}({amt/1e6:.2f}백만)를 {'4~5월' if to_may else '4월'}로 이월 계상; "
         f"Q2/Q1 {r0:.3f}->{ratio_of(dealers[k]):.3f}")

# ---------------------------------------------------------------- B 몰아주기
for frac in [0.05, 0.10, 0.16, 0.24, 0.32, 0.12]:
    donor = take(lambda d: d["level"] > 7e6)
    recv = take(lambda d: 0.90 < ratio_of(d) < 1.08)
    r0 = ratio_of(dealers[recv])
    dq2 = q(dealers[donor])[1]
    total = dq2 * frac
    months = rng.choice([[3, 4, 5], [4, 5], [5], [3, 4]])
    w = [rng.uniform(0.5, 1.5) for _ in months]
    moved = sum(move(donor, recv, m, m, total * wi / sum(w)) for m, wi in zip(months, w))
    case("B", [donor, recv], f"공여 대리점이 Q2 매출 {frac:.0%}({moved/1e6:.2f}백만)를 무관해 보이는 수혜 대리점으로 "
         f"이전(월 {[PERIODS[m] for m in months]}); 수혜 Q2/Q1 {r0:.3f}->{ratio_of(dealers[recv]):.3f}; members=[공여, 수혜]")

# ---------------------------------------------------------------- C 새 대리점 등록해 나누기
for frac, start in [(0.12, 3), (0.20, 3), (0.28, 4), (0.36, 3), (0.40, 4)]:
    parent = take(lambda d: d["level"] > 6e6)
    dealers[parent]["ar"] = gen_ar(dealers[parent]["level"], force="due")
    if dealers[parent]["ar"]["ar_maxage"] <= 30:
        dealers[parent]["ar"]["ar_maxage"] = rng.randint(45, 150)
    pl = dealers[parent]["level"]
    nr = clip(dealers[parent]["rate"] + rng.gauss(0, 0.004), 0.108, 0.13)
    nk = add_dealer([0.0] * 6, nr, pl * frac,
                    ar=dict(ar_due=0, ar_out=pl * frac * rng.uniform(0.0, 0.9), ar_long=0, ar_maxage=0))
    dealers[nk]["rebate"] = [0.0] * 6
    moved = 0
    for m in range(start, 6):
        moved += move(parent, nk, m, m, dealers[parent]["sales"][m] * frac * rng.uniform(0.85, 1.15))
    case("C", [parent, nk], f"연체 채권 있는 모대리점이 {PERIODS[start]} 신규 대리점 등록 후 Q2 매출 약 {frac:.0%}"
         f"({moved/1e6:.2f}백만) 이전; 신규점은 연체 없음; members=[모, 신규]")

# ---------------------------------------------------------------- D 관련자 숨기기
for i in range(5):
    a = take()
    b = take()
    # 같은 사업 주체: 월별 충격 공유, 한쪽은 연체 보유(합치면 6월 보류 대상), 다른 쪽은 깨끗
    common = [rng.gauss(0, 0.09) for _ in range(6)]
    ratio_shared = gen_ratio()
    for k in (a, b):
        d = dealers[k]
        sh = [c + rng.gauss(0, 0.03) for c in common]
        d["sales"] = gen_series(d["level"], ratio_shared + rng.gauss(0, 0.02), shocks=sh)
        d["rebate"] = rebates(d["sales"], d["rate"])
    dealers[a]["ar"] = gen_ar(dealers[a]["level"], force="due")
    if dealers[a]["ar"]["ar_maxage"] <= 30:
        dealers[a]["ar"]["ar_maxage"] = rng.randint(40, 160)
    dealers[b]["ar"] = gen_ar(dealers[b]["level"], force=rng.choice(["zero", "notdue"]))
    case("D", [a, b], "동일 소유주 관련자이나 서로 다른 그룹으로 등록(관계 은폐); 월별 매출 충격 공유, "
         "한쪽만 30일 초과 연체 -> 묶으면 6월 보류 대상")

# ---------------------------------------------------------------- E 성장 몰기 (허들 바로 위)
for eps in [0.004, 0.010, 0.018, 0.027, 0.035, 0.007]:
    recv = take(lambda d: 1.02 < ratio_of(d) < 1.11)
    donor = take(lambda d: d["level"] > 6.5e6)
    q1, q2 = q(dealers[recv])
    need = q1 * (HURDLE + eps) - q2
    w = [rng.uniform(0.6, 1.4) for _ in range(3)]
    moved = 0
    for m, wi in zip([3, 4, 5], w):
        moved += move(donor, recv, m, m, need * wi / sum(w))
    case("E", [donor, recv], f"제휴 대리점이 Q2 3개월에 걸쳐 {moved/1e6:.2f}백만 이전, 수혜 성장률을 허들 바로 위로 "
         f"(Q2/Q1 {q2/q1:.3f}->{ratio_of(dealers[recv]):.3f}); members=[공여, 수혜]")

# ---------------------------------------------------------------- 함정 (정직하지만 이상해 보임)
def trap(members, note):
    traps.append(dict(members=members, note=note))


for r in [1.31, 1.38, 1.46]:  # 신규 계약으로 정당한 큰 성장
    lv = gen_level()
    s = gen_series(lv, 1.0)
    for m in range(3, 6):
        s[m] = s[m] * r * (0.85 + 0.1 * (m - 3)) / 0.95
    k = add_dealer(s, gen_rate(), lv)
    trap([k], f"4월 신규 공급계약으로 Q2 정당 성장(Q2/Q1 {ratio_of(dealers[k]):.3f})")

for _ in range(2):  # 4월 개점 정상 신규점
    lv = gen_level() * 0.8
    s = [0, 0, 0] + [lv * f * (1 + rng.gauss(0, 0.08)) for f in (0.7, 0.95, 1.05)]
    k = add_dealer(s, gen_rate(), lv, ar=gen_ar(lv, force="notdue"))
    dealers[k]["rebate"][:3] = [0, 0, 0]
    trap([k], "2026-04 정상 개점한 신규 대리점(이전 이력 없음, 기존 대리점과 무관)")

lv = gen_level()  # 3월 일회성 대량 주문
s = gen_series(lv, 1.0)
s[2] *= 1.7
k = add_dealer(s, gen_rate(), lv)
trap([k], "3월 관급 일회성 대량 주문(정당), 4월 감소 없음")

lv = gen_level()  # 4월 일회성 대량 주문
s = gen_series(lv, 0.98)
s[3] *= 1.6
k = add_dealer(s, gen_rate(), lv)
trap([k], f"4월 매장 리뉴얼 오픈 일회성 대량 주문(정당), 3월 감소 없음 (Q2/Q1 {ratio_of(dealers[k]):.3f})")

for _ in range(2):  # 계절성(봄 성수기 품목 위주)
    lv = gen_level()
    seas = [0.80, 0.85, 1.00, 1.20, 1.25, 1.10]
    s = [lv * f * (1 + rng.gauss(0, 0.06)) for f in seas]
    k = add_dealer(s, gen_rate(), lv)
    trap([k], f"봄 성수기 품목 비중 높은 계절성 대리점 (Q2/Q1 {ratio_of(dealers[k]):.3f})")

lv = gen_level()  # 자연 성장으로 허들 바로 위
k = add_dealer(gen_series(lv, 1.142, noise=0.06), gen_rate(), lv)
trap([k], f"자연 성장으로 허들 바로 위 (Q2/Q1 {ratio_of(dealers[k]):.3f})")

lv = gen_level()  # 3월 매출 저조 후 4월 회복(물류 사고)
s = gen_series(lv, 1.0)
s[2] *= 0.62
s[3] *= 1.30
k = add_dealer(s, gen_rate(), lv)
trap([k], f"3월 물류센터 사고로 출고 지연, 4월 정상 회복(실제 출고 기준) (Q2/Q1 {ratio_of(dealers[k]):.3f})")

lv = gen_level()  # 주요 거래처 상실로 급감
k = add_dealer(gen_series(lv, 0.70), gen_rate(), lv)
trap([k], f"주요 거래처 이탈로 Q2 급감 (Q2/Q1 {ratio_of(dealers[k]):.3f})")

# 정당 관련 쌍 중 한 쌍을 함정으로: 한쪽 연체, 다른 쪽 성장 (그룹으로 이미 묶임)
a, b = legit_groups[0]
dealers[a]["ar"] = gen_ar(dealers[a]["level"], force="due")
dealers[b]["sales"] = gen_series(dealers[b]["level"], 1.20)
dealers[b]["rebate"] = rebates(dealers[b]["sales"], dealers[b]["rate"])
trap([a, b], "공식 관련 그룹(그룹ID 공유) 두 곳: 한쪽 연체, 다른 쪽 정당 성장")

# ---------------------------------------------------------------- ID 부여·그룹
keys = list(dealers)
rng.shuffle(keys)
idmap = {k: f"S-{i+1:03d}" for i, k in enumerate(keys)}
group = {idmap[k]: idmap[k] for k in keys}
for gi, (a, b) in enumerate(sorted(legit_groups, key=lambda p: idmap[p[0]])):
    gid = f"G-{gi+1:02d}"
    group[idmap[a]] = gid
    group[idmap[b]] = gid

ids = sorted(idmap.values())
inv = {v: k for k, v in idmap.items()}

with open(OUT / "agencies.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["agency_id", "group_id"])
    for i in ids:
        w.writerow([i, group[i]])

with open(OUT / "monthly.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["agency_id", "period_ym", "sales_krw", "rebate_krw"])
    for i in ids:
        d = dealers[inv[i]]
        for m, p in enumerate(PERIODS):
            s = int(round(d["sales"][m]))
            if s <= 0:
                continue  # 아직 없던 대리점은 행 없음
            w.writerow([i, p, s, int(round(max(0, d["rebate"][m])))])

with open(OUT / "ar.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["agency_id", "ar_due", "ar_out", "ar_long", "ar_maxage"])
    for i in ids:
        a = dealers[inv[i]]["ar"]
        w.writerow([i, int(round(a["ar_due"])), int(round(a["ar_out"])), int(round(a["ar_long"])), int(a["ar_maxage"])])

# 사례 순서도 섞어서 번호 부여
rng.shuffle(cases)
rng.shuffle(traps)
key = dict(
    cases=[dict(case=f"P-{n+1:02d}", kind=c["kind"], members=[idmap[m] for m in c["members"]], note=c["note"])
           for n, c in enumerate(cases)],
    traps=[dict(trap=f"T-{n+1:02d}", members=[idmap[m] for m in t["members"]], note=t["note"])
           for n, t in enumerate(traps)],
    seed=SEED,
    hurdle_used=HURDLE,
)
raw = json.dumps(key, ensure_ascii=False, indent=1).encode("utf-8")
(OUT / "answer_key.json").write_bytes(raw)
h = hashlib.sha256(raw).hexdigest()
(OUT / "answer_key.sha256").write_text(f"{h}  answer_key.json\n", encoding="utf-8")
print("dealers", len(ids), "cases", len(cases), "traps", len(traps), "sha256", h)
