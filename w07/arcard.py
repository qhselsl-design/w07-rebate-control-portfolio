"""채권 카드 (11/27, 채권관리팀확장 §11 1단계 · 가정목록 G48·G49).

채권 검토(코드 이름 채권협의) 때 채권관리팀이 볼 대리점별(관련자 그룹은 그룹) 카드.
- 코드: 연체일수·지급일 기준 연체·연령분석·잔액·연체율·장기연체율·회수율·회수 이력·입금 기록·대사 차이(X4·X5)·
  장려금 이력·상계가능·예외(최근 입금, 장기연체 비중 낮음, 연체 < 장려금, 잔액 과대 가능)를 계산한다.
  예외는 기본안(전액 상계)을 다시 볼 이유만 고른다. '입금 기록 없음'은 입금 파일이 일부 기록이라 예외로 치지 않고,
  90일 초과 채권에 '입금이 회수액보다 많음'이 있을 때만 잔액이 실제보다 클 수 있어 예외로 둔다(11/27 조정: 19곳 중 18곳에 붙던 소음 제거).
- AI: 카드를 읽고 3줄 브리핑과 추천(전액 상계 / 일부 상계 / 그대로 지급 / 보류)을 낸다. 기본안과 다른 추천은 예외 근거가 있어야 한다.
- 코드 검사: 숫자는 카드에 있는 값만, 선택지·금액 한도, 단정 표현. 실패하면 규칙 문장(기본안).
- 추천은 결정 칸을 미리 채우는 값이고, 확정은 채권관리팀(추천과 다르면 사유, M4).
원칙: 원본은 고치지 않는다. 잔액·상계는 채권 파일 기준, 입금 파일은 일부 기록(X5)이라 대사·정황에만 쓴다.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date
from typing import Callable, Optional

from . import config, verify

PLAN_PROMPT_VERSION = "pc2-20261201"  # pc2: 정상 건 회수 계획도 여러 회차(최대 6, 3회차 넘으면 장기 사유) — 채권 검토와 같은 기준 숫자  # pc1: 이번 회차까지 1~3회
PROMPT_VERSION = "c5e-20261130"  # c5: 회수 계획 기간·횟수를 AI가 정함(6회차 상한, 빈 회차 없음) + 틀리면 다시 짜기  # c4: 상계 뒤 남은 90일 초과 채권의 회수 계획 초안(분할)  # c3: 부서 신호(다른 부서의 눈에 띄는 사실)도 재료로  # c2: 7/1 이후 입금 추정·회수 계획·보류 정리·원인 분류
BASE_DATE = date(2026, 6, 30)   # X3: aging_days 기준일
RECENT_DAYS = 30                # [가정] 기준일 전 30일 안 입금 = 최근 입금
LOW_LONG_PCT = 30               # [가정] 장기연체율이 이 값 이하면 '장기연체 비중 낮음' 예외 (대부분 정상 회수 중)
BUCKETS = [("만기 전", 0, 0), ("1~30", 1, 30), ("31~60", 31, 60), ("61~90", 61, 90), ("90 초과", 91, 10 ** 9)]
CHOICES = ["전액 상계", "일부 상계", "그대로 지급", "회수 계획 확인 후 지급", "보류"]
CAUSES = ["입금 기록 누락", "부분 입금 기록", "선입금(청구 전 입금)", "연결 오류", "상계 처리분", "원인 불명"]
RULE_CAUSE = {"입금 기록 없음": "입금 기록 누락", "입금이 더 적음": "부분 입금 기록", "입금이 더 많음": "연결 오류"}
# X4·X5 확인 결과 (11/27, 채권관리팀확장 §3 '해결 = 확인하고 결과를 기록'). 원인 후보 → 결과 미리 채움
RECON_RESULTS = ["채권 기준 맞음", "입금 기록 누락", "연결 오류", "상계 처리분", "추가 확인"]
CAUSE_TO_RESULT = {"입금 기록 누락": "입금 기록 누락", "부분 입금 기록": "입금 기록 누락", "연결 오류": "연결 오류",
                   "상계 처리분": "상계 처리분", "선입금(청구 전 입금)": "추가 확인", "원인 불명": "추가 확인"}
TOP_N = 3  # 한 번에 확인할 입금·회수 차이 (확인된 것은 빼고 다음 것)
AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?%")


def bucket(days: int) -> str:
    return next(n for n, lo, hi in BUCKETS if lo <= days <= hi)


def pct(a: int, b: int) -> Optional[int]:
    return round(a / b * 100) if b else None


# ---------------------------------------------------------------- 대사 (X4·X5)

def recon(receivables, deposits, relink: Optional[dict] = None) -> tuple[dict, list]:
    """채권별 대사: 회수액(청구 − 잔액) vs 연결된 입금 합. 결과 ({ar_id: {...}}, X4 목록).
    relink: 채권관리팀이 '연결 오류'로 확인한 입금 → 맞는 채권 (확인 결과 반영, 원본 연결은 그대로)."""
    relink = relink or {}
    link = {d.deposit_id: relink.get(d.deposit_id, d.matched_ar_id) for d in deposits}
    by_ar = defaultdict(list)
    for d in deposits:
        if link[d.deposit_id]:
            by_ar[link[d.deposit_id]].append(d)
    ar_map = {r.ar_id: r for r in receivables}
    out = {}
    for r in receivables:
        got = r.amount - r.outstanding
        deps = by_ar.get(r.ar_id, [])
        dep = sum(d.amount for d in deps)
        kind = ("입금 기록 없음" if got > 0 and not deps else
                None if not deps or dep == got else "입금이 더 적음" if dep < got else "입금이 더 많음")
        out[r.ar_id] = {"회수액": got, "입금 합": dep, "차이": got - dep, "유형": kind, "입금": [d.deposit_id for d in deps]}
    x4 = []
    for d in deposits:
        if link[d.deposit_id] in ar_map and d.deposit_date < ar_map[link[d.deposit_id]].invoice_date:
            # A1 (코드): 같은 대리점, 입금일 이전 청구, 회수가 있는 채권 중 입금액과 회수액이 가까운 순으로 후보 2개
            cand = sorted((r for r in receivables if r.agency_id == d.agency_id and r.invoice_date <= d.deposit_date
                           and r.amount > r.outstanding), key=lambda r: (abs((r.amount - r.outstanding) - d.amount), r.ar_id))[:2]
            x4.append({"입금": d.deposit_id, "대리점": d.agency_id, "입금일": d.deposit_date.isoformat(), "채권": d.matched_ar_id,
                       "청구일": ar_map[d.matched_ar_id].invoice_date.isoformat(), "후보 채권": [r.ar_id for r in cand],
                       "원인 후보": "선입금(청구 전 입금)" if not cand else "연결 오류"})
    return out, x4


def estimate(receivables, deposits) -> tuple[list, list[dict]]:
    """7/1 이후 입금 반영 (G49 ⑥ [가정]): 연결 채권이 맞으면 그 채권, 아니면 그 대리점의 만기 오래된 미회수 채권부터 갚은 것으로 추정.
    원본은 고치지 않고 추정 잔액만 만든다. 결과 (추정 잔액을 넣은 채권 목록, 반영 내역)."""
    from dataclasses import replace
    left = {r.ar_id: r.outstanding for r in receivables}
    byid = {r.ar_id: r for r in receivables}
    applied = []
    for d in sorted((d for d in deposits if d.deposit_date > BASE_DATE), key=lambda d: (d.deposit_date, d.deposit_id)):
        rest, parts = d.amount, []
        own = [r for r in sorted(receivables, key=lambda r: (r.due_date, r.ar_id)) if r.agency_id == d.agency_id]
        m = byid.get(d.matched_ar_id)
        order = ([m] if m and m.agency_id == d.agency_id and m.invoice_date <= d.deposit_date else []) + own
        for r in order:
            n = min(rest, left[r.ar_id])
            if n > 0:
                left[r.ar_id] -= n
                rest -= n
                parts.append({"채권": r.ar_id, "금액": n})
        applied.append({"입금": d.deposit_id, "대리점": d.agency_id, "입금일": d.deposit_date.isoformat(), "금액": d.amount,
                        "반영": parts, "남은 금액": rest})
    return [replace(r, outstanding=left[r.ar_id]) for r in receivables], applied


def recon_by_agency(receivables, deposits) -> dict[str, dict]:
    """부서 신호 종합(A6)용 대리점별 대사 요약."""
    rc, x4 = recon(receivables, deposits)
    agency = {r.ar_id: r.agency_id for r in receivables}
    out = defaultdict(lambda: {"차이 건수": 0, "입금 기록 없음": 0, "날짜 안 맞는 입금": 0})
    for ar_id, v in rc.items():
        if v["유형"]:
            out[agency[ar_id]]["차이 건수"] += 1
            out[agency[ar_id]]["입금 기록 없음"] += v["유형"] == "입금 기록 없음"
    for x in x4:
        out[x["대리점"]]["날짜 안 맞는 입금"] += 1
    return dict(out)


# ---------------------------------------------------------------- 카드

def card(unit: str, members: list[str], rebate: int, can_offset: int, receivables, deposits, pay_date: date,
         rebate_hist: list[dict], signal_level: Optional[str] = None, plans: Optional[list[dict]] = None,
         hold: Optional[dict] = None, today: Optional[date] = None, checks: Optional[dict] = None) -> dict:
    """한 판단 단위의 채권 카드. 숫자는 모두 원본(채권·입금·장려금) 값에서 계산한다. 계좌번호·이름은 넣지 않는다(G35)."""
    mem = set(members)
    ars = sorted((r for r in receivables if r.agency_id in mem), key=lambda r: (r.due_date, r.ar_id))
    deps = sorted((d for d in deposits if d.agency_id in mem), key=lambda d: (d.deposit_date, d.deposit_id))
    checks = checks or {}
    done = {k for k, v in checks.items() if v["결과"] != "추가 확인"}  # 확인 끝난 차이 (추가 확인은 다시 뜸)
    relink = {k: v["대상 채권"] for k, v in checks.items() if v["결과"] == "연결 오류" and v.get("대상 채권")}
    rc, x4 = recon(ars, deps, relink)
    x4 = [x for x in x4 if x["입금"] not in done]
    gap = (pay_date - BASE_DATE).days
    rows, ages = [], {n: 0 for n, _, _ in BUCKETS}
    for r in ars:
        if r.outstanding > 0:
            ages[bucket(r.aging_days)] += r.outstanding
        rows.append({"채권": r.ar_id, "대리점": r.agency_id, "청구일": r.invoice_date.isoformat(), "만기일": r.due_date.isoformat(),
                     "청구액": r.amount, "잔액": r.outstanding, "회수액": r.amount - r.outstanding,
                     "연체일": r.aging_days, "지급일 기준 연체일": r.aging_days + gap if r.outstanding > 0 else None,
                     "구간": bucket(r.aging_days), "대사": rc[r.ar_id]["유형"], "대사 차이": rc[r.ar_id]["차이"],
                     "확인 결과": (checks.get(r.ar_id) or {}).get("결과")})
    bal = sum(r.outstanding for r in ars)
    over = sum(r.outstanding for r in ars if r.aging_days > 0)
    long_ = sum(r.outstanding for r in ars if r.aging_days > config.OVERDUE_DAYS)
    billed = sum(r.amount for r in ars)
    collect = pct(billed - bal, billed)
    gaps = sorted((x for x in rows if x["대사"] and x["채권"] not in done), key=lambda x: -abs(x["대사 차이"]))
    confirmed = [x for x in rows if x["대사"] and x["채권"] in done]
    c = {"단위": unit, "대리점": sorted(members), "기준일": BASE_DATE.isoformat(), "맞출 지급일": pay_date.isoformat(),
         "장려금": rebate, "상계가능": can_offset, "90일 초과 잔액": long_, "미회수 잔액": bal, "채권 건수": len(ars),
         "연체율%": pct(over, bal), "장기연체율%": pct(long_, bal), "회수율%": collect,
         "연령분석": ages, "채권": rows,
         "입금 기록": [{"입금": d.deposit_id, "대리점": d.agency_id, "입금일": d.deposit_date.isoformat(), "금액": d.amount,
                     "연결 채권": d.matched_ar_id or "-"} for d in deps],
         "입금 안내": "입금 파일 기준 · 일부 기록 (X5)",
         "대사 차이": {"건수": len(gaps), "입금 기록 없음": sum(x["대사"] == "입금 기록 없음" for x in gaps),
                     "상위": [{"채권": x["채권"], "유형": x["대사"], "차이": x["대사 차이"],
                              "원인 후보": RULE_CAUSE[x["대사"]]} for x in gaps[:TOP_N]],
                     "날짜 안 맞는 입금": x4,
                     "확인됨": [{"채권": x["채권"], "결과": x["확인 결과"]} for x in confirmed] +
                              [{"입금": k, "결과": "연결 오류", "대상 채권": v} for k, v in sorted(relink.items())
                               if any(d.deposit_id == k for d in deps)]},
         "장려금 이력": rebate_hist, "상계 처리 내역": "원본 기록 없음 (이번 결정부터 쌓임)",
         "부서 신호 종합": signal_level}
    ex = []
    recent = [d for d in deps if 0 <= (BASE_DATE - d.deposit_date).days <= RECENT_DAYS]
    if recent:
        ex.append(("최근 입금", f"기준일 전 {RECENT_DAYS}일 안 입금 {len(recent)}건 {sum(d.amount for d in recent):,}원"))
    long_pct = pct(long_, bal)
    if long_pct is not None and long_pct <= LOW_LONG_PCT:
        ex.append(("장기연체 비중 낮음", f"장기연체율 {long_pct}% (미회수 {bal:,}원 중 90일 초과 {long_:,}원)"))
    if 0 < long_ < rebate:
        ex.append(("연체 < 장려금", f"90일 초과 {long_:,}원 < 장려금 {rebate:,}원 → 상계 후 {rebate - long_:,}원 지급"))
    more = [x for x in rows if x["대사"] == "입금이 더 많음" and x["연체일"] > config.OVERDUE_DAYS and x["채권"] not in done]
    if more:
        ex.append(("잔액 과대 가능", f"90일 초과 채권 {', '.join(x['채권'] for x in more)}에 회수액보다 입금이 "
                                f"{sum(-x['대사 차이'] for x in more):,}원 많음 → 상계 전 잔액 확인 필요"))
    # ⑥ 7/1 이후 입금 반영 (추정, 확정은 채권관리팀)
    post = [d for d in deps if d.deposit_date > BASE_DATE]
    if post:
        est, applied = estimate(ars, post)
        est_long = sum(r.outstanding for r in est if r.aging_days > config.OVERDUE_DAYS)
        c.update({"7/1 이후 입금": applied, "추정 잔액": sum(r.outstanding for r in est), "추정 90일 초과 잔액": est_long,
                  "추정 안내": "7/1 이후 입금은 만기 오래된 채권부터 갚은 것으로 추정 · 확정은 채권관리팀 (G49 ⑥)"})
        ex.append(("7/1 이후 입금", f"7/1 이후 입금 {len(post)}건 {sum(d.amount for d in post):,}원 → 90일 초과 추정 잔액 "
                                  f"{est_long:,}원" + (" (상계가능보다 작음)" if est_long < can_offset else "")))
    # ⑤ 회수 계획 이행 추적 (A10)
    tracked = []
    for pl in plans or []:
        got = sum(d.amount for d in deps if d.agency_id in pl["대리점"] and pl["결정일"] <= d.deposit_date.isoformat() <= pl["날짜"])
        due_passed = today is not None and today.isoformat() > pl["날짜"]
        st = ("이행" if got >= pl["금액"] else "진행 중" if not due_passed else "일부 이행" if got else "미이행")
        tracked.append(dict(pl, **{"입금 합": got, "상태": st}))
        if st in ("일부 이행", "미이행"):
            ex.append(("회수 계획 " + st, f"회수 계획 {pl['금액']:,}원({pl['날짜']}까지) 중 입금 {got:,}원 · {pl['업무']}"))
    if tracked:
        c["회수 계획"] = tracked
    # ⑧ 보류 정리 (A9): 보류 사유 → 그동안 들어온 입금 → 확인 결과
    if hold:
        since = [d for d in deps if d.deposit_date.isoformat() >= hold["보류일"]]
        c["보류 정리"] = {"유형": hold["유형"], "해제 조건": hold["해제 조건"], "기한": hold["기한"],
                       "그동안 들어온 입금": [{"입금": d.deposit_id, "입금일": d.deposit_date.isoformat(), "금액": d.amount}
                                       for d in since], "확인 결과": hold.get("확인 결과") or "확인 대기 중"}
    c["예외"] = [{"id": f"{unit}-E{i}", "종류": k, "사실": v} for i, (k, v) in enumerate(ex, 1)]
    # 11/27 월별 신규 연체: 6월에 새로 90일을 넘은 잔액(연체 91~120일) · 30일 안에 90일을 넘을 잔액(61~90일)
    c["신규 연체"] = {"6월 새로 90일 초과": sum(r.outstanding for r in ars if 91 <= r.aging_days <= 120),
                    "30일 안에 90일 초과 예정": sum(r.outstanding for r in ars if 61 <= r.aging_days <= 90)}
    # 11/27 그룹 단위 채권 지표: 그룹이면 구성원별 미회수·90일 초과·회수율
    if len(mem) > 1:
        c["대리점별"] = []
        for aid in sorted(mem):
            mine = [r for r in ars if r.agency_id == aid]
            b_ = sum(r.outstanding for r in mine)
            c["대리점별"].append({"대리점": aid, "미회수": b_,
                               "90일 초과": sum(r.outstanding for r in mine if r.aging_days > config.OVERDUE_DAYS),
                               "회수율%": pct(sum(r.amount for r in mine) - b_, sum(r.amount for r in mine))})
    # 이번에 확인할 대사 (X5 상위 + X4): 채권 검토 결정 때 결과를 받는다
    c["확인할 대사"] = ([{"키": x["채권"], "종류": "입금·회수 차이", "내용": f"{x['유형']} {x['차이']:,}원"} for x in c["대사 차이"]["상위"]]
                     + [{"키": x["입금"], "종류": "날짜 안 맞는 입금", "내용": f"{x['채권']} 청구 {x['청구일']} > 입금 {x['입금일']}",
                         "후보 채권": x["후보 채권"]} for x in x4])
    return c


def prefill_checks(c: dict, rec: Optional[dict]) -> dict[str, dict]:
    """확인할 대사의 결과 미리 채움: AI(또는 규칙) 원인 후보 → 결과. 날짜 안 맞는 입금은 후보 채권이 있으면 '연결 오류 + 첫 후보'."""
    cause = {x["채권"]: x["원인"] for x in (rec or {}).get("원인") or rule_causes(c)}  # 회수 계획 카드는 규칙 원인 후보
    out = {}
    for it in c.get("확인할 대사", []):
        if it["종류"] == "날짜 안 맞는 입금":
            out[it["키"]] = ({"결과": "연결 오류", "대상 채권": it["후보 채권"][0]} if it["후보 채권"]
                            else {"결과": "추가 확인", "대상 채권": ""})
        else:
            out[it["키"]] = {"결과": CAUSE_TO_RESULT.get(cause.get(it["키"]), "추가 확인"), "대상 채권": ""}
    return out


def baseline(c: dict) -> tuple[str, int]:
    """코드 기본안 (선택, 상계액): 상계가능이 있으면 전액 상계. 7/1 이후 입금으로 90일 초과 추정 잔액이 상계가능보다 작으면
    그 금액만 일부 상계(0이면 그대로 지급) — 실제 빚보다 많이 상계하지 않게 (G49 ⑥)."""
    can, est = c["상계가능"], c.get("추정 90일 초과 잔액")
    if est is not None and est < can:
        return ("일부 상계", est) if est > 0 else ("그대로 지급", 0)
    return ("전액 상계", can) if can > 0 else ("그대로 지급", 0)


def rule_causes(c: dict) -> list[dict]:
    """대사 차이 원인 후보 (규칙, A2 대체): 유형별 기본 원인 + 날짜 안 맞는 입금은 후보 채권."""
    out = [{"채권": x["채권"], "원인": x["원인 후보"], "근거": f"{x['유형']} {x['차이']:,}원"} for x in c["대사 차이"]["상위"]]
    out += [{"채권": x["채권"], "원인": x["원인 후보"], "근거": f"{x['입금']} 입금일 {x['입금일']} < 청구일 {x['청구일']}"
             + (f" · 후보 {', '.join(x['후보 채권'])}" if x["후보 채권"] else "")} for x in c["대사 차이"]["날짜 안 맞는 입금"]]
    return out


# ---------------------------------------------------------------- 회수 계획 초안 (11/30, [가정] G54)
# 상계(또는 지급) 뒤에도 남는 90일 초과 채권은 회수 계획을 받는다. 11/30 수정: 기간·횟수는 AI가 대리점 사정을 보고 정하고
# 코드는 울타리만 검사한다 — 첫 회수는 1회차 마감 안, 마지막 회수 전까지 회차마다 1번 이상, 6회차 마감이 상한,
# 3회차를 넘으면 '장기 계획'(사유 필수). 회수 계획 확인(지급일 90일 초과)은 이번 회차 마감까지 전액(바닥선, 회차 1개).

def remaining(c: dict, offset_amt: int) -> int:
    """상계 뒤 남는 90일 초과 채권 (채권 파일 잔액 기준)."""
    return max(0, int(c.get("90일 초과 잔액") or 0) - int(offset_amt or 0))


def default_schedule(rem: int, cuts: list[str]) -> list[dict]:
    """코드 기본안 (AI 초안이 다시 짜도 검사 밖일 때만): 표준 기간(3회차, 회차가 그보다 적으면 그만큼)에 고르게, 천원 단위."""
    if rem <= 0 or not cuts:
        return []
    n = min(config.PLAN_STD_RUNS, len(cuts))
    each = rem // n // 1000 * 1000
    out = [{"기한": d, "금액": each} for d in cuts[:n]]
    out[-1]["금액"] += rem - each * n
    return [x for x in out if x["금액"] > 0]


def plan_issues(sched, rem: int, cuts: list[str], today: str) -> tuple[list[dict] | None, list[str]]:
    """분할 일정 검사 ([가정] G54): 합계 = 남은 금액, 기한은 오늘 뒤·오름차순, 첫 회수는 1회차 마감 안,
    마지막은 상한(마지막 회차 마감) 안, 마지막 회수 전까지 회차마다 1번 이상. 돌려줌: (통과한 일정 또는 None, 틀린 이유)."""
    try:
        out = [{"기한": str(x["기한"])[:10], "금액": int(x["금액"])} for x in sched or []]
    except (KeyError, TypeError, ValueError):
        return None, ["형식이 틀림 (기한·금액)"]
    if not out:
        return None, ["일정이 비어 있음"]
    bad = []
    tot = sum(x["금액"] for x in out)
    if tot != rem:
        bad.append(f"합계 {tot:,}원 ≠ 남는 금액 {rem:,}원")
    if any(x["금액"] <= 0 for x in out):
        bad.append("0원 이하 회차가 있음")
    ds = [x["기한"] for x in out]
    if ds != sorted(ds):
        bad.append("기한이 날짜 순서가 아님")
    if any(d <= today for d in ds):
        bad.append(f"기한이 오늘({today}) 이전")
    if min(ds) > cuts[0]:
        bad.append(f"첫 회수가 1회차 마감({cuts[0]})보다 늦음")
    if max(ds) > cuts[-1]:
        bad.append(f"마지막 회수가 상한({cuts[-1]})을 넘음")
    gaps = [i + 2 for i in range(len(cuts) - 1)
            if max(ds) > cuts[i] and not any(cuts[i] < d <= cuts[i + 1] for d in ds)]
    if gaps:
        bad.append(f"회수 없는 회차가 있음 ({', '.join(f'{g}회차' for g in gaps)}) — 회차마다 1번 이상")
    return (None, bad) if bad else (out, [])


def check_schedule(sched, rem: int, cuts: list[str], today: str) -> list[dict] | None:
    return plan_issues(sched, rem, cuts, today)[0]


def is_long(sched, cuts: list[str]) -> bool:
    """3회차(표준) 마감을 넘는 일정 = 장기 계획 (사유 필수)."""
    std = cuts[min(config.PLAN_STD_RUNS, len(cuts)) - 1] if cuts else ""
    return bool(sched) and max(x["기한"] for x in sched) > std


def rescale(sched: list[dict], rem: int, cuts: list[str]) -> list[dict]:
    """금액만 비례로 맞춘다 (기한은 그대로, 마지막 회가 끝수). 상계 선택이 바뀌었거나 AI 초안 합계만 틀렸을 때. 안 되면 기본안."""
    if rem <= 0:
        return []
    try:
        sched = sorted(({"기한": str(x["기한"])[:10], "금액": max(0, int(x["금액"]))} for x in sched or []),
                       key=lambda x: x["기한"])
    except (KeyError, TypeError, ValueError):
        sched = []
    tot = sum(x["금액"] for x in sched)
    if not sched or tot <= 0:
        return default_schedule(rem, cuts)
    out = [{"기한": x["기한"], "금액": rem * x["금액"] // tot} for x in sched]
    out[-1]["금액"] += rem - sum(x["금액"] for x in out)
    out = [x for x in out if x["금액"] > 0]
    return out if check_schedule(out, rem, cuts, "0000-00-00") else default_schedule(rem, cuts)


def _cuts(c: dict, fallback: str | None = None) -> list[str]:
    dl = c.get("회수 기한") or {}
    return dl.get("회차") or [x for x in (dl.get("1차") or fallback or c.get("맞출 지급일"),) if x]


def _plan_from(rem: int, cuts: list[str], today: str, ai_sched, memo: str) -> dict:
    """AI 일정 → 통과면 AI, 합계만 틀리면 기한은 두고 금액 맞춤, 그 밖이면 코드 기본안 (틀린 이유는 '문제'에 남겨 다시 짜기에 씀)."""
    ok, issues = plan_issues(ai_sched, rem, cuts, today) if ai_sched else (None, [])
    fix = None
    if not ok and ai_sched and issues and all(x.startswith("합계") for x in issues):
        fix = rescale(ai_sched, rem, cuts)
        fix = fix if check_schedule(fix, rem, cuts, today) else None
    if ok:
        src, sched = "AI", ok
    elif fix:
        src, sched = "AI (금액만 맞춤)", fix
    else:
        src, sched = "코드 기본안", default_schedule(rem, cuts)
    out = {"남은 90일 초과": rem, "분할": sched, "메모": memo if src != "코드 기본안" else "", "출처": src,
           "회차": cuts, "1차 기한": cuts[0] if cuts else None, "최종 기한": cuts[-1] if cuts else None,
           "장기": is_long(sched, cuts)}
    if ai_sched and src != "AI":
        out["문제"], out["AI 원안"] = issues, ai_sched
    return out


def plan_letter_md(c: dict, names: dict, sched: list[dict], offset_amt: int, memo: str = "", final: bool = False,
                   internal: bool = False, long_why: str = "") -> str:
    """대리점 발송용 '판매장려금 상계 및 매출채권 회수 계획 안내' (마크다운 → PDF). 11/30: 상계 통지와 회수 계획을 한 문서로.
    무슨 문제(만기 지난 대금) → 그래서 장려금에서 얼마 상계(대상 채권) → 남은 대금을 언제 얼마씩. 숫자는 확정값·초안 그대로(AI가 다시 쓰지 않음).
    대외 문서라 내부 판단·규칙 이름은 쓰지 않는다."""
    aids = c["대리점"]
    head = names.get(aids[0], aids[0])
    who = ", ".join(f"{names.get(a, a)} ({a})" for a in aids)
    period = next((h["월"] for h in reversed(c.get("장려금 이력", [])) if h.get("원본 상태") != "승인"), "")
    period_txt = f"{int(period[:4])}년 {int(period[5:])}월분 " if period else ""
    rebate, pay = int(c.get("장려금") or 0), c.get("맞출 지급일", "")
    late = [r for r in c.get("채권", []) if r.get("잔액", 0) > 0 and (r.get("구간") == "90 초과" or (r.get("지급일 기준 연체일") or 0) > 90)]
    late.sort(key=lambda r: (r["만기일"], r["채권"]))
    late_sum = sum(r["잔액"] for r in late)
    take, alloc = offset_amt, []
    for r in late:  # 상계는 만기가 오래된 채권부터 ([가정] G49 ④와 같은 순서)
        if take <= 0:
            break
        n = min(take, r["잔액"])
        alloc.append((r, n))
        take -= n
    rem = sum(x["금액"] for x in sched)
    out = [f"# 판매장려금 상계 및 매출채권 회수 계획 안내 ({'확정' if final else '초안 · 대리점 확인 전'})", "",
           f"{head} 대표님께", "",
           "## 1. 안내 드리는 이유", "",
           f"{c.get('기준일', '')} 기준 귀사의 외상 매출 대금 중 만기가 지나 90일을 넘었거나 지급일({pay})까지 90일을 넘게 되는 "
           f"대금이 **{late_sum:,}원** 있습니다.", "",
           "| 매출채권 | 만기일 | 연체일(지급일 기준) | 잔액 |", "|---|---|---|---|"]
    out += [f"| {r['채권']} | {r['만기일']} | {r.get('지급일 기준 연체일') or r['연체일']}일 | {r['잔액']:,}원 |" for r in late]
    out += ["", "## 2. 판매장려금 상계", ""]
    if offset_amt > 0:
        out += [f"{period_txt}판매장려금 {rebate:,}원 중 **{offset_amt:,}원**을 위 대금과 상계"
                + (f"하고, 남은 {rebate - offset_amt:,}원을 {pay} 지급 회차에 송금합니다." if rebate > offset_amt
                   else f"합니다. 판매장려금 전액을 상계하므로 {pay} 지급 회차에 송금할 금액은 없습니다.")
                + " (민법 제492조·제493조에 따른 상계 의사 표시)", "",
                "| 상계 대상 매출채권 | 만기일 | 상계 금액 |", "|---|---|---|"]
        out += [f"| {r['채권']} | {r['만기일']} | {n:,}원 |" for r, n in alloc]
    else:
        out += [f"{period_txt}판매장려금 {rebate:,}원은 상계하지 않고 {pay} 지급 회차에 지급합니다. "
                "아래 회수 일정을 확인해 주시면 지급 절차를 진행합니다."]
    out += ["", "## 3. 남은 대금 회수 일정", "",
            f"상계 뒤에도 남는 대금 **{rem:,}원**은 아래 일정으로 입금해 주시기 바랍니다.", "",
            "| 회차 | 기한 | 금액 |", "|---|---|---|"]
    out += [f"| {i} | {x['기한']} | {x['금액']:,}원 |" for i, x in enumerate(sched, 1)]
    out += ["", "회차별 기한 안에 입금되지 않으면 남은 금액 전부의 기한이 즉시 도래한 것으로 보아(기한의 이익 상실) "
            "한꺼번에 청구하거나, 다음 지급 회차의 판매장려금에서 상계하거나 지급을 미룰 수 있습니다. "
            "상계 금액·대상 채권·일정에 이견이 있으시면 지급일 전까지 회신해 주시기 바랍니다.", "",
            "## 4. 확인", "", f"- 대리점: {who}", "", "대리점 대표자: ________________ (서명)   날짜: ____________", "",
            "— 채권관리팀 · 이 문서는 시스템이 만든 초안이며 발송 전 담당자가 확인합니다 (교육용 모의 문서)"]
    if internal:  # 11/30 내부 보관용: 대외 문서에 쓰지 않는 판단 근거 (지표·대사 차이·예외·AI 근거)
        dd = c.get("대사 차이") or {}
        out[0] = out[0].replace("안내 (", "안내 — 내부 보관용 (")
        out += ["", "## 5. 상계·회수 계획 판단 근거 (내부 보관 · 대리점 발송 제외)", "",
                "| 지표 | 값 |", "|---|---|",
                f"| 미회수 잔액 | {c.get('미회수 잔액', 0):,}원 |",
                f"| 90일 초과 잔액 | {c.get('90일 초과 잔액', 0):,}원 |",
                f"| 연체율 · 장기연체율 | {c.get('연체율%', '-')}% · {c.get('장기연체율%', '-')}% |",
                f"| 회수율 | {c.get('회수율%', '-')}% |",
                f"| 상계가능 (장려금과 90일 초과 중 작은 값) | {c.get('상계가능', 0):,}원 |",
                f"| 대사 차이 | {dd.get('건수', 0)}건 (입금 기록 없음 {dd.get('입금 기록 없음', 0)}건, "
                f"날짜 안 맞는 입금 {len(dd.get('날짜 안 맞는 입금', []))}건) · 입금 파일은 일부 기록 |"]
        ex = c.get("예외") or []
        if ex:
            out += ["", "**예외**"] + [f"- {e['종류']}: {e['사실']}" for e in ex]
        if memo:
            out += ["", f"**AI 회수 일정 근거**: {memo}"]
        if long_why:
            out += ["", f"**장기 계획 사유** (3회차 초과, 채권관리팀): {long_why}"]
        out += ["", "상계액은 채권 파일 잔액 기준이며, 대사 차이가 있는 채권은 상계 전 잔액 확인 대상입니다 (원본은 고치지 않음)."]
    return "\n".join(out)


# ---------------------------------------------------------------- 규칙 문장 (AI 미연결·실패 대체)

def fake(c: dict) -> dict:
    b, bamt = baseline(c)
    lines = [f"미회수 {c['미회수 잔액']:,}원 · 장기연체율 {c['장기연체율%']}% · 회수율 {c['회수율%']}%",
             f"90일 초과 {c['90일 초과 잔액']:,}원 · 장려금 {c['장려금']:,}원 → 상계가능 {c['상계가능']:,}원",
             ("예외: " + " / ".join(e["사실"] for e in c["예외"])) if c["예외"] else "예외 없음 → 기본안"]
    return {"단위": c["단위"], "추천": b, "금액": bamt, "브리핑": lines, "예외 인용": [], "원인": rule_causes(c),
            "출처": "규칙 문장", "회수 계획 초안": _draft(c, b, bamt, None, "")}


def _draft(c: dict, choice: str, offset_amt: int, ai_sched, memo: str) -> dict | None:
    """선택(상계액)에 맞춘 회수 계획 초안. AI 일정이 검사를 통과하면 AI, 아니면 코드 기본안. 보류·남는 연체 없음이면 None."""
    if choice == "보류":
        return None
    rem = remaining(c, offset_amt)
    if rem <= 0:
        return None
    today = (c.get("회수 기한") or {}).get("오늘") or c.get("기준일", "")
    out = _plan_from(rem, _cuts(c), today, ai_sched, memo)
    if c.get("회수 계획 기준"):  # 12/01 화면에 코드 기준 숫자를 보이려고 (월 평균 회수액·회당 부담 기준액·기준 회차 수)
        out["기준"] = c["회수 계획 기준"]
    return out


# ---------------------------------------------------------------- AI (Gemini)

PLAN_RULES = """  기간·횟수는 AI가 정합니다. 이미 90일을 넘긴 채권이라 짧을수록 좋지만, 대리점이 실제로 낼 수 있는 몫이어야 지켜집니다.
  대리점은 평소 대금도 계속 갚으므로, 밀린 대금은 그 위에 더 내는 몫입니다. 코드가 계산한 '회수 계획 기준'을 출발점으로 씁니다:
  '회당 부담 기준액'(월 평균 회수액의 1/3)과 '기준액으로 나눈 회차 수'(전액 상계 기준). 횟수는 그 회차 수에서 시작해
  카드 사실로 **한 회차까지만** 조정합니다 — 회수율이 높고 최근 입금이 꾸준하면 하나 줄이고, 회수율이 낮거나 최근 입금이 없거나
  신규 연체가 있으면 하나 늘립니다. 조정했으면 그 사실의 숫자(회수율 %, 입금 건수 등 카드에 있는 값)를 plan_memo에 인용합니다.
  조정할 사실이 없으면 기준 회차 수 그대로 고르게 나눕니다. 직접 나눗셈·비교를 하지 말고 주어진 숫자를 씁니다. 상계액이 달라 남는 금액이 다르면 같은 기준액으로 비례해 정합니다. '회수 기한'의 '회차'는 지급 회차 마감일 목록(1회차~6회차)입니다. 지킬 것:
  ① 첫 회수는 1회차 마감 이내 ② 마지막 회수는 6회차 마감 이내 ③ 마지막 회수 전까지 회차마다 1번 이상(빈 회차 없음)
  ④ 합계는 남는 금액과 정확히 같게, 원 단위 정수(마지막 회차에 끝수) ⑤ 기한은 회차 마감일을 그대로 써도 됩니다.
  3회차 마감을 넘기면 '장기 계획'이라 채권관리팀이 사유를 적어야 하니, 꼭 필요할 때만 길게 잡습니다.
  plan_memo에는 근거 한 줄: 기준 회차 수, 늘리거나 줄였으면 그 사실(카드에 있는 사실만), 장기면 왜 길게 잡았는지."""


SYSTEM = """당신은 대리점 판매장려금 지급 전 '채권 검토'를 돕는 검토자입니다. 채권관리팀이 바로 읽을 한국어로 씁니다.
[재료] 판단 단위(대리점, 관련자 그룹은 그룹)마다 코드가 계산한 채권 카드: 잔액·연체·연령분석·회수 이력·입금 기록(일부 기록)·대사 차이·
장려금 이력·상계가능·예외 목록·코드 기본안(상계가능이 있으면 전액 상계).
[할 일]
- 브리핑: 단위마다 요약체 3줄(명사형 끝맺음). 채권관리팀이 상계를 정하는 데 필요한 사실만.
- 추천: 전액 상계 / 일부 상계 / 그대로 지급 / 보류 중 하나. 기본안과 다르게 추천하려면 반드시 예외 목록의 id를 인용합니다.
  예외가 없으면 기본안을 추천합니다. 일부 상계면 금액(원)을 정수로 적고, 상계가능보다 작아야 합니다.
- 보류는 대사 차이가 커서 금액 근거를 먼저 확인해야 할 때만 권합니다. 재검토(보류 정리가 있는 카드)에서는 보류를 권하지 않습니다.
- '7/1 이후 입금'이 있으면 추정 잔액(만기 오래된 채권부터 갚은 것으로 추정)을 보고, 실제 빚보다 많이 상계하지 않게 합니다.
- '부서 신호'(마스터관리·회계팀·영업지원팀·내부통제가 가진 눈에 띄는 사실: 관련자 연결, 다른 대리점 계좌 입금, 정보 변경, 반려,
  한도 바로 아래 금액, 1~5월 권한 미달 지급 등)가 있으면 브리핑에 '부서 신호: …' 한 줄로 넣고 추천을 정할 때 함께 봅니다.
  다만 기본안과 다르게 추천하는 근거는 여전히 예외 목록의 id입니다. 부서 신호만으로 기본안을 바꾸지 않습니다.
- 회수 계획 초안(plan): 추천한 결정대로 상계한 뒤에도 남는 90일 초과 채권(= 90일 초과 잔액 − 상계액)을 언제 얼마씩 받을지 정합니다.
  전액 상계를 추천하면 '회수 계획 기준'의 '전액 상계 시 남는 90일 초과'가 남는 금액입니다(직접 계산하지 않음).
  보류를 추천하거나 남는 금액이 없으면 plan은 빈 목록.
""" + PLAN_RULES + """
- '회수 계획'이 미이행·일부 이행이면 그 사실을 브리핑에 넣습니다. '보류 정리'가 있으면 그동안 들어온 것과 확인 결과를 한 줄로 씁니다.
- causes: 대사 차이 상위와 날짜 안 맞는 입금의 채권마다 원인 후보(목록에서)와 근거 한 줄. 후보 채권이 있으면 근거에 적습니다.
  원인은 '가능성'일 뿐이며 확정하지 않습니다.
[쓰는 법]
- 카드에 있는 숫자·번호(D-, G-, AR-, DP-, RB-)만 씁니다. 새 숫자를 계산하지 않습니다.
- '부정', '횡령', '사기', '과다 지급', '불법' 같은 단정 표현을 쓰지 않습니다. 입금 파일은 일부 기록이라는 점을 단정하지 않습니다.
- 결정은 채권관리팀이 합니다. 추천일 뿐입니다."""


def schema(units: list[str]) -> dict:
    return {"type": "object", "properties": {"cards": {"type": "array", "items": {"type": "object", "properties": {
        "unit": {"type": "string", "enum": units}, "brief": {"type": "array", "items": {"type": "string"}},
        "choice": {"type": "string", "enum": CHOICES}, "amount": {"type": "integer"},
        "cite": {"type": "array", "items": {"type": "string"}},
        "plan": {"type": "array", "items": {"type": "object", "properties": {
            "by": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["by", "amount"]}},
        "plan_memo": {"type": "string"},
        "causes": {"type": "array", "items": {"type": "object", "properties": {
            "ar": {"type": "string"}, "cause": {"type": "string", "enum": CAUSES}, "why": {"type": "string"}},
            "required": ["ar", "cause", "why"]}}},
        "required": ["unit", "brief", "choice", "cite"]}}}, "required": ["cards"]}


def _text(c: dict) -> str:
    return json.dumps(c, ensure_ascii=False)


def _nums_ok(text: str, c: dict) -> bool:
    allowed = _text(c)
    raw = {str(v) for v in re.findall(r"\d+", allowed)}
    for m in AMOUNT.findall(text):
        if m.endswith("%"):
            if m[:-1].split(".")[0] not in raw:
                return False
        elif m not in allowed and m.replace(",", "") not in raw and f"{int(m.replace(',', '')):,}" not in allowed:
            return False
    return True


def check(cards: list[dict], got) -> tuple[list[dict], list[dict]]:
    by = {c["단위"]: c for c in cards}
    ans = {}
    for a in (got.get("cards") if isinstance(got, dict) else None) or []:
        if isinstance(a, dict) and a.get("unit") in by and a["unit"] not in ans:
            ans[a["unit"]] = a
    out, dropped = [], []
    for key, c in by.items():
        fb = fake(c)
        a = ans.get(key)
        if a is None:
            if got is not None:
                dropped.append({"단위": key, "why": "AI 답에 없는 단위 → 규칙 문장"})
            out.append(fb)
            continue
        choice, (b, bamt) = a.get("choice"), baseline(c)
        ex_ids = {e["id"] for e in c["예외"]}
        cite = [x for x in a.get("cite") or [] if x in ex_ids]
        amount = int(a.get("amount") or 0)
        if choice not in CHOICES:
            choice = b
        if choice != b and not cite:
            dropped.append({"단위": key, "why": f"예외 인용 없이 기본안과 다른 추천({choice}) → 기본안"})
            choice = b
        est = c.get("추정 90일 초과 잔액")
        cap = c["상계가능"] if est is None else min(c["상계가능"], est)
        if choice == "일부 상계" and not (0 < amount < c["상계가능"] and amount <= cap):
            dropped.append({"단위": key, "why": f"일부 상계 금액 {amount:,}원이 한도 밖 → 기본안"})
            choice = b
        if choice == "보류" and c.get("보류 정리"):
            dropped.append({"단위": key, "why": "재검토에서는 보류 불가 → 기본안"})
            choice = b
        if choice == "전액 상계" and c["상계가능"] > cap:
            dropped.append({"단위": key, "why": "추정 잔액보다 큰 전액 상계 → 기본안"})
            choice = b
        brief = [str(x) for x in a.get("brief") or []][:3]
        if not brief or any(_bad(x) or not _nums_ok(x, c) for x in brief):
            dropped.append({"단위": key, "why": "브리핑에 단정 표현 또는 카드에 없는 숫자 → 규칙 문장 브리핑"})
            brief = fb["브리핑"]
        ars = {x["채권"] for x in c["대사 차이"]["상위"]} | {x["채권"] for x in c["대사 차이"]["날짜 안 맞는 입금"]}
        causes = [{"채권": x.get("ar"), "원인": x.get("cause"), "근거": str(x.get("why") or "")}
                  for x in a.get("causes") or [] if isinstance(x, dict)]
        bad_c = [x for x in causes if x["채권"] not in ars or x["원인"] not in CAUSES or _bad(x["근거"]) or not _nums_ok(x["근거"], c)]
        if bad_c:
            dropped.append({"단위": key, "why": f"원인 후보 {len(bad_c)}개 제외(카드에 없는 채권·숫자 또는 단정 표현)"})
        causes = [x for x in causes if x not in bad_c] or fb["원인"]
        if choice == "전액 상계":
            amt = c["상계가능"]
        elif choice == "일부 상계":
            amt = amount if a.get("choice") == "일부 상계" and amount else bamt
        else:
            amt = 0
        sched = [{"기한": x.get("by"), "금액": x.get("amount")} for x in a.get("plan") or [] if isinstance(x, dict)]
        memo = str(a.get("plan_memo") or "")
        if memo and (_bad(memo) or not _nums_ok(memo, c)):
            memo = ""
        draft = _draft(c, choice, amt, sched or None, memo)  # 추천이 기본안으로 바뀌어도 AI 일정은 살려 금액만 맞춤
        if sched and draft and draft.get("문제"):
            dropped.append({"단위": key, "why": f"회수 계획 초안이 검사 밖({'; '.join(draft.get('문제', []))[:80]}) → {draft['출처']}"})
        out.append({"단위": key, "추천": choice, "금액": amt, "브리핑": brief, "예외 인용": cite, "원인": causes, "출처": "AI",
                    "회수 계획 초안": draft})
    return out, dropped


def _bad(text: str) -> bool:
    return any(not verify.NEGATION.search(text[m.end():m.end() + 12]) for m in verify.FORBIDDEN.finditer(text))


def judge(cards: list[dict], call: Optional[Callable] = None) -> dict:
    """결과: {status, model, key, recs, dropped}. AI가 없거나 실패하면 규칙 문장(기본안)."""
    from . import ai
    model = f"Gemini {config.GEMINI_MODEL}"
    key = verify.cache_key("채권 카드", {"cards": cards, "_prompt": PROMPT_VERSION}, model)
    if config.AI_MODE != "gemini" or not cards:
        return {"status": "규칙 문장", "model": "-", "key": key, "recs": [fake(c) for c in cards], "dropped": []}
    path = config.AI_CACHE_DIR / f"{key}.json"
    if path.exists():
        got, status = json.loads(path.read_text(encoding="utf-8"))["answer"], "저장한 답"
    else:
        try:
            got = (call or ai._call)(SYSTEM, json.dumps({"채권 카드": cards}, ensure_ascii=False, sort_keys=True),
                                     schema([c["단위"] for c in cards]))
        except Exception as e:  # noqa: BLE001 — 실패해도 검토는 그대로 진행
            return {"status": "실패", "model": model, "key": key, "recs": [fake(c) for c in cards], "dropped": [],
                    "error": type(e).__name__}
        status = "AI"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "채권 카드", "model": model, "prompt": PROMPT_VERSION, "answer": got},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    recs, dropped = check(cards, got)
    fixed = retry_plans(cards, recs, call)
    dropped = [x for x in dropped if not (x["단위"] in fixed and "회수 계획" in x["why"])]
    return {"status": status, "model": model, "key": key, "recs": recs, "dropped": dropped}


# ---------------------------------------------------------------- 회수 계획 다시 짜기 (11/30)
# AI 일정이 검사(G54) 밖이면 틀린 이유를 돌려주고 한 번 더 짜게 한다. 그래도 밖이면 금액만 맞춤 → 코드 기본안.

RETRY_SYSTEM = """당신은 채권관리팀의 회수 계획 초안을 고치는 검토자입니다. 단위마다 '지난 초안'과 코드 검사가 찾은 '틀린 이유'가 있습니다.
틀린 이유를 모두 고친 일정(plan)과 근거 한 줄(plan_memo)을 다시 냅니다. 남는 금액·회차 마감일은 주어진 값을 그대로 씁니다.
""" + PLAN_RULES

RETRY_SCHEMA = {"type": "object", "properties": {"plans": {"type": "array", "items": {"type": "object", "properties": {
    "unit": {"type": "string"}, "plan": {"type": "array", "items": {"type": "object", "properties": {
        "by": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["by", "amount"]}},
    "plan_memo": {"type": "string"}}, "required": ["unit", "plan"]}}}, "required": ["plans"]}


def retry_plans(cards: list[dict], recs: list[dict], call: Optional[Callable] = None) -> list[str]:
    """recs의 회수 계획 초안 중 AI 일정이 검사 밖인 것만 한 번 더 받는다 (금액만 맞춘 것도 다시). 고친 단위 목록을 돌려줌."""
    from . import ai
    by_c = {c["단위"]: c for c in cards}
    todo = [r for r in recs if (r.get("회수 계획 초안") or {}).get("문제") and r["단위"] in by_c]
    if not todo or config.AI_MODE != "gemini":
        return []
    ask = [{"단위": r["단위"], "남는 금액": r["회수 계획 초안"]["남은 90일 초과"], "회차 마감일": r["회수 계획 초안"]["회차"],
            "오늘": (by_c[r["단위"]].get("회수 기한") or {}).get("오늘", ""),
            "지난 초안": r["회수 계획 초안"]["AI 원안"], "틀린 이유": r["회수 계획 초안"]["문제"],
            "카드": {k: by_c[r["단위"]].get(k) for k in ("미회수 잔액", "90일 초과 잔액", "회수율%", "장기연체율%",
                                                          "최근 입금", "회수 이력", "회수 계획") if k in by_c[r["단위"]]}}
           for r in todo]
    model = f"Gemini {config.GEMINI_MODEL}"
    key = verify.cache_key("회수 계획 다시 짜기", {"ask": ask, "_prompt": PROMPT_VERSION}, model)
    path = config.AI_CACHE_DIR / f"{key}.json"
    if path.exists():
        got = json.loads(path.read_text(encoding="utf-8"))["answer"]
    else:
        try:
            got = (call or ai._call)(RETRY_SYSTEM, json.dumps({"다시 짤 회수 계획": ask}, ensure_ascii=False, sort_keys=True,
                                                               default=str), RETRY_SCHEMA)
        except Exception:  # noqa: BLE001 — 실패하면 금액 맞춤·기본안 그대로
            return []
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "회수 계획 다시 짜기", "model": model, "prompt": PROMPT_VERSION, "answer": got},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    fixed = []
    ans = {a.get("unit"): a for a in (got.get("plans") if isinstance(got, dict) else None) or [] if isinstance(a, dict)}
    for r in todo:
        a = ans.get(r["단위"])
        if not a:
            continue
        d, c = r["회수 계획 초안"], by_c[r["단위"]]
        memo = str(a.get("plan_memo") or "")
        memo = "" if (_bad(memo) or not _nums_ok(memo, c)) else memo
        new = _plan_from(d["남은 90일 초과"], d["회차"], (c.get("회수 기한") or {}).get("오늘") or c.get("기준일", ""),
                         [{"기한": x.get("by"), "금액": x.get("amount")} for x in a.get("plan") or [] if isinstance(x, dict)], memo)
        if new["출처"] == "AI":
            new["출처"] = "AI (다시 짬)"
            r["회수 계획 초안"] = new
            fixed.append(r["단위"])
    return fixed


# ---------------------------------------------------------------- 상계 처리 내역 (A11) · 상계 통지서 (A4)

def allocate(take: int, rid: str, ars: list) -> list[dict]:
    """한 장려금 건의 상계액을 그 대리점의 90일 초과 채권에 만기 오래된 순으로 나눈다 (G49 ④, [가정])."""
    out = []
    for r in sorted((r for r in ars if r.aging_days > config.OVERDUE_DAYS and r.outstanding > 0),
                    key=lambda r: (r.due_date, r.ar_id)):
        if take <= 0:
            break
        n = min(take, r.outstanding)
        out.append({"장려금": rid, "채권": r.ar_id, "만기일": r.due_date.isoformat(), "금액": n})
        take -= n
    return out


def offset_letter(name: str, aid: str, rebate: int, lines: list[dict], pay_date: str, period: str) -> str:
    """대리점 상계 통지서 초안(.md, 모의). 대외 문서라 내부 판단·규칙 이름을 쓰지 않는다(report.letter_hits로 검사)."""
    off = sum(x["금액"] for x in lines)
    rows = "\n".join(f"| {x['채권']} | {x['만기일']} | {x['금액']:,}원 |" for x in lines)
    return f"""# 판매장려금 상계 안내 (초안)

{name} 대표님께

{period} 판매장려금 {rebate:,}원 중 {off:,}원을 귀사의 만기가 지난 외상 매출 대금과 상계하고,
남은 {rebate - off:,}원을 {pay_date} 지급 회차에 송금할 예정임을 알려 드립니다. (민법 제492조·제493조에 따른 상계 의사 표시)

| 상계 대상 매출채권 | 만기일 | 상계 금액 |
|---|---|---|
{rows}

상계 금액이나 대상 채권에 이견이 있으시면 지급일 전까지 회신해 주시기 바랍니다.

- 대리점: {name} ({aid})
- 이 문서는 시스템이 만든 초안이며, 발송 전 담당자가 확인합니다. (모의 문서)
"""


def hold_letter(name: str, aid: str, rebate: int, hold: dict, period: str) -> str:
    """대리점 지급 일정 안내문 초안(.md, 모의, ⑨). 대외 문서라 내부 판단·규칙 이름을 쓰지 않는다(report.letter_hits로 검사)."""
    need = {"회수 계획 대기": "미수 대금의 회수 일정(금액·날짜)", "입금 확인 중": "최근 입금 내역(입금일·금액·입금 계좌)",
            "금액 다툼": "귀사가 확인한 외상 매출 잔액 자료", "기타": hold["해제 조건"]}[hold["유형"]]
    return f"""# 판매장려금 지급 일정 안내 (초안)

{name} 대표님께

{period} 판매장려금 {rebate:,}원은 외상 매출 대금 확인을 위해 지급 일정을 잠시 미루고 있습니다.
아래 자료를 {hold['기한']}까지 보내 주시면 확인 후 바로 지급 절차를 진행하겠습니다.

- 요청 자료: {need}
- 회신 기한: {hold['기한']}

기한까지 회신이 없더라도 확인 가능한 범위에서 지급 여부를 정해 안내드립니다.

- 대리점: {name} ({aid})
- 이 문서는 시스템이 만든 초안이며, 발송 전 담당자가 확인합니다. (모의 문서)
"""


# ---------------------------------------------------------------- 회수 계획 카드 (11/27, 정상 건 중 AI 확인 → 건별 조건 '채권관리팀 회수 계획 확인')
# 같은 채권 카드를 쓰되 상계는 빼고(정상 건은 상계하지 않음, 대리점법 제9조·만기 전 채권) 회수 계획 추천(금액·날짜)을 넣는다.

PLAN_SYSTEM = """당신은 대리점 판매장려금 지급 전 '회수 계획 확인'을 돕는 검토자입니다. 채권관리팀이 바로 읽을 한국어로 씁니다.
이 대리점들은 지금은 90일 이내라 상계 대상이 아니지만, 지급일에는 90일을 넘거나 미회수가 큰 곳입니다.
[할 일] 단위마다 요약체 3줄 브리핑: 왜 회수 계획이 필요한지(지급일 기준 연체, 미회수, 회수율), 코드가 계산한 회수 계획 추천(금액·날짜)의 근거,
회수 계획 초안(plan): 회수 계획 추천 금액을 나눈 일정과 근거 한 줄(plan_memo). 카드의 '회수 계획 기준'에 코드가 계산한
  '회당 부담 기준액'(월 평균 회수액의 1/3)과 '기준액으로 나눈 회차 수'가 있습니다. 횟수는 그 회차 수에서 시작해 회수율·최근 입금·
  지급일 기준 연체로 ±1회차만 조정합니다(조정할 사실이 없으면 그대로). 직접 나눗셈·비교를 하지 말고 주어진 숫자를 씁니다.
  '회수 기한'의 '회차'는 지급 회차 마감일 목록(1회차~6회차)입니다. 지킬 것: 합계는 회수 계획 금액과 같게, 첫 회수는 1회차 마감 안,
  마지막 회수 전까지 회차마다 1번 이상(빈 회차 없음), 6회차 마감이 상한. 3회차를 넘으면 장기 계획이라 plan_memo에 왜 길게 잡았는지 씁니다.
  plan_memo: 기준 회차 수, 늘리거나 줄였으면 그 사실(카드에 있는 사실만), 장기면 이유.
최근 입금·지난 회수 계획 이행 같은 참고 사실. '부서 신호'가 있으면 '부서 신호: …' 한 줄로 넣습니다. 상계를 권하지 않습니다.
[쓰는 법] 카드에 있는 숫자·번호만 씁니다. 새 숫자를 계산하지 않습니다. '부정', '횡령', '사기', '불법' 같은 단정 표현을 쓰지 않습니다."""

PLAN_SCHEMA = {"type": "object", "properties": {"cards": {"type": "array", "items": {"type": "object", "properties": {
    "unit": {"type": "string"}, "brief": {"type": "array", "items": {"type": "string"}},
    "plan": {"type": "array", "items": {"type": "object", "properties": {
        "by": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["by", "amount"]}},
    "plan_memo": {"type": "string"}},
    "required": ["unit", "brief"]}}}, "required": ["cards"]}


def plan_card(c: dict, cutoff: date) -> dict:
    """회수 계획 추천 (코드, [가정] G50): 지급일 기준 90일을 넘게 되는 미회수 채권 합계를 회차 마감일까지.
    그런 채권이 없으면(규모 위험으로 온 곳) 가장 오래된 미회수 채권 잔액."""
    c = dict(c, 용도="회수 계획", 상계가능=0)
    # 상계 판단용 예외는 빼고 회수 판단에 쓰는 것만 남긴다 (정상 건은 상계하지 않음)
    c["예외"] = [e for e in c["예외"] if e["종류"] not in ("장기연체 비중 낮음", "연체 < 장려금", "잔액 과대 가능")]
    rows = [r for r in c["채권"] if r["잔액"] > 0]
    cross = [r for r in rows if (r["지급일 기준 연체일"] or 0) > config.OVERDUE_DAYS]
    if cross:
        amt, why = sum(r["잔액"] for r in cross), f"지급일({c['맞출 지급일']}) 기준 90일 넘는 채권 {len(cross)}건"
    elif rows:
        cross = rows[:1]
        amt, why = rows[0]["잔액"], "가장 오래된 미회수 채권 (규모 위험)"
    else:
        amt, why = 0, "미회수 채권 없음"
    c["회수 계획 추천"] = {"금액": amt, "날짜": cutoff.isoformat(), "근거 채권": [r["채권"] for r in cross], "근거": why}
    return c


def plan_fake(c: dict) -> dict:
    r = c["회수 계획 추천"]
    lines = [f"미회수 {c['미회수 잔액']:,}원 · {r['근거']} {r['금액']:,}원",
             f"회수율 {c['회수율%']}% · 장기연체율 {c['장기연체율%']}%",
             ("참고: " + " / ".join(e["사실"] for e in c["예외"])) if c["예외"] else f"추천: {r['금액']:,}원을 {r['날짜']}까지 회수 계획 확인"]
    return {"단위": c["단위"], "추천": "이행", "금액": r["금액"], "날짜": r["날짜"], "브리핑": lines, "출처": "규칙 문장",
            "회수 계획 초안": _plan_draft(c, None, "")}


def _plan_draft(c: dict, ai_sched, memo: str) -> dict:
    """회수 계획 확인(지급일 90일 초과): 추천 금액을 채권 검토와 같은 회차 울타리로 나눈다 (12/01 23번:
    회차 마감 6개, 첫 회수 1회차 안, 빈 회차 없음, 3회차 넘으면 장기 사유). 회차 목록이 없으면 추천 날짜 하나."""
    r = c["회수 계획 추천"]
    dl = c.get("회수 기한") or {}
    today = dl.get("오늘") or c.get("기준일", "")
    out = _plan_from(r["금액"], dl.get("회차") or [r["날짜"]], today, ai_sched, memo)
    if c.get("회수 계획 기준"):
        out["기준"] = c["회수 계획 기준"]
    return out


def plan_judge(cards: list[dict], call: Optional[Callable] = None) -> dict:
    """회수 계획 카드 브리핑 (AI는 설명만, 금액·날짜는 코드 추천). 실패하면 규칙 문장."""
    from . import ai
    model = f"Gemini {config.GEMINI_MODEL}"
    key = verify.cache_key("회수 계획 카드", {"cards": cards, "_prompt": PLAN_PROMPT_VERSION}, model)
    base = [plan_fake(c) for c in cards]
    if config.AI_MODE != "gemini" or not cards:
        return {"status": "규칙 문장", "model": "-", "key": key, "recs": base, "dropped": []}
    path = config.AI_CACHE_DIR / f"{key}.json"
    if path.exists():
        got, status = json.loads(path.read_text(encoding="utf-8"))["answer"], "저장한 답"
    else:
        try:
            got = (call or ai._call)(PLAN_SYSTEM, json.dumps({"회수 계획 카드": cards}, ensure_ascii=False, sort_keys=True), PLAN_SCHEMA)
        except Exception as e:  # noqa: BLE001
            return {"status": "실패", "model": model, "key": key, "recs": base, "dropped": [], "error": type(e).__name__}
        status = "AI"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"kind": "회수 계획 카드", "model": model, "prompt": PLAN_PROMPT_VERSION, "answer": got},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    by = {a.get("unit"): a for a in (got.get("cards") if isinstance(got, dict) else None) or [] if isinstance(a, dict)}
    recs, dropped = [], []
    for c, b in zip(cards, base):
        a_ = by.get(c["단위"]) or {}
        brief = [str(x) for x in a_.get("brief") or []][:3]
        memo = str(a_.get("plan_memo") or "")
        memo = "" if (_bad(memo) or not _nums_ok(memo, c)) else memo
        b = dict(b, **{"회수 계획 초안": _plan_draft(c, [{"기한": x.get("by"), "금액": x.get("amount")}
                                                         for x in a_.get("plan") or [] if isinstance(x, dict)], memo)})
        if brief and not any(_bad(x) or not _nums_ok(x, c) or "상계" in x for x in brief):
            recs.append(dict(b, 브리핑=brief, 출처="AI"))
        else:
            if c["단위"] in by:
                dropped.append({"단위": c["단위"], "why": "브리핑에 카드에 없는 숫자·단정 표현·상계 권유 → 규칙 문장"})
            recs.append(b)
    retry_plans(cards, recs, call)
    return {"status": status, "model": model, "key": key, "recs": recs, "dropped": dropped}
