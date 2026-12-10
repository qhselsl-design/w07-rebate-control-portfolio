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
    """화면이 쓰는 부정 정황 규칙 묶음: RS-001 고정 규칙 (12/10 기준선 채택 화면 삭제 — 장려율 기준선은 매달 앞 달 전부로 다시 긋는다)."""
    from w07 import rules_spec as R
    return R.check_set(R.RS001)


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
    if out["ready"] and pc["confirmed"]:
        # 12/09 흔적 계산 → AI 규칙 묶음 추천 (확정한 기준만, 구멍 계산이 끝난 뒤 따로 뒤에서 약 1분)
        out["ag"] = HR.ensure_agent(spec)
        out["ag_error"] = HR.agent_error(spec) if out["ag"] is None else None
        for b in ((out["ag"] or {}).get("agent") or {}).get("bundles", []):
            b["adopted"] = bool(adopted) and len(adopted) == len(b["rules"]) and all(
                (adopted.get(r["hole"]) or {}).get("rule") == r["rule"] for r in b["rules"])
        if out["ag"]:
            out["story"] = hole_story(out)
    return out


# ------------------------------------------------------------------ 12/09 2 규칙 검증 화면의 말 (확정 뒤): 헤드라인 · 앞 기준 → 이 기준 · 수법 카드 · AI 추천
PLAIN = {"M1": "청구액 부풀려 받기", "M2": "3월 매출을 4월로 미루기", "M3": "다른 대리점에 매출 몰아주기",
         "M4": "새 대리점을 차려 매출 나누기", "M5": "관련 대리점끼리 관계 숨기기", "M6": "입금 없는 매출 부풀리기",
         "M7": "구간 경계를 살짝 넘기도록 매출 몰기"}
HOW = {"M1": "실적과 상관없이 장려금 청구액을 늘려 그대로 받음",
       "M2": "3월 매출 일부를 4월로 넘겨 2분기가 크게 성장한 것처럼 보이게 해 성장 가산을 받음",
       "M3": "한 대리점의 2분기 매출을 다른 대리점으로 옮겨 받는 쪽이 성장 가산을 받고 연체 보류도 피함",
       "M4": "새 대리점을 등록해 매출을 나눠, 새 대리점이 가산을 받고 연체 보류를 피함",
       "M5": "한 그룹인 대리점이 관계를 숨겨 따로 판정받아 결재 문턱(그룹 월 200만원)과 보류를 피함",
       "M6": "물건값을 내지 않은 매출을 늘림",
       "M7": "지급 구간 경계를 계산해 그 바로 위로 실적이 오도록 매출을 몰아 높은 장려율을 받음"}
TRACE_SAY = {"분기 성장": "2분기 매출이 1분기보다 크게 늘어남", "분기 감소": "넘겨준 쪽의 2분기 매출이 1분기보다 크게 줆",
             "4월÷3월": "4월 매출이 3월보다 튐", "3월÷2월": "3월 매출이 2월보다 꺼짐", "1분기 실적 없음": "1분기 매출이 없음(새로 생긴 대리점)",
             "장려율": "매출에 비해 장려금 비율이 높아짐", "그룹 분기 성장": "관련자 그룹 합산 매출이 크게 늘어남",
             "구간 경계 바로 위": "실적이 구간 경계 바로 위에 걸림"}


def short_rule(rule: dict | None) -> str:
    """규칙 → 짧은 이름 (재료 이름만). 예: '장려율 감시', '분기 성장 + 4월÷3월 감시'."""
    import json as _j

    from w07 import hole_rules as HR
    if not rule:
        return "—"
    up = lambda cmp: cmp in (">", ">=")  # noqa: E731 — 분기 성장·분기 감소·그룹 분기 성장은 식이 같아 단위·방향으로 가른다
    names = {(u, _j.dumps(e), up(o[0][0])): n for n, u, e, o in HR.FEATURES}
    got = [names.get((rule.get("unit"), _j.dumps(c["value"]), up(c["cmp"])), "조건") for c in rule.get("all", [])]
    return " + ".join(dict.fromkeys(got)) + " 감시"


def _effect(r: dict) -> str:
    """수법 한 줄의 이득 칸 (12/10 문구: 'n번 시험해 m번 이득')."""
    out = []
    if "돈" in r["kinds"]:
        pm = r["per_million"] or 0
        out.append(f"{r['tries']}번 시험해 {r['money']}번 이득" + (" · 부풀린 만큼 그대로" if r["key"] == "M1"
                                                           else f" · 옮긴 매출 100만원당 약 {pm / 1e4:.1f}만원" if pm else ""))
    pre = "" if out else f"{r['tries']}번 중 "
    if "결재 회피" in r["kinds"]:
        out.append(f"{pre}{r['exec']}번 결재 문턱 회피")
        pre = ""
    if "보류 회피" in r["kinds"]:
        out.append(f"{pre}{r['hold']}번 연체 보류 회피")
    return " · ".join(out)


def rule_text(rule: dict | None) -> str:
    """규칙 → 화면용 한 줄 (12/10). 예: '4월 매출이 3월의 1.5배 넘음', '2분기 매출이 1분기보다 크게 줆 (하위 5%)'.
    AI에게 보내는 문장(w07/hole_rules.say)은 그대로 둔다 — 바꾸면 질문이 달라져 저장된 AI 답을 못 씀."""
    import json as _j

    from w07 import hole_rules as HR
    if not rule:
        return "—"
    parts = []
    for c in rule.get("all", []):
        v = HR._VAL.get(_j.dumps(c["value"]), "조건")
        t, cmp = c["threshold"], c["cmp"]
        up = cmp in (">", ">=")
        if "fixed" in t and t["fixed"] == 0 and cmp in ("<=", ">"):
            parts.append(f"{v} {'없음' if cmp == '<=' else '있음'}" + (" (새로 생긴 대리점)" if v == "1분기 매출" and cmp == "<=" else ""))
        elif v.startswith("반기 청구 장려금"):
            th = f"{t['fixed']:g}%" if "fixed" in t else HR.DISTS[t["dist"]]
            parts.append(f"장려율(반기 청구 장려금 ÷ 반기 매출)이 {th} {HR._CMP[cmp]}")
        elif " ÷ " in v:
            a, b = v.split(" ÷ ")
            if a.endswith(" 매출") and b.endswith(" 매출"):
                b = b[:-3]
            if "fixed" in t:
                parts.append(f"{a}이 {b}의 {t['fixed']:g}배 {HR._CMP[cmp]}")
            else:
                parts.append(f"{a}이 {b}보다 크게 {'늚' if up else '줆'} ({HR.DISTS[t['dist']]})")
        else:
            th = f"{t['fixed']:g}" if "fixed" in t else HR.DISTS[t["dist"]]
            parts.append(f"{v}이 {th} {HR._CMP[cmp]}")
    return ("관련자 그룹 합산 " if rule.get("unit") == "group" else "") + " 그리고 ".join(parts)


def hole_story(v: dict) -> dict:
    """확정한 기준의 2 규칙 검증이 하는 말. 숫자는 저장된 계산 결과 그대로, 문장만 코드가 짠다."""
    cur, cmp_, ag, tr = v["cur"], v["cmp"], v["ag"]["agent"], v["ag"]["traces"]
    rows = {r["key"]: r for r in cur["rows"]}
    rec = next((b for b in ag["bundles"] if b["recommend"]), ag["bundles"][0] if ag["bundles"] else None)
    rule_of = {r["hole"]: r for r in (rec or {}).get("rules", [])}
    cards = []
    for k in cur["holes"]:
        from w07 import rule_agent as RA
        t = tr.get(k) or {"rows": [], "grade": "없음"}
        seen_ = [x for x in t["rows"] if x["grade"] in ("뚜렷", "약함")]   # 사람이 이 수법에 연결한 재료를 먼저 (RA.LINK)
        used = short_rule((rule_of.get(k) or {}).get("rule"))[:-3].split(" + ")   # 추천 규칙이 보는 재료를 먼저
        seen_.sort(key=lambda x: (x["grade"] != "뚜렷", x["feature"] not in used, k not in RA.LINK.get(x["feature"], [])))
        top = seen_[0] if seen_ else None
        if top and top["grade"] == "뚜렷":
            trace = f"흔적: {TRACE_SAY.get(top['feature'], top['feature'])} — 정상 범위를 벗어나 뚜렷함"
        elif top:
            trace = f"흔적: {TRACE_SAY.get(top['feature'], top['feature'])} — 다만 정상 대리점과 겹침"
        else:
            trace = "흔적: 매출·청구·채권 데이터에는 남지 않음"
        r = rule_of.get(k)
        cards.append(dict(key=k, plain=PLAIN.get(k, rows[k]["name"]), how=HOW.get(k, ""), effect=_effect(rows[k]),
                          trace=trace, grade=t["grade"], rule=r,
                          watch=(f"AI 추천 규칙으로 수법이 통한 {r['n']}번 중 {r['caught']}번 잡음" if r else
                                 "규칙으로 못 잡음 — " + ("식별정보 일치·대납 신호가 맡음" if k == "M5" else "흔적을 볼 기록이 들어오면 다시 찾음"))))
    closed = cmp_["closed"] if cmp_ else []
    opened = cmp_["opened"] if cmp_ else cur["holes"]
    drop = [dict(key=x["key"], plain=PLAIN.get(x["key"], x["name"]), rule=(x["rule"] or {}).get("say", "—"),
                 short=short_rule((x["rule"] or {}).get("rule"))) for x in (cmp_ or {}).get("dropped", [])]
    new = [dict(key=k, plain=PLAIN.get(k, rows[k]["name"]), rule=rule_of[k]["say"] if k in rule_of else "규칙으로 못 잡음") for k in opened]
    kept = [dict(key=k, plain=PLAIN.get(k, rows[k]["name"]),
                 rule=rule_of[k]["say"] if k in rule_of else ("식별정보 일치·대납 신호가 맡음" if k == "M5" else "규칙으로 못 잡음"))
            for k in (cmp_["kept"] if cmp_ else [])]
    lab = v["pc"]["label"]

    def gain(keys) -> str:
        """수법이 통하는 방식 → 문구. 돈이 되는지, 결재·연체 보류를 피하는지 (계산표의 kinds)."""
        ks = {x for k in keys for x in rows[k].get("kinds", [])}
        ctrl = "·".join(n for n, kk in (("결재", "결재 회피"), ("연체 보류", "보류 회피")) if kk in ks)
        if "돈" in ks and ctrl:
            return f"이득을 보거나 {ctrl}를 피하는"
        return "이득을 보는" if "돈" in ks else f"{ctrl or '통제'}를 피하는"

    # 12/10 문구: 두 문장으로 나눔. 수법 이름은 바로 아래 표에 나와 헤드라인에서 뺌
    s1 = (f"이 기준에서는 {'·'.join(PLAIN.get(k, k) for k in closed)}가 더는 통하지 않습니다. " if closed else "")
    s1 += ((f"대신 " if closed else "이 기준에서는 ") + f"{gain(opened)} 수법 {len(opened)}가지가 새로 생깁니다." if opened
           else "새로 통하는 수법은 없습니다.")
    s2 = ""
    if rec:
        s2 = (f"AI가 추천한 '{rec['kind']}' 규칙으로 보면 이 기준에서 통하는 수법 {len(cur['holes'])}개 중 {len(rec['rules'])}개를 감시하고, "
              f"손대지 않은 정상 대리점은 {len(rec['wrong'])}곳 걸리며, 넣어 본 수법의 효과 중 {round(rec['left_share'] * 100)}%는 규칙으로 못 막습니다.")
    return dict(what=gain(cur["holes"]) if cur["holes"] else "통하는", headline=s1, headline2=s2, drop=drop, new=new, kept=kept, cards=cards, rec=rec,
                others=[b for b in ag["bundles"] if b is not rec])


def bundle_items(i: int) -> tuple[dict, list[dict]] | None:
    """채택 단추가 보낸 묶음 순번 → (묶음, 채택 항목들). 항목 모양은 hole_item과 같다."""
    v = hole_view()
    ag = (v.get("ag") or {}).get("agent") if v["ready"] else None
    if not ag or not 0 <= i < len(ag["bundles"]):
        return None
    b = ag["bundles"][i]
    items = [{"hole": r["hole"], "hole_name": r["hole_name"], "rule": r["rule"], "lines": r["lines"], "bounds": r["bounds"],
              "say": r["say"], "score": {k: r[k] for k in ("caught", "n", "share", "left", "wrong", "g01", "hits")},
              "spec_key": v["cur"]["key"]} for r in b["rules"]]
    return b, items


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
